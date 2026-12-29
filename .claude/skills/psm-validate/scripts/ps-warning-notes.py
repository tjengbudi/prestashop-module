#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Seksi `## Warning validate` rencana skill pemanggil, dicetak dari vonis psm-validate.

Kenapa ada: seksi itu dulu ditulis tangan dan diakumulasi per id — id lama dipertahankan, yang
hilang ditandai "(tak muncul lagi)". Lensa Lapis 3 memberi id baru untuk cacat yang sama di tiap
run, jadi daftarnya membengkak dan tandanya menyesatkan (bankwire 2026-12-23: 30 dari 31 baris
ditandai hilang padahal cacatnya masih ada, 26 baris baru ditambahkan). Sekarang seksi itu =
daftar warning VONIS TERAKHIR, diganti utuh tiap validate. Riwayatnya ada di file vonis
berstempel waktu dan di git.

Pemakaian (rute warning: references/failure-routing.md > Warning):
  uv run scripts/ps-warning-notes.py <module-path> --reports-dir <dir>
      [--verdict <path>]        # default: vonis terbaru <module>-YYYYMMDD-HHMMSS.json
      [--plan <rencana.md>]     # ganti seksi itu di file ini (dibuat di akhir bila belum ada)

Tanpa --plan: seksi dicetak ke stdout. Dengan --plan: stdout satu baris JSON
{"plan", "verdict", "warnings", "previous", "replaced", "written"} (`replaced` false = seksi baru
ditambahkan). `previous` = the warning count of the section that was there (null = none): the trend
that the summary names, since repairing warnings tends to bring new ones (prestawp 2026-12-29:
7 -> 5 -> 7 -> 4 over four full validations).

A verdict in which Layer 3 did not run (`layers_run.adversarial` false: no Docker-less runner
review, a snapshot verdict, lenses skipped) holds none of the review's warnings. Replacing the
section from it would erase a backlog that is still valid, so with --plan nothing is written:
`written` false plus a `reason`, exit 0. The section keeps the list of the last full verdict.

Bentuk seksi — baris pertama sesudah judul adalah penanda mesin, lalu satu baris per warning
(unik per lapis + id; versi disebut hanya bila tak semua versi vonis memuatnya):
  ## Warning validate
  <!-- psm:warning-validate verdict=<file> ready=<true|false> warnings=<N> -->
  - `<id>` — `<lokasi>` — <kalimat pertama pesannya> (<lapis>[; <versi>, ...])

