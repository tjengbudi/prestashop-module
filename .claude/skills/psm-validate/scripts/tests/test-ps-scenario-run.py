#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test untuk ps-scenario-run.py — Lapis 5, skenario kondisi-rusak.

Fokus kontrak: (1) bentuk skenario digerbang SEBELUM dijalankan, dan yang cacat DILEWATI
dengan catatan alih-alih menggagalkan lapis; (2) tiga kanal hasil dibedakan — `given` gagal
= TAK KONKLUSIF (kondisi rusaknya tak terbentuk, jadi apa pun sesudahnya bicara tentang
keadaan lain), `then` meleset = GAGAL, query error = TAK KONKLUSIF; (3) `when` yang gagal
TIDAK otomatis menggagalkan — "upgrade menolak jalan di kondisi ini" bisa jadi yang diuji —
tapi console yang ABORT DI CORE (notice/exception PHP) berarti aksinya tak pernah selesai:
TAK KONKLUSIF; (4) restore snapshot + kuras cache runtime terjadi SEBELUM `given`, karena itu
satu-satunya yang membuat skenario tak urut-bergantung DAN tak membaca cache yang lebih tua
dari DB-nya; (5) perbandingan `expect` string, bukan numerik; (6) detail langkah memuat stdout
DAN stderr dengan potongan cukup panjang, supaya alasan aslinya ikut laporan.

Lapisan container dipalsukan lewat injeksi `_sh`/`_exec` — logika diuji tanpa Docker.
Jalankan: uv run scripts/tests/test-ps-scenario-run.py
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

# Jaring pengaman: tes di sini men-stub `_teardown`, jadi direktori compose `psm-fl-*` hasil
# mkdtemp tak pernah dihapus (dulu bocor ke /tmp asli tiap run suite). tempfile.tempdir dipasang
# SEBELUM modul dimuat, TMPDIR diwarisi proses anak; semuanya dihapus saat suite keluar.
import atexit as _atexit  # noqa: E402
import os as _os  # noqa: E402
import shutil as _shutil  # noqa: E402
_TEST_TMP = tempfile.mkdtemp(prefix="psm-unit-")
_os.environ["TMPDIR"] = _TEST_TMP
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
        saved = (tempfile.tempdir, _os.environ.get("TMPDIR"))
        tempfile.tempdir = _TEST_TMP
        _os.environ["TMPDIR"] = _TEST_TMP
        yield
        tempfile.tempdir = saved[0]
        if saved[1] is None:
            _os.environ.pop("TMPDIR", None)
        else:
            _os.environ["TMPDIR"] = saved[1]

