#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Layer 4 in parts: split one E2E cell over several containers, and rerun only what a spec edit
touched. Pure functions, no I/O; ps-run-layer.py and ps-plan-layers.py share them.

Both features rest on one rule, `needs()`: the state a spec depends on is what its `requires`
declares, transitively. A spec WITHOUT the key has unknown needs, so it takes every spec with a
smaller file name along (the rule `--scenarios` already applies to a failed spec). `"requires": []`
says: this spec needs nothing.

- `split_specs` / `pick_split`: the shards of one cell. Every shard is closed under `needs`, keeps
  the run order, and boots its own shop. A shared prerequisite runs in each shard that needs it.
- `merge_cell`: the shards' results back into one cell. A finding in any shard counts. A shard
  without a result never lets the cell pass.
- `reuse_subset` / `merge_reused`: when only `tests/e2e/*.json` changed since the newest full cold
  record, which specs must run again, and how the old results join the new record.

`authored` below is always the output of ps-e2e-run.discover_scenarios: valid specs in run order,
each with `name`, `source` and `requires` (None when the key is absent).
"""

SMOKE_NAME = "psm-universal-smoke"
E2E_SPEC_DIR = "tests/e2e/"
DEFAULT_SPEC_SECONDS = 25.0   # a spec without a known duration, when no other is known either
SHARD_MIN_SECONDS = 300.0     # an extra container costs ~65 s of boot: below this it is not worth it
SPLIT_GAIN = 1.1              # auto: the fewest shards within 10% of the shortest possible run
REUSE_MAX_SHARE = 0.7         # a partial run that would cost more than this share runs in full
DURATION_RECORDS = 10         # how many newest records are read for durations


def is_e2e_spec(rel):
    """True for a file discover_scenarios reads: `tests/e2e/<name>.json`, not in a sub-folder."""
    tail = rel[len(E2E_SPEC_DIR):] if rel.startswith(E2E_SPEC_DIR) else ""
    return bool(tail) and "/" not in tail and tail.endswith(".json")


def needs(names, authored):
    """The least set of spec names that holds `names` and everything they depend on."""
    by_name = {s["name"]: s for s in authored}
    want, stack = set(), [n for n in names if n in by_name]
    while stack:
        n = stack.pop()
        if n in want:
            continue
        want.add(n)
        spec = by_name[n]
        if spec.get("requires") is None:
            stack.extend(o["name"] for o in authored if o["source"] < spec["source"])
        else:
            stack.extend(r for r in spec["requires"] if r in by_name)
    return want


def in_run_order(names, authored):
    return [s["name"] for s in authored if s["name"] in names]


def seed_problem(names):
    """Names that cannot travel through the comma-separated `--scenarios` value."""
    return [n for n in names if not n or "," in n or n != n.strip()]


# --- durations -----------------------------------------------------------------------------
def known_seconds(records):
    """{spec name: seconds} from the newest records that timed the spec (`scenario_spans`)."""
    out = {}
    for rec in list(reversed(records))[:DURATION_RECORDS]:
        spans = rec.get("scenario_spans")
        for name, span in (spans.items() if isinstance(spans, dict) else ()):
            if (name not in out and isinstance(span, (list, tuple)) and len(span) == 2
                    and all(isinstance(x, (int, float)) for x in span) and span[1] >= span[0]):
                out[name] = (span[1] - span[0]) / 1e9
    return out


def seconds_of(authored, known):
    """Seconds per spec: the known duration, else the median of the known ones, else the default."""
    have = sorted(known[s["name"]] for s in authored if s["name"] in known)
    fallback = have[len(have) // 2] if have else DEFAULT_SPEC_SECONDS
    return {s["name"]: known.get(s["name"], fallback) for s in authored}


# --- split ---------------------------------------------------------------------------------
def split_specs(authored, run, seconds, n):
    """Divide the specs `run` (names, closed under `needs`) over at most `n` shards.

    Longest first: a spec goes, with its needs, to the shard that ends up shortest; a spec that is
    already complete in some shard is not added again. Return [[name, ...]] in run order, longest
    shard first, no empty shard. Every name of `run` is in at least one shard."""
    need = {name: needs([name], authored) for name in run}

    def cost(names):
        return sum(seconds[x] for x in names)
    index = {s["name"]: i for i, s in enumerate(authored)}
    bins = [set() for _ in range(max(1, n))]
    for name in sorted(run, key=lambda x: (-cost(need[x]), index[x])):
        if any(need[name] <= b for b in bins):
            continue
        best = min(range(len(bins)), key=lambda i: (cost(bins[i] | need[name]), i))
        bins[best] |= need[name]
    full = sorted((b for b in bins if b), key=lambda b: -cost(b))
    return [in_run_order(b, authored) for b in full]


def pick_split(authored, run, seconds, n_cells, slots, requested="auto"):
    """The shards of one cell: [[name, ...], ...]; one entry = no split.

    `auto`: the slot budget (`psm_e2e_slots`) shared by the cells of this run, never more shards
    than there are SHARD_MIN_SECONDS of work, and the fewest that come within SPLIT_GAIN of the
    shortest longest-shard. A number is taken as asked, up to the number of specs."""
    run = in_run_order(set(run), authored)
    if len(run) < 2:
        return [run]
    if requested != "auto":
        return split_specs(authored, run, seconds, min(int(requested), len(run)))
    total = sum(seconds[x] for x in run)
    most = min(max(1, slots // max(1, n_cells)), max(1, int(-(-total // SHARD_MIN_SECONDS))),
               len(run))
    tries = [split_specs(authored, run, seconds, k) for k in range(1, most + 1)]
    longest = [max(sum(seconds[x] for x in part) for part in t) for t in tries]
    return next(t for t, sec in zip(tries, longest) if sec <= min(longest) * SPLIT_GAIN)


def undeclared(authored, run):
    """Specs of `run` without a `requires` key: they keep everything before them in one shard."""
    names = set(run)
    return [s["name"] for s in authored if s["name"] in names and s.get("requires") is None]


# --- merge the shards of one cell --------------------------------------------------------------
def _union(lists):
    out = []
    for items in lists:
        for it in items or []:
            if it not in out:
                out.append(it)
    return out


def _dedupe_results(lists):
    """Findings / inconclusive steps of all shards; a shared prerequisite that fails the same way
    in two shards is one finding."""
    out, seen = [], set()
    for items in lists:
        for it in items or []:
            key = (it.get("scenario"), it.get("step"), it.get("action"), it.get("message"))
            if key not in seen:
                seen.add(key)
                out.append(it)
    return out


def _counts(cells):
    out = {}
    for c in cells:
        for name, val in (c.get("scenario_counts") or {}).items():
            out.setdefault(name, val)
    return out


def _count_sum(counts, key):
    return sum(int(v.get(key) or 0) for v in counts.values())


def merge_cell(engine, parts, authored, derive_state):
    """One cell from its shards. `parts` = [{"vres", "cell", "missing", "run_id"}] in shard order;
    `missing` = why a shard has no usable result (`crash`, `stopped`, `no-slots`, ...), else None.
    `derive_state(record, engine)` = ps-plan-layers.derive_state.

    Return {"vres", "cell", "reason"}; `reason` None = the state follows from the merged fields.
    - Every shard conclusive: findings and steps joined, `scenario_set` `full` when all authored
      specs ran (or were skipped for a companion module), else `partial`.
    - A shard without a conclusive result and a finding elsewhere: the finding is real, so the cell
      fails; `scenario_set` is `partial` and `browser_notes` names the lost shard.
    - A shard without a conclusive result and no finding: inconclusive, with that shard's cause."""
    total = len(parts)
    good, bad = [], []
    for k, p in enumerate(parts):
        why = p.get("missing")
        if why is None:
            merged = {"errors": p["vres"].get("errors"), "install": p["vres"].get("install")}
            merged.update({x: v for x, v in p["cell"].items() if x != "errors"})
            if p["cell"].get("state") in ("inconclusive", "not-run"):
                why = p["cell"].get("reason") or "inconclusive"
            else:
                st = derive_state(merged, engine)
                why = None if st["conclusive"] else st["reason"]
        (good if why is None else bad).append((k, p, why))

    def label(k, why):
        return f"shard {k + 1}/{total}: {why}"
    have = [p for _k, p, _w in good] + [p for _k, p, _w in bad if p.get("cell") is not None]
    if not have:
        return {"vres": None, "cell": None, "reason": bad[0][2]}
    cells = [p["cell"] for p in have]
    findings = _dedupe_results(c.get("findings") for c in cells)
    # The record describes the shard whose boot it names; a broken one explains the failure best.
    broken = [p for _k, p, _w in bad if p.get("cell") is not None]
    lead = broken[0] if broken and not findings else have[0]
    vres = dict(lead["vres"])
    vres["scenario_notes"] = _union(p["vres"].get("scenario_notes") for p in have)
    vres["skipped_scenarios"] = _union(p["vres"].get("skipped_scenarios") for p in have)
    vres["errors"] = ([] if findings else
                      [f"{label(k, w)}: {e}" for k, p, w in bad if p.get("cell") is not None
                       for e in (p["vres"].get("errors") or [])])

    counts = _counts(cells)
    ran = {n for c in cells for n in (c.get("scenarios_run") or [])}
    order = [SMOKE_NAME] + [s["name"] for s in authored]
    skipped = _skipped_names(vres)
    complete = not bad and all(n in ran or n in skipped for n in order)
    cell = dict(lead["cell"])
    starts = [c["started_at"] for c in cells if c.get("started_at")]
    ends = [c["finished_at"] for c in cells if c.get("finished_at")]
    phases, spans = {}, {}
    for k, p, _w in sorted(good + bad, key=lambda x: x[0]):
        if p.get("cell") is None:
            continue
        for name, val in (p["cell"].get("phase_durations") or {}).items():
            phases[name if k == 0 else f"{name}#s{k}"] = val
        for name, span in (p["cell"].get("scenario_spans") or {}).items():
            spans.setdefault(name, span)
    cell.update({
        "started_at": min(starts) if starts else None,
        "finished_at": max(ends) if ends else None,
        "scenario_set": "full" if complete else "partial",
        "scenarios_run": [n for n in order if n in ran] + sorted(ran - set(order)),
        "findings": findings,
        "inconclusive": _dedupe_results(c.get("inconclusive") for c in cells),
        "scenario_counts": counts,
        "authored_assertions": _count_sum(counts, "assertions"),
        "console_errors": _count_sum(counts, "console_errors"),
        "bo_authed": any(bool(c.get("bo_authed")) for c in cells),
        "launch_error": None if findings else lead["cell"].get("launch_error"),
        "screenshots": _union(c.get("screenshots") for c in cells),
        "browser_notes": _union(c.get("browser_notes") for c in cells)
        + ([label(k, w) for k, _p, w in bad] if findings else []),
        "phase_durations": phases, "scenario_spans": spans,
    })
    if findings:
        # The lead shard was driven, so derive_state reads `fail` from the joined findings.
        return {"vres": vres, "cell": cell, "reason": None}
    if bad:
        return {"vres": vres, "cell": cell, "reason": bad[0][2]}
    return {"vres": vres, "cell": cell, "reason": None}


