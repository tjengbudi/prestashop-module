#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Probe performa — ukur biaya operasi module dan halaman yang memuatnya, di flashlight.

Kenapa ada: satu-satunya run psm-optimize nyata (paymentconfirmation) menghabiskan kerjanya
di harness ukur buatan tangan — container Xdebug, seed data, timing 10x/30x — dan harness v1
sempat mengukur no-op tanpa ketahuan (`getRow()` PS 9 menggandakan LIMIT, target diam-diam
`false`). Hasil akhirnya: module cuma 0,17-0,65 % waktu halaman. Skrip ini membuat pengukuran
itu murah, semetode untuk before/after, dan menolak mengukur target yang tak bekerja.

File probe (`<module>/.psm-perf-probes.json`, ditulis psm-optimize):

  {"setup": {"php": "…seed data, sekali per versi sesudah install…"},     # opsional
   "runs": 7, "warm": 10, "page_runs": 10,                               # opsional (default ini)
   "flows": [
     {"id": "confirm-post",
      "page": {"path": "/index.php?fc=module&module=paymentconfirmation&controller=confirm",
               "method": "POST", "form": {"id_order": "5"}, "headers": {"X-A": "b"},
               "expect_status": 200, "expect_re": "payment-confirmation-form"},  # page opsional
      "ops": [
        {"id": "bankwire-table-exists",
         "setup": "$m = Module::getInstanceByName('paymentconfirmation');",   # opsional, tak diukur
         "php": "echo (int) $m->bankwireTableExists();",
         "expect_re": "^1$",
         "versions": ["8.1", "9.1"], "note": "…"}]}]}

Op: `php` dijalankan di proses PHP CLI BARU per run (sesudah `config.inc.php`, konteks PS
penuh) — panggilan pertama = `cold` (mewakili satu request: proses PHP baru, static cache
kosong), lalu `warm` panggilan berikutnya di proses yang sama. Variabel dari `setup` op
tersedia di `php`. Output (echo) panggilan pertama WAJIB cocok `expect_re` — guard yang
membuktikan target benar-benar bekerja; tak cocok = `guard_failed`, angkanya tak dipakai.
Query = delta `SHOW SESSION STATUS 'Questions'` koneksi Db PS, dikalibrasi overhead-nya.

Page: request HTTP ke webserver container (Host = ps_domain), `page_runs` kali sesudah satu
request pemanasan (compile Smarty/cache), tanpa profiler. Query = delta `Questions` GLOBAL
(container terisolasi; derau healthcheck DB tersaring median). Status harus `expect_status`
(default 200) dan body cocok `expect_re` bila ada.

Porsi module per flow = Σ median cold ms op-nya / median ms halaman. Flow ber-page dengan porsi
< `--share-threshold` (default 5 %) = kecil. `summary.lean` true bila tiap flow ber-page
terukur dan semuanya kecil; false bila ada yang >= ambang; null bila tak ada yang bisa dinilai.
Perkiraan: op hanya mencakup kerja yang kamu daftarkan untuk flow itu.

Exit: 0 = semua guard lolos (atau Docker absen: `docker_available` false),
      1 = ada guard_failed/error, 2 = input cacat.

Pemakaian:
  uv run scripts/ps-perf-probe.py <module-path> --versions 9.1 -o <reports>/<module>-perf.json
  uv run scripts/ps-perf-probe.py <module-path> --check