MOD_PATH = Path(__file__).resolve().parent.parent / "ps-scenario-run.py"
spec = importlib.util.spec_from_file_location("ps_scenario_run", MOD_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


class _CP:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _install_fakes(script):
    """Ganti lapisan container dengan skrip jawaban. Return (calls, restore_fn)."""
    calls = []
    orig_sh, orig_exec = mod._sh, mod.fl._exec

    def fake_sh(session, inner, timeout=None):
        calls.append(("sh", inner))
        for pat, cp in script:
            if pat in inner:
                return cp
        return _CP(0, "")

    def fake_exec(session, env, inner, timeout):
        calls.append(("exec", inner))
        for pat, cp in script:
            if pat in inner:
                return cp
        return _CP(0, "")

    mod._sh, mod.fl._exec = fake_sh, fake_exec

    def restore():
        mod._sh, mod.fl._exec = orig_sh, orig_exec
    return calls, restore


def _scen(**kw):
    base = {"name": "s", "given": [], "when": "none",
            "then": [{"query": "SELECT 1", "expect": "1"}]}
    base.update(kw)
    return base


def main():
    ok = True

    # --- validate_scenario: bentuk digerbang sebelum dijalankan ---
    ok &= check("bentuk sah -> None", mod.validate_scenario(_scen()) is None)
    ok &= check("bukan objek -> ditolak", mod.validate_scenario([1]) is not None)
    ok &= check("tanpa name -> ditolak", mod.validate_scenario(_scen(name="")) is not None)
    ok &= check("when tak dikenal -> ditolak & menyebut yang sah",
                "sah:" in (mod.validate_scenario(_scen(when="teleport")) or ""))
    ok &= check("then kosong -> ditolak (skenario tanpa assertion tak membuktikan apa pun)",
                mod.validate_scenario(_scen(then=[])) is not None)
    ok &= check("entri then tanpa expect -> ditolak",
                mod.validate_scenario(_scen(then=[{"query": "q"}])) is not None)
    ok &= check("entri given objek tanpa `sh` -> ditolak",
                mod.validate_scenario(_scen(given=[{"x": 1}])) is not None)
    ok &= check("entri given {sh:...} -> diterima",
                mod.validate_scenario(_scen(given=[{"sh": "chmod 0555 /x"}])) is None)

    # --- lint bentuk (sebelum boot): kunci salah ketik, tipe, prefix diketik ---
    v = mod.validate_scenario
    ok &= check("kunci top-level salah ketik (givne) ditolak",
                "kunci tak dikenal (givne" in (v(_scen(givne=["x"])) or ""))
    ok &= check("description/note top-level sah",
                v(_scen(description="d", note="n")) is None)
    ok &= check("name bukan string ditolak", v(_scen(name=5)) is not None)
    ok &= check("given bukan list ditolak", v(_scen(given="UPDATE x")) == "`given` harus list")
    ok &= check("given SQL kosong ditolak", v(_scen(given=["  "])) is not None)
    ok &= check("given objek berkunci lain ditolak", v(_scen(given=[{"sh": "x", "y": 1}])) is not None)
    ok &= check("given sh kosong ditolak", v(_scen(given=[{"sh": ""}])) is not None)
    ok &= check("then berkunci salah ketik ditolak",
                "berkunci tak dikenal (expcet" in (v(_scen(then=[{"query": "q", "expect": "1",
                                                                  "expcet": "2"}])) or ""))
    ok &= check("then query bukan string ditolak",
                v(_scen(then=[{"query": 1, "expect": "1"}])) is not None)
    for bad in (None, True, [1], {"a": 1}):
        ok &= check(f"then expect {bad!r} ditolak",
                    v(_scen(then=[{"query": "q", "expect": bad}])) is not None)
    ok &= check("then expect angka sah", v(_scen(then=[{"query": "q", "expect": 0}])) is None)
    ok &= check("tabel ps_ diketik di then ditolak",
                "{prefix}" in (v(_scen(then=[{"query": "SELECT 1 FROM `ps_orders`",
                                              "expect": "1"}])) or ""))
    ok &= check("tabel ps_ diketik di given ditolak",
                v(_scen(given=["update ps_configuration set value=1"])) is not None)
    ok &= check("nilai 'ps_checkout' (nama module) tak dianggap tabel",
                v(_scen(then=[{"query": "SELECT 1 FROM {prefix}module WHERE name='ps_checkout'",
                               "expect": "1"}])) is None)
    ok &= check("given sh berisi ps_ tak dicek (bukan SQL)",
                v(_scen(given=[{"sh": "mysql -e 'SELECT 1 FROM ps_x'"}])) is None)
    # PaymentConfirmation 2026-12-16: TABLE_NAME tanpa {prefix} = COUNT selalu 0 (hijau palsu);
    # INSERT konfigurasi tanpa date_add/date_upd = ERROR 1364.
    isq = "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND "
    ok &= check("TABLE_NAME = 'tabel' tanpa {prefix} di then ditolak",
                "TABLE_NAME 'mymod_state'" in (v(_scen(then=[{"query": isq + "TABLE_NAME = 'mymod_state'",
                                                              "expect": 0}])) or ""))
    ok &= check("TABLE_NAME IN (...) dengan satu nama tanpa {prefix} ditolak",
                v(_scen(then=[{"query": isq + "TABLE_NAME IN ('{prefix}a', 'b')", "expect": 1}])) is not None)
    ok &= check("TABLE_NAME = '{prefix}…' / IN ber-prefix / LIKE bebas -> sah",
                v(_scen(then=[{"query": isq + "TABLE_NAME = '{prefix}mymod_state'", "expect": 1},
                              {"query": isq + "table_name in ('{prefix}a','{prefix}b')", "expect": 2},
                              {"query": isq + "TABLE_NAME LIKE '%mymod%'", "expect": 1}])) is None)
    ok &= check("TABLE_NAME tanpa {prefix} di given juga ditolak (pemilik aturan sama)",
                v(_scen(given=["DELETE FROM {prefix}x WHERE (SELECT COUNT(*) FROM information_schema.TABLES "
                               "WHERE TABLE_NAME = 'x') = 0"])) is not None)
    ok &= check("INSERT {prefix}configuration tanpa date_add/date_upd ditolak (ERROR 1364)",
                "ERROR 1364" in (v(_scen(given=["INSERT INTO `{prefix}configuration` (name, value) "
                                                "VALUES ('A', '1')"])) or "")
                and v(_scen(given=["INSERT INTO {prefix}configuration SET name='A', value='1', "
                                   "date_add=NOW()"])) is not None
                and v(_scen(given=["INSERT IGNORE INTO {prefix}configuration (name, value) "
                                   "VALUES ('A', '1')"])) is not None)
    ok &= check("INSERT {prefix}configuration dengan date_add+date_upd (kolom atau SET) sah",
                v(_scen(given=["INSERT INTO {prefix}configuration (name, value, date_add, date_upd) "
                               "VALUES ('A', '1', NOW(), NOW())",
                               "INSERT IGNORE INTO {prefix}configuration SET name='B', value='1', "
                               "date_add=NOW(), date_upd=NOW()",
                               "INSERT INTO {prefix}configuration_lang (id_configuration, id_lang, value) "
                               "VALUES (1, 1, 'x')"])) is None)

    # --- `notes` = alias ejaan jamak dari `note` (file skenario authored menulis ejaan jamak) ---
    d_plural = _scen(notes="kenapa kondisi ini ada")
    ok &= check("`notes` diterima & dipetakan ke `note` (ejaan kanonik tetap tunggal)",
                v(d_plural) is None and d_plural["note"] == "kenapa kondisi ini ada"
                and "notes" not in d_plural)
    ok &= check("`note` + `notes` sekaligus -> ditolak (dua catatan, pilih satu)",
                "sekaligus" in (v(_scen(note="a", notes="b")) or ""))
    ok &= check("kunci catatan salah ketik (`notez`) -> SATU pesan 'kunci tak dikenal'",
                (v(_scen(notez="x")) or "").count("kunci tak dikenal") == 1)
    ok &= check("entri `then` tak ikut punya alias: `notes` di dalamnya = salah tempat",
                "berkunci tak dikenal (notes" in (v(_scen(then=[{"query": "q", "expect": "1",
                                                                "notes": "x"}])) or ""))
    with tempfile.TemporaryDirectory() as td:
        sd_p = Path(td) / mod.SCENARIO_DIR
        sd_p.mkdir(parents=True)
        (sd_p / "plural.json").write_text(json.dumps(_scen(name="plural", notes="catatan jamak")),
                                          encoding="utf-8")
        found_p, notes_p = mod.discover_scenarios(Path(td))
        ok &= check("file skenario berkunci `notes` TERMUAT, bukan dilewati",
                    [s["name"] for s in found_p] == ["plural"] and notes_p == []
                    and found_p[0]["note"] == "catatan jamak" and "notes" not in found_p[0])

    # --- discover_scenarios: cacat DILEWATI dgn catatan, tak menggagalkan lapis ---
    with tempfile.TemporaryDirectory() as td:
        sd = Path(td) / mod.SCENARIO_DIR
        sd.mkdir(parents=True)
        (sd / "good.json").write_text(json.dumps(_scen(name="good")), encoding="utf-8")
        (sd / "broken.json").write_text("{ bukan json", encoding="utf-8")
        (sd / "noassert.json").write_text(json.dumps(_scen(name="na", then=[])), encoding="utf-8")
        found, notes = mod.discover_scenarios(Path(td))
        ok &= check("skenario sah terkumpul; yang cacat dilewati",
                    [s["name"] for s in found] == ["good"])
        ok &= check("tiap yang dilewati punya catatan (tak hilang senyap)", len(notes) == 2)
        ok &= check("catatan menyebut nama filenya",
                    any("broken.json" in n for n in notes) and any("noassert.json" in n for n in notes))
        ok &= check("source dicatat utk telusur balik", found[0]["source"] == "good.json")
    ok &= check("folder scenarios tak ada -> nol skenario, nol catatan (bukan error)",
                mod.discover_scenarios("/tmp/tak-ada-folder-psm") == ([], []))

    # --- substitute_tokens & compare_expect ---
    ok &= check("prefix disubstitusi", mod.substitute_tokens("FROM `{prefix}orders`", "shop7_")
                == "FROM `shop7_orders`")
    ok &= check("{version} disubstitusi dari versi config.xml",
                mod.substitute_tokens("v = '{version}'", "ps_", "2.0.8") == "v = '2.0.8'")
    ok &= check("versi kosong -> {version} dibiarkan (dijaga run_scenario, bukan diganti '')",
                mod.substitute_tokens("{prefix}x {version}", "ps_") == "ps_x {version}")
    with tempfile.TemporaryDirectory() as td:
        Path(td, "config.xml").write_text(
            "<module><version><![CDATA[2.0.8]]></version></module>", encoding="utf-8")
        cdata = mod.read_declared_version(td)
        Path(td, "config.xml").write_text("<module><version> 1.2.3 </version></module>",
                                          encoding="utf-8")
        plain = mod.read_declared_version(td)
    ok &= check("read_declared_version: CDATA & teks biasa", (cdata, plain) == ("2.0.8", "1.2.3"))
    ok &= check("read_declared_version: config.xml tak ada -> ''",
                mod.read_declared_version("/tmp/tak-ada-folder-psm") == "")
    calls, restore = _install_fakes([("SELECT ver", _CP(0, "2.0.8\n")), ("SELECT n", _CP(0, "3\n"))])
    r = mod.run_scenario({}, _scen(then=[{"query": "SELECT ver", "expect": "{version}"},
                                         {"query": "SELECT n", "expect": 3}]),
                         "m", "ps_", 10, version="2.0.8")
    restore()
    ok &= check("expect '{version}' dinilai vs versi modul; expect angka tak crash",
                r["ok"] and r["conclusive"] and "harap='2.0.8'" in r["steps"][-2]["detail"])
    r = mod.run_scenario({}, _scen(then=[{"query": "SELECT 1", "expect": "{version}"}]),
                         "m", "ps_", 10)
    ok &= check("{version} dipakai tapi versi tak terbaca -> tak konklusif (bukan vonis palsu)",
                not r["conclusive"] and "config.xml" in r["note"])
    ok &= check("compare_expect normalisasi spasi", mod.compare_expect(" 2 \n", "2"))
    ok &= check("compare_expect '0' BUKAN '' (nol baris beda arti dari nilai nol)",
                not mod.compare_expect("", "0"))
    ok &= check("compare_expect beda -> False", not mod.compare_expect("2", "1"))

    # --- run_scenario: tiga kanal hasil dibedakan ---
    calls, restore = _install_fakes([])
    r = mod.run_scenario({}, _scen(then=[{"query": "SELECT 1", "expect": ""}]), "m", "ps_", 10)
    restore()
    ok &= check("restore snapshot dipanggil SEBELUM given (isolasi, bukan urut-bergantung)",
                calls and mod.BASELINE_PATH in calls[0][1])

    calls, restore = _install_fakes([("UPDATE gagal", _CP(1, "err"))])
    r = mod.run_scenario({}, _scen(given=["UPDATE gagal"]), "m", "ps_", 10)
    restore()
    ok &= check("given gagal -> TAK KONKLUSIF (kondisi rusaknya tak terbentuk)",
                r["ok"] is False and r["conclusive"] is False and "given" in r["note"])

    calls, restore = _install_fakes([("-N -B", _CP(0, "2"))])
    r = mod.run_scenario({}, _scen(then=[{"query": "SELECT c", "expect": "1"}]), "m", "ps_", 10)
    restore()
    ok &= check("then meleset -> GAGAL tapi KONKLUSIF (bukti ada, hasilnya salah)",
                r["ok"] is False and r["conclusive"] is True)
    ok &= check("detail then menyebut dapat & harap (bukan pesan hampa)",
                any("dapat=" in s["detail"] and "harap=" in s["detail"]
                    for s in r["steps"] if s["phase"] == "then"))

    calls, restore = _install_fakes([("-N -B", _CP(1, "", "table tak ada"))])
    r = mod.run_scenario({}, _scen(), "m", "ps_", 10)
    restore()
    ok &= check("query then error -> TAK KONKLUSIF (assertion tak dinilai, bukan gagal)",
                r["ok"] is False and r["conclusive"] is False)

    calls, restore = _install_fakes([("prestashop:module", _CP(1, "upgrade ditolak")),
                                     ("-N -B", _CP(0, "1"))])
    r = mod.run_scenario({}, _scen(when="upgrade"), "m", "ps_", 10)
    restore()
    ok &= check("when gagal TIDAK otomatis menggagalkan — then yang memutuskan",
                r["ok"] is True and r["conclusive"] is True)
    ok &= check("kegagalan when tetap tercatat di langkah (tak disembunyikan)",
                any(s["phase"] == "when" and s["ok"] is False for s in r["steps"]))

    # --- module_action: instance hangat + potongan yang muat alasan ---
    calls, restore = _install_fakes([("prestashop:module", _CP(0, "upgrade selesai"))])
    mod.module_action({}, "bankwire", "upgrade", 10)
    restore()
    sentuh = [i for i, (k, c) in enumerate(calls) if "touch /var/www/html/modules/bankwire/bankwire.php" in c]
    aksi = [i for i, (k, c) in enumerate(calls) if "prestashop:module" in c]
    ok &= check("upgrade menyentuh file utama module SEBELUM console (Module::$_INSTANCE hangat)",
                bool(sentuh) and bool(aksi) and sentuh[0] < aksi[0])

    calls, restore = _install_fakes([("prestashop:module", _CP(0, "selesai"))])
    mod.module_action({}, "bankwire", "install", 10)
    restore()
    ok &= check("aksi non-upgrade/reset TIDAK menyentuh file module (hangat cuma perlu di sana)",
                not any("touch " in c for kind, c in calls))

    calls, restore = _install_fakes([("prestashop:module",
                                      _CP(1, "In Module.php line 589: Notice: Undefined index: upgraded_to\n"
                                             + "x" * 1500))])
    good, detail = mod.module_action({}, "bankwire", "upgrade", 10)
    restore()
    ok &= check("potongan output `when` masih memuat pesan inti (bukan dipotong 400 karakter)",
                good is False and "Undefined index: upgraded_to" in detail)

    # --- detail langkah `given`: stderr ikut, bukan stdout saja ---
    calls, restore = _install_fakes([("chmod", _CP(127, "c1=1 f1=2",
                                     "sh: syntax error: unexpected end of file"))])
    r = mod.run_scenario({}, _scen(given=[{"sh": "chmod 0555 /x && echo c1=1 f1=2"}]), "m", "ps_", 10)
    restore()
    ok &= check("galat stderr langkah `given` ikut tercatat walau stdout terisi",
                any(s["phase"] == "given" and "syntax error" in s["detail"] for s in r["steps"]))

    # --- detail langkah: noise Deprecated (ps_mbo/Guzzle) tak menenggelamkan sentinel ---
    noise = "\n".join(f"PHP Deprecated:  GuzzleHttp\\Promise\\each() is deprecated in /x.php on line {i}"
                      for i in range(80))
    d = mod._step_detail(_CP(1, "PSM_NOT_PRICED_ABOVE_ZERO carrier=7", noise + "\nDeprecated: lain"))
    ok &= check("detail: baris Deprecated dibuang & dihitung, sentinel stdout tetap terbaca",
                "PSM_NOT_PRICED_ABOVE_ZERO" in d and "Guzzle" not in d
                and d.startswith("[81 baris Deprecated dibuang]"))
    d = mod._step_detail(_CP(1, "", "x" * 5000))
    ok &= check("detail tanpa Deprecated: tetap ekor sepanjang batas", d == "x" * mod.DETAIL_LIMIT)
    d = mod._step_detail(_CP(1, "y" * 5000, "Deprecated: a"))
    ok &= check("detail panjang + Deprecated: tak melebihi batas, catatan di depan",
                len(d) <= mod.DETAIL_LIMIT and d.startswith("[1 baris Deprecated dibuang]")
                and d.endswith("y"))

    # --- guard abort-core: console mati di core bukan kegagalan produk ---
    calls, restore = _install_fakes([("prestashop:module", _CP(1, "Notice: Undefined index: number_upgraded")),
                                     ("-N -B", _CP(0, "0"))])
    r = mod.run_scenario({}, _scen(when="upgrade", then=[{"query": "SELECT 1", "expect": "1"}]),
                         "m", "ps_", 10)
    restore()
    ok &= check("console abort di core -> TAK KONKLUSIF beralasan, `then` tak dinilai",
                r["conclusive"] is False and r["note"].startswith("core abort:")
                and "Undefined index" in r["note"]
                and not any(s["phase"] == "then" for s in r["steps"]))

    calls, restore = _install_fakes([("prestashop:module",
                                      _CP(1, 'Error thrown while running command "prestashop:module upgrade"'))])
    r = mod.run_scenario({}, _scen(when="upgrade"), "m", "ps_", 10)
    restore()
    ok &= check("penanda 'Error thrown while running command' juga dibaca abort",
                r["conclusive"] is False and "Error thrown" in r["note"])

    calls, restore = _install_fakes([("prestashop:module", _CP(1, "module menolak: kondisi tak sah")),
                                     ("-N -B", _CP(0, "1"))])
    r = mod.run_scenario({}, _scen(when="upgrade"), "m", "ps_", 10)
    restore()
    ok &= check("penolakan aksi OLEH module tetap KONKLUSIF (bukan abort core)",
                r["conclusive"] is True and r["ok"] is True)

    calls, restore = _install_fakes([(mod.BASELINE_PATH, _CP(1, "restore gagal"))])
    r = mod.run_scenario({}, _scen(), "m", "ps_", 10)
    restore()
    ok &= check("restore gagal -> TAK KONKLUSIF & given tak dijalankan",
                r["conclusive"] is False and not any(s["phase"] == "given" for s in r["steps"]))

    # --- restore_db: DB + cache runtime, bukan DB saja ---
    calls, restore = _install_fakes([])
    good, note = mod.restore_db({})
    restore()
    urut_db = [i for i, (kind, c) in enumerate(calls) if mod.BASELINE_PATH in c]
    urut_cache = [i for i, (kind, c) in enumerate(calls) if 'var/cache' in c]
    ok &= check("restore_db: DB dipulihkan dulu, cache runtime dikuras sesudahnya",
                good and note == "" and len(urut_db) == 1 and len(urut_cache) == 1
                and urut_db[0] < urut_cache[0])
    ok &= check("purge TIDAK ikut memulihkan DB (MySQL < baseline cuma sekali, purge tanpa $MYSQL)",
                len(urut_db) == 1
                and all('$MYSQL' not in c for kind, c in calls if 'var/cache' in c))

    calls, restore = _install_fakes([("var/cache", _CP(1, "read-only file system"))])
    good, note = mod.restore_db({})
    restore()
    ok &= check("purge rc!=0 -> (False, pesan) yang menyebut cache + rc, bukan pesan hampa",
                good is False and "cache" in note and "rc=1" in note)

    calls, restore = _install_fakes([("var/cache", _CP(1, "read-only file system"))])
    r = mod.run_scenario({}, _scen(given=["UPDATE {prefix}configuration SET value = 1"]), "m", "ps_", 10)
    restore()
    ok &= check("cache gagal dikuras -> TAK KONKLUSIF beralasan & `given` tak dijalankan",
                r["ok"] is False and r["conclusive"] is False and "cache" in r["note"]
                and not any(s["phase"] == "given" for s in r["steps"]))

    calls, restore = _install_fakes([])
    r = mod.run_scenario({}, _scen(given=["UPDATE {prefix}configuration SET value = 1"]), "m", "ps_", 10)
    restore()
    idx_cache = [i for i, (kind, c) in enumerate(calls) if 'var/cache' in c]
    idx_given = [i for i, (kind, c) in enumerate(calls) if 'UPDATE' in c]
    ok &= check("cache dikuras SEBELUM `given` (fixture menanam di atas cache kosong)",
                bool(idx_cache) and bool(idx_given) and idx_cache[0] < idx_given[0])

    ok &= test_no_slot_label()
    ok &= test_shards()

    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


def _shard_payload(ver, names, sources, *, ok=True, install_ok=True, errors=(), extra=None):
    scen = [{"name": n, "source": f"{n}.json", "ok": ok, "conclusive": True, "steps": []}
            for n in names]
    v = {"version": ver, "tag": "t", "install": {"ok": install_ok}, "scenarios": scen,
         "errors": list(errors), "inconclusive": [], "pass": ok and install_ok,
         "conclusive": bool(names)}
    v.update(extra or {})
    return {"module": "m", "layer": "scenario", "docker_available": True, "status": "ran",
            "scenario_sources": sources, "scenario_notes": ["n"], "pass": v["pass"],
            "versions": {ver: v}}


def test_shards():
    """Shard Lapis 5: `--shard k/n` round-robin atas urutan nama file; merge_shards menyatukan
    payload shard jadi bentuk run tanpa shard (urutan skenario, pass AND, errors tanpa duplikat,
    install gagal menang) dan menjatuhkan versi yang tak dimuat SEMUA shard."""
    ok = True
    ok &= check("parse_shard: 0/4, 3/4, 1/4/2 sah (h default 0)", mod.parse_shard("0/4") == (0, 4, 0)
                and mod.parse_shard(" 3/4 ") == (3, 4, 0) and mod.parse_shard("1/4/2") == (1, 4, 2))
    bad = []
    for raw in ("4/4", "1/0", "a/b", "1", "-1/2", None):
        try:
            mod.parse_shard(raw)
            bad.append(raw)
        except ValueError:
            pass
    ok &= check("parse_shard: k>=n, n=0, bukan k/n -> ValueError", bad == [])
    items = [{"name": str(i)} for i in range(7)]
    parts = [mod.select_shard(items, k, 3) for k in range(3)]
    ok &= check("select_shard: round-robin, tiap skenario tepat satu shard",
                [x["name"] for x in parts[0]] == ["0", "3", "6"]
                and sorted(x["name"] for p in parts for x in p) == [str(i) for i in range(7)])
    owners = [mod.shard_of(i, 3, 2) for i in range(10)]
    ok &= check("shard_of h=2: shard 0 absen di 2 putaran pertama, lalu round-robin",
                owners == [1, 2, 1, 2, 0, 1, 2, 0, 1, 2]
                and sorted(x["name"] for k in range(3)
                           for x in mod.select_shard([{"name": str(i)} for i in range(10)], k, 3, 2))
                == sorted(str(i) for i in range(10)))
    srcs = ["a.json", "b.json", "c.json", "d.json"]
    p0 = _shard_payload("9.1", ["a", "c"], srcs, errors=["e1"])
    p1 = _shard_payload("9.1", ["b", "d"], srcs, ok=False, errors=["e1", "e2"],
                        extra={"db_prefix": "ps_"})
    p1["versions"]["9.1"]["inconclusive"] = [{"scenario": "d", "note": "x"}]
    m = mod.merge_shards([p0, p1])
    v = m["versions"]["9.1"]
    ok &= check("merge_shards: skenario diurut sesuai scenario_sources",
                [x["name"] for x in v["scenarios"]] == ["a", "b", "c", "d"])
    ok &= check("merge_shards: pass = AND shard (top-level & versi), conclusive = OR",
                v["pass"] is False and m["pass"] is False and v["conclusive"] is True)
    ok &= check("merge_shards: errors digabung tanpa duplikat, inconclusive ikut",
                v["errors"] == ["e1", "e2"] and v["inconclusive"] == [{"scenario": "d", "note": "x"}])
    ok &= check("merge_shards: field yang hanya ada di shard lain ikut (setdefault)",
                v.get("db_prefix") == "ps_")
    ok &= check("merge_shards: top-level dari shard 0 (sources lengkap, notes sekali)",
                m["scenario_sources"] == srcs and m["scenario_notes"] == ["n"]
                and m["layer"] == "scenario")
    clean = mod.merge_shards([_shard_payload("9.1", ["a", "c"], srcs),
                              _shard_payload("9.1", ["b", "d"], srcs)])
    ok &= check("merge_shards: semua shard lolos -> pass True",
                clean["pass"] is True and clean["versions"]["9.1"]["pass"] is True)
    broken = _shard_payload("9.1", [], srcs, install_ok=False)
    broken["versions"]["9.1"]["install"] = {"ok": False, "detail": "boom"}
    mi = mod.merge_shards([_shard_payload("9.1", ["a"], srcs), broken])
    ok &= check("merge_shards: install shard yang gagal menang atas yang ok",
                mi["versions"]["9.1"]["install"] == {"ok": False, "detail": "boom"}
                and mi["versions"]["9.1"]["pass"] is False)
    skipped = _shard_payload("9.1", ["b"], srcs)
    skipped["versions"] = {}
    mm = mod.merge_shards([_shard_payload("9.1", ["a"], srcs), skipped])
    ok &= check("merge_shards: versi yang tak dimuat SEMUA shard dijatuhkan (bukti separuh)",
                mm["versions"] == {})

    # --- run sebagian: select_only, read_only_file, merge_reused ---
    scs = [dict(_scen(name=n), source=f"{n}.json") for n in ("a", "b", "c", "d")]
    ok &= check("select_only: urutan discover dipertahankan, source tak dikenal diabaikan",
                [x["name"] for x in mod.select_only(scs, ["d.json", "b.json", "zz.json"])]
                == ["b", "d"])
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "only.json"
        f.write_text('["a.json"]', encoding="utf-8")
        ok &= check("read_only_file: list nama terbaca", mod.read_only_file(f) == ["a.json"])
        bad = []
        for raw in ("[]", "[1]", '[""]', "42", "\n#komentar\n"):
            f.write_text(raw, encoding="utf-8")
            try:
                mod.read_only_file(f)
            except ValueError:
                bad.append(raw)
        ok &= check("read_only_file: list kosong / bukan string / skalar JSON / tanpa nama -> ValueError",
                    len(bad) == 5)
        # Bentuk longgar (pengiriman 2026-12-15: 4 percobaan sebelum JSON list diterima).
        ok &= check("read_only_file: nama dipisah koma, .json opsional, path dipotong, tanpa duplikat",
                    mod.read_only_file("a.json, tests/scenarios/b,a") == ["a.json", "b.json"])
        f.write_text("# subset\na.json\nb, c.json\n", encoding="utf-8")
        ok &= check("read_only_file: file teks satu nama per baris / koma, `#` komentar",
                    mod.read_only_file(f) == ["a.json", "b.json", "c.json"])
        spec = Path(td) / "tests" / "scenarios"
        spec.mkdir(parents=True)
        (spec / "x.json").write_text('{"name": "x"}', encoding="utf-8")
        ok &= check("read_only_file: path satu spec skenario -> spec itu",
                    mod.read_only_file(str(spec / "x.json")) == ["x.json"])
        (spec / "rusak.json").write_text("{", encoding="utf-8")
        ok &= check("unknown_only: nama tak ada di tests/scenarios ditolak; spec ada tapi cacat bukan",
                    mod.unknown_only(td, ["x.json", "rusak.json", "zz.json"]) == ["zz.json"])
        err = mod.unknown_only_error(td, ["zz.json"])
        ok &= check("unknown_only_error: sebut nama & daftar yang tersedia",
                    err and "zz.json" in err and "x.json" in err
                    and mod.unknown_only_error(td, ["x.json"]) is None)
        # prestawp 2026-12-31: a comma list past the file name limit crashed (ENAMETOOLONG).
        names = [f"scenario-with-a-long-name-{i:02d}" for i in range(20)]
        ok &= check("read_only_file: a comma list longer than a file name may be is read as names",
                    mod.read_only_file(",".join(names)) == [f"{n}.json" for n in names])
        # carousel 2027-01-01: six flags ran one scenario, and the run reported pass.
        ok &= check("read_only_files: every repeated flag counts, without doubles",
                    mod.read_only_files(["x", "y,x", str(spec / "x.json"), "z"])
                    == ["x.json", "y.json", "z.json"])
        import subprocess
        r = subprocess.run(["uv", "run", str(Path(mod.__file__)), td, "--versions", "9.1",
                            "--only-file", "x,zz"], capture_output=True, text=True)
        ok &= check("CLI: an unknown name in an earlier --only-file is seen too",
                    subprocess.run(["uv", "run", str(Path(mod.__file__)), td, "--versions", "9.1",
                                    "--only-file", "first-unknown", "--only-file", "x"],
                                   capture_output=True, text=True).stderr.count("first-unknown") > 0)
        ok &= check("CLI: --only-file nama tak dikenal -> exit 2 sebelum Docker, pesan menyebutnya",
                    r.returncode == 2 and "zz.json" in r.stderr)
        fl_path = Path(mod.__file__).parent / "ps-flashlight-run.py"
        r = subprocess.run(["uv", "run", str(fl_path), td, "--versions", "9.1", "--with-scenarios",
                            str(Path(td) / "scen.json"), "-o", str(Path(td) / "fl.json"),
                            "--scenario-only-file", "zz", "--scenario-only-file", "x"],
                           capture_output=True, text=True)
        ok &= check("CLI flashlight --scenario-only-file nama tak dikenal -> exit 2",
                    r.returncode == 2 and "zz.json" in r.stderr)
    res = lambda n, ok_=True: {"name": n, "source": f"{n}.json", "ok": ok_,  # noqa: E731
                               "conclusive": True, "steps": []}

    def _partial(**kw):
        v = {"tag": "9.1.4-nginx", "install": {"ok": True}, "errors": [], "inconclusive": [],
             "pass": True, "conclusive": True, "scenarios": [res("b"), res("d")]}
        v.update(kw)
        return {"scenario_sources": ["a.json", "b.json", "c.json", "d.json"],
                "versions": {"9.1": v}}
    sub = {"reuse": [res("a"), dict(res("c"), reused_from={"source_fingerprint": "f0",
                                                            "session": "s0"})],
           "from_fingerprint": "f1", "from_session": "s1", "tag": "9.1.4-nginx"}
    pay = _partial()
    why = mod.merge_reused(pay, "9.1", sub)
    v = pay["versions"]["9.1"]
    ok &= check("merge_reused: hasil lama tergabung urut scenario_sources; reused_from lama "
                "dipertahankan (rantai)",
                why is None and [x["name"] for x in v["scenarios"]] == ["a", "b", "c", "d"]
                and v["scenarios"][0]["reused_from"] == {"source_fingerprint": "f1",
                                                         "session": "s1"}
                and v["scenarios"][2]["reused_from"]["source_fingerprint"] == "f0"
                and "reused_from" not in v["scenarios"][1])
    ok &= check("merge_reused: scenario_reuse {ran 2, reused 2, sesi asal}, pass tak berubah",
                v["scenario_reuse"] == {"ran": 2, "reused": 2, "from_fingerprint": "f1",
                                        "sessions": ["s0", "s1"]}
                and v["pass"] is True)
    for name, kw in (("image lain", {"tag": "9.1.5-nginx"}),
                     ("install gagal", {"install": {"ok": False}}),
                     ("error run", {"errors": ["snapshot gagal"]})):
        pay = _partial(**kw)
        why = mod.merge_reused(pay, "9.1", sub)
        ok &= check(f"merge_reused: {name} -> tak digabung, beralasan",
                    bool(why) and len(pay["versions"]["9.1"]["scenarios"]) == 2)
    ok &= check("merge_reused: versi absen -> beralasan",
                bool(mod.merge_reused({"versions": {}}, "9.1", sub)))
    return ok


def test_no_slot_label():
    """Boot Lapis 5 (compose & manual) TAK PERNAH mencap psm.slots: container-nya tak dihitung
    di slot E2E sedaemon (cell-contract.md > Config keys > psm_e2e_slots). Label dibaca dari
    teks compose ter-render dan argv `docker run` yang ditangkap — tanpa Docker nyata."""
    import re
    import subprocess
    ok = True
    fl = mod.fl
    names = ("compose_available", "image_present", "wait_healthy", "_teardown")
    saved = ({n: getattr(fl, n) for n in names}, fl.subprocess.run)
    compose, runs = [], []

    def fake_run(cmd, **kw):
        if cmd[:2] == ["docker", "compose"] and "up" in cmd:
            compose.append(Path(cmd[cmd.index("-f") + 1]).read_text(encoding="utf-8"))
        if cmd[:2] == ["docker", "run"]:
            runs.append(list(cmd))
        out = "cid0\n" if ("ps" in cmd and "-q" in cmd) else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")
    try:
        fl.compose_available = lambda: True
        fl.image_present = lambda ref: True
        fl.wait_healthy = lambda c, t, poll=3.0: ("-db-" in c, "x")  # DB sehat, PS tidak
        fl._teardown = lambda s: None
        fl.subprocess.run = fake_run
        with tempfile.TemporaryDirectory() as td:
            for orch in ("compose", "manual"):
                mod.run_one_version(Path(td), "m", "9.1", "9.1.4-nginx", [_scen()],
                                    orchestrator=orch, db_image="db", ps_domain="localhost:8000",
                                    startup_timeout=1, op_timeout=1, allow_pull=False)
    finally:
        for n, v in saved[0].items():
            setattr(fl, n, v)
        fl.subprocess.run = saved[1]
    total = sum(int(n) for t in compose for n in re.findall(r'psm\.slots: "(\d+)"', t))
    total += sum(1 for r in runs for a in r if a.startswith("psm.slots="))
    ps_run = any(r[-1] == f"{fl.IMAGE}:9.1.4-nginx" for r in runs)
    ok &= check("boot Lapis 5 compose & manual terjadi (teks compose + docker run PS ditangkap)",
                len(compose) == 1 and ps_run)
    ok &= check("boot Lapis 5: psm.slots compose 0 / manual 0", total == 0)
    return ok


if __name__ == "__main__":
    sys.exit(main())
