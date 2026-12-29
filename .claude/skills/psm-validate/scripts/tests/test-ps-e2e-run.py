#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test untuk ps-e2e-run.py — fungsi murni, eksekusi langkah (page tiruan),
perakitan temuan, & degrade orkestrasi — semua tanpa Playwright/Docker nyata.

Playwright & Docker di-monkeypatch / tak dipanggil; logika langkah diuji dengan
page-tiruan (duck-typed). Jalankan: uv run scripts/tests/test-ps-e2e-run.py
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

# Jaring pengaman: suite ini tak pernah menyentuh <tmp>/psm-jobs, psm-locks, psm-warm ASLI.
# Dulu tes yang lupa mengalihkan JOB_REGISTRY membocorkan ~1120 entri registry mati (dan
# --list-jobs jadi ~25 menit), dan cleanup_orphans dgn _pid_alive tiruan bisa menyapu entri job
# sungguhan. tempfile.tempdir dipasang SEBELUM modul dimuat (konstanta registry ikut), TMPDIR
# diwarisi proses anak.
import atexit as _atexit  # noqa: E402
import shutil as _shutil  # noqa: E402
_TEST_TMP = tempfile.mkdtemp(prefix="psm-unit-")
os.environ["TMPDIR"] = _TEST_TMP
tempfile.tempdir = _TEST_TMP
_atexit.register(_shutil.rmtree, _TEST_TMP, True)


# Di bawah pytest SEMUA berkas test dikoleksi dalam satu proses, dan tiap berkas memasang temp
# root-nya sendiri saat dimuat — yang terakhir dikoleksi menang. Check yang membaca
# tempfile.gettempdir()/TMPDIR saat jalan lalu melihat root berkas LAIN (lolos sendiri, gagal
# digabung). Fixture autouse ini memasang ulang root berkas ini sebelum tiap test-nya; tanpa
# pytest (python3 <berkas>) ia tak pernah dimuat.
try:
    import pytest as _pytest
except ImportError:  # dijalankan sebagai skrip, tanpa pytest
    _pytest = None
if _pytest is not None:
    @_pytest.fixture(autouse=True)
    def _suite_tmp_root():
        saved = (tempfile.tempdir, os.environ.get("TMPDIR"))
        tempfile.tempdir = _TEST_TMP
        os.environ["TMPDIR"] = _TEST_TMP
        yield
        tempfile.tempdir = saved[0]
        if saved[1] is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = saved[1]

MOD_PATH = Path(__file__).resolve().parent.parent / "ps-e2e-run.py"
spec = importlib.util.spec_from_file_location("ps_e2e_run", MOD_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


# --- page tiruan (Playwright-like) untuk menguji run_steps tanpa browser ---
class _Resp:
    def __init__(self, status):
        self.status = status


class _LocFirst:
    def __init__(self, visible, value=None):
        self._v = visible
        self._value = value

    def is_visible(self):
        return self._v

    def input_value(self):
        # Playwright asli melempar bila elemennya bukan input/textarea/select.
        if self._value is None:
            raise RuntimeError("bukan elemen input")
        return self._value


class _Loc:
    """Locator elemen: visibilitas & jumlah sebagai sumbu TERPISAH, plus `evaluate` (JS pada
    elemen) — permukaan yang dituntut `expect_absent` (filter) dan `dispatch_click`
    (evaluate), jadi keduanya teruji dengan tiruan yang sama seperti aksi browser lainnya."""
    def __init__(self, visible, n=1, log=None, sel=None, value=None):
        self.first = _LocFirst(visible, value)
        self._n = n
        self._visible = visible
        self._log = log
        self._sel = sel
        self._value = value

    def count(self):
        return self._n

    def filter(self, visible=False):
        # Locator asli: filter(visible=True) hanya menghitung yang TERLIHAT — yang
        # display:none tetap ada di count() tapi hilang di sini. Inilah yang memungkinkan
        # expect_absent membedakan "ada tapi tersembunyi" dari "benar-benar muncul".
        return _Loc(self._visible, self._n if (not visible or self._visible) else 0,
                    self._log, self._sel, self._value)

    def evaluate(self, script, arg=None):
        # JS jalan dengan elemen sebagai argumen pertama; Playwright hanya menunggu
        # "attached", bukan actionable — persis permukaan yang dipakai dispatch_click.
        if self._log is not None:
            self._log.append(("locator_evaluate", self._sel, script, arg))
        return None

    def press(self, key, **kw):
        # Permukaan `press` ber-selector: tombol keyboard dikirim ke elemen tertentu.
        if self._log is not None:
            self._log.append(("locator_press", self._sel, key))
        return None


class _TextLoc:
    """Locator teks dengan VISIBILITAS sebagai sumbu nyata, bukan turunan markup.

    Mock lama menurunkan "terlihat" dengan me-regex-strip <script>+tag — yaitu
    mengimplementasi ULANG teknik yang justru diganti, sehingga suite mustahil
    menangkap get_by_text yang tak memfilter visibilitas. Di sini halaman-tiruan
    menyatakan teks terlihat & tersembunyi secara terpisah: `count()` menghitung
    keduanya (persis get_by_text asli), `filter(visible=True)` hanya yang terlihat.
    """
    def __init__(self, vis_hits, hid_hits):
        self._vis, self._hid = vis_hits, hid_hits

    def count(self):
        return self._vis + self._hid

    def filter(self, visible=False):
        return _TextLoc(self._vis, 0 if visible else self._hid)


class _Keyboard:
    """Permukaan `page.keyboard` untuk aksi `press` tanpa selector."""
    def __init__(self, log):
        self._log = log

    def press(self, key):
        self._log.append(("keyboard_press", key))


class _FakeReq:
    def __init__(self, kind):
        self.resource_type = kind


class _FakeResp:
    """Respons dgn body MENTAH — beda kanal dari DOM (page.content())."""
    def __init__(self, url, body, status=200, kind="document"):
        self.url, self._body, self.status = url, body, status
        self.request = _FakeReq(kind)

    def text(self):
        return self._body


class FakePage:
    """Halaman-tiruan. Tiga kanal dipisah sengaja, karena browser asli memisahkannya:
    `raw_body` (yang dikirim server), `html` (DOM terserialisasi), dan teks
    terlihat/tersembunyi. Fatal yang memotong render hanya kelihatan di raw_body."""
    def __init__(self, *, status=200, html="<html><body>halaman ok</body></html>",
                 visible=True, raise_on=None, loc_count=1, url_after_click=None,
                 raw_body="<html><body>halaman ok</body></html>", visible_text="", hidden_text="",
                 input_value=None):
        self._input_value = input_value
        self._status = status
        self._html = html
        self._visible = visible
        self._raise_on = set(raise_on or ())
        self._loc_count = loc_count
        self._url_after_click = url_after_click
        self._raw_body = raw_body
        self._visible_text = visible_text
        self._hidden_text = hidden_text
        self._handlers = {}
        self.url = ""
        self.log = []

    def get_by_text(self, txt):
        self.log.append(("get_by_text", txt))
        return _TextLoc(1 if txt and txt in self._visible_text else 0,
                        1 if txt and txt in self._hidden_text else 0)

    def set_default_timeout(self, t):
        pass

    def wait_for_load_state(self, state="load", **k):
        self.log.append(("wait", state))
        if state in self._raise_on:
            raise RuntimeError(f"{state} timeout")

    def emit_response(self, url=None, kind="document"):
        """Picu listener response — meniru navigasi yang dipicu klik (bukan goto)."""
        h = self._handlers.get("response")
        if h and self._raw_body is not None:
            h(_FakeResp(url or self.url, self._raw_body, self._status, kind))

    def goto(self, url):
        self.log.append(("goto", url))
        self.url = url
        if "goto" in self._raise_on:
            raise RuntimeError("nav gagal")
        if self._raw_body is None:
            return _Resp(self._status)          # respons tanpa body terbaca
        return _FakeResp(url, self._raw_body, self._status)

    def content(self):
        return self._html

    def locator(self, sel):
        if "visible" in self._raise_on:
            raise RuntimeError("locator gagal")
        return _Loc(self._visible, self._loc_count, self.log, sel, self._input_value)

    def click(self, sel, force=False, **kw):
        # `force` dicatat di log: `click_force` harus TERBUKTI mengirim force=True, bukan
        # sekadar klik biasa yang kebetulan lulus.
        self.log.append(("click", sel, True) if force else ("click", sel))
        if "click" in self._raise_on:
            raise RuntimeError("click gagal")
        if self._url_after_click is not None:
            self.url = self._url_after_click

    def fill(self, sel, val, **kw):
        self.log.append(("fill", sel, val))
        if "fill" in self._raise_on:
            raise RuntimeError("fill gagal")

    def select_option(self, sel, label=None, value=None, index=None, **kw):
        self.log.append(("select_option", sel, label, value) if index is None
                        else ("select_option", sel, label, value, index))
        if "select" in self._raise_on:
            raise RuntimeError("select gagal")

    def hover(self, sel, **kw):
        self.log.append(("hover", sel))
        if "hover" in self._raise_on:
            raise RuntimeError("hover gagal")

    @property
    def keyboard(self):
        return _Keyboard(self.log)

    def on(self, event, handler):
        self.log.append(("on", event))
        self._handlers[event] = handler

    def screenshot(self, path=None, full_page=False):
        self.log.append(("screenshot", path))
        if "screenshot" in self._raise_on:
            raise RuntimeError("screenshot gagal")


class LatePage(FakePage):
    """Halaman yang teksnya baru TERLIHAT setelah `appear_after` pemeriksaan.

    Ini yang membedakan `wait_for_text` dari `expect_text`: yang kedua menilai seketika
    dan akan merah pada halaman yang masih menyusul. Tanpa page seperti ini, test tak
    bisa membedakan implementasi yang benar-benar menunggu dari yang cuma mengecek sekali.
    """
    def __init__(self, appear_after, text, **kw):
        super().__init__(**kw)
        self._appear_after = appear_after
        self._text = text
        self.checks = 0

    def get_by_text(self, txt):
        self.checks += 1
        hit = 1 if (txt == self._text and self.checks > self._appear_after) else 0
        return _TextLoc(hit, 0)


class LateLocatorPage(FakePage):
    """Halaman whose locator baru menunjukkan `n` elemen sesudah `appear_after` pembacaan.

    Inilah yang memisahkan `expect_absent` yang MENGAMATI sepanjang batas dari yang membaca
    sekali: membaca sekali akan hijau pada opsi yang ternyata muncul 2 detik kemudian —
    persis arah galat yang membuat assertion "tak boleh muncul" tak berguna.
    """
    def __init__(self, appear_after, n=1, **kw):
        super().__init__(**kw)
        self._appear_after = appear_after
        self._n = n
        self.checks = 0

    def locator(self, sel):
        self.checks += 1
        return _Loc(True, self._n if self.checks > self._appear_after else 0, self.log, sel)


class LateVisibleLocatorPage(FakePage):
    """Halaman yang locator-nya baru `is_visible()` sesudah `appear_after` pembacaan.

    Sumbu yang `expect_visible` butuhkan: `LateLocatorPage` mengubah JUMLAH elemen sementara
    `_Loc.first.is_visible()` tetap True, jadi balapan 'elemen ada tapi belum tergambar' —
    kegagalan 9.1.4/firefox 2026-12-09 — tak bisa diuji dengannya.
    """
    def __init__(self, appear_after, **kw):
        super().__init__(**kw)
        self._appear_after = appear_after
        self.checks = 0

    def locator(self, sel):
        self.checks += 1
        return _Loc(self.checks > self._appear_after, 1, self.log, sel)


class StatusSeqPage(FakePage):
    """Halaman yang tiap `goto` mengembalikan status berikutnya dari `seq` (lalu yang terakhir).

    Sumbu `goto.retries`: 504 gateway sesudah tulis BO berat lalu 200 — tanpa urutan status
    per-percobaan, test tak bisa membedakan runner yang mengulang dari yang tidak."""
    def __init__(self, seq, **kw):
        super().__init__(**kw)
        self._seq = list(seq)
        self.gotos = 0

    def goto(self, url):
        self._status = self._seq[min(self.gotos, len(self._seq) - 1)]
        self.gotos += 1
        return super().goto(url)


class LateValuePage(FakePage):
    """Halaman yang `.value` input-nya baru terisi sesudah `appear_after` pembacaan.

    Sumbu yang `expect_value` butuhkan: autofill alamat mengisi field sesudah round-trip
    AJAX, jadi pembacaan seketika melihat "" padahal nilainya menyusul — implementasi yang
    cuma membaca sekali akan merah palsu di sini, yang mem-poll akan hijau.
    """
    def __init__(self, appear_after, final, **kw):
        super().__init__(**kw)
        self._appear_after = appear_after
        self._final = final
        self.checks = 0

    def locator(self, sel):
        self.checks += 1
        val = self._final if self.checks > self._appear_after else ""
        return _Loc(True, 1, self.log, sel, val)


class _FakeContext:
    def __init__(self, page):
        self._page = page

    def new_page(self):
        return self._page


class _FakeBrowser:
    """Browser-tiruan untuk menguji _drive_page tanpa Playwright. raise_on_context
    mensimulasikan browser mati setelah launch (gap honest-degrade yang ditutup)."""
    def __init__(self, page, raise_on_context=False):
        self._page = page
        self._raise = raise_on_context
        self.closed = False

    def new_context(self, **k):
        if self._raise:
            raise RuntimeError("browser mati setelah launch")
        return _FakeContext(self._page)

    def close(self):
        self.closed = True


def _ctx(bo_authed=False):
    return {"fo": "http://fo", "bo": "http://bo", "mod": "m", "bo_authed": bo_authed}


def _wired(page, bo_authed=False):
    """ctx dgn kanal body mentah dipasang persis seperti _drive_page produksi.

    Penting: sink diisi HANYA lewat listener response nyata, jadi test menempuh
    seam yang sama dengan produksi — bukan menyuapi body langsung ke ctx.
    """
    doc = {}
    page.on("response", lambda r: mod._track_document(doc, r))
    return {**_ctx(bo_authed), "doc": doc}


def _by_action(results, action):
    return [r for r in results if r["action"] == action]


# ---------------------------------------------------------------------------
# Bukti per sel (cell-contract.md > Evidence record > Producers) + durasi fase (CAP-6)
# ---------------------------------------------------------------------------
_TAG = mod.fl.DEFAULT_TAG_MAP["9.1"]  # tag default 9.1 — diturunkan, bukan diketik ulang


@contextlib.contextmanager
def _infra(fl_over=None, mod_over=None):
    """Tiru seam Docker/Playwright run_one_version. Stub default membuka fase seperti
    implementasi asli, supaya sink durasi menerima nama fase yang sama dgn produksi."""
    def _ph(name, ret):
        def f(*a, **k):
            with mod.fl.phase(name):
                return ret
        return f

    fl_new = {"compose_available": lambda: True, "image_present": lambda ref: True,
              "_bring_up_compose": _ph("bring-up", ({"ps_container": "x", "mode": "compose"}, None)),
              "wait_healthy": _ph("wait-healthy", (True, "healthy")),
              "_teardown": _ph("teardown", None), "_logs": lambda c: "LOG-TAIL",
              "pull_image": _ph("pull", None),
              # CAP-7: exec snapshot/reset & health container (rutin reset bersama)
              "_exec": _exec_stub(), "_health_status": lambda c: "healthy"}
    mod_new = {"install_module": _ph("install", ({"ok": True, "no_console": False}, None)),
               "wait_http": lambda *a, **k: (True, 200, True),
               "drive_engine": _page_drive({}),
               "run_parallel_workers": _emulated_workers(),
               "HEALTH_RETRY_WINDOW": 0.2, "HEALTH_RETRY_POLL": 0.01}
    fl_new.update(fl_over or {})
    mod_new.update(mod_over or {})
    saved_fl = {n: getattr(mod.fl, n) for n in fl_new}
    saved_mod = {n: getattr(mod, n) for n in mod_new}
    try:
        for n, v in fl_new.items():
            setattr(mod.fl, n, v)
        for n, v in mod_new.items():
            setattr(mod, n, v)
        yield
    finally:
        for n, v in saved_fl.items():
            setattr(mod.fl, n, v)
        for n, v in saved_mod.items():
            setattr(mod, n, v)


def _page_drive(pages, launch_error=None):
    """drive_engine tiruan yang menempuh _drive_page + run_steps ASLI di atas FakePage per
    engine (indeks langkah lahir di run_steps, bukan disuapi). `launch_error` = {engine: msg}."""
    launch_error = launch_error or {}

    def drive(engine, scenarios, ctx, headed=False):
        if engine in launch_error:
            return {"browser": engine, "scenarios": [], "launch_error": launch_error[engine],
                    "bo_authed": False}
        page = pages.get(engine) or FakePage()
        out, authed = mod._drive_page(_FakeBrowser(page), engine, scenarios, ctx)
        return {"browser": engine, "scenarios": out, "launch_error": None, "bo_authed": authed}
    return drive


def _rov(browsers, scenarios=None, requested=None, **kw):
    args = dict(orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                admin_path="admin-dev", admin_email="a", admin_password="b",
                startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
    args.update(kw)
    return mod.run_one_version(Path("/tmp"), "m", "9.1", _TAG, browsers,
                               scenarios or [mod.universal_smoke()],
                               requested_browsers=requested if requested is not None else list(browsers),
                               **args)


def _utc_us(ts):
    try:
        d = datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None
    return d if d.utcoffset() == timedelta(0) and re.search(r"\.\d{6}\+00:00$", ts) else None


# ---------------------------------------------------------------------------
# Seam CAP-7 (browser paralel): worker diemulasikan in-process, exec container di-stub
# ---------------------------------------------------------------------------
def _emulated_workers(crash=(), spawned=None):
    """run_parallel_workers tiruan: tiap engine di-drive IN-PROCESS lewat mod.drive_engine (stub
    _infra) dgn ScenarioSpans, hasilnya dibentuk seperti file hasil worker. `browser:<engine>`
    dibuka di sini (meniru catat-ulang durasi worker). `crash` = engine tanpa hasil (rc 1)."""
    def run(full_ver, engines, scenarios, ctx, *, ver_shot_dir=None, headed=False):
        out = {}
        for e in engines:
            if spawned is not None:
                spawned.append(e)
            if e in crash:
                out[e] = {"result": None, "rc": 1, "spawn_error": None}
                continue
            hook = mod.ScenarioSpans()
            c = dict(ctx, scenario_hook=hook,
                     screenshot_dir=str(Path(ver_shot_dir) / e) if ver_shot_dir else None)
            started = mod.utc_now()
            with mod.fl.phase(f"browser:{e}"):
                eng = mod.drive_engine(e, scenarios, c, headed=headed)
            out[e] = {"result": {"engine": e, "started_at": started, "finished_at": mod.utc_now(),
                                 "result": eng, "scenario_spans": hook.spans, "timings": []},
                      "rc": 0, "spawn_error": None}
        return out
    return run


def _exec_stub(fail=(), calls=None):
    """fl._exec tiruan utk skrip snapshot/reset: cetak sentinel skrip itu, kecuali sub-fase di
    `fail` (rc 1). `fail` = set nama sub-fase, atau dict {sub-fase: panggilan ke-n yang gagal}."""
    seen = {}

    def f(session, env, inner, timeout):
        m = re.search(r"echo (PSM_[A-Z_]+_OK)", inner)
        sub = m.group(1)[4:-3].lower().replace("_", "-") if m else "?"
        seen[sub] = seen.get(sub, 0) + 1
        if calls is not None:
            calls.append((sub, dict(env), inner))
        bad = (sub in fail) if not isinstance(fail, dict) else fail.get(sub) == seen[sub]
        if bad:
            return subprocess.CompletedProcess(["sh"], 1, "", f"{sub} meledak\n")
        return subprocess.CompletedProcess(["sh"], 0, f"{m.group(1) if m else ''}\n", "")
    return f


_FO_X = {"name": "x", "source": "x.json",
         "steps": [{"action": "goto", "area": "fo", "path": "/x"},
                   {"action": "expect_visible", "selector": "#x"},
                   {"action": "expect_text", "text": "x-{browser}"}]}
_BO_CFG = {"name": "cfg", "source": "cfg.json",
           "steps": [{"action": "goto", "area": "bo", "path": "/cfg"},
                     {"action": "expect_visible", "selector": "#cfg"}]}


def _scripted_drive(script, calls=None):
    """drive_engine tiruan berskrip per (engine, pass): pass = 'seq' bila ctx membawa
    browser_token (pass konfirmasi), else 'first'. script[(engine, pass)] = {"bo": bool,
    "fail": {(skenario, step)}, "launch": str}. Hasil per langkah meniru run_steps: langkah BO
    selain goto/expect_no_fatal tak konklusif tanpa login. Hook skenario dipakai (span)."""
    def drive(engine, scenarios, ctx, headed=False):
        kind = "seq" if ctx.get("browser_token") else "first"
        plan = script.get((engine, kind), {})
        if calls is not None:
            calls.append({"engine": engine, "kind": kind, "token": ctx.get("browser_token"),
                          "sdir": ctx.get("screenshot_dir"),
                          "text": mod.substitute("{browser}", dict(ctx, engine=engine))})
        if plan.get("launch"):
            return {"browser": engine, "scenarios": [], "launch_error": plan["launch"],
                    "bo_authed": False}
        authed = bool(plan.get("bo", True))
        hook = ctx.get("scenario_hook")
        out = []
        for k, sc in enumerate(scenarios):
            results, area = [], "fo"
            with (hook(k, sc) if hook else contextlib.nullcontext()):
                for idx, st in enumerate(sc["steps"]):
                    a = st["action"]
                    area = st.get("area", area) if a == "goto" else area
                    concl = area != "bo" or authed or a in mod.SESSION_INDEPENDENT_ACTIONS
                    # langkah BO ber-auth tanpa login = halaman login: gagal & tak konklusif
                    okk = concl and (sc["name"], idx) not in plan.get("fail", set())
                    results.append({"action": a, "ok": okk, "conclusive": concl,
                                    "message": "m", "location": "l", "step": idx})
            out.append({"name": sc["name"], "source": sc["source"], "results": results,
                        "console_errors": [], "screenshots": [f"{engine}-{kind}-{sc['name']}.png"]})
        return {"browser": engine, "scenarios": out, "launch_error": None, "bo_authed": authed}
    return drive


def _keys(items):
    return {(i["scenario"], i["step"], i["action"]) for i in items or []}


def _cap7(script, *, scen=None, fail=(), health="healthy", crash=(), seq=False, calls=None,
          execs=None, shots=None):
    """Satu versi 2 engine lewat run_one_version asli dgn seam CAP-7 di-stub. Return (res, err)."""
    err = io.StringIO()
    with _infra(fl_over={"_exec": _exec_stub(fail, execs), "_health_status": lambda c: health},
                mod_over={"drive_engine": _scripted_drive(script, calls),
                          "run_parallel_workers": _emulated_workers(crash)}), \
            contextlib.redirect_stderr(err):
        r = _rov(["chromium", "firefox"], scen or [mod.universal_smoke(), _FO_X, _BO_CFG],
                 sequential_browsers=seq, screenshot_dir=shots)
    return r, err.getvalue()


def _phase_set(cell):
    return set(cell.get("phase_durations") or {})


def test_cells_and_timing():
    ok = True
    print("\n[bukti per sel + durasi fase]")
    authored = {"name": "cfg", "source": "cfg.json",
                "steps": [{"action": "goto", "area": "fo", "path": "/"},
                          {"action": "expect_visible", "selector": "#x"}]}
    fatal = "<html><body>Fatal error: boom</body></html>"
    pages = {"chromium": FakePage(raw_body=fatal, visible=False), "firefox": FakePage()}

    # --- sukses: dua engine (mode paralel lewat seam worker tiruan), temuan hanya di chromium:
    #     chromium & firefox (men-drive skenario bertemuan) dapat rerun-seq; temuan terulang ---
    with _infra(mod_over={"drive_engine": _page_drive(pages)}):
        r = _rov(["chromium", "firefox"], [mod.universal_smoke(), authored],
                 scenario_notes=["cfg.json: catatan"])
    cells = r.get("cells", {})
    ok &= check("sukses: cells untuk tiap engine yang di-drive", list(cells) == ["chromium", "firefox"])
    ok &= check("field level-versi: run_id/boot_id = fl.RUN_ID, boot cold, image_tag = tag, "
                "browser_mode parallel (2 engine tanpa --sequential-browsers)",
                r["run_id"] == mod.fl.RUN_ID and r["boot_id"] == mod.fl.RUN_ID and r["boot"] == "cold"
                and r["image_tag"] == _TAG and r["tag"] == _TAG and r["browser_mode"] == "parallel")
    ok &= check("field level-versi: boot_log null tanpa kegagalan boot, scenario_notes disalin ke versi, "
                "errors/install ada",
                r["boot_log"] is None and r["scenario_notes"] == ["cfg.json: catatan"]
                and r["errors"] == [] and r["install"]["ok"] is True)
    ch, ff = cells.get("chromium", {}), cells.get("firefox", {})
    ts = [_utc_us(c.get(k)) for c in (ch, ff) for k in ("started_at", "finished_at")]
    ok &= check("timestamp sel = UTC ISO-8601 bermikrodetik (+00:00)", all(ts))
    ok &= check("timestamp sel = start/end engine-nya (start <= end tiap sel)",
                all(ts) and ts[0] <= ts[1] and ts[2] <= ts[3])
    ok &= check("scenario_set full + scenarios_run = nama spec (smoke termasuk)",
                all(c["scenario_set"] == "full" and c["scenarios_run"] == ["psm-universal-smoke", "cfg"]
                    for c in (ch, ff)))
    got = {(f["scenario"], f["step"], f["action"]) for f in ch.get("findings") or []}
    ok &= check("temuan chromium membawa action + step (indeks 0-based di steps spec-nya)",
                got == {("psm-universal-smoke", 1, "expect_no_fatal"),
                        ("psm-universal-smoke", 2, "expect_visible"),
                        ("psm-universal-smoke", 4, "expect_no_fatal"),
                        ("psm-universal-smoke", 6, "expect_no_fatal"),
                        ("cfg", 1, "expect_visible")})
    ok &= check("temuan per engine: firefox bersih, semua temuan chromium ber-browser chromium",
                ff["findings"] == [] and all(f["browser"] == "chromium" for f in ch["findings"]))
    ok &= check("daftar temuan lama versi = gabungan temuan sel (run langsung tak berubah)",
                r["findings"] == ch["findings"] + ff["findings"] and r["pass"] is False)
    ok &= check("authored_assertions per sel (1 expect_* authored konklusif tiap engine)",
                ch["authored_assertions"] == 1 and ff["authored_assertions"] == 1)
    ok &= check("bo_authed/launch_error/browser_notes per sel; scenario_spans pass lockstep, "
                "parallel_only [] (temuan terulang)",
                ch["bo_authed"] is False and ch["launch_error"] is None and ch["browser_notes"] == []
                and all(set(c["scenario_spans"]) == {"psm-universal-smoke", "cfg"}
                        and c["parallel_only"] == [] for c in (ch, ff)))
    ok &= check("console_errors int & screenshots list per sel",
                isinstance(ch["console_errors"], int) and isinstance(ff["screenshots"], list))
    ok &= check("partisi durasi: browser:<engine> + rerun-seq:<engine> hanya di phase_durations sel-nya",
                set(ch["phase_durations"]) == {"browser:chromium", "rerun-seq:chromium"}
                and set(ff["phase_durations"]) == {"browser:firefox", "rerun-seq:firefox"})
    ok &= check("partisi durasi: boot_phases = fase container (snapshot + 2 reset), tanpa browser:*",
                set(r["boot_phases"]) == {"bring-up", "wait-healthy", "install", "wait-http",
                                          "warmup-bo", "snapshot-db", "reset-db", "reset-files",
                                          "reset-opcache", "wait-http#2", "warmup-bo#2",
                                          "reset-db#2", "reset-files#2", "reset-opcache#2",
                                          "wait-http#3", "warmup-bo#3", "teardown"}
                and all(set(v) == {"seconds", "outcome"} for v in r["boot_phases"].values()))
    ok &= check("State per sel: chromium fail, firefox pass",
                mod.cell_state(r, "chromium")["state"] == "fail"
                and mod.cell_state(r, "firefox")["state"] == "pass")
    ok &= check("exit code: satu sel fail -> 3", mod.exit_code({"versions": {"9.1": r}}) == 3)
    ok &= check("sink durasi dinonaktifkan sesudah run_one_version", mod.fl._TIMING["sink"] is None)

    # --- launch error satu engine ---
    with _infra(mod_over={"drive_engine": _page_drive({}, {"firefox": "binary hilang"})}):
        rl = _rov(["chromium", "firefox"])
    lf, lc = rl["cells"]["firefox"], rl["cells"]["chromium"]
    ok &= check("launch error: sel tetap ada, launch_error + timestamp engine terisi",
                lf["launch_error"] == "binary hilang" and _utc_us(lf["started_at"])
                and _utc_us(lf["finished_at"]) and lf["findings"] == [])
    ok &= check("launch error: scenarios_run kosong (engine tak men-drive apa pun)",
                lf["scenarios_run"] == [] and lc["scenarios_run"] != [])
    ok &= check("launch error: catatan hanya di sel engine itu",
                any("firefox" in n for n in lf["browser_notes"]) and lc["browser_notes"] == [])
    ok &= check("launch error: State firefox inconclusive/launch-error, chromium pass -> exit 1",
                mod.cell_state(rl, "firefox") == {"state": "inconclusive", "conclusive": False,
                                                  "reason": "launch-error"}
                and mod.cell_state(rl, "chromium")["state"] == "pass"
                and mod.exit_code({"versions": {"9.1": rl}}) == 1)

    # --- install gagal: sel tetap dipancarkan, timestamp null ---
    def _bad_install(*a, **k):
        with mod.fl.phase("install"):
            return {"ok": False}, None
    with _infra(mod_over={"install_module": _bad_install}):
        ri = _rov(["chromium", "firefox"])
    ok &= check("install gagal: cells untuk tiap engine, started_at/finished_at null",
                list(ri["cells"]) == ["chromium", "firefox"]
                and all(c["started_at"] is None and c["finished_at"] is None
                        and c["phase_durations"] == {} and c["findings"] is None
                        for c in ri["cells"].values()))
    ok &= check("install gagal: boot_phases memuat install & teardown, State reason install, exit 1",
                {"install", "teardown"} <= set(ri["boot_phases"])
                and mod.cell_state(ri, "chromium")["reason"] == "install"
                and mod.exit_code({"versions": {"9.1": ri}}) == 1)

    # --- boot gagal (wait-healthy): install null, boot_log terisi ---
    def _unhealthy(*a, **k):
        with mod.fl.phase("wait-healthy"):
            return False, "unhealthy"
    with _infra(fl_over={"wait_healthy": _unhealthy}):
        rb = _rov(["chromium"])
    ok &= check("boot gagal: sel ada (timestamp null), install null, boot_log = tail log, reason errors",
                rb["cells"]["chromium"]["started_at"] is None and rb["install"] is None
                and rb["boot_log"] == "LOG-TAIL"
                and mod.cell_state(rb, "chromium")["reason"] == "errors")

    # --- probe drop: catatan firefox tak mendarat di sel mana pun ---
    with _infra():
        rp = _rov(["chromium"], requested=["chromium", "firefox"])
    ok &= check("probe drop: hanya sel chromium; catatan drop di daftar lama, tidak di sel chromium",
                list(rp["cells"]) == ["chromium"] and rp["cells"]["chromium"]["browser_notes"] == []
                and any("firefox" in n for n in rp["browser_notes"]))

    # --- tak ada engine: cells {}, boot_phases {}, boot_id tetap diset ---
    r0 = _rov([])
    ok &= check("tanpa engine: cells {}, boot_phases {}, boot_id diset, boot_wall_clock angka",
                r0["cells"] == {} and r0["boot_phases"] == {} and r0["boot_id"] == mod.fl.RUN_ID
                and isinstance(r0["boot_wall_clock"], float))
    ok &= check("versi tanpa sel -> exit 1", mod.exit_code({"versions": {"9.1": r0}}) == 1)

    # --- #n: pull image PS + DB, retry port (bring-up#2/teardown#2), browser kedua ---
    bring = {"n": 0}

    def _bring(*a, **k):
        with mod.fl.phase("bring-up"):
            bring["n"] += 1
            if bring["n"] == 1:
                return None, "Bind for 0.0.0.0:8000 failed: port is already allocated"
            return {"ps_container": "x", "mode": "compose"}, None

    def _slow_teardown(*a, **k):
        with mod.fl.phase("teardown"):
            time.sleep(0.2)

    base_drive = _page_drive({})

    def _two_pass(engine, scenarios, ctx, headed=False):
        if engine == "chromium":  # pass browser kedua (mis. fallback login BO, CAP-7)
            with mod.fl.phase("browser:chromium"):
                pass
        return base_drive(engine, scenarios, ctx, headed)

    with _infra(fl_over={"image_present": lambda ref: False, "_bring_up_compose": _bring,
                         "_teardown": _slow_teardown},
                mod_over={"drive_engine": _two_pass}):
        rt = _rov(["chromium", "firefox"], allow_pull=True)
    bp = rt["boot_phases"]
    ok &= check("#n di boot_phases: pull/pull#2, bring-up/bring-up#2, teardown/teardown#2",
                {"pull", "pull#2", "bring-up", "bring-up#2", "teardown", "teardown#2"} <= set(bp)
                and not any(k.startswith("browser:") for k in bp))
    ok &= check("#n di phase_durations: browser:chromium + browser:chromium#2 hanya di sel chromium",
                set(rt["cells"]["chromium"]["phase_durations"]) == {"browser:chromium", "browser:chromium#2"}
                and set(rt["cells"]["firefox"]["phase_durations"]) == {"browser:firefox"})
    ok &= check("outcome fase = status END ('ok')", bp["teardown#2"]["outcome"] == "ok")
    phase_sum = (sum(v["seconds"] for v in bp.values())
                 + sum(v["seconds"] for v in rt["cells"]["firefox"]["phase_durations"].values())
                 + rt["cells"]["chromium"]["phase_durations"]["browser:chromium#2"]["seconds"])
    ok &= check("boot_wall_clock diukur SESUDAH _teardown kembali (>= jumlah fase berurutan, "
                "teardown 2x0.2s termasuk)",
                rt["boot_wall_clock"] >= 0.4 and rt["boot_wall_clock"] + 0.002 >= phase_sum)
    return ok


def _write_cells(versions_states):
    """Hasil run_one_version tiruan: {ver: {engine: 'pass'|'fail'|'launch'}}."""
    out = {}
    for ver, states in versions_states.items():
        cells = {}
        for e, st in states.items():
            cells[e] = {"findings": [{"id": "x"}] if st == "fail" else [],
                        "launch_error": "boom" if st == "launch" else None,
                        "phase_durations": {f"browser:{e}": {"seconds": 0.1, "outcome": "ok"}}}
        out[ver] = {"errors": [], "install": {"ok": True}, "cells": cells, "pass": False}
    return out


def _main(argv, plan=None, playwright=True, docker=True, usable=True, specs=None):
    """Jalankan mod.main() dgn argv; return (rc, output dict | None, requested engines seen).

    `specs` (CAP-4) = {nama file: JSON} yang ditulis ke tests/e2e MENGGANTIKAN `broken.json`
    default; bila diberikan, teks stderr main() disimpan di seen["stderr"]. fake_rov merekam
    nama skenario yang diterimanya (seen["names"]) dan keyword `scenario_set`-nya."""
    seen = {}

    def fake_rov(module_dir, mod_name, full_ver, tag, browsers, scenarios, *,
                 requested_browsers=None, scenario_notes=(), **kw):
        seen.setdefault("browsers", list(browsers))
        seen["requested"] = list(requested_browsers)
        seen["notes"] = list(scenario_notes)
        seen["names"] = [s["name"] for s in scenarios]
        seen["scenario_set"] = kw.get("scenario_set")
        return (plan or {}).get(full_ver) or {"errors": [], "install": None, "cells": {},
                                               "pass": False}

    saved = (mod.playwright_available, mod.fl.docker_available, mod.browser_available,
             mod.run_one_version, mod.fl.job_start)
    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td) / "m"
        (mdir / "tests" / "e2e").mkdir(parents=True)
        if specs is None:
            (mdir / "tests" / "e2e" / "broken.json").write_text("{bukan json")
        else:
            for fname, body in specs.items():
                (mdir / "tests" / "e2e" / fname).write_text(json.dumps(body), encoding="utf-8")
        out = Path(td) / "out.json"
        cfg = Path(td) / "cfg.json"
        cfg.write_text(json.dumps({"psm_e2e_browsers": "firefox"}))
        full = [str(MOD_PATH), str(mdir), "-o", str(out)] + [a.replace("{cfg}", str(cfg)) for a in argv]
        try:
            mod.playwright_available = lambda: playwright
            mod.fl.docker_available = lambda: docker
            mod.browser_available = lambda e, headed=False: usable
            if plan is not None:
                mod.run_one_version = fake_rov
            mod.fl.job_start = lambda *a, **k: True
            err_buf = io.StringIO()
            with mock.patch.object(sys, "argv", full), contextlib.redirect_stderr(err_buf):
                rc = mod.main()
            if specs is not None:
                seen["stderr"] = err_buf.getvalue()
        finally:
            (mod.playwright_available, mod.fl.docker_available, mod.browser_available,
             mod.run_one_version, mod.fl.job_start) = saved
        data = json.loads(out.read_text()) if out.exists() else None
    return rc, data, seen


def test_main_engines_and_exit():
    ok = True
    print("\n[--engines + exit code]")
    two = ["--versions", "8.1,9.1"]
    rc, _, _ = _main(two, plan=_write_cells({"8.1": {"chromium": "pass", "firefox": "pass"},
                                              "9.1": {"chromium": "pass", "firefox": "pass"}}))
    ok &= check("exit 0: tiap sel yang dipancarkan pass", rc == 0)
    rc, _, _ = _main(two, plan=_write_cells({"8.1": {"chromium": "pass", "firefox": "launch"},
                                              "9.1": {"chromium": "fail", "firefox": "pass"}}))
    ok &= check("exit 3: ada sel fail (apa pun state sel lain)", rc == 3)
    rc, _, _ = _main(two, plan=_write_cells({"8.1": {"chromium": "pass", "firefox": "launch"},
                                              "9.1": {"chromium": "pass", "firefox": "pass"}}))
    ok &= check("exit 1: sel inconclusive tanpa fail", rc == 1)
    rc, _, _ = _main(two, plan=_write_cells({"8.1": {"chromium": "pass"}, "9.1": {}}))
    ok &= check("exit 1: versi tanpa sel yang di-drive", rc == 1)
    rc, data, _ = _main(["--versions", "9.1"], usable=False)
    ok &= check("exit 1: run_one_version asli tanpa engine terpasang (cells {})",
                rc == 1 and data["versions"]["9.1"]["cells"] == {})
    rc, data, _ = _main(["--versions", "9.1"], playwright=False)
    ok &= check("exit 0: Playwright absen -> skipped", rc == 0 and data["status"] == "skipped")
    rc, data, _ = _main(["--versions", "9.1"], docker=False)
    ok &= check("exit 0: Docker absen -> skipped", rc == 0 and data["status"] == "skipped")

    ok_plan = _write_cells({"9.1": {"chromium": "pass"}})
    rc, data, seen = _main(["--versions", "9.1", "--config", "{cfg}"], plan=ok_plan)
    ok &= check("tanpa --engines: psm_e2e_browsers dari --config dipakai",
                seen.get("requested") == ["firefox"] and data["browsers"] == ["firefox"])
    rc, data, seen = _main(["--versions", "9.1", "--config", "{cfg}", "--browsers", "webkit",
                            "--engines", "Chromium,chromium"], plan=ok_plan)
    ok &= check("--engines menang atas --browsers & --config (dinormalisasi)",
                rc == 0 and seen.get("requested") == ["chromium"] and seen.get("browsers") == ["chromium"])
    ok &= check("scenario_notes run diteruskan ke tiap versi (dan tetap ada di level run)",
                len(seen.get("notes") or []) == 1 and "broken.json" in seen["notes"][0]
                and data["scenario_notes"] == seen["notes"])
    for label, argv in (("--engines safari", ["--engines", "safari"]),
                        ("--engines kosong", ["--engines", ""]),
                        ("--browsers typo", ["--browsers", "chromium,firefx"]),
                        ("--engines tak sah walau --browsers sah",
                         ["--browsers", "chromium", "--engines", "ie"])):
        rc, data, seen = _main(["--versions", "9.1"] + argv, plan=ok_plan)
        ok &= check(f"exit 2: {label} (tak ada versi dijalankan)", rc == 2 and not seen and data is None)
    return ok


def test_sequential_browsers():
    """I/O 'Sequential child': --sequential-browsers + chromium fail -> firefox not-run, tak
    pernah di-drive, anak exit 3. Tanpa flag (run langsung) semua engine tetap jalan."""
    ok = True
    print("\n[--sequential-browsers: fail-fast antar-engine]")
    fatal = "<html><body>Fatal error: boom</body></html>"

    def tracked(pages):
        base = _page_drive(pages)
        seen = []

        def drive(engine, scenarios, ctx, headed=False):
            seen.append(engine)
            return base(engine, scenarios, ctx, headed)
        return drive, seen

    drive, seen = tracked({"chromium": FakePage(raw_body=fatal)})
    with _infra(mod_over={"drive_engine": drive}):
        r = _rov(["chromium", "firefox"], sequential_browsers=True)
    ff, ch = r["cells"]["firefox"], r["cells"]["chromium"]
    ok &= check("sekuensial: chromium fail -> firefox TAK pernah di-drive", seen == ["chromium"])
    ok &= check("sekuensial: sel firefox state not-run, conclusive false, reason fail-fast after 9.1:chromium",
                (ff.get("state"), ff.get("conclusive"), ff.get("reason"))
                == ("not-run", False, "fail-fast after 9.1:chromium"))
    ok &= check("sekuensial: semua kunci _new_cell sel not-run null (scenario_set/browser_notes/"
                "phase_durations termasuk)",
                set(mod._new_cell()) <= set(ff) and all(ff[k] is None for k in mod._new_cell()))
    ok &= check("sekuensial: sel chromium tetap punya browser:chromium & state fail",
                set(ch["phase_durations"]) == {"browser:chromium"}
                and mod.cell_state(r, "chromium")["state"] == "fail")
    ok &= check("sekuensial: cell_state mempertahankan not-run; exit anak 3",
                mod.cell_state(r, "firefox")["state"] == "not-run"
                and mod.exit_code({"versions": {"9.1": r}}) == 3)
    ok &= check("sekuensial: fallback tak menyentuh browser_notes/errors",
                r["browser_notes"] == [] and r["errors"] == [])

    drive, seen = tracked({})
    with _infra(mod_over={"drive_engine": drive}):
        rp = _rov(["chromium", "firefox"], sequential_browsers=True)
    ok &= check("sekuensial: chromium pass -> firefox tetap di-drive (keduanya pass)",
                seen == ["chromium", "firefox"]
                and all(mod.cell_state(rp, e)["state"] == "pass" for e in ("chromium", "firefox")))
    # Tanpa flag (run langsung) = mode PARALEL: tak ada pass pertama in-process, worker tiap
    # engine ditelurkan lewat seam; engine lain tetap jalan (tak ada fail-fast antar-engine).
    inproc = []
    base_drive = _page_drive({"chromium": FakePage(raw_body=fatal)})

    def drive(engine, scenarios, ctx, headed=False):
        inproc.append((engine, ctx.get("browser_token")))
        return base_drive(engine, scenarios, ctx, headed)
    spawned = []
    emulated = _emulated_workers(spawned=spawned)

    def workers(*a, **k):
        saved_drive, mod.drive_engine = mod.drive_engine, base_drive  # "proses worker"
        try:
            return emulated(*a, **k)
        finally:
            mod.drive_engine = saved_drive
    with _infra(mod_over={"drive_engine": drive, "run_parallel_workers": workers}):
        rd = _rov(["chromium", "firefox"])
    ok &= check("tanpa --sequential-browsers (run langsung): mode paralel — worker tiap engine "
                "ditelurkan, tanpa drive pass pertama in-process, engine lain tetap jalan",
                spawned == ["chromium", "firefox"] and rd["browser_mode"] == "parallel"
                and not [e for e, tok in inproc if not tok]
                and inproc == [("chromium", "chromium-seq"), ("firefox", "firefox-seq")]
                and rd["cells"]["firefox"].get("state") != "not-run"
                and mod.cell_state(rd, "chromium")["state"] == "fail")

    # main: fallback dicatat SEKALI di stderr bila > 1 engine; tidak bila 1 engine.
    def run_main(extra, engines):
        plan = _write_cells({"9.1": {e: "pass" for e in engines}})
        err = io.StringIO()
        saved = (mod.playwright_available, mod.fl.docker_available, mod.browser_available,
                 mod.run_one_version, mod.fl.job_start)
        seen_kw = {}

        def fake_rov(*a, **kw):
            seen_kw.update(kw)
            return plan["9.1"]
        with tempfile.TemporaryDirectory() as td:
            mdir = Path(td) / "m"
            mdir.mkdir()
            argv = [str(MOD_PATH), str(mdir), "--versions", "9.1", "--engines", ",".join(engines),
                    "-o", str(Path(td) / "o.json"), *extra]
            try:
                mod.playwright_available = lambda: True
                mod.fl.docker_available = lambda: True
                mod.browser_available = lambda e, headed=False: True
                mod.run_one_version = fake_rov
                mod.fl.job_start = lambda *a, **k: True
                with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(err):
                    rc = mod.main()
            finally:
                (mod.playwright_available, mod.fl.docker_available, mod.browser_available,
                 mod.run_one_version, mod.fl.job_start) = saved
        return rc, err.getvalue(), seen_kw
    rc, err, kw = run_main(["--sequential-browsers"], ["chromium", "firefox"])
    ok &= check("main --sequential-browsers (2 engine): fallback dicatat sekali di stderr, "
                "diteruskan ke run_one_version",
                rc == 0 and err.count("mode browser sekuensial") == 1
                and kw.get("sequential_browsers") is True and kw.get("slot_cost") == 1)
    rc, err, kw = run_main(["--sequential-browsers"], ["chromium"])
    ok &= check("main --sequential-browsers (1 engine): tanpa catatan fallback",
                rc == 0 and "mode browser sekuensial" not in err)
    rc, err, kw = run_main([], ["chromium", "firefox"])
    ok &= check("main tanpa flag: sequential_browsers False, tanpa catatan, --slot-cost absen "
                "-> 2 (engine paralel)",
                kw.get("sequential_browsers") is False and "mode browser sekuensial" not in err
                and kw.get("slot_cost") == 2)
    rc, err, kw = run_main(["--sequential-browsers"], ["chromium", "firefox"])
    ok &= check("catatan sekuensial tanpa 'admisi interim cost 1'", "interim" not in err)
    rc, err, kw = run_main(["--slot-cost", "3"], ["chromium", "firefox"])
    ok &= check("--slot-cost eksplisit dicap apa adanya", kw.get("slot_cost") == 3)
    return ok


def test_child_flags():
    """--run-id (bentuk, RUN_ID sebelum log/registry/label), --slot-cost, --progress-append."""
    ok = True
    print("\n[flag anak: --run-id / --slot-cost / --progress-append]")
    for label, argv in (("--run-id XYZ", ["--run-id", "XYZ"]),
                        ("--run-id huruf besar", ["--run-id", "0123456789AB"]),
                        ("--run-id 11 karakter", ["--run-id", "0123456789a"]),
                        ("--run-id newline", ["--run-id", "0123456789ab\n"]),
                        ("--slot-cost 0", ["--slot-cost", "0"]),
                        ("--slot-cost x", ["--slot-cost", "x"])):
        rc, data, seen = _main(["--versions", "9.1"] + argv,
                               plan=_write_cells({"9.1": {"chromium": "pass"}}))
        ok &= check(f"exit 2: {label} (tak ada versi dijalankan)",
                    rc == 2 and not seen and data is None)

    fl = mod.fl
    saved = (fl.RUN_ID, fl.JOB_REGISTRY, dict(fl._JOB), dict(fl._PROGRESS),
             mod.playwright_available, fl.docker_available, mod.browser_available,
             mod.run_one_version)
    rid = "0123456789ab"
    captured = {}

    def fake_rov(*a, **kw):
        captured["label_run"] = fl.owner_labels()[fl.LABEL_RUN]
        captured["slot_cost"] = kw.get("slot_cost")
        fl.progress("START", "probe")
        return _write_cells({"9.1": {"chromium": "pass"}})["9.1"]
    try:
        with tempfile.TemporaryDirectory() as td:
            fl.JOB_REGISTRY = Path(td) / "reg"
            mdir = Path(td) / "mymod"
            mdir.mkdir()
            log = Path(td) / "mymod-e2e-9.1.progress.log"
            for append in (True, False):
                log.write_text("2026-11-26T10:00:00 job=j pid=1 run=x v=9.1 START wait-slots\n",
                               encoding="utf-8")
                argv = [str(MOD_PATH), str(mdir), "--versions", "9.1", "--engines", "chromium",
                        "--run-id", rid, "--job-id", "mymod-e2e-1200-abcd",
                        "--progress-file", str(log), "-o", str(Path(td) / "o.json")]
                if append:
                    argv.append("--progress-append")
                mod.playwright_available = lambda: True
                fl.docker_available = lambda: True
                mod.browser_available = lambda e, headed=False: True
                mod.run_one_version = fake_rov
                with mock.patch.object(sys, "argv", argv), \
                        contextlib.redirect_stderr(io.StringIO()):
                    rc = mod.main()
                lines = log.read_text(encoding="utf-8").splitlines()
                if append:
                    entry = fl.JOB_REGISTRY / "mymod-e2e-1200-abcd" / f"{fl.OWNER_PID}.json"
                    reg = json.loads(entry.read_text()) if entry.is_file() else {}
                    out = json.loads((Path(td) / "o.json").read_text())
                    ok &= check("--run-id: dipasang sbg RUN_ID -> label psm.run",
                                rc == 0 and captured.get("label_run") == rid and fl.RUN_ID == rid)
                    ok &= check("--run-id: masuk entri registry job & baris log kemajuan",
                                reg.get("run") == rid and f" run={rid} " in lines[-1])
                    ok &= check("--slot-cost absen -> 1 diteruskan ke boot",
                                captured.get("slot_cost") == 1)
                    ok &= check("--progress-append: baris wait-slots pemanggil dipertahankan",
                                "START wait-slots" in lines[0] and "START probe" in lines[-1])
                    ok &= check("output tetap dipancarkan (versi 9.1)", "9.1" in out["versions"])
                    fl._job_unregister()
                else:
                    ok &= check("tanpa --progress-append: log dikosongkan (perilaku lama)",
                                len(lines) == 1 and "START probe" in lines[0])
    finally:
        (fl.RUN_ID, fl.JOB_REGISTRY) = saved[0], saved[1]
        fl._JOB.clear()
        fl._JOB.update(saved[2])
        fl._PROGRESS.clear()
        fl._PROGRESS.update(saved[3])
        (mod.playwright_available, fl.docker_available, mod.browser_available,
         mod.run_one_version) = saved[4:]
        import signal as _sig
        _sig.signal(_sig.SIGTERM, _sig.SIG_DFL)
    return ok


def test_slot_labels():
    """I/O 'Labels' (CAP-3) + 'Direct run label' (CAP-7): boot ps-e2e-run --slot-cost 2 (compose /
    manual) = jumlah psm.slots 2; tanpa --slot-cost: 2 engine terprobe (paralel) = 2, satu engine
    = 1, --sequential-browsers = 1. Label dibaca dari teks compose ter-render & argv `docker run`."""
    ok = True
    print("\n[label psm.slots ps-e2e-run]")
    fl = mod.fl

    def boot(orch, extra, engines="chromium"):
        compose, runs = [], []

        def fake_run(cmd, **kw):
            if cmd[:2] == ["docker", "compose"] and "up" in cmd:
                compose.append(Path(cmd[cmd.index("-f") + 1]).read_text(encoding="utf-8"))
            if cmd[:2] == ["docker", "run"]:
                runs.append(list(cmd))
            out = "cid0\n" if ("ps" in cmd and "-q" in cmd) else ""
            return subprocess.CompletedProcess(cmd, 0, out, "")
        saved = (mod.playwright_available, fl.docker_available, mod.browser_available,
                 fl.job_start)
        with tempfile.TemporaryDirectory() as td:
            mdir = Path(td) / "m"
            mdir.mkdir()
            argv = [str(MOD_PATH), str(mdir), "--versions", "9.1", "--engines", engines,
                    "--orchestrator", orch, "-o", str(Path(td) / "o.json"), *extra]
            try:
                mod.playwright_available = lambda: True
                fl.docker_available = lambda: True
                mod.browser_available = lambda e, headed=False: True
                fl.job_start = lambda *a, **k: True
                with _infra(fl_over={"_bring_up_compose": fl.__dict__["_bring_up_compose"],
                                     "wait_healthy": lambda c, t, poll=3.0: (True, "healthy"),
                                     "_teardown": lambda s: None}), \
                        mock.patch.object(fl.subprocess, "run", fake_run), \
                        mock.patch.object(sys, "argv", argv), \
                        contextlib.redirect_stderr(io.StringIO()):
                    rc = mod.main()
            finally:
                (mod.playwright_available, fl.docker_available, mod.browser_available,
                 fl.job_start) = saved
        total = sum(int(n) for t in compose for n in re.findall(r'psm\.slots: "(\d+)"', t))
        for r in runs:
            for i, a in enumerate(r):
                if a == "--label" and r[i + 1].startswith("psm.slots="):
                    total += int(r[i + 1].split("=", 1)[1])
        booted = bool(compose) if orch == "compose" else any(
            r[-1].startswith(f"{fl.IMAGE}:") for r in runs)
        return rc, total, booted
    for extra, engines, want in ((["--slot-cost", "2"], "chromium", 2),
                                 ([], "chromium", 1),
                                 ([], "chromium,firefox", 2),
                                 (["--sequential-browsers"], "chromium,firefox", 1)):
        for orch in ("compose", "manual"):
            rc, total, booted = boot(orch, extra, engines)
            ok &= check(f"boot {orch} {engines} {' '.join(extra) or 'tanpa --slot-cost'}: "
                        f"psm.slots = {want}", rc == 0 and booted and total == want)
    return ok


# ---------------------------------------------------------------------------
# CAP-7: browser paralel — baris I/O anak (seam worker tiruan + exec container di-stub)
# ---------------------------------------------------------------------------
_X1 = ("x", 1, "expect_visible")
_X2 = ("x", 2, "expect_text")
_RESET_10 = {"reset-db", "reset-files", "reset-opcache", "wait-http#2", "warmup-bo#2",
             "reset-db#2", "reset-files#2", "reset-opcache#2", "wait-http#3", "warmup-bo#3"}


def _state(r, e):
    return mod.cell_state(r, e)["state"]


def _rc(r):
    return mod.exit_code({"versions": {"9.1": r}})


@contextlib.contextmanager
def _progress_log():
    """Log kemajuan sementara utk satu blok; _PROGRESS dipulihkan sesudahnya."""
    saved = dict(mod.fl._PROGRESS)
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "v.progress.log"
        mod.fl.progress_init(str(log))
        try:
            yield log
        finally:
            mod.fl._PROGRESS.clear()
            mod.fl._PROGRESS.update(saved)


def test_cap7_parallel_rows():
    ok = True
    print("\n[CAP-7: mode paralel — konfirmasi sekuensial]")

    # --- Parallel clean ---
    execs = []
    r, _ = _cap7({}, execs=execs)
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    bp = r["boot_phases"]
    ok &= check("Parallel clean: browser_mode parallel, snapshot-db, tanpa reset/rerun",
                r["browser_mode"] == "parallel" and "snapshot-db" in bp
                and not any(k.startswith("reset-") for k in bp)
                and _phase_set(ch) == {"browser:chromium"} and _phase_set(ff) == {"browser:firefox"})
    ok &= check("Parallel clean: kedua sel pass, parallel_only [], scenario_spans per skenario, exit 0",
                _state(r, "chromium") == _state(r, "firefox") == "pass" and _rc(r) == 0
                and ch["parallel_only"] == [] == ff["parallel_only"]
                and set(ch["scenario_spans"]) == {"psm-universal-smoke", "x", "cfg"}
                and r["pass"] is True and r["browsers"] == ["chromium", "firefox"])
    snap = [x for x in execs if x[0] == "snapshot-db"]
    script = snap[0][2] if snap else ""
    ok &= check("snapshot-db: satu exec, env MOD_NAME, set -e + LC_ALL=C + DB_PRELUDE + dump "
                "--databases ke /tmp + daftar docroot + sentinel",
                len(snap) == 1 and snap[0][1] == {"MOD_NAME": "m"}
                and script.startswith('set -e\n: "${MOD_NAME:?}"\nexport LC_ALL=C\n')
                and mod._db_prelude().strip() in script
                and "--single-transaction --routines --databases $DBN > /tmp/psm-e2e-snapshot.sql" in script
                and "/tmp/psm-e2e-snapshot.files" in script and "<(" not in script
                and script.rstrip().endswith("echo PSM_SNAPSHOT_DB_OK"))

    # --- Parallel-only failure: F (chromium, x step 1) tak terulang; firefox ikut rerun (men-drive x) ---
    calls = []
    with tempfile.TemporaryDirectory() as td:
        r, _ = _cap7({("chromium", "first"): {"fail": {("x", 1)}}}, calls=calls, shots=td)
        shot_seq = (Path(td) / "9.1" / "chromium-seq").is_dir()
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    ok &= check("Parallel-only failure: chromium pass, F di parallel_only, findings []",
                _state(r, "chromium") == "pass" and ch["findings"] == []
                and _keys(ch["parallel_only"]) == {_X1})
    ok &= check("Parallel-only failure: firefox juga rerun-seq:firefox (men-drive x), pass",
                "rerun-seq:firefox" in _phase_set(ff) and "rerun-seq:chromium" in _phase_set(ch)
                and _state(r, "firefox") == "pass" and ff["parallel_only"] == [])
    ok &= check("Parallel-only failure: boot_phases dapat dua reset (#2, #3), exit 0, pass versi",
                _RESET_10 <= set(r["boot_phases"]) and _rc(r) == 0 and r["pass"] is True
                and r["findings"] == [])
    seqc = [c for c in calls if c["kind"] == "seq"]
    ok &= check("pass konfirmasi: urut psm_e2e_browsers, {browser} = <engine>-seq, screenshot "
                "<shots>/<ver>/<engine>-seq; pass pertama {browser} = engine",
                [c["engine"] for c in seqc] == ["chromium", "firefox"]
                and [c["text"] for c in seqc] == ["chromium-seq", "firefox-seq"]
                and all(c["sdir"] and c["sdir"].endswith(f"9.1/{c['engine']}-seq") for c in seqc)
                and shot_seq
                and all(c["text"] == c["engine"] for c in calls if c["kind"] == "first"))
    ok &= check("merge rerun: started_at & scenario_spans dari lockstep, screenshots/finished_at "
                "dari rerun",
                ch["screenshots"] == [f"chromium-seq-{n}.png" for n in ("psm-universal-smoke", "x", "cfg")]
                and set(ch["scenario_spans"]) == {"psm-universal-smoke", "x", "cfg"}
                and ch["started_at"] <= ch["finished_at"])

    # --- Masked on other engine: firefox tanpa temuan, rerun-nya gagal G ---
    r, _ = _cap7({("chromium", "first"): {"fail": {("x", 1)}},
                  ("firefox", "seq"): {"fail": {("x", 2)}}})
    ff = r["cells"]["firefox"]
    ok &= check("Masked: firefox findings = {G}, fail, parallel_only []; exit 3",
                _keys(ff["findings"]) == {_X2} and _state(r, "firefox") == "fail"
                and ff["parallel_only"] == [] and _rc(r) == 3)

    # --- Confirmed + new ---
    r, _ = _cap7({("chromium", "first"): {"fail": {("x", 1)}},
                  ("chromium", "seq"): {"fail": {("x", 1), ("x", 2)}}})
    ch = r["cells"]["chromium"]
    ok &= check("Confirmed + new: findings = {F, G} (milik rerun), fail, parallel_only []; exit 3",
                _keys(ch["findings"]) == {_X1, _X2} and _state(r, "chromium") == "fail"
                and ch["parallel_only"] == [] and _rc(r) == 3
                and _keys(r["findings"]) == {_X1, _X2} and r["pass"] is False)

    # --- Unconfirmable: reset-db gagal ---
    r, err = _cap7({("chromium", "first"): {"fail": {("x", 1)}}}, fail={"reset-db"})
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    entry = (ch.get("errors") or [""])[0]
    ok &= check("Unconfirmable: chromium inconclusive parallel-unconfirmed, F di parallel_only, "
                "findings [], sub-fase di errors sel",
                mod.cell_state(r, "chromium") == {"state": "inconclusive", "conclusive": False,
                                                  "reason": "parallel-unconfirmed"}
                and ch["findings"] == [] and _keys(ch["parallel_only"]) == {_X1}
                and entry.startswith("reset-db: ") and len(ch["errors"]) == 1)
    ok &= check("Unconfirmable: END rerun-seq:chromium = reset-db-failed, reset-db gagal di boot_phases",
                ch["phase_durations"]["rerun-seq:chromium"]["outcome"] == "reset-db-failed"
                and r["boot_phases"]["reset-db"]["outcome"] == "gagal")
    ok &= check("Unconfirmable: firefox (perlu pass) tak membuka fase, errors mengulang entri verbatim",
                "rerun-seq:firefox" not in _phase_set(ff) and ff.get("errors") == [entry]
                and ff["reason"] == "parallel-unconfirmed" and ff["parallel_only"] == []
                and "reset-db#2" not in r["boot_phases"])
    ok &= check("Unconfirmable: tak pernah ke errors level-versi; entri di stderr; exit 1; pass False",
                r["errors"] == [] and err.count(entry) == 1 and _rc(r) == 1 and r["pass"] is False)
    ok &= check("_new_cell tanpa kunci errors; sel yang dikonfirmasi pun tak punya errors",
                "errors" not in mod._new_cell()
                and "errors" not in _cap7({})[0]["cells"]["chromium"])

    r, _ = _cap7({("chromium", "first"): {"fail": {("x", 1)}}}, health="unhealthy")
    ch = r["cells"]["chromium"]
    ok &= check("Unconfirmable (container tak healthy): errors ['health: unhealthy'], END "
                "health-failed, tanpa reset-db",
                ch.get("errors") == ["health: unhealthy"] and ch["reason"] == "parallel-unconfirmed"
                and ch["phase_durations"]["rerun-seq:chromium"]["outcome"] == "health-failed"
                and "reset-db" not in r["boot_phases"])

    r, err = _cap7({("chromium", "first"): {"fail": {("x", 1)}}}, fail={"snapshot-db"})
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    entry = (ch.get("errors") or [""])[0]
    ok &= check("snapshot-db gagal (paralel): lockstep tetap jalan, tanpa rerun-seq, engine yg "
                "butuh pass parallel-unconfirmed dgn entri snapshot-db, dicetak sekali",
                entry.startswith("snapshot-db: ") and ff.get("errors") == [entry]
                and not any(k.startswith("rerun-seq") for c in (ch, ff) for k in _phase_set(c))
                and r["boot_phases"]["snapshot-db"]["outcome"] == "gagal"
                and err.count(entry) == 1 and r["errors"] == [])
    r, _ = _cap7({}, fail={"snapshot-db"})
    ok &= check("snapshot-db gagal tanpa temuan: engine tanpa pass mempertahankan hasil paralel (pass)",
                _state(r, "chromium") == _state(r, "firefox") == "pass" and _rc(r) == 0)

    # --- BO-login fallback ---
    with _progress_log() as log:
        r, err = _cap7({("chromium", "first"): {"bo": True}, ("firefox", "first"): {"bo": False},
                        ("firefox", "seq"): {"bo": True}})
        lines = log.read_text(encoding="utf-8").splitlines()
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    ok &= check("BO-login fallback: browser:firefox#2 sesudah reset, tanpa rerun-seq, chromium tanpa pass",
                _phase_set(ff) == {"browser:firefox", "browser:firefox#2"}
                and _phase_set(ch) == {"browser:chromium"} and "reset-db" in r["boot_phases"]
                and "reset-db#2" not in r["boot_phases"])
    ok &= check("BO-login fallback: pass kedua yang dihitung (bo_authed, inconclusive [] miliknya), "
                "tanpa konfirmasi, browser_mode parallel, exit 0",
                ff["bo_authed"] is True and ff["inconclusive"] == [] and ff["parallel_only"] == []
                and _state(r, "firefox") == "pass" and r["browser_mode"] == "parallel" and _rc(r) == 0)
    fb = [ln for ln in lines if " START browser:firefox " in ln and "fallback login BO" in ln]
    ok &= check("BO-login fallback dicatat: stderr + detail START browser:firefox (bukan "
                "browser_notes/errors)",
                "fallback login BO" in err and len(fb) == 1 and ff["browser_notes"] == []
                and r["errors"] == [])

    # --- All BO logins fail, FO finding ---
    r, _ = _cap7({("chromium", "first"): {"bo": False, "fail": {("x", 1)}},
                  ("firefox", "first"): {"bo": False},
                  ("chromium", "seq"): {"bo": False, "fail": {("x", 1)}},
                  ("firefox", "seq"): {"bo": False}})
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    ok &= check("Semua login BO gagal: tanpa browser:<e>#2, rerun-seq untuk keduanya",
                _phase_set(ch) == {"browser:chromium", "rerun-seq:chromium"}
                and _phase_set(ff) == {"browser:firefox", "rerun-seq:firefox"})
    ok &= check("Semua login BO gagal: chromium findings {F} fail, langkah BO ber-auth tetap "
                "inconclusive di kedua sel, exit 3",
                _keys(ch["findings"]) == {_X1} and _state(r, "chromium") == "fail"
                and all(("cfg", 1, "expect_visible") in _keys(c["inconclusive"]) for c in (ch, ff))
                and _rc(r) == 3)

    # --- Worker crash (seam) ---
    r, _ = _cap7({}, crash={"firefox"})
    ff = r["cells"]["firefox"]
    ok &= check("Worker crash: firefox inconclusive crash (exit code di browser_notes), timestamp "
                "null; chromium tak terganggu; exit 1",
                mod.cell_state(r, "firefox") == {"state": "inconclusive", "conclusive": False,
                                                 "reason": "crash"}
                and any("exit code 1" in n for n in ff["browser_notes"])
                and ff["started_at"] is None and ff["finished_at"] is None
                and ff["parallel_only"] is None and _state(r, "chromium") == "pass"
                and r["browsers"] == ["chromium"] and _rc(r) == 1)

    # --- rerun yang gagal luncur: skenario temuan tak ter-drive -> parallel-unconfirmed (grup C
    #     butir 1), temuan paralel ke parallel_only, launch_error & catatan launch tetap ---
    r, _ = _cap7({("chromium", "first"): {"fail": {("x", 1)}},
                  ("chromium", "seq"): {"launch": "boom"}})
    ch = r["cells"]["chromium"]
    ok &= check("rerun gagal luncur: inconclusive parallel-unconfirmed, F di parallel_only, "
                "entri rerun-seq di errors, launch_error & catatan launch tetap",
                mod.cell_state(r, "chromium") == {"state": "inconclusive", "conclusive": False,
                                                  "reason": "parallel-unconfirmed"}
                and ch["findings"] == [] and _keys(ch["parallel_only"]) == {_X1}
                and len(ch["errors"]) == 1 and ch["errors"][0].startswith("rerun-seq: 1 langkah")
                and "x#1 expect_visible" in ch["errors"][0]
                and ch["launch_error"] == "boom"
                and any("gagal diluncurkan" in n for n in ch["browser_notes"])
                and r["browsers"] == ["firefox"] and _rc(r) == 1)

    # --- Grup C butir 1: temuan paralel di langkah BO, login BO rerun gagal -> langkah itu tak
    #     dinilai -> parallel-unconfirmed (bukan pass + inconclusive-steps) ---
    _C1 = ("cfg", 1, "expect_visible")
    r, _ = _cap7({("chromium", "first"): {"fail": {("cfg", 1)}},
                  ("chromium", "seq"): {"bo": False},
                  ("firefox", "seq"): {"bo": False}})
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    ok &= check("Butir 1: login BO rerun gagal di langkah temuan -> chromium parallel-unconfirmed, "
                "temuan di parallel_only, findings [], entri rerun-seq menyebut cfg#1, exit 1",
                mod.cell_state(r, "chromium") == {"state": "inconclusive", "conclusive": False,
                                                  "reason": "parallel-unconfirmed"}
                and ch["findings"] == [] and _keys(ch["parallel_only"]) == {_C1}
                and _C1 in _keys(ch["inconclusive"])
                and len(ch["errors"]) == 1 and "cfg#1 expect_visible" in ch["errors"][0]
                and _rc(r) == 1)
    ok &= check("Butir 1: firefox (tanpa temuan paralel sendiri) tetap pass + inconclusive, "
                "bukan parallel-unconfirmed",
                _state(r, "firefox") == "pass" and ff.get("reason") is None
                and ff["parallel_only"] == [] and _C1 in _keys(ff["inconclusive"]))
    # langkah temuan DINILAI rerun dan lolos -> parallel_only biasa, sel pass (perilaku lama)
    r, _ = _cap7({("chromium", "first"): {"fail": {("cfg", 1)}}})
    ch = r["cells"]["chromium"]
    ok &= check("Butir 1: langkah temuan dinilai rerun & lolos -> chromium pass, F di parallel_only",
                _state(r, "chromium") == "pass" and ch["findings"] == []
                and _keys(ch["parallel_only"]) == {_C1} and not ch.get("errors"))
    # rerun punya temuan lain yang terkonfirmasi + temuan tak dinilai -> fail, tak-dinilai ke
    # parallel_only
    r, _ = _cap7({("chromium", "first"): {"fail": {("cfg", 1), ("x", 1)}},
                  ("chromium", "seq"): {"bo": False, "fail": {("x", 1)}},
                  ("firefox", "seq"): {"bo": False}})
    ch = r["cells"]["chromium"]
    ok &= check("Butir 1: rerun konfirmasi x#1, cfg#1 tak dinilai -> fail {x#1}, cfg#1 di "
                "parallel_only, exit 3",
                _state(r, "chromium") == "fail" and _keys(ch["findings"]) == {_X1}
                and _keys(ch["parallel_only"]) == {_C1} and not ch.get("errors")
                and _rc(r) == 3)
    return ok


def test_cap7_sequential_rows():
    ok = True
    print("\n[CAP-7: fallback sekuensial — snapshot & reset antar-engine]")
    with _progress_log() as log:
        calls = []
        r, _ = _cap7({}, seq=True, calls=calls)
        lines = log.read_text(encoding="utf-8").splitlines()
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    bp = set(r["boot_phases"])
    ok &= check("Sequential fallback: snapshot-db lalu reset sebelum firefox (wait-http#2, warmup-bo#2)",
                {"snapshot-db", "reset-db", "reset-files", "reset-opcache", "wait-http#2",
                 "warmup-bo#2"} <= bp and "reset-db#2" not in bp)
    ok &= check("Sequential fallback: kedua sel di-drive, browser_mode sequential, span pass pertama, "
                "parallel_only null, {browser} = engine, exit 0",
                r["browser_mode"] == "sequential" and _rc(r) == 0
                and _phase_set(ch) == {"browser:chromium"} and _phase_set(ff) == {"browser:firefox"}
                and set(ff["scenario_spans"]) == {"psm-universal-smoke", "x", "cfg"}
                and ch["parallel_only"] is None
                and [c["text"] for c in calls] == ["chromium", "firefox"])
    starts = [ln for ln in lines if " START browser:" in ln]
    ok &= check("catatan mode sekuensial: hanya detail START browser: pertama",
                len(starts) == 2 and "mode browser sekuensial" in starts[0]
                and "mode browser sekuensial" not in starts[1])

    r, _ = _cap7({("chromium", "first"): {"fail": {("x", 1)}}}, seq=True)
    ok &= check("Sequential fail-fast: firefox not-run, tanpa fase reset, exit 3",
                r["cells"]["firefox"].get("state") == "not-run"
                and not any(k.startswith("reset-") for k in r["boot_phases"])
                and "snapshot-db" in r["boot_phases"] and _rc(r) == 3)

    calls = []
    r, err = _cap7({}, seq=True, fail={"reset-db"}, calls=calls)
    ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
    ok &= check("Sequential reset fails: firefox inconclusive sequential-reset, sub-fase di errors-nya",
                mod.cell_state(r, "firefox") == {"state": "inconclusive", "conclusive": False,
                                                 "reason": "sequential-reset"}
                and len(ff.get("errors") or []) == 1 and ff["errors"][0].startswith("reset-db: ")
                and ff["started_at"] is None and [c["engine"] for c in calls] == ["chromium"])
    ok &= check("Sequential reset fails: rekaman chromium bersih, errors level-versi [], exit 1",
                "errors" not in ch and _state(r, "chromium") == "pass" and r["errors"] == []
                and _rc(r) == 1 and ff["errors"][0] in err and r["browsers"] == ["chromium"])

    calls = []
    r, _ = _cap7({}, seq=True, fail={"snapshot-db"}, calls=calls)
    ok &= check("Sequential snapshot gagal: SEMUA engine sequential-reset menyebut snapshot-db, "
                "tak ada yang di-drive",
                calls == [] and all(r["cells"][e].get("reason") == "sequential-reset"
                                    and r["cells"][e]["errors"][0].startswith("snapshot-db: ")
                                    for e in ("chromium", "firefox"))
                and r["skipped_browser"] is True and _rc(r) == 1)

    execs = []
    _cap7({}, seq=True, execs=execs)
    subs = [x[0] for x in execs]
    ok &= check("rutin reset: urutan exec snapshot-db, reset-db, reset-files, reset-opcache",
                subs == ["snapshot-db", "reset-db", "reset-files", "reset-opcache"])
    return ok


def test_cap7_shell():
    """Skrip snapshot/reset: kepala set -e/MOD_NAME/LC_ALL, tanpa process substitution, sentinel
    per sub-fase; sintaks lolos `sh -n`; reset-files diuji NYATA di docroot tiruan."""
    ok = True
    print("\n[CAP-7: skrip snapshot/reset]")
    prelude = mod._db_prelude()
    scripts = {"snapshot-db": mod.snapshot_db_sh(prelude, archive_module=True),
               "reset-db": mod.reset_db_sh(prelude),
               "reset-files": mod.RESET_FILES_SH, "reset-opcache": mod.RESET_OPCACHE_SH}
    for name, sc in scripts.items():
        sentinel = "PSM_" + name.upper().replace("-", "_") + "_OK"
        syn = subprocess.run(["sh", "-n", "-c", sc], capture_output=True, text=True)
        ok &= check(f"{name}: kepala kontrak, tanpa '<(', sentinel {sentinel}, sintaks sh sah",
                    sc.startswith(mod._SH_HEAD) and "<(" not in sc
                    and sc.rstrip().endswith(f"echo {sentinel}") and syn.returncode == 0)
    rdb = scripts["reset-db"]
    ok &= check("reset-db: dump harus ada, DROP DATABASE lalu muat dump tanpa argumen database",
                "[ -s /tmp/psm-e2e-snapshot.sql ]" in rdb and "DROP DATABASE" in rdb
                and rdb.index("DROP DATABASE") < rdb.index("< /tmp/psm-e2e-snapshot.sql"))
    op = scripts["reset-opcache"]
    ok &= check("reset-opcache: USR2 ke master php-fpm (PPid dari status), else apachectl graceful",
                "kill -USR2" in op and "PPid:" in op and "apachectl -k graceful" in op
                and '|| continue' in op)
    ok &= check("baseline keeper tanpa arsip module; snapshot-db CAP-7 dgn arsip",
                mod.SNAPSHOT_MODULE not in mod.snapshot_db_sh(prelude)
                and f"tar -C modules -cf {mod.SNAPSHOT_MODULE}" in scripts["snapshot-db"])

    # reset-opcache NYATA atas /proc tiruan: `kill`/`sleep` di-override fungsi shell. Mode
    # reload: same (worker lama diganti, master tetap), daemonize (`php-fpm -D`: master lama
    # keluar, master baru PID lain — perilaku flashlight nyata), stuck (worker lama bertahan),
    # dead (php-fpm lenyap total).
    def opcache_run(mode):
        with tempfile.TemporaryDirectory() as td:
            proc = Path(td) / "proc"

            def mk(pid, comm, ppid):
                (proc / pid).mkdir(parents=True)
                (proc / pid / "comm").write_text(comm + "\n")
                (proc / pid / "status").write_text(f"Name:\t{comm}\nPPid:\t{ppid}\n")
            for pid, comm, ppid in (("1", "init", "0"), ("100", "php-fpm", "1"),
                                    ("101", "php-fpm", "100"), ("102", "php-fpm", "100"),
                                    ("200", "nginx", "1")):
                mk(pid, comm, ppid)
            log = Path(td) / "kill.log"
            on_usr2 = {
                "same": f"rm -rf {proc}/101 {proc}/102; {mkf(proc, '103', '100')}",
                "daemonize": (f"rm -rf {proc}/100 {proc}/101 {proc}/102; "
                              f"{mkf(proc, '300', '1')}; {mkf(proc, '301', '300')}"),
                "stuck": ":",
                "dead": f"rm -rf {proc}/100 {proc}/101 {proc}/102",
            }[mode]
            fake = (f'kill() {{ echo "$*" >> {log}; '
                    f'if [ "$1" = "-USR2" ]; then {on_usr2}; fi; return 0; }}\n'
                    "sleep() { :; }\n")
            sc = op.replace("/proc", str(proc)).replace("set -e\n", "set -e\n" + fake, 1)
            r = subprocess.run(["sh", "-c", sc], env={"MOD_NAME": "m", "PATH": "/usr/bin:/bin"},
                               capture_output=True, text=True)
            return r, log.read_text() if log.exists() else ""

    def mkf(proc, pid, ppid):
        return (f"mkdir -p {proc}/{pid}; echo php-fpm > {proc}/{pid}/comm; "
                f"printf 'Name:\\tphp-fpm\\nPPid:\\t{ppid}\\n' > {proc}/{pid}/status")
    r, klog = opcache_run("same")
    ok &= check("reset-opcache nyata: USR2 ke master 100, tunggu worker lama lenyap -> sentinel",
                r.returncode == 0 and "PSM_RESET_OPCACHE_OK" in r.stdout
                and klog.splitlines()[0] == "-USR2 100")
    r, _ = opcache_run("daemonize")
    ok &= check("reset-opcache: master berganti PID (php-fpm -D) -> tetap lolos",
                r.returncode == 0 and "PSM_RESET_OPCACHE_OK" in r.stdout)
    r, _ = opcache_run("stuck")
    ok &= check("reset-opcache: worker lama tak lenyap -> gagal 'reload php-fpm tak selesai' "
                "(menyebut worker lama), tanpa sentinel",
                r.returncode != 0 and "reload php-fpm tak selesai" in r.stderr
                and "101" in r.stderr and "PSM_RESET_OPCACHE_OK" not in r.stdout)
    r, _ = opcache_run("dead")
    ok &= check("reset-opcache: php-fpm lenyap sesudah USR2 -> gagal (n=0)",
                r.returncode != 0 and "n=0" in r.stderr)

    with tempfile.TemporaryDirectory() as td:
        root, src, tmp = Path(td) / "html", Path(td) / "src", Path(td) / "t"
        for d in (root / "modules" / "m", root / "var" / "cache" / "prod", root / "img", src, tmp):
            d.mkdir(parents=True)
        (root / "index.php").write_text("x")
        (root / "modules" / "m" / "old.php").write_text("lama")
        (root / "modules" / "m" / "install-cache.php").write_text("ditulis install()")
        (src / "m.php").write_text("segar")

        def local(sc):
            return (sc.replace(mod.PS_DOCROOT, str(root)).replace("/ps-module-src", str(src))
                    .replace("/tmp/psm-e2e-", f"{tmp}/psm-e2e-"))
        env = {"MOD_NAME": "m", "PATH": "/usr/bin:/bin"}
        snap = (mod._SH_HEAD + f"cd {root}\n" + local(mod._list_docroot_sh(mod.SNAPSHOT_FILES))
                + local(mod.snapshot_db_sh("", archive_module=True).split(mod.SNAPSHOT_FILES + "\n", 1)[1]
                        .replace("echo PSM_SNAPSHOT_DB_OK\n", "")))
        r1 = subprocess.run(["sh", "-c", snap], env=env, capture_output=True, text=True)
        (root / "modules" / "m" / "old.php").write_text("diubah sesudah snapshot")
        (root / "img" / "baru.jpg").write_text("baru")
        (root / "baru-dir" / "sub").mkdir(parents=True)
        (root / "var" / "cache" / "prod" / "c.php").write_text("c")
        (root / "modules" / "m" / "data.json").write_text("{}")
        r2 = subprocess.run(["sh", "-c", local(mod.RESET_FILES_SH)], env=env,
                            capture_output=True, text=True)
        ok &= check("reset-files nyata: file/folder baru sesudah snapshot dihapus, index tetap",
                    r1.returncode == 0 and r2.returncode == 0 and "PSM_RESET_FILES_OK" in r2.stdout
                    and not (root / "img" / "baru.jpg").exists()
                    and not (root / "baru-dir").exists() and (root / "index.php").exists())
        ok &= check("reset-files nyata: var/cache dikosongkan (foldernya tetap), modules/<mod> "
                    "dipulihkan dari arsip snapshot (file tulisan install() tetap, file baru hilang, "
                    "isi kembali ke saat snapshot; bukan salinan segar sumber)",
                    (root / "var" / "cache").is_dir() and not any((root / "var" / "cache").iterdir())
                    and sorted(p.name for p in (root / "modules" / "m").iterdir())
                    == ["install-cache.php", "old.php"]
                    and (root / "modules" / "m" / "old.php").read_text() == "lama")
        (tmp / "psm-e2e-snapshot-module.tar").unlink()
        r4 = subprocess.run(["sh", "-c", local(mod.RESET_FILES_SH)], env=env,
                            capture_output=True, text=True)
        ok &= check("reset-files: arsip module absen -> gagal, tanpa sentinel",
                    r4.returncode != 0 and "PSM_RESET_FILES_OK" not in r4.stdout)
        _shutil.rmtree(root / "modules" / "m", ignore_errors=True)
        r5 = subprocess.run(["sh", "-c", snap], env=env, capture_output=True, text=True)
        ok &= check("snapshot-db: folder module absen -> gagal (install sukses mustahil tanpanya)",
                    r5.returncode != 0)
        (root / "modules" / "m").mkdir()
        (root / "modules" / "m" / "m.php").write_text("x")
        r3 = subprocess.run(["sh", "-c", local(mod.RESET_FILES_SH)], env={"PATH": "/usr/bin:/bin"},
                            capture_output=True, text=True)
        ok &= check("tanpa MOD_NAME: skrip gagal sebelum menyentuh apa pun (: ${MOD_NAME:?})",
                    r3.returncode != 0 and (root / "modules" / "m" / "m.php").exists())
    return ok


def test_group_d_reset_routine():
    """Grup D: health sebelum reset dicoba ulang singkat (starting/unhealthy/unknown; gone langsung
    gagal); wait-http sesudah reset yang berakhir 5xx padahal boot pertama < 500 = reset gagal
    (parallel-unconfirmed), 5xx yang sudah ada sejak boot pertama tetap bukti module."""
    ok = True
    print("\n[Grup D: rutin reset — retry health, 5xx baru sesudah reset]")
    script = {("chromium", "first"): {"fail": {("x", 1)}}}

    def run(health_seq=("healthy",), root_http=None):
        calls = {"health": 0, "root": 0}
        seq = list(health_seq)

        def health(c):
            calls["health"] += 1
            return seq.pop(0) if len(seq) > 1 else seq[0]

        def http(url, timeout, poll=2.0):
            if url.endswith("/") and root_http is not None:
                calls["root"] += 1
                return root_http(calls["root"])
            return True, 200, True
        err = io.StringIO()
        with _infra(fl_over={"_exec": _exec_stub(), "_health_status": health},
                    mod_over={"drive_engine": _scripted_drive(script),
                              "run_parallel_workers": _emulated_workers(), "wait_http": http}), \
                contextlib.redirect_stderr(err):
            r = _rov(["chromium", "firefox"], [mod.universal_smoke(), _FO_X, _BO_CFG])
        return r, calls, err.getvalue()

    r, calls, _ = run(("starting", "unknown", "healthy"))
    ch = r["cells"]["chromium"]
    ok &= check("health starting/unknown lalu healthy: dicoba ulang, reset jalan, rerun-seq "
                "terjadi, sel tak parallel-unconfirmed",
                calls["health"] >= 3 and ch.get("reason") != "parallel-unconfirmed"
                and "errors" not in ch and "rerun-seq:chromium" in _phase_set(ch))

    r, calls, _ = run(("gone",))
    ch = r["cells"]["chromium"]
    ok &= check("health gone: langsung gagal (sekali cek), parallel-unconfirmed 'health: gone'",
                calls["health"] == 1 and ch.get("reason") == "parallel-unconfirmed"
                and ch.get("errors") == ["health: gone"])

    t0 = time.monotonic()
    r, calls, _ = run(("unhealthy",))
    ch = r["cells"]["chromium"]
    ok &= check("health unhealthy bertahan: dicoba ulang sampai jendela habis lalu gagal",
                calls["health"] > 1 and ch.get("errors") == ["health: unhealthy"]
                and time.monotonic() - t0 >= 0.2)

    r, calls, err = run(root_http=lambda n: (True, 200, True) if n == 1
                        else (False, "HTTP 500", True))
    ch, bp = r["cells"]["chromium"], r["boot_phases"]
    entry = "wait-http: HTTP 500 after reset (first boot < 500)"
    ok &= check("5xx BARU sesudah reset (boot pertama 200): reset gagal -> parallel-unconfirmed, "
                "temuan ke parallel_only, wait-http#2 gagal, entri di stderr",
                ch.get("reason") == "parallel-unconfirmed" and ch.get("errors") == [entry]
                and ch.get("findings") == [] and ch.get("parallel_only")
                and (bp.get("wait-http#2") or {}).get("outcome") == "gagal" and entry in err)

    r, calls, _ = run(root_http=lambda n: (False, "HTTP 500", True))
    ch = r["cells"]["chromium"]
    ok &= check("5xx sejak boot pertama: bukan kegagalan reset (rerun-seq tetap jalan, tanpa "
                "errors sel) — tetap bukti module untuk browser",
                ch.get("reason") != "parallel-unconfirmed" and "errors" not in ch
                and "rerun-seq:chromium" in _phase_set(ch) and calls["root"] >= 2)
    return ok


def test_cap7_lock_barrier():
    """Helper kunci BO & barrier: flock NYATA dan file nyata lintas thread (tanpa fase/sink/log)."""
    import threading
    ok = True
    print("\n[CAP-7: kunci BO lintas-engine + barrier lockstep]")
    saved_poll = mod.LOCKSTEP_POLL
    mod.LOCKSTEP_POLL = 0.05
    try:
        with tempfile.TemporaryDirectory() as td:
            lock, holders, step = Path(td) / "j-9.1.bo.lock", Path(td) / "h", Path(td) / "s"
            holders.mkdir()
            step.mkdir()
            ex = mod.bo_lock_try(lock, True)
            ok &= check("LOCK_EX dipegang: EX lain & SH lain gagal (non-blocking)",
                        ex is not None and mod.bo_lock_try(lock, True) is None
                        and mod.bo_lock_try(lock, False) is None)
            got, polls = {}, []

            def waiter():
                t0 = time.monotonic()
                fd = mod.bo_lock_wait(lock, False, poll_hook=lambda: polls.append(1))
                got["dt"] = time.monotonic() - t0
                got["fd"] = fd
            th = threading.Thread(target=waiter)
            th.start()
            time.sleep(0.4)
            ok &= check("bo_lock_wait menunggu selama EX dipegang (poll_hook terpanggil)",
                        th.is_alive() and len(polls) >= 2)
            os.close(ex)
            th.join(5)
            sh2 = mod.bo_lock_try(lock, False)
            ok &= check("lepas EX (fd ditutup) -> penunggu SH dapat; SH lain bersamaan juga dapat; "
                        "EX ditolak selama SH dipegang",
                        "fd" in got and got["dt"] >= 0.35 and sh2 is not None
                        and mod.bo_lock_try(lock, True) is None)
            os.close(got["fd"])
            os.close(sh2)
            mod.holder_mark(holders, "firefox")
            mod.holder_mark(holders, "chromium")
            ok &= check("penanda pemegang: lock_holders urut nama; unmark best-effort (dua kali aman)",
                        mod.lock_holders(holders) == ["chromium", "firefox"]
                        and (mod.holder_unmark(holders, "firefox"), mod.holder_unmark(holders, "firefox"))
                        and mod.lock_holders(holders) == ["chromium"]
                        and mod.lock_holders(Path(td) / "tak-ada") == [])

            engines = ["chromium", "firefox", "webkit"]
            ok &= check("barrier_pending: engine lain tanpa <e>.<k> / <e>.done",
                        mod.barrier_pending(step, engines, "chromium", 0) == ["firefox", "webkit"])
            done = {}

            def bwait():
                mod.barrier_wait(step, engines, "chromium", 0,
                                 poll_hook=lambda p: done.setdefault("seen", list(p)))
                done["ok"] = True
            th = threading.Thread(target=bwait)
            th.start()
            time.sleep(0.2)
            mod.step_mark(step, "firefox", 0)
            time.sleep(0.2)
            alive_mid = th.is_alive()
            mod.step_done(step, "webkit")  # worker yang keluar = semua step selesai
            th.join(5)
            ok &= check("barrier_wait: menunggu sampai tiap engine lain menandai step k; "
                        "<engine>.done melepasnya",
                        alive_mid and done.get("ok") and done.get("seen") == ["firefox", "webkit"]
                        and mod.barrier_pending(step, engines, "chromium", 3) == ["firefox"])

            hook = mod.LockstepHook("chromium", engines, str(lock), str(holders), str(step),
                                    parent_pid=-1)
            mod.holder_mark(holders, "chromium")
            raised = False
            try:
                hook._check_parent()
            except mod.ParentGone:
                raised = True
            ok &= check("LockstepHook: proses versi hilang (getppid beda) -> ParentGone, penanda "
                        "pemegangnya dihapus", raised and "chromium" not in mod.lock_holders(holders))
            p = mod.lockstep_paths("9.1", "j-e2e-1200-abcd")
            ok &= check("lockstep_paths di LOCK_DIR: <job>-<ver>.bo.lock / .bo.holders / .step",
                        p["lock"] == Path(mod.fl.LOCK_DIR) / "j-e2e-1200-abcd-9.1.bo.lock"
                        and p["holders"].name == "j-e2e-1200-abcd-9.1.bo.holders"
                        and p["step"].name == "j-e2e-1200-abcd-9.1.step")
    finally:
        mod.LOCKSTEP_POLL = saved_poll
    return ok


def test_lockstep_fs_errors():
    """Grup A #4: setup lockstep gagal OSError -> tiap engine spawn_error (tanpa worker); penanda
    step gagal ditulis -> LockstepBroken (worker exit 1); `.done` gagal ditulis selagi worker lain
    hidup -> worker tersisa dipanen (tak menunggu selamanya)."""
    import signal as _sig
    ok = True
    print("\n[Grup A: lockstep tahan galat filesystem]")
    fl = mod.fl
    engines = ["chromium", "firefox"]

    # (1) mkdtemp gagal (mis. /tmp penuh): tak ada Popen, tiap engine spawn_error.
    popened = []
    with mock.patch.object(mod.tempfile, "mkdtemp", side_effect=OSError(28, "No space left")), \
            mock.patch.object(mod.subprocess, "Popen", side_effect=lambda *a, **k: popened.append(a)):
        try:
            out = mod.run_parallel_workers("9.1", engines, [_FO_X], {"mod": "m"})
            err = None
        except OSError as e:
            out, err = {}, e
    ok &= check("setup lockstep gagal (mkdtemp OSError): tak melempar, tak ada worker, tiap "
                "engine spawn_error 'setup lockstep gagal'",
                err is None and popened == []
                and all((out.get(e) or {}).get("spawn_error", "").startswith("setup lockstep gagal")
                        and out[e]["result"] is None for e in engines))

    with tempfile.TemporaryDirectory() as td:
        lock, holders = Path(td) / "l.lock", Path(td) / "h"
        holders.mkdir()
        # (2) step_dir tak bisa ditulis -> LockstepBroken sesudah skenario; kunci & pemegang lepas.
        hook = mod.LockstepHook("chromium", engines, str(lock), str(holders),
                                str(Path(td) / "tak-ada"), parent_pid=None)
        raised = None
        try:
            with hook(0, _FO_X):
                pass
        except mod.LockstepBroken as e:
            raised = e
        fd = mod.bo_lock_try(lock, True)
        ok &= check("penanda step gagal ditulis -> LockstepBroken (BaseException, lolos dari "
                    "except Exception drive_engine); kunci BO & penanda pemegang dilepas",
                    raised is not None and not isinstance(raised, Exception)
                    and fd is not None and mod.lock_holders(holders) == [])
        if fd is not None:
            os.close(fd)
        ok &= check("step_mark/step_done: True bila tertulis, False bila gagal",
                    mod.step_mark(holders, "chromium", 0) is True
                    and mod.step_mark(Path(td) / "tak-ada", "chromium", 0) is False
                    and mod.step_done(holders, "chromium") is True
                    and mod.step_done(Path(td) / "tak-ada", "chromium") is False)

        # (3) worker_main: LockstepBroken -> exit 1 tanpa hasil, alasan di stderr.
        saved = (fl.RUN_ID, dict(fl._PROGRESS), mod.drive_engine, dict(fl._TIMING))
        try:
            d = Path(td) / "w"
            for sub in ("h", "s"):
                (d / sub).mkdir(parents=True)

            def broken(*a, **k):
                raise mod.LockstepBroken("penanda step 0 engine chromium gagal ditulis")
            mod.drive_engine = broken
            sp = {"version": "9.1", "engine": "chromium", "engines": engines,
                  "scenarios": [_FO_X], "ctx": {"fo": "f", "bo": "b", "mod": "m"},
                  "job_id": None, "run_id": "0123456789ab", "parent_pid": os.getpid(),
                  "progress_file": str(d / "p.log"), "slow_after": None,
                  "lock": str(d / "l.lock"), "holders_dir": str(d / "h"),
                  "step_dir": str(d / "s"), "screenshot_dir": None, "headed": False,
                  "result": str(d / "r.json")}
            (d / "spec.json").write_text(json.dumps(sp))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = mod.worker_main(str(d / "spec.json"))
            _sig.signal(_sig.SIGTERM, _sig.SIG_DFL)
            ok &= check("worker_main: LockstepBroken -> exit 1 tanpa hasil, alasan di stderr",
                        rc == 1 and not (d / "r.json").exists()
                        and "gagal ditulis" in err.getvalue())
        finally:
            fl.RUN_ID, mod.drive_engine = saved[0], saved[2]
            fl._PROGRESS.clear()
            fl._PROGRESS.update(saved[1])
            fl._TIMING.clear()
            fl._TIMING.update(saved[3])

        # (4) `.done` chromium gagal ditulis selagi firefox (worker nyata, tidur 60 s) hidup ->
        # firefox dipanen segera (rc SIGTERM, tanpa hasil), bukan ditunggu selamanya.
        sleeper = Path(td) / "sleeper.py"
        sleeper.write_text("import json, sys, time\n"
                           "spec = json.load(open(sys.argv[1]))\n"
                           "time.sleep(0 if spec['engine'] == 'chromium' else 60)\n")
        real_done = mod.step_done
        saved_cmd, saved_poll = mod.WORKER_CMD, mod.LOCKSTEP_POLL
        mod.WORKER_CMD, mod.LOCKSTEP_POLL = [sys.executable, str(sleeper)], 0.05
        try:
            with mock.patch.object(mod, "step_done",
                                   side_effect=lambda sd, e: False if e == "chromium"
                                   else real_done(sd, e)), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                t0 = time.monotonic()
                out = mod.run_parallel_workers("9.1", engines, [_FO_X], {"mod": "m"})
                dt = time.monotonic() - t0
        finally:
            mod.WORKER_CMD, mod.LOCKSTEP_POLL = saved_cmd, saved_poll
        ok &= check(".done gagal ditulis selagi worker lain hidup -> worker itu dipanen (SIGTERM), "
                    "tanpa hasil; run kembali cepat; alasan di stderr",
                    dt < 15 and out["firefox"]["rc"] == -_sig.SIGTERM
                    and out["firefox"]["result"] is None and out["chromium"]["rc"] == 0
                    and ".done chromium gagal ditulis" in err.getvalue())
    return ok


def test_cap7_worker_dispatch():
    """`--engine-worker <spec.json>` didispatch ke worker_main SEBELUM run_main_with_progress."""
    ok = True
    print("\n[CAP-7: dispatch --engine-worker]")
    seen = []
    with mock.patch.object(mod, "worker_main", lambda p: seen.append(("worker", p)) or 7), \
            mock.patch.object(mod.fl, "run_main_with_progress",
                              lambda fn: seen.append(("main", fn)) or 0), \
            contextlib.redirect_stderr(io.StringIO()):
        rc_w = mod._entry(["ps-e2e-run.py", "--engine-worker", "/x/chromium.spec.json"])
        rc_bad = mod._entry(["ps-e2e-run.py", "--engine-worker"])
        rc_m = mod._entry(["ps-e2e-run.py", "/m", "--versions", "9.1"])
    ok &= check("argv[1] --engine-worker -> worker_main(spec), tanpa run_main_with_progress (tanpa DONE)",
                rc_w == 7 and seen[0] == ("worker", "/x/chromium.spec.json"))
    ok &= check("--engine-worker tanpa path -> exit 2; argv lain -> run_main_with_progress(main)",
                rc_bad == 2 and rc_m == 0 and seen[1:] == [("main", mod.main)])
    src = MOD_PATH.read_text(encoding="utf-8")
    ok &= check("__main__ lewat _entry; WORKER_CMD default = [python, skrip ini, --engine-worker]",
                "sys.exit(_entry(sys.argv))" in src
                and mod.WORKER_CMD == [sys.executable, str(MOD_PATH.resolve()), "--engine-worker"])
    return ok


def test_cap7_worker_main_inprocess():
    """worker_main dalam proses: hasil atomik berkunci kontrak; JobStopped -> 143 tanpa hasil;
    ParentGone -> 1 tanpa hasil."""
    import signal as _sig
    ok = True
    print("\n[CAP-7: worker_main]")
    fl = mod.fl
    saved = (fl.RUN_ID, dict(fl._PROGRESS), mod.drive_engine, dict(fl._TIMING))
    saved_limits = dict(fl.CONTAINER_LIMITS["browser"])
    try:
        with tempfile.TemporaryDirectory() as td:
            def spec(name, drive):
                mod.drive_engine = drive
                d = Path(td) / name
                for sub in ("h", "s"):
                    (d / sub).mkdir(parents=True)
                sp = {"version": "9.1", "engine": "chromium", "engines": ["chromium"],
                      "scenarios": [_FO_X], "ctx": {"fo": "f", "bo": "b", "mod": "m"},
                      "job_id": None, "run_id": "0123456789ab", "parent_pid": os.getpid(),
                      "progress_file": str(d / "p.log"), "slow_after": None,
                      "lock": str(d / "l.lock"), "holders_dir": str(d / "h"),
                      "step_dir": str(d / "s"), "screenshot_dir": None, "headed": False,
                      "browser_limits": {"memory": "6g", "cpus": "2"},
                      "result": str(d / "r.json")}
                (d / "spec.json").write_text(json.dumps(sp))
                with contextlib.redirect_stderr(io.StringIO()):
                    rc = mod.worker_main(str(d / "spec.json"))
                _sig.signal(_sig.SIGTERM, _sig.SIG_DFL)
                return rc, d
            rc, d = spec("ok", _scripted_drive({}))
            res = json.loads((d / "r.json").read_text()) if (d / "r.json").exists() else {}
            log = (d / "p.log").read_text() if (d / "p.log").exists() else ""
            ok &= check("worker_main: hasil {engine, started_at, finished_at, result, scenario_spans, "
                        "timings}; timings memuat browser:<engine>; RUN_ID dari spec",
                        rc == 0 and set(res) == {"engine", "started_at", "finished_at", "result",
                                                 "scenario_spans", "timings"}
                        and res["started_at"] <= res["finished_at"]
                        and [t[0] for t in res["timings"]][-1] == "browser:chromium"
                        and set(res["scenario_spans"]) == {"x"} and fl.RUN_ID == "0123456789ab"
                        and (d / "s" / "chromium.0").exists())
            ok &= check("worker_main: the browser memory limit of the version process applies",
                        fl.CONTAINER_LIMITS["browser"]["memory"] == "6g")
            ok &= check("worker_main: baris log ke log versi (progress_attach, tanpa truncate), "
                        "tanpa DONE",
                        " START browser:chromium " in log and " DONE" not in log
                        and " v=9.1 " in log)
            ok &= check("read_worker_result: hasil worker terbaca; engine lain / rusak -> None",
                        mod.read_worker_result(d / "r.json", "chromium") is not None
                        and mod.read_worker_result(d / "r.json", "firefox") is None
                        and mod.read_worker_result(d / "spec.json", "chromium") is None
                        and mod.read_worker_result(d / "tak-ada.json", "chromium") is None)

            def stopped(*a, **k):
                raise fl.JobStopped()
            rc, d = spec("stop", stopped)
            ok &= check("worker JobStopped -> exit 143 tanpa hasil", rc == 143 and not (d / "r.json").exists())

            # SIGTERM nyata: yang pertama → JobStopped; yang kedua (reap proses versi) datang
            # saat cleanup (browser.close di finally) dan harus DIABAIKAN, bukan memotongnya.
            cleaned = []

            def sigterm_twice(*a, **k):
                try:
                    os.kill(os.getpid(), _sig.SIGTERM)
                    time.sleep(1)
                finally:
                    cleaned.append(_sig.getsignal(_sig.SIGTERM) == _sig.SIG_IGN)
                    os.kill(os.getpid(), _sig.SIGTERM)
                    cleaned.append(True)
            prev = _sig.getsignal(_sig.SIGTERM)
            try:
                rc, d = spec("stop2", sigterm_twice)
            finally:
                _sig.signal(_sig.SIGTERM, prev)
            ok &= check("worker: SIGTERM kedua saat cleanup diabaikan (cleanup tuntas, exit 143)",
                        rc == 143 and cleaned == [True, True]
                        and not (d / "r.json").exists())

            def gone(engine, scenarios, ctx, headed=False):
                raise mod.ParentGone()
            rc, d = spec("gone", gone)
            ok &= check("worker ParentGone -> exit 1 tanpa hasil", rc == 1 and not (d / "r.json").exists())
    finally:
        fl.CONTAINER_LIMITS["browser"] = saved_limits
        fl.RUN_ID = saved[0]
        fl._PROGRESS.clear()
        fl._PROGRESS.update(saved[1])
        mod.drive_engine = saved[2]
        fl._TIMING.clear()
        fl._TIMING.update(saved[3])
    return ok


_WRAPPER = r'''
import importlib.util, json, os, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("ps_e2e_run", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.fl.JOB_REGISTRY = Path(os.environ["PSM_TEST_REGISTRY"])
plan = json.loads(os.environ["PSM_TEST_PLAN"])


def drive(engine, scenarios, ctx, headed=False):
    hook = ctx["scenario_hook"]
    out = []
    for k, sc in enumerate(scenarios):
        with hook(k, sc):
            if plan.get("crash") == [engine, k]:
                os._exit(1)
            time.sleep(plan["sleep"][sc["name"]])
        out.append({"name": sc["name"], "source": sc.get("source", "x"),
                    "results": [{"action": "goto", "ok": True, "conclusive": True,
                                 "message": "", "location": "", "step": 0}],
                    "console_errors": [], "screenshots": [ctx.get("screenshot_dir")]})
    return {"browser": engine, "scenarios": out, "launch_error": None, "bo_authed": True}


mod.drive_engine = drive
sys.exit(mod.worker_main(sys.argv[2]))
'''
REAL_RUN_PARALLEL_WORKERS = mod.run_parallel_workers


def _spawn_run(td, plan, scenarios):
    """Satu versi 2 engine lewat run_one_version + run_parallel_workers ASLI: worker = subproses
    wrapper (WORKER_CMD) yang memanggil worker_main asli dgn drive_engine tiruan."""
    fl = mod.fl
    td = Path(td)
    wrapper = td / "wrapper.py"
    wrapper.write_text(_WRAPPER, encoding="utf-8")
    workdirs = []
    real_mkdtemp = tempfile.mkdtemp

    def rec_mkdtemp(*a, **k):
        p = real_mkdtemp(*a, **k)
        workdirs.append(p)
        return p
    saved = (mod.WORKER_CMD, fl.LOCK_DIR, dict(fl._JOB), dict(fl._PROGRESS))
    env = {"PSM_TEST_REGISTRY": str(td / "reg"), "PSM_TEST_PLAN": json.dumps(plan)}
    log = td / "m-e2e-9.1.progress.log"
    try:
        mod.WORKER_CMD = [sys.executable, str(wrapper), str(MOD_PATH)]
        fl.LOCK_DIR = td / "locks"
        fl._JOB["id"] = "m-e2e-1200-abcd"
        fl.progress_init(str(log))
        t0 = time.monotonic()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(mod.tempfile, "mkdtemp", rec_mkdtemp), \
                _infra(mod_over={"run_parallel_workers": REAL_RUN_PARALLEL_WORKERS}), \
                contextlib.redirect_stderr(io.StringIO()):
            r = _rov(["chromium", "firefox"], scenarios, screenshot_dir=str(td / "shots"))
        took = time.monotonic() - t0
    finally:
        mod.WORKER_CMD, fl.LOCK_DIR = saved[0], saved[1]
        fl._JOB.clear()
        fl._JOB.update(saved[2])
        fl._PROGRESS.clear()
        fl._PROGRESS.update(saved[3])
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return r, lines, workdirs, took


def _overlap(a, b):
    return max(a[0], b[0]) < min(a[1], b[1])


def test_cap7_worker_spawn():
    """AC1 + lockstep nyata: worker = subproses sungguhan (wrapper WORKER_CMD → worker_main asli),
    kunci flock & penanda step nyata. Skenario FO-only >= 5 x LOCKSTEP_POLL."""
    ok = True
    print("\n[CAP-7: worker subproses nyata — AC1, kunci, barrier, crash]")
    fo1 = {"name": "fo1", "source": "fo1.json", "steps": [{"action": "goto", "area": "fo", "path": "/"}]}
    fo2 = {"name": "fo2", "source": "fo2.json", "steps": [{"action": "goto", "area": "fo", "path": "/a"}]}
    scen = [mod.universal_smoke(), fo1, fo2]
    fo_sleep = 5 * mod.LOCKSTEP_POLL + 0.1
    plan = {"sleep": {"psm-universal-smoke": 1.0, "fo1": fo_sleep, "fo2": fo_sleep}}
    with tempfile.TemporaryDirectory() as td:
        r, lines, workdirs, _ = _spawn_run(td, plan, scen)
        ch, ff = r["cells"]["chromium"], r["cells"]["firefox"]
        st = [_utc_us(c["started_at"]) for c in (ch, ff)]
        fi = [_utc_us(c["finished_at"]) for c in (ch, ff)]
        ok &= check("AC1: kedua sel parallel di bawah satu boot_id, worker-stamped, "
                    "max(started_at) < min(finished_at)",
                    r["browser_mode"] == "parallel" and r["boot_id"] == mod.fl.RUN_ID
                    and all(st + fi) and max(st) < min(fi))
        ok &= check("AC1: tanpa temuan, kedua sel pass, exit 0, tanpa pass sekuensial",
                    _state(r, "chromium") == _state(r, "firefox") == "pass" and _rc(r) == 0
                    and not any(k.startswith(("rerun-seq", "reset-")) for k in
                                set(r["boot_phases"]) | _phase_set(ch) | _phase_set(ff)))
        sp = {e: r["cells"][e]["scenario_spans"] for e in ("chromium", "firefox")}
        ok &= check("span FO-only overlap lintas engine (LOCK_SH); span skenario BO tak pernah overlap",
                    _overlap(sp["chromium"]["fo1"], sp["firefox"]["fo1"])
                    and _overlap(sp["chromium"]["fo2"], sp["firefox"]["fo2"])
                    and not _overlap(sp["chromium"]["psm-universal-smoke"],
                                     sp["firefox"]["psm-universal-smoke"]))
        names = ["psm-universal-smoke", "fo1", "fo2"]
        ok &= check("lockstep: tiap span step k+1 mulai sesudah tiap span step k selesai",
                    all(min(sp[e][names[k + 1]][0] for e in sp) >= max(sp[e][names[k]][1] for e in sp)
                        for k in range(2)))
        waits = _phase_set(ch) | _phase_set(ff)
        ok &= check("fase lock-wait:<engine> & barrier-wait:<engine> worker dicatat ulang ke sel",
                    any(k.startswith("lock-wait:") for k in waits)
                    and any(k.startswith("barrier-wait:") for k in waits)
                    and all(k.split(":", 1)[1].split("#")[0] == e
                            for e, c in (("chromium", ch), ("firefox", ff)) for k in _phase_set(c)))
        wl = [ln for ln in lines if f"pid={mod.fl.OWNER_PID} " not in ln]
        ok &= check("baris worker ke log versi: job/run sama, fase bernama engine, tanpa DONE",
                    any(" START browser:chromium " in ln for ln in wl)
                    and any(" START browser:firefox " in ln for ln in wl)
                    and any(" START lock-wait:" in ln for ln in wl)
                    and any(" START barrier-wait:" in ln for ln in wl)
                    and all("job=m-e2e-1200-abcd" in ln and f" run={mod.fl.RUN_ID} " in ln
                            for ln in wl)
                    and not any(" DONE" in ln for ln in lines))
        shots = Path(td) / "shots" / "9.1"
        ok &= check("screenshot worker di <shots>/<ver>/<engine> (ctx sendiri)",
                    (shots / "chromium").is_dir() and (shots / "firefox").is_dir()
                    and ch["screenshots"][0] == str(shots / "chromium"))
        locks = Path(td) / "locks"
        ok &= check("sesudah semua worker keluar: file kunci, folder pemegang & step, folder kerja dihapus",
                    workdirs and not any(Path(w).exists() for w in workdirs)
                    and not list(locks.glob("m-e2e-1200-abcd-9.1*")))

    plan_crash = dict(plan, crash=["firefox", 1])
    with tempfile.TemporaryDirectory() as td:
        r, _, _, took = _spawn_run(td, plan_crash, scen)
        ff = r["cells"]["firefox"]
        ok &= check("Worker crash nyata: firefox exit 1 tanpa hasil -> crash, rc di browser_notes",
                    mod.cell_state(r, "firefox")["reason"] == "crash"
                    and any("exit code 1" in n for n in ff["browser_notes"]))
        ok &= check("Worker crash nyata: chromium tak terganggu, barrier tak menggantung, exit 1",
                    _state(r, "chromium") == "pass" and took < 30 and _rc(r) == 1
                    and not list((Path(td) / "locks").glob("m-e2e-1200-abcd-9.1*")))
    return ok


# ---------------------------------------------------------------------------
# CAP-4: prasyarat `requires`, urutan jalan Kahn, seleksi --scenarios, stempel scenario_set
# ---------------------------------------------------------------------------
_ABSENT = object()
# Korpus spec nyata (salinan modules/bankwire/tests/e2e repo psm) DIBUNDEL bersama test: suite
# ini ikut terpasang ke tiap project lewat install-psm, dan di sana `modules/bankwire` tak ada —
# membaca path repo membuat test_cap4_* gagal di setiap project (CI pytest project merah).
_BANKWIRE_E2E = Path(__file__).resolve().parent / "fixtures" / "bankwire-e2e"


def _expected_run(bw, seed_name):
    """Nama yang DIHARAPKAN ter-drive untuk seed `seed_name` — DIHITUNG dari hasil discovery,
    BUKAN daftar nama telanjang (pin telanjang membusuk tiap spec bankwire bertambah).

    Aturan `select_scenarios` (docstring `ps-e2e-run.py`): seed + `requires` transitifnya;
    seed TANPA kunci `requires` (discovery: `requires is None`) juga menarik tiap spec sah
    ber-nama-file lebih kecil — aturan itu HANYA untuk seed; `requires: []` yang ditulis
    eksplisit berarti "tanpa prasyarat", bukan kunci absen. Urutan keluaran = urutan jalan
    `bw`. `bw` = hasil `discover_scenarios` (tiap dict punya `name`, `source`, `requires`).
    """
    by = {s["name"]: s for s in bw}
    src = {s["name"]: s["source"] for s in bw}
    keep, frontier = set(), [seed_name]
    if seed_name in by and by[seed_name]["requires"] is None:
        frontier += [m for m, o in src.items() if o < src[seed_name]]
    while frontier:
        n = frontier.pop()
        if n in keep or n not in by:
            continue
        keep.add(n)
        frontier += list(by[n]["requires"] or [])
    return [s["name"] for s in bw if s["name"] in keep]


def _sp(name=None, requires=_ABSENT, expect=True):
    """Spec minimal: goto FO (+ expect_no_fatal bila `expect`); `name`/`requires` hanya bila diberi."""
    d = {}
    if name is not None:
        d["name"] = name
    if requires is not _ABSENT:
        d["requires"] = requires
    d["steps"] = [{"action": "goto", "area": "fo", "path": "/"}]
    if expect:
        d["steps"].append({"action": "expect_no_fatal"})
    return d


def _disc(specs):
    """discover_scenarios atas folder module temp (bukan repo git). `specs` = {file: dict|str}."""
    with tempfile.TemporaryDirectory() as td:
        e2e = Path(td) / "m" / "tests" / "e2e"
        e2e.mkdir(parents=True)
        for fname, body in specs.items():
            if isinstance(body, bytes):
                (e2e / fname).write_bytes(body)
                continue
            (e2e / fname).write_text(body if isinstance(body, str) else json.dumps(body),
                                     encoding="utf-8")
        return mod.discover_scenarios(Path(td) / "m")


def _names(found):
    return [s["name"] for s in found]


def _bankwire_specs():
    return {f.name: json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(_BANKWIRE_E2E.glob("*.json"))}


def test_step_problems():
    ok = True
    print("\n[Spec lint: isi langkah dicek sebelum boot (step_problems)]")
    ok &= check("STEP_KEYS menutup tepat SUPPORTED_ACTIONS",
                set(mod.STEP_KEYS) == set(mod.SUPPORTED_ACTIONS))
    sp = mod.step_problems
    ok &= check("langkah sah bankwire-like -> []",
                sp({"action": "goto", "area": "bo", "path": "/index.php"}) == []
                and sp({"action": "fill", "selector": "#a", "value": "{browser}-x"}) == []
                and sp({"action": "wait_for_text", "text": "ok", "timeout_ms": 5000}) == []
                and sp({"action": "expect_no_fatal", "note": "komentar"}) == [])
    ok &= check("fill value '' sah (mengosongkan field)",
                sp({"action": "fill", "selector": "#a", "value": ""}) == [])
    ok &= check("goto tanpa path/url sah (base area)", sp({"action": "goto", "area": "fo"}) == [])
    r = sp({"action": "expect_visible", "selecter": "#a"})
    ok &= check("kunci salah ketik -> kunci tak dikenal + selector wajib",
                any("kunci tak dikenal (selecter" in x for x in r)
                and any("`selector` wajib" in x for x in r))
    ok &= check("kunci milik aksi lain (text pada expect_visible) ditolak",
                any("kunci tak dikenal (text" in x
                    for x in sp({"action": "expect_visible", "selector": "#a", "text": "x"})))
    ok &= check("expect_text text kosong ditolak (cocok dgn halaman mana pun)",
                sp({"action": "expect_text", "text": ""}) == ["`text` kosong"])
    ok &= check("select value kosong ditolak",
                sp({"action": "select", "selector": "#c", "value": ""}) == ["`value` kosong"])
    ok &= check("selector bukan string ditolak",
                sp({"action": "click", "selector": 3}) == ["`selector` wajib (string)"])
    ok &= check("area 'FO' (terbaca BO) ditolak",
                any("`area` 'FO'" in x for x in sp({"action": "goto", "area": "FO", "path": "/"})))
    ok &= check("path tanpa '/' ditolak",
                any("diawali '/'" in x for x in sp({"action": "goto", "path": "index.php"})))
    ok &= check("path + url bersamaan ditolak",
                any("bersamaan" in x for x in sp({"action": "goto", "path": "/", "url": "{fo}/"})))
    for bad in ("5", 0, True, 1.5):
        ok &= check(f"timeout_ms {bad!r} ditolak",
                    any("timeout_ms" in x for x in sp({"action": "wait_for_text", "text": "a",
                                                        "timeout_ms": bad})))
    ok &= check("placeholder tak dikenal di text ditolak",
                any("{module}" in x for x in sp({"action": "expect_text", "text": "{module} ok"})))
    ok &= check("placeholder di selector ditolak (tak disubstitusi)",
                any("selector tak disubstitusi" in x
                    for x in sp({"action": "click", "selector": "#{mod}-btn"})))
    ok &= check("placeholder sah di path/url/text/value lolos",
                sp({"action": "goto", "url": "{bo}/x?m={mod}"}) == []
                and sp({"action": "expect_text", "text": "{browser} {fo}"}) == [])
    # Integrasi discover_scenarios: satu catatan per file, semua langkah cacat disebut, spec gugur
    good = {"name": "g", "steps": [{"action": "goto", "path": "/"},
                                   {"action": "expect_text", "text": "x"}]}
    bad = {"name": "b", "steps": [{"action": "goto", "path": "/"},
                                  {"action": "click"},
                                  {"action": "expect_text", "txt": "x"}]}
    found, notes = _disc({"good.json": good, "bad.json": bad})
    ok &= check("spec cacat dilewati, spec sah tetap jalan", _names(found) == ["g"])
    ok &= check("satu catatan menyebut langkah 1 dan 2",
                len(notes) == 1 and notes[0].startswith("bad.json: langkah 1 (click)")
                and "langkah 2 (expect_text)" in notes[0] and notes[0].endswith("— dilewati"))
    found, notes = _disc({"a.json": _sp(requires=["b"]), "bad.json": bad})
    ok &= check("spec yang requires spec cacat ikut dilewati (prasyarat dilewati)",
                found == [] and any("prasyarat dilewati (b)" in n for n in notes))
    found, notes = _disc(_bankwire_specs())
    ok &= check("spec bankwire lolos tanpa catatan",
                notes == [] and len(found) == len(_bankwire_specs()))
    return ok


class _TimeoutClickPage(FakePage):
    """Klik gagal `fail_first` kali pertama dengan timeout Playwright.

    Memisahkan aksi interaksi yang DIULANG (retry) dari yang sekali coba, dan membuat
    `no_retry: true` bisa dibuktikan: klik submit hanya boleh dicoba sekali, karena
    timeout bisa datang SESUDAH POST mendarat.
    """
    def __init__(self, fail_first=1, exc=None, **kw):
        super().__init__(**kw)
        self._fail_first = fail_first
        self._exc = exc or TimeoutError("Timeout 60000ms exceeded")
        self.clicks = 0

    def click(self, sel, force=False, **kw):
        self.clicks += 1
        self.log.append(("click", sel, True) if force else ("click", sel))
        if self.clicks <= self._fail_first:
            raise self._exc
        if self._url_after_click is not None:
            self.url = self._url_after_click


def test_browser_slow_after():
    """Ambang SLOW fase browser sebanding jumlah skenario (min. ambang umum) dan benar-benar
    dipasang di ketiga titik `fl.phase(f"browser:...")`."""
    ok = True
    print("\n[Ambang SLOW fase browser]")
    base = mod.fl.PROGRESS_SLOW_AFTER
    ok &= check("browser_slow_after: 14 skenario = 420 dtk; sedikit skenario tetap >= ambang umum",
                mod.browser_slow_after(14) == 14 * mod.E2E_SLOW_PER_SCENARIO == 420
                and mod.browser_slow_after(1) == base and mod.browser_slow_after(0) == base)
    src = Path(mod.__file__).read_text(encoding="utf-8")
    sites = [src[m.start():m.start() + 220]
             for m in re.finditer(r'fl\.phase\(f"browser:\{engine\}"', src)]
    ok &= check("ketiga fase browser memasang slow_after=browser_slow_after(...)",
                len(sites) == 3
                and all("slow_after=browser_slow_after(len(scenarios))" in x for x in sites))
    return ok


def test_cascade_skip():
    """Aksi penggerak yang gagal memotong sisa skenario (tanpa menunggu timeout tiap langkah);
    assertion & goto yang gagal TIDAK memotong. Kunci (skenario, step, aksi) langkah yang
    dilewati tetap utuh untuk rekonsiliasi rerun paralel."""
    ok = True
    print("\n[Potong rentetan: penggerak gagal -> sisa langkah dilewati]")
    steps = [{"action": "goto", "area": "fo", "path": "/a"},
             {"action": "fill", "selector": "#phone", "value": "1"},
             {"action": "click", "selector": "#save"},
             {"action": "expect_text", "text": "successful"},
             {"action": "goto", "area": "fo", "path": "/b"}]
    pg = FakePage(raise_on={"fill"})
    r = mod.run_steps(pg, steps, _ctx())
    skipped = r[2:]
    ok &= check("fill gagal = satu kegagalan konklusif di langkah 1",
                r[1]["action"] == "fill" and not r[1]["ok"] and r[1]["conclusive"]
                and r[1]["step"] == 1)
    ok &= check("sisa langkah dilewati: tak konklusif, pesan menyebut prasyarat, step & aksi utuh",
                [(x["step"], x["action"]) for x in skipped]
                == [(2, "click"), (3, "expect_text"), (4, "goto")]
                and all(not x["ok"] and not x["conclusive"]
                        and x["message"] == "dilewati: prasyarat langkah 1 (fill) gagal"
                        for x in skipped))
    ok &= check("langkah yang dilewati TIDAK dieksekusi (tak ada click / goto kedua)",
                not any(e[0] == "click" for e in pg.log)
                and [e for e in pg.log if e[0] == "goto"] == [("goto", "http://fo/a")])
    findings, inc = mod.assemble_findings("9.1", [{"browser": "chromium", "scenarios": [
        {"name": "s", "source": "spec", "results": r}]}])
    ok &= check("hanya satu temuan (akar), turunannya ke kanal inconclusive ber-step",
                [(f["step"], f["action"]) for f in findings] == [(1, "fill")]
                and [(i["step"], i["action"]) for i in inc] == [(2, "click"), (3, "expect_text"),
                                                              (4, "goto")])

    pg = FakePage()
    r = mod.run_steps(pg, [{"action": "expect_text", "text": "tak-ada"},
                           {"action": "click", "selector": "#next"}], _ctx())
    ok &= check("assertion gagal TIDAK memotong: langkah berikutnya tetap dieksekusi",
                not r[0]["ok"] and r[1]["ok"] and ("click", "#next") in pg.log)

    pg = FakePage(status=500)
    r = mod.run_steps(pg, [{"action": "goto", "area": "fo", "path": "/x"},
                           {"action": "expect_no_fatal"}], _ctx())
    ok &= check("goto 500 TIDAK memotong: expect_no_fatal sesudahnya tetap menilai (konklusif)",
                not r[0]["ok"] and r[1]["action"] == "expect_no_fatal"
                and not r[1]["ok"] and r[1]["conclusive"]
                and not r[1]["message"].startswith("dilewati"))

    pg = FakePage(raise_on={"click"})
    r = mod.run_steps(pg, [{"action": "click_optional", "selector": "#tok"},
                           {"action": "fill", "selector": "#f", "value": "v"}], _ctx())
    ok &= check("click_optional yang elemennya ADA tapi kliknya gagal juga memotong",
                not r[0]["ok"] and r[1]["message"] == "dilewati: prasyarat langkah 0 (click_optional) gagal"
                and not any(e[0] == "fill" for e in pg.log))
    return ok


def test_ported_actions():
    """Aksi & kunci yang dipulihkan ke harness (click_force, hover, press, expect_attached,
    expect_html/expect_no_html, console_error_mark, `no_retry`) — langkah yang tak dikenal
    DILEWATI diam-diam, jadi tiap satu diuji, bukan cuma diterima tabel."""
    ok = True
    print("\n[Aksi hasil port: retry interaksi, attached, markup, baseline console]")

    # (1) retry interaksi + jejaknya di laporan
    pg = _TimeoutClickPage(fail_first=1)
    r = mod.run_steps(pg, [{"action": "click", "selector": "#save"}], _ctx())
    got = _by_action(r, "click")[0]
    ok &= check("click timeout -> dicoba lagi dan lulus, '(coba=2)' tercatat",
                got["ok"] and got["conclusive"] and "coba=2" in got["message"] and pg.clicks == 2)
    pg = _TimeoutClickPage(fail_first=9)
    r = mod.run_steps(pg, [{"action": "click", "selector": "#save"}], _ctx())
    got = _by_action(r, "click")[0]
    ok &= check("click timeout terus -> merah, jumlah percobaan terlihat",
                not got["ok"] and pg.clicks == mod.INTERACTION_MAX_ATTEMPTS)
    pg = _TimeoutClickPage(fail_first=9)
    r = mod.run_steps(pg, [{"action": "click", "selector": "#save", "no_retry": True}], _ctx())
    got = _by_action(r, "click")[0]
    ok &= check("no_retry: true -> SATU percobaan, form tak terkirim dua kali",
                not got["ok"] and pg.clicks == 1)
    pg = _TimeoutClickPage(fail_first=9, exc=LookupError("no node"))
    r = mod.run_steps(pg, [{"action": "click", "selector": "#x"}], _ctx())
    ok &= check("bukan timeout (selector salah) -> tak diulang",
                not _by_action(r, "click")[0]["ok"] and pg.clicks == 1)
    ok &= check("step_problems: no_retry bool sah, string ditolak",
                mod.step_problems({"action": "click", "selector": "#a", "no_retry": True}) == []
                and any("no_retry" in x for x in mod.step_problems(
                    {"action": "click", "selector": "#a", "no_retry": "yes"})))
    ok &= check("press wajib value (nama tombol)",
                any("`value` wajib" in x for x in mod.step_problems({"action": "press"})))

    # (2) click_force / hover / press benar-benar mencapai permukaan Playwright-nya
    pg = FakePage()
    mod.run_steps(pg, [{"action": "click_force", "selector": "#switch"}], _ctx())
    ok &= check("click_force -> page.click(force=True)",
                ("click", "#switch", True) in pg.log)
    pg = FakePage()
    r = mod.run_steps(pg, [{"action": "hover", "selector": "article.p"}], _ctx())
    ok &= check("hover -> page.hover(selector)",
                _by_action(r, "hover")[0]["ok"] and ("hover", "article.p") in pg.log)
    pg = FakePage()
    r = mod.run_steps(pg, [{"action": "press", "value": "Escape"}], _ctx())
    ok &= check("press tanpa selector -> page.keyboard.press",
                _by_action(r, "press")[0]["ok"] and ("keyboard_press", "Escape") in pg.log)
    pg = FakePage()
    mod.run_steps(pg, [{"action": "press", "selector": "#modal", "value": "Escape"}], _ctx())
    ok &= check("press ber-selector -> locator.press",
                ("locator_press", "#modal", "Escape") in pg.log)

    # (3) expect_attached: menegakkan TERPASANG, bukan terlihat (bentuk penuhnya diuji di
    #     test_aksi_attached_value_no_text; di sini cukup kasus jBox dari project asal port ini)
    pg = FakePage(visible=False, loc_count=1)
    r = mod.run_steps(pg, [{"action": "expect_attached", "selector": "div.jBox", "timeout_ms": 50}],
                      _ctx())
    got = _by_action(r, "expect_attached")[0]
    ok &= check("expect_attached lulus tanpa elemen terlihat (ada di DOM)", got["ok"])
    pg = FakePage(visible=False, loc_count=0)
    r = mod.run_steps(pg, [{"action": "expect_attached", "selector": "div.jBox",
                            "timeout_ms": 50}], _ctx())
    got = _by_action(r, "expect_attached")[0]
    ok &= check("expect_attached gagal -> MERAH konklusif (bukan dilewati)",
                not got["ok"] and got["conclusive"])

    # (4) expect_html / expect_no_html menilai body MENTAH
    pg = FakePage(raw_body='<html><link href="jBox.min.css"><body>ok</body></html>')
    r = mod.run_steps(pg, [{"action": "goto", "area": "bo", "path": "/index.php"},
                           {"action": "expect_html", "text": "jBox.min.css"},
                           {"action": "expect_no_html", "text": "jBox.min.js"}], _wired(pg))
    ok &= check("expect_html/expect_no_html atas markup mentah",
                _by_action(r, "expect_html")[0]["ok"]
                and _by_action(r, "expect_no_html")[0]["ok"])
    pg = FakePage(raw_body='<html><script src="jBox.min.js"></script><body>ok</body></html>')
    r = mod.run_steps(pg, [{"action": "goto", "area": "bo", "path": "/index.php"},
                           {"action": "expect_html", "text": "jBox.min.css"}], _wired(pg))
    got = _by_action(r, "expect_html")[0]
    ok &= check("expect_html markup absent -> merah konklusif",
                not got["ok"] and got["conclusive"])
    pg = FakePage(raw_body=None)
    r = mod.run_steps(pg, [{"action": "goto", "area": "bo", "path": "/index.php"},
                           {"action": "expect_no_html", "text": "x"}], _wired(pg))
    got = _by_action(r, "expect_no_html")[0]
    ok &= check("tanpa body mentah -> TAK menilai (bukan lulus diam-diam)",
                not got["ok"] and not got["conclusive"])

    # (5) console_error_mark = titik nol expect_no_console_error
    sink = [{"type": "error", "text": "derau pra-kondisi"}]
    ctx = {**_ctx(True), "console_sink": sink}
    r = mod.run_steps(FakePage(), [{"action": "console_error_mark"},
                                   {"action": "expect_no_console_error"}], ctx)
    ok &= check("console_error_mark -> error sebelumnya tak dihitung",
                _by_action(r, "console_error_mark")[0]["ok"]
                and _by_action(r, "expect_no_console_error")[0]["ok"])
    ctx = {**_ctx(True), "console_sink": [{"type": "error", "text": "derau"}]}
    r = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}], ctx)
    ok &= check("tanpa mark, error tetap dihitung (mark bukan hiasan)",
                not _by_action(r, "expect_no_console_error")[0]["ok"])
    long_err = ("TypeError: Cannot read properties of undefined (reading 'slidesPerView') "
                "at initCarousel (carousel.js:42) " + "x" * 300)
    ctx = {**_ctx(True), "console_sink": [{"type": "error", "text": long_err}]}
    r = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}], ctx)
    msg = _by_action(r, "expect_no_console_error")[0]["message"]
    ok &= check("cuplikan error console cukup panjang untuk penyebabnya, tapi tetap dibatasi",
                "slidesPerView" in msg and "initCarousel" in msg
                and long_err[:mod.CONSOLE_SAMPLE_CHARS] in msg
                and long_err[:mod.CONSOLE_SAMPLE_CHARS + 1] not in msg)
    r = mod.run_steps(FakePage(), [{"action": "console_error_mark"}], _ctx())
    got = _by_action(r, "console_error_mark")[0]
    ok &= check("console_error_mark tanpa penangkap console -> TAK menilai",
                not got["ok"] and not got["conclusive"])

    # (6) tabel aksi & kunci tetap sinkron, assertion baru ikut terhitung
    ok &= check("expect_attached/expect_html/expect_no_html ikut ASSERT_ACTIONS",
                all(a in mod.ASSERT_ACTIONS for a in ("expect_attached", "expect_html",
                                                      "expect_no_html")))
    ok &= check("aksi non-assertion tak masuk ASSERT_ACTIONS",
                not any(a in mod.ASSERT_ACTIONS for a in ("click_force", "hover", "press",
                                                          "console_error_mark")))
    ok &= check("expect_html/expect_no_html konklusif tanpa login BO",
                all(a in mod.SESSION_INDEPENDENT_ACTIONS for a in ("expect_html", "expect_no_html")))
    return ok


def test_pointer_upload_request():
    """`pointer`, `upload` and `expect_no_request` (from the carousel project): shape is checked
    before boot, behaviour here."""
    ok = True
    print("\n[pointer, upload, expect_no_request]")
    sp = mod.step_problems
    ok &= check("pointer: click, drag past the edge and hover are valid",
                sp({"action": "pointer", "selector": ".a", "points": [[50, 50]]}) == []
                and sp({"action": "pointer", "selector": ".a", "points": [[90, 50], [-20, 50.5]]}) == []
                and sp({"action": "pointer", "selector": ".a", "points": [[5, 5]], "press": False}) == [])
    ok &= check("pointer: missing, empty, malformed, out-of-range and boolean points are rejected",
                all(any("points" in x for x in sp({"action": "pointer", "selector": ".a", **p}))
                    for p in ({}, {"points": []}, {"points": [50, 50]}, {"points": [[50]]},
                              {"points": [[50, 151]]}, {"points": [[True, 5]]}, {"points": "50,50"})))
    ok &= check("pointer: press must be a boolean",
                any("press" in x for x in sp({"action": "pointer", "selector": ".a",
                                              "points": [[1, 1]], "press": "no"})))
    ok &= check("upload: an empty file clears the field, a missing key is rejected",
                sp({"action": "upload", "selector": "#f", "file": ""}) == []
                and any("file" in x for x in sp({"action": "upload", "selector": "#f"})))
    ok &= check("expect_no_request: text is required and not empty",
                sp({"action": "expect_no_request", "text": "three.js"}) == []
                and sp({"action": "expect_no_request", "text": ""}) != [])
    ok &= check("expect_no_request is an assertion, pointer and upload are drivers",
                "expect_no_request" in mod.ASSERT_ACTIONS
                and not {"pointer", "upload"} & set(mod.ASSERT_ACTIONS)
                and {"pointer", "upload"} <= set(mod.CASCADE_ACTIONS))

    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td) / "m"
        (mdir / "tests" / "e2e").mkdir(parents=True)
        (mdir / "a.png").write_text("x")
        (Path(td) / "outside.png").write_text("x")
        for name, file in (("good", "a.png"), ("clear", ""), ("gone", "b.png"), ("outside", "../outside.png")):
            (mdir / "tests" / "e2e" / f"{name}.json").write_text(json.dumps(
                {"name": name, "steps": [{"action": "upload", "selector": "#f", "file": file}]}))
        found, notes = mod.discover_scenarios(mdir)
        files = {sc["name"]: sc["steps"][0]["file"] for sc in found}
        ok &= check("upload: file resolved inside the module; missing and outside files skip the spec",
                    files == {"good": str((mdir / "a.png").resolve()), "clear": ""}
                    and [n.split(".json")[0] for n in notes if "tak ada di folder module" in n]
                    == ["gone", "outside"])

    class _PtrPage(FakePage):
        def __init__(self, box=True, **kw):
            super().__init__(**kw)
            page = self
            rect = {"x": 100, "y": 200, "width": 200, "height": 50} if box else None
            self.mouse = mock.Mock(
                move=lambda x, y, steps=1: page.log.append(("move", x, y)),
                down=lambda: page.log.append(("down",)), up=lambda: page.log.append(("up",)))
            self._loc = mock.Mock(first=mock.Mock(bounding_box=lambda: rect))

        def locator(self, sel):
            return self._loc

        def set_input_files(self, sel, files):
            self.log.append(("files", sel, files))

        def wait_for_load_state(self, *a, **kw):
            pass

    def run(page, step, **ctx):
        return _by_action(mod.run_steps(page, [step], {**_ctx(), **ctx}), step["action"])[0]

    def mouse(page):
        return [x for x in page.log if x[0] in ("move", "down", "up")]
    pg = _PtrPage()
    got = run(pg, {"action": "pointer", "selector": ".a", "points": [[50, 50]]})
    ok &= check("pointer: one point = click at that percentage of the box",
                got["ok"] and mouse(pg) == [("move", 200, 225), ("down",), ("up",)])
    pg = _PtrPage()
    run(pg, {"action": "pointer", "selector": ".a", "points": [[0, 0], [150, 100]]})
    ok &= check("pointer: more points = drag with the button held",
                mouse(pg) == [("move", 100, 200), ("down",), ("move", 400, 250), ("up",)])
    pg = _PtrPage()
    run(pg, {"action": "pointer", "selector": ".a", "points": [[0, 0], [100, 100]], "press": False})
    ok &= check("pointer: press false never presses", not {("down",), ("up",)} & set(mouse(pg)))
    ok &= check("pointer: an element without a box fails",
                not run(_PtrPage(box=False), {"action": "pointer", "selector": ".a", "points": [[1, 1]]})["ok"])
    pg = _PtrPage()
    run(pg, {"action": "upload", "selector": "#f", "file": "/m/a.png"})
    run(pg, {"action": "upload", "selector": "#f", "file": ""})
    ok &= check("upload: sets the file, then clears it",
                [x for x in pg.log if x[0] == "files"] == [("files", "#f", "/m/a.png"), ("files", "#f", [])])
    sink = ["http://s/three.js", "http://s/app.js"]
    step = {"action": "expect_no_request", "text": "three.js"}
    bad, good = run(_PtrPage(), step, request_sink=sink), run(_PtrPage(), step, request_sink=sink, request_base=1)
    ok &= check("expect_no_request: a request since the last goto fails conclusively, an older one does not",
                not bad["ok"] and bad["conclusive"] and "three.js" in bad["message"] and good["ok"])
    got = run(_PtrPage(), step)
    ok &= check("expect_no_request without a request log: not conclusive",
                not got["ok"] and not got["conclusive"])
    return ok


def test_viewport_actions():
    """`viewport` mengubah ukuran halaman; `expect_no_overflow` menegaskan tak ada scroll
    horizontal di selector atau dokumen. Bentuknya dicek sebelum boot, perilakunya di sini."""
    ok = True
    print("\n[Aksi viewport & expect_no_overflow]")

    class _VpPage(FakePage):
        def __init__(self, dims=(375, 375), **kw):
            super().__init__(**kw)
            self._dims = dims

        def set_viewport_size(self, size):
            self.log.append(("viewport", size["width"], size["height"]))

        def evaluate(self, script, arg=None):
            self.log.append(("evaluate", arg))
            return None if self._dims is None else list(self._dims)

    sp = mod.step_problems
    ok &= check("viewport 375x812 sah", sp({"action": "viewport", "width": 375, "height": 812}) == [])
    ok &= check("viewport width string ditolak",
                any("width" in x for x in sp({"action": "viewport", "width": "375", "height": 812})))
    ok &= check("viewport di luar 200..4000 ditolak",
                any("height" in x for x in sp({"action": "viewport", "width": 375, "height": 5000}))
                and any("width" in x for x in sp({"action": "viewport", "width": 100, "height": 800})))
    ok &= check("viewport bool ditolak",
                any("width" in x for x in sp({"action": "viewport", "width": True, "height": 800})))
    ok &= check("viewport tanpa height ditolak",
                any("height" in x for x in sp({"action": "viewport", "width": 375})))
    ok &= check("expect_no_overflow tanpa selector sah",
                sp({"action": "expect_no_overflow"}) == []
                and sp({"action": "expect_no_overflow", "selector": ".a", "timeout_ms": 50}) == [])
    ok &= check("expect_no_overflow kunci asing ditolak",
                any("tak dikenal" in x for x in sp({"action": "expect_no_overflow", "text": "x"})))

    pg = _VpPage()
    r = mod.run_steps(pg, [{"action": "viewport", "width": 375, "height": 812}], _ctx())
    got = _by_action(r, "viewport")[0]
    ok &= check("viewport -> page.set_viewport_size, lulus konklusif",
                got["ok"] and got["conclusive"] and ("viewport", 375, 812) in pg.log)
    pg = _VpPage(dims=(375, 375))
    r = mod.run_steps(pg, [{"action": "expect_no_overflow", "timeout_ms": 50}], _ctx())
    got = _by_action(r, "expect_no_overflow")[0]
    ok &= check("tanpa overflow -> lulus, dokumen diukur (arg None)",
                got["ok"] and ("evaluate", None) in pg.log)
    pg = _VpPage(dims=(376, 375))
    r = mod.run_steps(pg, [{"action": "expect_no_overflow", "selector": ".stl-root",
                            "timeout_ms": 50}], _ctx())
    ok &= check("selisih 1px (pembulatan) -> lulus", _by_action(r, "expect_no_overflow")[0]["ok"])
    pg = _VpPage(dims=(420, 375))
    r = mod.run_steps(pg, [{"action": "expect_no_overflow", "selector": ".stl-root",
                            "timeout_ms": 50}], _ctx())
    got = _by_action(r, "expect_no_overflow")[0]
    ok &= check("overflow -> merah konklusif, ukuran di pesan",
                not got["ok"] and got["conclusive"] and "420" in got["message"]
                and ("evaluate", ".stl-root") in pg.log)
    pg = _VpPage(dims=None)
    r = mod.run_steps(pg, [{"action": "expect_no_overflow", "selector": ".nope",
                            "timeout_ms": 50}], _ctx())
    got = _by_action(r, "expect_no_overflow")[0]
    ok &= check("selector tak cocok -> merah, bukan lulus",
                not got["ok"] and "tak cocok" in got["message"])
    ok &= check("expect_no_overflow ikut ASSERT_ACTIONS, viewport tidak",
                "expect_no_overflow" in mod.ASSERT_ACTIONS and "viewport" not in mod.ASSERT_ACTIONS)
    ok &= check("viewport ikut CASCADE_ACTIONS", "viewport" in mod.CASCADE_ACTIONS)

    # Halaman dipakai bersama semua skenario satu engine: ukuran dari `viewport` skenario
    # sebelumnya tak boleh bocor ke skenario berikutnya (patch carousel 2026-12-19).
    class _SizedPage(FakePage):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.viewport_size = {"width": 1280, "height": 720}

        def set_viewport_size(self, size):
            self.viewport_size = dict(size)
            self.log.append(("viewport", size["width"], size["height"]))

    seen = []
    real_run_steps = mod.run_steps

    def spy(page, steps, ctx):
        seen.append((ctx.get("scenario"), dict(page.viewport_size)))
        return real_run_steps(page, steps, ctx)
    scs = [{"name": "hp", "source": "hp.json",
            "steps": [{"action": "viewport", "width": 375, "height": 812}]},
           {"name": "desktop", "source": "desktop.json", "steps": [{"action": "screenshot"}]}]
    pg = _SizedPage()
    with mock.patch.object(mod, "run_steps", spy):
        mod._drive_page(_FakeBrowser(pg), "chromium", scs, dict(_ctx(), nav_timeout=1000))
    ok &= check("viewport skenario sebelumnya direset ke ukuran awal sebelum skenario berikutnya",
                seen == [("hp", {"width": 1280, "height": 720}),
                         ("desktop", {"width": 1280, "height": 720})])
    pg = FakePage()   # tanpa viewport_size (mis. no_viewport) -> tak ada reset, tak crash
    with mock.patch.object(mod, "run_steps", real_run_steps):
        out, _a = mod._drive_page(_FakeBrowser(pg), "chromium", scs[1:], dict(_ctx(), nav_timeout=1000))
    ok &= check("halaman tanpa viewport_size -> skenario tetap jalan tanpa reset",
                len(out) == 1 and not any(e[0] == "viewport" for e in pg.log))
    return ok


def test_leave_page_between_scenarios():
    """The page of the previous scenario is left before the next one plants its data."""
    ok = True
    print("\n[page left between scenarios]")
    log = []

    class _Shared(FakePage):
        viewport_size = {"width": 1280, "height": 720}

        def goto(self, url):
            log.append(("goto", url))
            if url == "about:blank" and self._handlers.get("console"):
                # what the browser still had to say about the old page arrives during this call
                self._handlers["console"](type("M", (), {
                    "type": "error", "text": "late 404 of the old page",
                    "location": {"url": "http://localhost:8000/old.png"}})())
            return super().goto(url)

        def set_viewport_size(self, size):
            self.viewport_size = dict(size)
            log.append(("viewport", size["width"]))

    def given(_shop, entries):
        log.append(("given", entries[0]))
        return []
    scs = [{"name": "one", "source": "one.json",
            "steps": [{"action": "goto", "path": "/a"},
                      {"action": "viewport", "width": 375, "height": 812}]},
           {"name": "two", "source": "two.json", "given": ["UPDATE x"],
            "steps": [{"action": "reset_console_baseline"}, {"action": "goto", "path": "/b"},
                      {"action": "expect_no_console_error"}]},
           {"name": "inherits", "source": "three.json", "steps": [{"action": "screenshot"},
                                                                  {"action": "goto", "path": "/c"}]}]
    with mock.patch.object(mod, "apply_given", given):
        out, _a = mod._drive_page(_FakeBrowser(_Shared()), "chromium", scs,
                                  dict(_ctx(), nav_timeout=1000))
    urls = [x[1].rsplit("/", 1)[-1] if x[0] == "goto" else x for x in log]
    ok &= check("order: old page left, viewport reset, `given`, then the goto of the scenario",
                urls == ["a", ("viewport", 375), "about:blank", ("viewport", 1280),
                         ("given", "UPDATE x"), "b", "c"])
    ok &= check("a late console error of the old page is not charged to the next scenario",
                out[1]["console_errors"] == [] and out[1]["results"][-1]["ok"] is True)
    ok &= check("a scenario that does not begin with goto keeps the page it inherits",
                urls.count("about:blank") == 1)

    class _Dead(FakePage):
        def goto(self, url):
            if url == "about:blank":
                raise RuntimeError("page crashed")
            return super().goto(url)
    out, _a = mod._drive_page(_FakeBrowser(_Dead()), "chromium", scs[:1] * 2,
                              dict(_ctx(), nav_timeout=1000))
    ok &= check("leaving fails -> the scenario still runs and reports for itself", len(out) == 2)
    return ok


def test_goto_expected_status():
    """`goto.status`: the status the page must answer; a requested 5xx is not a finding."""
    ok = True
    print("\n[goto.status]")
    sp = mod.step_problems
    ok &= check("shape: integer 100..599 only",
                sp({"action": "goto", "path": "/x", "status": 503}) == []
                and all(sp({"action": "goto", "path": "/x", "status": bad})
                        for bad in ("503", 99, 600, True, 503.0)))

    def drive(status, asked=None, sink=None, raw="<html><body>closed</body></html>", retries=None):
        pg = StatusSeqPage([status] if isinstance(status, int) else status, raw_body=raw)
        ctx = _wired(pg)
        step = {"action": "goto", "path": "/x"}
        if asked is not None:
            step["status"] = asked
        if retries is not None:
            step["retries"] = retries
        ctx.update(console_sink=sink if sink is not None else [], console_base=0)
        r = mod.run_steps(pg, [step, {"action": "expect_no_fatal"},
                               {"action": "expect_no_console_error"}], ctx)
        return [x["ok"] for x in r], r, pg
    url = mod._resolve_url({"path": "/x"}, _ctx(), "fo")
    noise = {"type": "error", "scope": "page", "source": url,
             "text": "Failed to load resource: the server responded with a status of 503 ()"}
    ok &= check("503 without `status` stays a finding (goto and expect_no_fatal)",
                drive(503)[0][:2] == [False, False])
    oks, r, _pg = drive(503, 503, [dict(noise)])
    ok &= check("503 asked for: goto, expect_no_fatal and the browser's own status line pass",
                oks == [True, True, True] and "diminta 503" in r[0]["message"])
    ok &= check("any other answer fails, 200 included",
                drive(200, 503)[0][0] is False and drive(500, 503)[0][:2] == [False, False])
    ok &= check("asked 404 against 200 fails, against 404 passes",
                drive(200, 404)[0][0] is False and drive(404, 404)[0][0] is True)
    ok &= check("a fatal in the body of the requested 503 is still a finding",
                drive(503, 503, raw="<b>Fatal error</b>: Uncaught Error: x in y.php")[0][1] is False)
    ok &= check("other console errors of that page still block, also a 503 of another address",
                drive(503, 503, [dict(noise, text="TypeError x")])[0][2] is False
                and drive(503, 503, [dict(noise, source=url + "/ajax")])[0][2] is False)
    ok &= check("retries stop at the requested status", drive([503, 200], 503, retries=3)[2].gotos == 1)
    # the next goto without `status` judges normally again
    pg = StatusSeqPage([503, 503])
    r = mod.run_steps(pg, [{"action": "goto", "path": "/x", "status": 503},
                           {"action": "goto", "path": "/y"}, {"action": "expect_no_fatal"}], _wired(pg))
    ok &= check("`status` holds for its own goto only", [x["ok"] for x in r] == [True, False, False])
    return ok


def test_cap4_discover():
    ok = True
    print("\n[CAP-4: discover_scenarios — requires, urutan Kahn, catatan]")
    # Reverse file order: a requires b -> b jalan sebelum a
    found, notes = _disc({"a.json": _sp(requires=["b"]), "b.json": _sp()})
    ok &= check("Reverse file order: b sebelum a, tanpa catatan",
                _names(found) == ["b", "a"] and notes == [])
    ok &= check("dict skenario membawa requires (None bila kunci absen, else daftar bersih)",
                found[0]["requires"] is None and found[1]["requires"] == ["b"])
    # Tanpa requires di mana pun = urutan nama file seperti dulu
    found, _ = _disc({"z.json": _sp(), "m.json": _sp(), "b.json": _sp()})
    ok &= check("tanpa requires: urutan nama file", _names(found) == ["b", "m", "z"])
    # Run order 'No requires' row
    found, notes = _disc({"a.json": _sp(requires=["c"]), "b.json": _sp(),
                          "c.json": _sp(requires=[])})
    ok &= check("run order a->c, b tanpa kunci, c []: b, c, a", _names(found) == ["b", "c", "a"]
                and notes == [])
    # Pembersihan: smoke no-op, duplikat diringkas (urutan deklarasi)
    found, notes = _disc({"a.json": _sp(requires=["psm-universal-smoke", "c", "b", "c"]),
                          "b.json": _sp(), "c.json": _sp()})
    ok &= check("requires dibersihkan: smoke dibuang, duplikat diringkas, urutan deklarasi",
                found[-1]["name"] == "a" and found[-1]["requires"] == ["c", "b"] and notes == [])

    # Spec bukan UTF-8 (mis. UTF-16 ber-BOM) = gagal parse per-file, bukan crash discover
    found, notes = _disc({"u.json": b"\xff\xfe{\x00}\x00", "b.json": _sp()})
    ok &= check("file bukan UTF-8 -> dilewati dengan catatan gagal parse, sisanya jalan",
                _names(found) == ["b"] and len(notes) == 1
                and notes[0].startswith("u.json: gagal parse"))

    # --- Invalid requires: tiap jenis, catatan per spec ---
    found, notes = _disc({"a.json": _sp(requires="b"), "b.json": _sp(),
                          "n.json": _sp(requires=None), "i.json": _sp(requires=["b", 3])})
    ok &= check("requires bukan list / null / list ber-non-string -> dilewati (cek 2)",
                _names(found) == ["b"]
                and notes == ["a.json: requires bukan list string — dilewati",
                              "i.json: requires bukan list string — dilewati",
                              "n.json: requires bukan list string — dilewati"])
    found, notes = _disc({"s.json": _sp(requires=["ghost1", "s", "ghost2", ""]), "t.json": _sp()})
    ok &= check("satu spec: dua entri hilang + diri sendiri + '' -> SATU catatan cek (2) menyebut "
                "semuanya (repr, urutan requires)",
                _names(found) == ["t"] and notes == [
                    "s.json: requires menyebut spec yang tak ada atau dirinya sendiri "
                    "('ghost1', 's', 'ghost2', '') — dilewati"])
    found, notes = _disc({"a.json": _sp(requires=["b"]), "b.json": _sp(requires=["a"]),
                          "c.json": _sp()})
    ok &= check("siklus dua spec: keduanya dilewati, catatan menyebut siklus (urut nama file)",
                _names(found) == ["c"] and notes == [
                    "a.json: bagian dari siklus requires (a.json, b.json) — dilewati",
                    "b.json: bagian dari siklus requires (a.json, b.json) — dilewati"])
    found, notes = _disc({"x.json": _sp(name="dup"), "y.json": _sp(name="dup"),
                          "z.json": _sp(requires=["dup"])})
    ok &= check("nama ganda: SATU catatan cek (1) menyebut semua file; dependennya cek (4)",
                found == [] and notes == [
                    "x.json, y.json: nama 'dup' dipakai lebih dari satu spec — dilewati",
                    "z.json: prasyarat dilewati (dup) — dilewati"])
    found, notes = _disc({"a.json": _sp(requires=["ghost"]), "b.json": _sp(requires=["a"]),
                          "c.json": _sp(requires=["b"]), "d.json": _sp()})
    ok &= check("dependen spec yang dilewati: dilewati transitif (cek 4), masing-masing satu catatan",
                _names(found) == ["d"] and notes == [
                    "a.json: requires menyebut spec yang tak ada atau dirinya sendiri ('ghost') "
                    "— dilewati",
                    "b.json: prasyarat dilewati (a) — dilewati",
                    "c.json: prasyarat dilewati (b) — dilewati"])
    # no-expect + requires tak sah: hanya catatan skip
    found, notes = _disc({"h.json": _sp(requires=["ghost"], expect=False)})
    ok &= check("spec tanpa expect_* ber-requires tak sah: HANYA catatan skip-nya",
                found == [] and len(notes) == 1 and "requires menyebut" in notes[0])
    found, notes = _disc({"h.json": _sp(expect=False), "a.json": _sp(requires=["h"])})
    ok &= check("spec tanpa expect_* yang lolos: catatan expect_* tetap, di slot urutan file",
                _names(found) == ["h", "a"] and len(notes) == 1
                and notes[0].startswith("h.json: tak ada aksi expect_*"))
    # anggota siklus yang juga mensyaratkan spec cek-(2) -> catatan siklus
    found, notes = _disc({"a.json": _sp(requires=["b", "z"]), "b.json": _sp(requires=["a"]),
                          "z.json": _sp(requires=["ghost"])})
    ok &= check("anggota siklus yang juga mensyaratkan spec cek-(2): dapat catatan siklus",
                found == [] and notes == [
                    "z.json: requires menyebut spec yang tak ada atau dirinya sendiri ('ghost') "
                    "— dilewati",
                    "a.json: bagian dari siklus requires (a.json, b.json) — dilewati",
                    "b.json: bagian dari siklus requires (a.json, b.json) — dilewati"])
    # dua prasyarat dilewati: keduanya disebut, urutan requires
    found, notes = _disc({"p.json": _sp(requires=["ghost"]), "q.json": "{rusak",
                          "s.json": _sp(requires=["q", "p"])})
    ok &= check("dua prasyarat dilewati: keduanya disebut dlm urutan requires",
                found == [] and notes[-1] == "s.json: prasyarat dilewati (q, p) — dilewati")
    # dua siklus berselang: a<->c, b<->d -> catatan urut file a, b, c, d
    found, notes = _disc({"a.json": _sp(requires=["c"]), "b.json": _sp(requires=["d"]),
                          "c.json": _sp(requires=["a"]), "d.json": _sp(requires=["b"])})
    ok &= check("dua siklus berselang: catatan urut file a, b, c, d",
                found == [] and [n.split(":")[0] for n in notes]
                == ["a.json", "b.json", "c.json", "d.json"]
                and "(a.json, c.json)" in notes[0] and "(b.json, d.json)" in notes[1])
    # entri = stem spec lain yang name-nya beda -> cek (2)
    found, notes = _disc({"foo.json": _sp(name="real"), "a.json": _sp(requires=["foo"])})
    ok &= check("entri requires = stem spec lain ber-name beda -> catatan cek (2)",
                _names(found) == ["real"] and notes == [
                    "a.json: requires menyebut spec yang tak ada atau dirinya sendiri ('foo') "
                    "— dilewati"])
    # tabrakan cek (1): foo.json tanpa name vs bar.json name foo
    found, notes = _disc({"foo.json": _sp(), "bar.json": _sp(name="foo")})
    ok &= check("cek (1): stem foo.json vs bar.json ber-name foo bertabrakan",
                found == [] and notes == [
                    "bar.json, foo.json: nama 'foo' dipakai lebih dari satu spec — dilewati"])
    # name tak sah (bukan string tak kosong) = stem
    found, _ = _disc({"k.json": _sp(name=""), "l.json": {"name": 5, **_sp()}})
    ok &= check("name kosong / bukan string -> nama efektif = stem", _names(found) == ["k", "l"])
    # requires smoke, padahal file lain bernama psm-universal-smoke
    found, notes = _disc({"a.json": _sp(requires=["psm-universal-smoke"]),
                          "s.json": _sp(name="psm-universal-smoke")})
    ok &= check("requires [smoke] sementara file lain bernama smoke: dependen bertahan, file itu "
                "dapat catatan cek (1)",
                _names(found) == ["a"] and found[0]["requires"] == [] and notes == [
                    "s.json: nama 'psm-universal-smoke' dicadangkan untuk smoke universal "
                    "— dilewati"])
    # file JSON non-objek (list) disebut lewat stem -> cek (4), tak crash
    found, notes = _disc({"lst.json": "[1, 2]", "a.json": _sp(requires=["lst"])})
    ok &= check("file non-objek (list) disebut lewat stem: catatan cek (4), tak crash",
                found == [] and notes[-1] == "a.json: prasyarat dilewati (lst) — dilewati"
                and notes[0].startswith("lst.json: tak ada 'steps' list"))
    # urutan grup catatan: per-file, (1), (2), (3), (4)
    found, notes = _disc({"a1.json": _sp(requires=["c1", "c2"]), "c1.json": _sp(requires=["c2"]),
                          "c2.json": _sp(requires=["c1"]), "d1.json": _sp(name="dup"),
                          "d2.json": _sp(name="dup"), "e.json": _sp(requires=5),
                          "z.json": "{rusak"})
    ok &= check("urutan grup catatan: per-file, (1), (2), (3), (4)",
                [n.split(":")[0] for n in notes]
                == ["z.json", "d1.json, d2.json", "e.json", "c1.json", "c2.json", "a1.json"]
                and notes[-1] == "a1.json: prasyarat dilewati (c1, c2) — dilewati")

    # --- Bankwire real spec: salinan polos (bukan git) -> tanpa catatan, urutan hari ini ---
    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td) / "bankwire"
        import shutil as _sh
        _sh.copytree(_BANKWIRE_E2E, mdir / "tests" / "e2e")
        found, notes = mod.discover_scenarios(mdir)
    ok &= check("bankwire asli: tanpa catatan, urutan sumber = urutan nama file",
                notes == [] and [s["source"] for s in found]
                == sorted(f.name for f in _BANKWIRE_E2E.glob("*.json")))
    # Kontrak yang JAGA di sini = tiap langkah spec nyata sah menurut skema runner
    # (aksi ∈ SUPPORTED_ACTIONS, kunci ⊆ STEP_KEYS[aksi]). Dulu ini pinned ke daftar
    # `requires` per file — kontrak yang sudah mati: nol spec bankwire memakai `requires`,
    # jadi pin itu hanya busuk tiap folder uji bertambah, tanpa menangkap apa pun.
    ok &= check("bankwire asli: tiap langkah sah (aksi ∈ SUPPORTED_ACTIONS, kunci ⊆ skema)",
                all(s["action"] in mod.SUPPORTED_ACTIONS and not mod.step_problems(s)
                    for sk in found for s in sk["steps"]))
    return ok


def test_cap4_select():
    ok = True
    print("\n[CAP-4: select_scenarios — seed, prasyarat, fallback]")
    found, _ = _disc({"a.json": _sp(requires=["c"]), "b.json": _sp(), "c.json": _sp(requires=[])})
    sel, why = mod.select_scenarios(found, "b")
    ok &= check("No requires: seed b (tanpa kunci) -> [b, c, a], tanpa fallback",
                _names(sel) == ["b", "c", "a"] and why is None)
    found2, _ = _disc({"a.json": _sp(requires=["c"]), "b.json": _sp(), "c.json": _sp()})
    sel, why = mod.select_scenarios(found2, "a")
    ok &= check("aturan kunci-absen hanya utk seed: seed a, c (tanpa kunci) tertarik -> [c, a]",
                _names(sel) == ["c", "a"] and why is None)
    # AC (b): X ber-requires -> X + requires transitif, disaring dari urutan jalan
    fx, _ = _disc({"a-x.json": _sp(name="X", requires=["P"]), "p.json": _sp(name="P",
                                                                             requires=["Q"]),
                   "q.json": _sp(name="Q", requires=[]), "r.json": _sp(name="R", requires=[])})
    sel, why = mod.select_scenarios(fx, "X")
    ok &= check("AC (b): select = X + requires transitif, tiap prasyarat mendahului X",
                _names(sel) == ["Q", "P", "X"] and why is None
                and [s for s in fx if s["name"] in {"Q", "P", "X"}] == sel)
    with _infra():
        r = _rov(["chromium"], [mod.universal_smoke()] + sel, scenario_set="partial")
    c = r["cells"]["chromium"]
    ok &= check("AC (b): sel dicap partial, scenarios_run = smoke + daftar itu",
                c["scenario_set"] == "partial"
                and c["scenarios_run"] == ["psm-universal-smoke", "Q", "P", "X"])
    # seed dgn spasi & duplikat & fragmen kosong
    sel, why = mod.select_scenarios(fx, " R , ,R,")
    ok &= check("seed di-strip, fragmen kosong dibuang, duplikat diringkas", _names(sel) == ["R"]
                and why is None)
    sel, why = mod.select_scenarios(fx, "psm-universal-smoke")
    ok &= check("seed smoke saja -> ([], None)", sel == [] and why is None)
    sel, why = mod.select_scenarios(fx, "psm-universal-smoke,ghost")
    ok &= check("seed smoke,ghost -> fallback, alasan hanya 'ghost'",
                sel == fx and why == "unknown: 'ghost'")
    sel, why = mod.select_scenarios(fx, " , ")
    ok &= check("seed kosong sesudah strip -> fallback empty seed", sel == fx and why == "empty seed")
    sel, why = mod.select_scenarios(fx, "g1,X,g2")
    ok &= check("fallback menyebut tiap fragmen tak cocok, urutan seed, repr",
                why == "unknown: 'g1', 'g2'")
    bw, _ = _disc(_bankwire_specs())
    daun = next((s["name"] for s in bw if not s["requires"]), None)
    sel, why = mod.select_scenarios(bw, daun)
    ok &= check("Leaf seed bankwire: daun (tanpa requires) terpilih, tanpa fallback, "
                "closure = aturan nama-file-lebih-kecil",
                daun is not None and why is None and _names(sel) == _expected_run(bw, daun))
    sel, why = mod.select_scenarios(bw, "bo-setup-country")
    ok &= check("seed = stem bankwire (name beda) -> fallback unknown",
                sel == bw and why == "unknown: 'bo-setup-country'")
    return ok


def test_cap4_main():
    ok = True
    print("\n[CAP-4: main --scenarios — seleksi, fallback, scenario_set, scenario_sources]")
    plan = _write_cells({"9.1": {"chromium": "pass"}})
    v = ["--versions", "9.1"]

    def run(seed_argv, specs):
        calls = []
        with mock.patch.object(mod.fl, "progress", lambda *a: calls.append(a)):
            rc, data, seen = _main(v + seed_argv, plan=plan, specs=specs)
        sel_calls = [c for c in calls if len(c) > 1 and c[1] == "select-scenarios"]
        return rc, data, seen, sel_calls

    bw = _bankwire_specs()
    # `bw` = dict {nama file: JSON} (masukan `run()`); yang DIHITUNG = daftar hasil
    # discovery, jadi harapan seleksi diturunkan dari runner, bukan dari angka telanjang.
    bw_found, _ = _disc(bw)
    rc, data, seen, sel = run(["--scenarios", "bankwire-checkout-with-bank"], bw)
    seed = "bankwire-checkout-with-bank"
    exp = _expected_run(bw_found, seed)
    ok &= check("Bankwire seed: scenarios_run = smoke + closure seed (urutan jalan), partial",
                seen["names"] == ["psm-universal-smoke"] + exp
                and seen["scenario_set"] == "partial" and sel == [])
    ok &= check("scenario_sources run partial = smoke + sumber spec yang di-drive (urutan jalan)",
                data["scenario_sources"] == ["builtin:psm-universal-smoke"]
                + [s["source"] for s in bw_found if s["name"] in set(exp)])
    daun_main = next((s["name"] for s in bw_found if not s["requires"]), None)
    rc, data, seen, sel = run(["--scenarios", daun_main], bw)
    ok &= check("Leaf seed: smoke + daun itu (closure nama-file), partial",
                seen["names"] == ["psm-universal-smoke"] + _expected_run(bw_found, daun_main)
                and seen["scenario_set"] == "partial")
    rc, data, seen, sel = run([], bw)
    ok &= check("tanpa --scenarios: set penuh, full, tanpa log select-scenarios",
                len(seen["names"]) == len(bw_found) + 1 and seen["scenario_set"] == "full"
                and sel == [] and "select-scenarios" not in seen["stderr"]
                and len(data["scenario_sources"]) == len(bw_found) + 1)
    nr = {"a.json": _sp(requires=["c"]), "b.json": _sp(), "c.json": _sp(requires=[])}
    rc, data, seen, sel = run(["--scenarios", "b"], nr)
    ok &= check("No requires (main): scenarios_run smoke, b, c, a = urutan run penuh, full",
                seen["names"] == ["psm-universal-smoke", "b", "c", "a"]
                and seen["scenario_set"] == "full" and sel == [])
    rc, data, seen, sel = run(["--scenarios", "ghost"], nr)
    ok &= check("Unknown seed: set penuh, full, SATU baris log kemajuan, alasan juga di stderr",
                seen["names"] == ["psm-universal-smoke", "b", "c", "a"]
                and seen["scenario_set"] == "full"
                and sel == [("END", "select-scenarios", "fallback-full: unknown: 'ghost'")]
                and seen["stderr"].count("fallback-full: unknown: 'ghost'") == 1)
    ok &= check("alasan fallback tak pernah masuk scenario_notes",
                seen["notes"] == [] and data["scenario_notes"] == [])
    rc, data, seen, sel = run(["--scenarios=bo-setup-country"], bw)
    ok &= check("seed = stem bankwire bo-setup-country: fallback unknown, full",
                seen["scenario_set"] == "full" and len(seen["names"]) == len(bw_found) + 1
                and len(sel) == 1 and "unknown: 'bo-setup-country'" in sel[0][2])
    rc, data, seen, sel = run(["--scenarios=gh\nost"], nr)
    ok &= check("fragmen ber-\\n: tepat satu panggilan select-scenarios, detail repr, tanpa \\n/\\r",
                len(sel) == 1 and "'gh\\nost'" in sel[0][2]
                and "\n" not in sel[0][2] and "\r" not in sel[0][2])
    rc, data, seen, sel = run(["--scenarios=psm-universal-smoke,ghost"], nr)
    ok &= check("seed smoke,ghost: fallback, alasan hanya 'ghost'",
                seen["scenario_set"] == "full"
                and sel == [("END", "select-scenarios", "fallback-full: unknown: 'ghost'")])
    rc, data, seen, sel = run(["--scenarios="], nr)
    ok &= check("--scenarios= (kosong): fallback empty seed, set penuh, full",
                seen["scenario_set"] == "full" and len(seen["names"]) == 4
                and sel == [("END", "select-scenarios", "fallback-full: empty seed")])
    rc, data, seen, sel = run(["--scenarios", "psm-universal-smoke"], nr)
    ok &= check("Smoke only seed (ada spec sah): smoke saja, partial",
                seen["names"] == ["psm-universal-smoke"] and seen["scenario_set"] == "partial"
                and sel == [] and data["scenario_sources"] == ["builtin:psm-universal-smoke"])
    rc, data, seen, sel = run(["--scenarios", "psm-universal-smoke"], {})
    ok &= check("Smoke only seed (tanpa spec sah): smoke saja, full",
                seen["names"] == ["psm-universal-smoke"] and seen["scenario_set"] == "full")
    return ok


def test_cap4_stamping():
    ok = True
    print("\n[CAP-4: stempel scenario_set di tiap jenis sel _new_cell; not-run tetap null]")

    def stamped(r):
        return {e: c.get("scenario_set") for e, c in r["cells"].items()}

    with _infra():
        r = _rov(["chromium", "firefox"], scenario_set="partial")
    ok &= check("di-drive (paralel): kedua sel partial",
                stamped(r) == {"chromium": "partial", "firefox": "partial"})
    with _infra():
        r = _rov(["chromium"])
    ok &= check("default (tanpa keyword): full", stamped(r) == {"chromium": "full"})

    def _bad_install(*a, **k):
        with mod.fl.phase("install"):
            return {"ok": False}, None
    with _infra(mod_over={"install_module": _bad_install}):
        r = _rov(["chromium", "firefox"], scenario_set="partial")
    ok &= check("install gagal: partial", set(stamped(r).values()) == {"partial"})

    def _unhealthy(*a, **k):
        with mod.fl.phase("wait-healthy"):
            return False, "unhealthy"
    with _infra(fl_over={"wait_healthy": _unhealthy}):
        r = _rov(["chromium"], scenario_set="partial")
    ok &= check("boot gagal: partial", stamped(r) == {"chromium": "partial"})
    with _infra(mod_over={"drive_engine": _page_drive({}, {"firefox": "binary hilang"})}):
        r = _rov(["chromium", "firefox"], scenario_set="partial", sequential_browsers=True)
    ok &= check("launch error: partial", r["cells"]["firefox"]["launch_error"] == "binary hilang"
                and stamped(r)["firefox"] == "partial")
    scen = [mod.universal_smoke(), _FO_X, _BO_CFG]
    with _infra(mod_over={"drive_engine": _scripted_drive({}),
                          "run_parallel_workers": _emulated_workers({"firefox"})}), \
            contextlib.redirect_stderr(io.StringIO()):
        r = _rov(["chromium", "firefox"], scen, scenario_set="partial")
    ok &= check("worker crash: partial", r["cells"]["firefox"]["reason"] == "crash"
                and stamped(r)["firefox"] == "partial")
    with _infra(fl_over={"_exec": _exec_stub({"reset-db"})},
                mod_over={"drive_engine": _scripted_drive({})}), \
            contextlib.redirect_stderr(io.StringIO()):
        r = _rov(["chromium", "firefox"], scen, scenario_set="partial", sequential_browsers=True)
    ok &= check("sequential-reset: partial", r["cells"]["firefox"]["reason"] == "sequential-reset"
                and stamped(r)["firefox"] == "partial")
    with _infra(fl_over={"_exec": _exec_stub({"reset-db"})},
                mod_over={"drive_engine": _scripted_drive(
                    {("chromium", "first"): {"fail": {("x", 1)}}})}), \
            contextlib.redirect_stderr(io.StringIO()):
        r = _rov(["chromium", "firefox"], scen, scenario_set="partial")
    ok &= check("parallel-unconfirmed: partial",
                r["cells"]["chromium"]["reason"] == "parallel-unconfirmed"
                and stamped(r) == {"chromium": "partial", "firefox": "partial"})
    with _infra(mod_over={"drive_engine": _scripted_drive(
            {("chromium", "first"): {"fail": {("x", 1)}}})}), \
            contextlib.redirect_stderr(io.StringIO()):
        r = _rov(["chromium", "firefox"], scen, scenario_set="partial", sequential_browsers=True)
    ok &= check("sel not-run tetap scenario_set null pada run partial",
                r["cells"]["firefox"]["state"] == "not-run"
                and stamped(r) == {"chromium": "partial", "firefox": None})
    return ok


# ---------------------------------------------------------------------------
# CAP-5: container warm — flag anak, warm_requested, keeper, iterasi
# ---------------------------------------------------------------------------
_WID = "m-e2e-warm-1200-abcd"
_TOKEN = "a1b2c3d4e5f6a7b8"


def _warm_cli(argv, with_o=True, playwright=True, cfg=None):
    """main() dgn runner keeper/iterasi/dingin diganti perekam. Return (rc, runner terpanggil)."""
    called = []
    saved = (mod.playwright_available, mod.fl.docker_available, mod.browser_available,
             mod.run_one_version, mod.fl.job_start, mod.keeper_main, mod.run_warm_iteration)
    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td) / "m"
        mdir.mkdir()
        cfgp = Path(td) / "cfg.json"
        cfgp.write_text(json.dumps(cfg or {}))
        full = [str(mdir)] + [a.replace("{cfg}", str(cfgp)) for a in argv]
        if with_o:
            full += ["-o", str(Path(td) / "o.json")]
        try:
            mod.playwright_available = lambda: playwright
            mod.fl.docker_available = lambda: True
            mod.browser_available = lambda e, headed=False: True
            mod.fl.job_start = lambda *a, **k: True
            mod.run_one_version = lambda *a, **k: (called.append("cold"), {
                "errors": [], "install": {"ok": True}, "cells": {}, "pass": False})[1]
            mod.keeper_main = lambda *a, **k: (called.append("keeper"), 0)[1]
            mod.run_warm_iteration = lambda *a, **k: (called.append("iter"), {
                "errors": [], "install": {"ok": True}, "cells": {}, "pass": False})[1]
            with contextlib.redirect_stderr(io.StringIO()):
                rc = mod.main(full)
        finally:
            (mod.playwright_available, mod.fl.docker_available, mod.browser_available,
             mod.run_one_version, mod.fl.job_start, mod.keeper_main,
             mod.run_warm_iteration) = saved
    return rc, called


def test_cap5_input_errors():
    """Bad input (anak): tiap kombinasi flag warm yang dilarang = exit 2, tak ada runner jalan."""
    ok = True
    print("\n[CAP-5: input error flag warm anak]")
    keep = ["--versions", "9.1", "--keep-warm", "--job-id", _WID, "--warm-owner", _TOKEN,
            "--warm-ttl", "60"]
    use = ["--versions", "9.1", "--engines", "chromium", "--use-warm", _WID]
    rc, called = _warm_cli(keep, playwright=False)
    ok &= check("kontrol: --keep-warm sah -> keeper jalan (walau Playwright absen: cabang "
                "keeper sebelum cek Playwright)", rc == 0 and called == ["keeper"])
    rc, called = _warm_cli(use)
    ok &= check("kontrol: --use-warm sah -> iterasi jalan", called == ["iter"])

    def drop(argv, flag, n=2):
        i = argv.index(flag)
        return argv[:i] + argv[i + n:]
    keep_cases = (
        ("--keep-warm 2 versi", ["--versions", "8.1,9.1"] + keep[2:], True),
        ("--keep-warm tanpa --job-id", drop(keep, "--job-id"), True),
        ("--keep-warm tanpa --warm-owner", drop(keep, "--warm-owner"), True),
        ("--keep-warm tanpa -o", keep, False),
        ("--keep-warm tanpa --warm-ttl", drop(keep, "--warm-ttl"), True),
        ("--keep-warm --warm-ttl 0", drop(keep, "--warm-ttl") + ["--warm-ttl", "0"], True),
        ("--keep-warm --warm-ttl x", drop(keep, "--warm-ttl") + ["--warm-ttl", "x"], True),
        ("--keep-warm --warm-ttl 1.5", drop(keep, "--warm-ttl") + ["--warm-ttl", "1.5"], True),
        ("--keep-warm --engines", keep + ["--engines", "chromium"], True),
        ("--keep-warm --scenarios", keep + ["--scenarios", "a"], True),
        ("--keep-warm --progress-append", keep + ["--progress-append"], True),
        ("--keep-warm --sequential-browsers", keep + ["--sequential-browsers"], True),
        ("--keep-warm --use-warm", keep + ["--use-warm", _WID], True),
        ("--keep-warm --warm-owner huruf besar", drop(keep, "--warm-owner")
         + ["--warm-owner", "A1B2C3D4E5F6A7B8"], True),
        ("--keep-warm --warm-owner 15 karakter", drop(keep, "--warm-owner")
         + ["--warm-owner", _TOKEN[:15]], True),
    )
    use_cases = (
        ("--use-warm 2 versi", ["--versions", "8.1,9.1"] + use[2:]),
        ("--use-warm 2 engine", drop(use, "--engines") + ["--engines", "chromium,firefox"]),
        ("--use-warm tanpa --engines (default 2 browser)", drop(use, "--engines")),
        ("--use-warm --sequential-browsers", use + ["--sequential-browsers"]),
        ("--use-warm --slot-cost", use + ["--slot-cost", "1"]),
        ("--use-warm bukan Job ID (huruf besar)", drop(use, "--use-warm") + ["--use-warm", "BAD-ID-X"]),
        ("--use-warm bukan Job ID (wildcard)", drop(use, "--use-warm") + ["--use-warm", "*"]),
        ("--warm-owner tanpa --keep-warm", use + ["--warm-owner", _TOKEN]),
        ("--warm-ttl tanpa --keep-warm", use + ["--warm-ttl", "5"]),
        ("--warm-owner tanpa --keep-warm (run dingin)", ["--versions", "9.1", "--warm-owner", _TOKEN]),
        ("--warm-ttl tanpa --keep-warm (run dingin)", ["--versions", "9.1", "--warm-ttl", "5"]),
    )
    for label, argv, with_o in keep_cases:
        rc, called = _warm_cli(argv, with_o=with_o)
        ok &= check(f"exit 2: {label} (tak ada runner)", rc == 2 and called == [])
    for label, argv in use_cases:
        rc, called = _warm_cli(argv)
        ok &= check(f"exit 2: {label} (tak ada runner)", rc == 2 and called == [])
    rc, called = _warm_cli(["--versions", "9.1", "--config", "{cfg}"],
                           cfg={"psm_e2e_warm_ttl": "0"})
    ok &= check("psm_e2e_warm_ttl di --config anak dingin tak pernah exit 2 (di luar "
                "CONFIG_KEY_TO_DEST)", rc != 2 and called == ["cold"]
                and "psm_e2e_warm_ttl" not in mod.fl.CONFIG_KEY_TO_DEST)
    rc, called = _warm_cli(use + ["--config", "{cfg}"], cfg={"psm_e2e_warm_ttl": "0"})
    ok &= check("psm_e2e_warm_ttl di --config iterasi tak pernah exit 2", called == ["iter"])
    return ok


def test_cap5_warm_requested():
    ok = True
    print("\n[CAP-5: warm_requested]")
    d = mod.warm_requested(["/m", "--versions", "9.1"])
    ok &= check("default: nilai DIMINTA (orchestrator auto, ps_domain apa adanya)",
                d == {"orchestrator": mod.fl.DEFAULT_ORCHESTRATOR,
                      "ps_domain": mod.fl.DEFAULT_PS_DOMAIN, "db_image": mod.fl.DEFAULT_DB_IMAGE,
                      "admin_path": mod.DEFAULT_ADMIN_PATH, "extra_modules": ""})
    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "c.json"
        cfg.write_text(json.dumps({"psm_flashlight_orchestrator": "manual",
                                   "psm_flashlight_db_image": "mysql:8",
                                   "psm_flashlight_ps_domain": "shop.local:9000",
                                   "psm_e2e_warm_ttl": "0"}))
        d = mod.warm_requested(["/m", "--versions", "9.1", "--config", str(cfg)])
        ok &= check("--config mengisi yang tak eksplisit (apply_config_file seperti main)",
                    d == {"orchestrator": "manual", "ps_domain": "shop.local:9000",
                          "db_image": "mysql:8", "admin_path": "admin-dev", "extra_modules": ""})
        comp = Path(td) / "bankwire"
        comp.mkdir()
        (comp / "config.xml").write_text("<module/>")
        cfg2 = Path(td) / "c2.json"
        cfg2.write_text(json.dumps({"psm_e2e_extra_modules": str(comp)}))
        d = mod.warm_requested(["/m", "--versions", "9.1", "--config", str(cfg2)])
        ok &= check("extra_modules: path absolut pendamping dari config (dunia keeper)",
                    d["extra_modules"] == str(comp.resolve()))
        d = mod.warm_requested(["/m", "--versions", "9.1", "--config", str(cfg2),
                                "--no-extra-modules"])
        ok &= check("--no-extra-modules: dunia tanpa pendamping", d["extra_modules"] == "")
        d = mod.warm_requested(["/m", "--versions", "9.1", "--config", str(cfg),
                                "--db-image", "mariadb:11", "--admin-path", "adm"])
        ok &= check("flag eksplisit menang atas --config",
                    d["db_image"] == "mariadb:11" and d["admin_path"] == "adm"
                    and d["orchestrator"] == "manual")
        codes = []
        for argv in (["/m", "--config", str(Path(td) / "tak-ada.json")],
                     ["/m", "--bukan-flag"], ["/m", "--orchestrator", "x"]):
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    mod.warm_requested(argv)
                codes.append(None)
            except SystemExit as e:
                codes.append(e.code)
        ok &= check("--config tak terbaca / flag asing / pilihan tak sah -> SystemExit(2)",
                    codes == [2, 2, 2])
    return ok


def test_cap5_shell():
    """reset_files_sh: RESET_FILES_SH tetap byte-identik; versi warm tanpa salinan module;
    container_step menerima sentinel= (baseline memakai skrip snapshot-db apa adanya)."""
    ok = True
    print("\n[CAP-5: reset-files tanpa salinan module, sentinel baseline]")
    warm_sh = mod.reset_files_sh(restore_module=False)
    ok &= check("RESET_FILES_SH == reset_files_sh() (konstanta CAP-7: pulihkan arsip module)",
                mod.RESET_FILES_SH == mod.reset_files_sh()
                and mod._RESTORE_MODULE_SH in mod.RESET_FILES_SH
                and "/ps-module-src" not in mod.RESET_FILES_SH)
    ok &= check("reset_files_sh(restore_module=False): sama persis minus pemulihan arsip, "
                "sentinel sama, sh -n",
                mod.SNAPSHOT_MODULE not in warm_sh
                and warm_sh == mod.RESET_FILES_SH.replace(mod._RESTORE_MODULE_SH, "")
                and warm_sh.rstrip().endswith("echo PSM_RESET_FILES_OK")
                and subprocess.run(["sh", "-n", "-c", warm_sh]).returncode == 0)
    with tempfile.TemporaryDirectory() as td:
        root, tmp = Path(td) / "html", Path(td) / "t"
        for d in (root / "modules" / "m", root / "var" / "cache", tmp):
            d.mkdir(parents=True)
        (root / "index.php").write_text("x")

        def local(sc):
            return sc.replace(mod.PS_DOCROOT, str(root)).replace("/tmp/psm-e2e-", f"{tmp}/psm-e2e-")
        env = {"MOD_NAME": "m", "PATH": "/usr/bin:/bin"}
        subprocess.run(["sh", "-c", mod._SH_HEAD + f"cd {root}\n"
                        + local(mod._list_docroot_sh(mod.SNAPSHOT_FILES))], env=env)
        (root / "modules" / "m" / "old.php").write_text("lama")
        (root / "baru.txt").write_text("baru")
        r = subprocess.run(["sh", "-c", local(warm_sh)], env=env, capture_output=True, text=True)
        ok &= check("reset-files warm nyata: modules/<mod> dihapus & TAK dibuat ulang, file baru hilang",
                    r.returncode == 0 and "PSM_RESET_FILES_OK" in r.stdout
                    and not (root / "modules" / "m").exists() and not (root / "baru.txt").exists()
                    and (root / "index.php").exists())
    sess = {"mode": "manual", "ps_container": "x"}
    saved = mod.fl._exec
    try:
        mod.fl._exec = _exec_stub()
        with _progress_log():
            okb = mod.baseline(sess, "m", 5)
            bad = mod.container_step(sess, "baseline", lambda: mod.snapshot_db_sh("PRE\n"), 5, "m")
            dflt = mod.container_step(sess, "reset-db", lambda: mod.reset_db_sh("PRE\n"), 5, "m")
    finally:
        mod.fl._exec = saved
    ok &= check("baseline: skrip snapshot-db + sentinel PSM_SNAPSHOT_DB_OK -> sukses",
                okb is None)
    ok &= check("tanpa sentinel=: diturunkan dari nama fase (PSM_BASELINE_OK tak tercetak -> gagal); "
                "reset-db default tetap sukses",
                bad is not None and "PSM_BASELINE_OK" in bad and dflt is None)
    return ok


@contextlib.contextmanager
def _warm_env(ttl_unit=0.2, poll=0.02, heartbeat=0.05):
    """WARM_DIR/JOB_REGISTRY/LOCK_DIR dialihkan ke temp (WARM_DIR 0700), konstanta warm
    dikecilkan; state global fl & handler SIGTERM dipulihkan sesudahnya."""
    import signal as _sig
    fl = mod.fl
    saved = (fl.WARM_DIR, fl.JOB_REGISTRY, fl.LOCK_DIR, mod.WARM_TTL_UNIT, mod.WARM_IDLE_POLL,
             fl.PROGRESS_HEARTBEAT, dict(fl._PROGRESS), dict(fl._JOB), fl.RUN_ID,
             _sig.getsignal(_sig.SIGTERM))
    with tempfile.TemporaryDirectory() as td:
        try:
            fl.WARM_DIR = Path(td) / "psm-warm"
            fl.WARM_DIR.mkdir(mode=0o700)
            os.chmod(fl.WARM_DIR, 0o700)
            fl.JOB_REGISTRY = Path(td) / "psm-jobs"
            fl.LOCK_DIR = Path(td) / "psm-locks"
            mod.WARM_TTL_UNIT, mod.WARM_IDLE_POLL, fl.PROGRESS_HEARTBEAT = ttl_unit, poll, heartbeat
            yield Path(td)
        finally:
            fl._job_unregister()
            (fl.WARM_DIR, fl.JOB_REGISTRY, fl.LOCK_DIR, mod.WARM_TTL_UNIT, mod.WARM_IDLE_POLL,
             fl.PROGRESS_HEARTBEAT) = saved[:6]
            fl._PROGRESS.clear()
            fl._PROGRESS.update(saved[6])
            fl._JOB.clear()
            fl._JOB.update(saved[7])
            fl.RUN_ID = saved[8]
            _sig.signal(_sig.SIGTERM, saved[9])


_KSESSION = {"mode": "compose", "project": "psm-fl-p", "compose_file": "/x/dc.yml",
             "tmpdir": "/x", "ps_container": "cid-ps"}


def _keeper_run(td, extra=(), ttl="1", fl_over=None, mod_over=None, on_session=None,
                make_dir=True, exec_fail=()):
    """Keeper NYATA lewat run_main_with_progress(main) dgn seam Docker _infra (perekam
    bring-up/teardown/exec). Watcher thread menyalin session.json & keadaan dir saat muncul,
    lalu memanggil `on_session(wdir)`. Return dict hasil."""
    import threading
    fl = mod.fl
    mdir = td / "m"
    mdir.mkdir(exist_ok=True)
    wdir = fl.WARM_DIR / _WID
    if make_dir:
        wdir.mkdir(mode=0o700)
    out = fl.WARM_DIR / f"{_WID}.result.json"
    log = td / f"{_WID}.progress.log"
    calls = {"bring": [], "teardown": [], "exec": [], "browser": []}

    def bring(*a, **k):
        calls["bring"].append(k.get("slot_cost"))
        with fl.phase("bring-up"):
            return dict(_KSESSION), None

    def teardown(sess):
        calls["teardown"].append(sess)
        with fl.phase("teardown"):
            pass
    fo = {"_bring_up_compose": bring, "_teardown": teardown,
          "_exec": _exec_stub(exec_fail, calls["exec"]), "docker_available": lambda: True}
    fo.update(fl_over or {})
    mo = {"install_module": lambda *a, **k: calls["browser"].append("install"),
          "drive_engine": lambda *a, **k: calls["browser"].append("drive"),
          "playwright_available": lambda: (calls["browser"].append("pw"), False)[1]}
    mo.update(mod_over or {})
    seen = {}
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            info = fl.read_private_json(wdir / "session.json")
            if info is not None:
                seen["session"] = info
                seen["files"] = sorted(p.name for p in wdir.iterdir())
                seen["registry"] = [json.loads(p.read_text())
                                    for p in (fl.JOB_REGISTRY / _WID).glob("*.json")]
                seen["t"] = time.monotonic()
                if on_session:
                    on_session(wdir, seen)
                return
            time.sleep(0.002)
    argv = [str(mdir), "--versions", "9.1", "--keep-warm", "--job-id", _WID,
            "--run-id", "0123456789ab", "--warm-owner", _TOKEN, "--warm-ttl", ttl,
            "--progress-file", str(log), "-o", str(out), *extra]
    th = threading.Thread(target=watch, daemon=True)
    th.start()
    err = io.StringIO()
    with _infra(fl_over=fo, mod_over=mo), contextlib.redirect_stderr(err):
        t0 = time.monotonic()
        rc = fl.run_main_with_progress(lambda: mod.main(argv))
        t_end = time.monotonic()
    stop.set()
    th.join(timeout=2)
    import signal as _sig
    sig_after = _sig.getsignal(_sig.SIGTERM)
    return {"rc": rc, "calls": calls, "seen": seen, "wdir": wdir, "out": out, "log": log,
            "log_text": log.read_text() if log.exists() else "", "t0": t0, "t_end": t_end,
            "sig_after": sig_after, "mdir": mdir, "stderr": err.getvalue()}


def test_cap5_keeper():
    import signal as _sig
    import stat as _stat
    import threading
    ok = True
    print("\n[CAP-5: keeper --keep-warm]")
    fl = mod.fl
    ok &= check("idle_detail: sisa TTL selama > 0; sesudah TTL 'ttl elapsed, waiting for lease' "
                "(tak pernah 0/negatif)",
                mod.idle_detail(59.7) == "ttl 59s left"
                and mod.idle_detail(0) == "ttl elapsed, waiting for lease"
                and mod.idle_detail(-30) == "ttl elapsed, waiting for lease")
    with _warm_env() as td:
        r = _keeper_run(td)
        sj = r["seen"].get("session") or {}
        st = os.stat(r["mdir"])
        ok &= check("Start/TTL: boot (bring-up slot_cost 1 bila --slot-cost absen), baseline = "
                    "skrip snapshot-db, tanpa install/drive/Playwright",
                    r["calls"]["bring"] == [1] and [c[0] for c in r["calls"]["exec"]] == ["snapshot-db"]
                    and r["calls"]["browser"] == [])
        ok &= check("lease dibuat SEBELUM session.json (sudah ada saat session.json muncul)",
                    r["seen"].get("files") == ["lease", "session.json"])
        ok &= check("session.json: owner, keeper_pid, module realpath, module_inode [st_dev, st_ino], "
                    "version, image_tag",
                    sj.get("owner") == _TOKEN and sj.get("keeper_pid") == os.getpid()
                    and sj.get("module") == str(r["mdir"].resolve())
                    and sj.get("module_inode") == [st.st_dev, st.st_ino]
                    and sj.get("version") == "9.1" and sj.get("image_tag") == _TAG)
        ok &= check("session.json: requested (sebelum auto/port mengambang) & resolved",
                    sj.get("requested") == {"orchestrator": "auto", "ps_domain": "localhost:8000",
                                            "db_image": "mariadb:lts", "admin_path": "admin-dev",
                                            "extra_modules": ""}
                    and sj.get("resolved", {}).get("orchestrator") == "compose"
                    and sj["resolved"].get("ps_domain") == f"localhost:{sj['resolved'].get('port')}"
                    and isinstance(sj["resolved"].get("port"), int))
        ok &= check("session.json: session apa adanya, progress_file, boot_id = RUN_ID keeper, "
                    "boot_phases boot+baseline, wall_clock",
                    sj.get("session") == _KSESSION and sj.get("progress_file") == str(r["log"])
                    and sj.get("boot_id") == "0123456789ab"
                    and set(sj.get("boot_phases") or {}) == {"bring-up", "wait-healthy", "baseline"}
                    and isinstance(sj.get("wall_clock"), float) and sj["wall_clock"] >= 0)
        ok &= check("keeper terdaftar di Job ID warm (run = --run-id) selama idle",
                    [(e.get("job"), e.get("run"), e.get("layer")) for e in r["seen"].get("registry", [])]
                    == [(_WID, "0123456789ab", "e2e-warm")])
        lines = r["log_text"].splitlines()
        ok &= check("idle: START/ALIVE (sisa TTL)/END ttl, tak pernah SLOW; DONE rc=0",
                    any(" START idle" in ln for ln in lines)
                    and any(" ALIVE idle " in ln and "left" in ln for ln in lines)
                    and any(" END idle ttl" in ln for ln in lines)
                    and not any(" SLOW idle" in ln for ln in lines)
                    and lines[-1].endswith("DONE rc=0"))
        ok &= check("TTL: direktori warm dihapus, teardown sekali, -o TIDAK ditulis, rc 0",
                    r["rc"] == 0 and not r["wdir"].exists() and len(r["calls"]["teardown"]) == 1
                    and not r["out"].exists())
        ok &= check("TTL: idle bertahan ~TTL sejak session.json",
                    r["t_end"] - r["seen"].get("t", r["t_end"]) >= 0.18)
        ok &= check("finally: SIGTERM diabaikan sejak jalur bongkar mulai",
                    r["sig_after"] == _sig.SIG_IGN)

    with _warm_env() as td:
        r = _keeper_run(td, extra=["--slot-cost", "3"])
        ok &= check("--slot-cost 3 dicap apa adanya di bring-up keeper", r["calls"]["bring"] == [3])

    # Idle TTL: lease sibuk saat TTL -> keeper terus menunggu; dilepas dgn mtime segar (utime
    # sebelum unlock, seperti ps-run-layer) -> umur idle dihitung ulang -> tunggu TTL lagi.
    with _warm_env() as td:
        probe = {}

        def hold(wdir, seen):
            fd = os.open(wdir / "lease", os.O_RDWR)
            import fcntl as _f
            _f.flock(fd, _f.LOCK_EX)

            def release():
                probe["alive_while_held"] = (wdir / "session.json").exists()
                os.utime(fd)
                _f.flock(fd, _f.LOCK_UN)
                os.close(fd)
                probe["released"] = time.monotonic()
            threading.Timer(0.6, release).start()
        r = _keeper_run(td, on_session=hold)
        ok &= check("Idle TTL: lease sibuk -> keeper tetap menunggu (direktori utuh selama dipegang)",
                    probe.get("alive_while_held") is True)
        ok &= check("Idle TTL: sesudah lepas ber-mtime segar, keeper menunggu TTL lagi lalu bongkar",
                    r["rc"] == 0 and "released" in probe
                    and r["t_end"] - probe["released"] >= 0.15 and not r["wdir"].exists()
                    and len(r["calls"]["teardown"]) == 1)

    # SIGTERM saat idle (--stop-job): bongkar segera, SIGTERM kedua (saat teardown) diabaikan.
    with _warm_env() as td:
        def sigterm(wdir, seen):
            log = td / f"{_WID}.progress.log"
            deadline = time.monotonic() + 5
            while " START idle" not in log.read_text() and time.monotonic() < deadline:
                time.sleep(0.005)  # SIGTERM saat idle sudah berjalan (bukan sebelum)
            os.kill(os.getpid(), _sig.SIGTERM)

        def teardown_again(sess):
            os.kill(os.getpid(), _sig.SIGTERM)
            time.sleep(0.05)
            with fl.phase("teardown"):
                pass
        holder = {}

        def td_rec(sess):
            holder.setdefault("n", 0)
            holder["n"] += 1
            holder["dir_gone_first"] = not (fl.WARM_DIR / _WID).exists()
            teardown_again(sess)
        r = _keeper_run(td, ttl="60", on_session=sigterm, fl_over={"_teardown": td_rec})
        ok &= check("SIGTERM saat idle: rc 143, direktori dihapus DULU lalu teardown sekali, "
                    "-o tak ditulis",
                    r["rc"] == 143 and not r["wdir"].exists() and holder.get("n") == 1
                    and holder.get("dir_gone_first") is True and not r["out"].exists())
        ok &= check("SIGTERM kedua di tengah teardown diabaikan (SIG_IGN); END idle stopped",
                    " END idle stopped" in r["log_text"]
                    and r["log_text"].splitlines()[-1].endswith("DONE rc=stopped"))

    # Deterministik (dulu flaky): JobStopped TEPAT sesudah START idle ditulis — di dalam
    # wait_phase.start() — tetap menutup fase dengan END idle stopped.
    with tempfile.TemporaryDirectory() as td2:
        plog = Path(td2) / "idle.log"
        real_pt = fl.progress_to

        def pt_stop(path, version, event, name="", detail="", **kw):
            real_pt(path, version, event, name, detail, **kw)
            if event == "START" and name == "idle":
                raise fl.JobStopped()
        stopped = False
        with mock.patch.object(fl, "progress_to", pt_stop):
            try:
                mod._idle_hold(td2, 60, time.time(), str(plog), "9.0")
            except fl.JobStopped:
                stopped = True
        txt = plog.read_text() if plog.exists() else ""
        ok &= check("SIGTERM tepat sesudah START idle (di dalam start()): JobStopped merambat, "
                    "END idle stopped tetap ditulis",
                    stopped and " START idle" in txt and " END idle stopped" in txt)

    # Keeper start fails: tak healthy -> bongkar, -o {errors, boot_phases (teardown termasuk)}
    with _warm_env() as td:
        def unhealthy(c, t, poll=3.0):
            with fl.phase("wait-healthy") as ph:
                ph.status = "unhealthy"
                return False, "unhealthy"
        r = _keeper_run(td, fl_over={"wait_healthy": unhealthy})
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        ok &= check("start gagal (unhealthy): rc 1, -o 0600 = {errors, boot_phases} ber-teardown",
                    r["rc"] == 1 and set(res) == {"errors", "boot_phases"}
                    and any("healthy" in e for e in res["errors"])
                    and set(res["boot_phases"]) == {"bring-up", "wait-healthy", "teardown"}
                    and _stat.S_IMODE(os.stat(r["out"]).st_mode) == 0o600)
        ok &= check("start gagal: keeper TAK menghapus direktori warm (milik run penelur), "
                    "tanpa session.json/lease",
                    r["wdir"].is_dir() and list(r["wdir"].iterdir()) == []
                    and len(r["calls"]["teardown"]) == 1)
    with _warm_env() as td:
        r = _keeper_run(td, exec_fail={"snapshot-db"})
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        ok &= check("baseline gagal: rc 1, errors 'baseline: ...', boot_phases baseline gagal + teardown",
                    r["rc"] == 1 and res.get("errors", [""])[0].startswith("baseline:")
                    and (res.get("boot_phases") or {}).get("baseline", {}).get("outcome") == "gagal"
                    and "teardown" in res["boot_phases"] and r["wdir"].is_dir())
    with _warm_env() as td:
        r = _keeper_run(td, fl_over={"image_present": lambda ref: False})
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        ok &= check("image absen tanpa --allow-image-pull: rc 1, errors, tanpa bring-up/teardown",
                    r["rc"] == 1 and any("pull tak diizinkan" in e for e in res.get("errors", []))
                    and r["calls"]["bring"] == [] and r["calls"]["teardown"] == []
                    and res.get("boot_phases") == {})
    with _warm_env() as td:
        r = _keeper_run(td, make_dir=False)
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        # Cek direktori warm kini SEBELUM boot (gagal cepat): tanpa bring-up, jadi tanpa bongkar.
        ok &= check("direktori warm tak ada (bukan dari ps-run-layer): rc 1, tanpa boot/bongkar, "
                    "errors",
                    r["rc"] == 1 and any("direktori warm" in e for e in res.get("errors", []))
                    and r["calls"]["bring"] == [] and r["calls"]["teardown"] == []
                    and not r["wdir"].exists())
    # SIGTERM sebelum session.json (mis. saat wait-healthy): bongkar, -o, rc 143, dir tetap.
    with _warm_env() as td:
        def term_in_health(c, t, poll=3.0):
            with fl.phase("wait-healthy"):
                os.kill(os.getpid(), _sig.SIGTERM)
                time.sleep(2)
                return True, "healthy"
        r = _keeper_run(td, fl_over={"wait_healthy": term_in_health})
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        ok &= check("SIGTERM sebelum session.json: rc 143, bongkar, -o ber-teardown, direktori tetap",
                    r["rc"] == 143 and len(r["calls"]["teardown"]) == 1
                    and "teardown" in (res.get("boot_phases") or {}) and r["wdir"].is_dir())
    return ok


def _warm_session(**over):
    d = {"owner": _TOKEN, "keeper_pid": 1, "module": "/abs/m", "module_inode": [1, 2],
         "version": "9.1", "image_tag": _TAG,
         "requested": {"orchestrator": "auto", "ps_domain": "localhost:8000",
                       "db_image": "mariadb:lts", "admin_path": "admin-x"},
         "resolved": {"orchestrator": "compose", "ps_domain": "localhost:8123", "port": 8123},
         "session": dict(_KSESSION), "progress_file": None, "boot_id": "kb0123456789",
         "boot_phases": {}, "wall_clock": 1.0}
    d.update(over)
    return d


def _iter_run(td, warm=None, raw=None, fl_over=None, mod_over=None, exec_fail=(), pages=None,
              on_drive=None, usable=True, extra=()):
    """Iterasi NYATA lewat main(--use-warm) dgn seam _infra; boot/teardown/pull DILARANG."""
    fl = mod.fl
    mdir = td / "m"
    mdir.mkdir(exist_ok=True)
    wdir = fl.WARM_DIR / _WID
    wdir.mkdir(mode=0o700, exist_ok=True)
    if warm is not None:
        fl.write_private_json(wdir / "session.json", warm)
    elif raw is not None:
        (wdir / "session.json").write_text(raw)
    out = td / "iter.json"
    calls = {"exec": [], "forbidden": [], "install": [], "ctx": []}

    def forbid(name):
        def f(*a, **k):
            calls["forbidden"].append(name)
            return (None, "dilarang")
        return f

    def install(*a, **k):
        calls["install"].append(a[0])
        with fl.phase("install"):
            return {"ok": True, "no_console": False}, None
    base = _page_drive(pages or {})

    def drive(engine, scenarios, ctx, headed=False):
        calls["ctx"].append((ctx["fo"], ctx["bo"]))
        if on_drive:
            on_drive(wdir)
        return base(engine, scenarios, ctx, headed)
    fo = {"_bring_up_compose": forbid("bring-up"), "_bring_up_manual": forbid("bring-up"),
          "wait_healthy": forbid("wait-healthy"), "_teardown": forbid("teardown"),
          "pull_image": forbid("pull"), "_exec": _exec_stub(exec_fail, calls["exec"]),
          "docker_available": lambda: True}
    fo.update(fl_over or {})
    mo = {"install_module": install, "drive_engine": drive,
          "playwright_available": lambda: True, "browser_available": lambda e, headed=False: usable}
    mo.update(mod_over or {})
    saved_js = fl.job_start
    argv = [str(mdir), "--versions", "9.1", "--engines", "chromium", "--use-warm", _WID,
            "--run-id", "fedcba987654", "--ps-domain", "localhost:9999", "-o", str(out), *extra]
    err = io.StringIO()
    try:
        fl.job_start = lambda *a, **k: True
        with _infra(fl_over=fo, mod_over=mo), contextlib.redirect_stderr(err):
            rc = mod.main(argv)
    finally:
        fl.job_start = saved_js
    data = json.loads(out.read_text()) if out.exists() else {}
    return rc, (data.get("versions") or {}).get("9.1") or {}, calls, err.getvalue()


def _docker_then_down():
    """docker_available: True di cek awal main (bukan skipped), lalu False (daemon putus)."""
    n = {"i": 0}

    def f():
        n["i"] += 1
        return n["i"] == 1
    return f


def test_cap5_iteration():
    ok = True
    print("\n[CAP-5: iterasi --use-warm]")
    fatal = "<html><body>Fatal error: boom</body></html>"
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session())
        cell = (v.get("cells") or {}).get("chromium") or {}
        ok &= check("Reuse: tanpa pull/bring-up/wait-healthy/teardown; reset-db, reset-files, "
                    "reset-opcache lalu install",
                    calls["forbidden"] == [] and [c[0] for c in calls["exec"]]
                    == ["reset-db", "reset-files", "reset-opcache"] and len(calls["install"]) == 1)
        ok &= check("reset-files iterasi TANPA salinan module (install yang menyalin)",
                    "/ps-module-src" not in calls["exec"][1][2]
                    and calls["exec"][1][2] == mod.reset_files_sh(restore_module=False))
        ok &= check("URL FO/BO dari resolved.ps_domain + requested.admin_path (bukan --ps-domain)",
                    calls["ctx"] == [("http://localhost:8123", "http://localhost:8123/admin-x")])
        ok &= check("boot warm, boot_id <keeper>#<RUN_ID iterasi>, run_id = RUN_ID iterasi",
                    v.get("boot") == "warm" and v.get("boot_id") == "kb0123456789#fedcba987654"
                    and v.get("run_id") == "fedcba987654")
        ok &= check("boot_phases = fase iterasi saja (reset-*, install, wait-http, warmup-bo)",
                    set(v.get("boot_phases") or {}) == {"reset-db", "reset-files", "reset-opcache",
                                                        "install", "wait-http", "warmup-bo"})
        ok &= check("sel pass (scenario_set full, browser:chromium); exit 0",
                    rc == 0 and mod.cell_state(v, "chromium")["state"] == "pass"
                    and cell.get("scenario_set") == "full"
                    and set(cell.get("phase_durations") or {}) == {"browser:chromium"})

    for sub in ("reset-db", "reset-files", "reset-opcache"):
        with _warm_env() as td:
            rc, v, calls, err = _iter_run(td, warm=_warm_session(), exec_fail={sub})
            cell = (v.get("cells") or {}).get("chromium") or {}
            ok &= check(f"Reset fails ({sub}): inconclusive warm-reset, sub-fase di errors sel, "
                        "berhenti di situ (tanpa install/engine)",
                        (cell.get("state"), cell.get("reason")) == ("inconclusive", "warm-reset")
                        and len(cell.get("errors") or []) == 1 and cell["errors"][0].startswith(f"{sub}:")
                        and calls["install"] == [] and calls["ctx"] == [] and v.get("errors") == [])
            ok &= check(f"Reset fails ({sub}): findings/inconclusive/parallel_only/scenario_set null, "
                        "boot/boot_id/timing tetap; cell_state warm-reset; exit 1",
                        all(cell.get(k, "x") is None for k in mod._WARM_NULL_KEYS)
                        and v.get("boot") == "warm" and v.get("boot_id") == "kb0123456789#fedcba987654"
                        and cell.get("phase_durations") == {} and sub in (v.get("boot_phases") or {})
                        and mod.cell_state(v, "chromium")["reason"] == "warm-reset" and rc == 1)

    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), exec_fail={"reset-opcache"},
                                    fl_over={"_health_status": lambda c: "gone"})
        cell = v["cells"]["chromium"]
        ok &= check("reset gagal + container gone (Docker terjangkau) -> stopped menimpa warm-reset",
                    (cell["state"], cell["reason"]) == ("inconclusive", "stopped")
                    and "errors" not in cell and all(cell[k] is None for k in mod._WARM_NULL_KEYS)
                    and rc == 1)
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), exec_fail={"reset-opcache"},
                                    fl_over={"_health_status": lambda c: "gone",
                                             "docker_available": _docker_then_down()})
        ok &= check("gone saat daemon tak terjangkau TIDAK dihitung -> tetap warm-reset",
                    v["cells"]["chromium"]["reason"] == "warm-reset")

    # Keeper stopped mid-iteration: keeper menghapus session.json lalu bongkar saat engine jalan;
    # temuan (dari container yang lenyap) ditimpa stopped. Tanpa teardown.
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), pages={"chromium": FakePage(raw_body=fatal)},
                                    on_drive=lambda w: (w / "session.json").unlink())
        cell = v["cells"]["chromium"]
        ok &= check("Keeper stopped mid-iteration: sel stopped menimpa temuan, findings null, "
                    "tanpa teardown, exit 1",
                    (cell["state"], cell["reason"]) == ("inconclusive", "stopped")
                    and cell["findings"] is None and cell["scenario_set"] is None
                    and calls["forbidden"] == [] and rc == 1
                    and set(cell.get("phase_durations") or {}) == {"browser:chromium"})
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), pages={"chromium": FakePage(raw_body=fatal)})
        ok &= check("kontrol: container tetap ada -> temuan engine berdiri (fail, exit 3)",
                    mod.cell_state(v, "chromium")["state"] == "fail" and rc == 3)

    # install / wait-http memakai jalur & aturan dingin (bukan warm-reset)
    with _warm_env() as td:
        def bad_install(*a, **k):
            with mod.fl.phase("install"):
                return {"ok": False, "no_console": False}, None
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), mod_over={"install_module": bad_install})
        st = mod.cell_state(v, "chromium")
        ok &= check("install gagal: aturan dingin (reason install, errors level-versi), bukan "
                    "warm-reset; engine tak jalan; exit 1",
                    (st["state"], st["reason"]) == ("inconclusive", "install")
                    and v.get("errors") and calls["ctx"] == [] and rc == 1
                    and v["cells"]["chromium"].get("scenario_set") == "full")
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), mod_over={"install_module": bad_install},
                                    fl_over={"_health_status": lambda c: "gone"})
        ok &= check("install gagal + container gone -> stopped (cek sesudah langkah gagal)",
                    v["cells"]["chromium"]["reason"] == "stopped")
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(),
                                    mod_over={"wait_http": lambda *a, **k: (False, 503, True)})
        ok &= check("wait-http non-200 yang merespons: lanjut ke engine (jalur dingin)",
                    calls["ctx"] != [] and "warmup-bo" in (v.get("boot_phases") or {}))

    # session.json lenyap / rusak / tanpa boot_id -> container lenyap: stopped, boot_id null
    for label, kw in (("tak ada", {}), ("rusak", {"raw": "{bukan json"}),
                      ("tanpa boot_id", {"warm": {k: val for k, val in _warm_session().items()
                                                  if k != "boot_id"}}),
                      ("tanpa session", {"warm": {k: val for k, val in _warm_session().items()
                                                  if k != "session"}})):
        with _warm_env() as td:
            rc, v, calls, _ = _iter_run(td, **kw)
            cell = (v.get("cells") or {}).get("chromium") or {}
            ok &= check(f"session.json {label}: sel stopped, boot_id null, tanpa reset/install/engine",
                        (cell.get("state"), cell.get("reason")) == ("inconclusive", "stopped")
                        and v.get("boot") == "warm" and v.get("boot_id") is None
                        and calls["exec"] == [] and calls["install"] == [] and calls["ctx"] == []
                        and calls["forbidden"] == [] and rc == 1)
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), usable=False)
        ok &= check("binary engine absen: tanpa reset (cells {}), exit 1",
                    v.get("cells") == {} and calls["exec"] == [] and rc == 1)
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), mod_over={
            "playwright_available": lambda: False})
        ok &= check("Playwright absen: iterasi skipped (exit 0, tanpa versi), tanpa reset",
                    rc == 0 and v == {} and calls["exec"] == [])
    ok &= check("CHILD_SET_REASONS memuat warm-reset & stopped",
                {"warm-reset", "stopped"} <= set(mod.CHILD_SET_REASONS))
    return ok


def test_cap5_review_patches():
    """Patch review CAP-5 (anak): handler SIGTERM keeper, cek direktori warm sebelum boot,
    iterasi atas WARM_DIR/direktori keeper tak sah, skipped_browser sel warm."""
    import signal as _sig
    ok = True
    print("\n[CAP-5: patch review]")
    fl = mod.fl
    # (9) keeper memasang handler SIGTERM ber-SIG_IGN sebelum JobStopped
    with _warm_env() as td:
        seen = {}

        def healthy(c, t, poll=3.0):
            seen["handler"] = _sig.getsignal(_sig.SIGTERM)
            with fl.phase("wait-healthy"):
                return True, "healthy"
        r = _keeper_run(td, fl_over={"wait_healthy": healthy})
        ok &= check("keeper: handler SIGTERM = _keeper_on_sigterm selama boot",
                    r["rc"] == 0 and seen.get("handler") is mod._keeper_on_sigterm)
    prev = _sig.getsignal(_sig.SIGTERM)
    raised = False
    try:
        try:
            mod._keeper_on_sigterm(_sig.SIGTERM, None)
        except fl.JobStopped:
            raised = True
        ok &= check("_keeper_on_sigterm: SIGTERM berikutnya diabaikan (SIG_IGN) lalu JobStopped",
                    raised and _sig.getsignal(_sig.SIGTERM) == _sig.SIG_IGN)
    finally:
        _sig.signal(_sig.SIGTERM, prev)
    # (14) direktori warm diperiksa SEBELUM boot: gagal cepat (rc 1, -o ber-errors, tanpa boot)
    with _warm_env() as td:
        r = _keeper_run(td, make_dir=False)
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        ok &= check("keeper: direktori warm tak ada -> gagal SEBELUM bring-up (tanpa bring-up/"
                    "teardown), -o errors menyebut direktori warm",
                    r["rc"] == 1 and r["calls"]["bring"] == [] and r["calls"]["teardown"] == []
                    and any("direktori warm" in e for e in res.get("errors", [])))
    with _warm_env() as td:
        os.chmod(fl.WARM_DIR, 0o755)
        r = _keeper_run(td)
        res = json.loads(r["out"].read_text()) if r["out"].exists() else {}
        ok &= check("keeper: WARM_DIR mode longgar -> gagal sebelum bring-up, errors memuat "
                    "petunjuk `chmod 700 <WARM_DIR>`",
                    r["rc"] == 1 and r["calls"]["bring"] == []
                    and any(f"chmod 700 {fl.WARM_DIR}" in e for e in res.get("errors", []))
                    and "session" not in r["seen"])
    # (12) iterasi: WARM_DIR tak tepercaya / direktori keeper bukan direktori nyata = container
    # lenyap (stopped, boot_id null), session.json tak dibaca
    with _warm_env() as td:
        os.chmod(fl.WARM_DIR, 0o755)
        rc, v, calls, _ = _iter_run(td, warm=_warm_session())
        cell = (v.get("cells") or {}).get("chromium") or {}
        ok &= check("iterasi: WARM_DIR mode longgar -> sel stopped, boot_id null, tanpa reset",
                    (cell.get("state"), cell.get("reason")) == ("inconclusive", "stopped")
                    and v.get("boot_id") is None and calls["exec"] == [] and rc == 1)
    with _warm_env() as td:
        real = td / "real-keeper"
        real.mkdir(mode=0o700)
        os.symlink(real, fl.WARM_DIR / _WID)
        rc, v, calls, _ = _iter_run(td, warm=_warm_session())
        cell = (v.get("cells") or {}).get("chromium") or {}
        ok &= check("iterasi: <WARM_DIR>/<warm-id> symlink -> sel stopped, boot_id null",
                    (cell.get("state"), cell.get("reason")) == ("inconclusive", "stopped")
                    and v.get("boot_id") is None and calls["exec"] == [] and rc == 1)
    # (16) skipped_browser tak diset bila satu-satunya sel tak terhitung warm-reset / stopped
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td, warm=_warm_session(), exec_fail={"reset-db"})
        ok &= check("warm-reset: skipped_browser false (engine ada, reset yang gagal)",
                    v["cells"]["chromium"]["reason"] == "warm-reset"
                    and v.get("skipped_browser") is False)
    with _warm_env() as td:
        rc, v, calls, _ = _iter_run(td)
        ok &= check("stopped (session.json tak ada): skipped_browser false",
                    v["cells"]["chromium"]["reason"] == "stopped"
                    and v.get("skipped_browser") is False)
    res = {"cells": {"chromium": {"state": "inconclusive", "reason": "crash",
                                  "scenarios_run": None}}}
    mod._rollup(res)
    res2 = {"cells": {}}
    mod._rollup(res2)
    ok &= check("kontrol: sel crash / tanpa sel -> skipped_browser true (tak berubah)",
                res["skipped_browser"] is True and res2["skipped_browser"] is True)
    return ok


def test_input_error_sentinel():
    """Grup E: exit 2 (return main / SystemExit argparse) menulis sentinel input-error ke -o
    (Runner > Output) — pembeda dari exit 2 milik `uv run`; tanpa -o / exit lain: tak ada."""
    ok = True
    print("\n[Grup E: sentinel input-error]")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "o.json"

        def entry(args):
            out.unlink(missing_ok=True)
            with mock.patch.object(sys, "argv", ["ps-e2e-run.py", *args]), \
                    contextlib.redirect_stderr(io.StringIO()):
                try:
                    return mod._entry(["ps-e2e-run.py", *args])
                except SystemExit as e:
                    return ("exit", e.code)

        def sentinel():
            try:
                return json.loads(out.read_text(encoding="utf-8")) == {"status": "input-error"}
            except (OSError, ValueError):
                return False
        rc = entry([td, "--versions", "9.1", "-o", str(out), "--run-id", "BAD"])
        ok &= check("main return 2 (--run-id tak valid) -> sentinel di -o", rc == 2 and sentinel())
        rc = entry([td, "--versions", "9.1", f"--output={out}", "--flag-tak-ada"])
        ok &= check("galat argparse (SystemExit 2) -> sentinel di --output=", rc == ("exit", 2)
                    and sentinel())
        rc = entry([td, "--versions", "9.1", "--run-id", "BAD"])
        ok &= check("exit 2 tanpa -o -> tak menulis apa pun", rc == 2 and not out.exists())
        with mock.patch.object(mod.fl, "run_main_with_progress", lambda fn: 3):
            rc = entry([td, "-o", str(out)])
        ok &= check("exit bukan 2 -> -o tak disentuh sentinel", rc == 3 and not out.exists())
        ok &= check("_output_arg: -o / --output / --output= / tanpa",
                    mod._output_arg(["m", "-o", "a"]) == "a"
                    and mod._output_arg(["--output", "b", "m"]) == "b"
                    and mod._output_arg(["--output=c"]) == "c"
                    and mod._output_arg(["m", "--versions", "9.1"]) is None)
    return ok


def _cek_attached_value_no_text():
    """expect_attached / expect_value / expect_no_text — dibuat di project mycarrier_rj, hilang
    di sana oleh regresi runner, lalu dinaikkan ke pusat. Yang dibuktikan lewat `run_steps`
    ASLI: tiap aksi menilai sumbunya sendiri (DOM, properti .value, teks terlihat), mem-poll
    sampai batas, dan tunduk pada gerbang sesi BO seperti assertion lain."""
    ok = True
    print("\n[AKSI: expect_attached, expect_value, expect_no_text]")
    trio = ("expect_attached", "expect_value", "expect_no_text")
    ok &= check("ketiganya di SUPPORTED_ACTIONS, STEP_KEYS, dan ASSERT_ACTIONS (cakupan + gerbang smoke)",
                all(a in mod.SUPPORTED_ACTIONS and a in mod.STEP_KEYS and a in mod.ASSERT_ACTIONS
                    for a in trio))

    sp = mod.step_problems
    ok &= check("expect_attached: selector wajib, timeout_ms opsional, `text` ditolak",
                sp({"action": "expect_attached", "selector": "#x:checked"}) == []
                and sp({"action": "expect_attached", "selector": "#x", "timeout_ms": 3000}) == []
                and any("`selector` wajib" in x for x in sp({"action": "expect_attached"}))
                and any("kunci tak dikenal (text" in x
                        for x in sp({"action": "expect_attached", "selector": "#x", "text": "a"})))
    ok &= check("expect_value: selector+value wajib; value \"\" sah (field harus kosong); placeholder di value",
                sp({"action": "expect_value", "selector": "#a", "value": "17661"}) == []
                and sp({"action": "expect_value", "selector": "#a", "value": ""}) == []
                and sp({"action": "expect_value", "selector": "#a", "value": "{browser}-x"}) == []
                and any("`value` wajib" in x for x in sp({"action": "expect_value", "selector": "#a"}))
                and any("placeholder tak dikenal" in x
                        for x in sp({"action": "expect_value", "selector": "#a", "value": "{zz}"})))
    ok &= check("expect_no_text: text wajib & tak boleh kosong, timeout_ms opsional",
                sp({"action": "expect_no_text", "text": "JNE"}) == []
                and sp({"action": "expect_no_text", "text": "JNE", "timeout_ms": 500}) == []
                and any("`text` kosong" in x for x in sp({"action": "expect_no_text", "text": ""})))
    _, notes = _disc({"a.json": {"name": "a", "steps": [
        {"action": "goto", "path": "/"},
        {"action": "expect_attached", "selector": "input[name=\"id\"]"},
        {"action": "expect_value", "selector": "#postcode", "value": "14350"},
        {"action": "expect_no_text", "text": "Jalur Nugraha Ekakurir (JNE)"}]}})
    ok &= check("spec bentuk mycarrier_rj (ketiga aksi) lolos validasi tanpa catatan", notes == [])

    # --- expect_attached: DOM, bukan keterlihatan ---
    r = mod.run_steps(FakePage(visible=False, loc_count=1),
                      [{"action": "expect_attached", "selector": "input[type=hidden]",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_attached: input hidden (tak terlihat tapi ada) -> lulus",
                _by_action(r, "expect_attached")[0]["ok"])
    r = mod.run_steps(FakePage(loc_count=0),
                      [{"action": "expect_attached", "selector": "#tak-ada", "timeout_ms": 20}],
                      _ctx())
    ok &= check("expect_attached: tak ada di DOM -> merah konklusif",
                not _by_action(r, "expect_attached")[0]["ok"]
                and _by_action(r, "expect_attached")[0]["conclusive"])
    pg = LateLocatorPage(appear_after=2)
    r = mod.run_steps(pg, [{"action": "expect_attached", "selector": "#modal",
                            "timeout_ms": 2000}], _ctx())
    ok &= check("expect_attached menunggu elemen yang menyusul (bukan baca seketika)",
                _by_action(r, "expect_attached")[0]["ok"] and pg.checks == 3)
    r = mod.run_steps(FakePage(raise_on={"visible"}),
                      [{"action": "expect_attached", "selector": "#x", "timeout_ms": 20}], _ctx())
    ok &= check("expect_attached: locator raise -> merah, bukan crash",
                not _by_action(r, "expect_attached")[0]["ok"])
    r = mod.run_steps(FakePage(loc_count=1),
                      [{"action": "goto", "area": "bo", "path": "/x"},
                       {"action": "expect_attached", "selector": "#x", "timeout_ms": 20}],
                      _ctx(bo_authed=False))
    ok &= check("expect_attached di BO tanpa login -> tak konklusif (gerbang sesi)",
                not r[-1]["conclusive"])

    # --- expect_value: properti .value, di-poll, strip ---
    r = mod.run_steps(FakePage(input_value=" 17661 "),
                      [{"action": "expect_value", "selector": "#dest", "value": "17661",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_value: nilai cocok (sesudah strip) -> lulus",
                _by_action(r, "expect_value")[0]["ok"])
    r = mod.run_steps(FakePage(input_value="0.000000"),
                      [{"action": "expect_value", "selector": "#fs", "value": "1.000000",
                        "timeout_ms": 20}], _ctx())
    res = _by_action(r, "expect_value")[0]
    ok &= check("expect_value: nilai beda -> merah konklusif, pesan memuat got & want",
                not res["ok"] and res["conclusive"]
                and "'0.000000'" in res["message"] and "'1.000000'" in res["message"])
    pg = LateValuePage(appear_after=2, final="14350")
    r = mod.run_steps(pg, [{"action": "expect_value", "selector": "#postcode", "value": "14350",
                            "timeout_ms": 2000}], _ctx())
    ok &= check("expect_value menunggu autofill yang menyusul (\"\" lalu 14350) -> lulus",
                _by_action(r, "expect_value")[0]["ok"] and pg.checks == 3)
    r = mod.run_steps(FakePage(loc_count=0, input_value="x"),
                      [{"action": "expect_value", "selector": "#x", "value": "x",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_value: elemen tak ada -> merah (value=None)",
                not _by_action(r, "expect_value")[0]["ok"]
                and "value=None" in _by_action(r, "expect_value")[0]["message"])
    r = mod.run_steps(FakePage(input_value=None),
                      [{"action": "expect_value", "selector": "div.x", "value": "a",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_value: bukan elemen input (input_value raise) -> merah, bukan crash",
                not _by_action(r, "expect_value")[0]["ok"])
    r = mod.run_steps(FakePage(input_value=""),
                      [{"action": "expect_value", "selector": "#a", "value": "",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_value value \"\" = field kosong -> lulus",
                _by_action(r, "expect_value")[0]["ok"])
    ctx = _ctx()
    ctx["engine"] = "firefox"
    r = mod.run_steps(FakePage(input_value="firefox-alias"),
                      [{"action": "expect_value", "selector": "#alias", "value": "{browser}-alias",
                        "timeout_ms": 20}], ctx)
    ok &= check("expect_value: placeholder {browser} di value disubstitusi",
                _by_action(r, "expect_value")[0]["ok"])

    # --- expect_no_text: ketiadaan teks TERLIHAT yang bertahan ---
    r = mod.run_steps(FakePage(hidden_text="Jalur Nugraha Ekakurir (JNE)"),
                      [{"action": "expect_no_text", "text": "Jalur Nugraha Ekakurir (JNE)",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_no_text: teks hanya di node tersembunyi -> lulus",
                _by_action(r, "expect_no_text")[0]["ok"])
    r = mod.run_steps(FakePage(visible_text="Jalur Nugraha Ekakurir (JNE)"),
                      [{"action": "expect_no_text", "text": "Jalur Nugraha Ekakurir (JNE)",
                        "timeout_ms": 20}], _ctx())
    ok &= check("expect_no_text: teks terlihat -> merah konklusif",
                not _by_action(r, "expect_no_text")[0]["ok"]
                and _by_action(r, "expect_no_text")[0]["conclusive"])
    pg = LatePage(appear_after=1, text="JNE")
    r = mod.run_steps(pg, [{"action": "expect_no_text", "text": "JNE", "timeout_ms": 500}],
                      _ctx())
    ok &= check("expect_no_text MENGAMATI sepanjang batas: teks yang menyusul -> merah",
                not _by_action(r, "expect_no_text")[0]["ok"] and pg.checks > 1)
    pg = LatePage(appear_after=99, text="JNE")
    r = mod.run_steps(pg, [{"action": "expect_no_text", "text": "JNE", "timeout_ms": 300}],
                      _ctx())
    ok &= check("expect_no_text lulus sesudah mengamati sepanjang batas (bukan hijau sekali baca)",
                _by_action(r, "expect_no_text")[0]["ok"] and pg.checks >= 2)

    # --- goto.retries: hanya 5xx yang diulang, hanya percobaan terakhir yang divonis ---
    ok &= check("goto.retries: int 0..5 sah; bool/str/negatif/>5 ditolak",
                sp({"action": "goto", "area": "bo", "path": "/x", "retries": 2}) == []
                and sp({"action": "goto", "path": "/x", "retries": 0}) == []
                and all(any("`retries`" in x for x in sp({"action": "goto", "path": "/x",
                                                           "retries": bad}))
                        for bad in (True, "2", -1, 6)))
    pg = StatusSeqPage([504, 504, 200])
    r = mod.run_steps(pg, [{"action": "goto", "path": "/x", "retries": 2}], _ctx())
    g = _by_action(r, "goto")[0]
    ok &= check("goto.retries 2: 504,504,200 -> lulus, status tiap percobaan dilaporkan",
                g["ok"] and pg.gotos == 3 and "percobaan: 504, 504, 200" in g["message"])
    pg = StatusSeqPage([504, 504, 504, 200])
    r = mod.run_steps(pg, [{"action": "goto", "path": "/x", "retries": 2}], _ctx())
    ok &= check("goto.retries habis: 504 x3 -> merah (batas dihormati, percobaan ke-4 tak terjadi)",
                not _by_action(r, "goto")[0]["ok"] and pg.gotos == 3)
    pg = StatusSeqPage([500, 200])
    r = mod.run_steps(pg, [{"action": "goto", "path": "/x"}], _ctx())
    ok &= check("goto tanpa retries: 500 tak diulang (retry bukan default yang menelan 500 flaky)",
                not _by_action(r, "goto")[0]["ok"] and pg.gotos == 1)
    pg = StatusSeqPage([302, 200])
    r = mod.run_steps(pg, [{"action": "goto", "path": "/x", "retries": 3}], _ctx())
    ok &= check("goto.retries: status < 500 di percobaan pertama -> tak diulang",
                _by_action(r, "goto")[0]["ok"] and pg.gotos == 1)

    # --- select.by ---
    ok &= check("select.by: label/value/index sah; lainnya ditolak; index butuh angka",
                sp({"action": "select", "selector": "#c", "value": "110", "by": "value"}) == []
                and sp({"action": "select", "selector": "#c", "value": "Indonesia"}) == []
                and sp({"action": "select", "selector": "#c", "value": "2", "by": "index"}) == []
                and any("`by` 'id'" in x for x in sp({"action": "select", "selector": "#c",
                                                      "value": "1", "by": "id"}))
                and any("butuh `value` berupa angka" in x
                        for x in sp({"action": "select", "selector": "#c", "value": "dua",
                                     "by": "index"})))
    pg = FakePage()
    mod.run_steps(pg, [{"action": "select", "selector": "#c", "value": "110", "by": "value"},
                       {"action": "select", "selector": "#c", "value": "Indonesia"},
                       {"action": "select", "selector": "#c", "value": "2", "by": "index"}],
                  _ctx())
    sel_log = [e for e in pg.log if e[0] == "select_option"]
    ok &= check("select.by diteruskan ke select_option: value=110, label (default), index=2",
                sel_log == [("select_option", "#c", None, "110"),
                            ("select_option", "#c", "Indonesia", None),
                            ("select_option", "#c", None, None, 2)])
    return ok


def _cek_given():
    """`given` di spec E2E: kondisi yang ditanam di container sebelum langkah browser.

    Hilang sekali karena install psm menimpa runner project yang punya fitur ini sementara
    repo pusat tidak — dan runner yang tak kenal kuncinya menjalankan langkah browser di atas
    keadaan yang salah tanpa bilang apa-apa. Check di sini menjaga dua sisi: bentuk (satu
    pemilik aturan dgn Lapis 5, kunci tak dikenal dilewati) dan eksekusi (gagal = tak
    konklusif dan langkah browser tak dijalankan).
    """
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td) / "gmod"
        e2e = mdir / "tests" / "e2e"
        e2e.mkdir(parents=True)
        step = [{"action": "goto", "area": "fo", "path": "/"}, {"action": "expect_no_fatal"}]
        good_given = ["UPDATE `{prefix}module` SET `version` = '2.0.5' WHERE `name` = 'gmod'",
                      {"sh": "echo planted"}]
        specs = {
            "a-good.json": {"name": "a-good", "description": "d", "given": good_given, "steps": step},
            "b-plain.json": {"name": "b-plain", "steps": step},
            "c-sqlkey.json": {"name": "c-sqlkey", "given": [{"sql": "SELECT 1"}], "steps": step},
            "d-hardprefix.json": {"name": "d-hardprefix", "given": ["UPDATE ps_module SET a=1"],
                                  "steps": step},
            "e-typo.json": {"name": "e-typo", "givne": good_given, "steps": step},
            "f-notlist.json": {"name": "f-notlist", "given": {"sh": "ls"}, "steps": step},
            "g-note.json": {"name": "g-note", "note": "kenapa assertion X dibuang", "steps": step},
            "h-notes.json": {"name": "h-notes", "notes": "ejaan jamak", "steps": step},
            "i-bothnotes.json": {"name": "i-both", "note": "a", "notes": "b", "steps": step},
        }
        for name, body in specs.items():
            (e2e / name).write_text(json.dumps(body), encoding="utf-8")
        found, notes = mod.discover_scenarios(mdir)
        by = {s["source"]: s for s in found}
        joined = "\n".join(notes)
        ok &= check("given: spec sah membawa `given` utuh ke skenario",
                    by.get("a-good.json", {}).get("given") == good_given)
        ok &= check("given: spec tanpa `given` -> given [] (tanpa langkah penanam)",
                    by.get("b-plain.json", {}).get("given") == [])
        ok &= check("given: {\"sql\": ...} dilewati, catatannya menyebut file + `sh`",
                    "c-sqlkey.json" not in by and any("c-sqlkey.json" in n and "sh" in n for n in notes))
        ok &= check("given: `ps_` diketik langsung dilewati (aturan Lapis 5 yang sama)",
                    "d-hardprefix.json" not in by and "d-hardprefix.json" in joined
                    and "{prefix}" in joined)
        ok &= check("given: kunci tak dikenal (`givne`) dilewati, bukan diabaikan diam-diam",
                    "e-typo.json" not in by and any("e-typo.json" in n and "givne" in n
                                                    and "given" in n for n in notes))
        ok &= check("given: `given` bukan list dilewati",
                    "f-notlist.json" not in by and "f-notlist.json" in joined)
        ok &= check("note: komentar tingkat atas `note` diterima (seperti Lapis 5)",
                    "g-note.json" in by and "g-note.json" not in joined)
        ok &= check("note: ejaan jamak `notes` diterima (dinormalisasi ke `note`)",
                    "h-notes.json" in by and "h-notes.json" not in joined)
        ok &= check("note: `note` + `notes` sekaligus dilewati dgn catatan (pilih satu)",
                    "i-bothnotes.json" not in by and "i-bothnotes.json" in joined)

    class _CP:
        def __init__(self, rc, out="", err=""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    exec_spec = {"mode": "docker", "ps_container": "c1", "timeout": 30}
    calls = []

    def fake_exec(rcs):
        it = iter(rcs)

        def _f(session, env, script, timeout):
            calls.append((session, dict(env), script, timeout))
            rc = next(it)
            if rc == "timeout":
                raise subprocess.TimeoutExpired("docker", timeout)
            return _CP(rc, "boom" if rc else "")
        return _f

    with mock.patch.object(mod.fl, "_exec", fake_exec([0, 0])):
        res = mod.apply_given(exec_spec, good_given)
    ok &= check("apply_given: semua sukses -> satu hasil ok (jejak jumlah langkah)",
                len(res) == 1 and res[0]["ok"] and res[0]["action"] == "given" and "2" in res[0]["message"])
    ok &= check("apply_given: SQL naik lewat env PSM_SQL + DB_PRELUDE, bukan diinterpolasi ke shell",
                calls[0][1] == {"PSM_SQL": good_given[0]} and "$PSM_SQL" in calls[0][2]
                and mod._db_prelude() in calls[0][2])
    ok &= check("apply_given: entri sh dijalankan mentah tanpa env",
                calls[1][1] == {} and calls[1][2] == "echo planted")
    ok &= check("apply_given: descriptor eksekutor diteruskan apa adanya, timeout dari descriptor",
                calls[0][0] is exec_spec and calls[0][3] == 30)
    calls.clear()
    with mock.patch.object(mod.fl, "_exec", fake_exec([0, 1, 0])):
        res = mod.apply_given(exec_spec, good_given + [{"sh": "never"}])
    ok &= check("apply_given: entri gagal menghentikan sisanya", len(calls) == 2)
    ok &= check("apply_given: gagal = SATU hasil tak konklusif yang menyebut langkahnya",
                len(res) == 1 and not res[0]["ok"] and not res[0]["conclusive"]
                and "langkah 1" in res[0]["message"] and "boom" in res[0]["message"])
    with mock.patch.object(mod.fl, "_exec", fake_exec(["timeout"])):
        res = mod.apply_given(exec_spec, [{"sh": "sleep 999"}])
    ok &= check("apply_given: timeout docker exec = tak konklusif, bukan exception",
                not res[0]["ok"] and not res[0]["conclusive"] and "timeout" in res[0]["message"])
    calls.clear()
    with mock.patch.object(mod.fl, "_exec", fake_exec([])):
        res = mod.apply_given(None, good_given)
    ok &= check("apply_given: tanpa eksekutor container -> tak konklusif, tak ada exec",
                not calls and not res[0]["ok"] and not res[0]["conclusive"])

    # Skrip SQL dijalankan sungguhan di sh lokal dgn $MYSQL=cat: substitusi prefix + kutip utuh.
    sql = "UPDATE `{prefix}module` SET `version` = '2.0.5' WHERE `name` = 'it''s'"
    cp = subprocess.run(["sh", "-c", mod.GIVEN_SQL_SH], capture_output=True, text=True,
                        env={**os.environ, "PSM_SQL": sql, "DBX": "shop_", "MYSQL": "cat"})
    ok &= check("GIVEN_SQL_SH: {prefix} -> $DBX, kutip tunggal & backtick utuh",
                cp.returncode == 0 and cp.stdout.strip() == sql.replace("{prefix}", "shop_"))
    cp = subprocess.run(["sh", "-c", mod.GIVEN_SQL_SH], capture_output=True, text=True,
                        env={**os.environ, "PSM_SQL": sql, "DBX": "", "MYSQL": "cat"})
    ok &= check("GIVEN_SQL_SH: {prefix} tanpa DBX -> gagal dgn sebab jelas, SQL tak dikirim",
                cp.returncode == 3 and "prefix" in cp.stderr and not cp.stdout.strip())

    # Integrasi _drive_page: given gagal -> langkah browser TAK dijalankan, masuk inconclusive.
    sc = {"name": "g", "source": "g.json", "steps": [{"action": "expect_no_fatal"}],
          "given": [{"sh": "false"}], "requires": None}
    ran = []
    real_run_steps = mod.run_steps

    def spy(page, steps, ctx):
        ran.append(ctx.get("scenario"))
        return real_run_steps(page, steps, ctx)
    ctx = dict(_ctx(), nav_timeout=1000, shop_exec=exec_spec)
    with mock.patch.object(mod.fl, "_exec", fake_exec([1])), mock.patch.object(mod, "run_steps", spy):
        out, _auth = mod._drive_page(_FakeBrowser(FakePage()), "chromium", [sc], ctx)
    ok &= check("_drive_page: given gagal -> run_steps tak dipanggil", ran == [])
    fnd, inc = mod.assemble_findings("9.1.4", [{"browser": "chromium", "scenarios": out}])
    ok &= check("_drive_page: given gagal -> inconclusive, BUKAN finding",
                fnd == [] and len(inc) == 1 and inc[0]["action"] == "given")
    with mock.patch.object(mod.fl, "_exec", fake_exec([0])), mock.patch.object(mod, "run_steps", spy):
        out, _auth = mod._drive_page(_FakeBrowser(FakePage()), "chromium", [sc], ctx)
    ok &= check("_drive_page: given sukses -> langkah browser jalan, hasil given di depan",
                ran == ["g"] and out[0]["results"][0]["action"] == "given"
                and out[0]["results"][0]["ok"] and len(out[0]["results"]) > 1)

    # Integrasi _drive_page: penangkap console memberi `scope` dari location.url.
    class _Msg:
        def __init__(self, typ, text, url):
            self.type, self.text, self.location = typ, text, {"url": url}
    pg = FakePage()

    def fire(page, steps, ctx):
        page._handlers["console"](_Msg("error", "snap", "https://app.midtrans.com/snap.js"))
        page._handlers["console"](_Msg("error", "tema", "http://fo/themes/classic/assets/js/theme.js"))
        page._handlers["console"](_Msg("error", "modul", "http://fo/modules/m/views/js/a.js"))
        page._handlers["console"](_Msg("warning", "bukan error", "http://fo/x.js"))
        page._handlers["pageerror"](RuntimeError("boom"))
        return real_run_steps(page, steps, ctx)
    sc = {"name": "c", "source": "c.json", "steps": [{"action": "expect_no_console_error"}],
          "given": None, "requires": None}
    with mock.patch.object(mod, "run_steps", fire):
        out, _auth = mod._drive_page(_FakeBrowser(pg), "chromium", [sc], dict(_ctx(), nav_timeout=1000))
    got = [(e["text"], e.get("scope")) for e in out[0]["console_errors"]]

    # Penerusan module yang diuji (ctx['mod']) ke penyaring: tanpanya error module lain kembali
    # 'page' dan memblok, tanpa test unit console_scope/pageerror_scope mana pun yang tahu.
    class _PErr(Exception):
        def __init__(self, stack):
            super().__init__("ps_accounts boom")
            self.stack = stack

    def fire_other(page, steps, ctx):
        page._handlers["console"](_Msg("error", "akun", "http://fo/modules/ps_accounts/views/js/n.js"))
        page._handlers["pageerror"](_PErr("TypeError: r is null\n"
                                          "f@http://fo/modules/ps_accounts/views/js/n.js:1:2\n"))
        return real_run_steps(page, steps, ctx)
    with mock.patch.object(mod, "run_steps", fire_other):
        out_o, _a = mod._drive_page(_FakeBrowser(FakePage()), "chromium", [sc], dict(_ctx(), nav_timeout=1000))
    res_o = [r for r in out_o[0]["results"] if r["action"] == "expect_no_console_error"][0]
    ok &= check("_drive_page: module diuji diteruskan -> console & pageerror module lain = other-module, tak memblok",
                [e.get("scope") for e in out_o[0]["console_errors"]] == ["other-module", "other-module"]
                and res_o["ok"] and "2 dari pihak ketiga/theme/module lain tak dinilai" in res_o["message"])
    ok &= check("_drive_page: console & pageerror dari module yang sama -> satu label 'module ps_accounts'",
                res_o["message"].endswith("tak dinilai: module ps_accounts)"))
    lab = mod.out_of_scope_label
    ok &= check("out_of_scope_label: module lain / override theme / host+port / tanpa source -> scope",
                lab({"scope": "other-module", "source": "http://fo/modules/ps_accounts/x.js"}) == "module ps_accounts"
                and lab({"scope": "other-module",
                         "source": "TypeError | f@http://fo/themes/hb/modules/ps_x/a.js:1:2"}) == "module ps_x"
                and lab({"scope": "third-party", "source": "https://cdn.ex:8443/a.js"}) == "cdn.ex:8443"
                and lab({"scope": "theme"}) == "theme" and lab({"scope": "third-party", "source": ""}) == "third-party")
    ok &= check("_drive_page: tiap error console diberi scope (pihak ketiga/theme/page/pageerror)",
                got == [("snap", "third-party"), ("tema", "theme"), ("modul", "page"),
                        ("boom", "page")])
    res = [r for r in out[0]["results"] if r["action"] == "expect_no_console_error"][0]
    ok &= check("_drive_page: expect_no_console_error menilai 2 error page, 2 lainnya disebut",
                not res["ok"] and "2 error" in res["message"]
                and "2 dari pihak ketiga/theme/module lain tak dinilai" in res["message"])
    ok &= check("_drive_page: sumber yang tak dinilai disebut namanya (host pihak ketiga, theme)",
                "tak dinilai: app.midtrans.com, theme)" in res["message"])

    # pageerror_scope: cakupan dari URL di stack; diturunkan hanya bila seluruh frame di luar halaman.
    class _Err(Exception):
        def __init__(self, stack):
            super().__init__("x")
            self.stack = stack
    orig = {("http", "fo")}
    ff_theme = ('TypeError: r is null\nfn@http://fo/themes/hummingbird/assets/js/theme.js?v=1:1:2345\n'
                'g@http://fo/themes/hummingbird/assets/js/theme.js?v=1:1:99\n')
    cr_mixed = ('TypeError: x\n    at a (http://fo/themes/hummingbird/assets/js/theme.js:1:2)\n'
                '    at b (http://fo/modules/m/views/js/a.js:3:4)')
    ok &= check("pageerror_scope: stack seluruhnya theme -> theme; campur module -> page; tanpa URL/stack -> page; CDN -> third-party",
                mod.pageerror_scope(_Err(ff_theme), orig) == "theme"
                and mod.pageerror_scope(_Err(cr_mixed), orig) == "page"
                and mod.pageerror_scope(_Err("TypeError: y\n@debugger eval code:1:1"), orig) == "page"
                and mod.pageerror_scope(RuntimeError("boom"), orig) == "page"
                and mod.pageerror_scope(_Err("e\n    at z (https://cdn.example/x.js:1:1)"), orig) == "third-party"
                and mod.pageerror_scope(_Err("e\nf@http://fo/themes/hb/modules/m/x.js:1:1"), orig) == "page")
    return ok


def _cek_shot_retention():
    """Folder screenshot per-run dipangkas ke N terbaru, tanpa menyentuh run yang masih segar."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "e2e-shots"
        base.mkdir()
        old = time.time() - 3 * 24 * 3600
        names = [f"run-202601{d:02d}-120000" for d in range(1, 15)]   # 14 run lama
        for n in names:
            (base / n / "9.1").mkdir(parents=True)
            png = base / n / "9.1" / "chromium-x.png"
            png.write_bytes(b"x")
            for q in (png, png.parent, base / n):
                os.utime(q, (old, old))
        # Run tertua tapi ISINYA baru disentuh (run paralel / sedang diperiksa): tak boleh dihapus.
        os.utime(base / names[0] / "9.1" / "chromium-x.png", None)
        (base / "bukan-run").mkdir()
        (base / "catatan.txt").write_text("milik orang lain")
        removed = mod.prune_shot_runs(base, keep=10)
        left = sorted(d.name for d in base.iterdir() if d.name.startswith("run-"))
        ok &= check("retensi: simpan keep-1 run lama terbaru (+ run baru = keep)",
                    names[-9:] == [n for n in left if n != names[0]])
        ok &= check("retensi: run yang isinya baru disentuh tak dihapus walau tertua",
                    names[0] in left and names[0] not in removed)
        ok &= check("retensi: hanya folder run-<stempel> yang disentuh",
                    (base / "bukan-run").is_dir() and (base / "catatan.txt").is_file())
        ok &= check("retensi: keep=0 = simpan semua", mod.prune_shot_runs(base, keep=0) == [])
        with mock.patch.dict(os.environ, {"PSM_E2E_SHOT_RUNS_KEEP": "0"}):
            ok &= check("retensi: PSM_E2E_SHOT_RUNS_KEEP=0 mematikan pemangkasan",
                        mod.prune_shot_runs(base) == [])
        stamped = mod.run_shot_dir(str(base))
        ok &= check("run_shot_dir stempel baru memangkas; base berstempel (anak) tak memangkas",
                    Path(stamped).parent == base and mod.run_shot_dir(stamped) == stamped)
        ok &= check("retensi: base tak ada -> [] tanpa exception",
                    mod.prune_shot_runs(Path(td) / "tak-ada", keep=3) == [])
    # Folder run yang di-track git = baseline project: tak pernah dihapus diam-diam.
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "e2e-shots"
        names = [f"run-202601{d:02d}-120000" for d in range(1, 6)]
        for n in names:
            (base / n).mkdir(parents=True)
            (base / n / "x.png").write_bytes(b"x")
            for q in (base / n / "x.png", base / n):
                os.utime(q, (1000, 1000))
        subprocess.run(["git", "init", "-q", td], check=True)
        subprocess.run(["git", "-C", td, "add", f"e2e-shots/{names[0]}"], check=True)
        removed = mod.prune_shot_runs(base, keep=2)
        ok &= check("retensi: run ter-track git dilewati, run tak ter-track tetap dipangkas",
                    names[0] not in removed and (base / names[0]).is_dir()
                    and removed == names[1:4] and mod.git_tracked_children(base) == {names[0]})
    with tempfile.TemporaryDirectory() as td2:
        ok &= check("git_tracked_children: bukan repo -> set kosong",
                    mod.git_tracked_children(td2) == set())
    return ok


def test_shot_retention():
    """Gerbang pytest (lihat test_pulih_aksi_e2e)."""
    assert _cek_shot_retention(), "baris FAIL: tercetak di atas"


def test_given_e2e():
    """Gerbang pytest (lihat test_pulih_aksi_e2e)."""
    assert _cek_given(), "baris FAIL: tercetak di atas"


def test_aksi_attached_value_no_text():
    """Gerbang pytest (lihat test_pulih_aksi_e2e)."""
    assert _cek_attached_value_no_text(), "baris FAIL: tercetak di atas"


def test_pulih_aksi_e2e():
    """Gerbang pytest: ASSERTION, bukan `return bool` — pytest mengabaikan nilai return
    (PytestReturnNotNoneWarning) sehingga check di dalamnya tak ikut memvonis. Check aslinya
    tetap bentuk skrip (mencetak PASS/FAIL & mengembalikan bool) di `_cek_aksi_e2e`."""
    assert _cek_aksi_e2e(), "baris FAIL: tercetak di atas"


def test_pulih_ignore_dan_ulang_ambil():
    """Gerbang pytest untuk `_cek_ignore_dan_ulang_ambil` (lihat test_pulih_aksi_e2e)."""
    assert _cek_ignore_dan_ulang_ambil(), "baris FAIL: tercetak di atas"


class _Req:
    """APIRequestContext tiruan: `get(url, timeout)` -> objek ber-`text()`, atau raise."""
    def __init__(self, body=None, raises=False):
        self.body, self.raises, self.hits = body, raises, []

    def get(self, url, timeout=None):
        self.hits.append((url, timeout))
        if self.raises:
            raise RuntimeError("timeout")
        return type("R", (), {"text": lambda _s: self.body})()


class _ReqPage(FakePage):
    """FakePage + `context.request` (ulang-ambil body mentah) — permukaan Playwright asli."""
    def __init__(self, *, req=None, **kw):
        super().__init__(**kw)
        self.context = type("C", (), {})()
        self.context.request = req


def _cek_ignore_dan_ulang_ambil():
    """Dua fitur yang hilang saat skill di bankwire ditimpa salinan repo (2026-12-08 11:34):
    kunci `ignore` di expect_no_console_error dan ulang-ambil body untuk expect_no_fatal
    sesudah navigasi lewat klik. Dibuktikan lewat `run_steps`/`step_problems` yang ASLI."""
    ok = True
    print("\n[PULIH: ignore, ulang-ambil body]")
    sp = mod.step_problems
    ok &= check("ignore: kunci opsional sah di expect_no_console_error, tak sah di aksi lain",
                sp({"action": "expect_no_console_error", "ignore": "GraphQL"}) == []
                and any("kunci tak dikenal (ignore" in x
                        for x in sp({"action": "expect_no_fatal", "ignore": "x"})))

    def _console(errs, ignore):
        pg = FakePage()
        ctx = {**_wired(pg), "console_sink": errs, "console_base": 0}
        return _by_action(mod.run_steps(pg, [{"action": "expect_no_console_error", "ignore": ignore}],
                                        ctx), "expect_no_console_error")[0]

    g = _console([{"text": "GraphQL execution errors for 'lists'"}], "graphql")
    ok &= check("ignore: derau sesuai pola ditoleransi (case-insensitive) DAN dilaporkan",
                g["ok"] and "1 diabaikan oleh ignore" in g["message"])
    g = _console([{"text": "GraphQL x"}, {"text": "TypeError y"}], "GraphQL")
    ok &= check("ignore: error di luar pola tetap memblok", not g["ok"] and "TypeError" in g["message"])
    g = _console([{"text": "x"}], "([")
    ok &= check("ignore rusak: tak menilai, bukan lulus diam-diam", not g["ok"] and not g["conclusive"])

    # Cakupan console: hanya error milik halaman yang dinilai (diangkat dari patch midtrans).
    orig = mod.shop_origins({"fo": "http://shop.local:8080/", "bo": "http://shop.local:8080/admin1"})
    sc = lambda u: mod.console_scope(u, orig)
    font = ('[JavaScript Error: "downloadable font: download failed (font-family: \\"IBM Plex Sans\\" '
            'style:normal weight:400 src index:0): status=2152398850 source: %s"]')
    ok &= check("console_source: font Firefox tanpa location -> URL di pesan; font module tetap page",
                sc(mod.console_source("", font % "https://fonts.gstatic.com/s/x.woff2")) == "third-party"
                and sc(mod.console_source("", font % "http://shop.local:8080/modules/mymod/f.woff2")) == "page"
                and mod.console_source("", "gagal, source: https://cdn.example/x.js") == ""
                and mod.console_source("http://a/b.js", font % "https://c/d") == "http://a/b.js")
    ok &= check("console_scope: origin toko -> page; host/port/skema lain -> third-party",
                sc("http://shop.local:8080/modules/midtrans/views/js/a.js") == "page"
                and sc("https://app.sandbox.midtrans.com/snap/snap.js") == "third-party"
                and sc("http://shop.local:9090/x.js") == "third-party"
                and sc("https://shop.local:8080/x.js") == "third-party")
    ok &= check("console_scope: aset theme/core -> theme, override module di theme tetap page",
                sc("http://shop.local:8080/themes/classic/assets/js/theme.js") == "theme"
                and sc("http://shop.local:8080/themes/classic/modules/midtrans/views/js/a.js") == "page")
    scm = lambda u: mod.console_scope(u, orig, "midtrans")
    ok &= check("console_scope: aset module lain -> other-module (hanya bila module diuji diberikan); module sendiri & override-nya tetap page",
                scm("http://shop.local:8080/modules/ps_accounts/views/js/notifications.js?ctx=x") == "other-module"
                and scm("http://shop.local:8080/themes/classic/modules/ps_accounts/x.js") == "other-module"
                and scm("http://shop.local:8080/modules/midtrans/views/js/a.js") == "page"
                and scm("http://shop.local:8080/themes/classic/modules/midtrans/a.js") == "page"
                and sc("http://shop.local:8080/modules/ps_accounts/views/js/n.js") == "page"
                and scm("http://shop.local:8080/js/jquery/jquery.js") == "page")
    class _E(Exception):
        def __init__(self, stack):
            super().__init__("x")
            self.stack = stack
    ok &= check("pageerror_scope: stack seluruhnya di module lain -> other-module; ada frame module diuji -> page",
                mod.pageerror_scope(_E("TypeError: r is null\n    at a (http://shop.local:8080/modules/ps_accounts/views/js/notifications.js?ctx=1:1:2)"), orig, "midtrans") == "other-module"
                and mod.pageerror_scope(_E("e\n    at a (http://shop.local:8080/modules/ps_accounts/x.js:1:2)\n    at b (http://shop.local:8080/modules/midtrans/y.js:3:4)"), orig, "midtrans") == "page")
    ok &= check("console_scope: tanpa URL sumber / tanpa origin (inline, blob:) -> page",
                sc("") == "page" and sc(None) == "page" and sc("blob:abc") == "page")
    g = _console([{"text": "snap gagal", "scope": "third-party"},
                  {"text": "theme rusak", "scope": "theme"}], None)
    ok &= check("expect_no_console_error: error pihak ketiga/theme tak memblok tapi disebut",
                g["ok"] and "2 dari pihak ketiga/theme/module lain tak dinilai" in g["message"])
    g = _console([{"text": "snap gagal", "scope": "third-party"},
                  {"text": "TypeError modul", "scope": "page"}, {"text": "lama tanpa scope"}], None)
    ok &= check("expect_no_console_error: error page (dan entri lama tanpa scope) tetap memblok",
                not g["ok"] and "2 error" in g["message"] and "TypeError modul" in g["message"])

    req = _Req(body="<html><b>Fatal error</b>: Uncaught TypeError in x.php")
    pg = _ReqPage(url_after_click="http://fo/setelan", raw_body=None, req=req)
    g = _by_action(mod.run_steps(pg, [{"action": "goto", "path": "/mula"},
                                      {"action": "click", "selector": "#a"},
                                      {"action": "expect_no_fatal"}], _wired(pg)),
                   "expect_no_fatal")[0]
    ok &= check("expect_no_fatal: body navigasi-klik diulang-ambil, fatal tertangkap, ditandai",
                not g["ok"] and g["conclusive"] and "via ulang-ambil GET" in g["message"]
                and req.hits == [("http://fo/setelan", mod.REFETCH_TIMEOUT_MS)])
    pg = _ReqPage(url_after_click="http://fo/setelan", raw_body=None, req=_Req(body="<html>ok</html>"))
    g = _by_action(mod.run_steps(pg, [{"action": "goto", "path": "/mula"},
                                      {"action": "click", "selector": "#a"},
                                      {"action": "expect_no_fatal"}], _wired(pg)),
                   "expect_no_fatal")[0]
    ok &= check("expect_no_fatal: body ulang-ambil bersih -> lulus konklusif", g["ok"] and g["conclusive"])
    for label, page in (("ulang-ambil gagal", _ReqPage(url_after_click="http://fo/s", raw_body=None,
                                                         req=_Req(raises=True))),
                        ("tanpa APIRequestContext", FakePage(url_after_click="http://fo/s", raw_body=None))):
        g = _by_action(mod.run_steps(page, [{"action": "goto", "path": "/mula"},
                                            {"action": "click", "selector": "#a"},
                                            {"action": "expect_no_fatal"}], _wired(page)),
                       "expect_no_fatal")[0]
        ok &= check(f"expect_no_fatal: {label} -> tak menilai", not g["ok"] and not g["conclusive"])
    return ok


def _cek_aksi_e2e():
    """Aksi spec yang pernah hilang dari runner, dibuktikan lewat `run_steps`/`discover_scenarios`
    yang ASLI — bukan cuma namanya ada di SUPPORTED_ACTIONS.

    Regresinya senyap: spec yang menyebut aksi tak dikenal DILEWATI dengan catatan, bukan
    digagalkan — satu run bisa melaporkan `state: pass` sambil men-drive sebagian kecil
    skenario. Yang diuji: tiap cabang benar-benar berbuat, skema param menerima bentuk yang
    dipakai spec bankwire, dan vonisnya (konklusif / tak menilai) benar.
    """
    ok = True
    print("\n[PULIH: expect_absent, dispatch_click, reset_console_baseline, php]")

    # --- kosakata aksi + derivasi cakupan (gerbang e2e_smoke_only) ---
    ok &= check("SUPPORTED_ACTIONS memuat keempat aksi; STEP_KEYS menutupinya",
                all(a in mod.SUPPORTED_ACTIONS for a in
                    ("expect_absent", "dispatch_click", "reset_console_baseline", "php"))
                and set(mod.STEP_KEYS) == set(mod.SUPPORTED_ACTIONS))
    ok &= check("ASSERT_ACTIONS: hanya expect_absent yang terhitung (expect_* turunan otomatis)",
                "expect_absent" in mod.ASSERT_ACTIONS
                and not ({"dispatch_click", "reset_console_baseline", "php"}
                         & set(mod.ASSERT_ACTIONS)))

    def _eng(action):
        return [{"browser": "chromium", "scenarios": [
            {"name": "s", "source": "s.json", "results": [
                {"action": action, "ok": True, "conclusive": True, "message": "",
                 "location": ""}]}]}]

    ok &= check("expect_absent terhitung authored assertion (cakupan + gerbang smoke)",
                mod.count_authored_assertions(_eng("expect_absent")) == 1)
    ok &= check("php/reset_console_baseline TIDAK dihitung sebagai cakupan",
                mod.count_authored_assertions(_eng("php")) == 0
                and mod.count_authored_assertions(_eng("reset_console_baseline")) == 0)

    # --- skema parameter (step_problems): bentuk yang dipakai spec bankwire harus sah ---
    sp = mod.step_problems
    ok &= check("expect_absent: selector wajib, timeout_ms opsional (spec pakai 4000)",
                sp({"action": "expect_absent", "selector": "text=Banner gagal"}) == []
                and sp({"action": "expect_absent", "selector": "#opt",
                       "timeout_ms": 4000}) == []
                and any("`selector` wajib" in x for x in sp({"action": "expect_absent"}))
                and any("timeout_ms" in x for x in sp({"action": "expect_absent",
                                                       "selector": "#o", "timeout_ms": "cepat"})))
    ok &= check("dispatch_click: selector wajib, tanpa opsional (value = aksi salah pilih)",
                sp({"action": "dispatch_click", "selector": "#active_off"}) == []
                and any("kunci tak dikenal (value" in x
                        for x in sp({"action": "dispatch_click", "selector": "#s",
                                     "value": "No"})))
    ok &= check("php: `code` wajib string; `code` TIDAK diperiksa placeholder (lewat mentah)",
                sp({"action": "php", "code": "require '/var/www/html/config/config.inc.php';\n"
                                             "exit(0);\n"}) == []
                and sp({"action": "php", "code": "$x = '{mod}';"}) == []
                and any("`code` wajib" in x for x in sp({"action": "php"})))
    ok &= check("reset_console_baseline: tanpa param; kunci lain ditolak",
                sp({"action": "reset_console_baseline"}) == []
                and any("kunci tak dikenal (selector" in x
                        for x in sp({"action": "reset_console_baseline", "selector": "#x"})))
    _, notes_ukn = _disc({"z.json": {"name": "z", "steps": [{"action": "teleport"}]}})
    ok &= check("pesan 'aksi tak dikenal ... sah:' mendaftarkan keempat aksi",
                len(notes_ukn) == 1 and all(
                    a in notes_ukn[0] for a in ("expect_absent", "dispatch_click",
                                                "php", "reset_console_baseline")))
    ok &= check("spec memakai keempat aksi lolos validasi tanpa catatan",
                _disc({"a-empat-aksi.json": {"name": "empat", "steps": [
                    {"action": "php", "code": "require_once "
                                              "'/var/www/html/config/config.inc.php';\n"
                                              "Db::getInstance()->execute(\"DELETE FROM `t`\");"},
                    {"action": "goto", "area": "bo", "path": "/index.php"},
                    {"action": "dispatch_click", "selector": "#active_off"},
                    {"action": "expect_absent", "selector": "text=could not be completed",
                     "timeout_ms": 4000},
                    {"action": "reset_console_baseline"},
                    {"action": "expect_no_console_error"}]}})[1] == [])

    # --- expect_absent ---
    r = mod.run_steps(FakePage(visible=False, loc_count=2),
                      [{"action": "expect_absent", "selector": "#opt", "timeout_ms": 20}],
                      _ctx())
    ok &= check("expect_absent: elemen ADA tapi display:none -> lulus (bukan kehadiran)",
                _by_action(r, "expect_absent")[0]["ok"])
    r = mod.run_steps(FakePage(visible=True, loc_count=1),
                      [{"action": "expect_absent", "selector": "#opt", "timeout_ms": 20}],
                      _ctx())
    ok &= check("expect_absent: elemen terlihat -> merah & konklusif",
                not _by_action(r, "expect_absent")[0]["ok"]
                and _by_action(r, "expect_absent")[0]["conclusive"])
    pg_late = LateLocatorPage(appear_after=1)
    r = mod.run_steps(pg_late, [{"action": "expect_absent", "selector": "#opt",
                                 "timeout_ms": 500}], _ctx())
    ok &= check("expect_absent MENGAMATI sepanjang batas: opsi yang menyusul -> merah",
                not _by_action(r, "expect_absent")[0]["ok"] and pg_late.checks > 1)
    pg_never = LateLocatorPage(appear_after=99)
    r = mod.run_steps(pg_never, [{"action": "expect_absent", "selector": "#opt",
                                  "timeout_ms": 300}], _ctx())
    ok &= check("expect_absent lulus setelah mengamati sepanjang batas (bukan hijau sekali baca)",
                _by_action(r, "expect_absent")[0]["ok"] and pg_never.checks >= 2)
    r = mod.run_steps(FakePage(raise_on={"visible"}),
                      [{"action": "expect_absent", "selector": "#opt", "timeout_ms": 20}],
                      _ctx())
    ok &= check("expect_absent: selector tak cocok (locator raise) = memang absent -> lulus",
                _by_action(r, "expect_absent")[0]["ok"])
    r = mod.run_steps(FakePage(visible=True),
                      [{"action": "goto", "area": "bo", "path": "/x"},
                       {"action": "expect_absent", "selector": "#o", "timeout_ms": 20}],
                      _ctx(bo_authed=False))
    ok &= check("expect_absent di BO tanpa login -> merah TAPI tak konklusif (gerbang sesi)",
                not r[-1]["ok"] and not r[-1]["conclusive"])

    # --- expect_visible: balapan keterlihatan (regresi 9.1.4/firefox 2026-12-09) ---
    pg_vis = LateVisibleLocatorPage(2)
    r = mod.run_steps(pg_vis, [{"action": "expect_visible", "selector": "#x",
                                "timeout_ms": 2000}], _ctx())
    ok &= check("expect_visible menunggu: terlihat di bacaan ketiga -> ok (bukan baca seketika), "
                "settle 'load' dulu",
                _by_action(r, "expect_visible")[0]["ok"] is True and pg_vis.checks == 3
                and ("wait", "load") in pg_vis.log)
    pg_vis_never = LateVisibleLocatorPage(99)
    r = mod.run_steps(pg_vis_never, [{"action": "expect_visible", "selector": "#x",
                                      "timeout_ms": 300}], _ctx())
    ok &= check("expect_visible mem-poll sampai batas: tak pernah terlihat -> merah konklusif",
                not _by_action(r, "expect_visible")[0]["ok"]
                and _by_action(r, "expect_visible")[0]["conclusive"]
                and pg_vis_never.checks >= 2)
    ok &= check("timeout_ms sah untuk expect_visible (spec boleh memperpendek batas)",
                mod.step_problems({"action": "expect_visible", "selector": "#x",
                                   "timeout_ms": 1000}) == [])
    r = mod.run_steps(FakePage(visible=False),
                      [{"action": "goto", "area": "bo", "path": "/x"},
                       {"action": "expect_visible", "selector": "#x", "timeout_ms": 20}],
                      _ctx(bo_authed=False))
    ok &= check("expect_visible di BO tanpa login -> merah TAPI tak konklusif (gerbang sesi)",
                not r[-1]["ok"] and not r[-1]["conclusive"])

    # --- dispatch_click ---
    ok &= check("DISPATCH_CLICK_JS = MouseEvent 'click' dengan bubbles/cancelable/view",
                "el.dispatchEvent(new MouseEvent('click'" in mod.DISPATCH_CLICK_JS
                and "bubbles: true" in mod.DISPATCH_CLICK_JS
                and "cancelable: true" in mod.DISPATCH_CLICK_JS
                and "view: window" in mod.DISPATCH_CLICK_JS)
    pg_dc = FakePage()
    r = mod.run_steps(pg_dc, [{"action": "dispatch_click", "selector": "#active_off"}], _ctx())
    ev = [e for e in pg_dc.log if e[0] == "locator_evaluate"]
    ok &= check("dispatch_click: JS di-dispatch ke elemen via locator, BUKAN page.click",
                _by_action(r, "dispatch_click")[0]["ok"] and len(ev) == 1
                and ev[0][1] == "#active_off" and mod.DISPATCH_CLICK_JS in ev[0][2])
    ok &= check("dispatch_click tak memanggil page.click (hit-testing dilewati)",
                not any(e[0] == "click" for e in pg_dc.log))
    r = mod.run_steps(FakePage(raise_on={"visible"}),
                      [{"action": "dispatch_click", "selector": "#x"}], _ctx())
    ok &= check("dispatch_click elemen tak tersentuh -> ok False (bukan lulus diam-diam)",
                not _by_action(r, "dispatch_click")[0]["ok"])

    # --- reset_console_baseline ---
    sink = [{"text": "404 aset install"}]
    ctx_ce = {**_ctx(), "console_sink": sink, "console_base": 0}
    r = mod.run_steps(FakePage(), [{"action": "reset_console_baseline"}], ctx_ce)
    ok &= check("reset_console_baseline: lulus & baseline digeser ke ujung sink",
                r[0]["ok"] and r[0]["conclusive"] and ctx_ce["console_base"] == 1)
    sink.append({"text": "TypeError sesudah baseline"})
    r = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}], ctx_ce)
    ok &= check("gerbang sesudah baseline: derau LAMA tak dihitung, error BARU tetap memblok",
                not r[0]["ok"] and "TypeError" in r[0]["message"])
    sink2 = [{"text": "404 lawas"}, {"text": "boom lawas"}]
    ctx_ce2 = {**_ctx(), "console_sink": sink2, "console_base": 0}
    r = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}], ctx_ce2)
    ok &= check("kontrol tanpa baseline: derau sejak awal skenario dihitung (merah)",
                not _by_action(r, "expect_no_console_error")[0]["ok"])
    r = mod.run_steps(FakePage(), [{"action": "reset_console_baseline"},
                                   {"action": "expect_no_console_error"}], ctx_ce2)
    ok &= check("reset_console_baseline + gerbang: derau sebelumnya dilepas -> lulus",
                ctx_ce2["console_base"] == 2
                and _by_action(r, "expect_no_console_error")[0]["ok"])
    r = mod.run_steps(FakePage(), [{"action": "reset_console_baseline"}], _ctx())
    ok &= check("reset_console_baseline tanpa penangkap console: tak menilai (non-konklusif)",
                not r[0]["ok"] and not r[0]["conclusive"])
    r = mod.run_steps(FakePage(), [{"action": "goto", "area": "bo", "path": "/x"},
                                   {"action": "reset_console_baseline"}],
                      {**_ctx(bo_authed=False), "console_sink": [], "console_base": 0})
    ok &= check("reset_console_baseline di BO tanpa login tetap konklusif (hanya geser indeks)",
                r[-1]["ok"] and r[-1]["conclusive"])

    # --- php (eksekutor container; fl._exec di-stub) ---
    ok &= check("_shop_exec_spec: descriptor serial JSON-safe; session absen -> None",
                json.loads(json.dumps(mod._shop_exec_spec(
                    {"mode": "compose", "ps_container": "p", "compose_file": "/c.yml",
                     "project": "prj"}, 5))) == {"mode": "compose", "ps_container": "p",
                                                 "compose_file": "/c.yml", "project": "prj",
                                                 "timeout": 5}
                and mod._shop_exec_spec(None, 5) is None
                and mod._shop_exec_spec({"ps_container": "p"}, 5)["mode"] == "docker")
    asli = mod.fl._exec
    try:
        lihat = {}

        def _ok_exec(session, env, inner, timeout):
            lihat.update(session=session, env=env, inner=inner, timeout=timeout)
            return type("CP", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        mod.fl._exec = _ok_exec
        ctx_php = {**_ctx(), "shop_exec": {"mode": "docker", "ps_container": "ps-x",
                                           "timeout": 30}}
        r = mod.run_steps(FakePage(), [{"action": "php", "code": "$a = 1;"}], ctx_php)
        ok &= check("php: jalan di container sesi ini, code lewat env, inner php -r, timeout spec",
                    _by_action(r, "php")[0]["ok"]
                    and lihat["env"] == {"PSM_PHP_CODE": "$a = 1;"}
                    and lihat["session"]["ps_container"] == "ps-x"
                    and lihat["inner"] == 'php -r "$PSM_PHP_CODE"' and lihat["timeout"] == 30)
        ok &= check("php: `code` multi-baris lewat MENTAH (tanpa substitusi placeholder)",
                    mod.run_steps(FakePage(), [{"action": "php",
                                                "code": "$b = '{browser}';\nexit(0);\n"}],
                                  ctx_php)[0]["ok"]
                    and lihat["env"]["PSM_PHP_CODE"] == "$b = '{browser}';\nexit(0);\n")

        def _bad_exec(session, env, inner, timeout):
            return type("CP", (), {"returncode": 255, "stdout": "",
                                   "stderr": "PHP Fatal error: uncaught exception"})()

        mod.fl._exec = _bad_exec
        g = mod.run_steps(FakePage(), [{"action": "php", "code": "throw new Exception();"}],
                          {**_ctx(), "shop_exec": {"ps_container": "ps-x"}})[0]
        ok &= check("php exit != 0 -> langkah gagal KONKLUSIF (premis = bagian dari test)",
                    not g["ok"] and g["conclusive"] and "php gagal" in g["message"]
                    and "PHP Fatal error" in g["message"])
        noisy = "\n".join(["PHP Deprecated: Constant E_STRICT is deprecated in /var/www/html/"
                           "modules/psshipping/vendor/sentry/Raven/Client.php on line 9"] * 30
                          + ["PHP Fatal error: Uncaught PrestaShopException: seed order gagal"])

        def _noisy_exec(session, env, inner, timeout):
            return type("CP", (), {"returncode": 255, "stdout": "", "stderr": noisy})()

        mod.fl._exec = _noisy_exec
        g = mod.run_steps(FakePage(), [{"action": "php", "code": "seed();"}],
                          {**_ctx(), "shop_exec": {"ps_container": "ps-x"}})[0]
        ok &= check("php gagal: baris Deprecated dibuang & dihitung, fatal di ekor terlihat "
                    "(paymentconfirmation 2026-12-15)",
                    not g["ok"] and "[30 baris Deprecated dibuang]" in g["message"]
                    and "seed order gagal" in g["message"] and "E_STRICT" not in g["message"])
        mod.fl._exec = _bad_exec
        g = mod.run_steps(FakePage(), [{"action": "goto", "area": "bo", "path": "/x"},
                                       {"action": "php", "code": "exit(1);"}],
                          {**_ctx(bo_authed=False),
                           "shop_exec": {"ps_container": "ps-x"}})[-1]
        ok &= check("php di BO tanpa login tetap konklusif (dieksekusi di container, bukan "
                    "lewat sesi browser)", not g["ok"] and g["conclusive"])
        g = mod.run_steps(FakePage(), [{"action": "php", "code": "echo 1;"}], _ctx())[0]
        ok &= check("php tanpa eksekutor container -> tak menilai (bukan pura-pura sukses)",
                    not g["ok"] and not g["conclusive"])
        g = mod.run_steps(FakePage(), [{"action": "php", "code": "   "}],
                          {**_ctx(), "shop_exec": {"ps_container": "p"}})[0]
        ok &= check("php `code` kosong -> tak dieksekusi, tak menilai",
                    not g["ok"] and not g["conclusive"])

        def _slow_exec(session, env, inner, timeout):
            raise subprocess.TimeoutExpired(cmd=["docker", "exec"], timeout=timeout)

        mod.fl._exec = _slow_exec
        g = mod.run_steps(FakePage(), [{"action": "php", "code": "sleep(999);"}],
                          {**_ctx(), "shop_exec": {"ps_container": "p", "timeout": 7}})[0]
        ok &= check("php timeout -> langkah gagal konklusif dengan alasan timeout",
                    not g["ok"] and g["conclusive"] and "timeout" in g["message"])
    finally:
        mod.fl._exec = asli
    return ok


def test_playwright_pinned():
    """Playwright DIKUNCI: header PEP723 == PLAYWRIGHT_VERSION, dan petunjuk pasang browser
    menunjuk `--install-browsers` skrip ini (env uv yang sama -> build browser yang cocok), bukan
    `uv run --with playwright` yang menarik versi terbaru."""
    ok = True
    head = MOD_PATH.read_text(encoding="utf-8").split('"""', 1)[0]
    m = re.search(r'dependencies = \["playwright==([0-9.]+)"\]', head)
    ok &= check("header PEP723 mengunci playwright == PLAYWRIGHT_VERSION",
                bool(m) and m.group(1) == mod.PLAYWRIGHT_VERSION)
    ok &= check("browser image tag == the pinned client version, and it is the headless hint",
                mod.BROWSER_IMAGE == f"mcr.microsoft.com/playwright:v{mod.PLAYWRIGHT_VERSION}-noble"
                and mod.install_hint(["firefox"]) == f"docker pull {mod.BROWSER_IMAGE}")
    quickstart = MOD_PATH.parents[1] / "references" / "e2e-quickstart.md"
    ok &= check("quickstart names the same browser image",
                f"docker pull {mod.BROWSER_IMAGE}\n" in quickstart.read_text(encoding="utf-8"))
    hint = mod.install_hint(["firefox"], True)
    ok &= check("install_hint --headed: uv run <skrip ini> --install-browsers firefox",
                hint.startswith("uv run ") and str(MOD_PATH) in hint
                and hint.endswith("--install-browsers firefox"))
    saved = mod.subprocess.run
    calls = []
    mod.subprocess.run = lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0)
    try:
        rc_ok = mod.main(["--install-browsers", "Firefox"])
        with contextlib.redirect_stderr(io.StringIO()):
            rc_bad = mod.main(["--install-browsers", "netscape"])
    finally:
        mod.subprocess.run = saved
    ok &= check("--install-browsers: playwright install lewat interpreter skrip ini; engine "
                "tak dikenal -> exit 2 tanpa install",
                rc_ok == 0 and rc_bad == 2
                and calls == [[sys.executable, "-m", "playwright", "install", "firefox"]])
    return ok


class _FakeDocker:
    """Stands in for `docker` in the browser-container functions: records every command and
    answers run/port/inspect/rm/logs from the given state."""

    def __init__(self, run_rc=0, running="true", oom="false", port=True):
        self.cmds, self.run_rc, self.running, self.oom, self.port = [], run_rc, running, oom, port

    def __call__(self, cmd, **kw):
        self.cmds.append(list(cmd))
        rc, out, err, verb = 0, "", "", cmd[1]
        if verb == "run":
            rc, err = self.run_rc, "Unable to find image" if self.run_rc else ""
        elif verb == "port":
            rc, out = (0, "127.0.0.1:45678\n") if self.port else (1, "")
        elif verb == "inspect":
            out = self.running if "OOMKilled" not in cmd[3] else f"{self.running} {self.oom}"
        elif verb == "logs":
            out = "boom"
        return subprocess.CompletedProcess(cmd, rc, out, err)

    def verbs(self):
        return [c[1] for c in self.cmds]


def test_browser_container():
    """Headless browsers run in a container: command, lifecycle, and results that are dropped
    when the container did not survive the pass."""
    ok = True
    print("\n[browser container]")
    cmd = mod._browser_run_cmd("psm-fl-browser-x", "/pkg", "s3cret")
    text = " ".join(cmd)
    ok &= check("run command: never pulls, loopback-only port, own package read-only, memory and "
                "swap limit, unprivileged user, secret path",
                "--pull never" in text and f"-p 127.0.0.1::{mod.BROWSER_PORT}" in text
                and "-v /pkg:/opt/playwright:ro" in text and "--user pwuser" in text
                and "--memory 4g --memory-swap 4g --cpus 2" in text
                and text.endswith("--path /s3cret") and mod.BROWSER_IMAGE in cmd)
    with mock.patch.dict(mod.fl.CONTAINER_LIMITS, {"browser": {"memory": "6g", "cpus": "2"}}):
        ok &= check("run command: psm_e2e_browser_memory sets the limit",
                    "--memory 6g --memory-swap 6g" in " ".join(mod._browser_run_cmd("x", "/p", "s")))
    ok &= check("run command: ownership labels, but never a shop slot label",
                f"{mod.fl.LABEL_RUN}={mod.fl.RUN_ID}" in cmd and mod.fl.LABEL_SLOTS not in text)

    with mock.patch.object(mod.fl, "image_present", lambda i: i == mod.BROWSER_IMAGE), \
            mock.patch.object(mod, "host_browser_available", lambda e: e == "firefox"):
        ok &= check("availability: headless asks for the image, --headed for the host binary",
                    mod.browser_available("chromium") and not mod.browser_available("netscape")
                    and mod.browser_available("firefox", True)
                    and not mod.browser_available("chromium", True))
    with mock.patch.object(mod.fl, "image_present", lambda i: False), \
            mock.patch.object(mod, "host_browser_available", lambda e: True):
        ok &= check("no image: a host browser is not used as a silent replacement",
                    not mod.browser_available("chromium"))

    def drive(docker, page=None, answers=True, headed=False):
        seen = {}

        class Browser:
            def close(self):
                seen["closed"] = True

        class Type:
            def launch(self, **kw):
                seen["launch"] = kw
                return Browser()

            def connect(self, ws, **kw):
                seen["connect"] = (ws, kw)
                return Browser()

        @contextlib.contextmanager
        def fake_pw():
            yield mock.Mock(chromium=Type())

        # The unit tests run without the playwright package: stand-ins for the two imports.
        pkg = types.ModuleType("playwright")
        pkg.__file__ = "/env/playwright/__init__.py"
        api = types.ModuleType("playwright.sync_api")
        api.sync_playwright = fake_pw
        page = page or (lambda b, e, sc, ctx: ([{"name": "x"}], True))
        with mock.patch.object(mod.subprocess, "run", docker), \
                mock.patch.dict(sys.modules, {"playwright": pkg, "playwright.sync_api": api}), \
                mock.patch.object(mod, "_answers_http", lambda port: answers), \
                mock.patch.object(mod, "BROWSER_START_TIMEOUT", 1), \
                mock.patch.object(mod, "_drive_page", page):
            try:
                return mod.drive_engine("chromium", [], {}, headed=headed), seen
            except mod.fl.JobStopped:
                return "stopped", seen

    d = _FakeDocker()
    r, seen = drive(d)
    name = d.cmds[0][d.cmds[0].index("--name") + 1]
    secret = d.cmds[0][-1]
    ok &= check("pass: connects to the published port with the secret path and tunnels the network",
                r["launch_error"] is None and r["scenarios"] == [{"name": "x"}] and r["bo_authed"]
                and seen["connect"] == (f"ws://127.0.0.1:45678{secret}", {"expose_network": "*"})
                and "launch" not in seen and seen["closed"])
    ok &= check("pass: exactly this container is removed at the end",
                d.cmds[-1] == ["docker", "rm", "-f", "-v", name] and d.verbs().count("rm") == 1
                and name.startswith(mod.fl.CONTAINER_PREFIX + "-"))
    d = _FakeDocker(oom="true")
    r, _ = drive(d)
    ok &= check("browser killed at the memory limit: results dropped, launch_error names the setting",
                r["scenarios"] == [] and r["bo_authed"] is False and "batas memori" in r["launch_error"]
                and "psm_e2e_browser_memory" in r["launch_error"])
    d = _FakeDocker(running="false")
    r, _ = drive(d)
    ok &= check("container gone after the pass: results dropped",
                r["scenarios"] == [] and "berhenti" in (r["launch_error"] or ""))
    d = _FakeDocker(run_rc=125)
    r, seen = drive(d)
    ok &= check("start failure: launch_error, no connection, container still removed",
                "gagal start" in r["launch_error"] and not seen and d.verbs() == ["run", "rm"])
    d = _FakeDocker(running="false", port=False)
    r, seen = drive(d, answers=False)
    ok &= check("server exits at start: launch_error carries the container log, removed",
                "boom" in r["launch_error"] and not seen and d.verbs()[-1] == "rm")

    def stop(*a):
        raise mod.fl.JobStopped()
    d = _FakeDocker()
    r, _ = drive(d, page=stop)
    ok &= check("stop signal during the pass: propagates and the container is removed",
                r == "stopped" and d.verbs()[-1] == "rm")
    d = _FakeDocker()
    r, seen = drive(d, headed=True)
    ok &= check("--headed: host browser, no container", d.cmds == [] and "connect" not in seen
                and seen["launch"] == {"headless": False} and r["launch_error"] is None)
    return ok


def main():
    ok = True
    ok &= test_playwright_pinned()
    ok &= test_browser_container()

    # --- parse_browsers ---
    ok &= check("browsers 'chromium,firefox'", mod.parse_browsers("chromium,firefox") == ["chromium", "firefox"])
    ok &= check("browsers None -> default skrip", mod.parse_browsers(None) == ["chromium", "firefox"])
    ok &= check("browsers case-insensitif + dedup",
                mod.parse_browsers("Chromium, FIREFOX, chromium") == ["chromium", "firefox"])

    def _cfg_err(raw):
        try:
            mod.parse_browsers(raw)
        except mod.fl.CellConfigError:
            return True
        return False
    # Fallback diam-diam ke default DIGANTI normalizer bersama (cell-contract > Configured
    # cells): typo engine / daftar kosong adalah input error (main: exit 2), bukan cakupan lain.
    ok &= check("browsers kosong -> input error (bukan default diam-diam)", _cfg_err(""))
    ok &= check("browsers dgn satu engine tak didukung -> input error", _cfg_err("chromium,safari"))
    ok &= check("browsers semua invalid -> input error", _cfg_err("safari,ie"))

    # --- default timeout navigasi: flashlight dingin butuh >20s (kompilasi Smarty/Symfony) ---
    ok &= check("DEFAULT_NAV_TIMEOUT_S = 60 (anti false-positive 'halaman rusak' saat cold start)",
                mod.DEFAULT_NAV_TIMEOUT_S == 60)

    # --- tag-map: --extra-tag-map MENAMBAH (mirror --extra-rules), --tag-map MENGGANTI ---
    ok &= check("extra tag-map menambal 1 versi tanpa menjatuhkan sisanya (fix void Lapis 2)",
                mod.fl.parse_tag_map("", "9.2=9.2.0-nginx") ==
                {**mod.fl.DEFAULT_TAG_MAP, "9.2": "9.2.0-nginx"})
    ok &= check("tag-map penuh MENGGANTI peta default",
                mod.fl.parse_tag_map("9.1=custom") == {"9.1": "custom"})
    ok &= check("extra menang atas base utk versi yang sama",
                mod.fl.parse_tag_map("9.1=a", "9.1=b") == {"9.1": "b"})

    # --- host_port_from_domain / host_from_domain ---
    ok &= check("port 'localhost:8000' -> 8000", mod.host_port_from_domain("localhost:8000") == 8000)
    ok &= check("port tanpa ':' -> default 8000", mod.host_port_from_domain("localhost") == 8000)
    ok &= check("port host lain -> 9999", mod.host_port_from_domain("example.com:9999") == 9999)
    # Host DIPERTAHANKAN, cuma port yang mengambang: PS_DOMAIN yang di-set operator adalah
    # domain yang dikira toko miliknya; Lapis 4 harus men-drive host yang sama.
    ok &= check("host 'shop.local:9100' -> 'shop.local'", mod.host_from_domain("shop.local:9100") == "shop.local")
    ok &= check("host tanpa port -> apa adanya", mod.host_from_domain("shop.local") == "shop.local")
    ok &= check("host kosong -> localhost", mod.host_from_domain("") == "localhost")

    # --- pick_free_host_port (port dinamis: dua sesi paralel tak rebutan bind) ---
    import socket as _sock
    p_free = mod.pick_free_host_port(0)
    ok &= check("port 0 -> ephemeral bebas (>0)", isinstance(p_free, int) and p_free > 0)
    # preferred yang BEBAS dikembalikan apa adanya
    probe = _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
    probe.bind(("", 0))
    free_pref = probe.getsockname()[1]
    probe.close()
    ok &= check("preferred bebas -> dipakai apa adanya",
                mod.pick_free_host_port(free_pref) == free_pref)
    # preferred yang TERPAKAI -> jatuh ke port lain yang bebas
    held = _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
    held.setsockopt(_sock.SOL_SOCKET, _sock.SO_REUSEADDR, 1)
    held.bind(("", 0))
    held.listen(1)
    taken = held.getsockname()[1]
    alt = mod.pick_free_host_port(taken)
    ok &= check("preferred terpakai -> port berbeda & bebas", isinstance(alt, int) and alt > 0)
    held.close()
    # base_urls konsisten dengan port yang dipilih dinamis
    fo_dyn, _ = mod.base_urls(f"localhost:{p_free}", "admin-dev")
    ok &= check("base_urls memakai port dinamis", fo_dyn == f"http://localhost:{p_free}")
    # deteksi tabrakan port utk jalur retry
    ok &= check("_is_port_conflict kenal 'address already in use'",
                mod._is_port_conflict("docker: Error ... address already in use."))
    ok &= check("_is_port_conflict kenal 'already allocated'",
                mod._is_port_conflict("Bind for 0.0.0.0:8000 failed: port is already allocated"))
    ok &= check("_is_port_conflict tolak error lain",
                not mod._is_port_conflict("no such image"))
    # status END bring-up: tabrakan port = retry rutin (port-bentrok), lainnya gagal
    ok &= check("bring-up tabrakan port -> END port-bentrok",
                mod.fl._bring_up_status("Bind for 0.0.0.0:8000 failed: port is already allocated")
                == "port-bentrok")
    ok &= check("bring-up error lain -> END gagal",
                mod.fl._bring_up_status("docker compose up gagal: no such image") == "gagal")
    # port pilihan per versi: versi serentak satu run tak memperebutkan port dasar yang sama
    ok &= check("offset versi major*10+minor (1.7.8.11 -> 17, 8.1.6 -> 81, 9.1.4 -> 91, 10.0 -> 100)",
                [mod.version_port_offset(v) for v in ("1.7.8.11", "8.1.6", "9.1.4", "10.0.0")]
                == [17, 81, 91, 100])
    ok &= check("versi tak terbaca -> offset 0",
                mod.version_port_offset("nightly") == 0 and mod.version_port_offset(None) == 0)
    prefs = [mod.preferred_host_port("localhost:8000", v) for v in ("1.7.8.11", "8.1.6", "9.1.4")]
    ok &= check("preferred_host_port: 8017/8081/8091, semuanya berbeda",
                prefs == [8017, 8081, 8091] and len(set(prefs)) == 3)
    ok &= check("preferred_host_port memakai port config sebagai dasar (9100 + 91)",
                mod.preferred_host_port("shop.local:9100", "9.1.4") == 9191)
    ok &= check("preferred_host_port tak melewati 65535 (jatuh ke port dasar)",
                mod.preferred_host_port("localhost:65500", "9.1.4") == 65500)

    # --- base_urls ---
    fo, bo = mod.base_urls("localhost:8000", "admin-dev")
    ok &= check("base fo", fo == "http://localhost:8000")
    ok &= check("base bo (folder admin)", bo == "http://localhost:8000/admin-dev")
    _, bo2 = mod.base_urls("localhost:8000", "/admin-dev/")
    ok &= check("admin_path slash dinormalkan", bo2 == "http://localhost:8000/admin-dev")

    # --- substitute ---
    s = mod.substitute("{fo}/a {bo}/b mod={mod}", _ctx())
    ok &= check("substitute {fo}/{bo}/{mod}", s == "http://fo/a http://bo/b mod=m")
    ok &= check("substitute {browser} -> engine aktif (nama data unik per-browser, DB bersama)",
                mod.substitute("data-{browser}", {**_ctx(), "engine": "firefox"}) == "data-firefox")

    # --- universal_smoke ---
    sm = mod.universal_smoke()
    ok &= check("smoke source builtin & punya langkah", sm["source"] == "builtin" and len(sm["steps"]) >= 4)
    ok &= check("smoke sentuh FO & BO",
                any(st.get("area") == "fo" for st in sm["steps"]) and
                any(st.get("area") == "bo" for st in sm["steps"]))
    ok &= check("smoke memicu login BO (_needs_bo)", mod._needs_bo([sm]) is True)
    ok &= check("_needs_bo False bila hanya FO",
                mod._needs_bo([{"steps": [{"action": "goto", "area": "fo"}]}]) is False)

    # --- run_steps: smoke bersih -> semua ok; BO tak konklusif tanpa login ---
    pg_sm = FakePage()
    res = mod.run_steps(pg_sm, sm["steps"], _wired(pg_sm))
    ok &= check("smoke bersih -> semua langkah ok", all(r["ok"] for r in res))
    fo_nofatal = _by_action(res, "expect_no_fatal")
    ok &= check("FO expect_no_fatal konklusif", fo_nofatal[0]["conclusive"] is True)
    # enh-2 (ronde-6): konklusivitas per-AKSI, bukan per-AREA. expect_no_fatal menilai RESPONS
    # server, sah tanpa auth → BO expect_no_fatal KONKLUSIF walau tak login. Dulu dikunci per-area
    # (tak konklusif tanpa login) sehingga BO 500-fatal → login gagal → assertion yang harusnya
    # menangkap fatal itu dilucuti → pass palsu. Assert lama ("TAK konklusif") membekukan cacat.
    ok &= check("BO expect_no_fatal KONKLUSIF tanpa login (aksi menilai respons server)",
                fo_nofatal[-1]["conclusive"] is True)
    # Aksi yang butuh SESI tetap tak konklusif tanpa auth (isi ber-auth tak bisa diverifikasi):
    bo_vis = mod.run_steps(FakePage(), [{"action": "goto", "area": "bo", "path": "/x"},
                                        {"action": "expect_visible", "selector": "#panel"}],
                           _wired(FakePage()))
    ok &= check("BO expect_visible (butuh auth) TAK konklusif tanpa login",
                _by_action(bo_vis, "expect_visible")[0]["conclusive"] is False)
    # Keanggotaan SESSION_INDEPENDENT_ACTIONS dijaga per-elemen (verifier ronde-6: mutasi
    # membuang 'goto' dari tuple LOLOS senyap = regresi menelanjangi BO tanpa-auth bisa masuk).
    bo_goto = mod.run_steps(FakePage(status=500),
                            [{"action": "goto", "area": "bo", "path": "/x"}], _wired(FakePage(status=500)))
    ok &= check("BO goto KONKLUSIF tanpa login (menilai status server) — jaga keanggotaan tuple",
                _by_action(bo_goto, "goto")[0]["conclusive"] is True)
    # expect_no_console_error SENGAJA di LUAR set: tanpa login halaman termuat = login page,
    # bukan BO module -> memblok atas derau console login = misattribusi. Konklusif hanya
    # lewat bo_authed. (verifier: keanggotaannya di set dulu tak dijaga & memang tak diinginkan.)
    bo_ce = mod.run_steps(FakePage(), [{"action": "goto", "area": "bo", "path": "/x"},
                                       {"action": "expect_no_console_error"}],
                          {**_wired(FakePage()), "console_sink": [], "console_base": 0})
    ok &= check("BO expect_no_console_error TAK konklusif tanpa login (bukan session-independent)",
                _by_action(bo_ce, "expect_no_console_error")[0]["conclusive"] is False)
    # enh-2 inti — BO yang 500-fatal tanpa login: expect_no_fatal konklusif & GAGAL → temuan
    # MEMBLOK lewat assemble_findings (bukan inconclusive). Sebelum fix: conclusive False →
    # temuan jatuh ke inconclusive → pass=true atas BO mati. Diuji lewat assemble_findings,
    # bukan cuma run_steps, karena di situ kanal konklusif→memblok ditentukan.
    pg_bo500 = FakePage(status=500, raw_body="<html><body>Fatal error: Call to undefined Psm::x()</body></html>")
    bo500 = mod.run_steps(pg_bo500, [{"action": "goto", "area": "bo", "path": "/index.php?controller=AdminModules"},
                                     {"action": "expect_no_fatal"}], _wired(pg_bo500))
    bo500_nf = _by_action(bo500, "expect_no_fatal")[0]
    ok &= check("BO 500-fatal tanpa login: expect_no_fatal konklusif & gagal",
                bo500_nf["conclusive"] is True and bo500_nf["ok"] is False)
    f_bo, inc_bo = mod.assemble_findings("9.1", [{"browser": "chromium", "scenarios": [
        {"name": "psm-universal-smoke", "source": "builtin", "results": bo500}]}])
    ok &= check("BO 500-fatal -> temuan konklusif MEMBLOK (bukan inconclusive; anti false-pass)",
                len(f_bo) >= 1 and any(f["severity"] == "error" for f in f_bo))
    # Kontrol positif: BO SEHAT tanpa login (redirect AdminLogin 200, tak ada fatal) → tak ada
    # false-block walau expect_no_fatal kini konklusif.
    bo_ok = mod.run_steps(FakePage(), sm["steps"], _wired(FakePage()))
    f_ok, _ = mod.assemble_findings("9.1", [{"browser": "chromium", "scenarios": [
        {"name": "psm-universal-smoke", "source": "builtin", "results": bo_ok}]}])
    ok &= check("BO sehat tanpa login -> nol temuan memblok (konklusif tak berarti false-block)",
                f_ok == [])

    # --- run_steps: fatal terdeteksi (status 500 & tanda fatal) ---
    r500 = mod.run_steps(FakePage(status=500), [{"action": "goto", "area": "fo", "path": "/"},
                                                {"action": "expect_no_fatal"}], _ctx())
    ok &= check("status 500 -> goto ok False & expect_no_fatal gagal",
                _by_action(r500, "goto")[0]["ok"] is False and _by_action(r500, "expect_no_fatal")[0]["ok"] is False)
    pg_fatal = FakePage(raw_body="<html><body><b>Fatal error</b>: boom</body></html>")
    rfatal = mod.run_steps(pg_fatal, [{"action": "goto", "area": "fo", "path": "/"},
                                      {"action": "expect_no_fatal"}], _wired(pg_fatal))
    ok &= check("tanda 'Fatal error' di body mentah -> expect_no_fatal gagal (konklusif)",
                _by_action(rfatal, "expect_no_fatal")[0]["ok"] is False
                and _by_action(rfatal, "expect_no_fatal")[0]["conclusive"] is True)

    # REGRESI CRITICAL: fatal PHP memotong render DI TENGAH <script> (status tetap 200).
    # Body MENTAH tak punya </script>, jadi _SCRIPT_RE tak match & fatalnya tetap terlihat.
    # Cek lama membaca page.content() — DOM terserialisasi yang MENUTUP tag itu — sehingga
    # seluruh fatal tersapu strip dan smoke universal LOLOS KONKLUSIF atas toko rusak.
    pg_trunc = FakePage(
        html='<html><body><div>toko</div><script>var t={"a":1};\n<b>Fatal error</b>: boom</script></body></html>',
        raw_body='<html><body><div>toko</div><script>var t={"a":1};\n<b>Fatal error</b>: boom')
    rtrunc = mod.run_steps(pg_trunc, [{"action": "goto", "area": "fo", "path": "/"},
                                      {"action": "expect_no_fatal"}], _wired(pg_trunc))
    ok &= check("fatal memotong render di tengah <script> -> GAGAL konklusif (anti false-pass)",
                _by_action(rtrunc, "expect_no_fatal")[0]["ok"] is False
                and _by_action(rtrunc, "expect_no_fatal")[0]["conclusive"] is True)
    ok &= check("mock jujur: DOM terserialisasi MENUTUP script (kalau dibaca, fatal tersapu)",
                mod.fatal_sign_in(pg_trunc._html) is None and mod.fatal_sign_in(pg_trunc._raw_body) == "Fatal error")

    # Kamus terjemahan di script TERTUTUP pada body mentah -> bukan fatal (anti false-block)
    pg_dict = FakePage(raw_body='<html><head><script>var t={"e":"There was an error"};</script></head>'
                                '<body>ok</body></html>')
    rdict = mod.run_steps(pg_dict, [{"action": "goto", "area": "fo", "path": "/"},
                                    {"action": "expect_no_fatal"}], _wired(pg_dict))
    ok &= check("frasa generik di <script> TERTUTUP (kamus terjemahan) -> BUKAN fatal",
                _by_action(rdict, "expect_no_fatal")[0]["ok"] is True)

    # Body mentah tak tertangkap -> TAK menilai (tak konklusif), bukan menebak dari DOM
    pg_nobody = FakePage(raw_body=None, html="<b>Fatal error</b>: boom")
    rnobody = mod.run_steps(pg_nobody, [{"action": "goto", "area": "fo", "path": "/"},
                                        {"action": "expect_no_fatal"}], _wired(pg_nobody))
    nf = _by_action(rnobody, "expect_no_fatal")[0]
    ok &= check("tanpa body mentah -> tak konklusif & disurface (bukan tebakan dari DOM)",
                nf["ok"] is False and nf["conclusive"] is False and "mentah" in nf["message"])

    # --- _track_document: jalur listener (navigasi dipicu klik, bukan goto) ---
    sink = {}
    mod._track_document(sink, _FakeResp("http://x/a", "<b>Fatal error</b>: boom"))
    ok &= check("_track_document simpan body dokumen dikunci URL", sink.get("http://x/a") is not None)
    mod._track_document(sink, _FakeResp("http://x/img.png", "binari", kind="image"))
    ok &= check("_track_document abaikan non-dokumen (iframe/subresource tak mencemari)",
                "http://x/img.png" not in sink)

    class _RaisingResp(_FakeResp):
        def text(self):
            raise RuntimeError("body tak tersedia (redirect)")
    mod._track_document(sink, _RaisingResp("http://x/b", ""))
    ok &= check("_track_document: body tak terbaca -> sink tak terisi (tak crash, degrade jujur)",
                "http://x/b" not in sink)

    # body basi TAK dipakai: sink punya URL lain, halaman kini di URL berbeda
    pg_stale = FakePage(raw_body=None)
    stale_ctx = {**_ctx(), "doc": {"http://lama": "<b>Fatal error</b>: lama"}}
    pg_stale.url = "http://baru"
    rstale = mod.run_steps(pg_stale, [{"action": "expect_no_fatal"}], stale_ctx)
    ok &= check("body basi URL lain -> tak dipakai (tak konklusif), bukan divonis dari halaman lama",
                rstale[0]["conclusive"] is False and rstale[0]["ok"] is False)

    # --- run_steps: expect_visible / expect_text ---
    rvis = mod.run_steps(FakePage(visible=False), [{"action": "expect_visible", "selector": "#x"}], _ctx())
    ok &= check("expect_visible False -> gagal", rvis[0]["ok"] is False)
    pg_text = FakePage(visible_text="Update successful")
    rtext = mod.run_steps(pg_text,
                          [{"action": "expect_text", "text": "successful"},
                           {"action": "expect_text", "text": "tak-ada"}], _ctx())
    ok &= check("expect_text terlihat -> ok, tak ada -> gagal",
                rtext[0]["ok"] is True and rtext[1]["ok"] is False)
    ok &= check("expect_text settle 'load' dulu (anti false-fail timing pasca submit/redirect)",
                ("wait", "load") in pg_text.log)
    rsettle = mod.run_steps(FakePage(visible_text="x", raise_on={"load"}),
                            [{"action": "expect_text", "text": "x"}], _ctx())
    ok &= check("expect_text: settle raise -> best-effort, assertion tetap dievaluasi",
                rsettle[0]["ok"] is True)
    # REGRESI: teks HANYA di node tersembunyi (template growl/modal BO) -> HARUS gagal.
    # get_by_text tanpa filter menghitung node display:none -> simpan GAGAL terbaca lolos.
    pg_hidden = FakePage(visible_text="Invalid security token", hidden_text="Update successful")
    rhidden = mod.run_steps(pg_hidden, [{"action": "expect_text", "text": "successful"}],
                            _ctx(bo_authed=True))
    ok &= check("expect_text: teks hanya di node tersembunyi -> GAGAL (anti false-pass)",
                rhidden[0]["ok"] is False)
    ok &= check("mock jujur: tanpa filter(visible=True) node tersembunyi TERHITUNG",
                pg_hidden.get_by_text("successful").count() == 1
                and pg_hidden.get_by_text("successful").filter(visible=True).count() == 0)

    # --- run_steps: click/fill sukses & exception -> gagal ---
    rcf = mod.run_steps(FakePage(), [{"action": "fill", "selector": "#a", "value": "1"},
                                     {"action": "click", "selector": "#b"}], _ctx())
    ok &= check("fill+click sukses -> ok", all(r["ok"] for r in rcf))
    rexc = mod.run_steps(FakePage(raise_on={"goto"}), [{"action": "goto", "area": "fo", "path": "/"}], _ctx())
    ok &= check("goto exception -> ok False (assertion gagal)", rexc[0]["ok"] is False)

    # --- run_steps: click_optional — klik bila elemen ada, lewati tanpa gagal bila tidak ---
    ok &= check("click_optional terdaftar di SUPPORTED_ACTIONS (lolos validasi spec authored)",
                "click_optional" in mod.SUPPORTED_ACTIONS)
    pg_opt = FakePage()
    ropt = mod.run_steps(pg_opt, [{"action": "click_optional", "selector": "#tok-ok"}], _ctx())
    ok &= check("click_optional elemen ada -> diklik & ok",
                ropt[0]["ok"] is True and ("click", "#tok-ok") in pg_opt.log)
    pg_opt0 = FakePage(loc_count=0)
    ropt0 = mod.run_steps(pg_opt0, [{"action": "click_optional", "selector": "#tok-ok"}], _ctx())
    ok &= check("click_optional elemen tak ada -> dilewati tanpa gagal (tak ada klik)",
                ropt0[0]["ok"] is True and not any(e[0] == "click" for e in pg_opt0.log))
    ropt_exc = mod.run_steps(FakePage(raise_on={"click"}),
                             [{"action": "click_optional", "selector": "#x"}], _ctx())
    ok &= check("click_optional elemen ada tapi klik raise -> ok False", ropt_exc[0]["ok"] is False)
    # --- run_steps: select (penggerak) & wait_for_text (assertion yang sabar) ---
    pg_sel = FakePage()
    rsel = mod.run_steps(pg_sel, [{"action": "select", "selector": "select[name=id_country]",
                                   "value": "Indonesia"}], _ctx())
    ok &= check("select -> ok & memanggil select_option", rsel[0]["ok"] is True
                and ("select_option", "select[name=id_country]", "Indonesia", None) in pg_sel.log)
    ok &= check("select memilih lewat LABEL, bukan value (id numerik beda antar instalasi)",
                pg_sel.log[-1][2] == "Indonesia" and pg_sel.log[-1][3] is None)
    rsel_sub = mod.run_steps(FakePage(), [{"action": "select", "selector": "#s",
                                           "value": "{browser}"}],
                             {**_ctx(), "browser": "chromium"})
    ok &= check("select mensubstitusi placeholder di value", rsel_sub[0]["ok"] is True)
    rsel_err = mod.run_steps(FakePage(raise_on=["select"]),
                             [{"action": "select", "selector": "#s", "value": "X"}], _ctx())
    ok &= check("select gagal (opsi/elemen tak ada) -> ok False", rsel_err[0]["ok"] is False)

    # Halaman yang teksnya baru muncul: inilah yang membedakan wait_for_text dari expect_text.
    pg_late = LatePage(appear_after=2, text="Please send us your payment",
                       visible_text="")
    rwait = mod.run_steps(pg_late, [{"action": "wait_for_text",
                                     "text": "Please send us your payment",
                                     "timeout_ms": 5000}], _ctx())
    ok &= check("wait_for_text MENUNGGU teks yang menyusul -> ok",
                rwait[0]["ok"] is True and pg_late.checks > 2)
    pg_never = FakePage(visible_text="halaman lain")
    rwait_no = mod.run_steps(pg_never, [{"action": "wait_for_text", "text": "tak pernah ada",
                                         "timeout_ms": 50}], _ctx())
    ok &= check("wait_for_text teks tak pernah muncul -> ok False (bukan menggantung)",
                rwait_no[0]["ok"] is False)
    pg_hidden = FakePage(visible_text="", hidden_text="Please send us your payment")
    rwait_hid = mod.run_steps(pg_hidden, [{"action": "wait_for_text",
                                           "text": "Please send us your payment",
                                           "timeout_ms": 50}], _ctx())
    ok &= check("wait_for_text mengabaikan teks TERSEMBUNYI (template growl BO)",
                rwait_hid[0]["ok"] is False)
    rukn = mod.run_steps(FakePage(), [{"action": "teleport"}], _ctx())
    ok &= check("aksi tak dikenal -> ok False & tak konklusif (bukan silent pass)",
                rukn[0]["ok"] is False and rukn[0]["conclusive"] is False)
    ukn_f, ukn_inc = mod.assemble_findings("9.1", [{"browser": "chromium", "scenarios": [
        {"name": "typo", "source": "typo.json", "results": rukn}]}])
    ok &= check("aksi tak dikenal -> kanal inconclusive (tak memblok, tak hilang)",
                ukn_f == [] and len(ukn_inc) == 1 and ukn_inc[0]["action"] == "teleport")

    # --- run_steps: expect_no_console_error (baca console_sink sejak console_base) ---
    rce_clean = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}],
                              {**_ctx(), "console_sink": [], "console_base": 0})
    ok &= check("expect_no_console_error tanpa error -> ok", rce_clean[0]["ok"] is True)
    rce_err = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}],
                            {**_ctx(), "console_sink": [{"type": "error", "text": "Uncaught TypeError"}], "console_base": 0})
    ok &= check("expect_no_console_error dgn error JS -> gagal", rce_err[0]["ok"] is False)
    rce_off = mod.run_steps(FakePage(), [{"action": "expect_no_console_error"}],
                            {**_ctx(), "console_sink": [{"type": "error", "text": "lama"}], "console_base": 1})
    ok &= check("console_base offset: error sebelum base diabaikan", rce_off[0]["ok"] is True)

    # --- run_steps: screenshot + auto-snap (butuh screenshot_dir) ---
    with tempfile.TemporaryDirectory() as td:
        sctx = {**_ctx(), "engine": "chromium", "scenario": "s", "screenshot_dir": td, "_shots": []}
        mod.run_steps(FakePage(status=200), [{"action": "goto", "area": "fo", "path": "/"},
                                             {"action": "screenshot"}], sctx)
        ok &= check("screenshot: goto (auto-snap) + aksi screenshot -> 2 path di _shots", len(sctx["_shots"]) == 2)
        fctx = {**_ctx(), "engine": "chromium", "scenario": "s", "screenshot_dir": td, "_shots": []}
        mod.run_steps(FakePage(visible=False), [{"action": "expect_visible", "selector": "#x"}], fctx)
        ok &= check("auto-snap pada kegagalan assertion", len(fctx["_shots"]) == 1)
    nctx = {**_ctx(), "engine": "chromium", "scenario": "s"}
    mod.run_steps(FakePage(), [{"action": "screenshot"}], nctx)
    ok &= check("tanpa screenshot_dir -> tak ambil screenshot", nctx.get("_shots") is None)

    # --- _drive_page: setup+drive teruji dgn browser-tiruan; per-scenario console/screenshot ---
    dp_scn, dp_auth = mod._drive_page(_FakeBrowser(FakePage()), "chromium", [mod.universal_smoke()],
                                      {**_ctx(), "nav_timeout": 1000})
    ok &= check("_drive_page -> 1 skenario dgn hasil + field console_errors/screenshots",
                len(dp_scn) == 1 and "console_errors" in dp_scn[0] and "screenshots" in dp_scn[0])
    ok &= check("_drive_page -> bo_authed bool (login BO best-effort dijalankan utk smoke)",
                isinstance(dp_auth, bool))
    # gap honest-degrade yg ditutup: kegagalan SETELAH launch diangkat (drive_engine yg menangkap)
    raised = False
    try:
        mod._drive_page(_FakeBrowser(FakePage(), raise_on_context=True), "chromium",
                        [mod.universal_smoke()], {**_ctx(), "nav_timeout": 1000})
    except Exception:  # noqa: BLE001
        raised = True
    ok &= check("_drive_page mengangkat kegagalan setelah launch (ditangkap drive_engine -> degrade)", raised)

    # --- _bo_login: klik #submit_login (id stabil lintas 1.7/8/9; name tombol beda antar versi),
    #     networkidle dibatasi + fallback 'load', sukses = STRUKTURAL (passwd locator 0 + URL
    #     keluar AdminLogin), retry 1x utk cold-container 1.7/8 ---
    lctx = {**_ctx(), "admin_email": "a@b", "admin_password": "pw"}
    DASH = "http://bo/index.php?controller=AdminDashboard&token=x"
    pg_in = FakePage(loc_count=0, url_after_click=DASH)  # passwd hilang + redirect dashboard
    ok &= check("_bo_login sukses (passwd locator 0 + URL keluar AdminLogin) & klik #submit_login",
                mod._bo_login(pg_in, lctx) is True and ("click", "#submit_login") in pg_in.log)
    pg_form = FakePage(html='<form><input name="passwd"></form>', loc_count=1, url_after_click=DASH)
    ok &= check("_bo_login gagal bila field passwd masih ada (locator, bukan substring)",
                mod._bo_login(pg_form, lctx) is False)
    # REGRESI determinism-1 (anti false-auth): halaman error/interstitial TANPA field passwd
    # tapi URL masih AdminLogin -> False. Cek substring lama ('name="passwd"' not in html)
    # melaporkan sukses palsu di sini -> assertion BO memblok atas kegagalan infra.
    pg_500 = FakePage(html="<h1>500 Internal Server Error</h1>", loc_count=0)  # tanpa redirect
    ok &= check("_bo_login: halaman 500 tanpa field passwd + URL masih AdminLogin -> False (anti false-auth)",
                mod._bo_login(pg_500, lctx) is False)
    pg_ni = FakePage(raise_on={"networkidle"}, loc_count=0, url_after_click=DASH)
    ok &= check("_bo_login: networkidle timeout -> fallback 'load' (BO polling XHR), tetap sukses",
                mod._bo_login(pg_ni, lctx) is True and ("wait", "load") in pg_ni.log)

    # REGRESI live 9.1.4 (chromium login pertama sesudah boot dingin): login sukses, tapi event
    # `load` dashboard tak datang dalam batas -> dulu exception menggugurkan percobaan, percobaan
    # 2 (sudah login) mencari field email yang tak ada -> False. Kini load dibatasi & struktur dinilai.
    pg_slow = FakePage(raise_on={"networkidle", "load"}, loc_count=0, url_after_click=DASH)
    ok &= check("_bo_login: networkidle DAN load timeout, struktur sukses -> True (1 klik)",
                mod._bo_login(pg_slow, lctx) is True
                and sum(1 for e in pg_slow.log if e[0] == "click") == 1)

    class _AlreadyIn(FakePage):  # AdminLogin dialihkan ke BO ber-auth (sesi sudah login)
        def goto(self, url):
            r = super().goto(url)
            self.url = DASH
            return r
    pg_in2 = _AlreadyIn(loc_count=0, raise_on={"fill"})
    ok &= check("_bo_login: AdminLogin dialihkan ke BO ber-auth -> True tanpa fill/klik",
                mod._bo_login(pg_in2, lctx) is True
                and not any(e[0] in ("fill", "click") for e in pg_in2.log))

    class _SymfonyLogin(FakePage):  # 9.x: AdminLogin -> /admin/index.php/login (tanpa controller=)
        def goto(self, url):
            r = super().goto(url)
            self.url = "http://bo/admin/index.php/login?_token=abc"
            return r
    pg_9err = _SymfonyLogin(html="<h1>500</h1>", loc_count=0)  # tanpa passwd, tak redirect
    ok &= check("_bo_login: 9.x halaman /login tanpa field passwd (500) -> False (anti false-auth)",
                mod._bo_login(pg_9err, lctx) is False)
    ok &= check("_left_login: AdminLogin 1.7/8 & /login 9.x = belum keluar; dashboard = keluar",
                not mod._left_login("http://bo/index.php?controller=AdminLogin&x=1")
                and not mod._left_login("http://bo/admin/index.php/login?_token=a")
                and not mod._left_login("http://bo/admin/index.php/login/")
                and mod._left_login(DASH)
                and mod._left_login("http://bo/admin/index.php/configure/advanced/system-information/"))

    # retry cold-container: attempt-1 POST tak redirect (URL tetap AdminLogin), attempt-2 sukses
    class _FlakyLogin(FakePage):
        def __init__(self):
            super().__init__(loc_count=0)
            self.clicks = 0

        def click(self, sel):
            super().click(sel)
            self.clicks += 1
            if self.clicks >= 2:
                self.url = DASH

    pg_flaky = _FlakyLogin()
    ok &= check("_bo_login retry: attempt-1 flaky (cold 1.7/8) -> attempt-2 sukses",
                mod._bo_login(pg_flaky, lctx) is True and pg_flaky.clicks == 2)

    # REGRESI live 8.1.6 + Firefox: login AJAX lalu redirect JS SESUDAH networkidle — URL baru
    # berpindah saat ditunggu (wait_for_url). Tanpa tunggu itu attempt-1 negatif palsu.
    class _JsRedirectLogin(FakePage):
        def __init__(self):
            super().__init__(loc_count=0)
            self.clicks = 0

        def click(self, sel):
            super().click(sel)
            self.clicks += 1

        def wait_for_url(self, pred, timeout=None):
            self.log.append(("wait_for_url", timeout))
            self.url = DASH
            if not pred(self.url):
                raise RuntimeError("timeout")

    pg_js = _JsRedirectLogin()
    ok &= check("_bo_login: redirect JS sesudah networkidle (Firefox 8.1) ditunggu -> attempt-1 sukses",
                mod._bo_login(pg_js, lctx) is True and pg_js.clicks == 1
                and ("wait_for_url", mod.SETTLE_TIMEOUT_MS) in pg_js.log)

    # --- assemble_findings: konklusif gagal -> finding; tak konklusif -> inconclusive ---
    driven = [{"browser": "chromium", "scenarios": [
        {"name": "psm-universal-smoke", "source": "builtin", "results": [
            {"action": "expect_no_fatal", "ok": False, "conclusive": True, "message": "fatal FO", "location": "fo"},
            {"action": "expect_no_fatal", "ok": False, "conclusive": False, "message": "BO", "location": "bo"},
            {"action": "expect_visible", "ok": True, "conclusive": True, "message": "", "location": "body"},
        ]}]}]
    findings, inconclusive = mod.assemble_findings("8.1", driven)
    ok &= check("finding konklusif -> 1, severity error, versions [8.1]",
                len(findings) == 1 and findings[0]["severity"] == "error" and findings[0]["versions"] == ["8.1"])
    ok &= check("finding bawa browser & scenario", findings[0]["browser"] == "chromium")
    ok &= check("gagal tak-konklusif -> inconclusive (bukan finding)", len(inconclusive) == 1)

    # --- discover_scenarios: valid + invalid + tanpa folder ---
    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td)
        found0, notes0 = mod.discover_scenarios(mdir)
        ok &= check("tanpa tests/e2e -> kosong", found0 == [] and notes0 == [])
        e2e = mdir / "tests" / "e2e"
        e2e.mkdir(parents=True)
        (e2e / "good.json").write_text(json.dumps(
            {"name": "cfg", "steps": [{"action": "goto", "area": "bo", "path": "/x"},
                                      {"action": "expect_visible", "selector": "#ok"}]}), encoding="utf-8")
        (e2e / "nosteps.json").write_text(json.dumps({"name": "x"}), encoding="utf-8")
        (e2e / "broken.json").write_text("{bukan json", encoding="utf-8")
        (e2e / "typo.json").write_text(json.dumps(
            {"name": "t", "steps": [{"action": "goto", "area": "fo", "path": "/"},
                                    {"action": "expect_visable", "selector": "#x"}]}), encoding="utf-8")
        (e2e / "zz-optional.json").write_text(json.dumps(
            {"name": "opt", "steps": [{"action": "goto", "area": "bo", "path": "/x"},
                                      {"action": "click_optional", "selector": "#token-ok"}]}), encoding="utf-8")
        found, notes = mod.discover_scenarios(mdir)
        ok &= check("spec valid ditemukan (2: cfg + spec ber-click_optional) dgn name",
                    len(found) == 2 and found[0]["name"] == "cfg" and found[1]["name"] == "opt")
        ok &= check("spec tanpa steps & JSON rusak & aksi typo dicatat (3 notes)",
                    len([n for n in notes if "expect_*" not in n]) == 3)
        ok &= check("note aksi tak dikenal menyebut aksinya",
                    any("expect_visable" in n for n in notes))
        # Spec tanpa satu pun expect_* dicatat SEBELUM container boot — tapi TETAP dijalankan,
        # sebab `goto` yang kena HTTP 500 masih temuan yang memblok. Catatannya lahir di
        # pemilik tunggal aturan spec, jadi pra-pass ps-plan-layers ikut memancarkannya.
        ok &= check("spec tanpa aksi expect_* dicatat (tak menegakkan apa pun)",
                    any("zz-optional.json" in n and "tak menegakkan apa pun" in n for n in notes))
        ok &= check("spec tanpa expect_* TETAP dijalankan (goto 500 tetap memblok)",
                    any(s["source"] == "zz-optional.json" for s in found))
        ok &= check("spec ber-expect_* TIDAK dicatat sebagai kosong (kontrol positif)",
                    not any("good.json" in n for n in notes))

    # --- count_authored_assertions: cakupan = assertion yang DINILAI, bukan file yang ADA ---
    def _sc(source, results):
        return {"browser": "chromium", "scenarios": [{"name": "s", "source": source,
                                                      "results": results}]}
    def _r(action, conclusive=True):
        return {"action": action, "ok": True, "conclusive": conclusive, "message": "", "location": ""}

    ok &= check("smoke builtin tak dihitung sbg cakupan authored",
                mod.count_authored_assertions([_sc("builtin", [_r("expect_visible")])]) == 0)
    ok &= check("spec authored cuma screenshot/goto/click -> 0 (dulu: dianggap 'punya uji')",
                mod.count_authored_assertions([_sc("trivial.json", [
                    _r("screenshot"), _r("goto"), _r("click"), _r("fill"),
                    _r("click_optional")])]) == 0)
    ok &= check("wait_for_text terhitung authored assertion (aksi penggerak tidak)",
                mod.count_authored_assertions([_sc("cfg.json", [
                    _r("wait_for_text"), _r("goto"), _r("select")])]) == 1)
    ok &= check("aksi expect_* authored dihitung",
                mod.count_authored_assertions([_sc("cfg.json", [
                    _r("expect_visible"), _r("expect_text"), _r("goto")])]) == 2)
    ok &= check("assertion TAK konklusif tak dihitung (jangan percaya sesi rusak)",
                mod.count_authored_assertions([_sc("cfg.json", [
                    _r("expect_visible", conclusive=False), _r("expect_text")])]) == 1)
    # Kontrak: ASSERT_ACTIONS boleh memuat aksi non-expect_ (wait_for_text menegakkan
    # sesuatu juga), TAPI tiap anggotanya WAJIB ada di SUPPORTED_ACTIONS. Itu yang menutup
    # kelas "daftar kedua yang mendrift": aksi yang dibuang dari SUPPORTED_ACTIONS tak bisa
    # tertinggal hidup di sini, dan entri eksplisit yang salah ketik langsung merah.
    ok &= check("tiap ASSERT_ACTION ada di SUPPORTED_ACTIONS (nol yatim)",
                set(mod.ASSERT_ACTIONS) <= set(mod.SUPPORTED_ACTIONS))
    ok &= check("semua expect_* ikut terhitung otomatis (derivasi tak dilewati)",
                {a for a in mod.SUPPORTED_ACTIONS if a.startswith("expect_")}
                <= set(mod.ASSERT_ACTIONS))
    ok &= check("wait_for_text dihitung sbg assertion (gagal bila teks tak pernah muncul)",
                "wait_for_text" in mod.ASSERT_ACTIONS)
    ok &= check("aksi penggerak TIDAK terhitung assertion",
                not ({"goto", "click", "fill", "select", "screenshot", "click_optional"}
                     & set(mod.ASSERT_ACTIONS)))

    # --- playwright_available -> bool (env apa pun) ---
    ok &= check("playwright_available -> bool", isinstance(mod.playwright_available(), bool))

    # --- run_one_version: gerbang browser DULU — daftar browser kosong -> skipped_browser tanpa Docker ---
    r0 = mod.run_one_version(Path("/tmp"), "testmod", "9.1", "9.1.4-nginx", [], [mod.universal_smoke()],
                             orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                             admin_path="admin-dev", admin_email="a", admin_password="b",
                             startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
    ok &= check("browsers kosong -> skipped_browser, orchestrator None (tak sentuh Docker)",
                r0.get("skipped_browser") is True and r0["orchestrator"] is None and r0["pass"] is False)

    # Sentinel infra Lapis 4: INSTALL_SH punya gerbang console sendiri (dulu hanya
    # INNER_SH flashlight yang diperbaiki -> sentinel di sini dibaca tapi tak diemit).
    ok &= check("INSTALL_SH mengemit PSM_NO_CONSOLE (produsen == konsumen, seperti INNER_SH)",
                "echo PSM_NO_CONSOLE" in mod.INSTALL_SH and "[ ! -f bin/console ]" in mod.INSTALL_SH)

    # --- run_one_version: orchestrator=compose diminta tapi compose absen -> error, tak crash ---
    orig_present, orig_compose = mod.fl.image_present, mod.fl.compose_available
    try:
        mod.fl.compose_available = lambda: False
        r = mod.run_one_version(Path("/tmp"), "testmod", "9.1", "9.1.4-nginx", ["chromium"], [mod.universal_smoke()],
                                orchestrator="compose", db_image="mariadb:lts", ps_domain="localhost:8000",
                                admin_path="admin-dev", admin_email="a", admin_password="b",
                                startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("compose diminta tapi absen -> error & pass False",
                    r["pass"] is False and any("docker compose" in e for e in r["errors"]))

        # image absen + pull tak diizinkan -> skipped_image (degrade jujur, mirror flashlight)
        mod.fl.image_present = lambda ref: False
        mod.fl.compose_available = lambda: True
        r2 = mod.run_one_version(Path("/tmp"), "testmod", "9.1", "9.1.4-nginx", ["chromium"], [mod.universal_smoke()],
                                 orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                 admin_path="admin-dev", admin_email="a", admin_password="b",
                                 startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("image absen + allow_pull False -> skipped_image", r2.get("skipped_image") is True)
        ok &= check("skipped_image -> orchestrator compose, pass False, install None",
                    r2["orchestrator"] == "compose" and r2["pass"] is False and r2["install"] is None)
    finally:
        mod.fl.image_present, mod.fl.compose_available = orig_present, orig_compose

    # --- REGRESI false-pass: drive loop me-rute launch-fail per-browser ke browser_notes,
    #     BUKAN errors; temuan konklusif dari engine yang jalan tetap ada (fix determinism-1) ---
    saved = {n: getattr(mod, n, None) for n in ("drive_engine", "install_module", "wait_http",
                                                 "run_parallel_workers")}
    saved_fl = {n: getattr(mod.fl, n) for n in ("compose_available", "image_present",
                "_bring_up_compose", "wait_healthy", "_teardown", "_logs", "_exec",
                "_health_status")}
    try:
        # 2 engine tanpa --sequential-browsers = mode paralel (CAP-7): worker diemulasikan,
        # exec snapshot/reset & health di-stub.
        mod.run_parallel_workers = _emulated_workers()
        mod.fl._exec = _exec_stub()
        mod.fl._health_status = lambda c: "healthy"
        mod.fl.compose_available = lambda: True
        mod.fl.image_present = lambda ref: True
        mod.fl._bring_up_compose = lambda *a, **k: ({"ps_container": "x", "mode": "compose"}, None)
        mod.fl.wait_healthy = lambda c, t: (True, "healthy")
        mod.fl._teardown = lambda s: None
        mod.fl._logs = lambda c: ""
        mod.install_module = lambda s, m, t: ({"ok": True, "no_console": False}, None)
        warm_urls = []
        mod.wait_http = lambda u, t: (warm_urls.append(u) or True, 200, True)

        captured = {}

        def fake_drive(engine, scenarios, ctx, headed=False):
            captured["headed"] = headed
            captured["sdir"] = ctx.get("screenshot_dir")
            if engine == "firefox":
                return {"browser": "firefox", "scenarios": [], "launch_error": "boom", "bo_authed": False}
            return {"browser": "chromium", "bo_authed": True, "launch_error": None, "scenarios": [
                {"name": "psm-universal-smoke", "source": "builtin",
                 "results": [{"action": "expect_no_fatal", "ok": False, "conclusive": True,
                              "message": "fatal FO", "location": "fo"}],
                 "console_errors": [{"type": "error", "text": "Uncaught X"}],
                 "screenshots": ["/tmp/shot/chromium-smoke-00-goto.png"]}]}
        mod.drive_engine = fake_drive

        r = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium", "firefox"],
                                [mod.universal_smoke()], requested_browsers=["chromium", "firefox"],
                                orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                admin_path="admin-dev", admin_email="a", admin_password="b",
                                startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("firefox launch-fail -> browser_notes (BUKAN errors)",
                    r["errors"] == [] and any("firefox" in n for n in r["browser_notes"]))
        ok &= check("chromium yang jalan tetap menghasilkan temuan konklusif memblok (fix false-pass)",
                    r["browsers"] == ["chromium"] and len(r["findings"]) == 1 and r["pass"] is False)
        ok &= check("warm-up BO: wait_http menyentuh AdminLogin sebelum drive (cold-container 1.7/8)",
                    any("controller=AdminLogin" in u for u in warm_urls))
        # rollup artefak visual: console_errors dihitung + screenshot terkumpul
        ok &= check("rollup: console_errors=1 & screenshot terkumpul",
                    r["console_errors"] == 1 and r["screenshots"] == ["/tmp/shot/chromium-smoke-00-goto.png"])
        # Error console TAK boleh masuk browser_notes. Field itu memikul celah CAKUPAN yang
        # menjatuhkan `ready`; error console adalah observasi yang tak memblok. Menyatukannya
        # bikin `ready` tak deterministik — direproduksi di container nyata: module & spec
        # identik, ready=true saat console_errors=0 lalu ready=false saat =3. Assert lama
        # ("advisory di browser_notes") mensertifikasi cacat itu.
        ok &= check("console error TIDAK dituang ke browser_notes (kanal cakupan bersih)",
                    not any("console" in n.lower() for n in r["browser_notes"]))
        ok &= check("default headed False diteruskan ke drive_engine", captured["headed"] is False)

        # WIRING host-preservasi: fungsi host_from_domain teruji sendiri, tapi run-path harus
        # BENAR-BENAR memakainya. Mutasi run-path ke "localhost:{port}" lolos senyap tanpa ini
        # (kelas "jalur tanpa cakupan"). Tangkap ps_domain yang diteruskan ke bring-up (host
        # dari config, port dinamis) — dan res["ps_domain"] yang dilihat base_urls Playwright.
        seen_domain = {}
        mod.fl._bring_up_compose = lambda md, fv, ir, db, dom, ot, pub=None, **_k: (
            seen_domain.update(dom=dom) or ({"ps_container": "x", "mode": "compose"}, None))
        rh = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium"],
                                 [mod.universal_smoke()], requested_browsers=["chromium"],
                                 orchestrator="auto", db_image="mariadb:lts",
                                 ps_domain="shop.mycorp.local:8000", admin_path="admin-dev",
                                 admin_email="a", admin_password="b", startup_timeout=1,
                                 op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("host config dipertahankan di PS_DOMAIN yang di-boot (bukan dipaksa localhost)",
                    seen_domain.get("dom", "").startswith("shop.mycorp.local:"))
        ok &= check("host config sampai ke res['ps_domain'] (yang jadi base URL Playwright)",
                    rh["ps_domain"].startswith("shop.mycorp.local:"))
        ok &= check("port tetap mengambang (bukan port config 8000 yang dipublish mentah)",
                    rh["ps_domain"] != "shop.mycorp.local:8000" or ":" in rh["ps_domain"])
        # WIRING produsen->agregat. Mutasi "res['authored_assertions'] -> res['_unused']" SEMULA
        # LOLOS SENYAP: count_authored_assertions punya test, e2e_layer punya test, tapi tak ada
        # yang menguji run_one_version benar-benar MENGEMIT angkanya — persis mode "jalur tanpa
        # coverage" yang bikin test hijau di atas kode salah.
        ok &= check("run_one_version mengemit authored_assertions (smoke saja -> 0)",
                    r["authored_assertions"] == 0)

        def fake_drive_authored(engine, scenarios, ctx, headed=False):
            return {"browser": engine, "bo_authed": True, "launch_error": None, "scenarios": [
                {"name": "psm-universal-smoke", "source": "builtin",
                 "results": [{"action": "expect_no_fatal", "ok": True, "conclusive": True,
                              "message": "", "location": ""}]},
                {"name": "cfg", "source": "cfg.json",
                 "results": [{"action": "expect_visible", "ok": True, "conclusive": True,
                              "message": "", "location": ""},
                             {"action": "screenshot", "ok": True, "conclusive": True,
                              "message": "", "location": ""}]}]}
        mod.drive_engine = fake_drive_authored
        r_auth = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium"],
                                     [mod.universal_smoke()], requested_browsers=["chromium"],
                                     orchestrator="auto", db_image="mariadb:lts",
                                     ps_domain="localhost:8000", admin_path="admin-dev",
                                     admin_email="a", admin_password="b", startup_timeout=1,
                                     op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("run_one_version mengemit authored_assertions (1 expect_* authored, "
                    "screenshot & smoke tak dihitung)",
                    r_auth["authored_assertions"] == 1)
        mod.drive_engine = fake_drive

        # probe-miss: firefox tak lolos probe di main -> browser_notes coverage, chromium tetap jalan
        r2 = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium"],
                                 [mod.universal_smoke()], requested_browsers=["chromium", "firefox"],
                                 orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                 admin_path="admin-dev", admin_email="a", admin_password="b",
                                 startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("engine probe-miss (firefox) -> browser_notes coverage, tak di errors",
                    r2["errors"] == [] and any("firefox" in n for n in r2["browser_notes"]))

        # --headed & --screenshot-dir diteruskan; per-versi subdir screenshot dibuat
        with tempfile.TemporaryDirectory() as td:
            r3 = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium"],
                                     [mod.universal_smoke()], requested_browsers=["chromium"],
                                     orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                     admin_path="admin-dev", admin_email="a", admin_password="b",
                                     startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False,
                                     headed=True, screenshot_dir=td)
            ok &= check("headed=True diteruskan ke drive_engine", captured["headed"] is True)
            ok &= check("screenshot_dir -> per-versi subdir '9.1' diteruskan ke ctx",
                        bool(captured["sdir"]) and captured["sdir"].endswith("9.1") and Path(captured["sdir"]).is_dir())

        # det-1/enh-1 (ronde-6, CRITICAL): FO 5xx yang BERTAHAN = server menjawab (port jelas
        # terpublish) → module merusak toko, BUKAN infra. run_one_version harus LANJUT drive
        # browser supaya expect_no_fatal memvonis, bukan menyapu ke errors sbg "port gagal".
        # Jalur ini dulu NOL coverage: mutasi copot gerbang reachability = suite tetap hijau.
        mod.wait_http = lambda u, t: (False, "HTTP 500", True)
        r5 = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium"],
                                 [mod.universal_smoke()], requested_browsers=["chromium"],
                                 orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                 admin_path="admin-dev", admin_email="a", admin_password="b",
                                 startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("FO 5xx bertahan (responded) -> browser di-drive, temuan konklusif memblok (BUKAN infra)",
                    not any("port publish" in e for e in r5["errors"])
                    and len(r5["findings"]) == 1 and r5["pass"] is False)

        # Sebaliknya: TAK ada respons TCP sama sekali -> infra jujur (port/boot gagal), browser
        # TAK di-drive. Ini kondisi SEBELUM prasyarat vonis lengkap → kanal infra memang sah.
        drove = []
        _fd = mod.drive_engine
        mod.drive_engine = lambda *a, **k: (drove.append(1) or _fd(*a, **k))
        mod.wait_http = lambda u, t: (False, "connection refused", False)
        rnr = mod.run_one_version(Path("/tmp"), "m", "9.1", "9.1.4-nginx", ["chromium"],
                                  [mod.universal_smoke()], requested_browsers=["chromium"],
                                  orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                  admin_path="admin-dev", admin_email="a", admin_password="b",
                                  startup_timeout=1, op_timeout=1, nav_timeout=1000, allow_pull=False)
        ok &= check("FO tanpa respons TCP -> errors 'port publish/boot gagal' & browser TAK di-drive",
                    any("port publish" in e for e in rnr["errors"]) and drove == [])
        mod.drive_engine = _fd
    finally:
        for n, v in saved.items():
            setattr(mod, n, v)
        for n, v in saved_fl.items():
            setattr(mod.fl, n, v)

    # det-1/enh-1: wait_http langsung — membedakan "server menjawab 5xx" (responded True →
    # module rusak, browser yang memvonis) dari "tak ada respons TCP" (responded False → infra).
    import urllib.error as _uerr
    _saved_urlopen = mod.urllib.request.urlopen
    try:
        def _raise_500(url, timeout=10):
            raise _uerr.HTTPError(url, 500, "Server Error", {}, None)
        mod.urllib.request.urlopen = _raise_500
        w500 = mod.wait_http("http://x/", 0.05, poll=0.01)
        ok &= check("wait_http 5xx bertahan -> (False, ~'HTTP 500', responded=True)",
                    w500[0] is False and w500[2] is True and "500" in str(w500[1]))

        def _raise_conn(url, timeout=10):
            raise _uerr.URLError("connection refused")
        mod.urllib.request.urlopen = _raise_conn
        wcr = mod.wait_http("http://x/", 0.05, poll=0.01)
        ok &= check("wait_http tanpa respons TCP -> responded=False (infra sejati)",
                    wcr[0] is False and wcr[2] is False)
    finally:
        mod.urllib.request.urlopen = _saved_urlopen

    # --- det-4 residual (keputusan user 2026-07-17): menghapus spec yang MERAH dulu
    # menaikkan `ready` — catatan "spec dilewati" mati bersama filenya, jadi vonis membaik
    # justru karena coverage berkurang. Yang masih mengingat spec itu ada: git.
    def _git(cwd, *args):
        return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)

    with tempfile.TemporaryDirectory() as td:
        repo = Path(td)
        if _git(repo, "init", "-q").returncode != 0:
            ok &= check("git tersedia untuk menguji deteksi spec terhapus", False)
        else:
            _git(repo, "config", "user.email", "t@t")
            _git(repo, "config", "user.name", "t")
            mdir = repo / "mymod"
            (mdir / "tests" / "e2e").mkdir(parents=True)
            (mdir / "mymod.php").write_text("<?php class MyMod extends Module {}")
            spec_ok = mdir / "tests" / "e2e" / "checkout.json"
            spec_bad = mdir / "tests" / "e2e" / "broken.json"
            spec_ok.write_text(json.dumps(
                {"name": "checkout", "steps": [{"action": "goto", "area": "fo", "path": "/"}]}))
            spec_bad.write_text("{bukan json")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "init")

            ok &= check("spec lengkap -> tak ada catatan penghapusan", mod.deleted_specs(mdir) == [])
            _, notes_present = mod.discover_scenarios(mdir)
            ok &= check("spec rusak yang ADA -> dicatat sbg dilewati (ready jatuh)",
                        any("gagal parse" in n for n in notes_present))

            spec_bad.unlink()  # hapus spec yang merah, belum di-commit
            ok &= check("spec dihapus (belum commit) -> git masih mengingatnya",
                        mod.deleted_specs(mdir) == ["broken.json"])
            _, notes_gone = mod.discover_scenarios(mdir)
            ok &= check("penghapusan sampai ke scenario_notes -> `ready` tetap jatuh, "
                        "bukan membaik karena uji dibuang",
                        any("dihapus" in n and "broken.json" in n for n in notes_gone))

            _git(repo, "rm", "-q", "--cached", "mymod/tests/e2e/broken.json")
            ok &= check("penghapusan yang di-stage tetap terdeteksi (belum jadi keputusan terekam)",
                        mod.deleted_specs(mdir) == ["broken.json"])

            _git(repo, "commit", "-qam", "hapus spec broken (sadar)")
            ok &= check("penghapusan yang DI-COMMIT -> berhenti dicatat (keputusan terekam, "
                        "ditinjau lewat diff)", mod.deleted_specs(mdir) == [])

            # JSON lain yang dihapus di luar tests/e2e BUKAN spec — pathspec-nya harus
            # menyaring, kalau tidak setiap composer.json terhapus jadi "spec dihapus" palsu.
            other = mdir / "composer.json"
            other.write_text("{}")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "tambah composer")
            other.unlink()
            ok &= check("JSON terhapus di luar tests/e2e -> BUKAN spec (pathspec menyaring)",
                        mod.deleted_specs(mdir) == [])

            # Spec sehat yang dihapus juga terdeteksi — bukan cuma yang rusak.
            spec_ok.unlink()
            ok &= check("spec sehat yang dihapus juga terdeteksi", mod.deleted_specs(mdir) == ["checkout.json"])
            # SELURUH folder tests/e2e lenyap: cek git harus mendahului early-return
            # `not e2e_dir.is_dir()`, kalau tidak menghapus seluruh folder uji = senyap total.
            (mdir / "tests" / "e2e").rmdir()
            ok &= check("folder tests/e2e lenyap seluruhnya -> git ditanya sebelum early-return",
                        not (mdir / "tests" / "e2e").is_dir()
                        and any("checkout.json" in n and "dihapus" in n
                                for n in mod.discover_scenarios(mdir)[1]))

    with tempfile.TemporaryDirectory() as td:
        plain = Path(td) / "mymod"
        (plain / "tests" / "e2e").mkdir(parents=True)
        ok &= check("bukan repo git -> [] (tak bisa tahu; jangan menebak)",
                    mod.deleted_specs(plain) == [])
    ok &= test_input_error_sentinel()
    ok &= _cek_aksi_e2e()
    ok &= _cek_attached_value_no_text()
    ok &= _cek_given()
    ok &= _cek_shot_retention()
    ok &= _cek_ignore_dan_ulang_ambil()

    # --- architecture-1 (analyze 2026-07-17-1024): nama screenshot deterministik + tanpa
    # cleanup = folder datar yang menumpuk PNG run-run lama, termasuk versi yang tak lagi
    # dalam cakupan. Verifikasi visual Lapis 4 memvonis DARI gambar itu, jadi PNG basi bisa
    # jadi `error` yang memblok atas bukti dari run yang sudah tak ada.
    ok &= check("screenshot_dir None -> tetap None (fitur tetap opt-in)",
                mod.run_shot_dir(None) is None)
    d1 = mod.run_shot_dir("/tmp/shots")
    ok &= check("screenshot ditulis ke subfolder per-run di bawah folder yang diminta",
                d1.startswith("/tmp/shots/run-") and re.fullmatch(r"run-\d{8}-\d{6}", Path(d1).name) is not None)
    # Dua run yang cakupannya beda tak boleh saling menimpa/menumpuk artefak.
    with mock.patch.object(mod, "datetime") as fake_dt:
        fake_dt.now.return_value = datetime(2026, 7, 17, 10, 0, 0)
        a = mod.run_shot_dir("/tmp/shots")
        fake_dt.now.return_value = datetime(2026, 7, 24, 11, 30, 0)
        b = mod.run_shot_dir("/tmp/shots")
    ok &= check("run berbeda -> folder berbeda (PNG minggu lalu tak bisa dibaca sbg bukti run ini)",
                a != b and a.endswith("run-20260717-100000") and b.endswith("run-20260724-113000"))

    # Idempoten: orkestrator multi-versi (ps-run-layer.py) menstempel SEKALI lalu memberi
    # folder yang sama ke tiap anak. Tanpa ini tiap anak menstempel ulang, bukti visual N
    # versi pecah jadi N folder, dan hanya satu yang sampai ke vonis.
    already = "/tmp/shots/run-20260724-113000"
    ok &= check("folder yang SUDAH berstempel dikembalikan apa adanya (tak distempel ulang)",
                mod.run_shot_dir(already) == already)
    ok &= check("nama yang cuma mirip stempel tetap distempel (bukan pencocokan longgar)",
                mod.run_shot_dir("/tmp/run-lama").startswith("/tmp/run-lama/run-"))

    ok &= test_cells_and_timing()
    ok &= test_main_engines_and_exit()
    ok &= test_sequential_browsers()
    ok &= test_child_flags()
    ok &= test_slot_labels()
    ok &= test_cap7_parallel_rows()
    ok &= test_cap7_sequential_rows()
    ok &= test_cap7_shell()
    ok &= test_cap7_lock_barrier()
    ok &= test_group_d_reset_routine()
    ok &= test_lockstep_fs_errors()
    ok &= test_cap7_worker_dispatch()
    ok &= test_cap7_worker_main_inprocess()
    ok &= test_cap7_worker_spawn()
    ok &= test_step_problems()
    ok &= test_ported_actions()
    ok &= test_viewport_actions()
    ok &= test_leave_page_between_scenarios()
    ok &= test_goto_expected_status()
    ok &= test_pointer_upload_request()
    ok &= test_cascade_skip()
    ok &= test_browser_slow_after()
    ok &= test_cap4_discover()
    ok &= test_cap4_select()
    ok &= test_cap4_main()
    ok &= test_cap4_stamping()
    ok &= test_cap5_input_errors()
    ok &= test_cap5_warm_requested()
    ok &= test_cap5_shell()
    ok &= test_cap5_keeper()
    ok &= test_cap5_iteration()
    ok &= test_cap5_review_patches()

    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
