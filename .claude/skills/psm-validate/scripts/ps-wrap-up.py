#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Wrap-up psm-validate (tanpa boot) + gabung Lapis 3 — satu skrip, urutan & aturan tetap.

Dulu dikerjakan tangan dari prosa (run-phases.md > Wrap-up, adversarial-lens.md > Gabung):
read-merge file adversarial, gabung visual-pending, `--merge-only` Lapis 2/5/e2e, Lapis 1
kanonik, agregat. Semuanya punya satu jawaban benar, jadi milik skrip.

Urutan (mode penuh):
  1. Gabung Lapis 3: kembalian lensa
     `<reports>/<module>-lens-<sec|cart|xver|perf>-<session>-<fp16>.json` (nama dari
     `ps-plan-layers.lens_path`, fp = `layers_fingerprint` isi SEKARANG; orkestrator menulis tiap
     kembalian lensa APA ADANYA ke path dari plan `adversarial.lens_files`). Lensa ber-sesi atau
     ber-fingerprint lain = di-spawn di run lain / atas isi lain -> tak pernah digabung (sesi ini
     atas isi lain: dihapus; sesi lain: dibiarkan, disapu bila > 24 jam).
     Tanpa `--inline` keempatnya wajib ada (atau tak satu pun) — tak pernah menggabung tanpa
     satu lensa diam-diam. Tiap kembalian divalidasi (ps-aggregate.validate_adversarial; gagal =
     exit 2 menyebut lensanya, tak ada yang ditulis). Aturan Gabung (adversarial-lens.md):
       1. buang temuan yang BUKAN `origin: "visual"` kecuali bercap `session` = --session dan
          fingerprint isi sekarang (`layers_fingerprint`, atau `source_fingerprint` = plan
          sekarang) — Lapis 3 lama tergantikan; lensa yang ditulis lebih dulu di review ini
          (fallback inline) bertahan;
       2. buang temuan visual ber-`source_fingerprint` != sekarang;
       3. tambahkan temuan lensa, dicap `origin: "adversarial"`, `session`, `source_fingerprint`,
          `layers_fingerprint`;
       4. `versions` = union cakupan lensa (+ cakupan lama hanya bila ada temuan visual atau
          temuan lensa review ini yang dipertahankan);
       5. `reviewed: {session, source_fingerprint, layers_fingerprint, multistore}`.
     Ditulis utuh & atomik; lensa yang tergabung lalu dihapus.
     Penyelamatan (aturan Gabung 7): tanpa kembalian atas isi sekarang, set LENGKAP sesi ini atas
     isi lain yang snapshot spawn-nya ada (pl.stale_lens_sets) digabung sebagai review isi saat
     spawn (`reviewed.salvaged`), dan snapshot itu jadi dasar delta ronde berikutnya.
  2. Gerbang Lapis 3: file adversarial harus segar untuk isi sekarang (plan_layer kanonik yang
     sama dgn plan, + `reviewed.multistore` = --multistore). Tidak -> exit 2: agregat tak
     boleh jalan sebelum keempat lensa digabung.
  3. `<module>-visual-pending.json` (bila ada): entri `session` = --session DAN
     `source_fingerprint` = sekarang di-read-merge ke `findings` file adversarial (dicap
     `origin: "visual"`, session & fingerprint dipertahankan; tak menimpa — entri yang persis
     sama sudah ada dilewati), `versions` di-union; lalu file pending dihapus.
  4. `ps-run-layer.py --merge-only` Lapis 2 dan 5 (5 hanya bila module punya
     `tests/scenarios/*.json`) atas `--versions` (cakupan run), lalu tampilan e2e.
  5. Lapis 1 kanonik: dipakai ulang bila plan_layer kanonik (semua versi terkonfigurasi)
     menilainya segar — pass `ps-static-scan.py --per-version` atas semua versi sudah
     menulisnya; selain itu dipindai sekali.
  6. `ps-aggregate.py` (+ `--session` bila --headless/--release, `--release`, tag-map, dan
     passthrough sesudah `--`, mis. `--require`). Baris terakhir stdout skrip ini:
     `{"verdict": "<path JSON vonis berstempel>", "aggregate_exit": <rc>}`; exit-nya ikut agregat.