Exit: 0; 2 input salah (module, vonis, atau rencana tak ada / tak terbaca).
"""
import argparse
import json
import re
import sys
from pathlib import Path

SECTION_TITLE = "Warning validate"
HEADING_RE = re.compile(r"^## " + re.escape(SECTION_TITLE) + r"\s*$")
H2_RE = re.compile(r"^## \S")
MARKER_RE = re.compile(r"<!-- psm:warning-validate [^>]*\bwarnings=(\d+)")
LAYER_ORDER = ("static", "flashlight", "adversarial", "e2e", "scenario")
SENTENCE_CAP = 240
VERDICT_NAME = r"-\d{8}-\d{6}\.json$"


def latest_verdict(reports_dir, module_name):
    pat = re.compile(rf"^{re.escape(module_name)}{VERDICT_NAME}")
    found = sorted(p for p in Path(reports_dir).glob(f"{module_name}-*.json") if pat.match(p.name))
    return found[-1] if found else None


def first_sentence(message):
    """Kalimat pertama pesan, satu baris. Titik di dalam nama file/versi (`a.php`, `1.0.8`) bukan
    akhir kalimat: batasnya titik/tanda tanya/seru yang diikuti spasi atau akhir teks."""
    text = " ".join(str(message or "").split())
    m = re.search(r"[.!?](?=\s|$)", text)
    out = text[:m.end()] if m else text
    return out if len(out) <= SENTENCE_CAP else out[:SENTENCE_CAP - 1].rstrip() + "…"


def collect(verdict):
    """[{source, id, location, message, versions}] warning vonis, unik per (lapis, id), terurut
    lapis lalu id. -> (daftar, semua versi vonis)."""
    versions = verdict.get("versions")
    if not isinstance(versions, dict):
        raise ValueError("vonis tanpa `versions` (bukan keluaran ps-aggregate)")
    seen = {}
    for ver, meta in versions.items():
        layers = meta.get("layers") if isinstance(meta, dict) else None
        for layer in (layers or {}).values():
            for f in (layer.get("findings") if isinstance(layer, dict) else None) or []:
                if not isinstance(f, dict) or f.get("severity") != "warning":
                    continue
                key = (str(f.get("source") or ""), str(f.get("id") or ""))
                entry = seen.setdefault(key, {"source": key[0], "id": key[1],
                                              "location": str(f.get("location") or ""),
                                              "message": f.get("message"), "versions": []})
                if ver not in entry["versions"]:
                    entry["versions"].append(ver)

    def order(e):
        rank = LAYER_ORDER.index(e["source"]) if e["source"] in LAYER_ORDER else len(LAYER_ORDER)
        return rank, e["source"], e["id"]

    return sorted(seen.values(), key=order), list(versions)


def render(verdict, verdict_name):
    warnings, all_versions = collect(verdict)
    ready = "true" if verdict.get("ready") is True else "false"
    lines = [f"## {SECTION_TITLE}",
             f"<!-- psm:warning-validate verdict={verdict_name} ready={ready} warnings={len(warnings)} -->"]
    for w in warnings:
        tail = w["source"] or "?"
        if len(w["versions"]) != len(all_versions):
            tail += "; " + ", ".join(w["versions"])
        location = f"`{w['location']}`" if w["location"] else "-"
        lines.append(f"- `{w['id']}` — {location} — {first_sentence(w['message'])} ({tail})")
    return lines, len(warnings)


def replace_section(text, section_lines):
    """-> (teks baru, seksi lama ada?). Seksi = dari judulnya sampai sebelum '## ' berikutnya."""
    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if HEADING_RE.match(ln)), None)
    if start is None:
        body = lines[:]
        while body and not body[-1].strip():
            body.pop()
        out = body + ([""] if body else []) + section_lines
        return eol.join(out) + eol, False
    end = next((i for i in range(start + 1, len(lines)) if H2_RE.match(lines[i])), len(lines))
    tail = lines[end:]
    out = lines[:start] + section_lines + ([""] + tail if tail else [])
    return eol.join(out) + eol, True


def previous_count(text):
    """Warning count in the marker of the section now in the plan; None = no section or marker."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if HEADING_RE.match(ln)), None)
    m = MARKER_RE.match(lines[start + 1]) if start is not None and start + 1 < len(lines) else None
    return int(m.group(1)) if m else None


def main(argv=None):
    doc = __doc__ or ""
    ap = argparse.ArgumentParser(description=doc.split("\n\n")[0], epilog=doc,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module")
    ap.add_argument("--reports-dir", required=True)
    ap.add_argument("--verdict")
    ap.add_argument("--plan")
    args = ap.parse_args(argv)
    module_dir = Path(args.module).resolve()
    if not module_dir.is_dir():
        print(f"error: module tak ada: {args.module}", file=sys.stderr)
        return 2
    verdict_path = (Path(args.verdict) if args.verdict
                    else latest_verdict(args.reports_dir, module_dir.name))
    if verdict_path is None or not verdict_path.is_file():
        print(f"error: vonis {module_dir.name} tak ada di {args.reports_dir} — jalankan psm-validate",
              file=sys.stderr)
        return 2
    try:
        verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
        if not isinstance(verdict, dict):
            raise ValueError("vonis bukan objek JSON")
        section, count = render(verdict, verdict_path.name)
    except (OSError, ValueError) as e:
        print(f"error: {verdict_path}: {e}", file=sys.stderr)
        return 2
    if not args.plan:
        sys.stdout.write("\n".join(section) + "\n")
        return 0
    plan = Path(args.plan)
    if not plan.is_file():
        print(f"error: rencana tak ada: {args.plan}", file=sys.stderr)
        return 2
    raw = plan.read_bytes().decode("utf-8", errors="surrogateescape")
    previous = previous_count(raw)
    layers_run = verdict.get("layers_run")
    if ((isinstance(layers_run, dict) and layers_run.get("adversarial") is False)
            or "adversarial" in (verdict.get("skipped_by_design") or [])):
        print(json.dumps({"plan": str(plan), "verdict": str(verdict_path), "warnings": count,
                          "previous": previous, "replaced": False, "written": False,
                          "reason": "Layer 3 did not run in this verdict; the section keeps the "
                                    "warnings of the last full verdict"}, ensure_ascii=False))
        return 0
    new_text, replaced = replace_section(raw, section)
    plan.write_bytes(new_text.encode("utf-8", errors="surrogateescape"))
    print(json.dumps({"plan": str(plan), "verdict": str(verdict_path), "warnings": count,
                      "previous": previous, "replaced": replaced, "written": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