"""
import argparse
import base64
import importlib.util
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
PROBES_FILE = ".psm-perf-probes.json"
TOP_KEYS = ("setup", "runs", "warm", "page_runs", "flows")
FLOW_KEYS = ("id", "page", "ops", "note")
PAGE_KEYS = ("path", "method", "form", "headers", "expect_status", "expect_re")
OP_KEYS = ("id", "php", "setup", "expect_re", "versions", "note")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
DEFAULTS = {"runs": 7, "warm": 10, "page_runs": 10}
LIMITS = {"runs": 50, "warm": 1000, "page_runs": 100}
MARK = "@@PSM_PERF@@"
HEREDOC_END = "PSM_PERF_PROBE_EOF"
PHP_FILE = "/tmp/psm-perf-probe.php"
BODY_LIMIT = 400_000
OUT_LIMIT = 2000


def load_sibling(path, name):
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


fp = load_sibling(_HERE / "ps-fact-probe.py", "ps_fact_probe")
scen, fl = fp.scen, fp.fl


# ---------------------------------------------------------------------------
# Validasi (murni)
# ---------------------------------------------------------------------------
def _regex_problem(value, label):
    if not isinstance(value, str) or not value:
        return f"`{label}` harus regex tak kosong"
    try:
        re.compile(value)
    except re.error as e:
        return f"`{label}` bukan regex sah: {e}"
    return None


def _php_problem(value, label, required):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        return f"`{label}` wajib: kode PHP tak kosong"
    if HEREDOC_END in value or MARK in value:
        return f"`{label}` tak boleh memuat {HEREDOC_END}/{MARK}"
    return None


def page_problem(page):
    if not isinstance(page, dict):
        return "`page` harus objek"
    extra = sorted(k for k in page if k not in PAGE_KEYS)
    if extra:
        return f"kunci page tak dikenal ({', '.join(extra)}; sah: {', '.join(PAGE_KEYS)})"
    path = page.get("path")
    if not isinstance(path, str) or not path.startswith("/") or "://" in path:
        return "`page.path` wajib: path relatif berawalan '/', mis. /index.php?controller=cart"
    if page.get("method", "GET") not in ("GET", "POST"):
        return "`page.method` GET atau POST"
    for k in ("form", "headers"):
        v = page.get(k)
        if v is not None and (not isinstance(v, dict)
                              or not all(isinstance(a, str) and isinstance(b, str) for a, b in v.items())):
            return f"`page.{k}` harus objek string->string"
    if page.get("form") and page.get("method", "GET") != "POST":
        return "`page.form` hanya untuk method POST"
    st = page.get("expect_status", 200)
    if not isinstance(st, int) or isinstance(st, bool) or not 100 <= st <= 599:
        return "`page.expect_status` harus kode HTTP"
    if "expect_re" in page:
        return _regex_problem(page["expect_re"], "page.expect_re")
    return None


def op_problem(op):
    if not isinstance(op, dict):
        return "op bukan objek"
    extra = sorted(k for k in op if k not in OP_KEYS)
    if extra:
        return f"kunci op tak dikenal ({', '.join(extra)}; sah: {', '.join(OP_KEYS)})"
    if not isinstance(op.get("id"), str) or not ID_RE.match(op["id"]):
        return "`id` op wajib: huruf kecil/angka/'-', 2-80 karakter"
    why = _php_problem(op.get("php"), "php", True) or _php_problem(op.get("setup"), "setup", False)
    if why:
        return why
    if "expect_re" not in op:
        return "`expect_re` wajib — guard yang membuktikan target bekerja (output echo panggilan pertama)"
    why = _regex_problem(op["expect_re"], "expect_re")
    if why:
        return why
    versions = op.get("versions")
    if versions is not None and (not isinstance(versions, list) or not versions
                                 or not all(isinstance(v, str) and v.strip() for v in versions)):
        return "`versions` bila ada: daftar versi tak kosong"
    if "note" in op and not isinstance(op["note"], str):
        return "`note` harus string"
    return None


def spec_problems(spec):
    """Daftar alasan file probe cacat (kosong = sah)."""
    if not isinstance(spec, dict):
        return ["file probe harus objek JSON"]
    problems = []
    extra = sorted(k for k in spec if k not in TOP_KEYS)
    if extra:
        problems.append(f"kunci tak dikenal ({', '.join(extra)}; sah: {', '.join(TOP_KEYS)})")
    setup = spec.get("setup")
    if setup is not None:
        if not isinstance(setup, dict) or list(setup) != ["php"]:
            problems.append("`setup` bila ada: {\"php\": \"…\"}")
        else:
            why = _php_problem(setup["php"], "setup.php", True)
            if why:
                problems.append(why)
    for k, lim in LIMITS.items():
        if k in spec:
            v = spec[k]
            if not isinstance(v, int) or isinstance(v, bool) or not (1 if k != "warm" else 0) <= v <= lim:
                problems.append(f"`{k}` harus bilangan bulat {1 if k != 'warm' else 0}..{lim}")
    flows = spec.get("flows")
    if not isinstance(flows, list) or not flows:
        return problems + ["`flows` wajib: daftar flow tak kosong"]
    seen_flow, seen_op = set(), set()
    for i, flow in enumerate(flows, 1):
        tag = f"flow #{i}"
        if not isinstance(flow, dict):
            problems.append(f"{tag}: bukan objek")
            continue
        fid = flow.get("id")
        tag = f"flow #{i} ({fid})" if isinstance(fid, str) else tag
        extra = sorted(k for k in flow if k not in FLOW_KEYS)
        if extra:
            problems.append(f"{tag}: kunci tak dikenal ({', '.join(extra)}; sah: {', '.join(FLOW_KEYS)})")
        if not isinstance(fid, str) or not ID_RE.match(fid):
            problems.append(f"{tag}: `id` wajib: huruf kecil/angka/'-', 2-80 karakter")
        elif fid in seen_flow:
            problems.append(f"{tag}: `id` flow dipakai dua kali")
        else:
            seen_flow.add(fid)
        if "page" in flow:
            why = page_problem(flow["page"])
            if why:
                problems.append(f"{tag}: {why}")
        ops = flow.get("ops", [])
        if not isinstance(ops, list):
            problems.append(f"{tag}: `ops` harus daftar")
            continue
        if not ops and "page" not in flow:
            problems.append(f"{tag}: butuh `page` atau minimal satu op")
        for j, op in enumerate(ops, 1):
            why = op_problem(op)
            if why is None and op["id"] in seen_op:
                why = "`id` op dipakai dua kali (unik di seluruh file)"
            if why:
                oid = op.get("id") if isinstance(op, dict) else None
                problems.append(f"{tag} op #{j}{f' ({oid})' if oid else ''}: {why}")
            elif isinstance(op, dict):
                seen_op.add(op["id"])
    return problems


def load_spec(module_dir):
    path = Path(module_dir) / PROBES_FILE
    if not path.is_file():
        return None, [f"{PROBES_FILE} tak ada di {module_dir}"]
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return None, [f"{PROBES_FILE} bukan JSON sah: {e}"]
    problems = spec_problems(spec)
    return (spec if not problems else None), problems


# ---------------------------------------------------------------------------
# Skrip PHP (murni: string)
# ---------------------------------------------------------------------------
def _indent(code):
    return "\n".join("    " + line for line in code.splitlines())


def op_php(op, warm):
    """Skrip PHP satu run op: cold + `warm` panggilan, satu baris MARK+JSON di akhir."""
    return f"""<?php
