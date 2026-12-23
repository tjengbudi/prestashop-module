#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Probe fakta rencana — uji klaim rencana tentang PrestaShop dengan MENJALANKANNYA di flashlight.

Studi per siklus (bankwire, iqitelementor, 2026-12-14): sekitar separuh cacat pasca-implementasi
berawal dari rencana, dan bentuknya hampir selalu FAKTA tentang core yang tak pernah diukur —
`Db::getValue('… LIMIT 1')` yang digandakan LIMIT-nya oleh core, BO 9.1 yang dikira Bootstrap 5,
indeks varchar yang dibandingkan dengan integer. Reviewer yang hanya membaca tak bisa melihatnya;
container yang menjalankannya bisa, dalam hitungan detik.

File fakta (`<module>/.psm-plan-facts.json`, ditulis psm-plan/psm-develop bersama rencana):

  [
    {"id": "core-getvalue-adds-limit",
     "claim": "Db::getValue() menambah LIMIT 1 sendiri; SQL yang sudah ber-LIMIT jadi error",
     "probe": {"php": "try { Db::getInstance()->getValue('SELECT 1 LIMIT 1'); echo 'ok'; } catch (Exception $e) { echo 'error'; }"},
     "expect": "error",
     "versions": ["1.7.8", "8.1", "9.1"],          # opsional; default = semua versi target
     "note": "teks bebas"}                          # opsional
  ]

`probe` = TEPAT satu dari:
  php  kode PHP yang dijalankan sesudah `require config/config.inc.php` (konteks PS penuh);
       stdout+stderr adalah nilainya.
  sql  satu query; nilainya sel pertama baris pertama (sama dengan `then` Lapis 5).
  sh   perintah shell di /var/www/html; stdout+stderr adalah nilainya.
`expect` (perbandingan string, spasi dinormalkan) ATAU `expect_re` (regex, re.search multiline).
`{prefix}` disubstitusi dari database_prefix instalasi; mengetik tabel `ps_` di sql ditolak.

Vonis per fakta per versi: `holds` (nilai cocok), `refuted` (jalan, nilai tak cocok — rencana
bersandar pada fakta yang salah), `error` (probe tak bisa dijalankan: timeout/exec gagal), atau
`skipped` (versi tak termasuk `versions` fakta itu). Probe hanya MEMBACA: tak ada snapshot/restore,
jadi probe yang menulis DB memengaruhi probe sesudahnya dalam versi yang sama.

Module di-install dulu (lingkungan sama dgn Lapis 5) kecuali `--no-install` (fakta murni core).

Exit: 0 = semua fakta holds/skipped (atau Docker absen: degrade jujur, `docker_available` false),
      1 = ada refuted/error, 2 = error input (file fakta cacat, module bukan folder, versi tak dikenal).

Pemakaian:
  uv run scripts/ps-fact-probe.py <module-path> --versions 1.7.8,8.1,9.1 -o <reports>/<module>-facts.json
  uv run scripts/ps-fact-probe.py <module-path> --check      # validasi file fakta saja, tanpa Docker
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
FACTS_FILE = ".psm-plan-facts.json"
FACT_KEYS = ("id", "claim", "probe", "expect", "expect_re", "versions", "note")
PROBE_KINDS = ("php", "sql", "sh")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
VALUE_LIMIT = 2000
PHP_FILE = "/tmp/psm-fact-probe.php"
HEREDOC_END = "PSM_FACT_PROBE_EOF"


