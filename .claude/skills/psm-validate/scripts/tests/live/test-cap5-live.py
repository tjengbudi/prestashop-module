#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright"]
# ///
"""Uji LIVE CAP-5 (keeper container warm fix-loop) — butuh Docker, image & browser nyata.

cell-contract.md > Warm container (CAP-5) (Chain, Attach, Reset per iteration, Teardown);
spec-psm-e2e-cap5-warm-container.md > Acceptance Criteria > Live. Dijalankan:
`uv run scripts/tests/live/test-cap5-live.py`.

SKIP persis seperti test-cap7-live.py (gerbang skip-nya dipakai ulang): satu baris
`SKIPPED: <alasan>`, exit 0, kecuali SEMUA ada lokal — Docker, playwright + image browser
(`e2e.BROWSER_IMAGE`), image flashlight bertag default (`1.7.8.11`, `8.1.6-nginx`, `9.1.4-nginx`) dan image DB
`mariadb:lts`. Tak pernah pull (tanpa `--allow-image-pull`).

Semua run DAN keeper memakai satu salinan temp POLOS (bukan git) `{project-root}/modules/bankwire`
plus file probe `psm_live_probe.php` (konstanta PSM_LIVE_PROBE = A). Per versi target
(`PSM_LIVE_VERSIONS=9.1,...` boleh menyempitkan), dgn token sesi baru:
  1. run dingin `ps-run-layer.py --layer e2e --cells V:chromium`;
  2. iterasi warm N (`--warm`, keeper baru). Sesudahnya, lewat `fl._exec` dgn dict `session` dari
     `<WARM_DIR>/<warm-id>/session.json`: tulis file di docroot, baris di `<prefix>configuration`
     dan baris di `<prefix>bankwire_account` (tabel buatan install module); kontrol positif:
     ketiganya ada, probe HTTP = A;
  3. di salinan yang SAMA (in place, bukan salin ulang — bind mount keeper tak melihatnya):
     konstanta probe -> B, hapus `README.md`;
  4. iterasi warm N+1 di keeper yang sama: ketiga artefak absen, `modules/bankwire/README.md`
     absen, probe = B; log kemajuan versi N+1 tanpa baris `bring-up` / `wait-healthy`.
`psm_e2e_warm_ttl: "15"` lewat `--config` = jaring pengaman. Registry job, kunci slot dan direktori
warm (`<tmp>/psm-jobs`, `psm-locks`, `psm-warm-<euid>`) diarahkan ke folder temp PRIVAT lewat `TMPDIR`
(ditiru semua subproses): `--list-jobs` memanggil docker per job terdaftar, jadi registry
bersama berisi ratusan entri mati membuatnya berjalan puluhan menit — lebih lama dari TTL.
Container tetap di daemon bersama (label `psm.job` global; slot dihitung dari label). Karena
`TMPDIR` juga memindahkan `slots.lock` dan klaim slot registry, klaim test ini TAK terlihat sesi
lain (dan klaim mereka tak terlihat test ini): jalankan di daemon Docker yang selain itu MENGANGGUR,
supaya tak ada run lain yang diadmisi melewati cap bersama. `finally`: warm-id dicari lewat
`ps-flashlight-run.py --list-jobs` (owner = token, module = realpath salinan) lalu dihentikan
dgn `--stop-job <warm-id>` (hanya Job ID — tak pernah nama/prefix/prune).

Exit 0 = semua lolos (atau SKIPPED); 1 = ada yang gagal (folder kerja dipertahankan).
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec7 = importlib.util.spec_from_file_location("cap7_live", HERE / "test-cap7-live.py")
cap7 = importlib.util.module_from_spec(_spec7)
_spec7.loader.exec_module(cap7)
e2e, fl = cap7.e2e, cap7.fl
SCRIPTS, BANKWIRE, RUN_LAYER = cap7.SCRIPTS, cap7.BANKWIRE, cap7.RUN_LAYER
FLASHLIGHT = SCRIPTS / "ps-flashlight-run.py"
_spec_sr = importlib.util.spec_from_file_location("ps_scenario_run", SCRIPTS / "ps-scenario-run.py")
scen = importlib.util.module_from_spec(_spec_sr)
_spec_sr.loader.exec_module(scen)

ENGINE = "chromium"
WARM_TTL = "15"          # menit — jaring pengaman keeper yang bocor (test crash)
RUN_TIMEOUT = 3600
LIST_TIMEOUT = 1800      # --list-jobs bisa lambat bila registry berisi banyak entri mati
PROBE = "psm_live_probe.php"
DOOMED = "README.md"     # file sumber module yang dihapus sebelum N+1
MARK = "PSM_LIVE_CAP5"
DOCROOT_FILE = f"{e2e.PS_DOCROOT}/psm-live-cap5.txt"
WARM_JOB_RE = re.compile(r"warm job (\S+) \(keeper")
ITER_RE = re.compile(r"warm: iterasi \S+ di keeper (\S+) ")
PHASE_RE = re.compile(r"\b(bring-up|wait-healthy)\b")

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)
    return cond


say = cap7.say


def probe_php(value):
    return ("<?php\n// Probe uji live CAP-5: konstanta diubah in place antar-iterasi warm.\n"
            f"const PSM_LIVE_PROBE = '{value}';\n"
            "header('Content-Type: text/plain');\n"
            "echo 'PSM_LIVE_PROBE=' . PSM_LIVE_PROBE;\n")


def make_copy(work):
    """Salinan polos (tanpa .git) modules/bankwire + file probe bernilai A."""
    dst = work / "src" / "bankwire"
    shutil.copytree(BANKWIRE, dst, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    if not (dst / DOOMED).is_file():
        raise SystemExit(f"error: {dst / DOOMED} tak ada — tak ada file sumber untuk dihapus")
    (dst / PROBE).write_text(probe_php("A"), encoding="utf-8")
    return dst


def write_config(reports):
    reports.mkdir(parents=True, exist_ok=True)
    cfg = {"psm_target_versions": ",".join(cap7.DEFAULT_VERSIONS),
           "psm_e2e_browsers": ENGINE,
           "psm_flashlight_tag_map": cap7.TAG_MAP,
           "psm_e2e_warm_ttl": WARM_TTL}
    path = reports.parent / fl.CONFIG_BASENAME
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return path


def run_layer(module, reports, cfg, ver, token, label, warm):
    """Satu invokasi ps-run-layer (folder laporan bersama per versi). Return dict."""
    log = reports.parent / f"{label}.stderr.log"
    cmd = ["uv", "run", str(RUN_LAYER), "--layer", "e2e", "--module", str(module),
           "--session", token, "--tier", "0", "--cells", f"{ver}:{ENGINE}",
           "--reports-dir", str(reports), "--config", str(cfg)] + (["--warm"] if warm else [])
    t0 = time.monotonic()
    with open(log, "w", encoding="utf-8") as err:
        cp = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=err, text=True,
                            timeout=RUN_TIMEOUT)
    wall = time.monotonic() - t0
    stderr = cap7._tail(log, 200000)
    rec = cap7.newest(reports, ver, ENGINE)
    say(f"    {label}: rc={cp.returncode} {wall:.0f}s rec: state={(rec or {}).get('state')} "
        f"reason={(rec or {}).get('reason')} boot={(rec or {}).get('boot')} "
        f"boot_id={(rec or {}).get('boot_id')}")
    m = WARM_JOB_RE.search(stderr)
    it = ITER_RE.search(stderr)
    return {"rc": cp.returncode, "wall": wall, "log": log, "stderr": stderr, "rec": rec,
            "warm_id": m.group(1) if m else None, "iter_keeper": it.group(1) if it else None}


def warm_session(wid):
    info = fl.read_private_json(fl.WARM_DIR / wid / fl.WARM_SESSION)
    return info if isinstance(info, dict) and isinstance(info.get("session"), dict) else None


def sh(session, inner, timeout=120):
    return fl._exec(session, {}, inner, timeout)


def db(session, sql):
    """Satu query lewat DB_PRELUDE Lapis 5 (`$MYSQL`, prefix `$DBX`). Return (rc, stdout, stderr)."""
    cp = fl._exec(session, {}, scen.DB_PRELUDE + "\n" + f'$MYSQL -N -B -e "{sql}"', 120)
    return cp.returncode, (cp.stdout or "").strip(), (cp.stderr or "").strip()[-300:]


def write_artefacts(session):
    errs = []
    cp = sh(session, f"echo {MARK} > {DOCROOT_FILE}")
    if cp.returncode != 0:
        errs.append(f"docroot: {(cp.stderr or '').strip()[-200:]}")
    for sql in (f"INSERT INTO ${{DBX}}configuration (name, value, date_add, date_upd) "
                f"VALUES ('{MARK}', '1', NOW(), NOW())",
                f"INSERT INTO ${{DBX}}bankwire_account (bank_name, date_add, date_upd) "
                f"VALUES ('{MARK}', NOW(), NOW())"):
        rc, _out, err = db(session, sql)
        if rc != 0:
            errs.append(f"sql rc={rc}: {err}")
    return errs


def artefacts(session):
    """{'docroot': bool, 'configuration': bool, 'bankwire_account': bool} (None = tak terbaca)."""
    out = {"docroot": sh(session, f"test -e {DOCROOT_FILE}").returncode == 0}
    for table, col in (("configuration", "name"), ("bankwire_account", "bank_name")):
        rc, val, err = db(session, f"SELECT COUNT(*) FROM ${{DBX}}{table} WHERE {col} = '{MARK}'")
        out[table] = (val != "0") if rc == 0 and val.isdigit() else None
        if out[table] is None:
            say(f"    info: query {table} gagal rc={rc} out={val!r} err={err}")
    return out


def module_file_present(session, rel):
    return sh(session, f"test -e {e2e.PS_DOCROOT}/modules/bankwire/{rel}").returncode == 0


def probe(info):
    url = f"http://{info['resolved']['ps_domain']}/modules/bankwire/{PROBE}"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.read().decode("utf-8", "replace").strip()
    except (urllib.error.URLError, OSError) as e:
        return f"<galat {type(e).__name__}: {e}>"


def list_keepers(token, module):
    """Warm-id milik (token, realpath module) dari `--list-jobs` (filter level-job). None = gagal."""
    try:
        cp = subprocess.run(["uv", "run", str(FLASHLIGHT), "--list-jobs"], capture_output=True,
                            text=True, timeout=LIST_TIMEOUT)
        data = json.loads(cp.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        say(f"    info: --list-jobs gagal: {e}")
        return None
    real = os.path.realpath(module)
    return [j["job"] for j in data.get("jobs", [])
            if j.get("owner") == token and j.get("module") == real]


def stop_job(wid):
    cp = subprocess.run(["uv", "run", str(FLASHLIGHT), "--stop-job", wid], capture_output=True,
                        text=True, timeout=600)
    say(f"    --stop-job {wid}: rc={cp.returncode} {(cp.stdout or '').strip()[-300:]}")
    return cp.returncode


def version_flow(ver, module, work):
    say(f"[cap5] {ver}: dingin -> warm N -> warm N+1")
    reports = work / "runs" / ver / "reports"
    cfg = write_config(reports)
    token = cap7.new_session()
    wid = None
    t_ver = time.monotonic()
    try:
        cold = run_layer(module, reports, cfg, ver, token, "cold", warm=False)
        check(f"{ver}: run dingin menulis rekaman boot=cold",
              (cold["rec"] or {}).get("boot") == "cold", cap7._tail(cold["log"]))

        n = run_layer(module, reports, cfg, ver, token, "warm-N", warm=True)
        wid = n["warm_id"]
        if not check(f"{ver}: iterasi N mencetak warm Job ID (log stderr)", wid is not None,
                     cap7._tail(n["log"])):
            return
        check(f"{ver}: iterasi N berjalan di keeper {wid}", n["iter_keeper"] == wid,
              f"iterasi di {n['iter_keeper']}")
        rn = n["rec"] or {}
        check(f"{ver}: rekaman N boot=warm, keeper_boot terisi",
              rn.get("boot") == "warm" and isinstance(rn.get("keeper_boot"), dict),
              f"boot={rn.get('boot')} keeper_boot={rn.get('keeper_boot')}")
        check(f"{ver}: rekaman N bukan warm-reset/stopped/keeper-start/crash",
              rn.get("reason") not in ("warm-reset", "stopped", "keeper-start", "crash"),
              f"reason={rn.get('reason')} errors={rn.get('errors')}")
        info = warm_session(wid)
        if not check(f"{ver}: session.json keeper terbaca sesudah N", info is not None):
            return
        session = info["session"]
        pre = artefacts(session)
        check(f"{ver}: artefak belum ada sebelum ditulis", not any(pre.values()), str(pre))
        errs = write_artefacts(session)
        check(f"{ver}: tiga artefak tertulis tanpa galat", not errs, "; ".join(errs))
        post = artefacts(session)
        check(f"{ver}: kontrol positif — tiga artefak ADA sesudah ditulis",
              all(v is True for v in post.values()), str(post))
        check(f"{ver}: kontrol positif — {DOOMED} ada di modules/bankwire sesudah N",
              module_file_present(session, DOOMED))
        pa = probe(info)
        check(f"{ver}: probe HTTP sesudah N = A", pa == "PSM_LIVE_PROBE=A", pa)

        # In place di salinan yang sama (bind mount keeper memin direktori ini).
        (module / PROBE).write_text(probe_php("B"), encoding="utf-8")
        (module / DOOMED).unlink()

        n1 = run_layer(module, reports, cfg, ver, token, "warm-N1", warm=True)
        check(f"{ver}: iterasi N+1 berjalan di keeper yang sama ({wid})",
              n1["iter_keeper"] == wid, f"iterasi di {n1['iter_keeper']}")
        r1 = n1["rec"] or {}
        check(f"{ver}: rekaman N+1 boot=warm, keeper_boot null, boot_id keeper sama",
              r1.get("boot") == "warm" and r1.get("keeper_boot") is None
              and str(r1.get("boot_id") or "").split("#")[0]
              == str(rn.get("boot_id") or "").split("#")[0],
              f"boot={r1.get('boot')} keeper_boot={r1.get('keeper_boot')} "
              f"boot_id N={rn.get('boot_id')} N+1={r1.get('boot_id')}")
        check(f"{ver}: rekaman N+1 bukan warm-reset/stopped/keeper-start/crash",
              r1.get("reason") not in ("warm-reset", "stopped", "keeper-start", "crash"),
              f"reason={r1.get('reason')} errors={r1.get('errors')}")
        info1 = warm_session(wid)
        if not check(f"{ver}: session.json keeper masih ada sesudah N+1", info1 is not None):
            return
        session1 = info1["session"]
        gone = artefacts(session1)
        check(f"{ver}: tiga artefak ABSEN sesudah N+1", all(v is False for v in gone.values()),
              str(gone))
        check(f"{ver}: {DOOMED} yang dihapus ABSEN dari modules/bankwire",
              not module_file_present(session1, DOOMED))
        pb = probe(info1)
        check(f"{ver}: probe HTTP sesudah N+1 = B", pb == "PSM_LIVE_PROBE=B", pb)
        vlog = reports / f"bankwire-e2e-{ver}.progress.log"   # ps-run-layer progress_path
        text = cap7._tail(vlog, 10 ** 7)
        hits = [ln for ln in text.splitlines() if PHASE_RE.search(ln)]
        check(f"{ver}: log kemajuan versi N+1 ada & memuat reset-db", "reset-db" in text,
              f"{vlog}: {text[-500:]!r}")
        check(f"{ver}: log kemajuan versi N+1 tanpa bring-up / wait-healthy", not hits,
              " | ".join(hits[:5]))
        say(f"    log versi N+1 ({vlog.name}):")
        for ln in text.splitlines():
            say(f"      {ln}")
        say(f"    waktu {ver}: dingin {cold['wall']:.0f}s, N {n['wall']:.0f}s, "
            f"N+1 {n1['wall']:.0f}s")
    finally:
        found = list_keepers(token, module)
        say(f"    --list-jobs (owner={token}, module realpath): {found}")
        if wid is not None and found is not None:
            check(f"{ver}: keeper {wid} ditemukan lewat --list-jobs (owner+module level-job)",
                  wid in found, f"ditemukan {found}")
        targets = list(found or [])
        if wid is not None and wid not in targets:
            targets.append(wid)
        for job in targets:
            stop_job(job)
        for job in targets:
            arts = fl._job_artifacts(job)[0]
            check(f"{ver}: keeper {job} tak meninggalkan container/network",
                  not arts["container"] and not arts["network"], str(arts))
            check(f"{ver}: direktori warm {job} terhapus",
                  not os.path.lexists(fl.WARM_DIR / job))
        say(f"    (cap5) {ver}: {time.monotonic() - t_ver:.0f}s")


def main():
    reason = cap7.skip_reason()
    if reason:
        print(f"SKIPPED: {reason}")
        return 0
    versions = cap7.live_versions()
    work = Path(tempfile.mkdtemp(prefix="psm-cap5-live-"))
    priv = work / "tmp"
    priv.mkdir(mode=0o700)
    os.environ["TMPDIR"] = str(priv)   # subproses: tempfile.gettempdir() = priv
    # Sama dgn yang dihitung subproses dari TMPDIR (ps-flashlight-run: psm-warm-<euid>).
    fl.JOB_REGISTRY, fl.LOCK_DIR, fl.WARM_DIR = (priv / "psm-jobs", priv / "psm-locks",
                                                 priv / f"psm-warm-{os.geteuid()}")
    say(f"folder kerja: {work} | versi: {','.join(versions)} | TMPDIR privat: {priv}")
    t_all = time.monotonic()
    try:
        for ver in versions:
            module = make_copy(work / ver)
            version_flow(ver, module, work)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        FAILS.append("exception")
    say(f"total: {time.monotonic() - t_all:.0f}s")
    if FAILS:
        say(f"GAGAL {len(FAILS)}: {FAILS} — folder kerja dipertahankan: {work}")
        return 1
    shutil.rmtree(work, ignore_errors=True)
    say("SEMUA LOLOS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
