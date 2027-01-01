#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Pra-pass: putuskan lapis mana yang boleh dipakai-ulang dan mana yang harus dijalankan ulang.

Deterministik: input sama -> keputusan sama. Menjawab satu pertanyaan yang punya satu
jawaban benar — apakah `<reports>/<module>-<lapis>.json` masih mewakili module dan
cakupan versi yang diminta SEKARANG?

Sebuah file lapis boleh dipakai ulang HANYA bila ketiganya benar:
  1. file itu ada dan terbaca sebagai JSON,
  2. ISI module sama dgn saat bukti diproduksi: tiap versi bercap `evidence.source_fingerprint`
     == fingerprint cakupan "layers" sekarang (dokumentasi & tests/e2e/ tak dihitung). File
     lapis tanpa cap (lama, atau adversarial) jatuh ke aturan mtime lama: mtime-nya LEBIH BARU
     dari file termuda di source module (vendor/ diabaikan),
  3. cakupan versinya memuat semua versi yang diminta.
Selain itu -> rerun, dengan alasan yang bisa dibaca manusia. `--release` (gerbang rilis, dari
nol) menambah syarat ke-4: bukti diproduksi di `--session` ini (release_gate_reason), dan sel
E2E hanya dinilai dari record sesi ini (release_view).

Lapis 4 (E2E) TIDAK lagi dinilai lewat file lapis: buktinya histori append-only per SEL
(versi, browser) `<reports>/<module>-e2e-<ver>-<browser>.jsonl`, dinilai per sel atas
`source_fingerprint` + tag image (cell-contract.md > Evidence record / State, freshness,
gate-grade / Plan). Himpunan sel wajib = psm_target_versions x psm_e2e_browsers dari
--config (bukan --versions). Fungsi bukti E2E di modul ini (source_fingerprint, history_path,
read_history, append_record, derive_state, record_state, is_fresh, is_gate_grade,
is_passing_gate_grade, has_passing_evidence, is_failing, is_not_gradeable, cell_reason,
plan_e2e_cells, derive_e2e_step) dipakai ulang ps-run-layer & ps-aggregate — nama & bentuknya
stabil.

Tier E2E (CAP-1, cell-contract.md > Plan; tier-matrix.md): skrip ini PEMILIK urutan tier.
`derive_e2e_step` (murni, tanpa I/O) menurunkan langkah dari histori sel, yang pertama cocok
menang: `done`, `blocked-not-gradeable`, `blocked-infra`, `gate` (tier 1), `cold-version`,
`cold-canary`, `focus` (tier 0); lalu filter cakupan run `--versions` x `--browsers` (keduanya
cakupan saja; absen -> --config, else default skrip) — langkah ber-tier yang tersaring kosong
jadi `blocked-by-scope`. Kedua mode memancarkan `e2e_step`, `e2e_tier`, `e2e_focus_cell`,
`e2e_focus_recorded_failure`, `e2e_next_cells`, `e2e_required_cells`, `e2e_cells_arg` (nilai
`ps-run-layer.py --cells`), `e2e_blocked_causes`, `e2e_scenarios`, `e2e_warm`, bila hanya spec E2E
yang berubah `e2e_scenario_reuse` (+ `e2e_scenario_reuse_skipped`; perintahnya `--scenario-reuse`), dan
`phase1_reuse`; mode `--per-version` juga `per_version[V].phase1_reuse`/`clean` (Lapis 1/2/5
V dinilai lewat fungsi lapis ps-aggregate, dimuat malas). Orkestrator menjalankan PERSIS
`e2e_cells_arg` dgn `--tier <e2e_tier>`, tak pernah memilih tier dgn judgment. Canary
`psm_e2e_canary` dinormalisasi `fl.normalize_canary` (salah bentuk = exit 2). Tier 0 menguji
GRUP canary = semua browser terkonfigurasi versi canary (`cold-canary` = sel grup itu yang belum
berbukti lulus, satu container per sel, serentak); `gate` (tier 1) baru turun bila seluruh grup
canary berbukti lulus (atau not-gradeable) dan tak ada sel gagal, jadi tier 1 = versi lain saja.

Orkestrator (additif, mode `--per-version`): `adversarial` = reuse Lapis 3 kanonik (+ cek
`reviewed.multistore` bila `--multistore`), `pending_lenses`, `lens_files`, `lens_index_files`
(indeks per lensa, ps-lens-index.py; dibuat lewat `next_commands.lens_index` bila spawn), `spawn`,
`mode` (`delta` = tinjau diff sejak review terakhir — sesi ini, atau sesi lain yang baru:
`delta.cross_session` — `delta.diff_path` + hunk; `full` + `delta_reason`); dan
`next_commands` = baris perintah persis langkah berikutnya (plan ulang dgn `--host`, Lapis 1
satu pass, Lapis 2/5 versi tuan rumah & versi lain + `ps-watch.py`, langkah E2E, gabung lensa,
wrap-up). `--headless` membuang flag interaktif-saja dari perintah itu. Satu panggilan plan
cakupan-run per iterasi cukup (run-phases.md > Plan cakupan-run dan `next_commands`).

Sesi: `--new-session` mencetak token acak [a-z0-9]{16} (flag lain apa pun = exit 2);
selain itu `--session <token>` wajib (absen/salah bentuk = exit 2); dipakai langkah
`blocked-infra` dan `e2e_warm` (record sesi ini).

Kenapa skrip, bukan prompt: menghitung mtime rekursif, menstat empat file, dan
membandingkan himpunan versi tiap run adalah kerja mekanis yang mahal diulang dan
berbahaya bila salah — file lapis basi membuat vonis mengklaim coverage atas kode yang
sudah berubah, dan ps-aggregate tak bisa mendeteksinya (ia percaya JSON yang disodorkan).
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

LAYERS = ("static", "flashlight", "adversarial", "e2e", "scenario")
# Lapis yang PUNYA bentuk per-versi. flashlight/e2e dijalankan & disatukan ps-run-layer.py;
# static ditulis per-versi oleh pemanggil lewat -o. `adversarial` sengaja TAK di sini: ia
# satu review lintas-versi di Fase 2 (ps-run-layer menolaknya, agregat cuma baca kanonik).
PER_VERSION_LAYERS = ("static", "flashlight", "e2e", "scenario")

# Default kanonik psm_reports_dir, bentuk TANPA token (relatif cwd project). SKILL.md
# menjanjikan "resolver absen -> lanjut dengan default kanonik skrip", tapi --reports-dir
# dulu required=True tanpa default -> janji itu tak bisa ditepati & satu-satunya bentuk
# tertulis yang dilihat model ber-token ({project-root}/...). Nilai TANPA token supaya tak
# jadi bahan token tak-terekspansi; dikunci ke PSM_DEFAULTS['psm_reports_dir'] via test drift.
DEFAULT_REPORTS_DIR = "_bmad-output/psm-validate"