# --- rerun only what a spec edit touched ---------------------------------------------------------
def _files_changed(old, new):
    return sorted({f for f in set(old) | set(new) if old.get(f) != new.get(f)})


def _failed_names(rec):
    return {it.get("scenario") for key in ("findings", "inconclusive")
            for it in (rec.get(key) if isinstance(rec.get(key), list) else [])
            if isinstance(it, dict) and it.get("scenario")}


def _skipped_names(rec):
    """Specs left out because of a companion module (`skipped_scenarios`)."""
    return {str(s.get("scenario")) for s in rec.get("skipped_scenarios") or []
            if isinstance(s, dict)}


def reuse_base(records, spec_free_fp, image_tag, conclusive):
    """(newest cold full conclusive record of the same module content apart from E2E specs and of
    the same image, records after it), or (None, [])."""
    for i in range(len(records) - 1, -1, -1):
        r = records[i]
        if (r.get("boot") == "cold" and r.get("scenario_set") == "full"
                and spec_free_fp and r.get("spec_free_fingerprint") == spec_free_fp
                and image_tag and r.get("image_tag") == image_tag and conclusive(r)):
            return r, records[i + 1:]
    return None, []


def reuse_subset(records, authored, spec_files, spec_free_fp, image_tag, conclusive, known=None):
    """What a partial run of this cell must drive -> (subset, None) or (None, why it runs in full).

    Runs again: changed and new specs; specs the old run failed or did not drive; specs a later
    record on the same content failed; every spec that depends on one of these; plus what they all
    need. The rest keeps its old result. A spec that failed and has no changed file among its needs
    makes the run full: on the same module content only luck or order could turn it green.

    subset = {"run", "reuse" (names in run order), "changed" (files), "from_fingerprint",
    "from_started_at", "record"}."""
    old, later = reuse_base(records, spec_free_fp, image_tag, conclusive)
    if old is None:
        return None, "no full cold record of the same image and module content, E2E specs aside"
    if not isinstance(old.get("spec_files"), dict) or not isinstance(old.get("scenario_counts"),
                                                                     dict):
        return None, "the old record has no per-spec details"
    changed = _files_changed(old["spec_files"], spec_files)
    names = [s["name"] for s in authored]
    need = {n: needs([n], authored) for n in names}
    source = {s["name"]: s["source"] for s in authored}
    touched = {n for n in names if source[n] in changed}
    # A deleted or renamed spec leaves no name behind; it still set state for specs without the key.
    gone = [f for f in changed if f not in spec_files]
    after_gone = {s["name"] for s in authored
                  if s.get("requires") is None and any(f < s["source"] for f in gone)}
    failed = _failed_names(old) & set(names)
    if SMOKE_NAME in _failed_names(old):
        return None, f"{SMOKE_NAME} failed in the old record"
    stuck = sorted(n for n in failed if not (need[n] & (touched | after_gone)))
    if stuck:
        return None, ("failed specs whose files did not change: " + ", ".join(stuck[:5])
                      + (" ..." if len(stuck) > 5 else ""))
    ran = set(old.get("scenarios_run") or [])
    settled = {n for n in ran if n in old["scenario_counts"]} | _skipped_names(old)
    later_failed = {n for r in later if r.get("spec_free_fingerprint") == spec_free_fp
                    for n in _failed_names(r)}
    must = (touched | after_gone | failed | (later_failed & set(names))
            | {n for n in names if n not in settled})
    must |= {n for n in names if need[n] & must}
    run = needs(must, authored)
    reuse = [n for n in names if n not in run]
    if not reuse:
        return None, "every spec has to run again"
    seconds = seconds_of(authored, known or {})
    share = sum(seconds[n] for n in run) / max(1e-9, sum(seconds.values()))
    if share > REUSE_MAX_SHARE:
        return None, f"{len(run)} of {len(names)} specs have to run again"
    return {"run": in_run_order(run, authored), "reuse": reuse, "changed": changed,
            "from_fingerprint": old.get("source_fingerprint"),
            "from_started_at": old.get("started_at"), "record": old}, None