Langkah 2-5 berhenti di exit 2 langkah mana pun (exit 2, stderr menyebut langkahnya).

`--lenses-only`: hanya langkah 1 (Fase 0, dan fallback inline tiap lensa dgn `--inline`),
lalu satu JSON ringkas di stdout: {merged_lenses, discarded_lenses, adversarial, errors,
warnings} — `errors` = temuan ber-severity error di file adversarial sesudah gabung.
`--no-docker-layers`: lewati langkah 3-4 (headless berhenti di review dini).
Keeper warm sesi ini dihentikan orkestrator SEBELUM skrip ini (run-phases.md > Container warm).
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
STALE_LENS_AGE = 24 * 3600  # kembalian lensa sesi lain yang tak tergabung selama ini = yatim


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, _HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class WrapError(Exception):
    """Error input / langkah — exit 2."""


def read_json_obj(path, label):
    """JSON object di `path`; None bila absen. Rusak / bukan object = WrapError: file yang tak
    terbaca tak pernah ditimpa diam-diam (temuan pemblokir di dalamnya akan hilang)."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise WrapError(f"{label} tak terbaca ({p}): {e} — perbaiki atau pindahkan dulu; "
                        "tak ditimpa") from None
    if not isinstance(data, dict):
        raise WrapError(f"{label} bukan JSON object ({p}) — tak ditimpa")
    return data


def write_json_atomic(path, payload):
    p = Path(path)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _versions_list(payload):
    v = (payload or {}).get("versions")
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _union(*lists):
    out = []
    for lst in lists:
        for x in lst:
            if x not in out:
                out.append(x)
    return out


def merge_lenses(existing, lenses, *, session, source_fp, layers_fp, multistore, delta=None,
                 remap=None, module_name="", visual_fp=None, salvaged=False):
    """Aturan Gabung 1-6 (adversarial-lens.md) — MURNI. `lenses` = [payload lensa tervalidasi].
    `delta` (meta pl.read_delta) + `remap` (pl.remap_location) = ronde delta: temuan review
    dasar (sesi ini, `layers_fingerprint` == dasar delta) di luar hunk dibawa dengan lokasi
    digeser; yang di dalam hunk dibuang (lensa delta menilai ulang). `salvaged` = kembalian atas
    isi LAMA yang diselamatkan (`layers_fp` = isi saat spawn, `source_fp` None — isi E2E saat itu
    tak diketahui; `visual_fp` = fingerprint E2E sekarang untuk aturan 2). Return payload baru."""
    existing = existing or {}
    visual_fp = source_fp if visual_fp is None else visual_fp
    kept, kept_visual, kept_review = [], False, False
    base_fp = (delta or {}).get("base_layers_fingerprint")
    for f in existing.get("findings") or []:
        if not isinstance(f, dict):
            continue
        if f.get("origin") == "visual":
            if f.get("source_fingerprint") == visual_fp:          # aturan 2
                kept.append(f)
                kept_visual = True
            continue
        same_review = (f.get("session") == session
                       and (f.get("layers_fingerprint") == layers_fp
                            or (source_fp is not None
                                and f.get("source_fingerprint") == source_fp)))
        if same_review:                                           # aturan 1
            kept.append(f)
            kept_review = True
        elif delta and remap and f.get("session") == session and f.get("layers_fingerprint") == base_fp:
            action, where = remap(f.get("location"), module_name, delta.get("files") or {})
            if action == "keep":                                  # aturan 6
                kept.append({**f, "location": where, "source_fingerprint": source_fp,
                             "layers_fingerprint": layers_fp, "carried_by_delta": True})
                kept_review = True
    added = []
    for lens in lenses:                                           # aturan 3
        for f in lens.get("findings") or []:
            added.append({**f, "origin": "adversarial", "session": session,
                          "source_fingerprint": source_fp, "layers_fingerprint": layers_fp})
    scope = _union(*[_versions_list(lens) for lens in lenses])    # aturan 4
    if kept_visual or kept_review:
        scope = _union(_versions_list(existing), scope)
    out = {k: v for k, v in existing.items() if k not in ("findings", "versions", "reviewed")}
    out.update(versions=scope, findings=kept + added,
               reviewed={"session": session, "source_fingerprint": source_fp,  # aturan 5
                         "layers_fingerprint": layers_fp, "multistore": multistore,
                         "mode": "delta" if delta else "full",
                         **({"base_layers_fingerprint": base_fp} if delta else {}),
                         **({"salvaged": True} if salvaged else {})})
    return out


def merge_visual(existing, pending, *, session, source_fp):
    """Gabung visual-pending (wrap-up langkah 2) — MURNI. Return (payload, merged, skipped)."""
    existing = dict(existing or {"versions": [], "findings": []})
    findings = list(existing.get("findings") or [])
    merged, skipped, versions = 0, 0, []
    for f in (pending or {}).get("findings") or []:
        if not (isinstance(f, dict) and f.get("session") == session
                and f.get("source_fingerprint") == source_fp):
            skipped += 1
            continue
        entry = {**f, "origin": "visual"}
        if entry in findings:  # idempoten: entri yang persis sama tak digandakan
            continue
        findings.append(entry)
        merged += 1
        versions += [v for v in entry.get("versions") or [] if isinstance(v, str)]
    if merged:
        existing["versions"] = _union(_versions_list(existing), _versions_list(pending), versions)
    existing["findings"] = findings
    return existing, merged, skipped


def lens_step(pl, agg, reports, module_name, *, session, source_fp, layers_fp, multistore,
              cfg_versions, inline, log, module_dir=None):
    """Langkah 1. Return (merged_lenses, discarded_files)."""
    adv_path = Path(reports) / f"{module_name}-adversarial.json"
    discarded = []
    if not pl.pending_lenses(reports, module_name, layers_fp, session):
        # Source diubah SEBELUM kembalian lensa digabung: set lengkap sesi ini atas isi lama
        # yang snapshot spawn-nya ada digabung sebagai review isi ITU (bukan dibuang), supaya
        # ronde berikutnya delta atas perubahan sesudahnya, bukan empat lensa penuh lagi.
        got = salvage_lens_set(pl, agg, reports, module_name, session=session,
                               source_fp=source_fp, multistore=multistore,
                               cfg_versions=cfg_versions, log=log, adv_path=adv_path)
        if got:
            return got, discarded
    current = {str(pl.lens_path(reports, module_name, lens, layers_fp, session))
               for lens in pl.LENSES}
    now = time.time()
    for f in sorted(Path(reports).glob(f"{module_name}-lens-*-*.json")):
        parts = f.name[len(module_name) + len("-lens-"):].split("-")
        if len(parts) != 3 or parts[0] not in pl.LENSES or str(f) in current:
            continue
        # Sesi ini atas isi lain -> basi, buang. Sesi LAIN: mungkin sesi hidup yang memvalidasi
        # module yang sama — tak pernah dibaca di sini, dan hanya disapu bila > STALE_LENS_AGE.
        try:
            old = now - f.stat().st_mtime > STALE_LENS_AGE
        except OSError:
            continue
        if parts[1] == session or old:
            f.unlink(missing_ok=True)
            discarded.append(f.name)
            log(f"lensa dibuang (di-spawn atas isi module lain / sesi lain yang usang): {f.name}")
    present = pl.pending_lenses(reports, module_name, layers_fp, session)
    if not present:
        return [], discarded
    missing = [lens for lens in pl.LENSES if lens not in present]
    if missing and not inline:
        raise WrapError(f"kembalian lensa belum lengkap: {', '.join(missing)} tak ada "
                        f"({', '.join(present)} ada) — ulangi lensa itu sekali, atau kerjakan "
                        "lewat fallback inline (--inline); tak pernah digabung tanpa satu lensa")
    payloads = []
    for lens in present:
        path = pl.lens_path(reports, module_name, lens, layers_fp, session)
        data = read_json_obj(path, f"kembalian lensa {lens}")
        notes = agg.validate_adversarial(data, cfg_versions)
        if notes:
            raise WrapError(f"kembalian lensa {lens} tak lolos 'Bentuk kembalian' ({path}): "
                            + "; ".join(notes) + " — ulangi lensa itu sekali")
        payloads.append(data)
    existing = read_json_obj(adv_path, "file adversarial")
    delta = pl.read_delta(reports, module_name, layers_fp)
    result = merge_lenses(existing, payloads, session=session, source_fp=source_fp,
                          layers_fp=layers_fp, multistore=multistore, delta=delta,
                          remap=pl.remap_location, module_name=module_name)
    notes = agg.validate_adversarial(result, cfg_versions)
    if notes:
        raise WrapError("hasil gabung Lapis 3 tak lolos validasi: " + "; ".join(notes))
    write_json_atomic(adv_path, result)
    for lens in present:
        pl.lens_path(reports, module_name, lens, layers_fp, session).unlink(missing_ok=True)
    log(f"Lapis 3 digabung ({'delta' if delta else 'penuh'}): {', '.join(present)} -> {adv_path}")
    if module_dir is not None:
        # Dasar ronde delta berikutnya: salinan isi yang BARU SAJA ditinjau (aturan Gabung 6).
        try:
            if pl.save_review_snapshot(module_dir, reports, module_name, layers_fp, session) is None:
                log("snapshot review dilewati: isi module berubah sejak lensa di-spawn")
        except (OSError, pl.PlanInputError) as e:
            log(f"snapshot review gagal (ronde berikutnya penuh): {e}")
    return present, discarded


def salvage_lens_set(pl, agg, reports, module_name, *, session, source_fp, multistore,
                     cfg_versions, log, adv_path):
    """Gabung set lensa terbaru sesi ini atas isi LAMA (pl.stale_lens_sets) sebagai review isi
    itu, jadikan snapshot spawn-nya dasar delta, hapus kembaliannya. Tak menimpa review sesi ini
    yang lebih baru dari set itu. Return daftar lensa yang tergabung, atau []."""
    sets = pl.stale_lens_sets(reports, module_name, session, "")
    if not sets:
        return []
    old_fp, newest, files = sets[0]
    existing = read_json_obj(adv_path, "file adversarial")
    reviewed = (existing or {}).get("reviewed")
    try:
        if (isinstance(reviewed, dict) and reviewed.get("session") == session
                and adv_path.stat().st_mtime >= newest):
            return []
    except OSError:
        pass
    payloads = []
    for lens in pl.LENSES:
        data = read_json_obj(Path(files[lens]), f"kembalian lensa {lens}")
        notes = agg.validate_adversarial(data, cfg_versions)
        if notes:
            raise WrapError(f"kembalian lensa {lens} tak lolos 'Bentuk kembalian' "
                            f"({files[lens]}): " + "; ".join(notes) + " — ulangi lensa itu sekali")
        payloads.append(data)
    delta = pl.read_delta(reports, module_name, old_fp)
    result = merge_lenses(existing, payloads, session=session, source_fp=None, layers_fp=old_fp,
                          multistore=multistore, delta=delta, remap=pl.remap_location,
                          module_name=module_name, visual_fp=source_fp, salvaged=True)
    notes = agg.validate_adversarial(result, cfg_versions)
    if notes:
        raise WrapError("hasil gabung Lapis 3 (penyelamatan) tak lolos validasi: "
                        + "; ".join(notes))
    write_json_atomic(adv_path, result)
    for path in files.values():
        Path(path).unlink(missing_ok=True)
    try:
        promoted = pl.promote_spawn_snapshot(reports, module_name, old_fp)
    except OSError:
        promoted = False
    log(f"Lapis 3 diselamatkan: kembalian {', '.join(pl.LENSES)} atas isi saat spawn "
        f"({old_fp[:16]}) digabung sebagai review isi itu"
        + ("; ronde berikutnya delta atas perubahan sesudahnya" if promoted
           else "; snapshot dasar tak terpasang — ronde berikutnya penuh"))
    return list(pl.LENSES)


def visual_step(agg, reports, module_name, *, session, source_fp, cfg_versions, log):
    pending_path = Path(reports) / f"{module_name}-visual-pending.json"
    pending = read_json_obj(pending_path, "visual-pending")
    if pending is None:
        return
    adv_path = Path(reports) / f"{module_name}-adversarial.json"
    existing = read_json_obj(adv_path, "file adversarial")
    result, merged, skipped = merge_visual(existing, pending, session=session,
                                           source_fp=source_fp)
    if merged:
        notes = agg.validate_adversarial(result, cfg_versions)
        if notes:
            raise WrapError(f"visual-pending tak lolos validasi ({pending_path}): "
                            + "; ".join(notes) + " — tak ada yang ditulis")
        write_json_atomic(adv_path, result)
    pending_path.unlink(missing_ok=True)
    log(f"visual-pending: {merged} digabung, {skipped} dibuang (sesi/fingerprint lain); "
        "file pending dihapus")


def _run(cmd, step, log, capture=True):
    log(f"[{step}] {' '.join(str(c) for c in cmd)}")
    r = subprocess.run([str(c) for c in cmd], text=True,
                       stdout=subprocess.PIPE if capture else None)
    if capture and r.stdout:
        sys.stderr.write(r.stdout)
    if r.returncode == 2:
        raise WrapError(f"langkah '{step}' exit 2 (error input) — baca stderr di atas")
    return r.returncode


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    passthrough = []
    if "--" in argv:
        i = argv.index("--")
        argv, passthrough = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description="Wrap-up psm-validate (gabung Lapis 3, visual, "
                                             "merge-only, Lapis 1 kanonik, agregat).",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--reports-dir", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--config")
    ap.add_argument("--multistore", required=True, choices=("ya", "tidak", "none"),
                    help="Keputusan multistore efektif yang diterima lensa (reviewed.multistore)")
    ap.add_argument("--versions", help="Cakupan run (merge-only Lapis 2/5); default semua "
                                       "versi terkonfigurasi")
    ap.add_argument("--lenses-only", action="store_true", help="Hanya gabung Lapis 3")
    ap.add_argument("--inline", action="store_true",
                    help="Fallback inline: gabung lensa yang ada walau belum keempatnya")
    ap.add_argument("--no-docker-layers", action="store_true",
                    help="Lewati visual & merge-only Lapis 2/4/5 (headless berhenti di review dini)")
    ap.add_argument("--release", action="store_true")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--tag-map")
    ap.add_argument("--extra-tag-map")
    ap.add_argument("--rules")
    ap.add_argument("--extra-rules")
    args = ap.parse_args(argv)

    def log(msg):
        print(msg, file=sys.stderr)

    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    agg = _load("ps-aggregate.py", "ps_aggregate")
    fl = pl.fl
    if not pl.valid_session(args.session):
        log(f"error: --session tak valid: {args.session!r}")
        return 2
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        log(f"error: bukan folder: {module_dir}")
        return 2
    try:
        fl.require_config(args.config, args.reports_dir)
        cfg_versions, _b = fl.configured_cells(args.config)
    except fl.CellConfigError as e:
        log(f"error: {e}")
        return 2
    scope = [v.strip() for v in (args.versions or ",".join(cfg_versions)).split(",") if v.strip()]
    outside = [v for v in scope if v not in cfg_versions]
    if outside or not scope:
        log(f"error: --versions {', '.join(outside) or '(kosong)'} bukan versi terkonfigurasi "
            f"({', '.join(cfg_versions)})")
        return 2
    try:
        source_fp = pl.e2e_fingerprint(module_dir, args.reports_dir,
                                       pl.config_extra_modules(args.config))
        layers_fp, layers_manifest = pl.file_manifest(module_dir, args.reports_dir,
                                                      scope="layers")
        # Saklar kelas Lapis 3 (pl.apply_adversarial_shadow) — sama dgn plan, supaya review yang
        # plan pakai ulang tak ditolak di sini.
        shadow_ctx = pl.incremental_context(module_dir, args.reports_dir, args.config,
                                            layers=(layers_fp, layers_manifest))
    except pl.PlanInputError as e:
        log(f"error: {e}")
        return 2
    name, reports = module_dir.name, args.reports_dir
    try:
        merged, discarded = lens_step(pl, agg, reports, name, session=args.session,
                                      source_fp=source_fp, layers_fp=layers_fp,
                                      multistore=args.multistore, cfg_versions=cfg_versions,
                                      inline=args.inline, log=log, module_dir=module_dir)
        if args.lenses_only:
            adv = read_json_obj(Path(reports) / f"{name}-adversarial.json", "file adversarial")
            fs = [f for f in (adv or {}).get("findings") or [] if isinstance(f, dict)]
            print(json.dumps({"merged_lenses": merged, "discarded_lenses": discarded,
                              "adversarial": str(Path(reports) / f"{name}-adversarial.json"),
                              "errors": sum(f.get("severity") == "error" for f in fs),
                              "warnings": sum(f.get("severity") == "warning" for f in fs)}))
            return 0

        src_mtime, src_path = pl.newest_source_mtime(module_dir, reports)
        rel = str(src_path.relative_to(module_dir)) if src_path else None
        release_session = args.session if args.release else None
        adv = pl.adversarial_status(reports, name, scope, src_mtime, rel, layers_fp, args.session,
                                    release_session=release_session, multistore=args.multistore,
                                    shadow_ctx=shadow_ctx)
        if not adv["reuse"]:
            raise WrapError(f"Lapis 3 tak segar untuk isi module sekarang ({adv['reason']}) — "
                            "spawn keempat lensa, tulis kembaliannya ke adversarial.lens_files "
                            "plan, lalu ulangi; agregat tak jalan sebelum lensa digabung")

        if not args.no_docker_layers:
            visual_step(agg, reports, name, session=args.session, source_fp=source_fp,
                        cfg_versions=cfg_versions, log=log)
            rl = _HERE / "ps-run-layer.py"
            base = [sys.executable, rl, "--module", args.module_path, "--reports-dir", reports]
            layers = ["flashlight"]
            if any((module_dir / "tests" / "scenarios").glob("*.json")):
                layers.append("scenario")
            for layer in layers:
                _run([*base[:2], "--layer", layer, *base[2:], "--versions", ",".join(scope),
                      "--merge-only"], f"merge-only {layer}", log)
            _run([*base[:2], "--layer", "e2e", *base[2:],
                  *(["--config", args.config] if args.config else []), "--merge-only"],
                 "merge-only e2e (tampilan)", log)

        ss = pl.ss
        ruleset = ss.ruleset_provenance([args.rules or str(ss.DEFAULT_RULES), args.extra_rules])
        static_path = Path(reports) / f"{name}-static.json"
        st = pl.plan_layer(static_path, cfg_versions, src_mtime, rel,
                           provenance={"kind": "ruleset", **ruleset}, current=layers_fp,
                           release_session=release_session)
        if st["reuse"]:
            log(f"Lapis 1 kanonik segar, dipakai: {static_path}")
        else:
            log(f"Lapis 1 kanonik dipindai ({st['reason']})")
            _run([sys.executable, _HERE / "ps-static-scan.py", args.module_path, "--versions",
                  ",".join(cfg_versions), "--reports-dir", reports, "--session", args.session,
                  *(["--config", args.config] if args.config else []),
                  *(["--rules", args.rules] if args.rules else []),
                  *(["--extra-rules", args.extra_rules] if args.extra_rules else [])],
                 "Lapis 1 kanonik", log)
    except WrapError as e:
        log(f"error: {e}")
        return 2

    cmd = [sys.executable, str(_HERE / "ps-aggregate.py"), "--reports-dir", reports,
           "--module", args.module_path]
    if args.config:
        cmd += ["--config", args.config]
    if args.headless or args.release:
        cmd += ["--session", args.session]
    if args.release:
        cmd.append("--release")
    for flag, val in (("--tag-map", args.tag_map), ("--extra-tag-map", args.extra_tag_map)):
        if val:
            cmd += [flag, val]
    cmd += passthrough
    log(f"[agregat] {' '.join(cmd)}")
    r = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    sys.stderr.write(r.stderr or "")
    if r.stdout:
        sys.stdout.write(r.stdout)  # agregat ber-`-o -` / stdout: diteruskan apa adanya
    verdict = next((ln.split("ditulis:", 1)[1].strip() for ln in (r.stderr or "").splitlines()
                    if ln.startswith("ditulis:")), None)
    print(json.dumps({"verdict": verdict, "aggregate_exit": r.returncode}))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