# "Folder mana yang bukan source module" hanya boleh punya SATU definisi — dua
# implementasi berbeda (substring vs komponen path) pernah sama-sama salah &
# gagal ke arah tak aman. Pakai-ulang dari ps-static-scan (impor by-path karena
# nama file ber-tanda-hubung), pola yang sama dgn ps-e2e-run -> ps-flashlight-run.
def load_sibling(path, name):
    """Muat skrip sibling by-path. Gagal = exit 2 berpesan, bukan traceback telanjang.

    `assert spec and spec.loader` tak menjaga apa pun: spec_from_file_location tetap
    mengembalikan spec sah untuk path yang tak ada, jadi kegagalannya jatuh di exec_module
    sebagai traceback mentah. Folder scripts/ yang disalin sebagian adalah skenario nyata
    (SKILL.md sendiri mengantisipasi salinan tanpa resolver).
    """
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if not (spec and spec.loader):
            raise ImportError(f"spec tak terbentuk untuk {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (OSError, ImportError, SyntaxError) as e:
        print(f"error: skrip sibling tak bisa dimuat: {Path(path).name} ({e})", file=sys.stderr)
        print("skrip psm-validate saling bergantung — salin folder scripts/ utuh", file=sys.stderr)
        sys.exit(2)


ss = load_sibling(Path(__file__).resolve().parent / "ps-static-scan.py", "ps_static_scan")
fl = load_sibling(Path(__file__).resolve().parent / "ps-flashlight-run.py", "ps_flashlight_run")


class PlanInputError(Exception):
    """Input/IO yang membuat vonis mustahil (stat sumber, baca/tulis histori). CLI: exit 2.

    Pesannya selalu menyebut path pemicunya.
    """


def is_bookkeeping_name(name):
    """File catatan di AKAR module yang ditulis skill saudara & tak pernah dimuat PrestaShop.

    Hanya berlaku untuk entri top-level: `.psm-*` (mis. `.psm-develop-plan.json`) dan
    `.memlog.md`. Menulisnya tak boleh membasikan bukti lapis mana pun.
    """
    return name.startswith(".psm-") or name == ".memlog.md"


def _reports_rel(root_real, reports_dir):
    """Posisi folder laporan relatif akar module (keduanya realpath).

    None = di luar module (atau tak disebut); "" = SAMA dengan akar module; selain itu path
    relatif POSIX folder laporan yang terletak tegas DI DALAM module.
    """
    if not reports_dir:
        return None
    rep = os.path.realpath(reports_dir)
    if rep == root_real:
        return ""
    rel = os.path.relpath(rep, root_real)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
        return None
    return Path(rel).as_posix()


def newest_source_mtime(module_dir, reports_dir=None):
    """mtime file termuda di source module. Return (mtime, path) — (0.0, None) bila kosong.

    Dilewati: `ss.is_skipped` (vendor/, node_modules/, .git/ — dan penghapusan tetap tak
    membasikan Lapis 1/2/5), file catatan top-level (is_bookkeeping_name), dan `reports_dir`
    bila ia tegas di dalam module — jadi menulis laporan tak membasikan lapis mana pun.
    """
    newest, where = 0.0, None
    module_dir = Path(module_dir)
    skip_rel = _reports_rel(os.path.realpath(module_dir), reports_dir)
    for p in module_dir.rglob("*"):
        if not p.is_file() or ss.is_skipped(p, module_dir):
            continue
        rel = p.relative_to(module_dir)
        if len(rel.parts) == 1 and is_bookkeeping_name(rel.name):
            continue
        if skip_rel and (rel.as_posix() + "/").startswith(skip_rel + "/"):
            continue
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if m > newest:
            newest, where = m, p
    return newest, where


# Cakupan fingerprint (cell-contract.md > Fresh). Satu fungsi, dua cakupan:
#   "e2e"    — bukti Lapis 4 (histori sel), ps-run-layer & agregat: semua file yang di-install,
#              termasuk spec tests/e2e (spec = apa yang diuji Lapis 4).
#   "layers" — cap bukti Lapis 1/2/5 (`evidence` per versi): sama, MINUS tests/e2e/ — spec E2E
#              tak pernah dimuat PHP, scanner, phpstan maupun skenario kondisi-rusak.
# Dokumentasi (DOC_SUFFIXES, di folder mana pun) keluar dari KEDUANYA: PrestaShop tak pernah
# memuatnya, jadi menyunting README tak boleh membuang bukti apa pun.
FINGERPRINT_SCOPES = ("e2e", "layers")
DOC_SUFFIXES = (".md", ".markdown", ".rst")
E2E_SPEC_DIR = "tests/e2e"


def is_doc_file(name):
    """True bila nama file = dokumentasi yang tak pernah dimuat PrestaShop (DOC_SUFFIXES)."""
    return name.lower().endswith(DOC_SUFFIXES)


def _file_digest(path):
    """SHA-256 isi file. Lenyap -> None (dilewati pemanggil); error baca lain -> PlanInputError."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise PlanInputError(f"file module tak terbaca: {path} ({e})") from None
    return h.hexdigest()


def source_fingerprint(module_dir, reports_dir=None, scope="e2e"):
    """Lihat _manifest_entries; fingerprint = SHA-256 atas daftar entri terurut."""
    return _fingerprint_of(_manifest_entries(module_dir, reports_dir, scope))


def e2e_fingerprint(module_dir, reports_dir=None, extra_modules=None):
    """Fingerprint bukti Lapis 4: source module (scope e2e) + sidik tiap module PENDAMPING.

    Pendamping (`psm_e2e_extra_modules`) tinggal di repo lain, jadi walk module yang diuji tak
    pernah melihatnya, padahal perilaku yang dibuktikan spec `requires_modules` dihasilkan
    olehnya: bankwire berubah = bukti E2E basi. `extra_modules` = keluaran
    fl.parse_extra_modules ([{name, path}]). Tanpa pendamping = source_fingerprint apa adanya,
    jadi bukti project lain tak ikut basi oleh fitur ini."""
    base = source_fingerprint(module_dir, reports_dir)
    if not extra_modules:
        return base
    parts = [["module", "", base]] + [
        ["extra", e["name"], source_fingerprint(e["path"], scope="layers")]
        for e in sorted(extra_modules, key=lambda e: e["name"])]
    return _fingerprint_of(parts)


def e2e_code_fingerprint(module_dir, reports_dir=None, extra_modules=None, classes=None):
    """Seperti e2e_fingerprint, MINUS file kelas yang tak membasikan Lapis 4 (e2e_inert_classes).

    Dicatat di tiap rekaman sel (`code_fingerprint`) di samping `source_fingerprint`: dua
    rekaman ber-code_fingerprint sama berbeda paling banyak di file kelas itu, jadi bukti E2E-nya
    setara — dipakai plan/agregat lewat incremental_e2e_view hanya bila kelasnya dinyalakan.
    Tanpa kelas inert = e2e_fingerprint apa adanya. Kelas dibaca dari assets/change-classes.json
    bila `classes` None."""
    classes = load_change_classes() if classes is None else classes
    inert = e2e_inert_classes(classes)
    if not inert:
        return e2e_fingerprint(module_dir, reports_dir, extra_modules)
    skip = lambda rel: classify_file(rel, classes) in inert  # noqa: E731
    base = _fingerprint_of(_manifest_entries(module_dir, reports_dir, "e2e", skip_file=skip))
    if not extra_modules:
        return base
    parts = [["module", "", base]] + [
        ["extra", e["name"], source_fingerprint(e["path"], scope="layers")]
        for e in sorted(extra_modules, key=lambda e: e["name"])]
    return _fingerprint_of(parts)


def e2e_spec_split(module_dir, reports_dir=None, extra_modules=None, classes=None):
    """(spec_files, spec_free_fingerprint) of the module as it is now.

    `spec_files` = {file name: short content hash} of the specs in `tests/e2e/*.json`;
    `spec_free_fingerprint` = the E2E fingerprint without those specs and without the classes that
    never make Layer 4 stale. Every history record carries both, so a later run knows which specs
    changed and that nothing else did (ps-e2e-parts.reuse_subset)."""
    classes = load_change_classes() if classes is None else classes
    inert = e2e_inert_classes(classes)
    parts = e2e_parts()
    files = {}

    def skip(rel):
        return bool(inert) and classify_file(rel, classes) in inert
    entries = _manifest_entries(module_dir, reports_dir, "e2e", skip_file=skip)
    rest = []
    for entry in entries:
        if parts.is_e2e_spec(entry[0]):
            files[entry[0][len(parts.E2E_SPEC_DIR):]] = str(entry[2])[:16]
        else:
            rest.append(entry)
    base = _fingerprint_of(rest)
    if extra_modules:
        base = _fingerprint_of([["module", "", base]] + [
            ["extra", e["name"], source_fingerprint(e["path"], scope="layers")]
            for e in sorted(extra_modules, key=lambda e: e["name"])])
    return files, base


_parts = None


def e2e_parts():
    """ps-e2e-parts.py (split and partial rerun of Layer 4), loaded once by path."""
    global _parts
    if _parts is None:
        spec = importlib.util.spec_from_file_location(
            "ps_e2e_parts", Path(__file__).resolve().parent / "ps-e2e-parts.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _parts = mod
    return _parts


def e2e_reuse_subset(records, authored, spec_files, spec_free_fp, image_tag):
    """One owner for plan and runner of "which specs must run again" for one cell."""
    parts = e2e_parts()
    return parts.reuse_subset(records, authored, spec_files, spec_free_fp, image_tag,
                              lambda r: record_state(r)["conclusive"],
                              known=parts.known_seconds(records))


def plan_e2e_reuse(histories, cells, authored, spec_files, spec_free_fp, tag_map):
    """{cell: {run, reuse, changed, from_fingerprint, from_started_at}} for the cells of this step
    that need only a partial run, and {cell: why} for the others."""
    use, skipped = {}, {}
    for cell in cells:
        records, _tail = _history_entry(histories.get(cell))
        sub, why = e2e_reuse_subset(records, authored, spec_files, spec_free_fp,
                                    fl.resolve_tag(tag_map, split_cell(cell)[0]))
        if sub is None:
            skipped[cell] = why
        else:
            use[cell] = {"run": len(sub["run"]), "reuse": len(sub["reuse"]),
                         "changed": sub["changed"][:20],
                         "from_fingerprint": sub["from_fingerprint"],
                         "from_started_at": sub["from_started_at"]}
    return use, skipped


def e2e_browser_mode(config_path):
    """psm_e2e_browser_mode dari --config: `shared` atau (default/absen/tak terbaca) `isolated` —
    menentukan nama log kemajuan E2E: per versi (shared) atau per SEL (isolated,
    ps-run-layer.e2e_progress_file). Validasi ketatnya milik ps-run-layer."""
    try:
        cfg = json.loads(Path(config_path).read_text(encoding="utf-8")) if config_path else {}
    except (OSError, json.JSONDecodeError):
        return "isolated"
    mode = cfg.get("psm_e2e_browser_mode") if isinstance(cfg, dict) else None
    return "shared" if str(mode or "").strip() == "shared" else "isolated"


def non_evidence_e2e_files(reports_dir, module_name):
    """`<module>-e2e-*.json` di reports dir: BUKAN bukti (format lama per-versi / output -o ad-hoc;
    agregat tak membacanya — bukti Lapis 4 = histori `<module>-e2e-<ver>-<browser>.jsonl`,
    tampilan = `<module>-e2e.json`). pengiriman 2026-12-15: `-e2e-9.1.json` 24 Nov (12 temuan
    lama) dibaca tiga kali sebagai hasil run, ~7 menit."""
    try:
        return sorted(f.name for f in Path(reports_dir).glob(f"{module_name}-e2e-*.json")
                      if f.is_file())
    except OSError:
        return []


def git_dirty(path):
    """`git status --porcelain` atas `path` (path relatif akar repo) -> [baris], atau None bila
    bukan repo / git tak ada. Best-effort."""
    try:
        cp = subprocess.run(["git", "-C", str(path), "status", "--porcelain",
                             "--untracked-files=all", "--", "."],
                            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    return [ln for ln in cp.stdout.splitlines() if ln.strip()]


def session_start_path(reports_dir, module_name):
    return Path(reports_dir) / f"{module_name}-session-start.json"


def record_session_start(reports_dir, module_name, module_dir, session):
    """Plan PERTAMA sebuah sesi mencatat keadaan worktree module (`git status`) sebelum sesi
    menyentuh apa pun -> dict yang tersimpan. paymentconfirmation 2026-12-15: tambalan sesi lain
    yang belum di-commit ikut masuk commit sesi ini atas namanya. ps-wrap-up memakai catatan ini
    untuk `commit_scope` (berubah sesi ini vs sudah kotor sebelum sesi)."""
    path = session_start_path(reports_dir, module_name)
    try:
        cur = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(cur, dict) and cur.get("session") == session:
            return cur
    except (OSError, json.JSONDecodeError):
        pass
    rec = {"session": session,
           "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "git_dirty": git_dirty(module_dir)}
    try:
        path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    except OSError:
        pass
    return rec


PROJECT_CONFIG_FILES = ("config.toml", "custom/config.toml", "custom/config.user.toml")  # masukan resolve-psm-config.py


def stale_config_note(config_path, module_path=None):
    """Alasan berhenti bila file config BMad project (PROJECT_CONFIG_FILES) lebih baru dari salinan
    `--config` (psm-config.json) -> None bila segar/tak terlacak. Dulu hanya peringatan, dan plan
    tetap memberi perintah untuk setelan lama (versi target yang sudah dipersempit tetap divalidasi
    penuh). whatsappchat 2026-12-15:
    psm_incremental_classes diaktifkan 14:01, sesi terus memakai psm-config.json 12:19 -> kelas
    baru tak pernah berlaku. Project = leluhur pertama (dari --config, lalu module) yang punya
    `_bmad/config.toml`."""
    if not config_path:
        return None
    cfg = Path(config_path)
    try:
        cfg_mtime = cfg.stat().st_mtime
    except OSError:
        return None
    root = fl.find_project_root(cfg.resolve().parent, module_path)
    if root is None:
        return None
    newer = [(f, (root / "_bmad" / f).stat().st_mtime) for f in PROJECT_CONFIG_FILES
             if (root / "_bmad" / f).is_file()
             and (root / "_bmad" / f).stat().st_mtime > cfg_mtime + 1]
    if not newer:
        return None
    when = lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
    files = ", ".join(f"_bmad/{f} ({when(t)})" for f, t in newer)
    maker = Path(__file__).resolve().parent / "ps-run-config.py"
    return (f"error: config project berubah sesudah {cfg} dibuat ({when(cfg_mtime)}): "
            f"{files} — setelan barunya belum berlaku di salinan itu. Buat ulang dulu: uv run {maker} "
            f"--project-root {root} --out {cfg} (tambah --versions/--browsers/--confirmed-by yang "
            f"sama bila salinan ini dibuat dengan flag itu)")


def config_extra_modules(config_path):
    """Module pendamping dari JSON --config (psm_e2e_extra_modules) -> [{name, path}].
    Folder tak ada / config tak terbaca = PlanInputError (exit 2)."""
    if not config_path:
        return []
    try:
        cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PlanInputError(f"gagal baca --config {config_path}: {e}") from None
    raw = cfg.get("psm_e2e_extra_modules") if isinstance(cfg, dict) else None
    extras, err = fl.parse_extra_modules(raw)
    if err:
        raise PlanInputError(f"psm_e2e_extra_modules: {err}")
    return extras


def _fingerprint_of(entries):
    payload = json.dumps(sorted(entries), separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def file_manifest(module_dir, reports_dir=None, scope="layers"):
    """(fingerprint, {path relatif: "<jenis>:<nilai>"}) — satu walk, dua hasil.

    Manifest = isi yang SAMA dengan yang di-hash fingerprint, per file, supaya mode bayangan
    tahu file MANA yang berubah sejak bukti diproduksi (bukan cuma "ada yang berubah").
    """
    entries = _manifest_entries(module_dir, reports_dir, scope)
    return _fingerprint_of(entries), {rel: f"{kind}:{val}" for rel, kind, val in entries}


def _manifest_entries(module_dir, reports_dir=None, scope="e2e", skip_file=None):
    """SHA-256 (hex) atas daftar terurut (path relatif, jenis, hash ISI) tiap file module.

    Satu-satunya definisi "source sama" — plan, runner, agregat dan ps-static-scan memanggil
    ini. ISI, bukan (size, mtime): menyentuh file tanpa mengubahnya (git checkout, editor yang
    menyimpan ulang, cp) tak membasikan bukti; mengubah satu byte, menambah, menghapus atau
    me-rename file selalu membasikan. Akar diresolve realpath, lalu di-walk dengan lstat tanpa
    pernah mengikuti symlink di bawahnya (symlink dicatat dgn target `readlink`-nya, tak
    dimasuki). Dikecualikan: `.git` top-level, file catatan top-level (is_bookkeeping_name),
    `reports_dir` bila tegas di dalam module, dan dokumentasi (is_doc_file) di mana pun.
    vendor/, node_modules/ TERMASUK (install menyalin seluruh folder). `scope` (lihat
    FINGERPRINT_SCOPES): "layers" juga mengecualikan `tests/e2e/`. `skip_file(rel)` -> True =
    file itu dilewati juga (e2e_code_fingerprint: file kelas yang tak membasikan Lapis 4).

    Entri yang lenyap selama walk dilewati; error stat/baca lain -> PlanInputError (exit 2) yang
    menyebut path-nya. `reports_dir` == akar module juga PlanInputError.
    """
    if scope not in FINGERPRINT_SCOPES:
        raise ValueError(f"scope fingerprint tak dikenal: {scope!r}")
    root = os.path.realpath(module_dir)
    try:
        st_root = os.lstat(root)
    except OSError as e:
        raise PlanInputError(f"akar module tak bisa di-stat: {root} ({e})") from None
    if not stat.S_ISDIR(st_root.st_mode):
        raise PlanInputError(f"akar module bukan folder: {root}")
    skip_rel = _reports_rel(root, reports_dir)
    if skip_rel == "":
        raise PlanInputError(f"folder laporan sama dengan akar module: {root} — "
                             "psm_reports_dir harus di luar module atau di sub-foldernya")
    skip_dirs = {skip_rel} if skip_rel else set()
    if scope == "layers":
        skip_dirs.add(E2E_SPEC_DIR)
    entries = []
    stack = [(root, "")]
    while stack:
        abs_dir, rel_dir = stack.pop()
        try:
            with os.scandir(abs_dir) as it:
                children = list(it)
        except FileNotFoundError:
            if not rel_dir:
                raise PlanInputError(f"akar module lenyap: {root}") from None
            continue
        except OSError as e:
            raise PlanInputError(f"folder module tak terbaca: {abs_dir} ({e})") from None
        for ent in children:
            rel = f"{rel_dir}/{ent.name}" if rel_dir else ent.name
            if not rel_dir and ent.name == ".git":
                continue
            try:
                st = ent.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            except OSError as e:
                raise PlanInputError(f"file module tak bisa di-stat: {ent.path} ({e})") from None
            if stat.S_ISDIR(st.st_mode):
                if rel not in skip_dirs:
                    stack.append((ent.path, rel))
                continue
            if not rel_dir and is_bookkeeping_name(ent.name):
                continue
            if is_doc_file(ent.name):
                continue
            if skip_file is not None and skip_file(rel):
                continue
            if stat.S_ISLNK(st.st_mode):
                try:
                    entries.append([rel, "l", os.readlink(ent.path)])
                except FileNotFoundError:
                    continue
                except OSError as e:
                    raise PlanInputError(f"symlink module tak terbaca: {ent.path} ({e})") from None
            elif stat.S_ISREG(st.st_mode):
                digest = _file_digest(ent.path)
                if digest is not None:
                    entries.append([rel, "f", digest])
            else:
                entries.append([rel, "o", stat.S_IFMT(st.st_mode)])
    return entries


def evidence_stamp(fingerprint, session):
    """Cap bukti satu versi di file lapis 1/2/5: `versions[ver].evidence`.

    `source_fingerprint` = fingerprint cakupan "layers" yang dihitung SEBELUM lapis jalan;
    `session` = token sesi validasi (None bila dipanggil di luar psm-validate). Dibaca plan_layer
    (kesegaran berbasis isi) dan gerbang rilis (sesi).
    """
    return {"source_fingerprint": fingerprint, "session": session}


def stamp_versions(payload, fingerprint, session):
    """Pasang evidence_stamp di tiap entri `versions` payload (in place). Payload tanpa versi:
    tak ada yang dicap (lapis skipped)."""
    vers = payload.get("versions") if isinstance(payload, dict) else None
    if isinstance(vers, dict):
        for entry in vers.values():
            if isinstance(entry, dict):
                entry["evidence"] = evidence_stamp(fingerprint, session)
    return payload


# --- Mode bayangan (run-phases.md > Mode bayangan) -------------------------------------
# Manifest tiap fingerprint "layers" yang pernah mencap bukti disimpan supaya plan bisa
# menurunkan file yang berubah sejak bukti itu. Kelas perubahan (assets/change-classes.json)
# menyatakan lapis mana yang AKAN dipakai ulang bila hanya kelas itu yang berubah; plan
# mencetak keputusan itu (`shadow`), run tetap penuh, dan ps-run-layer mencatat apakah hasil
# run penuh sama dgn bukti yang akan dipakai ulang (`<module>-shadow.jsonl`). Kelas baru
# benar-benar melewati rerun setelah Budi menyalakannya di psm_incremental_classes.
DEFAULT_CHANGE_CLASSES = Path(__file__).resolve().parent.parent / "assets" / "change-classes.json"
CLASS_LAYERS = ("static", "flashlight", "adversarial", "scenario", "e2e")
# Lapis yang bayangannya DIUKUR (event match/miss dari run penuh). Lapis 3 & 4 mengikuti saklar
# kelas yang sama tanpa ukuran sendiri (change-classes.json > _meta).
SHADOW_LAYERS = ("flashlight", "scenario")
MANIFEST_KEEP = 40
SHADOW_MIN_EVENTS = 10
_CLASS_ID = re.compile(r"^[a-z0-9-]+$")


def manifest_dir(reports_dir):
    return Path(reports_dir) / "manifests"


def manifest_path(reports_dir, module_name, fingerprint):
    return manifest_dir(reports_dir) / f"{module_name}-{fingerprint}.json"


def save_manifest(reports_dir, module_name, fingerprint, manifest):
    """Simpan manifest fingerprint ini (sekali; atomik), pangkas ke MANIFEST_KEEP terbaru per
    module. Gagal tulis tak fatal: bayangan untuk bukti itu jadi tak diketahui. Return bool."""
    if not reports_dir:
        return False
    path = manifest_path(reports_dir, module_name, fingerprint)
    try:
        if path.is_file():
            os.utime(path)  # tetap "terbaru" saat dipangkas
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
        mine = sorted(path.parent.glob(f"{module_name}-*.json"),
                      key=lambda q: q.stat().st_mtime, reverse=True)
        for old in mine[MANIFEST_KEEP:]:
            old.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def load_manifest(reports_dir, module_name, fingerprint):
    """Manifest tersimpan untuk fingerprint ini, atau None (tak ada / rusak)."""
    if not (reports_dir and fingerprint):
        return None
    try:
        data = json.loads(manifest_path(reports_dir, module_name, fingerprint)
                          .read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def load_change_classes(path=None):
    """Baca & validasi kelas perubahan. Bentuk salah -> PlanInputError (exit 2)."""
    path = Path(path or DEFAULT_CHANGE_CLASSES)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PlanInputError(f"kelas perubahan tak terbaca: {path} ({e})") from None
    classes = data.get("classes") if isinstance(data, dict) else None
    if not isinstance(classes, list):
        raise PlanInputError(f"kelas perubahan: 'classes' harus list ({path})")
    seen = set()
    for i, c in enumerate(classes):
        where = f"kelas perubahan[{i}] ({path})"
        if not isinstance(c, dict):
            raise PlanInputError(f"{where}: harus object")
        cid = c.get("id")
        if not (isinstance(cid, str) and _CLASS_ID.match(cid)) or cid in seen:
            raise PlanInputError(f"{where}: id {cid!r} kosong/tak sah/duplikat")
        seen.add(cid)
        pre, suf, stale_ = c.get("prefixes"), c.get("suffixes"), c.get("stale")
        if not (isinstance(pre, list) and pre
                and all(isinstance(x, str) and x.endswith("/") and not x.startswith("/")
                        for x in pre)):
            raise PlanInputError(f"{where}: prefixes harus list path relatif berakhiran '/'")
        if not (isinstance(suf, list) and suf
                and all(isinstance(x, str) and x.startswith(".") for x in suf)):
            raise PlanInputError(f"{where}: suffixes harus list ekstensi berawalan '.'")
        if not (isinstance(stale_, list) and set(stale_) <= set(CLASS_LAYERS)
                and "static" in stale_):
            raise PlanInputError(f"{where}: stale harus subset {'|'.join(CLASS_LAYERS)} "
                                 "dan memuat static")
    return classes


def classify_file(rel, classes):
    """id kelas file ini, atau None (di luar semua kelas -> semua lapis diulang)."""
    low = rel.lower()
    for c in classes:
        if (any(rel.startswith(p) for p in c["prefixes"])
                and low.endswith(tuple(x.lower() for x in c["suffixes"]))):
            return c["id"]
    return None


def changed_files(old, new):
    """Path yang ditambah, dihapus, atau isinya berubah antara dua manifest (urut)."""
    return sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))


def shadow_decision(layer, old_manifest, new_manifest, classes):
    """Apakah `layer` AKAN dipakai ulang bila hanya file berubah ini yang berubah.

    would_reuse = ada perubahan, dan tiap file berubah masuk kelas yang `stale`-nya tak memuat
    `layer`. `blocking` = file yang memaksa rerun (di luar kelas, atau kelas yang menandai
    lapis ini basi). Daftar dipotong 20 entri; hitungan penuh di `changed_count`.
    """
    changed = changed_files(old_manifest, new_manifest)
    by_class, blocking = {}, []
    stale_of = {c["id"]: c["stale"] for c in classes}
    for rel in changed:
        cid = classify_file(rel, classes)
        if cid is None:
            blocking.append(rel)
            continue
        by_class.setdefault(cid, []).append(rel)
        if layer in stale_of[cid]:
            blocking.append(rel)
    return {"would_reuse": bool(changed) and not blocking, "classes": sorted(by_class),
            "changed": changed[:20], "changed_count": len(changed), "blocking": blocking[:20]}


def shadow_for_payload(payload, requested, layer, current_fp, current_manifest, reports_dir,
                       module_name, classes):
    """Keputusan bayangan atas file lapis ini, atau None bila tak bisa dinilai.

    None: lapis bukan kandidat (SHADOW_LAYERS), file tanpa cap, versi diminta bercap
    fingerprint berbeda-beda, cap == fingerprint sekarang (tak ada yang berubah), atau
    manifest fingerprint lama tak tersimpan. Menambah `from_fingerprint`.
    """
    if layer not in SHADOW_LAYERS or not isinstance(payload, dict):
        return None
    stamps = _layer_stamps(payload, requested)
    if not stamps:
        return None
    fps = {ev.get("source_fingerprint") for _v, ev in stamps}
    if len(fps) != 1:
        return None
    old_fp = fps.pop()
    if old_fp == current_fp:
        return None
    old = load_manifest(reports_dir, module_name, old_fp)
    if old is None:
        return None
    out = shadow_decision(layer, old, current_manifest, classes)
    out["from_fingerprint"] = old_fp
    return out


def shadow_log_path(reports_dir, module_name):
    return Path(reports_dir) / f"{module_name}-shadow.jsonl"


def read_shadow_log(reports_dir, module_name):
    """Event bayangan (baris JSON rusak dilewati). Tak ada file -> []."""
    path = shadow_log_path(reports_dir, module_name)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError as e:
        raise PlanInputError(f"log bayangan tak terbaca: {path} ({e})") from None
    out = []
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict):
            out.append(ev)
    return out


def shadow_summary(events, enabled=()):
    """Ringkasan per kelas: {cls: {events, match, miss, inconclusive, run_seconds_median,
    enabled, ready_to_enable}}. Event berkelas ganda dihitung di tiap kelasnya. ready_to_enable
    = >= SHADOW_MIN_EVENTS event konklusif (match+miss) dan nol miss."""
    out = {}
    for ev in events:
        for cls in ev.get("classes") or []:
            row = out.setdefault(cls, {"events": 0, "match": 0, "miss": 0, "inconclusive": 0,
                                       "_secs": []})
            row["events"] += 1
            outcome = ev.get("outcome")
            if outcome in ("match", "miss", "inconclusive"):
                row[outcome] += 1
            secs = ev.get("run_seconds")
            if isinstance(secs, (int, float)) and not isinstance(secs, bool):
                row["_secs"].append(float(secs))
    for cls, row in out.items():
        secs = sorted(row.pop("_secs"))
        row["run_seconds_median"] = round(secs[len(secs) // 2], 1) if secs else None
        row["enabled"] = cls in enabled
        row["ready_to_enable"] = (row["match"] + row["miss"] >= SHADOW_MIN_EVENTS
                                  and row["miss"] == 0)
    return out


def configured_incremental_classes(config_path, classes):
    """psm_incremental_classes dari --config -> set id kelas. Absen/kosong -> set().
    Id di luar assets/change-classes.json -> PlanInputError (exit 2)."""
    if not config_path:
        return set()
    try:
        data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PlanInputError(f"--config tak terbaca: {config_path} ({e})") from None
    raw = data.get("psm_incremental_classes") if isinstance(data, dict) else None
    if raw is None or raw == "":
        return set()
    if not isinstance(raw, str):
        raise PlanInputError("psm_incremental_classes harus string id kelas dipisah koma")
    want = {x.strip().lower() for x in raw.split(",") if x.strip()}
    known = {c["id"] for c in classes}
    bad = sorted(want - known)
    if bad:
        raise PlanInputError(f"psm_incremental_classes memuat kelas tak dikenal: "
                             f"{', '.join(bad)} — sah: {', '.join(sorted(known))}")
    return want


def apply_shadow(entry, path, layer, requested, ctx):
    """Tempel keputusan bayangan ke entri plan lapis 2/5 yang rerun karena isi berubah.

    Kelas yang dinyalakan (ctx enabled) dan bayangan would_reuse -> entri jadi reuse
    (`incremental: true`), asal pemeriksaan lain plan_layer (image, cakupan) lolos atas cap
    lama. Tak pernah di mode rilis (alasannya bukan "isi module berubah").
    """
    if (layer not in SHADOW_LAYERS or entry.get("reuse")
            or not str(entry.get("reason") or "").startswith("isi module berubah")):
        return entry
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return entry
    sh = shadow_for_payload(payload, requested, layer, ctx["fp"], ctx["manifest"],
                            ctx["reports_dir"], ctx["module"], ctx["classes"])
    if sh is None:
        return entry
    entry = dict(entry, shadow=sh)
    if sh["would_reuse"] and sh["classes"] and set(sh["classes"]) <= ctx["enabled"]:
        again = plan_layer(path, requested, ctx["src_mtime"], ctx["rel"],
                           provenance=ctx["prov"](layer, requested),
                           current=sh["from_fingerprint"])
        if again["reuse"]:
            entry = {"reuse": True, "path": str(path), "shadow": sh, "incremental": True,
                     "reason": f"hanya kelas {', '.join(sh['classes'])} berubah sejak bukti "
                               "(psm_incremental_classes)"}
    return entry


def incremental_context(module_dir, reports_dir, config_path, *, layers=None):
    """Konteks saklar kelas untuk pemanggil di luar main plan (wrap-up, agregat): fingerprint +
    manifest "layers" sekarang, kelas, dan kelas yang dinyalakan. `layers` = (fp, manifest) yang
    sudah dihitung pemanggil, supaya module tak di-walk dua kali. PlanInputError diteruskan."""
    fp, manifest = layers if layers is not None else file_manifest(module_dir, reports_dir,
                                                                   scope="layers")
    classes = load_change_classes()
    return {"fp": fp, "manifest": manifest, "reports_dir": reports_dir,
            "module": Path(module_dir).name, "classes": classes,
            "enabled": configured_incremental_classes(config_path, classes)}


def apply_adversarial_shadow(entry, path, ctx):
    """Saklar kelas untuk Lapis 3: review lama tetap sah bila SEMUA file yang berubah sejak
    `reviewed.layers_fingerprint` masuk kelas yang `stale`-nya tak memuat `adversarial`.

    Hanya entri yang rerun karena isi berubah (bukan gerbang rilis / multistore / cakupan).
    Bayangan (`shadow`) selalu ditempel bila bisa dinilai; reuse (`incremental: true`) hanya bila
    kelasnya dinyalakan. Tak ada event match/miss untuk lapis ini — review model tak punya vonis
    yang bisa dibandingkan; ukurannya dipinjam dari Lapis 2 kelas yang sama."""
    if (ctx is None or entry.get("reuse")
            or entry.get("reason") != "isi module berubah sejak review Lapis 3"):
        return entry
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return entry
    old_fp = _reviewed_layers_fp(payload) if isinstance(payload, dict) else None
    old = load_manifest(ctx["reports_dir"], ctx["module"], old_fp) if old_fp else None
    if old is None:
        return entry
    sh = dict(shadow_decision("adversarial", old, ctx["manifest"], ctx["classes"]),
              from_fingerprint=old_fp)
    if sh["would_reuse"] and sh["classes"] and set(sh["classes"]) <= ctx["enabled"]:
        return dict(entry, shadow=sh, reuse=True, incremental=True,
                    reason=f"hanya kelas {', '.join(sh['classes'])} berubah sejak review "
                           "(psm_incremental_classes)")
    return dict(entry, shadow=sh)


def e2e_inert_classes(classes):
    """Id kelas yang `stale`-nya tak memuat `e2e` — file-nya dikecualikan code_fingerprint."""
    return {c["id"] for c in classes if "e2e" not in c["stale"]}


def e2e_incremental_active(classes, enabled, release=False):
    """True bila rekaman E2E ber-code_fingerprint sama boleh dipakai ulang: ada kelas inert dan
    SEMUA kelas inert dinyalakan (code_fingerprint mengecualikan semuanya sekaligus), bukan
    mode rilis."""
    inert = e2e_inert_classes(classes)
    return bool(inert) and inert <= set(enabled) and not release


def incremental_e2e_view(histories, fingerprint, code_fp):
    """Histori sel yang dilihat bila kelas inert-E2E menyala: rekaman yang `code_fingerprint`-nya
    == `code_fp` (isi sama kecuali file kelas inert) dibaca seolah bercap `fingerprint` sekarang
    (`incremental_from` = cap aslinya). Rekaman lama tanpa code_fingerprint tak tersentuh.
    `corrupt_tail` dipertahankan. Satu titik untuk plan dan agregat, seperti release_view."""
    out = {}
    for key, entry in histories.items():
        records, corrupt_tail = _history_entry(entry)
        view = []
        for r in records:
            if (code_fp and r.get("code_fingerprint") == code_fp
                    and r.get("source_fingerprint") != fingerprint):
                r = dict(r, source_fingerprint=fingerprint,
                         incremental_from=r.get("source_fingerprint"))
            view.append(r)
        out[key] = (view, corrupt_tail)
    return out


# --- Pakai ulang per skenario (Lapis 5; run-phases.md > Pakai ulang per skenario) ----------
# Skenario saling terisolasi (restore snapshot + kuras cache tiap skenario; dasar shard), jadi
# vonis satu skenario hanya bergantung pada (kode module, spec-nya sendiri, image). Bila yang
# berubah sejak bukti hanya spec `tests/scenarios/*.json`, skenario yang spec-nya tak berubah dan
# dulu lulus konklusif tak perlu dijalankan lagi: run hanya menjalankan spec yang berubah/baru +
# yang dulu tak lulus, lalu ps-run-layer menggabungkan hasil lama ke bukti baru (bercap isi
# sekarang). Tak pernah di mode rilis (bukti wajib dari sesi itu).
SCENARIO_SPEC_DIR = "tests/scenarios/"


def is_scenario_spec(rel):
    """True bila `rel` = spec yang dibaca discover_scenarios: `tests/scenarios/<nama>.json`
    (tak rekursif — fixture di sub-folder bukan spec)."""
    tail = rel[len(SCENARIO_SPEC_DIR):] if rel.startswith(SCENARIO_SPEC_DIR) else ""
    return bool(tail) and "/" not in tail and tail.endswith(".json")


def has_scenario_specs(module_dir):
    """Module mengapalkan spec Lapis 5 (`tests/scenarios/*.json`, aturan yang sama dgn
    discover_scenarios & ps-wrap-up)? Tanpa spec Lapis 5 tak menggerbang (ps-aggregate) dan run-nya
    cuma menghasilkan galat 'tak menilai apa pun' -> plan tak menyuruh menjalankannya."""
    d = Path(module_dir) / "tests" / "scenarios"
    return d.is_dir() and any(f.is_file() for f in d.glob("*.json"))


def scenario_not_applicable(path):
    """Entri plan Lapis 5 untuk module tanpa spec: reuse (tak pernah masuk `rerun`/perintah run).
    paymentconfirmation 2026-12-15: plan terus mendaftar `scenario` basi untuk module tanpa
    skenario -> boot container yang tak membuktikan apa pun."""
    return {"reuse": True, "not_applicable": True, "path": str(path),
            "reason": "module tanpa spec tests/scenarios/*.json — Lapis 5 tak berlaku "
                      "(tak menggerbang; tak perlu dijalankan)"}


def scenario_subset(entry, old_manifest, new_manifest):
    """Rencana run sebagian satu versi Lapis 5 -> (subset, None) atau (None, alasan). Murni.

    subset = {only: [source yang dijalankan], reuse: [hasil skenario lama yang dipakai ulang],
    changed: [source spec yang berubah/baru/dihapus]}. Syarat: tiap file berubah = spec
    (is_scenario_spec); bukti lama versi itu install ok tanpa error; ada hasil yang bisa dipakai
    ulang (tepat satu hasil per source, konklusif & lulus, spec-nya tak berubah dan masih ada) DAN
    ada yang perlu dijalankan — selain itu run penuh (deletion-only pun penuh: run tanpa skenario
    tak menghasilkan bukti)."""
    changed = changed_files(old_manifest, new_manifest)
    if any(not is_scenario_spec(p) for p in changed):
        return None, "ada file selain spec tests/scenarios/*.json yang berubah"
    if not isinstance(entry, dict):
        return None, "bukti lama versi ini tak ada"
    if not (entry.get("install") or {}).get("ok") or entry.get("errors"):
        return None, "bukti lama versi ini tak bersih (install gagal / error)"
    cut = len(SCENARIO_SPEC_DIR)
    current = sorted(p[cut:] for p in new_manifest if is_scenario_spec(p))
    touched = {p[cut:] for p in changed}
    by_src = {}
    for s in entry.get("scenarios") or []:
        if isinstance(s, dict) and isinstance(s.get("source"), str) and s["source"]:
            by_src.setdefault(s["source"], []).append(s)
    reuse = []
    for src in current:
        got = by_src.get(src) or []
        if (src not in touched and len(got) == 1
                and got[0].get("conclusive") is True and got[0].get("ok") is True):
            reuse.append(got[0])
    done = {s["source"] for s in reuse}
    only = [src for src in current if src not in done]
    if not reuse:
        return None, "tak ada hasil skenario lama yang bisa dipakai ulang"
    if not only:
        return None, "tak ada skenario yang perlu dijalankan"
    return {"only": only, "reuse": reuse, "changed": sorted(touched)}, None


def scenario_reuse_for(payload, versions, current_manifest, reports_dir, module_name):
    """{ver: (subset, alasan)} atas file bukti Lapis 5 `payload` — satu pemilik untuk plan dan
    ps-run-layer. subset (scenario_subset) ditambah `from_fingerprint` + `from_session` cap bukti
    lama versi itu."""
    vers = payload.get("versions") if isinstance(payload, dict) else None
    out = {}
    for ver in versions:
        entry = vers.get(ver) if isinstance(vers, dict) else None
        ev = entry.get("evidence") if isinstance(entry, dict) else None
        ev = ev if isinstance(ev, dict) else {}
        old_fp = ev.get("source_fingerprint")
        if not old_fp:
            out[ver] = (None, "bukti lama versi ini tanpa cap evidence")
            continue
        old = load_manifest(reports_dir, module_name, old_fp)
        if old is None:
            out[ver] = (None, "manifest isi bukti lama tak tersimpan")
            continue
        sub, why = scenario_subset(entry, old, current_manifest)
        if sub is not None:
            sub.update(from_fingerprint=old_fp, from_session=ev.get("session"))
        out[ver] = (sub, why)
    return out


def apply_scenario_reuse(entry, path, requested, ctx):
    """Tempel rencana run sebagian (`scenario_reuse`) ke entri plan Lapis 5 yang rerun karena isi
    berubah. Entri tetap rerun — run-nya saja yang menyempit (ps-run-layer --scenario-reuse
    menghitung ulang subset yang sama). Per versi: bukti lama harus lolos pemeriksaan lain
    plan_layer (image, cakupan) atas cap lamanya. `scenario_reuse` = {ver: {run, reuse, changed,
    from_fingerprint}}; versi yang tak bisa -> `scenario_reuse_skipped` {ver: alasan}."""
    if (ctx is None or entry.get("reuse")
            or not str(entry.get("reason") or "").startswith("isi module berubah")):
        return entry
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return entry
    plans = scenario_reuse_for(payload, requested, ctx["manifest"], ctx["reports_dir"],
                               ctx["module"])
    use, skipped = {}, {}
    for ver in requested:
        sub, why = plans[ver]
        if sub is not None:
            again = plan_layer(path, [ver], ctx["src_mtime"], ctx["rel"],
                               provenance=ctx["prov"]("scenario", [ver]),
                               current=sub["from_fingerprint"])
            if not again["reuse"]:
                sub, why = None, again["reason"]
        if sub is None:
            skipped[ver] = why
            continue
        use[ver] = {"run": len(sub["only"]), "reuse": len(sub["reuse"]),
                    "changed": sub["changed"][:20], "from_fingerprint": sub["from_fingerprint"]}
    if not use:
        return dict(entry, scenario_reuse_skipped=skipped) if skipped else entry
    out = dict(entry, scenario_reuse=use)
    if skipped:
        out["scenario_reuse_skipped"] = skipped
    return out


# --- Histori bukti E2E per sel (cell-contract.md > Evidence record) ------------------
RECORD_STATES = ("pass", "fail", "inconclusive", "not-run")
# Record pass/fail yang salah satu key ini absen/null dibaca `inconclusive`,
# reason `incomplete-record` (aturan authored_assertions=None lama, digeneralisasi).
INCOMPLETE_KEYS = ("session", "source_fingerprint", "image_tag", "boot", "scenario_set",
                   "install", "authored_assertions", "inconclusive", "scenario_notes",
                   "browser_notes")
SESSION_RE = re.compile(r"^[a-z0-9]{16}$")
_SESSION_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"


def new_session_token():
    """Token sesi validasi acak `[a-z0-9]{16}` (dicetak `--new-session`)."""
    return "".join(secrets.choice(_SESSION_ALPHABET) for _ in range(16))


def valid_session(token):
    """True bila `token` berbentuk `[a-z0-9]{16}`."""
    return isinstance(token, str) and bool(SESSION_RE.match(token))


def history_path(reports_dir, module_name, ver, browser):
    """Path histori satu sel: `<reports>/<module>-e2e-<ver>-<browser>.jsonl` (string versi terkonfigurasi)."""
    return Path(reports_dir) / f"{module_name}-e2e-{ver}-{browser}.jsonl"


def parse_utc(value):
    """String UTC ISO-8601 -> datetime ber-tz; selain itu None.

    Menerima `+00:00` maupun `Z`, dengan atau tanpa pecahan detik. Offset selain nol,
    tanpa zona waktu, atau bukan string -> None.
    """
    if not isinstance(value, str) or "T" not in value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        return None
    return dt


def _parse_record(raw, ver, browser):
    """Satu baris histori -> dict record, atau None bila baris itu RUSAK.

    Rusak = tak ter-decode/ter-parse jadi objek JSON, `started_at` bukan UTC ISO-8601,
    `state` di luar enum, atau `version`/`browser` bukan sel file ini.
    """
    try:
        rec = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(rec, dict):
        return None
    if parse_utc(rec.get("started_at")) is None:
        return None
    if rec.get("state") not in RECORD_STATES:
        return None
    if rec.get("version") != ver or rec.get("browser") != browser:
        return None
    return rec


def _read_history_bytes(path):
    """Isi file histori di bawah LOCK_SH; None bila file absen. Error OS lain -> PlanInputError."""
    try:
        with open(path, "rb") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            try:
                return f.read()
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise PlanInputError(f"histori E2E tak terbaca: {path} ({e})") from None


def history_skipped_lines(path, ver, browser):
    """Jumlah baris tak-kosong histori yang BUKAN record sah (dilewati read_history).

    Plan & agregat aman (baris itu diabaikan), tapi agen yang membaca histori sendiri
    tersandung: pengiriman 2026-12-15 — histori chromium diawali satu record JSON multi-baris
    dari tulisan manual 13 Des; parse ad-hoc gagal (`AttributeError`, "entries: 0"), 5 perintah
    terbuang. Plan menyebutkannya (`e2e_history_skipped_lines`) supaya tak ditebak."""
    data = _read_history_bytes(path)
    if data is None:
        return 0
    return sum(1 for raw in data.split(b"\n")
               if raw.strip() and _parse_record(raw, ver, browser) is None)


def read_history(path, ver, browser):
    """Baca histori satu sel di bawah LOCK_SH. Return (records, corrupt_tail).

    `records` = record valid dalam urutan append (yang terakhir = terbaru; started_at tak
    pernah dipakai untuk mengurutkan dalam satu sel). Baris rusak dilewati dan tak
    menyembunyikan record sebelumnya; `corrupt_tail` True selama tak ada baris valid sesudah
    baris rusak terakhir (sel itu: reason `corrupt-history`, tanpa bukti lulus). Baris kosong
    bukan baris. File absen -> ([], False). Error OS lain -> PlanInputError (exit 2).
    """
    data = _read_history_bytes(path)
    if data is None:
        return [], False
    records, corrupt_tail = [], False
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        rec = _parse_record(raw, ver, browser)
        if rec is None:
            corrupt_tail = True
        else:
            records.append(rec)
            corrupt_tail = False
    return records, corrupt_tail


def append_record(path, record):
    """Tambahkan SATU record ke histori sel: satu write() di bawah LOCK_EX.

    Diawali `\\n` bila byte terakhir file bukan newline (penulis yang terbunuh di tengah
    baris), jadi baris setengah jadi itu tetap terbaca sbg satu baris rusak, bukan menelan
    record baru. Baris tak pernah ditulis ulang. Error OS -> PlanInputError (exit 2).
    """
    data = (json.dumps(record, ensure_ascii=True) + "\n").encode("ascii")
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                data = b"\n" + data
            written = os.write(fd, data)
            while written < len(data):  # tulis pendek (jarang di file biasa): sisanya, masih ber-lock
                written += os.write(fd, data[written:])
        finally:
            os.close(fd)  # melepas LOCK_EX
    except OSError as e:
        raise PlanInputError(f"histori E2E tak bisa ditulis: {path} ({e})") from None


# --- State, freshness, gate-grade (cell-contract.md) ------------------------------
def _driven(phase_durations, engine):
    keys = (phase_durations or {}) if isinstance(phase_durations, dict) else {}
    head = f"{fl.CELL_PHASE_PREFIX}{engine}"
    return any(k == head or k.startswith(head + "#") for k in keys)


def derive_state(cell, engine=None):
    """Aturan State atas hasil satu sel (dipakai ps-run-layer saat merge). Return
    {state, conclusive, reason}.

    `inconclusive` bila engine tak di-drive (tak ada `browser:<engine>` di phase_durations
    sel), `errors` tak kosong, `install.ok` tak true, atau `launch_error` terisi; reason =
    sebab pertama: `install` (hasil install yang ok-nya tak true), `launch-error`, `errors`,
    `not-driven` (install absen/null tanpa sebab lain juga `install`). Selain itu `fail` bila
    `findings` tak kosong, else `pass`.
    """
    engine = engine or cell.get("browser")
    install = cell.get("install")
    install_ok = isinstance(install, dict) and install.get("ok") is True
    driven = _driven(cell.get("phase_durations"), engine)
    if not driven or cell.get("errors") or not install_ok or cell.get("launch_error"):
        if isinstance(install, dict) and not install_ok:
            reason = "install"
        elif cell.get("launch_error"):
            reason = "launch-error"
        elif cell.get("errors"):
            reason = "errors"
        elif not driven:
            reason = "not-driven"
        else:
            reason = "install"
        return {"state": "inconclusive", "conclusive": False, "reason": reason}
    if cell.get("findings"):
        return {"state": "fail", "conclusive": True, "reason": None}
    return {"state": "pass", "conclusive": True, "reason": None}


def record_state(rec):
    """State EFEKTIF record yang dibaca dari histori: {state, conclusive, reason}.

    Pembaca percaya state tersimpan, kecuali aturan incomplete-record: `pass`/`fail` yang
    salah satu INCOMPLETE_KEYS-nya absen/null -> `inconclusive`, reason `incomplete-record`.
    `conclusive` = state pass/fail; reason null untuk pass/fail.
    """
    state = rec.get("state")
    if state in ("pass", "fail"):
        if any(rec.get(k) is None for k in INCOMPLETE_KEYS):
            return {"state": "inconclusive", "conclusive": False, "reason": "incomplete-record"}
        return {"state": state, "conclusive": True, "reason": None}
    return {"state": state, "conclusive": False, "reason": rec.get("reason")}


def is_fresh(rec, fingerprint, image_tag):
    """Segar = source_fingerprint record == fingerprint sekarang DAN image_tag == tag ter-resolve."""
    return (rec.get("source_fingerprint") is not None
            and rec.get("source_fingerprint") == fingerprint
            and rec.get("image_tag") is not None and rec.get("image_tag") == image_tag)


def is_gate_grade(rec, fingerprint, image_tag):
    """Gate-grade = segar + conclusive (efektif) + `boot: cold` + `scenario_set: full`."""
    return (is_fresh(rec, fingerprint, image_tag) and record_state(rec)["conclusive"]
            and rec.get("boot") == "cold" and rec.get("scenario_set") == "full")


def _authored(rec):
    a = rec.get("authored_assertions")
    return a if isinstance(a, int) and not isinstance(a, bool) else None


def is_passing_gate_grade(rec, fingerprint, image_tag):
    """Gate-grade + state pass + `inconclusive` kosong + authored_assertions >= 1 +
    `scenario_notes` kosong + `browser_notes` kosong."""
    return (is_gate_grade(rec, fingerprint, image_tag)
            and record_state(rec)["state"] == "pass"
            and not rec.get("inconclusive")
            and (_authored(rec) or 0) >= 1
            and not rec.get("scenario_notes")
            and not rec.get("browser_notes"))


def _newest(records, pred):
    for rec in reversed(records):
        if pred(rec):
            return rec
    return None


def newest_gate_grade(records, fingerprint, image_tag):
    """Record gate-grade TERBARU (urutan append) sebuah sel, atau None."""
    return _newest(records, lambda r: is_gate_grade(r, fingerprint, image_tag))


def has_passing_evidence(records, corrupt_tail, fingerprint, image_tag):
    """Sel punya bukti lulus gate-grade: record gate-grade TERBARU-nya passing gate-grade.

    `fail` gate-grade yang lebih baru selalu mengalahkan pass lama; ekor histori rusak
    (corrupt_tail) = tak pernah punya bukti lulus.
    """
    if corrupt_tail:
        return False
    g = newest_gate_grade(records, fingerprint, image_tag)
    return g is not None and is_passing_gate_grade(g, fingerprint, image_tag)


def newest_cold_full(records):
    """Record cold, full-scenario, conclusive (efektif) TERBARU — segar atau basi — atau None."""
    return _newest(records, lambda x: x.get("boot") == "cold" and x.get("scenario_set") == "full"
                   and record_state(x)["conclusive"])


def is_failing(records):
    """Plan > Derivation `failing`: record cold, full, conclusive TERBARU (segar atau basi) = fail."""
    r = newest_cold_full(records)
    return r is not None and record_state(r)["state"] == "fail"


def has_recorded_failure(records):
    """Plan `recorded failure`: record conclusive TERBARU (boot, set skenario, kesegaran apa pun) = fail."""
    r = _newest(records, lambda x: record_state(x)["conclusive"])
    return r is not None and record_state(r)["state"] == "fail"


def _notes_equal(a, b):
    return list(a or []) == list(b or [])


def is_not_gradeable(records, fingerprint, image_tag, current_notes):
    """Plan > Derivation `not-gradeable`: record gate-grade terbaru = pass dgn `inconclusive`
    kosong yang authored_assertions-nya 0, ATAU yang scenario_notes-nya tak kosong & SAMA dgn
    `e2e_scenario_notes` sekarang (`current_notes`, dari _e2e_scenario_notes)."""
    g = newest_gate_grade(records, fingerprint, image_tag)
    if g is None or record_state(g)["state"] != "pass" or g.get("inconclusive"):
        return False
    if _authored(g) == 0:
        return True
    notes = g.get("scenario_notes")
    return bool(notes) and _notes_equal(notes, current_notes)


def cell_reason(records, corrupt_tail, fingerprint, image_tag, current_notes):
    """Alasan rerun satu sel (cell-contract.md > Plan), None bila sel punya bukti lulus.

    Urutan, yang pertama berlaku: `corrupt-history`; `missing` (tak ada record valid);
    tanpa record segar -> menilai record valid terbaru: fingerprint cocok tapi tag beda ->
    `stale-tag`, selain itu `stale-source`; lalu menurut record SEGAR terbaru: `fail`,
    `not-run`, `inconclusive`, `warm-only`, `partial`, `inconclusive-steps` (pass gate-grade
    dgn `inconclusive` tak kosong), `not-gradeable`, `scenario-notes` (notes tak kosong yang
    beda dari notes sekarang), `browser-notes` (pass gate-grade lain yang tak passing).
    """
    if corrupt_tail:
        return "corrupt-history"
    if has_passing_evidence(records, corrupt_tail, fingerprint, image_tag):
        return None
    if not records:
        return "missing"
    fresh = _newest(records, lambda r: is_fresh(r, fingerprint, image_tag))
    if fresh is None:
        last = records[-1]
        if last.get("source_fingerprint") == fingerprint and fingerprint is not None:
            return "stale-tag"
        return "stale-source"
    st = record_state(fresh)["state"]
    if st in ("fail", "not-run", "inconclusive"):
        return st
    if fresh.get("boot") != "cold":
        return "warm-only"
    if fresh.get("scenario_set") != "full":
        return "partial"
    if fresh.get("inconclusive"):
        return "inconclusive-steps"
    if is_not_gradeable(records, fingerprint, image_tag, current_notes):
        return "not-gradeable"
    notes = fresh.get("scenario_notes")
    if notes and not _notes_equal(notes, current_notes):
        return "scenario-notes"
    return "browser-notes"


def cell_key(ver, browser):
    """Nama sel `"<ver>:<browser>"` — bentuk yang dipakai e2e_* plan & psm_e2e_canary."""
    return f"{ver}:{browser}"


def split_cell(cell):
    """`"<ver>:<browser>"` -> (ver, browser)."""
    ver, _, browser = cell.partition(":")
    return ver, browser


def read_e2e_histories(reports_dir, module_name, versions, browsers):
    """Baca histori tiap sel terkonfigurasi -> {"<ver>:<browser>": (records, corrupt_tail)}.

    Urutan kunci = versi (urut numerik) lalu psm_e2e_browsers. Error baca -> PlanInputError.
    """
    return {cell_key(v, b): read_history(history_path(reports_dir, module_name, v, b), v, b)
            for v in versions for b in browsers}


def release_view(histories, session):
    """Histori sel yang dilihat gerbang rilis: HANYA record sesi `session`.

    Gerbang rilis = dari nol: bukti sesi lain (lulus atau gagal) tak dihitung, jadi plan
    menurunkan tier dari awal (canary, lalu gate) dan agregat hanya mengkredit sel yang
    dibuktikan sesi ini. `corrupt_tail` dipertahankan apa adanya. A record that took part of its
    results from an older one (`scenario_reuse`) never counts here: a release runs every spec.
    """
    out = {}
    for key, entry in histories.items():
        records, corrupt_tail = _history_entry(entry)
        out[key] = ([r for r in records if r.get("session") == session
                     and not r.get("scenario_reuse")], corrupt_tail)
    return out


def plan_e2e_cells(reports_dir, module_name, versions, browsers, fingerprint, tag_map,
                   current_notes, histories=None):
    """Vonis tiap sel terkonfigurasi -> {ver: {browser: {reuse, reason, path}}}.

    `versions` (urut numerik) x `browsers` (urut psm_e2e_browsers) = himpunan TERKONFIGURASI,
    bukan --versions. `path` = histori sel; `reason` null saat reuse. `histories` (hasil
    read_e2e_histories) opsional supaya histori tak dibaca dua kali; absen -> dibaca di sini.
    Error baca histori -> PlanInputError (exit 2).
    """
    out = {}
    for ver in versions:
        tag = fl.resolve_tag(tag_map, ver)
        row = {}
        for browser in browsers:
            path = history_path(reports_dir, module_name, ver, browser)
            if histories is not None and cell_key(ver, browser) in histories:
                records, corrupt_tail = _history_entry(histories[cell_key(ver, browser)])
            else:
                records, corrupt_tail = read_history(path, ver, browser)
            reason = cell_reason(records, corrupt_tail, fingerprint, tag, current_notes)
            row[browser] = {"reuse": reason is None, "reason": reason, "path": str(path)}
        out[ver] = row
    return out


# --- Tier E2E (cell-contract.md > Plan; tier-matrix.md > Loop-back) -------------------
# Langkah tier diturunkan MURNI dari histori sel (derive_e2e_step, tanpa I/O): urutan tier
# milik skrip ini, bukan judgment orkestrator — ia menjalankan PERSIS e2e_cells_arg dengan
# --tier <e2e_tier>.
E2E_STEP_TIER = {"focus": 0, "cold-version": 0, "cold-canary": 0, "gate": 1}
E2E_BLOCKED_STEPS = ("blocked-not-gradeable", "blocked-infra")
WARM_BLOCK_REASONS = ("warm-reset", "keeper-start")
_UTC_MIN = datetime.min.replace(tzinfo=timezone.utc)


def _history_entry(value):
    """Nilai `histories[sel]` -> (records, corrupt_tail).

    Diterima: list record (ekor tak rusak), tuple/list `(records, corrupt_tail)` hasil
    read_history, atau None (tanpa record).
    """
    if value is None:
        return [], False
    if (isinstance(value, (tuple, list)) and len(value) == 2 and isinstance(value[1], bool)
            and isinstance(value[0], list)):
        return list(value[0]), value[1]
    recs = list(value)
    if not all(isinstance(r, dict) for r in recs):
        raise ValueError("histories[sel] harus list record (dict) atau (records, corrupt_tail)")
    return recs, False


def infra_cause(rec):
    """Sebab infra satu record (Plan langkah 3), apa pun boot/set skenarionya, atau None.

    `inconclusive` (efektif, termasuk incomplete-record) -> reason-nya; `pass` dgn
    `inconclusive` tak kosong -> `inconclusive-steps`; `pass` lain dgn `browser_notes` tak
    kosong -> `browser-notes`; selain itu (fail, pass bersih, not-run) None — memutus pasangan.
    """
    st = record_state(rec)
    if st["state"] == "inconclusive":
        return st["reason"] or "inconclusive"
    if st["state"] == "pass":
        if rec.get("inconclusive"):
            return "inconclusive-steps"
        if rec.get("browser_notes"):
            return "browser-notes"
    return None


def infra_blocked_cause(records, fingerprint, image_tag, session):
    """Plan langkah 3 untuk satu sel: sebab infra record terbaru bila DUA record terbaru —
    tanpa menghitung record ber-reason `stopped` (stop operator: dilewati, tak dihitung dan tak
    memutus) — sama-sama ber-`--session` sekarang, segar (fingerprint sama) dan ber-sebab infra
    (sebab sama atau beda). Selain itu None."""
    recent = [r for r in records if r.get("reason") != "stopped"][-2:]
    if len(recent) < 2:
        return None
    if any(r.get("session") != session or not is_fresh(r, fingerprint, image_tag)
           for r in recent):
        return None
    causes = [infra_cause(r) for r in recent]
    if any(c is None for c in causes):
        return None
    return causes[-1]


def _is_warm_or_partial(rec):
    return rec.get("boot") == "warm" or rec.get("scenario_set") == "partial"


def diverges(records, fingerprint):
    """Focus cell DIVERGE (bacaan Budi, ronde 1): ada `fail` cold full atas fingerprint sekarang
    yang LEBIH BARU di histori sel daripada `pass` warm/partial atas fingerprint itu
    (`source_fingerprint` saja, tag tak dinilai) — residu/urutan yang disembunyikan reset warm
    atau subset."""
    soft_pass = False
    for r in records:
        if fingerprint is None or r.get("source_fingerprint") != fingerprint:
            continue
        st = record_state(r)["state"]
        if st == "pass" and _is_warm_or_partial(r):
            soft_pass = True
        elif (soft_pass and st == "fail" and r.get("boot") == "cold"
              and r.get("scenario_set") == "full"):
            return True
    return False


def failed_set_record(records):
    """Rekaman acuan failed set (cell-contract.md > Failed-only rerun): rekaman valid TERBARU
    ber-`scenario_set: full` yang KONKLUSIF (state efektif pass/fail), boot & kesegaran apa pun.
    Rekaman inconclusive (boot gagal, crash, parallel-unconfirmed) dilewati, jadi gangguan
    infra tak mengosongkan failed set. None bila tak ada."""
    return _newest(records, lambda r: r.get("scenario_set") == "full"
                   and record_state(r)["conclusive"])


def failed_set(rec):
    """Failed set record (Failed-only rerun): union `findings[].scenario` & `inconclusive[].scenario`.

    Plan hanya menguji kekosongannya: cuma nilai `scenario` string tak kosong yang dihitung
    (null / non-string diabaikan). Return set nama.
    """
    out = set()
    for key in ("findings", "inconclusive"):
        items = rec.get(key)
        if not isinstance(items, list):
            continue
        for it in items:
            name = it.get("scenario") if isinstance(it, dict) else None
            if isinstance(name, str) and name:
                out.add(name)
    return out


def _focus_cell(cells, hist, canary):
    """Focus cell: di antara sel failing, yang record failing-nya milik run TERBARU (run =
    record ber-`job_id` sama; `job_id` null = run sendiri; run terbaru memegang record failing
    ber-`started_at` tertinggi — seri lintas run diputus seperti di dalam run). Seri di dalam
    run: urutan versi numerik (tertua dulu) lalu psm_e2e_browsers = urutan `cells`. Tanpa sel
    failing -> canary."""
    failing = []
    for c in cells:
        r = newest_cold_full(hist[c][0])
        if r is not None and record_state(r)["state"] == "fail":
            failing.append((c, r))
    if not failing:
        return canary
    best = None
    for c, r in failing:  # `>` ketat: seri jatuh ke sel pertama dalam urutan `cells`
        t = parse_utc(r.get("started_at")) or _UTC_MIN
        if best is None or t > best[2]:
            best = (c, r, t)
    run = best[1].get("job_id")
    if run is None:
        return best[0]
    return next(c for c, r in failing if r.get("job_id") == run)


def e2e_cells_arg(cells):
    """`e2e_next_cells` dikelompokkan per versi sbg nilai `ps-run-layer.py --cells`:
    `<ver>:<browser>[+<browser>],...` (versi berurutan seperti di daftar, browser dlm urutan
    daftar). Daftar kosong -> None."""
    if not cells:
        return None
    groups = {}
    for c in cells:
        ver, browser = split_cell(c)
        groups.setdefault(ver, []).append(browser)
    return ",".join(f"{ver}:{'+'.join(bs)}" for ver, bs in groups.items())


def derive_e2e_step(histories, cells, canary, scope_versions, scope_browsers, fingerprint,
                    tag_map, session, *, current_notes=None, cold_only=False):
    """Turunkan langkah tier E2E dari histori sel — MURNI (tanpa I/O). Return semua field tier.

    `histories` = {"<ver>:<browser>": records | (records, corrupt_tail)} yang sudah dibaca;
    `cells` = sel terkonfigurasi `"<ver>:<browser>"` urut versi numerik lalu psm_e2e_browsers;
    `canary` = hasil fl.normalize_canary; `scope_versions`/`scope_browsers` = cakupan run
    (--versions/--browsers); `tag_map` = fl.parse_tag_map; `session` = token --session;
    `current_notes` = e2e_scenario_notes sekarang (pembanding not-gradeable).

    Langkah, yang pertama cocok menang (cell-contract.md > Plan): 1 `done`, 2
    `blocked-not-gradeable`, 3 `blocked-infra`, 4 `gate`, 5 `cold-version`, 6 `cold-canary`,
    7 `focus`. Grup canary = sel versi canary (semua browser): `gate` butuh seluruh grup lulus;
    `cold-canary` men-drive sel grup yang belum lulus, juga pada run canary PERTAMA (canary
    tanpa kegagalan tercatat). Di langkah 4–7 sel not-gradeable dihitung punya bukti lulus. Lalu filter cakupan
    run: `e2e_next_cells` hanya sel di dalam scope_versions x scope_browsers; bila langkah
    ber-tier tersaring kosong -> `blocked-by-scope` (tier langkah yang diblok).
    `cold-version` = sel versi fokus yang belum berbukti lulus (not-gradeable dihitung lulus) +
    sel fokus — sel se-versi yang sudah lulus gate-grade atas isi sekarang tak diulang.
    `focus` yang jalan dingin & penuh (tanpa warm/failed-only; `cold_only` = headless, yang tak
    pernah memakai keduanya) ikut men-drive sel se-versi lain yang gagal (`failing`) dan belum
    lulus, serentak: run dingin penuh itu gate-grade, jadi `cold-version` sesudahnya tak perlu
    mengulang mereka satu per satu (midtrans 2026-12-15: chromium lalu firefox, ~2,6 menit).

    Return {e2e_step, e2e_tier, e2e_focus_cell, e2e_focus_recorded_failure, e2e_next_cells,
    e2e_required_cells, e2e_cells_arg, e2e_blocked_causes, e2e_scenarios, e2e_warm}.
    """
    cells = list(cells)
    if canary not in cells:  # API murni dipakai ulang: galat input, bukan KeyError
        raise ValueError(f"canary {canary!r} bukan sel terkonfigurasi ({', '.join(cells)})")
    notes = list(current_notes or [])
    hist = {c: _history_entry(histories.get(c)) for c in cells}
    tags = {c: fl.resolve_tag(tag_map, split_cell(c)[0]) for c in cells}
    passing, ok47, failing = {}, {}, {}
    not_gradeable = {}
    for c in cells:
        recs, tail = hist[c]
        passing[c] = has_passing_evidence(recs, tail, fingerprint, tags[c])
        # Bacaan harfiah kontrak (Plan > not-gradeable menilai record gate-grade terbaru saja,
        # tanpa pengecualian ekor rusak): sel corrupt-tail yang pass terakhirnya smoke-only tetap
        # not-gradeable. Menambal ekornya = ubah aturan kontrak -> deferred-work (CAP-1 review r5).
        not_gradeable[c] = (not passing[c]
                            and is_not_gradeable(recs, fingerprint, tags[c], notes))
        ok47[c] = passing[c] or not_gradeable[c]
        failing[c] = is_failing(recs)
    focus = _focus_cell(cells, hist, canary)
    # Grup canary = SEMUA browser terkonfigurasi versi canary (tier 0 men-drive-nya serentak, satu
    # container per sel); tier 1 = versi lain saja. `psm_e2e_canary` tetap memilih versi tuan
    # rumah dan sel fokus default (browser-nya = pemutus seri).
    cver = split_cell(canary)[0]
    group = [c for c in cells if split_cell(c)[0] == cver]

    def newest_fresh_conclusive(c):
        return _newest(hist[c][0], lambda r: is_fresh(r, fingerprint, tags[c])
                       and record_state(r)["conclusive"])

    def is_pass(rec):
        return rec is not None and record_state(rec)["state"] == "pass"

    causes = {}
    if all(passing.values()):
        step, required = "done", []
    elif all(ok47.values()):
        step = "blocked-not-gradeable"
        causes = {c: "not-gradeable" for c in cells if not_gradeable[c]}
        required = list(causes)
    else:
        infra = {}
        for c in cells:
            cause = infra_blocked_cause(hist[c][0], fingerprint, tags[c], session)
            if cause is not None:
                infra[c] = cause
        if infra:
            step, causes, required = "blocked-infra", infra, list(infra)
        elif all(ok47[c] for c in group) and not any(failing.values()):
            step, required = "gate", [c for c in cells if not ok47[c]]
        elif focus != canary and is_pass(newest_fresh_conclusive(focus)):
            fver = split_cell(focus)[0]
            # Sel versi itu yang SUDAH berbukti lulus gate-grade atas isi sekarang (atau
            # not-gradeable) tak di-drive ulang — sama dgn cold-canary. Bukti lulus dinilai per
            # sel; tak ada syarat "semua browser satu run". pengiriman/whatsappchat 2026-12-15:
            # firefox flake / gagal -> chromium yang sudah lulus atas isi yang sama diulang
            # (~7-8 menit). Sel fokus selalu ikut (pass terbarunya warm/partial).
            step, required = "cold-version", [c for c in cells if split_cell(c)[0] == fver
                                              and (c == focus or not ok47[c])]
        elif (not any(failing[c] for c in cells if c != canary)
              and not all(ok47[c] for c in group)
              and (ok47[canary]
                   or not has_recorded_failure(hist[canary][0])
                   or is_pass(newest_fresh_conclusive(canary))
                   or (newest_fresh_conclusive(canary) is None
                       and is_pass(newest_cold_full(hist[canary][0]))))):
            step, required = "cold-canary", [c for c in group if not ok47[c]]
        else:
            step, required = "focus", [focus]

    focus_recs = hist[focus][0]
    recorded = has_recorded_failure(focus_recs)
    warm, scenarios = False, "full"
    if step == "focus" and recorded and not cold_only and not diverges(focus_recs, fingerprint):
        # Keeper per versi (lookup module+versi+owner): warm-reset/keeper-start sesi ini di SEL
        # MANA PUN versi sel fokus memblok warm (sisa review CAP-5, diputuskan Budi 2026-11-30).
        fver = split_cell(focus)[0]
        warm = not any(r.get("session") == session and r.get("reason") in WARM_BLOCK_REASONS
                       for c in cells if split_cell(c)[0] == fver for r in hist[c][0])
        latest_full = failed_set_record(focus_recs)
        if latest_full is not None and failed_set(latest_full):
            scenarios = "failed-only"
    if step == "focus" and not warm and scenarios == "full":
        fver = split_cell(focus)[0]
        required = [focus] + [c for c in cells if c != focus and split_cell(c)[0] == fver
                              and failing[c] and not ok47[c]]

    tier = E2E_STEP_TIER.get(step)
    next_cells = []
    if tier is not None:
        sv, sb = set(scope_versions), set(scope_browsers)
        next_cells = [c for c in required if split_cell(c)[0] in sv and split_cell(c)[1] in sb]
        if not next_cells:
            # Cakupan run menyingkirkan semua sel langkah ini: tak ada yang jalan, tier tetap
            # tier langkah yang diblok, field fix-loop kembali ke cold full.
            step, causes = "blocked-by-scope", {c: "out-of-scope" for c in required}
            warm, scenarios = False, "full"
    return {"e2e_step": step, "e2e_tier": tier, "e2e_focus_cell": focus,
            "e2e_focus_recorded_failure": recorded, "e2e_next_cells": next_cells,
            "e2e_required_cells": required, "e2e_cells_arg": e2e_cells_arg(next_cells),
            "e2e_blocked_causes": causes, "e2e_scenarios": scenarios, "e2e_warm": warm}


def layer_versions(payload):
    """Versi yang DITINJAU file lapis. None = tak bisa ditentukan (jangan pakai ulang).

    Dua bentuk sah: `versions` dict (static/flashlight/e2e, kunci = versi) dan
    `versions` list (lapis adversarial menyatakan cakupan yang ditinjau — lihat
    references/adversarial-lens.md). Cakupan TAK diturunkan dari `findings`:
    versi di temuan adalah versi TERPENGARUH, bukan yang ditinjau — review 3 versi
    yang menemukan satu bug di 8.1 akan terbaca "cuma meninjau 8.1".
    """
    if not isinstance(payload, dict):
        return None
    versions = payload.get("versions")
    if isinstance(versions, dict):
        return set(versions.keys())
    if isinstance(versions, list) and all(isinstance(v, str) for v in versions):
        return set(versions)
    return None


def _reviewed_layers_fp(payload):
    """`reviewed.layers_fingerprint` file adversarial (Lapis 3), atau None.

    Cap ini ditulis orkestrator saat menggabung lensa (adversarial-lens.md > Gabung) =
    `layers_fingerprint` plan saat lensa di-spawn — cakupan "layers", jadi spec `tests/e2e/`
    dan dokumentasi tak membasikan review, sama seperti Lapis 1/2/5. Inilah yang membuat review
    dini (Fase 0) tetap terpakai di Fase 2 bila sesudahnya hanya spec E2E yang diperbaiki.
    Hanya file berbentuk list-versi (adversarial); None -> pemanggil jatuh ke gerbang mtime lama
    (file adversarial lama tanpa cap ini).
    """
    if not isinstance(payload.get("versions"), list):
        return None
    reviewed = payload.get("reviewed")
    fp = reviewed.get("layers_fingerprint") if isinstance(reviewed, dict) else None
    return fp if isinstance(fp, str) and fp else None


def _layer_stamps(payload, requested):
    """[(ver, evidence)] untuk tiap versi diminta yang ADA di file lapis, atau None.

    None = tak bisa dinilai berbasis isi: file lapis berbentuk list-versi (adversarial), tak
    satu pun versi diminta ada di dalamnya, atau ada entri tanpa cap `evidence` (file lapis
    lama) — pemanggil lalu jatuh ke gerbang mtime lama.
    """
    vers = payload.get("versions")
    if not isinstance(vers, dict):
        return None
    out = []
    for ver in requested:
        entry = vers.get(ver)
        if not isinstance(entry, dict):
            continue
        ev = entry.get("evidence")
        if not (isinstance(ev, dict) and ev.get("source_fingerprint")):
            return None
        out.append((ver, ev))
    return out or None


def release_gate_reason(payload, requested, session, current):
    """Alasan file lapis TAK sah untuk gerbang rilis, atau None bila sah.

    Gerbang rilis = run dari nol: tiap bukti diproduksi di sesi `session` ini atas isi module
    sekarang. Lapis per-versi (1/2/5): tiap versi diminta yang ada di file wajib bercap
    `evidence.session` == `session` dan `evidence.source_fingerprint` == `current` (cakupan
    "layers"). Adversarial (Lapis 3, `versions` list): `reviewed.session` == `session` —
    stempel yang ditulis orkestrator saat menggabung lensa (adversarial-lens.md > Gabung).
    Versi yang absen dari file dibiarkan ke gerbang cakupan (alasan yang lebih tepat).
    """
    vers = payload.get("versions")
    if isinstance(vers, list):
        reviewed = payload.get("reviewed")
        if not (isinstance(reviewed, dict) and reviewed.get("session") == session):
            return "gerbang rilis: review Lapis 3 bukan dari sesi ini"
        return None
    if not isinstance(vers, dict):
        return "gerbang rilis: bentuk file lapis tak bercap"
    for ver in requested:
        entry = vers.get(ver)
        if not isinstance(entry, dict):
            continue
        ev = entry.get("evidence")
        if not isinstance(ev, dict) or ev.get("session") != session:
            return f"gerbang rilis: bukti {ver} bukan dari sesi ini"
        if current is not None and ev.get("source_fingerprint") != current:
            return f"gerbang rilis: bukti {ver} atas isi module yang lain"
        if entry.get("scenario_reuse"):
            return f"gerbang rilis: sebagian skenario {ver} dipakai ulang dari bukti lama"
    return None


def plan_layer(path, requested, src_mtime, src_path, provenance=None, *, current=None,
               release_session=None):
    """Putuskan reuse/rerun satu file lapis + alasannya.

    `provenance` = INPUT KEDUA lapis ini (selain source module), bila punya. Tiap lapis punya
    satu, dan membandingkan mtime module saja membuat perubahan pada input kedua itu tak pernah
    menyala di file lapis yang dipakai ulang:
      {"kind": "ruleset", "files": [...], "mtime": float}  — Lapis 1: aturan KB baru ditambahkan
      {"kind": "image", "expect": {versi: tag}}             — Lapis 2/4: tag-map di-bump, jadi
          file lapis lama memvonis core yang BERBEDA dari yang jadi target sekarang

    Dulu param ini bernama `ruleset` dan hanya Lapis 1 yang mengisinya — padahal alasan yang
    ditulisnya berlaku sama persis untuk Lapis 2/4, yang bahkan SUDAH mencatat tag/image-nya dan
    tak dibaca siapa pun. Bentuk umum ini supaya input kedua Lapis 3 (kontrak lensa adversarial)
    punya rumah kalau nanti dipasang, bukan jadi korban berikutnya.

    Kesegaran atas source: bila `current` (fingerprint cakupan "layers") diberi DAN tiap versi
    diminta di file bercap `evidence` (_layer_stamps), yang dinilai ISI — cap == `current` ->
    segar, berapa pun mtime-nya; beda -> rerun. File tanpa cap (lama, adversarial) -> gerbang
    mtime lama (`src_mtime`). `release_session` (gerbang rilis, --release): bukti wajib dari
    sesi itu (release_gate_reason) sebelum aturan lain dinilai.
    """
    p = Path(path)
    if not p.is_file():
        return {"reuse": False, "reason": "file lapis belum ada", "path": str(p)}
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"reuse": False, "reason": f"file lapis tak terbaca ({str(e)[:60]})", "path": str(p)}
    is_obj = isinstance(payload, dict)
    if release_session is not None:
        why = (release_gate_reason(payload, requested, release_session, current) if is_obj
               else "gerbang rilis: file lapis bukan JSON object")
        if why:
            return {"reuse": False, "reason": why, "path": str(p)}
    stamps = _layer_stamps(payload, requested) if (current is not None and is_obj) else None
    reviewed_fp = _reviewed_layers_fp(payload) if (current is not None and is_obj) else None
    if stamps is not None:
        changed = [ver for ver, ev in stamps if ev.get("source_fingerprint") != current]
        if changed:
            return {"reuse": False, "path": str(p),
                    "reason": f"isi module berubah sejak bukti ({', '.join(changed)})"}
    elif reviewed_fp is not None:
        if reviewed_fp != current:
            return {"reuse": False, "path": str(p),
                    "reason": "isi module berubah sejak review Lapis 3"}
    else:
        try:
            age = p.stat().st_mtime
        except OSError:
            return {"reuse": False, "reason": "mtime file lapis tak terbaca", "path": str(p)}
        if age <= src_mtime:
            where = f" ({src_path})" if src_path else ""
            return {"reuse": False, "reason": f"module lebih baru dari file lapis{where}",
                    "path": str(p)}
    kind = (provenance or {}).get("kind")
    if kind == "ruleset":
        recorded = payload.get("ruleset")
        if not isinstance(recorded, dict) or not recorded.get("files"):
            return {"reuse": False, "path": str(p),
                    "reason": "file lapis tak mencatat ruleset yang memproduksinya"}
        if set(recorded.get("files") or []) != set(provenance["files"]):
            return {"reuse": False, "path": str(p),
                    "reason": "ruleset berbeda dari yang memproduksi file lapis"}
        if provenance["mtime"] > float(recorded.get("mtime") or 0.0):
            return {"reuse": False, "path": str(p), "reason": "ruleset lebih baru dari file lapis"}
    elif kind == "image":
        # Versi yang TAK ada di file lapis dilewati di sini — itu celah cakupan, dan pemeriksaan
        # `missing` di bawah yang menjawabnya dengan alasan yang benar.
        vers = payload.get("versions") or {}
        for ver in requested:
            entry = vers.get(ver)
            if not isinstance(entry, dict):
                continue
            recorded_tag = entry.get("tag")
            expect = (provenance.get("expect") or {}).get(ver)
            if not recorded_tag:
                return {"reuse": False, "path": str(p),
                        "reason": "file lapis tak mencatat tag image yang memproduksinya"}
            if expect and recorded_tag != expect:
                return {"reuse": False, "path": str(p),
                        "reason": f"image berbeda dari yang memproduksi file lapis "
                                  f"({ver}: {recorded_tag} vs {expect})"}
    covered = layer_versions(payload)
    if covered is None:
        return {"reuse": False, "reason": "cakupan versi file lapis tak bisa dipastikan", "path": str(p)}
    # Nol versi diminta = `set() - covered` kosong = "cakupan cocok" secara vakum, dan justru
    # skrip yang tugasnya MENOLAK bukti basi yang mengucapkannya. File lapis yang meninjau versi
    # yang sama sekali lain pun lolos. Kembaran gerbang himpunan kosong di ps-aggregate; dijaga
    # di sini juga karena plan_layer bisa diimpor, bukan cuma dipanggil lewat main().
    if not requested:
        return {"reuse": False, "path": str(p),
                "reason": "cakupan tak bisa dinilai atas nol versi diminta"}
    missing = sorted(set(requested) - covered)
    if missing:
        return {"reuse": False, "reason": f"cakupan kurang: {', '.join(missing)}", "path": str(p)}
    if stamps is not None or reviewed_fp is not None:
        return {"reuse": True, "reason": "isi module sama dgn saat bukti & cakupan versi cocok",
                "path": str(p)}
    return {"reuse": True, "reason": "lebih baru dari module & cakupan versi cocok", "path": str(p)}


def per_version_path(reports_dir, module_name, layer, ver):
    """Path file lapis PER-VERSI — `<reports>/<module>-<lapis>-<versi>.json`.

    Diturunkan dari (folder laporan, module, lapis, versi) di dalam skrip, tak pernah dari
    daftar yang diketik pemanggil: gerbang identitas file lapis kanonik (ps-run-layer.layer_file)
    berlaku sama di sini — bukti tak bisa mendarat di file module/lapis/versi lain. Segmen versi
    selalu ada, jadi tak pernah bentrok dengan nama kanonik `<module>-<lapis>.json`.
    """
    return Path(reports_dir) / f"{module_name}-{layer}-{ver}.json"


def prov_for(layer, versions, ruleset, tag_map):
    """Provenance (INPUT KEDUA) satu lapis atas himpunan versi ini — lihat plan_layer.

    Satu pemilik untuk "input kedua lapis apa": mode kanonik & mode per-versi memanggil fungsi
    yang SAMA, jadi keduanya tak bisa mendrift. static -> ruleset; flashlight/e2e -> image (tag
    yang diharapkan diresolve lewat ps-flashlight-run, bukan disalin); adversarial -> None
    (judgment model belum punya jejak yang bisa dibandingkan).
    """
    if layer == "static":
        return {"kind": "ruleset", **ruleset}
    if layer in ("flashlight", "e2e", "scenario"):
        # scenario ikut kanal image: ia mem-boot core yang sama, jadi bukti dari tag lain
        # sama basinya seperti pada flashlight/e2e.
        return {"kind": "image", "expect": {v: fl.resolve_tag(tag_map, v) for v in versions}}
    return None


def plan_per_version(reports_dir, module_name, requested, src_mtime, rel, ruleset, tag_map, *,
                     e2e_cells, current=None, release_session=None, shadow_ctx=None,
                     scenario_na=False):
    """Vonis reuse/rerun tiap (lapis, versi) atas file per-versi, tiap versi DINILAI SENDIRI.

    Inti siklus version-first: file per-versi 9.1 yang basi tak menyeret file 8.1 yang segar ke
    rerun — beda dengan file kanonik satu-untuk-semua-versi yang satu patch source membasikannya
    serentak. Tiap file per-versi mestinya bercakupan PERSIS {versi}-nya; plan_layer([versi])
    menuntut itu (cakupan kurang/lebih -> rerun beralasan). Deterministik: urutan versi mengikuti
    `requested`, urutan lapis mengikuti LAYERS.

    Lapis `e2e` TIDAK dinilai dari file: `layers.e2e` = entri sel versi itu dari `e2e_cells`
    (hasil plan_e2e_cells, wajib), berkunci browser `{reuse, reason, path}`; `rerun` memuat
    `e2e` selama salah satu browser versi itu reuse=false.
    """
    out = {}
    for ver in requested:
        layers = {}
        for layer in LAYERS:
            if layer == "e2e":
                layers[layer] = dict(e2e_cells.get(ver) or {})
                continue
            path = per_version_path(reports_dir, module_name, layer, ver)
            if layer == "scenario" and scenario_na:
                layers[layer] = scenario_not_applicable(path)
                continue
            layers[layer] = plan_layer(path, [ver], src_mtime, rel,
                                       provenance=prov_for(layer, [ver], ruleset, tag_map),
                                       current=current, release_session=release_session)
            if shadow_ctx is not None:
                layers[layer] = apply_shadow(layers[layer], path, layer, [ver], shadow_ctx)
                if layer == "scenario":
                    layers[layer] = apply_scenario_reuse(layers[layer], path, [ver], shadow_ctx)
        out[ver] = {"layers": layers, "rerun": _rerun_list(layers)}
    return out


def _rerun_list(layers):
    """Lapis yang rerun, urut LAYERS. `e2e` (berkunci browser) rerun bila ada sel reuse=false."""
    out = []
    for layer in LAYERS:
        entry = layers.get(layer)
        if entry is None:
            continue
        if layer == "e2e":
            if any(not c["reuse"] for c in entry.values()):
                out.append(layer)
        elif not entry["reuse"]:
            out.append(layer)
    return out


def canonical_e2e_layer(e2e_cells):
    """Bentuk `layers.e2e` mode kanonik: {browser: {ver: {reuse, reason, path}}} atas sel terkonfigurasi."""
    out = {}
    for ver, row in e2e_cells.items():
        for browser, entry in row.items():
            out.setdefault(browser, {})[ver] = entry
    return out


def mirror_adversarial(per_version, adversarial):
    """`per_version[V].layers.adversarial` = cermin status Lapis 3 KANONIK (satu review
    lintas-versi; file per-versi tak pernah ada) dan `rerun` V memuatnya hanya bila review
    kanonik tak reuse. Dulu menunjuk `<module>-adversarial-<V>.json` ("file lapis belum ada"),
    jadi `rerun` selalu memuat adversarial walau `adversarial.reuse` true (midtrans
    2026-12-15: agen bingung di plan terakhir)."""
    for entry in per_version.values():
        entry["layers"]["adversarial"] = {
            "reuse": bool(adversarial.get("reuse")), "canonical": True,
            "path": adversarial.get("path"),
            "reason": f"cermin `adversarial` top-level: {adversarial.get('reason')}"}
        entry["rerun"] = _rerun_list(entry["layers"])


def per_version_rollup(per_version, e2e_cells):
    """Roll-up Fase 2: `all_reuse` + matriks (lapis, versi[, browser]) yang masih rerun.

    Mode kanonik selalu punya roll-up `rerun` top-level; mode per-versi dulu tidak, jadi
    model meng-union sampai 4 lapis x N versi boolean DENGAN TANGAN di tiap iterasi loop
    konvergensi — hitung/banding murni dengan satu jawaban benar.

    `per_version_capable` menandai cara tiap entri diproduksi: `ps-run-layer.py` hanya
    menjalankan/menyatukan lapis PER-VERSI (flashlight, e2e); `static` ditulis per-versi oleh
    pemanggil lewat `-o`, sedangkan `adversarial` sama sekali tak punya bentuk per-versi —
    ia satu review lintas-versi di Fase 2.

    Entri lapis non-e2e dibatasi versi di `per_version` (--versions), urut versi lalu LAYERS.
    Entri `e2e` menyusul, meliputi SETIAP sel terkonfigurasi di `e2e_cells` yang tak punya
    bukti lulus, berapa pun --versions (urut versi numerik lalu psm_e2e_browsers), dan
    membawa `browser` + `reason`. `all_reuse` = tiap `per_version[V].rerun` kosong
    (`adversarial` di sana = cermin status kanonik, mirror_adversarial).
    """
    matrix = []
    for ver, entry in per_version.items():
        for layer in entry["rerun"]:
            if layer == "e2e":
                continue
            matrix.append({"layer": layer, "version": ver,
                           "per_version_capable": layer in PER_VERSION_LAYERS})
    for ver, row in e2e_cells.items():
        for browser, cell in row.items():
            if not cell["reuse"]:
                matrix.append({"layer": "e2e", "version": ver, "browser": browser,
                               "reason": cell["reason"],
                               # e2e dijalankan lewat `--cells`, bukan `--per-version` (exit 2)
                               "per_version_capable": False})
    return {"all_reuse": all(not e["rerun"] for e in per_version.values()),
            "rerun_matrix": matrix}


# --- Fase 1: phase1_reuse & clean (cell-contract.md > Plan > Phase 1) ---------------
# Lapis yang TAK menggerbang Fase 1: e2e (diurus tier) dan adversarial (Fase 2).
PHASE1_FREE_LAYERS = ("e2e", "adversarial")
# Lapis per-versi yang dinilai `clean` + kunci temuan yang diwajibkan gerbang bentuknya
# (sama dgn gerbang ps-aggregate main: static membaca id/severity/message langsung).
CLEAN_LAYERS = (("static", ("id", "severity", "message")), ("flashlight", ()), ("scenario", ()))
_AGG = {"mod": None}


def phase1_reuse_of(rerun):
    """True bila tak ada lapis selain e2e/adversarial di daftar `rerun`."""
    return all(layer in PHASE1_FREE_LAYERS for layer in rerun)


def _aggregate():
    """ps-aggregate dimuat MALAS (ia memuat modul ini saat impor; ia membawa instans
    ps_plan_layers-nya sendiri). Dipakai hanya untuk fungsi lapis + validate_layer_shape."""
    if _AGG["mod"] is None:
        _AGG["mod"] = load_sibling(Path(__file__).resolve().parent / "ps-aggregate.py",
                                   "ps_aggregate")
    return _AGG["mod"]


def _list_of_objects(val):
    return isinstance(val, list) and all(isinstance(x, dict) for x in val)


def _scenario_shape_notes(payload, ver):
    """Gerbang bentuk tambahan payload skenario: `versions[ver].scenarios` dan `steps` tiap
    skenario, bila ada, harus list objek (scenario_layer membacanya dgn .get)."""
    versions = payload.get("versions")
    if not isinstance(versions, dict):  # validate_layer_shape sudah menandainya; jangan crash
        return []
    entry = versions.get(ver)
    if not isinstance(entry, dict) or "scenarios" not in entry:
        return []
    scen = entry["scenarios"]
    if not _list_of_objects(scen):
        return [f"versions['{ver}'].scenarios harus list objek"]
    return [f"versions['{ver}'].scenarios[{i}].steps harus list objek"
            for i, sc in enumerate(scen) if "steps" in sc and not _list_of_objects(sc["steps"])]


def version_clean(reports_dir, module_name, ver, skip=()):
    """`per_version[V].clean` untuk V yang phase1_reuse-nya true: tak satu pun file per-versi
    Lapis 1, 2, 5 V memuat temuan pemblokir (severity `error`) menurut fungsi lapis
    ps-aggregate; lapis inconclusive tanpa temuan seperti itu = bersih.

    File yang tak termuat, gagal validate_layer_shape, atau payload skenario yang
    `versions[V].scenarios`/`steps`-nya bukan list objek -> PlanInputError (exit 2) yang
    menyebut path-nya. Ketiga file selalu dimuat & divalidasi.
    """
    agg = _aggregate()
    layer_fn = {"static": agg.static_layer, "flashlight": agg.flashlight_layer,
                "scenario": agg.scenario_layer}
    blocking = False
    for layer, keys in CLEAN_LAYERS:
        if layer in skip:  # Lapis 5 tak berlaku (module tanpa spec): tak ada file yang dinilai
            continue
        path = per_version_path(reports_dir, module_name, layer, ver)
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise PlanInputError(f"file lapis tak termuat: {path} ({e})") from None
        if not isinstance(payload, dict):
            raise PlanInputError(f"file lapis bukan objek JSON: {path}")
        shape = agg.validate_layer_shape(payload, keys)
        if layer == "scenario":
            shape += _scenario_shape_notes(payload, ver)
        if shape:
            raise PlanInputError(f"file lapis tak lolos gerbang bentuk: {path} ({'; '.join(shape)})")
        try:
            res = layer_fn[layer](payload, ver)
        except (AttributeError, TypeError, KeyError, ValueError, IndexError) as e:
            # Bentuk bersarang yang lolos gerbang tapi tetap tak terbaca. Sebut tipe galatnya:
            # bila file-nya tampak sah, ini bisa bug fungsi lapis, bukan file rusak.
            raise PlanInputError(f"file lapis tak terbaca fungsi lapis: {path} "
                                 f"({type(e).__name__}: {e}; bila file tampak sah, "
                                 f"kemungkinan bug skrip)") from None
        if any(isinstance(f, dict) and f.get("severity") == agg.ERROR
               for f in res.get("findings") or []):
            blocking = True
    return not blocking


def _e2e_scenario_notes(module_dir):
    return _e2e_specs(module_dir)[1]


def _e2e_specs(module_dir):
    """(valid specs in run order, notes) from ps-e2e-run.discover_scenarios.

    Catatan spec authored yang DILEWATI (JSON rusak / tanpa expect_*) — milik ps-e2e-run.

    Diimpor malas & by-path: aturan "spec mana yang sah" hanya boleh punya satu pemilik,
    dan menyalinnya ke sini akan jadi implementasi kedua yang mendrift diam-diam. Impor
    di dalam fungsi supaya pemanggil lain (ps-aggregate -> modul ini) tak ikut menyeretnya.
    Daftar sumber (dulu juga dikembalikan) DIHAPUS: e2e_scenarios cuma echo nama file, nol
    pembaca — cakupan authored sudah dipikul e2e_smoke_only di agregat.
    """
    e2e_path = Path(__file__).resolve().parent / "ps-e2e-run.py"
    if not e2e_path.is_file():
        return [], []
    spec = importlib.util.spec_from_file_location("ps_e2e_run", e2e_path)
    if not (spec and spec.loader):
        return [], []
    e2e = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(e2e)
    return e2e.discover_scenarios(module_dir)


def _parse_scope_versions(raw):
    """--versions (string koma, atau list bila diisi --config) -> list unik urut tertulis."""
    items = raw if isinstance(raw, list) else str(raw or "").split(",")
    out = []
    for v in items:
        v = str(v).strip()
        if v and v not in out:
            out.append(v)
    return out


# --- Lapis 3 di output per-versi & next_commands (additif) -------------------------------
# Satu panggilan plan cakupan-run (--per-version) per iterasi menjawab semua yang dulu butuh
# dua panggilan (plan loop V + plan kanonik untuk reuse adversarial) dan prosa perakit
# perintah: `adversarial` (reuse kanonik Lapis 3 + cek multistore + kembalian lensa yang
# menunggu digabung) dan `next_commands` (baris perintah persis langkah berikutnya). Fungsi di
# bawah murni tambahan: derivasi lapis/tier di atas tak disentuh.
LENSES = ("sec", "cart", "xver", "perf")
# Nilai efektif (keputusan module, else default project) selalu ya/tidak. "none" dulu berarti
# "belum ada keputusan" dan membuat validate meninjau scope toko di project ber-default tidak.
MULTISTORE_VALUES = ("ya", "tidak")
DOCKER_RUN_LAYERS = ("flashlight", "scenario")
COMBINED_RUN_LAYER = "flashlight,scenario"   # = ps-run-layer COMBINED_LAYER


def lens_path(reports_dir, module_name, lens, layers_fp, session):
    """Path kembalian SATU lensa Lapis 3:
    `<reports>/<module>-lens-<lensa>-<session>-<layers_fp[:16]>.json`.

    Fingerprint di nama = isi cakupan "layers" saat lensa di-spawn; sesi = token run itu. Lensa
    yang di-spawn atas isi lain atau di sesi lain tak pernah terbaca sebagai kembalian sekarang
    (ps-wrap-up membuangnya — mode rilis hanya menerima review sesi ini), dan perbaikan spec
    E2E/dokumentasi tak mengubah nama — kembalian tetap sah lintas loop-balik spec-only
    (adversarial-lens.md > Gabung)."""
    if lens not in LENSES:
        raise ValueError(f"lensa tak dikenal: {lens!r}")
    return Path(reports_dir) / f"{module_name}-lens-{lens}-{session}-{layers_fp[:16]}.json"


def lens_files(reports_dir, module_name, layers_fp, session):
    return {lens: str(lens_path(reports_dir, module_name, lens, layers_fp, session))
            for lens in LENSES}


LENS_INDEX_DIR = "psm-lens-index"   # di temp sistem: DI LUAR folder laporan (konteks bersih lensa)


CORE_SRC_DIR = "psm-core"


def core_src_dir(tag):
    """Folder salinan source core PrestaShop image flashlight `<tag>` (ps-core-src.py)."""
    return Path(tempfile.gettempdir()) / CORE_SRC_DIR / tag


def lens_index_files(module_name, layers_fp):
    """{lensa: path indeks} — cermin ps-lens-index.index_path; tag = 16 hex awal fingerprint isi,
    jadi indeks dipakai ulang selama isi module tak berubah."""
    base = Path(tempfile.gettempdir()) / LENS_INDEX_DIR
    return {lens: str(base / f"{module_name}-{layers_fp[:16]}-{lens}.md") for lens in LENSES}


def pending_lenses(reports_dir, module_name, layers_fp, session):
    """Lensa yang kembaliannya sudah ditulis (sesi & isi sekarang) tapi belum digabung."""
    return [lens for lens in LENSES
            if lens_path(reports_dir, module_name, lens, layers_fp, session).is_file()]


# ---------------------------------------------------------------------------
# Lapis 3 delta: sesudah tambalan, tinjau ulang DIFF-nya, bukan seluruh module
# ---------------------------------------------------------------------------
# Bukti bankwire 1.0.37 (2026-12-14): tiap tambalan mengubah fingerprint, keempat lensa meninjau
# ulang SELURUH module (17k baris), 4 ronde penuh ±3j40m. Sekarang: review penuh sekali per sesi;
# sesudah itu, bila isi berubah dan snapshot review sesi yang sama ada, lensa meninjau diff-nya
# (hunk yang berubah + pemanggil/yang-dipanggil). Temuan lama di luar hunk dibawa dengan baris
# digeser; yang di dalam hunk dinilai ulang lensa delta (aturan Gabung 6, adversarial-lens.md).
SNAPSHOT_DIR = "psm-adversarial-base"
SNAPSHOT_SUFFIXES = (".php", ".tpl", ".twig", ".js", ".css", ".yml", ".yaml", ".xml", ".json",
                     ".sql", ".html", ".neon", ".ini", ".txt", ".csv")
# File teks tanpa sufiks di atas yang tetap ditinjau sebagai teks (nama persis, folder mana pun).
# pengiriman 2026-12-15: .gitignore baru di module -> "file berubah tanpa snapshot teks" -> Lapis 3
# penuh (~28 menit) untuk 8 baris pola git.
SNAPSHOT_NAMES = (".gitignore", ".htaccess")
SNAPSHOT_MAX_BYTES = 2 * 1024 * 1024
DELTA_MAX_LINES = 600        # baris +/- di atas ini -> review penuh
DELTA_MAX_RATIO = 0.25       # atau > 25% baris source teks berubah -> review penuh


def snapshot_root(reports_dir, module_name):
    return Path(reports_dir) / SNAPSHOT_DIR / module_name


def ignore_snapshot_dir(reports_dir):
    """`<reports>/psm-adversarial-base/.gitignore` = `*`: salinan source scratch tak pernah ikut
    `git add` walau folder laporan di-track (paymentconfirmation 2026-12-15: 316 file, 3,5 MB
    tersapu commit, agen reset dua kali). Best-effort."""
    gi = Path(reports_dir) / SNAPSHOT_DIR / ".gitignore"
    try:
        if not gi.is_file():
            gi.parent.mkdir(parents=True, exist_ok=True)
            gi.write_text("# scratch psm-validate (snapshot dasar lensa Lapis 3) — jangan di-commit\n*\n",
                          encoding="utf-8")
    except OSError:
        pass


def _snapshotable(rel):
    parts = rel.split("/")
    return ((rel.lower().endswith(SNAPSHOT_SUFFIXES) or parts[-1] in SNAPSHOT_NAMES)
            and not any(p in ("vendor", "node_modules") for p in parts[:-1]))


SPAWN_SNAPSHOT_KEEP = 3      # snapshot isi saat spawn per module (dasar penyelamatan lensa)


def spawn_snapshot_root(reports_dir, module_name, layers_fp):
    """Salinan isi saat keempat lensa di-spawn (`<module>.spawn-<fp16>`): bila source diubah
    SEBELUM kembaliannya digabung, ps-wrap-up masih bisa menggabungnya sebagai review atas isi
    ITU, dan ronde berikutnya jadi delta atas perubahan sesudahnya (salvage_lens_set)."""
    return Path(reports_dir) / SNAPSHOT_DIR / f"{module_name}.spawn-{layers_fp[:16]}"


def save_spawn_snapshot(module_dir, reports_dir, module_name, layers_fp, session):
    """Simpan snapshot isi saat spawn (sekali per fingerprint & sesi), pangkas ke
    SPAWN_SNAPSHOT_KEEP terbaru. Gagal tak fatal (penyelamatan saja yang hilang). Return path."""
    import shutil
    root = spawn_snapshot_root(reports_dir, module_name, layers_fp)
    meta = read_snapshot_at(root)
    if meta and meta.get("layers_fingerprint") == layers_fp and meta.get("session") == session:
        return root
    try:
        got = save_review_snapshot(module_dir, reports_dir, module_name, layers_fp, session,
                                   root=root)
        mine = sorted((d for d in root.parent.glob(f"{module_name}.spawn-*") if d.is_dir()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
        for old in mine[SPAWN_SNAPSHOT_KEEP:]:
            shutil.rmtree(old, ignore_errors=True)
        return got
    except (OSError, PlanInputError):
        return None


def promote_spawn_snapshot(reports_dir, module_name, layers_fp):
    """Jadikan snapshot spawn fingerprint ini snapshot review (dasar delta). Return bool."""
    import shutil
    src = spawn_snapshot_root(reports_dir, module_name, layers_fp)
    if read_snapshot_at(src) is None:
        return False
    root = snapshot_root(reports_dir, module_name)
    tmp = root.with_name(root.name + f".tmp-{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp)
    shutil.rmtree(root, ignore_errors=True)
    os.replace(tmp, root)
    return True


def unmerged_lens_round(reports_dir, module_name, session, current_fp):
    """Ronde lensa sesi ini yang plan minta di-spawn atas isi LAIN dan belum digabung -> dict
    {layers_fingerprint, spawned_at, lens_files, written} atau None.

    Penanda: snapshot spawn TERBARU sesi ini (save_spawn_snapshot) lebih baru dari file Lapis 3
    terakhir yang ditulis wrap-up, dan isinya bukan isi sekarang. bankwire 2026-12-15: kembalian
    ronde delta 09:25 dibaca di chat lalu langsung ditambal, tak pernah ditulis/digabung -> ronde
    penuh diulang 2 jam kemudian. Kembalian yang ditulis ke `lens_files` lalu digabung masih
    diselamatkan ps-wrap-up (salvage_lens_set) sebagai review isi saat spawn."""
    if not session:
        return None
    adv = Path(reports_dir) / f"{module_name}-adversarial.json"
    try:
        merged_at = adv.stat().st_mtime
    except OSError:
        merged_at = 0.0
    newest = None
    for d in (Path(reports_dir) / SNAPSHOT_DIR).glob(f"{module_name}.spawn-*"):
        meta = read_snapshot_at(d)
        if not meta or meta.get("session") != session:
            continue
        try:
            t = (d / "snapshot.json").stat().st_mtime
        except OSError:
            continue
        if newest is None or t > newest[1]:
            newest = (str(meta.get("layers_fingerprint") or ""), t)
    if newest is None or not newest[0] or newest[0] == current_fp or newest[1] <= merged_at:
        return None
    fp, t = newest
    files = {lens: str(lens_path(reports_dir, module_name, lens, fp, session)) for lens in LENSES}
    written = sorted(lens for lens, f in files.items() if Path(f).is_file())
    # Bukti lensa benar-benar diluncurkan: indeks kanonik isi itu (next_commands.lens_index)
    # atau kembalian yang sudah tertulis. Tanpa bukti = plan hanya diinspeksi lalu module
    # diedit (whatsappchat 15:03/15:16) -> catatan lunak, bukan PERINGATAN.
    launched = bool(written) or any(Path(f).is_file()
                                    for f in lens_index_files(module_name, fp).values())
    return {"layers_fingerprint": fp,
            "spawned_at": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds"),
            "lens_files": files, "written": written, "launched": launched}


def unmerged_round_note(info, merge_cmd):
    """Kalimat peringatan untuk unmerged_lens_round (plan & ps-run-layer memakai yang sama)."""
    written = ", ".join(info["written"]) or "belum ada"
    paths = "; ".join(f"{k}={v}" for k, v in info["lens_files"].items())
    head = ("PERINGATAN: ronde lensa Lapis 3" if info.get("launched", True)
            else "CATATAN: ronde lensa Lapis 3 (tak ada tanda lensanya diluncurkan: indeks "
                 "kanonik & kembalian tak ada)")
    return (f"{head} atas isi {info['layers_fingerprint'][:16]} (plan "
            f"memintanya {info['spawned_at']}) belum digabung, dan isi module sudah berubah sejak "
            f"itu. Bila lensanya sudah diluncurkan: tulis keempat kembaliannya APA ADANYA ke "
            f"{paths} (sudah tertulis: {written}), lalu jalankan {merge_cmd} — wrap-up "
            "menggabungnya sebagai review isi saat spawn, dan ronde berikutnya cukup delta. "
            "Menambal dari temuan tanpa menggabung = ronde itu terbuang dan Lapis 3 penuh diulang. "
            "Bila lensanya tak pernah diluncurkan, abaikan.")


def stale_lens_sets(reports_dir, module_name, session, current_fp):
    """Set LENGKAP (keempat lensa) kembalian sesi ini atas isi LAIN yang snapshot spawn-nya ada
    -> [(layers_fp penuh, mtime terbaru, {lensa: path})], terbaru dulu. Set tak lengkap atau
    tanpa snapshot tak bisa diselamatkan (isi yang ditinjau tak diketahui)."""
    groups = {}
    for f in Path(reports_dir).glob(f"{module_name}-lens-*-{session}-*.json"):
        parts = f.name[len(module_name) + len("-lens-"):-len(".json")].split("-")
        if len(parts) != 3 or parts[0] not in LENSES or parts[1] != session:
            continue
        if parts[2] == current_fp[:16]:
            continue
        groups.setdefault(parts[2], {})[parts[0]] = f
    out = []
    for fp16, files in groups.items():
        if set(files) != set(LENSES):
            continue
        meta = read_snapshot_at(spawn_snapshot_root(reports_dir, module_name, fp16))
        if not meta or meta.get("session") != session \
                or not str(meta.get("layers_fingerprint", "")).startswith(fp16):
            continue
        try:
            newest = max(f.stat().st_mtime for f in files.values())
        except OSError:
            continue
        out.append((meta["layers_fingerprint"], newest, {k: str(v) for k, v in files.items()}))
    return sorted(out, key=lambda x: x[1], reverse=True)


def save_review_snapshot(module_dir, reports_dir, module_name, layers_fp, session, root=None):
    """Simpan salinan source teks yang BARU SAJA ditinjau (dipanggil ps-wrap-up sesudah gabung;
    `root` lain = snapshot spawn). Ditulis ke folder sementara lalu di-rename: snapshot setengah
    jadi tak pernah terbaca."""
    import shutil
    fp, manifest = file_manifest(module_dir, reports_dir, scope="layers")
    if fp != layers_fp:
        return None  # isi berubah sejak lensa di-spawn: tak ada snapshot yang jujur
    root = Path(root) if root is not None else snapshot_root(reports_dir, module_name)
    if root.parent.name == SNAPSHOT_DIR:
        ignore_snapshot_dir(root.parent.parent)
    tmp = root.with_name(root.name + f".tmp-{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "files").mkdir(parents=True)
    kept = {}
    for rel, entry in manifest.items():
        src = Path(module_dir) / rel
        if not _snapshotable(rel) or not entry.startswith("f:"):
            continue
        try:
            if src.stat().st_size > SNAPSHOT_MAX_BYTES:
                continue
            dst = tmp / "files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            kept[rel] = entry
        except OSError:
            continue
    (tmp / "snapshot.json").write_text(json.dumps(
        {"layers_fingerprint": layers_fp, "session": session, "manifest": manifest,
         "files": sorted(kept)}, indent=1), encoding="utf-8")
    shutil.rmtree(root, ignore_errors=True)
    root.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp, root)
    return root


def read_snapshot(reports_dir, module_name):
    return read_snapshot_at(snapshot_root(reports_dir, module_name))


def read_snapshot_at(root):
    try:
        meta = json.loads((root / "snapshot.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return meta if isinstance(meta, dict) and isinstance(meta.get("manifest"), dict) else None


def delta_paths(reports_dir, module_name, layers_fp):
    base = Path(reports_dir) / f"{module_name}-adversarial-delta-{layers_fp[:16]}"
    return base.with_suffix(".diff"), base.with_suffix(".json")


def _hunks(old_lines, new_lines):
    """[[old_start, old_len, new_start, new_len], ...] (1-based) dari difflib, tanpa konteks."""
    import difflib
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
        if tag != "equal":
            out.append([i1 + 1, i2 - i1, j1 + 1, j2 - j1])
    return out


def _read_lines(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def carried_findings(findings, module_name, files, session, base_fp):
    """{lensa: [temuan]} yang akan DIBAWA ronde delta (aturan Gabung 6: temuan review dasar —
    `session` = sesi review dasar, bisa sesi lain bila delta lintas sesi — di luar hunk) — lokasi sudah digeser. Pengelompokan dari awalan id `adv-<lensa>-`; tanpa awalan
    lensa = tak dikirim ke lensa mana pun (tetap dibawa).
    A finding whose own lines were changed comes along with `in_change: true`: the lens has to
    answer it (`resolved`, or reported again). Without this it never saw them, and the merge
    dropped them as if repaired (carousel 2027-01-01: a warning that still held was lost)."""
    out = {}
    for f in findings or []:
        if not (isinstance(f, dict) and f.get("origin") != "visual"
                and f.get("session") == session and f.get("layers_fingerprint") == base_fp):
            continue
        action, where = remap_location(f.get("location"), module_name, files)
        lens = next((x for x in LENSES if str(f.get("id", "")).startswith(f"adv-{x}-")), None)
        if action in ("keep", "recheck") and lens:
            out.setdefault(lens, []).append(
                {k: f[k] for k in ("id", "severity", "message", "fix", "versions") if k in f}
                | {"location": where} | ({"in_change": True} if action == "recheck" else {}))
    return out


def carried_path(reports_dir, module_name, layers_fp, lens):
    return Path(reports_dir) / f"{module_name}-adversarial-delta-{layers_fp[:16]}-carried-{lens}.json"


def plan_delta(module_dir, reports_dir, module_name, layers_fp, session, reviewed, findings=None,
               cross_session_why="tak ada review penuh sesi ini"):
    """(delta_info, None) bila review ulang cukup atas diff; (None, alasan) bila harus penuh.
    Menulis `<module>-adversarial-delta-<fp16>.diff` (unified, konteks 3) dan `.json` (hunk), plus
    `…-carried-<lensa>.json` per lensa yang punya temuan yang akan dibawa (`carried_files`):
    lensa delta menilai apakah diff menyelesaikannya dan boleh mengembalikan `resolved`.
    paymentconfirmation 2026-12-15: temuan yang sudah ditambal (tambalannya di luar hunk lokasi
    temuan) dibawa terus -> 2 ronde ekstra, ~27 menit.
    Review dasar milik sesi LAIN -> delta hanya bila `cross_session_why` None (cross_session_why()
    menilainya); selain itu alasannya jadi `delta_reason`."""
    import difflib
    base_session = reviewed.get("session") if isinstance(reviewed, dict) else None
    if not isinstance(base_session, str) or not base_session:
        return None, "tak ada review penuh sesi ini"
    if base_session != session and cross_session_why:
        return None, cross_session_why
    snap = read_snapshot(reports_dir, module_name)
    if not snap or snap.get("layers_fingerprint") != reviewed.get("layers_fingerprint") \
            or snap.get("session") != base_session:
        return None, "snapshot review terakhir tak ada/tak cocok"
    fp, manifest = file_manifest(module_dir, reports_dir, scope="layers")
    if fp != layers_fp:
        return None, "isi module berubah selama perencanaan"
    old_manifest = snap["manifest"]
    changed = changed_files(old_manifest, manifest)
    if not changed:
        return None, "tak ada file berubah"
    files, diff_parts, changed_lines, total = {}, [], 0, 0
    snap_files = set(snap.get("files") or [])
    for rel in snap_files:
        total += len(_read_lines(snapshot_root(reports_dir, module_name) / "files" / rel))
    for rel in changed:
        in_old, in_new = rel in old_manifest, rel in manifest
        status = "added" if not in_old else "deleted" if not in_new else "modified"
        if any(p in ("vendor", "node_modules") for p in rel.split("/")[:-1]):
            return None, f"file berubah tanpa snapshot teks: {rel}"
        if not _snapshotable(rel):
            # Aset non-teks (gambar, font, arsip): tak ada yang bisa ditinjau sebagai teks, jadi
            # tak memaksa review penuh — dicatat di diff agar lensa memeriksa rujukannya.
            # pengiriman 2026-12-15: logo.gif dihapus -> Lapis 3 penuh ~28 menit.
            files[rel] = {"status": status, "hunks": [], "binary": True}
            diff_parts.append(f"# file non-teks {status}: {rel} (isi tak ditampilkan)")
            continue
        if in_old and rel not in snap_files:
            return None, f"file berubah tanpa snapshot teks: {rel}"
        old = _read_lines(snapshot_root(reports_dir, module_name) / "files" / rel) if in_old else []
        new = _read_lines(Path(module_dir) / rel) if in_new else []
        hunks = _hunks(old, new)
        files[rel] = {"status": status, "hunks": hunks}
        changed_lines += sum(h[1] + h[3] for h in hunks)
        diff_parts += difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}", lineterm="", n=3)
    if changed_lines > DELTA_MAX_LINES or (total and changed_lines > DELTA_MAX_RATIO * total):
        return None, f"diff terlalu besar ({changed_lines} baris berubah dari {total})"
    diff_path, meta_path = delta_paths(reports_dir, module_name, layers_fp)
    for old_file in Path(reports_dir).glob(f"{module_name}-adversarial-delta-*"):
        if not old_file.name.startswith(f"{module_name}-adversarial-delta-{layers_fp[:16]}"):
            old_file.unlink(missing_ok=True)   # hanya delta isi sekarang yang bermakna
    diff_path.write_text("\n".join(diff_parts) + "\n", encoding="utf-8")
    base_fp = reviewed.get("layers_fingerprint")
    carried = carried_findings(findings, module_name, files, base_session, base_fp)
    carried_files = {}
    for lens in LENSES:
        cp = carried_path(reports_dir, module_name, layers_fp, lens)
        if carried.get(lens):
            cp.write_text(json.dumps({"carried": carried[lens]}, indent=1, ensure_ascii=False),
                          encoding="utf-8")
            carried_files[lens] = str(cp)
        else:
            cp.unlink(missing_ok=True)
    info = {"session": session,
            "base_layers_fingerprint": base_fp, "base_session": base_session,
            "cross_session": base_session != session,
            "layers_fingerprint": layers_fp, "changed_lines": changed_lines, "files": files,
            "diff_path": str(diff_path), "carried_files": carried_files}
    meta_path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info, None


def read_delta(reports_dir, module_name, layers_fp, session):
    """Meta delta untuk isi sekarang yang direncanakan SESI INI (ditulis plan_delta), atau None =
    review penuh. Meta sesi lain (atau pra-fitur tanpa `session`) tak pernah berlaku — dan sengaja
    TIDAK dihapus saat ronde penuh di-spawn: sesi lain yang masih menjalankan lensa delta atas isi
    yang sama butuh meta-nya, kalau tidak gabungnya mencatat review sepotong sebagai penuh. Carousel
    2026-12-17 — meta delta sesi harian tertinggal untuk isi yang sama, sesi rilis men-spawn empat
    lensa penuh, lalu gabung menandainya `mode: delta` (`full_reviewed_at: null`) dan bisa membawa
    temuan sesi lama yang dicap ulang sebagai temuan sesi rilis."""
    _diff, meta = delta_paths(reports_dir, module_name, layers_fp)
    try:
        info = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not (isinstance(info, dict) and info.get("layers_fingerprint") == layers_fp
            and info.get("session") == session):
        return None
    return info


LOCATION_RE = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+)(?P<rest>(?:-\d+)?.*)$")


def remap_location(location, module_name, files):
    """Geser lokasi temuan lama ke penomoran baru. Return (aksi, lokasi):
    ("keep", lokasi-baru) — di luar hunk; ("recheck", awal hunk di penomoran baru) — barisnya
    sendiri berubah, lensa delta wajib menjawabnya; ("drop", alasan) — file dihapus; lokasi tanpa `path:line` atau file tak berubah -> keep apa adanya."""
    m = LOCATION_RE.match(str(location or "").strip())
    if not m:
        return "keep", location
    path = m.group("path")
    marker = f"{module_name}/"
    # Kunci `files` relatif ke root module. Path temuan bisa relatif (`views/x.tpl`), berawalan
    # nama module (`mymod/views/x.tpl`), atau ber-root project (`modules/mymod/views/x.tpl`).
    # Coba path apa adanya DULU: memotong di kemunculan pertama `<module>/` merusak path
    # relatif yang punya subfolder bernama sama dengan module (`views/templates/admin/
    # whatsappchat/...` -> `helpers/...`, file tak ketemu, temuan lama tertahan di baris basi —
    # ditemukan & ditambal lokal di project whatsappchat, Des 2026).
    candidates = [path]
    if path.startswith(marker):
        candidates.append(path[len(marker):])
    if f"/{marker}" in path:
        candidates.append(path.split(f"/{marker}", 1)[1])
    if marker in path:
        candidates.append(path.split(marker, 1)[1])
    rel, info = path, None
    for candidate in candidates:
        if candidate in files:
            rel, info = candidate, files[candidate]
            break
    if info is None:
        return "keep", location
    if info["status"] == "deleted":
        return "drop", f"file {rel} dihapus"
    line, shift = int(m.group("line")), 0
    end_m = re.match(r"^-(\d+)", m.group("rest") or "")
    end = max(line, int(end_m.group(1))) if end_m else line
    for o_start, o_len, n_start, n_len in sorted(info["hunks"]):
        # Hunk ganti/hapus menimpa baris lama [o_start, o_start+o_len); sisipan murni (o_len 0)
        # masuk SEBELUM baris lama o_start, jadi ia di dalam rentang bila line < o_start <= end.
        # Dulu sisipan di tengah rentang tak dihitung: temuan yang diperbaiki dgn menyisipkan
        # baris tetap terbawa, dan orkestrator menyunting kosmetik demi menyentuh barisnya
        # (whatsappchat & paymentconfirmation, Des 2026).
        if (o_len and o_start <= end and line < o_start + o_len) or (
                not o_len and line < o_start <= end):
            return "recheck", f"{path}:{max(1, n_start)}"
        if line >= o_start + o_len:      # hunk seluruhnya sebelum baris ini (sisipan murni: o_len 0)
            shift += n_len - o_len
    return "keep", f"{path}:{line + shift}{_shift_range(m.group('rest'), shift)}"


def _shift_range(rest, shift):
    m = re.match(r"^-(\d+)(.*)$", rest or "")
    return f"-{int(m.group(1)) + shift}{m.group(2)}" if m else (rest or "")


PREVIOUS_SESSION_MAX_AGE = 6 * 3600


def previous_session(path, session, now=None):
    """Review Lapis 3 terakhir dari sesi LAIN yang masih baru -> {session, reviewed_at} atau None.
    pengiriman 2026-12-15: token sesi hilang sesudah kompaksi, agen mencetak token baru, plan
    menjawab "tak ada review penuh sesi ini" -> 4 lensa penuh (~15-20 menit) padahal ronde delta
    atas review sesi yang sama cukup. Petunjuk ini memberi token lamanya untuk dipulihkan."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        mtime = Path(path).stat().st_mtime
    except (OSError, json.JSONDecodeError):
        return None
    reviewed = data.get("reviewed") if isinstance(data, dict) else None
    prev = reviewed.get("session") if isinstance(reviewed, dict) else None
    now = time.time() if now is None else now
    if not (isinstance(prev, str) and valid_session(prev) and prev != session
            and now - mtime <= PREVIOUS_SESSION_MAX_AGE):
        return None
    return {"session": prev,
            "reviewed_at": datetime.fromtimestamp(mtime, timezone.utc).isoformat(timespec="seconds")}


def previous_session_note(info, plan_cmd_hint="--session"):
    return (f"PERINGATAN: review Lapis 3 terakhir milik sesi {info['session']} "
            f"({info['reviewed_at']}), bukan sesi ini. Bila token sesi hilang (mis. sesudah "
            f"kompaksi) dan review itu milik percakapan ini: JANGAN spawn lensa penuh — ulangi plan "
            f"dengan {plan_cmd_hint} {info['session']} (ronde delta, bukti sesi itu tetap berlaku). "
            f"Abaikan bila ini memang sesi baru.")


CROSS_SESSION_FULL_MAX_AGE = 24 * 3600
# Usia maksimum review DASAR sesi lain untuk ronde delta. Dulu = PREVIOUS_SESSION_MAX_AGE (6 jam,
# milik petunjuk token sesi), jadi jeda semalam (kerja malam, lanjut pagi) selalu jatuh ke review
# penuh (pengiriman/iqitelementor 2026-12-16). Usia tak memengaruhi kebenaran delta (snapshot dasar
# = isi yang ditinjau, diff dihitung atas isi sekarang); pengamannya ambang ukuran diff dan jangkar
# review penuh <= CROSS_SESSION_FULL_MAX_AGE — maka batasnya disamakan.
CROSS_SESSION_BASE_MAX_AGE = CROSS_SESSION_FULL_MAX_AGE


def _iso_ts(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def review_anchor_times(path, reviewed):
    """(waktu review terakhir, waktu review PENUH terakhir di rantai delta-nya) sebagai epoch.
    `reviewed_at`/`full_reviewed_at` ditulis ps-wrap-up; file pra-fitur: waktu review = mtime
    file, jangkar = waktu itu bila review-nya penuh (`mode` absen = pra-delta = penuh), selain itu
    None (rantai delta yang jangkarnya tak tercatat)."""
    at = _iso_ts(reviewed.get("reviewed_at"))
    if at is None:
        try:
            at = Path(path).stat().st_mtime
        except OSError:
            return None, None
    full = _iso_ts(reviewed.get("full_reviewed_at"))
    if full is None and reviewed.get("mode", "full") == "full":
        full = at
    return at, full


def cross_session_why(path, reviewed, session, release, now=None):
    """None = review dasar dari sesi LAIN boleh jadi dasar ronde delta; selain itu alasannya.
    pengiriman 2026-12-15: tiap ronde psm-develop membuka sesi baru, jadi Lapis 3 selalu penuh
    (4 lensa, 28 menit atas 14.790 baris) padahal diff sejak review sesi sebelumnya (3,5 jam)
    488 baris = 3,3 % — ronde delta di sesi yang sama 5-7 menit. Batas: review dasar <= 24 jam,
    review PENUH terakhir rantainya <= 24 jam (rantai delta tak hanyut tanpa batas), dan mode
    rilis tetap penuh (gerbang rilis menuntut review penuh sesi rilis itu)."""
    if not isinstance(reviewed, dict) or reviewed.get("session") == session:
        return None
    if release:
        return "mode rilis: review pertama sesi rilis selalu penuh"
    now = time.time() if now is None else now
    at, full = review_anchor_times(path, reviewed)
    if at is None or now - at > CROSS_SESSION_BASE_MAX_AGE:
        return (f"review dasar milik sesi lain dan lebih tua dari "
                f"{CROSS_SESSION_BASE_MAX_AGE // 3600} jam")
    if full is None:
        return "review dasar sesi lain tanpa jangkar review penuh tercatat"
    if now - full > CROSS_SESSION_FULL_MAX_AGE:
        return (f"review penuh terakhir rantai delta lebih tua dari "
                f"{CROSS_SESSION_FULL_MAX_AGE // 3600} jam")
    return None


def adversarial_status(reports_dir, module_name, requested, src_mtime, rel, layers_fp, session,
                       *, release_session=None, multistore=None, module_dir=None,
                       shadow_ctx=None):
    """Reuse Lapis 3 kanonik (= `layers.adversarial` mode kanonik) + cek multistore.

    `multistore` (ya|tidak, nilai efektif) diberi -> reuse juga menuntut
    `reviewed.multistore` file adversarial sama (key absen = file pra-fitur, tak pernah sama);
    None -> tak dicek (`multistore_checked: false`, orkestrator membandingkan sendiri).
    `spawn` = keempat lensa perlu di-spawn: tak reuse dan belum ada kembalian lensa atas isi
    sekarang (lensa yang masih jalan = state orkestrator, tak terlihat di sini).
    `mode` = "delta" (tinjau diff sejak review terakhir, sesi ini atau sesi lain yang baru —
    cross_session_why: `delta` berisi path diff + hunk) atau
    "full" (`delta_reason` menyebut kenapa bukan delta); butuh `module_dir`, tanpa itu selalu full.
    `docker_concurrent` = mode delta: Lapis 2/5 versi tuan rumah boleh jalan bersamaan dengan lensa.
    `shadow_ctx` (incremental_context / ctx plan) -> saklar kelas (apply_adversarial_shadow):
    review lama tetap dipakai bila hanya kelas menyala yang tak membasikan Lapis 3 berubah."""
    path = Path(reports_dir) / f"{module_name}-adversarial.json"
    entry = plan_layer(path, requested, src_mtime, rel, provenance=None, current=layers_fp,
                       release_session=release_session)
    if release_session is None:  # gerbang rilis Lapis 3 menilai sesi saja, bukan isi: dijaga di sini
        entry = apply_adversarial_shadow(entry, path, shadow_ctx)
    entry = dict(entry, multistore_checked=multistore is not None)
    # Nilai multistore review dasar dibandingkan juga saat isi sudah berubah (reuse sudah false):
    # ronde delta membawa temuan lama di luar hunk, dan temuan "kurang id_shop" dari review
    # ber-`ya` tak boleh ikut ke run ber-`tidak` (atau sebaliknya: scope yang tak pernah ditinjau).
    multistore_changed = None
    if multistore is not None:
        try:
            reviewed = json.loads(path.read_text(encoding="utf-8")).get("reviewed")
        except (OSError, json.JSONDecodeError, AttributeError):
            reviewed = None
        got = reviewed.get("multistore") if isinstance(reviewed, dict) else None
        if got != multistore:
            if entry["reuse"]:
                entry.update(reuse=False, reason=f"keputusan multistore review ({got or 'absen'}) "
                                                 f"!= keputusan efektif ({multistore})")
            if isinstance(reviewed, dict):
                multistore_changed = (f"nilai multistore berubah sejak review dasar "
                                      f"({got or 'absen'} -> {multistore})")
    entry["previous_session"] = None if entry["reuse"] else previous_session(path, session)
    # Dinilai SEBELUM snapshot spawn baru disimpan: sesudahnya snapshot terbaru = isi sekarang.
    entry["unmerged_round"] = unmerged_lens_round(reports_dir, module_name, session, layers_fp)
    pending = pending_lenses(reports_dir, module_name, layers_fp, session)
    entry.update(pending_lenses=pending,
                 lens_files=lens_files(reports_dir, module_name, layers_fp, session),
                 lens_index_files=lens_index_files(module_name, layers_fp),
                 lens_index_tag=layers_fp[:16],
                 spawn=not entry["reuse"] and not pending)
    if entry["spawn"] and module_dir is not None:
        # Isi yang akan ditinjau lensa: bila source diubah sebelum kembaliannya digabung,
        # ps-wrap-up masih bisa menggabungnya atas isi ini (lalu ronde berikutnya delta).
        entry["spawn_snapshot"] = bool(save_spawn_snapshot(module_dir, reports_dir, module_name,
                                                           layers_fp, session))
    mode, delta, why = "full", None, "tak dinilai (module_dir tak diberikan)"
    if entry["reuse"]:
        why = "reuse"
    elif multistore_changed and not pending:
        # Review penuh: tak ada temuan review dasar yang dibawa. Meta delta sesi ini atas isi yang
        # sama (plan sebelum nilainya berubah) dibuang, supaya gabung ronde ini tak membacanya.
        why = multistore_changed
        if read_delta(reports_dir, module_name, layers_fp, session) is not None:
            for stale in delta_paths(reports_dir, module_name, layers_fp):
                stale.unlink(missing_ok=True)
    elif module_dir is not None:
        delta = read_delta(reports_dir, module_name, layers_fp, session) if pending else None
        if delta is None and not pending:
            try:
                prev = json.loads(path.read_text(encoding="utf-8"))
                reviewed, prev_findings = prev.get("reviewed"), prev.get("findings")
            except (OSError, json.JSONDecodeError, AttributeError):
                reviewed, prev_findings = None, None
            delta, why = plan_delta(module_dir, reports_dir, module_name, layers_fp, session,
                                    reviewed, prev_findings,
                                    cross_session_why(path, reviewed, session,
                                                      release_session is not None))
        elif delta is None:
            why = "lensa yang tertunda di-spawn penuh"
        if delta is not None:
            mode, why = "delta", None
    entry.update(mode=mode, delta=delta, delta_reason=why)
    # Ronde DELTA (baru di-spawn atau lensanya masih bekerja): Lapis 2/5 versi tuan rumah boleh
    # jalan bersamaan dengan lensa; E2E & versi lain tetap menunggu. Delta = tambalan kecil atas
    # isi yang sudah ditinjau, peluang lensa memaksa tambalan rendah; di ronde penuh
    # hanya Lapis 2 (entri pertama `host_layers`) yang boleh; Lapis 5 menunggu lensa.
    # Inferensi lensa memakai model lokal di mesin lain, jadi container tak memperlambatnya.
    entry["docker_concurrent"] = mode == "delta"
    if delta and delta.get("cross_session"):
        entry["previous_session"] = None   # review sesi lain sudah dipakai sebagai dasar delta
    return entry


def _cmd(script, *args):
    import shlex
    return shlex.join(["uv", "run", str(Path(__file__).resolve().parent / script),
                       *[str(a) for a in args]])


def lenses_merge_cmd(module_path, reports_dir, session, config=None, multistore=None):
    """Perintah gabung kembalian lensa (ps-wrap-up --lenses-only) — plan kanonik, peringatan ronde
    yang belum digabung, dan ps-run-layer memakai bentuk yang sama."""
    return _cmd("ps-wrap-up.py", module_path, "--reports-dir", reports_dir, "--session", session,
                *(["--config", config] if config else []),
                "--multistore", multistore or "<ya|tidak>", "--lenses-only")


def _passthrough_tags(explicit):
    out = []
    if explicit.get("tag_map"):
        out += ["--tag-map", explicit["tag_map"]]
    if explicit.get("extra_tag_map"):
        out += ["--extra-tag-map", explicit["extra_tag_map"]]
    return out


def _rule_flags(explicit):
    out = []
    if explicit.get("rules"):
        out += ["--rules", explicit["rules"]]
    if explicit.get("extra_rules"):
        out += ["--extra-rules", explicit["extra_rules"]]
    return out


def _watch_cmd(reports_dir, module_path, pairs):
    """ps-watch atas log PERSIS run-run ini ((lapis, versi)), nama dari pemiliknya."""
    if not pairs:
        return None
    rl = load_sibling(Path(__file__).resolve().parent / "ps-run-layer.py", "ps_run_layer")
    return _cmd("ps-watch.py", *[rl.progress_file(reports_dir, module_path, layer, ver)
                                 for layer, ver in pairs])


def host_version(requested, cfg_versions, focus_cell, host=None):
    """Versi tuan rumah: `--host` bila diberi, else versi e2e_focus_cell; di luar cakupan ->
    versi tercakup pertama urut numerik (cell-contract.md > Plan > Phase 1)."""
    if host:
        return host
    fver = split_cell(focus_cell)[0] if focus_cell else None
    if fver in requested:
        return fver
    ordered = [v for v in cfg_versions if v in requested]
    return ordered[0] if ordered else requested[0]


def build_next_commands(ctx, per_version, tier, adversarial):
    """Baris perintah persis langkah berikutnya (run-phases.md > Fase 1/2). Murni atas `ctx`.

    ctx: module_path, reports_dir, session, config, release, headless, multistore, explicit
    (flag eksplisit: tag_map, extra_tag_map, rules, extra_rules, browsers), requested,
    cfg_versions, host. Lapis 1 = satu pass `--per-version` atas SEMUA versi terkonfigurasi
    (per-versi + kanonik). Lapis 2/5 basi: perintah versi tuan rumah (`host_layers`) dan
    perintah versi lain (`other_layers`). Tiap entri membawa `watch`-nya sendiri.
    Host version: one entry per layer, Layer 2 first, run in that order. A phpstan error in a test
    fixture used to surface only after 150+ sharded scenarios had run (carousel, Dec 2026: 7
    times); on its own Layer 2 answers in a minute or two and may run beside the lenses. The price
    is one extra boot (~60 s). `host_watch` = the watch of the entry that runs first.
    Other versions: Layer 2 and 5 both stale -> one combined run `flashlight,scenario` (one
    container); by then the host version has already proven the content.
    `e2e` = langkah tier plan ini (null bila `e2e_cells_arg` null); flag interaktif-saja
    (`--scenarios-from-failed`, `--warm`, `--screenshot-dir`) hilang dengan `--headless`.
    `--scenario-reuse` is added when `e2e_scenario_reuse` names a cell of this step.
    """
    m, r, t, c = ctx["module_path"], ctx["reports_dir"], ctx["session"], ctx["config"]
    ex, host = ctx["explicit"], ctx["host"]
    common = ["--session", t] + (["--config", c] if c else [])
    tags = _passthrough_tags(ex)
    plan_args = [m, "--reports-dir", r, "--versions", ",".join(ctx["requested"])]
    if ex.get("browsers"):
        plan_args += ["--browsers", ex["browsers"]]
    plan_args += ["--per-version", *common, "--host", host]
    if ctx["multistore"]:
        plan_args += ["--multistore", ctx["multistore"]]
    if ctx["release"]:
        plan_args.append("--release")
    if ctx["headless"]:
        plan_args.append("--headless")
    plan_args += tags + (["--extra-rules", ex["extra_rules"]] if ex.get("extra_rules") else [])
    out = {"host": host, "plan": _cmd("ps-plan-layers.py", *plan_args)}

    stale_static = [v for v, e in per_version.items() if "static" in e["rerun"]]
    out["static"] = (_cmd("ps-static-scan.py", m, "--versions", ",".join(ctx["cfg_versions"]),
                          "--reports-dir", r, "--per-version", *common, *_rule_flags(ex))
                     if stale_static else None)

    def layer_cmds(versions, combine=True):
        # Versi yang Lapis 2 DAN 5-nya basi -> satu run gabungan `flashlight,scenario` (satu
        # container per versi; log kemajuannya = log `flashlight`). Sisanya satu perintah per lapis.
        # combine=False (host version): never combined, Layer 2 comes first in the list.
        both = [v for v in versions if combine
                and all(x in per_version[v]["rerun"] for x in DOCKER_RUN_LAYERS)]
        groups = [(COMBINED_RUN_LAYER, both)] + [
            (layer, [v for v in versions if layer in per_version[v]["rerun"] and v not in both])
            for layer in DOCKER_RUN_LAYERS]
        cmds, pairs = [], []
        for layer, vers in groups:
            if not vers:
                continue
            # Lapis 5 yang plan-nya membawa `scenario_reuse` (hanya spec skenario berubah) ->
            # runner menjalankan subset saja dan menggabung hasil lama (apply_scenario_reuse).
            reuse = (["--scenario-reuse"]
                     if layer != "flashlight" and any(
                         ((per_version[v].get("layers") or {}).get("scenario") or {})
                         .get("scenario_reuse")
                         for v in vers) else [])
            log_layer = "flashlight" if layer == COMBINED_RUN_LAYER else layer
            own = [(log_layer, v) for v in vers]
            cmds.append({"layer": layer, "versions": vers, "watch": _watch_cmd(r, m, own),
                         "cmd": _cmd("ps-run-layer.py", "--layer", layer, "--module", m,
                                     "--versions", ",".join(vers), "--reports-dir", r,
                                     "--per-version", *reuse, *common,
                                     *(["--", *tags] if tags else []))})
            pairs += own
        return cmds, _watch_cmd(r, m, pairs)

    out["host_layers"], _all = layer_cmds([host] if host in per_version else [], combine=False)
    out["host_watch"] = out["host_layers"][0]["watch"] if out["host_layers"] else None
    out["other_layers"], out["other_watch"] = layer_cmds([v for v in per_version if v != host])

    cells = tier.get("e2e_cells_arg")
    if cells:
        args = ["--layer", "e2e", "--module", m, "--reports-dir", r, "--cells", cells,
                "--tier", tier["e2e_tier"], *common]
        interactive = not ctx["headless"]
        if interactive and tier.get("e2e_scenarios") == "failed-only":
            args.append("--scenarios-from-failed")
        if interactive and tier.get("e2e_step") == "focus" and tier.get("e2e_warm"):
            args.append("--warm")
        if tier.get("e2e_scenario_reuse"):
            args.append("--scenario-reuse")
        passthrough = tags + (["--screenshot-dir", str(Path(r) / "e2e-shots")]
                              if interactive else [])
        if passthrough:
            args += ["--", *passthrough]
        # Mode isolated menulis log per SEL (`-e2e-<ver>-<engine>.progress.log`), shared per versi.
        # Dulu watch selalu per versi: di isolated ia menonton file yang tak pernah ditulis ->
        # `STALL sunyi` palsu lalu job dihentikan tangan (paymentconfirmation, Des 2026).
        if ctx.get("e2e_browser_mode", "isolated") == "shared":
            units = list(dict.fromkeys(split_cell(x)[0] for x in tier["e2e_next_cells"]))
        else:
            units = ["-".join(split_cell(x)) for x in tier["e2e_next_cells"]]
        out["e2e"] = {"cmd": _cmd("ps-run-layer.py", *args),
                      "watch": _watch_cmd(r, m, [("e2e", u) for u in units])}
    else:
        out["e2e"] = None

    out["spec_lint"] = _cmd("ps-spec-lint.py", m, *(["--config", c] if c else []))
    # Cek terakhir sebelum menyatakan lolos/commit: vonis terbaru masih atas isi sekarang?
    out["verdict_fresh"] = _cmd("ps-verdict-fresh.py", m, "--reports-dir", r,
                                *(["--config", c] if c else []))
    if ctx["multistore"]:
        wrap = [m, "--reports-dir", r, *common, "--multistore", ctx["multistore"],
                "--versions", ",".join(ctx["requested"])]
        wrap += (["--release"] if ctx["release"] else []) + (
            ["--headless"] if ctx["headless"] else []) + tags + _rule_flags(ex)
        out["lenses_merge"] = _cmd("ps-wrap-up.py", *wrap, "--lenses-only")
        out["wrap_up"] = _cmd("ps-wrap-up.py", *wrap)
    else:
        out["lenses_merge"] = out["wrap_up"] = None
    out["lens_files"] = adversarial["lens_files"]
    # Simpan kembalian tiap lensa (ps-lens-save.py): ekstrak JSON-nya, cek bentuk + identitas
    # (id adv-<lensa>-, location ada di module), tulis ke lens_files — kembalian dikirim lewat stdin.
    out["lens_save"] = {lens: _cmd("ps-lens-save.py", m, "--lens", lens, "--to", path,
                                   *(["--config", ctx["config"]] if ctx.get("config") else []),
                                   "--from", "-")
                        for lens, path in (adversarial.get("lens_files") or {}).items()}
    # Cacat visual Lapis 4 -> visual-pending (ps-visual-save.py): satu perintah per sel; temuan
    # lewat stdin, session & fingerprint dari rekaman terbaru sel itu (bukan diketik).
    out["visual_save"] = {cell: _cmd("ps-visual-save.py", m, "--reports-dir", r, "--session", t,
                                     *(["--config", c] if c else []), "--cell", cell,
                                     "--from", "-")
                          for cell in ctx.get("cells") or []}
    # Source core per versi target (ps-core-src.py, dari image flashlight lokal): path-nya
    # (adversarial.core_src_dirs) masuk prompt lensa — verifikasi core dgn grep, bukan web.
    out["core_src"] = (_cmd("ps-core-src.py", "--versions", ",".join(ctx["requested"]),
                            *(["--config", c] if c else []), *tags)
                       if adversarial.get("spawn") else None)
    # Indeks per lensa (ps-lens-index.py): dibuat sebelum spawn, path-nya masuk prompt lensa.
    out["lens_index"] = (_cmd("ps-lens-index.py", m, "--out-dir",
                              str(Path(tempfile.gettempdir()) / LENS_INDEX_DIR),
                              "--tag", adversarial["lens_index_tag"])
                         if adversarial.get("spawn") and adversarial.get("lens_index_tag") else None)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    ap = argparse.ArgumentParser(
        description="Pra-pass: tentukan file lapis mana yang masih sah dipakai ulang.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", nargs="?", help="Path folder module PrestaShop "
                                                   "(tak dipakai dengan --new-session)")
    ap.add_argument("--new-session", action="store_true",
                    help="Cetak token sesi validasi acak [a-z0-9]{16} lalu keluar. Eksklusif: "
                         "tanpa module_path & tanpa flag lain (selain itu exit 2).")
    ap.add_argument("--session", help="Token sesi validasi dari --new-session (WAJIB kecuali "
                                      "--new-session; absen/salah bentuk = exit 2)")
    ap.add_argument("--reports-dir", default=DEFAULT_REPORTS_DIR,
                    help=f"Folder laporan (psm_reports_dir; default kanonik: {DEFAULT_REPORTS_DIR})")
    # default None (bukan literal): nilai eksplisit yang kebetulan sama dgn default skrip tetap
    # cakupan run & menang atas --config (apply_config_file mengisi hanya dest yang = default).
    ap.add_argument("--versions", default=None,
                    help="Versi yang dinilai/dijalankan (cakupan run), dipisah koma — tiap entri "
                         "harus string versi terkonfigurasi (psm_target_versions). Absen -> "
                         f"psm_target_versions dari --config, else {fl.DEFAULT_TARGET_VERSIONS}. "
                         "Sel E2E wajib tetap SEMUA sel terkonfigurasi, berapa pun --versions.")
    ap.add_argument("--browsers", default=None,
                    help="Browser cakupan run E2E (dinormalisasi seperti psm_e2e_browsers), "
                         "dipisah koma. Absen -> psm_e2e_browsers dari --config, else "
                         f"{fl.DEFAULT_E2E_BROWSERS}. Kosong / di luar browser terkonfigurasi = "
                         "exit 2. Hanya menyaring e2e_next_cells, tak pernah menyusutkan sel wajib.")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py — setelan keluarga (tag map, image DB, ps-domain, orchestrator, timeout, versi, browser) diisi dari sini untuk argumen yang tak diberikan eksplisit. Flag eksplisit selalu menang. Himpunan sel E2E wajib (psm_target_versions x psm_e2e_browsers) dibaca LANGSUNG dari sini (default skrip bila absen).")
    ap.add_argument("--rules", default=str(ss.DEFAULT_RULES),
                    help="Path ps-rules.json yang akan dipakai Lapis 1 (default: assets/ps-rules.json)")
    ap.add_argument("--extra-rules", help="Path aturan TAMBAHAN yang akan dipakai Lapis 1 — "
                                          "teruskan yang sama seperti ke ps-static-scan.py, "
                                          "supaya kesegaran dinilai atas ruleset yang benar-benar berlaku")
    ap.add_argument("--tag-map", help="Peta versi->tag image yang berlaku (mis. dari "
                                      "psm_flashlight_tag_map) — MENGGANTI peta default. Dipakai "
                                      "untuk tahu apakah file lapis 2/4 diproduksi image yang SAMA "
                                      "dengan target sekarang; tag di-bump = bukti dari core lain.")
    ap.add_argument("--extra-tag-map", help="Tag TAMBAHAN di atas peta yang berlaku — MENAMBAH, "
                                            "bukan mengganti. Teruskan yang sama seperti ke Lapis 2/4.")
    ap.add_argument("--per-version", action="store_true",
                    help="Vonis file lapis PER-VERSI `<module>-<lapis>-<versi>.json` (tiap versi "
                         "dinilai sendiri) alih-alih file kanonik. Untuk siklus konvergensi "
                         "version-first: patch demi satu versi tak menyeret versi lain ke rerun.")
    ap.add_argument("--release", action="store_true",
                    help="Gerbang rilis (validasi DARI NOL): tak ada bukti yang dipakai ulang "
                         "kecuali diproduksi di --session ini atas isi module sekarang — Lapis "
                         "1/2/5 lewat cap `evidence`, Lapis 3 lewat `reviewed.session`, sel E2E "
                         "hanya dari record sesi ini. Teruskan juga ke ps-aggregate.py.")
    ap.add_argument("--multistore", choices=MULTISTORE_VALUES,
                    help="Keputusan multistore efektif (SKILL.md > On Activation #3). Diberi -> "
                         "reuse Lapis 3 (`adversarial`, `layers.adversarial`) juga menuntut "
                         "`reviewed.multistore` sama, dan next_commands memuat ps-wrap-up.")
    ap.add_argument("--host", help="Mode --per-version: versi tuan rumah Fase 1 (dipertahankan "
                                   "sepanjang loop tuan rumah; default versi e2e_focus_cell, di "
                                   "luar cakupan -> versi tercakup pertama). Hanya next_commands.")
    ap.add_argument("--headless", action="store_true",
                    help="Hanya next_commands: tanpa flag interaktif-saja (--warm, "
                         "--scenarios-from-failed, --screenshot-dir), wrap-up --headless.")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    args = ap.parse_args(argv)
    # Flag yang DIKETIK (sebelum --config mengisi default): next_commands meneruskan hanya ini,
    # seperti orkestrator — nilai dari config sampai ke tiap skrip lewat --config-nya sendiri.
    explicit = {"tag_map": args.tag_map, "extra_tag_map": args.extra_tag_map,
                "extra_rules": args.extra_rules, "browsers": args.browsers,
                "rules": args.rules if args.rules != str(ss.DEFAULT_RULES) else None}

    # --new-session eksklusif: satu-satunya token argv. Flag lain apa pun (bahkan yang bernilai
    # sama dgn default) = pemanggil salah paham kontraknya -> exit 2, bukan diabaikan diam-diam.
    if args.new_session:
        if len(argv) != 1:
            print("error: --new-session eksklusif — tanpa module_path & tanpa flag lain",
                  file=sys.stderr)
            return 2
        print(new_session_token())
        return 0
    if args.session is None:
        print("error: --session wajib — buat token sekali per run dengan "
              "`ps-plan-layers.py --new-session` lalu teruskan ke tiap panggilan plan",
              file=sys.stderr)
        return 2
    if not valid_session(args.session):
        print(f"error: --session tak valid: {args.session!r} — harus [a-z0-9]{{16}} "
              "(dari --new-session)", file=sys.stderr)
        return 2
    if not args.module_path:
        print("error: module_path wajib (kecuali --new-session)", file=sys.stderr)
        return 2
    if args.config:
        fl.apply_config_file(args, ap, args.config)

    # customization-3: token {project-root} yang tak terekspansi sampai titik pakai = folder
    # harfiah -> "file lapis belum ada" percaya diri -> rerun semua lapis mahal. Gerbang di
    # konsumen terberat (satu pemilik di ps-static-scan). --reports-dir yang mengonstruksi
    # path lapis adalah leak yang direproduksi; --rules/--extra-rules mirror nilai config juga.
    bad = ss.unresolved_path_args([("--reports-dir", args.reports_dir), ("-o", args.output),
                                   ("--rules", args.rules), ("--extra-rules", args.extra_rules)])
    if bad:
        for name, val in bad:
            print(f"error: token '{{project-root}}' belum diresolve di {name}: {val!r} — resolve "
                  "ke root project dulu; ini path filesystem, bukan nilai config.", file=sys.stderr)
        return 2

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    if args.versions is None:
        args.versions = fl.DEFAULT_TARGET_VERSIONS
    requested = _parse_scope_versions(args.versions)
    if not requested:
        print("error: tak ada versi target — pra-pass atas nol versi memakai-ulang file lapis "
              "apa pun, termasuk yang meninjau versi lain", file=sys.stderr)
        print("sebut --versions (mis. dari psm_target_versions) lalu ulangi", file=sys.stderr)
        return 2
    # Himpunan sel WAJIB dibaca langsung dari --config (bukan dari args.versions yang diisi
    # apply_config_file): --versions cuma cakupan run, tak pernah menyusutkan himpunan ini.
    try:
        fl.require_config(args.config, args.reports_dir)
        cfg_versions, cfg_browsers = fl.configured_cells(args.config)
    except fl.CellConfigError as e:
        print(f"error: himpunan sel terkonfigurasi tak sah: {e}", file=sys.stderr)
        return 2
    outside = [v for v in requested if v not in cfg_versions]
    if outside:
        print(f"error: --versions {', '.join(outside)} bukan versi terkonfigurasi — tiap entri "
              f"harus PERSIS salah satu dari: {', '.join(cfg_versions)}", file=sys.stderr)
        return 2
    # `--config` salinan: basi atau melebar dari config project = berhenti, bukan peringatan.
    stale = stale_config_note(args.config, args.module_path)
    if stale:
        print(stale, file=sys.stderr)
        return 2
    try:
        fl.project_config_gate(args.config, args.module_path)
    except fl.CellConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    # Canary dinilai di SETIAP panggilan plan (apa pun psm_e2e_enabled): satu normalizer.
    try:
        canary = fl.configured_canary(args.config, cfg_versions, cfg_browsers)
    except fl.CellConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    # --browsers: cakupan run saja, dinormalisasi seperti psm_e2e_browsers.
    try:
        scope_browsers = fl.normalize_engines(
            fl.DEFAULT_E2E_BROWSERS if args.browsers is None else args.browsers, key="--browsers")
    except fl.CellConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    off = [b for b in scope_browsers if b not in cfg_browsers]
    if off:
        print(f"error: --browsers {', '.join(off)} bukan browser terkonfigurasi — tiap entri "
              f"harus salah satu dari: {', '.join(cfg_browsers)}", file=sys.stderr)
        return 2

    try:
        extra_modules = config_extra_modules(args.config)
        fingerprint = e2e_fingerprint(module_dir, args.reports_dir, extra_modules)
        layers_fp, layers_manifest = file_manifest(module_dir, args.reports_dir, scope="layers")
        change_classes = load_change_classes()
        enabled_classes = configured_incremental_classes(args.config, change_classes)
        code_fp = (e2e_code_fingerprint(module_dir, args.reports_dir, extra_modules,
                                        change_classes)
                   if e2e_inert_classes(change_classes) else None)
    except PlanInputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    save_manifest(args.reports_dir, module_dir.name, layers_fp, layers_manifest)
    release_session = args.session if args.release else None
    src_mtime, src_path = newest_source_mtime(module_dir, args.reports_dir)
    rel = str(src_path.relative_to(module_dir)) if src_path else None

    ruleset = ss.ruleset_provenance([args.rules, args.extra_rules])
    # Tag yang berlaku SEKARANG untuk tiap versi target. Diresolve lewat pemilik aturannya
    # (ps-flashlight-run), bukan disalin ke sini — implementasi ketiga yang mendrift akan
    # membuat gerbang ini menolak reuse yang sah, atau menerima bukti dari core yang lain.
    # Input kedua tiap lapis dibangun oleh prov_for (satu pemilik) — mode kanonik & per-versi
    # memanggilnya sama persis, jadi vonis reuse keduanya tak bisa mendrift.
    tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
    shadow_ctx = {"fp": layers_fp, "manifest": layers_manifest, "reports_dir": args.reports_dir,
                  "module": module_dir.name, "classes": change_classes,
                  "enabled": enabled_classes, "src_mtime": src_mtime, "rel": rel,
                  "prov": lambda layer, vers: prov_for(layer, vers, ruleset, tag_map)}

    # Spec E2E authored adalah satu-satunya input yang ditulis TANGAN, dan satu-satunya
    # yang mengangkat Lapis 4 di atas smoke-only. Validasinya murah, tapi dulu hanya
    # dijalankan di dalam ps-e2e-run — setelah boot flashlight x N versi x M browser —
    # jadi satu typo baru ketahuan setelah run mahal selesai. Di sini penulisnya sempat
    # memperbaiki lebih dulu. Sengaja TAK memblok: smoke universal tetap berguna walau
    # spec authored rusak (kejujurannya sudah dipikul e2e_smoke_only). Juga pembanding
    # `not-gradeable`/`scenario-notes` sel E2E.
    authored, notes = _e2e_specs(module_dir)
    try:
        histories = read_e2e_histories(args.reports_dir, module_dir.name, cfg_versions,
                                       cfg_browsers)
        recorded = histories
        if release_session:
            histories = release_view(histories, release_session)
        # Saklar kelas inert-E2E (scenario-spec): rekaman ber-code_fingerprint sama dibaca segar
        # bila menyala; bila belum, hanya bayangannya (`shadow`) yang ditempel ke sel.
        e2e_view = (incremental_e2e_view(histories, fingerprint, code_fp)
                    if code_fp and not release_session else None)
        if e2e_view is not None and e2e_incremental_active(change_classes, enabled_classes):
            histories = e2e_view
            e2e_view = None
        e2e_cells = plan_e2e_cells(args.reports_dir, module_dir.name, cfg_versions, cfg_browsers,
                                   fingerprint, tag_map, notes, histories=histories)
        if e2e_view is not None:
            would = plan_e2e_cells(args.reports_dir, module_dir.name, cfg_versions, cfg_browsers,
                                   fingerprint, tag_map, notes, histories=e2e_view)
            inert = sorted(e2e_inert_classes(change_classes))
            for ver, row in e2e_cells.items():
                for browser, cell in row.items():
                    if not cell["reuse"] and would[ver][browser]["reuse"]:
                        cell["shadow"] = {"would_reuse": True, "classes": inert}
    except PlanInputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    # Tier E2E: diturunkan murni dari histori yang sama (cakupan run = requested x scope_browsers).
    tier = derive_e2e_step(histories, list(histories), canary, requested, scope_browsers,
                           fingerprint, tag_map, args.session, current_notes=notes,
                           cold_only=bool(args.headless))
    # Only E2E specs changed since a full cold record: the run drives those specs and keeps the
    # other results. Never in release mode, and not for the short warm / failed-only loops.
    if (not release_session and tier["e2e_next_cells"] and tier["e2e_scenarios"] == "full"
            and not tier["e2e_warm"] and e2e_browser_mode(args.config) == "isolated"):
        try:
            spec_files, spec_free_fp = e2e_spec_split(module_dir, args.reports_dir, extra_modules,
                                                      change_classes)
        except PlanInputError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        use, skipped_reuse = plan_e2e_reuse(recorded, tier["e2e_next_cells"], authored,
                                            spec_files, spec_free_fp, tag_map)
        if use:
            tier = dict(tier, e2e_scenario_reuse=use, e2e_scenario_reuse_skipped=skipped_reuse)

    if args.per_version:
        pv = plan_per_version(args.reports_dir, module_dir.name, requested,
                              src_mtime, rel, ruleset, tag_map, e2e_cells=e2e_cells,
                              current=layers_fp, release_session=release_session,
                              shadow_ctx=shadow_ctx, scenario_na=not has_scenario_specs(module_dir))
        # phase1_reuse per versi = tak ada lapis selain e2e/adversarial yang rerun; clean hanya
        # dimuat bila phase1_reuse V true (file Lapis 1/2/5 V lewat fungsi lapis ps-aggregate).
        try:
            for ver, entry in pv.items():
                entry["phase1_reuse"] = phase1_reuse_of(entry["rerun"])
                entry["clean"] = (entry["phase1_reuse"]
                                  and version_clean(args.reports_dir, module_dir.name, ver,
                                                    skip=("scenario",)
                                                    if entry["layers"]["scenario"]
                                                    .get("not_applicable") else ()))
        except PlanInputError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if args.host is not None and args.host not in requested:
            print(f"error: --host {args.host} bukan versi cakupan run ({', '.join(requested)})",
                  file=sys.stderr)
            return 2
        adversarial = adversarial_status(args.reports_dir, module_dir.name, requested, src_mtime,
                                         rel, layers_fp, args.session,
                                         release_session=release_session,
                                         multistore=args.multistore, module_dir=module_dir,
                                         shadow_ctx=shadow_ctx)
        mirror_adversarial(pv, adversarial)
        adversarial["core_src_dirs"] = {v: str(core_src_dir(fl.resolve_tag(tag_map, v)))
                                        for v in requested}
        ctx = {"module_path": args.module_path, "reports_dir": args.reports_dir,
               "session": args.session, "config": args.config, "release": bool(args.release),
               "headless": bool(args.headless), "multistore": args.multistore,
               "explicit": explicit, "requested": requested, "cfg_versions": cfg_versions,
               "e2e_browser_mode": e2e_browser_mode(args.config),
               "cells": [f"{v}:{b}" for v in requested for b in (e2e_cells.get(v) or {})],
               "host": host_version(requested, cfg_versions, tier.get("e2e_focus_cell"),
                                    args.host)}
        result = {"module": module_dir.name, "versions": requested,
                  "newest_source": rel, "source_fingerprint": fingerprint,
                  "layers_fingerprint": layers_fp, "release": bool(args.release),
                  "incremental_classes": sorted(enabled_classes),
                  "mode": "per-version", "per_version": pv,
                  **per_version_rollup(pv, e2e_cells),
                  "phase1_reuse": all(e["phase1_reuse"] for e in pv.values()),
                  **tier, "adversarial": adversarial,
                  "next_commands": build_next_commands(ctx, pv, tier, adversarial)}
    else:
        plans = {}
        for layer in LAYERS:
            if layer == "e2e":
                plans[layer] = canonical_e2e_layer(e2e_cells)
                continue
            path = Path(args.reports_dir) / f"{module_dir.name}-{layer}.json"
            if layer == "scenario" and not has_scenario_specs(module_dir):
                plans[layer] = scenario_not_applicable(path)
                continue
            plans[layer] = plan_layer(path, requested, src_mtime, rel,
                                      provenance=prov_for(layer, requested, ruleset, tag_map),
                                      current=layers_fp, release_session=release_session)
            plans[layer] = apply_shadow(plans[layer], path, layer, requested, shadow_ctx)
            if layer == "scenario":
                plans[layer] = apply_scenario_reuse(plans[layer], path, requested, shadow_ctx)
        # Lapis 3 kanonik = status LENGKAP yang sama dgn output per-versi (satu pemilik):
        # spawn, mode/delta, lens_files, kembalian yang menunggu, snapshot spawn, cek multistore.
        # Dulu hanya {reuse, reason, path}: orkestrator yang memanggil plan tanpa --per-version
        # tak pernah melihat lens_files/mode, lalu menambal sebelum menggabung (bankwire
        # 2026-12-15: 4 kembalian lensa hangus, Lapis 3 penuh diulang).
        plans["adversarial"] = adversarial_status(
            args.reports_dir, module_dir.name, requested, src_mtime, rel, layers_fp,
            args.session, release_session=release_session, multistore=args.multistore,
            module_dir=module_dir, shadow_ctx=shadow_ctx)
        plans["adversarial"]["core_src_dirs"] = {
            v: str(core_src_dir(fl.resolve_tag(tag_map, v))) for v in requested}
        plans["adversarial"]["lenses_merge"] = lenses_merge_cmd(
            args.module_path, args.reports_dir, args.session, args.config, args.multistore)
        rerun = [l for l in LAYERS if l != "e2e" and not plans[l]["reuse"]]
        if any(not c["reuse"] for row in e2e_cells.values() for c in row.values()):
            rerun = sorted(rerun + ["e2e"], key=LAYERS.index)
        result = {"module": module_dir.name, "versions": requested,
                  "newest_source": rel, "source_fingerprint": fingerprint,
                  "layers_fingerprint": layers_fp, "release": bool(args.release),
                  "incremental_classes": sorted(enabled_classes),
                  "layers": plans, "rerun": rerun,
                  "phase1_reuse": phase1_reuse_of(rerun), **tier,
                  "next_commands": None,
                  "next_commands_note": "perintah persis tiap lapis (Lapis 2/5 gabungan, E2E, "
                                        "lenses_merge, wrap_up) hanya di --per-version — alur "
                                        "psm-validate memakai --per-version"}

    if notes:
        result["e2e_scenario_notes"] = notes
    adv = result.get("adversarial") or (result.get("layers") or {}).get("adversarial") or {}
    if adv.get("unmerged_round"):
        merge = ((result.get("next_commands") or {}).get("lenses_merge")
                 or lenses_merge_cmd(args.module_path, args.reports_dir, args.session,
                                     args.config, args.multistore))
        note = unmerged_round_note(adv["unmerged_round"], merge)
        result.setdefault("warnings", []).append(note)
        print(note, file=sys.stderr)
    if adv.get("previous_session"):
        note = previous_session_note(adv["previous_session"])
        result.setdefault("warnings", []).append(note)
        print(note, file=sys.stderr)
    if args.session:
        record_session_start(args.reports_dir, module_dir.name, module_dir, args.session)
    skipped = {}
    for ver in cfg_versions:
        for browser in cfg_browsers:
            n = history_skipped_lines(history_path(args.reports_dir, module_dir.name, ver, browser),
                                      ver, browser)
            if n:
                skipped[cell_key(ver, browser)] = n
    if skipped:
        result["e2e_history_skipped_lines"] = skipped
        cells_txt = ", ".join(f"{c} {n} baris" for c, n in skipped.items())
        print(f"CATATAN: histori E2E memuat baris yang bukan record sah ({cells_txt}) — plan & "
              f"agregat melewatinya; jangan parse histori manual (format: satu record JSON per "
              f"baris), baca `e2e_status.cells` hasil run / sebab gagal di stderr ps-run-layer.",
              file=sys.stderr)
    legacy = non_evidence_e2e_files(args.reports_dir, module_dir.name)
    if legacy:
        result["e2e_non_evidence_files"] = legacy
        print(f"CATATAN: {len(legacy)} file {module_dir.name}-e2e-*.json di reports dir BUKAN bukti "
              f"(mis. {legacy[0]}) — jangan dibaca; hasil run E2E = baris `e2e_status.cells`, "
              f"bukti = histori .jsonl per sel. Pindahkan/hapus bila tak diperlukan.",
              file=sys.stderr)
    out = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"ditulis: {args.output}", file=sys.stderr)
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