require '/var/www/html/config/config.inc.php';
function __psm_q() {{
    $r = Db::getInstance()->executeS("SHOW SESSION STATUS LIKE 'Questions'", true, false);
    return (is_array($r) && isset($r[0]['Value'])) ? (int) $r[0]['Value'] : null;
}}
$__psm_res = array('cold' => null, 'warm' => array(), 'out' => '', 'error' => null);
$__psm_lvl = ob_get_level();
try {{
    $__psm_ctx = (function () {{
{_indent(op.get("setup") or "")}
        return get_defined_vars();
    }})();
    $__psm_op = function () use ($__psm_ctx) {{
        extract($__psm_ctx);
{_indent(op["php"])}
    }};
    $a = __psm_q(); $b = __psm_q();
    $__psm_qo = ($a === null || $b === null) ? null : $b - $a;
    for ($__psm_i = 0; $__psm_i <= {int(warm)}; $__psm_i++) {{
        $q0 = __psm_q(); ob_start(); $t0 = microtime(true);
        $__psm_op();
        $t1 = microtime(true); $out = (string) ob_get_clean(); $q1 = __psm_q();
        $row = array(round(($t1 - $t0) * 1000, 4),
                     ($__psm_qo === null || $q0 === null || $q1 === null) ? null : $q1 - $q0 - $__psm_qo);
        if ($__psm_i === 0) {{ $__psm_res['cold'] = $row; $__psm_res['out'] = substr($out, 0, {OUT_LIMIT}); }}
        else {{ $__psm_res['warm'][] = $row; }}
    }}
}} catch (\\Throwable $e) {{
    while (ob_get_level() > $__psm_lvl) {{ ob_end_clean(); }}
    $__psm_res['error'] = get_class($e) . ': ' . $e->getMessage();
}}
echo "\\n{MARK}" . json_encode($__psm_res) . "\\n";
"""


def page_php(page, ps_domain, runs):
    """Skrip PHP (tanpa bootstrap PS) yang me-request halaman runs+1 kali; run 0 = pemanasan."""
    method = page.get("method", "GET")
    headers = {"Host": ps_domain, **(page.get("headers") or {})}
    form = page.get("form") or {}
    cfg = base64.b64encode(json.dumps({"path": page["path"], "method": method, "headers": headers,
                                       "form": form}).encode()).decode()
    return f"""<?php
