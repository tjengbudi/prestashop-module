#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-fact-probe.py — probe fakta rencana di flashlight.

Kontrak: (1) file fakta divalidasi sebelum Docker (kunci, id unik, tepat satu probe php/sql/sh,
tepat satu expect/expect_re, `ps_` diketik ditolak) dan `--check` keluar 2 bila cacat;
(2) `versions` dicocokkan sebagai awalan bertitik; (3) probe php dibungkus require config +
heredoc, sh dijalankan di /var/www/html, `{prefix}` disubstitusi; (4) vonis holds/refuted dari
expect atau expect_re, error saat timeout; (5) ringkasan menghitung tiap vonis dan mendaftar
refuted/error.
Jalankan: uv run scripts/tests/test-ps-fact-probe.py
"""
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "ps-fact-probe.py"
spec = importlib.util.spec_from_file_location("ps_fact_probe", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


GOOD = [
    {"id": "core-getvalue-adds-limit", "claim": "getValue menambah LIMIT 1",
     "probe": {"php": "echo 'x';"}, "expect": "error"},
    {"id": "hook-id-type", "claim": "id_hook int", "probe": {"sql": "SELECT DATA_TYPE FROM x WHERE t='{prefix}hook'"},
     "expect_re": "^int", "versions": ["9.1"]},
    {"id": "bo-bootstrap", "claim": "BO 9.1 Bootstrap 4", "probe": {"sh": "grep -o 'v4' a.css"},
     "expect": "v4", "note": "cek tema"},
]


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = mod.main([str(a) for a in args])
    return rc, out.getvalue(), err.getvalue()


def test_validation():
    ok = True
    p = mod.fact_problem
    ok &= check("fakta sah lolos", all(p(f) is None for f in GOOD))
    bad = [
        ({**GOOD[0], "extra": 1}, "kunci tak dikenal"),
        ({**GOOD[0], "id": "Bad Id"}, "`id` wajib"),
        ({**GOOD[0], "claim": " "}, "`claim` wajib"),
        ({**GOOD[0], "probe": {"php": "x", "sh": "y"}}, "tepat satu dari php/sql/sh"),
        ({**GOOD[0], "probe": {"curl": "x"}}, "tepat satu dari php/sql/sh"),
        ({**GOOD[0], "probe": {"sql": "SELECT * FROM ps_hook"}}, "`ps_` diketik"),
        ({**GOOD[0], "probe": {"php": "x\nPSM_FACT_PROBE_EOF\n"}}, "tak boleh memuat"),
        ({**GOOD[0], "expect_re": "x"}, "tepat satu dari `expect` atau `expect_re`"),
        ({k: v for k, v in GOOD[0].items() if k != "expect"}, "tepat satu dari `expect`"),
        ({**{k: v for k, v in GOOD[0].items() if k != "expect"}, "expect_re": "("}, "bukan regex sah"),
        ({**GOOD[0], "versions": []}, "`versions`"),
    ]
    for fact, want in bad:
        why = p(fact) or ""
        ok &= check(f"ditolak: {want}", want in why)
    with tempfile.TemporaryDirectory() as td:
        m = Path(td) / "mymod"
        m.mkdir()
        facts, problems = mod.load_facts(m)
        ok &= check("file fakta absen = problem", not facts and "tak ada" in problems[0])
        (m / mod.FACTS_FILE).write_text(json.dumps(GOOD + [GOOD[0]]), encoding="utf-8")
        _, problems = mod.load_facts(m)
        ok &= check("id ganda ditolak", len(problems) == 1 and "dua kali" in problems[0])
        rc, out, _ = run_cli(m, "--check")
        ok &= check("--check cacat -> exit 2 dengan problems", rc == 2 and json.loads(out)["problems"])
        (m / mod.FACTS_FILE).write_text(json.dumps(GOOD), encoding="utf-8")
        rc, out, _ = run_cli(m, "--check")
        ok &= check("--check sah -> exit 0, jumlah fakta", rc == 0 and json.loads(out)["facts"] == 3)
        rc, _, _ = run_cli(Path(td) / "tiada", "--check")
        ok &= check("module bukan folder -> exit 2", rc == 2)
    return ok


def test_versions_and_shell():
    ok = True
    f = {"versions": ["9", "8.1"]}
    ok &= check("awalan bertitik: 9 cocok 9.1, 8.1 cocok 8.1.6, 1.7.8 tidak",
                mod.applies(f, "9.1") and mod.applies(f, "8.1.6") and not mod.applies(f, "1.7.8")
                and not mod.applies({"versions": ["9.1"]}, "9.10") and mod.applies({}, "1.7.8"))
    php = mod.shell_for("php", "echo _DB_PREFIX_ . '{prefix}';", "xy_")
    ok &= check("php: require config + heredoc + {prefix}",
                "require '/var/www/html/config/config.inc.php';" in php and "<<'PSM_FACT_PROBE_EOF'" in php
                and "'xy_'" in php and "php -d display_errors=1" in php and "rm -f" in php
                and "~E_DEPRECATED" in php and php.index("config.inc.php") < php.index("~E_DEPRECATED") < php.index("echo _DB_PREFIX_"))
    sh = mod.shell_for("sh", "ls {prefix}", "ab_")
    ok &= check("sh: di /var/www/html, stderr digabung", sh.startswith("cd /var/www/html && ( ls ab_")
                and sh.endswith(") 2>&1"))
    return ok


def test_run_fact():
    ok = True
    calls = []

    def fake_exec(session, env, inner, timeout):
        calls.append(inner)
        if "TIMEOUT" in inner:
            raise subprocess.TimeoutExpired(inner, timeout)
        out = "Bootstrap v4.6.2" if "grep" in inner else "error"
        if "PANJANG" in inner:
            out = "nilai-awal\n" + "Deprecated: x\n" * 400
        return subprocess.CompletedProcess([], 0, stdout=out + "\n", stderr="")

    orig_exec, orig_q = mod.fl._exec, mod.scen.query_scalar
    mod.fl._exec = fake_exec
    mod.scen.query_scalar = lambda session, sql: (True, "int" if "xy_hook" in sql else "?")
    try:
        r = mod.run_fact({}, GOOD[0], "xy_", 5)
        ok &= check("php cocok expect -> holds", r["verdict"] == "holds" and r["actual"] == "error")
        r = mod.run_fact({}, GOOD[1], "xy_", 5)
        ok &= check("sql dgn {prefix} cocok expect_re -> holds", r["verdict"] == "holds" and r["match"] == "regex")
        r = mod.run_fact({}, {**GOOD[2], "expect": "v5"}, "xy_", 5)
        ok &= check("sh tak cocok -> refuted dgn nilai aktual",
                    r["verdict"] == "refuted" and r["actual"] == "Bootstrap v4.6.2")
        r = mod.run_fact({}, {**GOOD[2], "probe": {"sh": "PANJANG"}, "expect_re": "^nilai-awal$"}, "xy_", 5)
        ok &= check("keluaran panjang: vonis atas keluaran utuh, yang disimpan ekornya (ditandai terpotong)",
                    r["verdict"] == "holds" and "nilai-awal" not in r["actual"]
                    and len(r["actual"]) <= mod.VALUE_LIMIT and r.get("actual_truncated") is True)
        r = mod.run_fact({}, {**GOOD[2], "probe": {"sh": "TIMEOUT"}}, "xy_", 5)
        ok &= check("timeout -> error", r["verdict"] == "error" and "timeout" in r["detail"])
    finally:
        mod.fl._exec, mod.scen.query_scalar = orig_exec, orig_q
    counts, refuted = mod.summarize({"9.1": {"facts": [
        {"id": "a", "claim": "c", "verdict": "holds"}, {"id": "b", "claim": "c", "verdict": "refuted", "actual": "v"},
        {"id": "c", "claim": "c", "verdict": "skipped"}, {"id": "d", "claim": "c", "verdict": "error"}]}})
    ok &= check("ringkasan menghitung vonis & mendaftar refuted/error",
                counts == {"holds": 1, "refuted": 1, "error": 1, "skipped": 1}
                and [(x["id"], x["version"]) for x in refuted] == [("b", "9.1"), ("d", "9.1")])
    return ok


def main():
    ok = test_validation() & test_versions_and_shell() & test_run_fact()
    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
