#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-perf-probe.py — probe performa module di flashlight.

Kontrak: (1) file probe divalidasi sebelum Docker (kunci, id unik lintas file, op wajib
`expect_re` sebagai guard, page path relatif, form hanya POST) dan `--check` keluar 2 bila cacat;
(2) skrip PHP op memuat config, setup tak diukur, cold + warm, kalibrasi query; skrip page tak
memuat PS dan memakai Host = ps_domain; (3) guard: output/status/body yang tak cocok =
guard_failed, angkanya tak dipakai; payload kosong/exception = error; (4) porsi module per flow =
Σ median cold op / median halaman, `lean` true hanya bila semua flow ber-page terukur di bawah
ambang, false bila ada yang di atas, null bila tak terukur.
Jalankan: uv run scripts/tests/test-ps-perf-probe.py
"""
import base64
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "ps-perf-probe.py"
spec = importlib.util.spec_from_file_location("ps_perf_probe", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


OP = {"id": "table-exists", "setup": "$m = Module::getInstanceByName('x');",
      "php": "echo (int) $m->tableExists();", "expect_re": "^1$"}
PAGE = {"path": "/index.php?fc=module&module=x&controller=confirm", "method": "POST",
        "form": {"id_order": "5"}, "expect_re": "confirm-form"}
GOOD = {"setup": {"php": "Db::getInstance()->execute('SELECT 1');"}, "runs": 3, "warm": 2,
        "flows": [{"id": "confirm-post", "page": PAGE, "ops": [OP]},
                  {"id": "gdpr-export", "ops": [{**OP, "id": "gdpr", "versions": ["9.1"]}]}]}


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = mod.main([str(a) for a in args])
    return rc, out.getvalue(), err.getvalue()


def test_validation():
    ok = True
    ok &= check("spec sah lolos", mod.spec_problems(GOOD) == [])
    cases = [
        ({**GOOD, "extra": 1}, "kunci tak dikenal"),
        ({**GOOD, "runs": 0}, "`runs` harus"),
        ({**GOOD, "warm": 0}, None),
        ({**GOOD, "setup": {"sql": "x"}}, "`setup` bila ada"),
        ({**GOOD, "flows": []}, "`flows` wajib"),
        ({**GOOD, "flows": [{"id": "a-b"}]}, "butuh `page` atau minimal satu op"),
        ({**GOOD, "flows": [{"id": "a-b", "ops": [{k: v for k, v in OP.items() if k != "expect_re"}]}]},
         "`expect_re` wajib"),
        ({**GOOD, "flows": [{"id": "a-b", "ops": [OP]}, {"id": "c-d", "ops": [OP]}]}, "dipakai dua kali"),
        ({**GOOD, "flows": [{"id": "a-b", "ops": [OP]}, {"id": "a-b", "ops": [{**OP, "id": "z-z"}]}]},
         "`id` flow dipakai dua kali"),
        ({**GOOD, "flows": [{"id": "a-b", "page": {"path": "http://x/"}}]}, "`page.path` wajib"),
        ({**GOOD, "flows": [{"id": "a-b", "page": {"path": "/", "form": {"a": "b"}}}]}, "hanya untuk method POST"),
        ({**GOOD, "flows": [{"id": "a-b", "page": {"path": "/", "expect_status": "200"}}]}, "kode HTTP"),
        ({**GOOD, "flows": [{"id": "a-b", "ops": [{**OP, "php": "x PSM_PERF_PROBE_EOF"}]}]}, "tak boleh memuat"),
        ({**GOOD, "flows": [{"id": "a-b", "ops": [{**OP, "expect_re": "("}]}]}, "bukan regex sah"),
    ]
    for spec_, want in cases:
        got = mod.spec_problems(spec_)
        if want is None:
            ok &= check("warm 0 sah", got == [])
        else:
            ok &= check(f"ditolak: {want}", any(want in p for p in got))
    with tempfile.TemporaryDirectory() as td:
        m = Path(td) / "mymod"
        m.mkdir()
        rc, out, _ = run_cli(m, "--check")
        ok &= check("file absen -> exit 2", rc == 2 and "tak ada" in json.loads(out)["problems"][0])
        (m / mod.PROBES_FILE).write_text(json.dumps(GOOD), encoding="utf-8")
        rc, out, _ = run_cli(m, "--check")
        ok &= check("--check sah -> exit 0, hitungan flow/op",
                    rc == 0 and json.loads(out)["flows"] == 2 and json.loads(out)["ops"] == 2)
    return ok


def test_php_text():
    ok = True
    php = mod.op_php(OP, 4)
    ok &= check("op: require config, setup di closure ctx, body di closure op",
                "require '/var/www/html/config/config.inc.php';" in php
                and "$m = Module::getInstanceByName('x');" in php and "echo (int) $m->tableExists();" in php
                and "extract($__psm_ctx);" in php)
    ok &= check("op: cold + 4 warm, kalibrasi Questions, catch Throwable, MARK",
                "$__psm_i <= 4" in php and "SHOW SESSION STATUS LIKE 'Questions'" in php
                and "$b - $a" in php and "catch (\\Throwable $e)" in php and mod.MARK in php)
    page = mod.page_php(PAGE, "localhost:8000", 5)
    cfg = json.loads(base64.b64decode(page.split("base64_decode('")[1].split("'")[0]))
    ok &= check("page: tanpa bootstrap PS, Host = ps_domain, POST form, runs+1",
                "config.inc.php" not in page and cfg["headers"]["Host"] == "localhost:8000"
                and cfg["method"] == "POST" and cfg["form"] == {"id_order": "5"} and "$i <= 5" in page
                and "SHOW GLOBAL STATUS LIKE 'Questions'" in page and "'#\\s(\\d{3})\\s?#'" in page)
    sh = mod.shell_for_php("<?php echo 1;\n", 3)
    ok &= check("shell: heredoc kutip, ulang 3 proses, file dihapus",
                "<<'PSM_PERF_PROBE_EOF'" in sh and "-lt 3" in sh and sh.endswith("rm -f /tmp/psm-perf-probe.php"))
    marks = mod.parse_marks("noise\n@@PSM_PERF@@{\"a\":1}\n@@PSM_PERF@@{rusak\n@@PSM_PERF@@{\"a\":2}\n")
    ok &= check("parse_marks: urut, baris rusak dilewati", marks == [{"a": 1}, {"a": 2}])
    return ok


def _payload(cold, warm, out="1", error=None):
    return {"cold": cold, "warm": warm, "out": out, "error": error}


def test_summaries():
    ok = True
    r = mod.summarize_op(OP, [_payload([2.0, 1], [[0.1, 0]]), _payload([3.0, 1], [[0.2, 0]]),
                              _payload([2.5, 1], [[0.1, 0]])], "")
    ok &= check("op terukur: median cold, min/max, query, warm",
                r["verdict"] == "measured" and r["cold_ms"] == {"median": 2.5, "min": 2.0, "max": 3.0}
                and r["cold_queries"] == 1 and r["warm_ms"] == 0.1 and r["warm_calls"] == 3)
    r = mod.summarize_op(OP, [_payload([0.003, 0], [], out="0")], "")
    ok &= check("guard: output tak cocok -> guard_failed, tanpa angka",
                r["verdict"] == "guard_failed" and "cold_ms" not in r)
    r = mod.summarize_op(OP, [_payload(None, [], error="PrestaShopException: boom")], "")
    ok &= check("exception -> error", r["verdict"] == "error" and "boom" in r["detail"])
    r = mod.summarize_op(OP, [], "PHP Fatal error: x")
    ok &= check("tanpa payload -> error dgn tail", r["verdict"] == "error" and "Fatal" in r["tail"])

    body = base64.b64encode(b"<form id='confirm-form'>").decode()
    payload = {"runs": [[900.0, 300, 200], [300.0, 120, 200], [320.0, 121, 200], [310.0, 400, 200]],
               "body": body, "error": None}
    r = mod.summarize_page(PAGE, payload, "")
    ok &= check("page: pemanasan dibuang, median ms & query",
                r["verdict"] == "measured" and r["warmup_ms"] == 900.0 and r["ms"]["median"] == 310.0
                and r["queries"] == 121 and r["runs"] == 3)
    r = mod.summarize_page(PAGE, {**payload, "runs": [[1, 1, 200], [1, 1, 302]]}, "")
    ok &= check("page: status lain -> guard_failed", r["verdict"] == "guard_failed" and "302" in r["detail"])
    r = mod.summarize_page(PAGE, {**payload, "body": base64.b64encode(b"<p>login</p>").decode()}, "")
    ok &= check("page: body tak cocok -> guard_failed", r["verdict"] == "guard_failed")

    measured_page = mod.summarize_page(PAGE, payload, "")
    op = mod.summarize_op(OP, [_payload([2.0, 2], [])], "")
    f = mod.flow_share({"id": "confirm-post", "ops": [op, {**op, "id": "b"}], "page": measured_page}, 5.0)
    ok &= check("porsi = Σ op / halaman", f["judged"] and f["module_ms"] == 4.0
                and f["module_share_pct"] == round(400 / 310, 2) and f["module_queries"] == 4
                and f["over_threshold"] is False)
    g = mod.flow_share({"id": "gdpr", "ops": [op], "page": None}, 5.0)
    ok &= check("flow tanpa page tak dinilai", g["judged"] is False and g["module_share_pct"] is None)
    h = mod.flow_share({"id": "bad", "ops": [mod.summarize_op(OP, [], "")], "page": measured_page}, 5.0)
    ok &= check("op gagal -> flow tak dinilai", h["judged"] is False)
    big = mod.flow_share({"id": "big", "ops": [mod.summarize_op(OP, [_payload([40.0, 9], [])], "")],
                          "page": measured_page}, 5.0)

    s = mod.summarize({"9.1": {"errors": [], "setup": {"verdict": "ok"}, "flows": [f, g]}}, 5.0)
    ok &= check("lean true: semua flow ber-page kecil", s["lean"] is True and s["flows_judged"] == 1
                and s["failures"] == [])
    s = mod.summarize({"9.1": {"errors": [], "flows": [f, big]}}, 5.0)
    ok &= check("lean false: ada flow >= ambang", s["lean"] is False
                and s["flows_over_threshold"][0]["flow"] == "big")
    s = mod.summarize({"9.1": {"errors": [], "flows": [h]}}, 5.0)
    ok &= check("lean null + failure bila op gagal", s["lean"] is None
                and s["failures"][0]["verdict"] == "error")
    s = mod.summarize({"9.1": {"errors": ["image absen"], "flows": []}}, 5.0)
    ok &= check("error lingkungan masuk failures", s["failures"][0]["id"] == "(lingkungan)" and s["lean"] is None)
    return ok


def test_run_with_fake_exec():
    ok = True
    seen = []

    def fake_exec(session, env, inner, timeout):
        seen.append(inner)
        if "TIMEOUT" in inner:
            raise subprocess.TimeoutExpired(inner, timeout)
        line = mod.MARK + json.dumps(_payload([1.5, 1], [[0.2, 0]]))
        return subprocess.CompletedProcess([], 0, stdout="\n".join([line] * 3) + "\n", stderr="")

    orig = mod.fl._exec
    mod.fl._exec = fake_exec
    try:
        r = mod.run_op({}, OP, 3, 1, 5)
        ok &= check("run_op: 3 payload -> measured", r["verdict"] == "measured" and r["runs"] == 3)
        r = mod.run_op({}, {**OP, "php": "TIMEOUT"}, 3, 1, 5)
        ok &= check("run_op: timeout -> error", r["verdict"] == "error" and "timeout" in r["detail"])
        out = mod.measure_version({}, {**GOOD, "setup": None}, "8.1", "localhost:8000", 5, 5.0)
        ok &= check("versions op: gdpr (9.1) dilewati di 8.1",
                    out["flows"][1]["ops"] == [] and out["flows"][1]["skipped_ops"] == ["gdpr"])
    finally:
        mod.fl._exec = orig
    return ok


def main():
    ok = test_validation() & test_php_text() & test_summaries() & test_run_with_fake_exec()
    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