$c = json_decode(base64_decode('{cfg}'), true);
$p = require '/var/www/html/app/config/parameters.php';
$p = isset($p['parameters']) ? $p['parameters'] : $p;
$host = $p['database_host']; $port = isset($p['database_port']) && $p['database_port'] ? $p['database_port'] : '3306';
if (strpos($host, ':') !== false) {{ list($host, $port) = explode(':', $host, 2); }}
$pdo = null;
try {{ $pdo = new PDO("mysql:host=$host;port=$port;dbname=" . $p['database_name'], $p['database_user'], $p['database_password']); }}
catch (\\Throwable $e) {{ $pdo = null; }}
function __psm_q($pdo) {{
    if (!$pdo) {{ return null; }}
    $r = $pdo->query("SHOW GLOBAL STATUS LIKE 'Questions'");
    $row = $r ? $r->fetch(PDO::FETCH_NUM) : false;
    return $row ? (int) $row[1] : null;
}}
$a = __psm_q($pdo); $b = __psm_q($pdo);
$qo = ($a === null || $b === null) ? null : $b - $a;
$hdr = '';
foreach ($c['headers'] as $k => $v) {{ $hdr .= "$k: $v\\r\\n"; }}
$opts = array('method' => $c['method'], 'ignore_errors' => true, 'follow_location' => 0, 'timeout' => 120);
if ($c['method'] === 'POST') {{
    $opts['content'] = http_build_query($c['form']);
    $hdr .= "Content-Type: application/x-www-form-urlencoded\\r\\n";
}}
$opts['header'] = $hdr;
$ctx = stream_context_create(array('http' => $opts));
$res = array('runs' => array(), 'body' => '', 'error' => null);
for ($i = 0; $i <= {int(runs)}; $i++) {{
    $q0 = __psm_q($pdo); $t0 = microtime(true);
    $body = @file_get_contents('http://127.0.0.1' . $c['path'], false, $ctx);
    $t1 = microtime(true); $q1 = __psm_q($pdo);
    $status = 0;
    if (isset($http_response_header[0]) && preg_match('#\\s(\\d{{3}})\\s?#', $http_response_header[0], $m)) {{ $status = (int) $m[1]; }}
    if ($body === false) {{ $res['error'] = 'request gagal'; $body = ''; }}
    $res['runs'][] = array(round(($t1 - $t0) * 1000, 3),
                           ($qo === null || $q0 === null || $q1 === null) ? null : $q1 - $q0 - $qo, $status);
    if ($i === {int(runs)}) {{ $res['body'] = base64_encode(substr($body, 0, {BODY_LIMIT})); }}
}}
echo "\\n{MARK}" . json_encode($res) . "\\n";
"""


def shell_for_php(php, repeat=1):
    """Tulis skrip ke file lalu jalankan `repeat` kali (proses PHP baru tiap kali)."""
    return (f"cat > {PHP_FILE} <<'{HEREDOC_END}'\n{php}{HEREDOC_END}\n"
            f"cd /var/www/html && i=0; while [ $i -lt {int(repeat)} ]; do "
            f"php -d display_errors=1 -d memory_limit=1024M {PHP_FILE} 2>&1; i=$((i+1)); done; "
            f"rm -f {PHP_FILE}")


def parse_marks(text):
    """Semua payload MARK+JSON di output, berurutan. Baris rusak dilewati."""
    out = []
    for line in (text or "").splitlines():
        if line.startswith(MARK):
            try:
                out.append(json.loads(line[len(MARK):]))
            except json.JSONDecodeError:
                continue
    return out


def _tail(text, n=600):
    text = (text or "").replace(MARK, "")
    return text.strip()[-n:]


# ---------------------------------------------------------------------------
# Ringkasan angka (murni)
# ---------------------------------------------------------------------------
def _med(values):
    vals = [v for v in values if v is not None]
    return round(statistics.median(vals), 3) if vals else None


def summarize_op(op, payloads, raw):
    """Gabung payload tiap run -> hasil op (guard dinilai dari output run pertama)."""
    res = {"id": op["id"], "runs": len(payloads)}
    if not payloads:
        res.update(verdict="error", detail="tak ada payload — PHP fatal sebelum selesai", tail=_tail(raw))
        return res
    errors = [p["error"] for p in payloads if p.get("error")]
    if errors:
        res.update(verdict="error", detail=errors[0][:300], output=payloads[0].get("out", "")[:300])
        return res
    out = payloads[0].get("out", "")
    res["output"] = out[:300]
    if re.search(op["expect_re"], out, re.MULTILINE) is None:
        res.update(verdict="guard_failed",
                   detail=f"output tak cocok expect_re {op['expect_re']!r} — target tak terbukti bekerja")
        return res
    cold = [p["cold"] for p in payloads if p.get("cold")]
    warm = [w for p in payloads for w in p.get("warm") or []]
    cold_ms = [c[0] for c in cold]
    res.update(verdict="measured",
               cold_ms={"median": _med(cold_ms), "min": min(cold_ms), "max": max(cold_ms)},
               cold_queries=_med([c[1] for c in cold]),
               warm_ms=_med([w[0] for w in warm]), warm_queries=_med([w[1] for w in warm]),
               warm_calls=len(warm))
    return res


def summarize_page(page, payload, raw):
    res = {"path": page["path"], "method": page.get("method", "GET")}
    if not payload:
        res.update(verdict="error", detail="tak ada payload", tail=_tail(raw))
        return res
    runs = payload.get("runs") or []
    if payload.get("error") or len(runs) < 2:
        res.update(verdict="error", detail=payload.get("error") or "run kurang")
        return res
    measured = runs[1:]
    statuses = sorted({r[2] for r in measured})
    want = page.get("expect_status", 200)
    res["statuses"] = statuses
    try:
        body = base64.b64decode(payload.get("body") or "").decode("utf-8", "replace")
    except ValueError:
        body = ""
    if statuses != [want]:
        res.update(verdict="guard_failed", detail=f"status {statuses}, diharapkan {want}", body_head=body[:300])
        return res
    if "expect_re" in page and re.search(page["expect_re"], body, re.MULTILINE) is None:
        res.update(verdict="guard_failed", detail=f"body tak cocok expect_re {page['expect_re']!r}",
                   body_head=body[:300])
        return res
    ms = [r[0] for r in measured]
    res.update(verdict="measured", warmup_ms=runs[0][0],
               ms={"median": _med(ms), "min": min(ms), "max": max(ms)},
               queries=_med([r[1] for r in measured]), runs=len(measured))
    return res


def flow_share(flow_res, threshold):
    """Isi module_ms/porsi dari op & page yang terukur. judged False bila tak bisa dinilai."""
    ops = flow_res["ops"]
    page = flow_res.get("page")
    measured_ops = [o for o in ops if o.get("verdict") == "measured"]
    flow_res["module_ms"] = round(sum(o["cold_ms"]["median"] for o in measured_ops), 3) if measured_ops else None
    q = [o["cold_queries"] for o in measured_ops if o.get("cold_queries") is not None]
    flow_res["module_queries"] = sum(q) if q else None
    judged = (page is not None and page.get("verdict") == "measured" and ops
              and len(measured_ops) == len(ops) and page["ms"]["median"])
    if not judged:
        flow_res.update(judged=False, module_share_pct=None, over_threshold=None)
        return flow_res
    share = round(100.0 * flow_res["module_ms"] / page["ms"]["median"], 2)
    qshare = (round(100.0 * flow_res["module_queries"] / page["queries"], 1)
              if flow_res["module_queries"] is not None and page.get("queries") else None)
    flow_res.update(judged=True, module_share_pct=share, module_query_share_pct=qshare,
                    over_threshold=share >= threshold)
    return flow_res


def summarize(versions, threshold):
    failures, over, judged = [], [], 0
    for ver, res in versions.items():
        for err in res.get("errors", []):
            failures.append({"version": ver, "id": "(lingkungan)", "verdict": "error", "detail": err[:300]})
        if res.get("setup") and res["setup"].get("verdict") != "ok":
            failures.append({"version": ver, "id": "(setup)", "verdict": "error",
                             "detail": res["setup"].get("detail", "")[:300]})
        for flow in res.get("flows", []):
            items = list(flow["ops"]) + ([flow["page"]] if flow.get("page") else [])
            for it in items:
                if it.get("verdict") in ("error", "guard_failed"):
                    failures.append({"version": ver, "id": it.get("id", f"{flow['id']}:page"),
                                     "verdict": it["verdict"], "detail": it.get("detail", "")[:300]})
            if flow.get("judged"):
                judged += 1
                if flow["over_threshold"]:
                    over.append({"version": ver, "flow": flow["id"], "module_share_pct": flow["module_share_pct"]})
    page_flows = [f for r in versions.values() for f in r.get("flows", []) if f.get("page") is not None]
    if over:
        lean = False
    elif judged and judged == len(page_flows):
        lean = True
    else:
        lean = None
    return {"lean": lean, "share_threshold_pct": threshold, "flows_judged": judged,
            "flows_over_threshold": over, "failures": failures}


# ---------------------------------------------------------------------------
# Eksekusi di container
# ---------------------------------------------------------------------------
def run_setup(session, php, timeout):
    body = "<?php\nrequire '/var/www/html/config/config.inc.php';\n" + php + "\n"
    try:
        cp = fl._exec(session, {}, shell_for_php(body), timeout)
    except subprocess.TimeoutExpired:
        return {"verdict": "error", "detail": f"timeout {timeout} dtk"}
    out = (cp.stdout or "") + (cp.stderr or "")
    bad = cp.returncode != 0 or re.search(r"(Fatal error|Uncaught|Parse error)", out)
    return {"verdict": "error" if bad else "ok", "rc": cp.returncode, "detail": out.strip()[-600:]}


def run_op(session, op, runs, warm, timeout):
    try:
        cp = fl._exec(session, {}, shell_for_php(op_php(op, warm), runs), timeout)
    except subprocess.TimeoutExpired:
        return {"id": op["id"], "verdict": "error", "detail": f"timeout {timeout} dtk"}
    raw = (cp.stdout or "") + (cp.stderr or "")
    return summarize_op(op, parse_marks(raw), raw)


def run_page(session, page, ps_domain, runs, timeout):
    try:
        cp = fl._exec(session, {}, shell_for_php(page_php(page, ps_domain, runs)), timeout)
    except subprocess.TimeoutExpired:
        return {"path": page["path"], "verdict": "error", "detail": f"timeout {timeout} dtk"}
    raw = (cp.stdout or "") + (cp.stderr or "")
    marks = parse_marks(raw)
    return summarize_page(page, marks[0] if marks else None, raw)


def applies(op, full_ver):
    return fp.applies(op, full_ver)


def measure_version(session, spec, full_ver, ps_domain, timeout, threshold):
    runs = spec.get("runs", DEFAULTS["runs"])
    warm = spec.get("warm", DEFAULTS["warm"])
    page_runs = spec.get("page_runs", DEFAULTS["page_runs"])
    out = {"setup": None, "flows": []}
    if spec.get("setup"):
        with fl.phase("setup", timeout):
            out["setup"] = run_setup(session, spec["setup"]["php"], timeout)
        if out["setup"]["verdict"] != "ok":
            return out
    for flow in spec["flows"]:
        ops = flow.get("ops", [])
        fres = {"id": flow["id"], "ops": [], "page": None,
                "skipped_ops": [o["id"] for o in ops if not applies(o, full_ver)]}
        for op in ops:
            if applies(op, full_ver):
                with fl.phase("op", timeout, op["id"]):
                    fres["ops"].append(run_op(session, op, runs, warm, timeout))
        if flow.get("page"):
            with fl.phase("page", timeout, flow["id"]):
                fres["page"] = run_page(session, flow["page"], ps_domain, page_runs, timeout)
        out["flows"].append(flow_share(fres, threshold))
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Probe performa module di flashlight.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--check", action="store_true", help="validasi file probe saja, tanpa Docker")
    ap.add_argument("--versions", default="1.7.8,8.1,9.1", help="Versi target dipisah koma")
    ap.add_argument("--share-threshold", type=float, default=5.0,
                    help="Porsi module (%% waktu halaman) di bawahnya flow dianggap kecil (default 5)")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py (setelan keluarga flashlight)")
    ap.add_argument("--tag-map", default="")
    ap.add_argument("--extra-tag-map", default="")
    ap.add_argument("--orchestrator", choices=["auto", "compose", "manual"], default=fl.DEFAULT_ORCHESTRATOR)
    ap.add_argument("--db-image", default=fl.DEFAULT_DB_IMAGE)
    ap.add_argument("--ps-domain", default=fl.DEFAULT_PS_DOMAIN)
    ap.add_argument("--startup-timeout", type=int, default=fl.DEFAULT_STARTUP_TIMEOUT)
    ap.add_argument("--timeout", type=int, default=600, help="Batas detik tiap operasi (default 600)")
    ap.add_argument("--allow-image-pull", action="store_true")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    fl.add_progress_args(ap)
    args = ap.parse_args(argv)

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    spec, problems = load_spec(module_dir)
    if args.check or problems:
        n_ops = sum(len(f.get("ops", [])) for f in (spec or {}).get("flows", []))
        print(json.dumps({"probes_file": str(module_dir / PROBES_FILE), "flows": len((spec or {}).get("flows", [])),
                          "ops": n_ops, "problems": problems}, ensure_ascii=False))
        return 2 if problems else 0
    if args.config:
        fl.apply_config_file(args, ap, args.config)
    fl.progress_init(args.progress_file, args.slow_after)
    if not fl.job_start(args, module_dir.name, "perf"):
        return 2

    result = {"module": module_dir.name, "probes_file": str(module_dir / PROBES_FILE),
              "docker_available": fl.docker_available(), "versions": {}}
    if result["docker_available"]:
        tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
        for full_ver in [v.strip() for v in args.versions.split(",") if v.strip()]:
            tag = fl.resolve_tag(tag_map, full_ver)
            if not tag:
                print(f"error: versi tak dikenal di tag map: {full_ver}", file=sys.stderr)
                return 2
            fl.progress_version(full_ver)
            info, err, done = fp.boot_and_run(
                module_dir, module_dir.name, full_ver, tag, orchestrator=args.orchestrator,
                db_image=args.db_image, ps_domain=args.ps_domain, startup_timeout=args.startup_timeout,
                op_timeout=args.timeout, allow_pull=args.allow_image_pull, install=True,
                work=lambda s, _p, v=full_ver: measure_version(s, spec, v, args.ps_domain, args.timeout,
                                                               args.share_threshold))
            res = {"version": full_ver, "tag": tag, "image": f"{fl.IMAGE}:{tag}", "install": info,
                   "errors": [err] if err else [], "setup": None, "flows": []}
            if done:
                res.update(done)
            result["versions"][full_ver] = res
    result["summary"] = summarize(result["versions"], args.share_threshold)
    result["pass"] = not result["summary"]["failures"]
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    brief = {"pass": result["pass"], "docker_available": result["docker_available"],
             "lean": result["summary"]["lean"],
             "flows": {v: [{"id": f["id"], "module_ms": f.get("module_ms"),
                            "page_ms": (f.get("page") or {}).get("ms", {}).get("median"),
                            "share_pct": f.get("module_share_pct")} for f in r["flows"]]
                       for v, r in result["versions"].items()},
             "failures": result["summary"]["failures"], "output": args.output}
    print(json.dumps(brief, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