def _companions(rec):
    return sorted((str(m.get("name")), m.get("ok") is True) for m in rec.get("extra_modules") or []
                  if isinstance(m, dict))


def merge_reused(rec, subset, authored):
    """Join the old results of `subset["reuse"]` into the new record `rec` (in place). Return None,
    or why the record stays `partial`."""
    old = subset["record"]
    if rec.get("state") not in ("pass", "fail"):
        return f"the partial run is {rec.get('state')}"
    if rec.get("image_tag") != old.get("image_tag"):
        return "another image"
    if _companions(rec) != _companions(old):
        return "other companion modules"
    ran = set(rec.get("scenarios_run") or [])
    skipped = _skipped_names(rec)
    lost = [n for n in subset["run"] if n not in ran and n not in skipped]
    if lost:
        return "not driven: " + ", ".join(lost[:5])
    left_out = [s for s in old.get("skipped_scenarios") or []
                if isinstance(s, dict) and s.get("scenario") in subset["reuse"]]
    reused = [n for n in subset["reuse"] if n in old["scenario_counts"]]
    counts = dict(rec.get("scenario_counts") or {})
    for n in reused:
        counts.setdefault(n, old["scenario_counts"][n])
    everything = ran | set(reused)
    order = [SMOKE_NAME] + [s["name"] for s in authored]
    rec.update({
        "scenario_set": "full",
        "scenarios_run": [n for n in order if n in everything],
        "skipped_scenarios": _union([rec.get("skipped_scenarios"), left_out]),
        "scenario_counts": counts,
        "authored_assertions": _count_sum(counts, "assertions"),
        "console_errors": _count_sum(counts, "console_errors"),
        "scenario_reuse": {"ran": len(subset["run"]), "reused": len(reused),
                           "changed": subset["changed"][:20],
                           "from_fingerprint": subset["from_fingerprint"],
                           "from_started_at": subset["from_started_at"]},
    })
    return None