def load_sibling(path, name):
    """Muat skrip sibling by-path. Gagal = exit 2 berpesan, bukan traceback telanjang."""
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if not (spec and spec.loader):
            raise ImportError(f"tak bisa dimuat: {path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:  # noqa: BLE001
        print(f"error: gagal memuat {path.name}: {e}", file=sys.stderr)
        sys.exit(2)


scen = load_sibling(_HERE / "ps-scenario-run.py", "ps_scenario_run")
fl = scen.fl


# ---------------------------------------------------------------------------
# Fungsi murni (teruji tanpa Docker)
# ---------------------------------------------------------------------------
def fact_problem(fact):
    """Alasan satu fakta cacat bentuk, atau None."""
    if not isinstance(fact, dict):
        return "bukan objek"
    extra = sorted(k for k in fact if k not in FACT_KEYS)
    if extra:
        return f"kunci tak dikenal ({', '.join(extra)}; sah: {', '.join(FACT_KEYS)})"
    if not isinstance(fact.get("id"), str) or not ID_RE.match(fact["id"]):
        return "`id` wajib: huruf kecil/angka/'-', 2-80 karakter"
    if not isinstance(fact.get("claim"), str) or not fact["claim"].strip():
        return "`claim` wajib: kalimat klaim rencana yang diuji"
    probe = fact.get("probe")
    if not isinstance(probe, dict) or len(probe) != 1 or next(iter(probe)) not in PROBE_KINDS:
        return f"`probe` wajib tepat satu dari {'/'.join(PROBE_KINDS)}"
    kind, body = next(iter(probe.items()))
    if not isinstance(body, str) or not body.strip():
        return f"`probe.{kind}` kosong"
    if kind == "sql" and scen._HARDCODED_PREFIX_RE.search(body):
        return f"nama tabel `ps_` diketik langsung — pakai `{{prefix}}`: {body.strip()[:60]!r}"
    if kind == "php" and HEREDOC_END in body:
        return f"`probe.php` tak boleh memuat {HEREDOC_END}"
    has_exact, has_re = "expect" in fact, "expect_re" in fact
    if has_exact == has_re:
        return "tepat satu dari `expect` atau `expect_re` wajib"
    want = fact.get("expect", fact.get("expect_re"))
    if not isinstance(want, str):
        return "`expect`/`expect_re` harus string"
    if has_re:
        try:
            re.compile(want)
        except re.error as e:
            return f"`expect_re` bukan regex sah: {e}"
    versions = fact.get("versions")
    if versions is not None and (not isinstance(versions, list) or not versions
                                 or not all(isinstance(v, str) and v.strip() for v in versions)):
        return "`versions` bila ada: daftar versi tak kosong, mis. [\"9.1\"]"
    if "note" in fact and not isinstance(fact["note"], str):
        return "`note` harus string"
    return None


def load_facts(module_dir):
    """(facts, problems). File absen = ([], [alasan]); setiap fakta cacat = satu problem."""
    path = Path(module_dir) / FACTS_FILE
    if not path.is_file():
        return [], [f"{FACTS_FILE} tak ada di {module_dir}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [], [f"{FACTS_FILE} bukan JSON sah: {e}"]
    if not isinstance(data, list) or not data:
        return [], [f"{FACTS_FILE} harus array fakta yang tak kosong"]
    problems, seen = [], set()
    for i, fact in enumerate(data):
        why = fact_problem(fact)
        if why is None and fact["id"] in seen:
            why = "`id` dipakai dua kali"
        if why:
            fid = fact.get("id") if isinstance(fact, dict) else None
            problems.append(f"fakta #{i + 1}{f' ({fid})' if fid else ''}: {why}")
        elif isinstance(fact, dict):
            seen.add(fact["id"])
    return data, problems


def applies(fact, full_ver):
    """Fakta berlaku untuk versi ini? `versions` dicocokkan sebagai awalan bertitik
    ("9" cocok 9.0/9.1, "9.1" cocok 9.1 dan 9.1.4)."""
    versions = fact.get("versions")
    if not versions:
        return True
    return any(full_ver == v or full_ver.startswith(v.rstrip(".") + ".") for v in versions)


def matches(actual, fact):
    if "expect_re" in fact:
        return re.search(fact["expect_re"], actual, re.MULTILINE) is not None
    return scen.compare_expect(actual, fact["expect"])


def shell_for(kind, body, prefix):
    """Blok shell untuk probe php/sh (sql lewat scen.query_scalar)."""
    body = body.replace("{prefix}", prefix)
    if kind == "sh":
        return f"cd /var/www/html && ( {body}\n) 2>&1"
    # Notice deprecation PHP baru (8.4/8.5 atas core lama) dibungkam sesudah boot: puluhan baris
    # itu bukan nilai yang diukur. Error lain tetap tampil — fatal sering justru buktinya.
    return (f"cat > {PHP_FILE} <<'{HEREDOC_END}'\n<?php\nrequire '/var/www/html/config/config.inc.php';\n"
            "error_reporting(error_reporting() & ~E_DEPRECATED & ~E_USER_DEPRECATED);\n"
            f"{body}\n{HEREDOC_END}\ncd /var/www/html && php -d display_errors=1 {PHP_FILE} 2>&1; "
            f"rc=$?; rm -f {PHP_FILE}; exit $rc")


def summarize(versions):
    counts = {"holds": 0, "refuted": 0, "error": 0, "skipped": 0}
    refuted = []
    for ver, res in versions.items():
        for f in res.get("facts", []):
            counts[f["verdict"]] += 1
            if f["verdict"] in ("refuted", "error"):
                refuted.append({"id": f["id"], "version": ver, "verdict": f["verdict"],
                                "claim": f["claim"], "actual": f.get("actual", "")[:300]})
    return counts, refuted


# ---------------------------------------------------------------------------
# Eksekusi di container
# ---------------------------------------------------------------------------
def run_fact(session, fact, prefix, timeout):
    kind, body = next(iter(fact["probe"].items()))
    out = {"id": fact["id"], "claim": fact["claim"], "kind": kind}
    try:
        if kind == "sql":
            ok, actual = scen.query_scalar(session, body.replace("{prefix}", prefix))
            rc = 0 if ok else 1
        else:
            cp = fl._exec(session, {}, shell_for(kind, body, prefix), timeout)
            rc, actual = cp.returncode, (cp.stdout or "") + (cp.stderr or "")
    except subprocess.TimeoutExpired:
        out.update(verdict="error", actual="", detail=f"timeout {timeout} dtk")
        return out
    # Vonis atas keluaran UTUH; yang disimpan hanya ekornya. Mencocokkan ekor saja membuat nilai
    # yang tercetak lebih dulu lalu tertimbun keluaran lain terbaca `refuted` (bankwire 2026-12-23).
    full = actual.strip()
    out.update(rc=rc, actual=full[-VALUE_LIMIT:], verdict="holds" if matches(full, fact) else "refuted")
    if len(full) > VALUE_LIMIT:
        out["actual_truncated"] = True
    out["expected"] = fact.get("expect", fact.get("expect_re"))
    out["match"] = "regex" if "expect_re" in fact else "exact"
    return out


def boot_and_run(module_dir, mod_name, full_ver, tag, *, orchestrator, db_image, ps_domain,
                 startup_timeout, op_timeout, allow_pull, install, work):
    """Boot flashlight satu versi, (install module), baca prefix, lalu `work(session, prefix)`.

    Dipakai bersama ps-fact-probe dan ps-perf-probe. Return (install_info, err, work_result):
    err = alasan lingkungan tak siap (image absen, pull/boot/install gagal, prefix tak terbaca) —
    `work` tak dipanggil dan work_result None. Container selalu dibongkar.
    """
    mode = orchestrator
    if mode == "auto":
        mode = "compose" if fl.compose_available() else "manual"
    image_ref = f"{fl.IMAGE}:{tag}"
    missing = [i for i in (image_ref, db_image) if not fl.image_present(i)]
    if missing and not allow_pull:
        return None, f"image belum ada lokal & pull tak diizinkan: {', '.join(missing)}", None
    for i in missing:
        perr = fl.pull_image(i, op_timeout)
        if perr:
            return None, f"pull gagal: {perr[:300]}", None
    if mode == "compose":
        session, err = fl._bring_up_compose(module_dir, full_ver, image_ref, db_image, ps_domain, op_timeout)
    else:
        session, err = fl._bring_up_manual(module_dir, image_ref, db_image, ps_domain, startup_timeout)
    info = None
    try:
        if not err:
            ok, status = fl.wait_healthy(session["ps_container"], startup_timeout)
            err = None if ok else f"flashlight tak jadi 'healthy' ({status})"
        if not err and install:
            info, ierr = scen.install_module(session, mod_name, op_timeout)
            if ierr or not info.get("ok"):
                err = ierr or "install module gagal"
        prefix = scen.read_db_prefix(session) if not err else ""
        if not err and not prefix:
            err = "prefix tabel tak terbaca dari parameters.php"
        if err:
            return info, err, None
        return info, None, work(session, prefix)
    finally:
        fl._teardown(session)


def probe_version(module_dir, mod_name, full_ver, tag, facts, *, orchestrator, db_image, ps_domain,
                  startup_timeout, op_timeout, allow_pull, install):
    """Boot flashlight satu versi, (install module), jalankan tiap fakta yang berlaku."""
    fl.progress_version(full_ver)
    res = {"version": full_ver, "tag": tag, "image": f"{fl.IMAGE}:{tag}", "install": None,
           "facts": [], "errors": []}
    todo = [f for f in facts if applies(f, full_ver)]
    res["facts"] = [{"id": f["id"], "claim": f["claim"], "verdict": "skipped"}
                    for f in facts if not applies(f, full_ver)]
    if not todo:
        return res

    def work(session, prefix):
        out = []
        for fact in todo:
            with fl.phase("fact", op_timeout, fact["id"]):
                out.append(run_fact(session, fact, prefix, op_timeout))
        return out

    info, err, done = boot_and_run(
        module_dir, mod_name, full_ver, tag, orchestrator=orchestrator, db_image=db_image,
        ps_domain=ps_domain, startup_timeout=startup_timeout, op_timeout=op_timeout,
        allow_pull=allow_pull, install=install, work=work)
    res["install"] = info
    if err:
        res["errors"].append(err)
        res["facts"] += [{"id": f["id"], "claim": f["claim"], "verdict": "error", "detail": err[:200]}
                         for f in todo]
    else:
        res["facts"] += done
    return res


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Probe fakta rencana di flashlight.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--check", action="store_true", help="validasi file fakta saja, tanpa Docker")
    ap.add_argument("--versions", default="1.7.8,8.1,9.1", help="Versi target dipisah koma")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py (setelan keluarga flashlight)")
    ap.add_argument("--tag-map", default="")
    ap.add_argument("--extra-tag-map", default="")
    ap.add_argument("--orchestrator", choices=["auto", "compose", "manual"], default=fl.DEFAULT_ORCHESTRATOR)
    ap.add_argument("--db-image", default=fl.DEFAULT_DB_IMAGE)
    ap.add_argument("--ps-domain", default=fl.DEFAULT_PS_DOMAIN)
    ap.add_argument("--startup-timeout", type=int, default=fl.DEFAULT_STARTUP_TIMEOUT)
    ap.add_argument("--timeout", type=int, default=300, help="Batas detik tiap operasi (default 300)")
    ap.add_argument("--allow-image-pull", action="store_true")
    ap.add_argument("--no-install", action="store_true", help="jangan install module (fakta murni core)")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    fl.add_progress_args(ap)
    args = ap.parse_args(argv)

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    facts, problems = load_facts(module_dir)
    if args.check or problems:
        print(json.dumps({"facts_file": str(module_dir / FACTS_FILE), "facts": len(facts),
                          "problems": problems}, ensure_ascii=False))
        return 2 if problems else 0
    fl.apply_target_config(args, ap, module_dir)
    fl.progress_init(args.progress_file, args.slow_after)
    if not fl.job_start(args, module_dir.name, "facts"):
        return 2

    result = {"module": module_dir.name, "facts_file": str(module_dir / FACTS_FILE),
              "docker_available": fl.docker_available(), "versions": {}}
    if result["docker_available"]:
        tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
        for full_ver in [v.strip() for v in args.versions.split(",") if v.strip()]:
            tag = fl.resolve_tag(tag_map, full_ver)
            if not tag:
                print(f"error: versi tak dikenal di tag map: {full_ver}", file=sys.stderr)
                return 2
            result["versions"][full_ver] = probe_version(
                module_dir, module_dir.name, full_ver, tag, facts, orchestrator=args.orchestrator,
                db_image=args.db_image, ps_domain=args.ps_domain, startup_timeout=args.startup_timeout,
                op_timeout=args.timeout, allow_pull=args.allow_image_pull, install=not args.no_install)
    counts, refuted = summarize(result["versions"])
    result.update(summary=counts, refuted=refuted, **{"pass": not refuted})
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"pass": result["pass"], "docker_available": result["docker_available"],
                      "summary": counts, "refuted": refuted, "output": args.output}, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
