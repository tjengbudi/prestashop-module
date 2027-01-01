#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test untuk ps-flashlight-run.py — fungsi murni & orkestrasi (tanpa Docker).

Menguji parsing (tag-map, install, phpstan), pembuatan compose, gerbang kesiapan,
dan degrade jujur — semua tanpa menjalankan container nyata (image besar). Docker
di-monkeypatch. Jalankan: uv run scripts/tests/test-ps-flashlight-run.py
"""
import ast
import importlib.util
import json
import os
import re
import socket
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock


def _literal_const(path, name):
    """Baca konstanta literal top-level dari file Python TANPA mengimpornya."""
    for node in ast.parse(Path(path).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"konstanta {name} tak ditemukan di {path}")


def _argparse_default(path, flag):
    """Nilai `default=` sebuah add_argument, dibaca lewat AST TANPA mengimpor skripnya.

    Dibandingkan per-NILAI, bukan per-teks: default boleh ditulis literal telanjang
    ATAU lewat konstanta top-level (ps-static-scan memakai DEFAULT_TARGETS karena
    test lain perlu merujuk daftar target yang benar-benar dipakai CLI). Pencocokan
    string mentah dulu menganggap konstanta-bernama sebagai drift — persis kebalikan
    dari yang dijaga: satu sumber kebenaran.
    """
    src = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            continue
        if not any(isinstance(a, ast.Constant) and a.value == flag for a in node.args):
            continue
        for kw in node.keywords:
            if kw.arg != "default":
                continue
            if isinstance(kw.value, ast.Constant):
                return kw.value.value
            if isinstance(kw.value, ast.Name):
                return _literal_const(path, kw.value.id)
            return None
    return None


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

MOD_PATH = Path(__file__).resolve().parent.parent / "ps-flashlight-run.py"
spec = importlib.util.spec_from_file_location("ps_flashlight_run", MOD_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


# Laporan phpstan yang REALISTIS: produsen selalu menulis canary ke pohon module, jadi laporan
# yang benar-benar menganalisis module SELALU memuat temuannya. file_errors=3 = 2 milik module
# + 1 canary; yang boleh sampai ke vonis cuma yang 2.
PHPSTAN_JSON = ('{"totals":{"errors":0,"file_errors":3},'
                '"files":{"a.php":{"errors":2,"messages":['
                '{"message":"bad","line":3},{"message":"worse","line":9}]},'
                '"/var/www/html/modules/m/psm-coverage-canary.php":{"errors":1,"messages":['
                '{"message":"Function psm_canary_undefined_fn_xyz not found.","line":2}]}},'
                '"errors":[]}')
# Canary TAK muncul = phpstan tak menyentuh pohon module. Bentuknya identik dgn module bersih —
# itulah sebabnya laporan JSON saja tak pernah cukup.
PHPSTAN_JSON_NOCOVER = '{"totals":{"errors":0,"file_errors":0},"files":{},"errors":[]}'


def test_script_token():
    """Token proses diri harus nama yang EKSAK ada di cmdline, juga di bawah `python -m`.

    `python -m pytest` menaruh `__main__.py` di argv[0], nama yang tak pernah tertulis di
    cmdline — entry_state() lalu membaca proses run itu sendiri sebagai pid-reused.
    """
    import types
    ok = True
    saved_argv, saved_main = sys.argv[:], sys.modules.get("__main__")
    saved_cmd = mod._proc_cmdline
    try:
        sys.argv[0] = "/x/ps-run-layer.py"
        ok &= check("script token: run biasa = basename argv[0]", mod._script_token() == "ps-run-layer.py")
        fake_main = types.ModuleType("__main__")
        fake_main.__spec__ = types.SimpleNamespace(name="pytest.__main__")
        sys.modules["__main__"] = fake_main
        sys.argv[0] = "/venv/lib/pytest/__main__.py"
        mod._proc_cmdline = lambda pid: "/usr/bin/python3 -m pytest -q tests"
        ok &= check("script token: `python -m pytest` = 'pytest' (ada di cmdline), bukan __main__.py",
                    mod._script_token() == "pytest")
        mod._proc_cmdline = lambda pid: None
        ok &= check("script token: cmdline tak terbaca -> fallback basename, tanpa exception",
                    mod._script_token() == "__main__.py")
    finally:
        sys.argv[:] = saved_argv
        if saved_main is not None:
            sys.modules["__main__"] = saved_main
        mod._proc_cmdline = saved_cmd
    return ok


def main():
    ok = True

    # --- written_line: output anak ps-run-layer (sementara) tak disebut "ditulis:" ---
    ok &= check("written_line: output sementara psm-layer-* -> bukan 'ditulis:'; lainnya 'ditulis:'",
                not mod.written_line("/tmp/psm-layer-ab12/9.1.json").startswith("ditulis:")
                and "jangan dibaca" in mod.written_line("/tmp/psm-layer-ab12/scenario/9.1.json")
                and mod.written_line("/r/mymod-flashlight-9.1.json") == "ditulis: /r/mymod-flashlight-9.1.json")

    # --- parse_tag_map ---
    ok &= check("tag-map kosong -> default", mod.parse_tag_map("") == mod.DEFAULT_TAG_MAP)
    tm = mod.parse_tag_map("9.1=9.1.4-nginx,8.1=8.1.6-nginx")
    ok &= check("tag-map custom diparse", tm.get("9.1") == "9.1.4-nginx" and tm.get("8.1") == "8.1.6-nginx")
    tm2 = mod.parse_tag_map("9.1=9.1.4-nginx,rusak")
    ok &= check("entri tanpa '=' diabaikan", tm2 == {"9.1": "9.1.4-nginx"})
    ok &= check("default tag-map punya 1.7.8/8.1/9.1",
                all(k in mod.DEFAULT_TAG_MAP for k in ("1.7.8", "8.1", "9.1")))

    # --- extra tag-map MENAMBAH (kanal terpisah dari --tag-map yang MENGGANTI) ---
    # Dulu satu-satunya kanal mengganti peta: satu tag "tambahan" menjatuhkan tag versi
    # lain -> tag telanjang -> image tak ada -> SELURUH Lapis 2 void diam-diam.
    ok &= check("extra tag-map: versi baru masuk, default lain UTUH",
                mod.parse_tag_map("", "9.2=9.2.0-nginx") == {**mod.DEFAULT_TAG_MAP, "9.2": "9.2.0-nginx"})
    ok &= check("extra tag-map menimpa base utk versi sama",
                mod.parse_tag_map("9.1=a", "9.1=b") == {"9.1": "b"})
    ok &= check("extra tag-map di atas peta pengganti (base tetap yang diganti)",
                mod.parse_tag_map("9.1=a", "9.2=c") == {"9.1": "a", "9.2": "c"})
    ok &= check("extra kosong -> peta tak berubah", mod.parse_tag_map("", "") == mod.DEFAULT_TAG_MAP)

    # --- parse_install ---
    ok &= check("install OK", mod.parse_install("...PSM_INSTALL_OK...")["ok"] is True)
    ok &= check("install FAIL", mod.parse_install("...PSM_INSTALL_FAIL...")["ok"] is False)
    ci = mod.parse_install("PSM_COPY_FAIL")
    ok &= check("copy fail -> copy_fail True & ok False", ci["copy_fail"] is True and ci["ok"] is False)

    # --- enh-3 (ronde-6): PSM_INSTALL_FAIL DIBACA (dulu ditulis, nol pembaca). Membedakan
    #     "installer menjalankan lalu MENOLAK module" (no_verdict False, boleh memblok) dari
    #     "installer tak pernah mencapai vonisnya: exec mati / output terpotong" (no_verdict
    #     True, infra). Dulu keduanya jatuh ke ok=False -> infra murni dijual sbg vonis memblok.
    ok &= check("PSM_INSTALL_FAIL -> ok False & no_verdict False (installer memvonis: ditolak)",
                mod.parse_install("...PSM_INSTALL_FAIL...")["no_verdict"] is False)
    ok &= check("PSM_INSTALL_OK -> no_verdict False (installer memvonis: diterima)",
                mod.parse_install("...PSM_INSTALL_OK...")["no_verdict"] is False)
    ok &= check("output tanpa sentinel vonis (exec mati) -> no_verdict True (bukan module ditolak)",
                mod.parse_install("Error response from daemon: Container is not running")["no_verdict"] is True)
    ok &= check("output kosong -> no_verdict True", mod.parse_install("")["no_verdict"] is True)
    # Writer: PSM_INSTALL_FAIL benar-benar diemit blok install (produsen==konsumen). Mutasi
    # 'echo PSM_INSTALL_FAIL' -> 'echo PSM_BANANA' dulu bikin SEMUA suite tetap hijau (assert
    # lama lolos krn PSM_INSTALL_OK absen, bukan krn PSM_INSTALL_FAIL ada) — kini merah.
    ok &= check("INSTALL_BLOCK_SH benar-benar mengemit PSM_INSTALL_FAIL (writer utk no_verdict)",
                "PSM_INSTALL_FAIL" in mod.INSTALL_BLOCK_SH)

    # --- sentinel infra: dibaca aggregate HARUS benar-benar diemit inner-script ---
    # (dulu no_console dibaca tapi tak pernah ditulis -> jalur degrade mati -> image
    #  tanpa bin/console jatuh ke PSM_INSTALL_FAIL = vonis memblok palsu)
    ok &= check("no_console terbaca dari sentinel", mod.parse_install("PSM_NO_CONSOLE")["no_console"] is True)
    ok &= check("no_psroot terbaca dari sentinel", mod.parse_install("PSM_NO_PSROOT")["no_psroot"] is True)
    ok &= check("install OK -> bukan infra", mod.parse_install("PSM_INSTALL_OK")["no_console"] is False)
    ok &= check("INNER_SH benar-benar mengemit PSM_NO_CONSOLE (produsen == konsumen)",
                "echo PSM_NO_CONSOLE" in mod.INNER_SH)
    ok &= check("INNER_SH menggerbang install pada bin/console (bukan install-fail palsu)",
                "[ ! -f bin/console ]" in mod.INNER_SH)

    # --- parse_phpstan: neon MILIK MODULE (GEN=0) -> konklusif (errors nyata) ---
    conc = mod.parse_phpstan(f"PSM_PHPSTAN_GEN=0\nPSM_PHPSTAN_JSON_START {PHPSTAN_JSON} PSM_PHPSTAN_JSON_END")
    ok &= check("phpstan module-neon -> errors exact 2", conc.get("parse_ok") and conc.get("errors") == 2)
    ok &= check("phpstan module-neon -> generated_config False & 2 pesan",
                conc.get("generated_config") is False and len(conc.get("error_messages", [])) == 2)

    # --- parse_phpstan: neon AUTO-GENERATE (GEN=1) -> ADVISORY (errors=0, warnings) ---
    adv = mod.parse_phpstan(f"PSM_PHPSTAN_GEN=1\nPSM_PHPSTAN_JSON_START {PHPSTAN_JSON} PSM_PHPSTAN_JSON_END")
    ok &= check("phpstan auto-neon -> advisory: errors=0 (tak memblok)", adv.get("errors") == 0)
    ok &= check("phpstan auto-neon -> temuan jadi warnings & generated_config True",
                adv.get("warnings") == 2 and adv.get("generated_config") is True)

    # --- CANARY: kontrol positif cakupan phpstan (keputusan user 2026-07-17, opsi 1) ---
    # Laporan JSON phpstan TAK bisa membedakan "bersih" dari "tak menganalisis apa-apa": map
    # `files` cuma memuat file YANG BER-ERROR, jadi module bersih & module yang neon-nya
    # mengecualikan dirinya sama-sama menghasilkan files:{} + file_errors:0. Tanpa kontrol
    # positif, yang kedua dulu diklaim "coding standard bersih, konklusif".
    ok &= check("canary terdeteksi -> coverage_ok True (phpstan benar-benar menyentuh module)",
                conc.get("coverage_ok") is True and adv.get("coverage_ok") is True)
    ok &= check("temuan canary TAK bocor ke vonis (2 pesan module, bukan 3)",
                conc.get("errors") == 2 and len(conc.get("error_messages", [])) == 2
                and not any("canary" in (m.get("file") or "")
                            for m in conc.get("error_messages", [])))
    nocov = mod.parse_phpstan(
        f"PSM_PHPSTAN_GEN=0\nPSM_PHPSTAN_JSON_START {PHPSTAN_JSON_NOCOVER} PSM_PHPSTAN_JSON_END")
    ok &= check("canary tak muncul -> coverage_ok False (0 error = tak diukur, bukan bersih)",
                nocov.get("parse_ok") is True and nocov.get("errors") == 0
                and nocov.get("coverage_ok") is False)
    # Nama canary dipakai DUA sisi: INNER_SH menulis filenya, parse_phpstan mengenalinya di
    # laporan. Dua string terpisah bisa mendrift diam-diam & mematikan kontrol positifnya
    # tanpa satu test pun merah — sama seperti rename CONTAINER_PREFIX dulu.
    # Assert ke perintah TULIS-nya, bukan sekadar "nama canary muncul di INNER_SH": baris `rm -f`
    # juga memuat nama itu, jadi cek keberadaan saja tetap hijau walau penulisannya dimatikan
    # atau namanya mendrift (kubuktikan: 2 mutasi lolos senyap sebelum assert ini diperketat).
    ok &= check("INNER_SH MENULIS canary dgn nama yang SAMA dgn yang dikenali parse_phpstan",
                f'> "modules/$MOD_NAME/{mod.CANARY_BASENAME}"' in mod.INNER_SH)
    ok &= check("INNER_SH menghapus canary lagi sesudah phpstan",
                f'rm -f "modules/$MOD_NAME/{mod.CANARY_BASENAME}"' in mod.INNER_SH)
    # Nama itu DITURUNKAN dari konstanta, bukan diketik ulang di INNER_SH. Bedanya nyata:
    # diketik ulang -> rename konstanta memalsukan error yang memblok (temuan canary tak
    # dikenali lalu dihitung sbg milik module) SEKALIGUS memvoidkan cakupan. Di-sulih ->
    # drift-nya mustahil, bukan sekadar terjaga test.
    # Hitung nama TELANJANG, bukan yang berkutip: mutasi yang mengetik ulang literalnya dgn
    # kutip tunggal lolos dari hitungan berkutip-ganda (kubuktikan). Tepat SATU kemunculan di
    # seluruh source = definisi konstanta; lebih dari itu berarti ada yang mengetik ulang.
    ok &= check("nama canary disulih dari konstanta (token habis, literal tak diketik ulang)",
                mod._CANARY_TOKEN not in mod.INNER_SH
                and MOD_PATH.read_text().count(mod.CANARY_BASENAME) == 1)

    # --- shim autoloader PS9 (harness-gotchas #3, terreproduksi 9.1.4 atas mycarrier_rj) ---
    ok &= check("shim PS9 disulih dari aset (token habis, isi aset utuh di INNER_SH)",
                mod._PS9_SHIM_TOKEN not in mod.INNER_SH and mod.PS9_SHIM_SRC in mod.INNER_SH
                and "class PrestaShopAutoload" in mod.PS9_SHIM_SRC
                and "class_exists('PrestaShopAutoload', false)" in mod.PS9_SHIM_SRC)
    gen_branch = mod.INNER_SH.split('if [ -f "$EXT" ]; then', 1)[1].split("  else", 1)[0]
    ok &= check("shim hanya di cabang neon auto-generate ber-extension, digerbang core tanpa "
                "classes/PrestaShopAutoload.php (9.x), dan masuk bootstrapFiles",
                "if [ ! -f classes/PrestaShopAutoload.php ]; then" in gen_branch
                and "bootstrapFiles" in gen_branch and "psm-phpstan-ps9-shim.php" in gen_branch
                and "echo PSM_PHPSTAN_PS9_SHIM" in gen_branch
                and mod.INNER_SH.replace(mod.PS9_SHIM_SRC, "").count("bootstrapFiles") == 1)
    ok &= check("shim ditulis via heredoc ber-delimiter kutip (isi PHP literal, tanpa ekspansi $)",
                "<<'PSM_SHIM'" in mod.INNER_SH)
    aborted_json = json.dumps({"totals": {"errors": 1, "file_errors": 0}, "files": {}, "errors": [
        "Internal error: Class \"PrestaShopAutoload\" not found while analysing file "
        "/var/www/html/modules/m/src/S.php\n\nRun PHPStan with -v option"]})
    ab = mod.parse_phpstan(f"PSM_PHPSTAN_GEN=0\nPSM_PHPSTAN_JSON_START Detected PS version 9.1.4\n"
                           f"{aborted_json} PSM_PHPSTAN_JSON_END")
    ok &= check("Internal error -> abort_reason (baris pertama), coverage_ok False, hitungan error "
                "tak berubah (vonis tetap konservatif)",
                ab.get("abort_reason", "").startswith("Internal error: Class \"PrestaShopAutoload\"")
                and "\n" not in ab["abort_reason"] and ab.get("coverage_ok") is False
                and ab.get("errors") == 1 and ab.get("ps9_shim") is False)
    sh = mod.parse_phpstan(f"PSM_PHPSTAN_GEN=1\nPSM_PHPSTAN_PS9_SHIM\nPSM_PHPSTAN_JSON_START "
                           f"{PHPSTAN_JSON} PSM_PHPSTAN_JSON_END")
    ok &= check("sentinel PSM_PHPSTAN_PS9_SHIM -> ps9_shim True; laporan normal tanpa abort_reason",
                sh.get("ps9_shim") is True and "abort_reason" not in sh
                and sh.get("coverage_ok") is True)
    ok &= check("canary dijamin ber-error di level phpstan berapa pun (fungsi tak dikenal)",
                "psm_canary_undefined_fn_xyz();" in mod.INNER_SH)

    # --- BASELINE per versi (kontrak §C15-12): neon module meng-include baseline dgn
    #     NAMA TETAP, jadi HANYA baseline versi yang diuji yang boleh mendarat di nama
    #     itu. Tanpa bukti ini, run "hijau" bisa berarti baseline versi lain yang kepakai
    #     atau tak ada baseline sama sekali (lalu vonis konklusif dijual tanpa dasar).
    ok &= check("INNER_SH menyalin baseline versi ini ke nama tetap phpstan-baseline.neon",
                'cp "$BL" "modules/$MOD_NAME/phpstan-baseline.neon"' in mod.INNER_SH)
    ok &= check("INNER_SH melaporkan baseline yang kepakai via sentinel",
                'echo "PSM_PHPSTAN_BASELINE=$v"' in mod.INNER_SH)
    ok &= check("baseline terbaca dari sentinel (bukti run konklusif pakai baseline versi ini)",
                mod.parse_phpstan("PSM_PHPSTAN_GEN=0\nPSM_PHPSTAN_BASELINE=8.1\n"
                                  f"PSM_PHPSTAN_JSON_START {PHPSTAN_JSON} PSM_PHPSTAN_JSON_END")
                .get("baseline") == "8.1")
    ok &= check("tanpa sentinel -> baseline None (bukan diam-diam dianggap ada)",
                conc.get("baseline") is None)
    ok &= check("gagal salin baseline terpetasi (tak jatuh jadi 'bersih')",
                mod.parse_phpstan("PSM_PHPSTAN_GEN=0\nPSM_PHPSTAN_BASELINE_COPY_FAIL\n"
                                  f"PSM_PHPSTAN_JSON_START {PHPSTAN_JSON} PSM_PHPSTAN_JSON_END")
                .get("baseline_copy_fail") is True)
    ok &= check("kandidat nama baseline: versi penuh dulu, lalu bentuk pendek",
                mod.baseline_candidates("1.7.8.11") == ["1.7.8.11", "1.7.8", "1.7", "1"])
    ok &= check("kandidat baseline dikirim ke container lewat env satu kanal dgn MOD_NAME",
                '"PSM_BASELINE_CANDIDATES"' in MOD_PATH.read_text())

    # --- Seam sentinel: WRITER dibagi, bukan cuma reader ---
    # Sentinel install berpasangan dgn parse_install. Reader-nya sudah dibagi lewat impor sejak
    # awal; writer-nya disalin ke INSTALL_SH milik Lapis 4 — jadi rename satu sentinel di satu
    # sisi membuat install dilaporkan GAGAL untuk module yang sukses, lalu jatuh jadi
    # tak-konklusif berbentuk infra & `ready` turun tanpa ada yang menyebut sebabnya.
    _e2e_path = MOD_PATH.parent / "ps-e2e-run.py"
    _spec_e = importlib.util.spec_from_file_location("ps_e2e_run_x", _e2e_path)
    _e2e = importlib.util.module_from_spec(_spec_e)
    _spec_e.loader.exec_module(_e2e)
    # Kesamaan ISI + bukti tak diketik ulang di bawah = derivasi. (Identitas objek tak bisa
    # dipakai: test ini memuat ps-e2e-run segar, yang memuat instance ps-flashlight-run-nya
    # sendiri, jadi objeknya memang beda meski sumbernya satu.)
    ok &= check("Lapis 4 memakai blok install dari PEMILIKNYA (isi sama persis)",
                _e2e.INSTALL_SH == mod.INSTALL_BLOCK_SH)
    ok &= check("INNER_SH (Lapis 2) dibangun dari blok yang sama",
                mod.INNER_SH.startswith(mod.INSTALL_BLOCK_SH))
    ok &= check("blok install tak diketik ulang di ps-e2e-run",
                "PSM_INSTALL_OK" not in _e2e_path.read_text())
    # Tiap sentinel yang dibaca parse_install benar-benar ditulis blok itu — pasangan
    # writer/reader dikunci di sini, bukan dianggap benar.
    ok &= check("tiap sentinel yang dibaca parse_install ditulis blok install",
                all(s in mod.INSTALL_BLOCK_SH
                    for s in ("PSM_COPY_FAIL", "PSM_NO_PSROOT", "PSM_NO_CONSOLE",
                              "PSM_INSTALL_OK", "PSM_INSTALL_FAIL")))
    # (Gerbang prosa pembersih dulu berdiri DUA kali: sekali di sini utk SKILL.md saja, sekali
    # di bawah utk kedua dokumen. Yang di sini dilebur ke bawah — satu aturan satu pemilik —
    # karena keduanya kini menjaga kontrak yang sama & yang bawah mencakupnya penuh.)

    # Pemotong log kopel ke AWALAN sentinel fase phpstan; kunci awalannya benar-benar awalan
    # SEMUA sentinel itu, kalau tidak split() mengembalikan seluruh output & log install
    # menelan laporan phpstan.
    ok &= check("tiap sentinel fase phpstan berawalan PHPSTAN_SENTINEL_PREFIX",
                all(s.startswith(mod.PHPSTAN_SENTINEL_PREFIX)
                    for s in ("PSM_PHPSTAN_GEN=", "PSM_PHPSTAN_JSON_START",
                              "PSM_PHPSTAN_JSON_END", "PSM_PHPSTAN_ABSENT"))
                and mod.PHPSTAN_SENTINEL_PREFIX in mod.INNER_SH)

    # --- parse_phpstan: degrade jujur ---
    ok &= check("phpstan absent -> available False", mod.parse_phpstan("PSM_PHPSTAN_ABSENT").get("available") is False)
    ok &= check("phpstan tanpa penanda -> parse_ok False",
                mod.parse_phpstan("PSM_PHPSTAN_GEN=0 tak-ada-marker").get("parse_ok") is False)
    broken = mod.parse_phpstan("PSM_PHPSTAN_JSON_START bukan-json PSM_PHPSTAN_JSON_END")
    ok &= check("phpstan JSON rusak -> parse_ok False (tak menebak)", broken.get("parse_ok") is False)
    # error non-file (mis. bootstrap/neon) tetap terhitung
    generic = mod.parse_phpstan('PSM_PHPSTAN_GEN=0\nPSM_PHPSTAN_JSON_START {"totals":{"file_errors":0},"files":{},"errors":["neon rusak"]} PSM_PHPSTAN_JSON_END')
    ok &= check("phpstan error non-file terhitung (count=1)", generic.get("errors") == 1)

    # --- with_spare_subnet: docker out of address pools (prestawp 2026-12-31) ---
    import ipaddress
    empty = "Error response from daemon: all predefined address pools have been fully subnetted"
    taken = "Error response from daemon: Pool overlaps with other one on this address space"

    def _subnet_run(*errors):
        seen, left = [], list(errors)

        def attempt(subnet):
            seen.append(subnet)
            err = left.pop(0) if left else ""
            return types.SimpleNamespace(returncode=1 if err else 0, stderr=err)
        return mod.with_spare_subnet(attempt).returncode, seen

    ok &= check("spare subnet: docker chooses while its pools last", _subnet_run() == (0, [None]))
    rc_s, seen_s = _subnet_run(empty, taken)
    ok &= check("spare subnet: empty pools -> a /28 of the test range; a taken one is drawn again",
                rc_s == 0 and seen_s[0] is None and len(seen_s) == 3
                and all(ipaddress.ip_network(s).subnet_of(mod.SPARE_RANGE)
                        and ipaddress.ip_network(s).prefixlen == 28 for s in seen_s[1:]))
    ok &= check("spare subnet: another error is no reason to try again",
                _subnet_run("permission denied") == (1, [None]))
    ok &= check("spare subnet: gives up after SPARE_TRIES",
                (lambda r: r[0] == 1 and len(r[1]) == mod.SPARE_TRIES + 1)(_subnet_run(*[empty] * 20)))
    yml_sub = mod._compose_file_text("mariadb:lts", "img:9.1", "localhost:8000", "/x/mod",
                                     subnet="198.19.0.16/28")
    ok &= check("compose: the subnet goes to the default network, next to its labels",
                yml_sub.rstrip().endswith("ipam:\n      config:\n        - subnet: 198.19.0.16/28")
                and "ipam" not in mod._compose_file_text("mariadb:lts", "img:9.1", "h", "/x/mod"))

    # --- _compose_file_text: DB + flashlight berpasangan, env benar ---
    yml = mod._compose_file_text("mariadb:lts", "prestashop/prestashop-flashlight:9.1.4-nginx",
                                 "localhost:8000", "/x/mod")
    for needle in ("image: mariadb:lts", "image: prestashop/prestashop-flashlight:9.1.4-nginx",
                   "MYSQL_HOST: db", "condition: service_healthy", "healthcheck.sh",
                   "/x/mod:/ps-module-src:ro", "PS_DOMAIN: localhost:8000"):
        ok &= check(f"compose berisi '{needle}'", needle in yml)
    # backward-compat: tanpa publish -> TAK ada port terpublish (perilaku lama utuh)
    ok &= check("compose default tanpa 'ports:' (backward-compat)", "ports:" not in yml)
    # publish opsional (dipakai Lapis 4 E2E): port HTTP flashlight terpublish ke host
    yml_pub = mod._compose_file_text("mariadb:lts", "prestashop/prestashop-flashlight:9.1.4-nginx",
                                     "localhost:8000", "/x/mod", publish="8000:80")
    ok &= check("compose publish -> ada 'ports:' & '8000:80'",
                "ports:" in yml_pub and '- "8000:80"' in yml_pub)

    # --- wait_healthy: sinyal kesiapan dari HEALTH container (monkeypatch) ---
    orig_health = mod._health_status
    try:
        mod._health_status = lambda c: "healthy"
        ok &= check("health 'healthy' -> (True, healthy)", mod.wait_healthy("x", 1) == (True, "healthy"))
        mod._health_status = lambda c: "unhealthy"
        okc, st = mod.wait_healthy("x", 1)
        ok &= check("health 'unhealthy' -> (False, unhealthy)", okc is False and st == "unhealthy")
        mod._health_status = lambda c: "starting"
        okc, st = mod.wait_healthy("x", 0.05, poll=0.01)
        ok &= check("health 'starting' terus -> timeout (False)", okc is False and st.startswith("timeout"))
    finally:
        mod._health_status = orig_health

    # --- run_one_version: image absen + pull tak diizinkan -> skipped_image (degrade jujur) ---
    orig_present, orig_compose = mod.image_present, mod.compose_available
    try:
        mod.image_present = lambda ref: False   # simulasikan image absen tanpa Docker
        mod.compose_available = lambda: True
        r = mod.run_one_version(Path("/tmp"), "testmod", "9.1", "9.1.4-nginx",
                                orchestrator="auto", db_image="mariadb:lts", ps_domain="localhost:8000",
                                startup_timeout=1, op_timeout=1, allow_pull=False)
        ok &= check("image absen + allow_pull False -> skipped_image", r.get("skipped_image") is True)
        ok &= check("image absen -> orchestrator terpilih 'compose', tak pass, install None",
                    r["orchestrator"] == "compose" and r["pass"] is False and r["install"] is None)
    finally:
        mod.image_present, mod.compose_available = orig_present, orig_compose

    # --- Port-leak (verifier adversarial, ronde 2026-07-17-1024): "container mana milik
    # skrip ini" sempat punya DUA konvensi — compose `psmfl<ver><uid>` vs manual
    # `psm-fl-ps-<uid>` — jadi perintah pembersihan `--filter name=psmfl` TAK cocok dgn
    # jalur manual, justru jalur yang dipakai saat compose absen & yang memegang port host.
    proj = mod._project_name("9.1")
    ok &= check("nama project compose ber-prefix CONTAINER_PREFIX (satu konvensi)",
                proj.startswith(mod.CONTAINER_PREFIX + "-") and "9" in proj)
    ok &= check("nama project compose tetap sah utk docker compose (lowercase/angka/hyphen)",
                re.fullmatch(r"[a-z0-9][a-z0-9_-]*", proj) is not None)
    # Jalur manual menamai container di dalam _bring_up_manual (butuh Docker), jadi yang
    # dijaga di sini: namanya DITURUNKAN dari konstanta yang sama, bukan hardcode terpisah.
    fl_src = MOD_PATH.read_text(encoding="utf-8")
    ok &= check("nama container jalur manual diturunkan dari CONTAINER_PREFIX yang sama",
                all(f'f"{{CONTAINER_PREFIX}}-{{_name_infix()}}{part}-{{uid}}"' in fl_src
                    for part in ("net", "db", "ps")))
    # Perintah cleanup hidup di PROSA (SKILL.md gotcha Lapis 2 + quickstart) sementara
    # mekanismenya hidup di KODE. Gerbang ini DIGANTI SECARA SADAR (arch-9): dulu ia mengunci
    # prosa ke sapuan berbasis NAMA (`--filter name=psm-fl` + `docker rm -f`) dan hanya menuntut
    # sapuan itu lengkap. Tapi perintah itu memilih korban dari NAMA, jadi ia memang membunuh
    # container Lapis 2/4 milik sesi lain yang sedang jalan — caveat prosa "pastikan tak ada run
    # lain" tak bisa menegakkan apa pun. Kontrak baru: prosa WAJIB merutekan ke mode pembersih
    # yang memvonis lewat label, dan sapuan berbasis nama DILARANG muncul lagi di dokumen mana pun.
    skill_root = MOD_PATH.parent.parent
    # Dua arah penulisan, bukan satu: `--filter … | xargs docker rm` DAN
    # `docker rm $(docker ps --filter …)`. Gerbang versi pertama hanya menangkap arah pertama
    # pada SATU baris — reviewer membuktikan bentuk `$(...)` dan yang dipatahkan `\` lolos,
    # jadi larangannya bisa dihindari tanpa mengubah maknanya sedikit pun.
    def _has_sweep(text):
        flat = re.sub(r"\s+", " ", text.replace("\\\n", " "))
        pat = rf"--filter name={re.escape(mod.CONTAINER_PREFIX)}"
        rm = r"docker (?:rm|network rm)"
        return bool(re.search(rf"{pat}.*?{rm}", flat) or re.search(rf"{rm}.*?{pat}", flat))

    # Larangan yang tak bisa menyala = izin diam-diam. Kontrol positif: perintah lama yang
    # PERSIS ter-ship dulu HARUS terdeteksi, begitu pula tiap penulisan-ulang yang setara.
    for _bad in (f"docker ps -aq --filter name={mod.CONTAINER_PREFIX} | xargs -r docker rm -f",
                 f"docker network ls --filter name={mod.CONTAINER_PREFIX} -q | xargs -r docker network rm",
                 f"docker rm -f $(docker ps -aq --filter name={mod.CONTAINER_PREFIX})",
                 f"docker network rm $(docker network ls -q --filter name={mod.CONTAINER_PREFIX})",
                 f"docker ps -aq --filter name={mod.CONTAINER_PREFIX} \\\n  | xargs -r docker rm -f"):
        ok &= check("gerbang sapuan tak vakum: bentuk sapuan terdeteksi terlarang",
                    _has_sweep(_bad))
    ok &= check("gerbang sapuan tak over-fire: prosa pembersih yang berlaku lolos",
                not _has_sweep((skill_root / "SKILL.md").read_text(encoding="utf-8")))
    # Dokumen operator DIKUMPULKAN, bukan didaftar tangan: doc referensi baru yang mengapalkan
    # sapuan itu takkan terjaring oleh tuple tetap. (.memlog.md & .analysis/ dikecualikan sadar —
    # keduanya CATATAN SEJARAH yang memang mengutip perintah lama sebagai bukti.)
    docs = [skill_root / "SKILL.md"] + sorted((skill_root / "references").glob("*.md"))
    ok &= check(f"gerbang prosa punya subjek ({len(docs)} dokumen operator)", len(docs) >= 2)
    for doc in docs:
        rel = doc.relative_to(skill_root)
        dtext = doc.read_text(encoding="utf-8")
        ok &= check(f"{rel} TAK memuat sapuan berbasis nama (perintah yang membunuh run sesi lain)",
                    not _has_sweep(dtext))
    for doc in ("SKILL.md", "references/e2e-quickstart.md"):
        dtext = (skill_root / doc).read_text(encoding="utf-8")
        ok &= check(f"{doc} merutekan cleanup ke mode berbasis label ({mod.CLEANUP_FLAG})",
                    mod.CLEANUP_FLAG in dtext)
        ok &= check(f"{doc} menyebut label pemilik yang benar-benar dipakai skrip",
                    mod.LABEL_OWNER_PID in dtext)
        # Pin prosa->konstanta yang SEMPAT KUHAPUS saat melebur dua gerbang: dokumen masih
        # menyebut `psm-fl` sebagai literal ketikan, jadi rename CONTAINER_PREFIX membuat
        # operator meng-grep nama yang tak ada lagi, dgn seluruh suite tetap hijau.
        ok &= check(f"{doc} menyebut prefix container yang berlaku (pin ke konstanta)",
                    f"`{mod.CONTAINER_PREFIX}`" in dtext)

    # --- Kepemilikan run: label + keputusan pembersihan (arch-9) ---
    labels = mod.owner_labels()
    _core = {mod.LABEL_RUN, mod.LABEL_OWNER_PID, mod.LABEL_OWNER_HOST}
    _ctx = {k for k, v in ((mod.LABEL_OWNER_BOOT, mod.OWNER_BOOT), (mod.LABEL_OWNER_NS, mod.OWNER_NS)) if v}
    ok &= check("owner_labels memakai key konstanta (inti + konteks yang platform ini bisa tulis)",
                set(labels) == _core | _ctx and all(labels.values()))
    ok &= check("owner_labels: pid = proses ini, host = host ini",
                labels[mod.LABEL_OWNER_PID] == str(os.getpid())
                and labels[mod.LABEL_OWNER_HOST] == socket.gethostname())
    # Artefak yang lolos tanpa label TAK bisa dibuktikan mati, jadi pembersih menolak
    # menyentuhnya selamanya: satu situs yang tercecer = kebocoran permanen, bukan bug kecil.
    yml_lab = mod._compose_file_text("mariadb:lts", "img:9.1", "localhost:8000", "/x/mod")
    ok &= check("compose mencap db, ps, DAN network default (3 blok label)",
                yml_lab.count(f'{mod.LABEL_RUN}: "{mod.RUN_ID}"') == 3
                and "networks:\n  default:\n" in yml_lab)
    # Hitungan situs adalah SENSUS, bukan invarian: tambah satu `docker run` berlabel sambil
    # menjatuhkan label dari yang lain menjaga angkanya tetap 3. Yang dijaga: TIAP pemanggilan
    # yang membuat artefak membawa label, berapa pun jumlah situsnya.
    _creators = [m for m in re.finditer(r'\["docker", "(?:run|network", "create)"', fl_src)]
    ok &= check(f"tiap pemanggilan docker yang MEMBUAT artefak membawa label ({len(_creators)} situs)",
                len(_creators) >= 3
                and all("_label_flags(" in fl_src[m.start():m.start() + 400] for m in _creators))
    ok &= check("_label_flags menurunkan --label dari owner_labels (bukan literal terpisah)",
                mod._label_flags() == [x for k, v in labels.items()
                                       for x in ("--label", f"{k}={v}")])

    # Tabel keputusan — invarian keamanan arch-9: HANYA vonis "pemilik pasti sudah mati" yang
    # menghapus. Tiap cabang lain menamai apa yang TAK terbukti, dan wajib menolak. Arah gagalnya
    # sengaja: melewatkan sampah itu murah, menebak "mati" membunuh run yang sedang jalan.
    orig_alive = mod._pid_alive
    try:
        mod._pid_alive = lambda pid: pid == 4242
        base = dict(mod.owner_labels())
        live = {**base, mod.LABEL_OWNER_PID: "4242"}
        dead = {**base, mod.LABEL_RUN: "r2", mod.LABEL_OWNER_PID: "4243"}
        cases = [
            ("run sesi lain masih hidup -> owner-alive", live, (False, "owner-alive")),
            ("pemilik mati -> owner-dead (menghapus)", dead, (True, "owner-dead")),
            ("tanpa label -> no-owner-label", {}, (False, "no-owner-label")),
            ("host lain -> foreign-host", {**dead, mod.LABEL_OWNER_HOST: "host-lain"},
             (False, "foreign-host")),
            ("pid tak terbaca -> bad-owner-pid", {**dead, mod.LABEL_OWNER_PID: "x1"},
             (False, "bad-owner-pid")),
            # "²".isdigit() True tapi int("²") ValueError: penjaga yang salah bikin fungsi
            # pengklasifikasi label rusak justru MATI oleh label rusak.
            ("digit Unicode non-desimal -> bad-owner-pid (bukan crash)",
             {**dead, mod.LABEL_OWNER_PID: "\u00b2"}, (False, "bad-owner-pid")),
            # os.kill(0, 0) menyasar process group PEMANGGIL & selalu sukses -> "0" akan
            # dibaca owner-alive selamanya dengan alasan yang bohong.
            ("pid 0 -> bad-owner-pid (bukan owner-alive palsu)",
             {**dead, mod.LABEL_OWNER_PID: "0"}, (False, "bad-owner-pid")),
        ]
        if mod.OWNER_BOOT:
            cases += [
                # Beda boot: seluruh proses boot itu sudah lenyap, jadi PID-nya MUSTAHIL hidup —
                # dan PID yang sama kini bisa milik proses lain (sumber "owner-alive" abadi).
                ("boot lain -> owner-boot-gone (direklaim, bukan tersangkut selamanya)",
                 {**live, mod.LABEL_OWNER_BOOT: "boot-lama"}, (True, "owner-boot-gone")),
                ("label boot hilang padahal platform menulisnya -> incomplete-owner-labels",
                 {k: v for k, v in dead.items() if k != mod.LABEL_OWNER_BOOT},
                 (False, "incomplete-owner-labels")),
            ]
        if mod.OWNER_NS:
            cases += [
                # Inti temuan reviewer: dua distro WSL2 berbagi hostname + daemon Docker tapi
                # PID namespace-nya terpisah. Tanpa cabang ini, run HIDUP sesi lain terbaca mati.
                ("PID namespace lain -> foreign-pid-ns (run hidup sesi lain TAK dibunuh)",
                 {**dead, mod.LABEL_OWNER_NS: "9999999"}, (False, "foreign-pid-ns")),
                ("label ns hilang padahal platform menulisnya -> incomplete-owner-labels",
                 {k: v for k, v in dead.items() if k != mod.LABEL_OWNER_NS},
                 (False, "incomplete-owner-labels")),
            ]
        for case, lab, want in cases:
            ok &= check(f"cleanup_decision: {case}", mod.cleanup_decision(lab) == want)
        # PID di luar jangkauan C melempar OverflowError — BUKAN OSError, jadi ia dulu menembus
        # sampai memutus sweep di tengah, sesudah sebagian artefak terlanjur dihapus. Diuji ke
        # probe ASLI (yang di dalam blok ini sedang di-monkeypatch), sebab di situ letak penjaganya.
        try:
            ok &= check("pid di luar jangkauan C -> probe tak crash & membaca 'hidup' (aman)",
                        orig_alive(10 ** 25) is True)
        except Exception as e:
            ok &= check(f"pid di luar jangkauan C -> probe tak crash (dapat {type(e).__name__})", False)

        calls = []
        orig_list, orig_rm, orig_docker = mod._list_artifacts, mod._remove_artifact, mod.docker_available
        try:
            mod.docker_available = lambda: True
            inv = {"container": [{"name": "psm-fl-ps-live", "labels": live},
                                 {"name": "psm-fl-ps-dead", "labels": dead},
                                 {"name": "psm-fl-ps-legacy", "labels": {}}],
                   "network": [{"name": "psm-fl-net-dead", "labels": dead}]}
            mod._list_artifacts = lambda kind: (inv[kind], None)
            mod._remove_artifact = lambda kind, name: (calls.append((kind, name)), ("removed", None))[1]
            rep = mod.cleanup_orphans()
            ok &= check("cleanup_orphans menghapus HANYA jejak pemilik mati",
                        calls == [("container", "psm-fl-ps-dead"), ("network", "psm-fl-net-dead")])
            ok &= check("container run hidup DILEWATI (dilaporkan, tak dibunuh)",
                        any(s["name"] == "psm-fl-ps-live" and s["reason"] == "owner-alive"
                            for s in rep["skipped"]))
            # Menyodorkan perintah bunuh untuk run yang SEDANG JALAN adalah persis tindakan yang
            # mode ini ada untuk mencegah — alasan lain boleh, yang ini tidak.
            ok &= check("owner-alive TAK diberi manual_command (jangan tawarkan pembunuhan)",
                        all("manual_command" not in s for s in rep["skipped"]
                            if s["reason"] == "owner-alive"))
            ok &= check("artefak lama tanpa label dilewati + diberi perintah manual per-nama",
                        any(s["name"] == "psm-fl-ps-legacy"
                            and s.get("manual_command") == "docker rm -f -v psm-fl-ps-legacy"
                            for s in rep["skipped"]))
            ok &= check("container dibongkar SEBELUM network (network tak lepas selagi dipakai)",
                        [k for k, _ in calls] == ["container", "network"])
            ok &= check("sweep bersih -> status ran", rep["status"] == "ran")

            # Balapan normal: pemilik membongkar sendiri antara listing & penghapusan. Itu bukan
            # kegagalan — kalau mendarat di `errors`, run yang sehat tampak rusak.
            mod._remove_artifact = lambda kind, name: ("already-gone", None)
            rep_gone = mod.cleanup_orphans()
            ok &= check("artefak lenyap saat balapan -> skipped 'already-gone', bukan error",
                        rep_gone["errors"] == [] and rep_gone["removed"] == []
                        and any(s["reason"] == "already-gone" for s in rep_gone["skipped"]))

            # Gagal nyata TETAP exit 0 (kontrak yang disetujui), tapi status harus membedakan
            # "bersih" dari "ada yang tak tergarap" — kalau tidak, wrapper membaca sukses.
            mod._remove_artifact = lambda kind, name: ("error", "daemon menolak")
            rep_err = mod.cleanup_orphans()
            ok &= check("penghapusan gagal -> status 'partial' (bukan 'ran' yang menyesatkan)",
                        rep_err["status"] == "partial" and bool(rep_err["errors"]))

            # Satu record aneh tak boleh membatalkan sisa sweep: tanpa penjaga, artefak yang
            # sudah dihapus tak pernah dilaporkan dan network tak pernah diproses sama sekali.
            orig_dec = mod.cleanup_decision
            try:
                def _boom(labels):
                    if labels.get(mod.LABEL_RUN) == "r2":
                        raise RuntimeError("label mustahil")
                    return orig_dec(labels)
                mod.cleanup_decision = _boom
                mod._remove_artifact = lambda kind, name: ("removed", None)
                rep_boom = mod.cleanup_orphans()
                ok &= check("record yang meledak -> dicatat 'undecidable', sweep TETAP lanjut",
                            any(e.get("reason") == "undecidable" for e in rep_boom["errors"])
                            and len(rep_boom["skipped"]) + len(rep_boom["errors"]) == 4)
            finally:
                mod.cleanup_decision = orig_dec

            mod.docker_available = lambda: False
            rep2 = mod.cleanup_orphans()
            ok &= check("docker absen -> status skipped + alasan jujur, tak menyentuh apa pun",
                        rep2["status"] == "skipped" and bool(rep2.get("reason"))
                        and rep2["removed"] == [])
        finally:
            mod._list_artifacts, mod._remove_artifact, mod.docker_available = \
                orig_list, orig_rm, orig_docker
    finally:
        mod._pid_alive = orig_alive

    # Inventaris diuji lewat PERILAKU perintah yang benar-benar dibangun, bukan sensus teks:
    # cek teks tak bisa membedakan kode dari komentar yang menjelaskannya, dan tetap hijau
    # saat perintahnya sendiri berubah.
    _cap = {}

    class _FakeRun:
        returncode = 0
        stderr = ""
        # 3 baris: milik kita, milik pihak ketiga yang namanya cuma MEMUAT prefix, dan tanpa label
        stdout = ("psm-fl-91-abc-ps-1\trun1\t123\thostx\tboot1\tns1\n"
                  "my-psm-fl-notes\t\t\t\t\t\n"
                  "psm-fl-lama\t\t\t\t\t\n")

    _orig_run = mod.subprocess.run
    try:
        def _fake(cmd, **kw):
            _cap["cmd"] = cmd
            return _FakeRun()
        mod.subprocess.run = _fake
        items, lerr = mod._list_artifacts("container")
        fmt = _cap["cmd"][_cap["cmd"].index("--format") + 1]
        # Label diambil per-key; mem-parse {{.Labels}} yang dipisah koma membuat nilai ber-koma
        # (warisan image) memecah diri jadi pasangan palsu — dan pasangan `psm.*` palsu berarti
        # kepemilikan bisa dikarang, lalu artefak milik run HIDUP terhapus.
        ok &= check("perintah listing meminta tiap label per-key, bukan {{.Labels}} gabungan",
                    all(f'.Label "{k}"' in fmt for k in mod.OWNER_LABEL_KEYS)
                    and "{{.Labels}}" not in fmt)
        # `--filter name=` docker adalah pencocokan SUBSTRING: container pihak ketiga bernama
        # `my-psm-fl-notes` ikut terjaring. Ia takkan dihapus (tak berlabel), tapi tanpa saringan
        # ini laporan menganjurkan operator menghapus milik orang lain.
        names = [i["name"] for i in items]
        ok &= check("artefak yang namanya cuma MEMUAT prefix dibuang dari inventaris",
                    lerr is None and names == ["psm-fl-91-abc-ps-1", "psm-fl-lama"])
        ok &= check("label ter-zip ke key yang benar (nilai kosong tak jadi label palsu)",
                    items[0]["labels"][mod.LABEL_RUN] == "run1"
                    and items[0]["labels"][mod.LABEL_OWNER_HOST] == "hostx"
                    and items[1]["labels"] == {})
    finally:
        mod.subprocess.run = _orig_run

    # _remove_artifact diuji LANGSUNG: test cabang 'already-gone' di atas me-monkeypatch fungsi
    # ini, jadi deteksi "no such" di dalamnya tak pernah ikut terjalankan di sana (kubuktikan:
    # mencabut deteksinya lolos senyap) — kelas "jalur tanpa cakupan".
    class _RmRun:
        def __init__(self, rc, err=""):
            self.returncode, self.stderr, self.stdout = rc, err, ""

    _orig_run2 = mod.subprocess.run
    try:
        mod.subprocess.run = lambda cmd, **kw: _RmRun(0)
        ok &= check("_remove_artifact sukses -> ('removed', None)",
                    mod._remove_artifact("container", "x") == ("removed", None))
        # Balapan normal: pemilik membongkar sendiri antara listing & penghapusan. Kalau ini
        # dibaca 'error', run yang SEHAT tampak rusak & status jatuh ke partial tanpa sebab.
        mod.subprocess.run = lambda cmd, **kw: _RmRun(1, "Error: No such container: x")
        ok &= check("_remove_artifact 'No such container' -> already-gone, bukan error",
                    mod._remove_artifact("container", "x") == ("already-gone", None))
        mod.subprocess.run = lambda cmd, **kw: _RmRun(1, "permission denied")
        st, err = mod._remove_artifact("container", "x")
        ok &= check("_remove_artifact gagal nyata -> ('error', pesan)",
                    st == "error" and "permission denied" in (err or ""))
    finally:
        mod.subprocess.run = _orig_run2

    # Container DB membawa volume anonim; tanpa -v tiap orphan meninggalkan volume ratusan MB
    # yang tak berlabel & tak bisa direklaim pembersih ini lagi (compose down -v mereklaimnya).
    ok &= check("penghapusan container memakai -v (volume anonim ikut direklaim)",
                mod._rm_command("container", "x") == ["docker", "rm", "-f", "-v", "x"])
    # Mode ini eksklusif: digabung module_path validasi diam-diam tak jalan (exit 0), digabung
    # -o laporan pembersih MENIMPA file bukti lapis lalu agregat mengarang sebab "Docker absen".
    ok &= check("--cleanup-orphans menolak module_path & -o (tak menimpa bukti lapis)",
                "if args.module_path or args.output:" in fl_src)
    # Diteruskan lewat passthrough ps-run-layer, TIAP anak menjalankan pembersihan destruktif
    # alih-alih memvalidasi lalu keluar 0; operator cuma diberi tahu "versi tak berbukti".
    _rl = (MOD_PATH.parent / "ps-run-layer.py").read_text(encoding="utf-8")
    ok &= check("ps-run-layer menolak --cleanup-orphans di passthrough (flag destruktif)",
                f'"{mod.CLEANUP_FLAG}"' in _rl.split("RESERVED_PASSTHROUGH = ", 1)[1].split(")", 1)[0])

    # customization-4: salinan KEEMPAT tag map hidup di PROSA e2e-quickstart (perintah
    # `docker pull` operator + baris "Verified vs flashlight"). Tiga salinan lain dijaga;
    # yang keempat tidak -> tag stale = image yang ditarik BUKAN yang diuji Lapis 2/4. Gerbang
    # doc-vs-konstanta yang sama, kini diterapkan ke NILAI tag: tiap tag kanonik WAJIB muncul,
    # dan tak boleh ada tag <ver>-nginx / 1.7.x.y di luar himpunan yang tercecer (drift ter-ship
    # sekali: 9.0=nightly & 8.1 usang, ditemukan user bukan CI).
    qs_text = (skill_root / "references" / "e2e-quickstart.md").read_text(encoding="utf-8")
    canonical_tags = set(mod.DEFAULT_TAG_MAP.values())
    for tag in canonical_tags:
        ok &= check(f"tag kanonik {tag} muncul di e2e-quickstart (docker pull operator tak stale)",
                    tag in qs_text)
    # PENARIKAN: tiap tag di loop `docker pull` (for t in <tags>; do) WAJIB kanonik — ini yang
    # menentukan image mana ditarik operator. Regex `-nginx` lama meloloskan `nightly`/`-fpm`/
    # `-apache` (verifier ronde-6; `nightly` justru contoh drift historis 9.0=nightly). Parse
    # daftar langsung menangkap SEMBARANG token stale, bukan cuma pola -nginx.
    pull_tags = [t for lst in re.findall(r"for t in (.+?);\s*do", qs_text) for t in lst.split()]
    ok &= check(f"loop docker pull quickstart tak kosong (guard punya subjek): {pull_tags}",
                pull_tags != [])
    stray_pull = [t for t in pull_tags if t not in canonical_tags]
    ok &= check(f"tiap tag di loop docker pull kanonik ({stray_pull or 'bersih'} — nightly/-fpm/-apache tertangkap)",
                stray_pull == [])
    # Literal prestashop-flashlight:<tag> (bukan variabel $t) juga wajib kanonik.
    stray_ref = [t for t in re.findall(r"prestashop-flashlight:([A-Za-z0-9._-]+)", qs_text)
                 if t not in canonical_tags]
    ok &= check(f"tiap image ref prestashop-flashlight:<tag> kanonik ({stray_ref or 'bersih'})",
                stray_ref == [])

    # --- customization-2 (analyze 2026-07-17-1024): default kanonik punya DUA salinan —
    # PSM_DEFAULTS di resolver dan konstanta di skrip lapis — dan SKILL.md merestui salinan
    # skrip sbg jalur sah ("resolver absen? lanjut dengan default kanonik skrip"). Jadi
    # keduanya WAJIB identik, tapi tak ada test yang membandingkannya: drift ini pernah
    # ter-ship (tag 9.0=nightly & 8.1=8.1 usang) dan ditemukan user, bukan CI.
    resolver_path = (Path(__file__).resolve().parents[3]
                     / "bmod-psm" / "scripts" / "resolve-psm-config.py")
    if not resolver_path.is_file():
        ok &= check(f"resolver ditemukan utk cek drift ({resolver_path})", False)
    else:
        # Konstanta dibaca lewat ast, bukan impor: ps-e2e-run memikul
        # playwright. Yang diperiksa cuma literal, jadi jangan seret runtime-nya.
        D = _literal_const(resolver_path, "PSM_DEFAULTS")
        e2e_browsers = _literal_const(
            Path(__file__).resolve().parent.parent / "ps-e2e-run.py", "DEFAULT_BROWSERS")

        # ENUMERASI, bukan daftar hardcode (customization-1): tiap key psm_flashlight_* di
        # PSM_DEFAULTS WAJIB punya konstanta DEFAULT_<SUFFIX> padanan di ps-flashlight-run &
        # nilainya cocok. Dulu per-key hardcode -> psm_flashlight_orchestrator (dan key ke-N
        # mana pun) lahir tanpa penjaga: nilainya literal telanjang default="auto" yang bisa
        # mendrift dari resolver diam-diam. tag_map bentuknya dict vs string, jadi dicek via
        # parse_tag_map; sisanya str()== (startup_timeout int vs "180", dll).
        for k in [k for k in D if k.startswith("psm_flashlight_")]:
            cname = "DEFAULT_" + k[len("psm_flashlight_"):].upper()
            has = hasattr(mod, cname)
            ok &= check(f"drift: {k} punya konstanta {cname} di skrip (key baru tak boleh tak berpenjaga)", has)
            if not has:
                continue
            cval = getattr(mod, cname)
            match = (mod.parse_tag_map("") == mod.parse_tag_map(D[k])
                     if k == "psm_flashlight_tag_map" else str(cval) == str(D[k]))
            ok &= check(f"drift: {cname} == {k} ({cval!r} vs {D[k]!r})", match)
        ok &= check("drift: DEFAULT_BROWSERS ps-e2e-run == psm_e2e_browsers",
                    e2e_browsers == D["psm_e2e_browsers"])
        # Default normalizer sel terkonfigurasi (cell-contract > Configured cells): dipakai
        # saat --config absen / key null — wajib sama dgn default resolver, kalau tidak
        # himpunan sel WAJIB untuk `ready` berbeda tergantung ada-tidaknya resolver.
        ok &= check("drift: DEFAULT_TARGET_VERSIONS == psm_target_versions",
                    mod.DEFAULT_TARGET_VERSIONS == D["psm_target_versions"])
        ok &= check("drift: DEFAULT_E2E_BROWSERS == psm_e2e_browsers",
                    mod.DEFAULT_E2E_BROWSERS == D["psm_e2e_browsers"])
        # Cap slot E2E sedaemon (cell-contract.md > Config keys > psm_e2e_slots): default
        # ps-run-layer dipakai saat psm_e2e_slots kosong/absen — wajib sama dgn resolver.
        slots_default = _literal_const(
            Path(__file__).resolve().parent.parent / "ps-run-layer.py", "DEFAULT_E2E_SLOTS")
        ok &= check("drift: DEFAULT_E2E_SLOTS ps-run-layer == psm_e2e_slots",
                    "psm_e2e_slots" in D and str(slots_default) == str(D["psm_e2e_slots"]))
        # TTL idle keeper warm (cell-contract.md > Config keys > psm_e2e_warm_ttl, CAP-5).
        warm_ttl_default = _literal_const(
            Path(__file__).resolve().parent.parent / "ps-run-layer.py", "DEFAULT_E2E_WARM_TTL")
        ok &= check("drift: DEFAULT_E2E_WARM_TTL ps-run-layer == psm_e2e_warm_ttl",
                    "psm_e2e_warm_ttl" in D and str(warm_ttl_default) == str(D["psm_e2e_warm_ttl"]))
        # Mode browser Lapis 4 (cell-contract.md > Runner > Browser mode): default ps-run-layer
        # dipakai saat psm_e2e_browser_mode kosong/absen — wajib sama dgn resolver.
        mode_default = _literal_const(
            Path(__file__).resolve().parent.parent / "ps-run-layer.py", "DEFAULT_E2E_BROWSER_MODE")
        ok &= check("drift: DEFAULT_E2E_BROWSER_MODE ps-run-layer == psm_e2e_browser_mode",
                    "psm_e2e_browser_mode" in D and mode_default == D["psm_e2e_browser_mode"])
        # customization-2: psm_reports_dir dulu required=True tanpa default kanonik skrip,
        # jadi janji SKILL "resolver absen -> default skrip" tak bisa ditepati. Default skrip
        # bentuk TANPA token; resolver ber-token {project-root}/... -> bandingkan sesudah strip.
        reports_default = _literal_const(
            Path(__file__).resolve().parent.parent / "ps-plan-layers.py", "DEFAULT_REPORTS_DIR")
        ok &= check("drift: DEFAULT_REPORTS_DIR ps-plan-layers == psm_reports_dir (tanpa {project-root}/)",
                    reports_default == D["psm_reports_dir"].replace("{project-root}/", ""))
        # --versions default: satu sumber kebenaran, tiga salinan literal di argparse.
        scripts_dir = Path(__file__).resolve().parent.parent
        drifted = [name for name in ("ps-flashlight-run.py", "ps-e2e-run.py",
                                     "ps-static-scan.py")
                   if _argparse_default(scripts_dir / name, "--versions")
                   != D["psm_target_versions"]]
        ok &= check(f"drift: --versions default tiap skrip == psm_target_versions ({drifted or 'selaras'})",
                    drifted == [])
        # ps-plan-layers (CAP-1): --versions/--browsers ber-default None supaya nilai eksplisit
        # yang sama dgn default skrip tetap cakupan run (menang atas --config); fallback-nya
        # DEFAULT_TARGET_VERSIONS / DEFAULT_E2E_BROWSERS yang sudah dikunci di atas.
        ok &= check("ps-plan-layers: --versions & --browsers default None (fallback konstanta fl)",
                    _argparse_default(scripts_dir / "ps-plan-layers.py", "--versions") is None
                    and _argparse_default(scripts_dir / "ps-plan-layers.py", "--browsers") is None)

    # --config: terjemahan key resolved -> flag punya satu jawaban benar, dan alur per-versi
    # memanggil skrip lapis O(lapis x versi) kali. Tiap pengulangan tangan satu kesempatan
    # menjatuhkan --tag-map, yang membuat plan salah menilai provenance.
    import argparse as _ap
    with tempfile.TemporaryDirectory() as td:
        cfgp = Path(td) / "resolved.json"

        def _parser():
            a = _ap.ArgumentParser()
            a.add_argument("--versions", default="1.7.8,8.1,9.1")
            a.add_argument("--tag-map", default="")
            a.add_argument("--db-image", default=mod.DEFAULT_DB_IMAGE)
            a.add_argument("--startup-timeout", type=int, default=mod.DEFAULT_STARTUP_TIMEOUT)
            return a

        cfgp.write_text(json.dumps({
            "psm_target_versions": "9.1",
            "psm_flashlight_tag_map": "9.1=9.1.4-nginx",
            "psm_flashlight_db_image": "mariadb:11",
            "psm_flashlight_startup_timeout": "240",
            "psm_tak_dikenal": "diabaikan",
        }), encoding="utf-8")

        a = _parser(); args = a.parse_args([])
        mod.apply_config_file(args, a, str(cfgp))
        ok &= check("--config mengisi argumen yang tak diberikan eksplisit",
                    args.versions == "9.1" and args.tag_map == "9.1=9.1.4-nginx"
                    and args.db_image == "mariadb:11")
        ok &= check("--config mengecor tipe int (timeout dari string config)",
                    args.startup_timeout == 240 and isinstance(args.startup_timeout, int))

        a2 = _parser(); args2 = a2.parse_args(["--versions", "8.1", "--db-image", "mysql:8"])
        mod.apply_config_file(args2, a2, str(cfgp))
        ok &= check("flag eksplisit MENANG atas --config (tak pernah menimpa niat pemanggil)",
                    args2.versions == "8.1" and args2.db_image == "mysql:8")
        ok &= check("argumen lain tetap diisi walau sebagian eksplisit",
                    args2.tag_map == "9.1=9.1.4-nginx")

        a3 = _parser(); args3 = a3.parse_args([])
        cfgp.write_text(json.dumps({"psm_flashlight_startup_timeout": "bukan-angka"}),
                        encoding="utf-8")
        rc = None
        try:
            mod.apply_config_file(args3, a3, str(cfgp))
        except SystemExit as e:
            rc = e.code
        ok &= check("nilai int tak valid -> exit 2 berpesan, bukan crash diam-diam", rc == 2)

        rc = None
        try:
            mod.apply_config_file(_parser().parse_args([]), _parser(),
                                  str(Path(td) / "tak-ada.json"))
        except SystemExit as e:
            rc = e.code
        ok &= check("--config absen -> exit 2, bukan diam-diam pakai default", rc == 2)

    ok &= test_progress_log()
    ok &= test_job_id()
    ok &= test_configured_cells()
    ok &= test_timing_sink()
    ok &= test_cap3_plumbing()
    ok &= test_cap5_warm()
    ok &= test_registry_hygiene()
    ok &= test_compose_dir_and_sigterm()
    ok &= test_script_token()
    ok &= test_combined_with_scenarios()
    ok &= test_container_limits()

    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


def _raises_cfg(fn, *a):
    try:
        fn(*a)
    except mod.CellConfigError:
        return True
    return False


def test_configured_cells():
    """Normalizer sel terkonfigurasi: satu pemilik (plan/runner/agregat), input error = exit 2."""
    ok = True
    ok &= check("SUPPORTED_ENGINES pindah ke ps-flashlight-run",
                mod.SUPPORTED_ENGINES == ("chromium", "firefox", "webkit"))
    e2e_src = (MOD_PATH.parent / "ps-e2e-run.py").read_text(encoding="utf-8")
    ok &= check("ps-e2e-run memakai SUPPORTED_ENGINES pemiliknya (alias, bukan salinan)",
                "SUPPORTED_ENGINES = fl.SUPPORTED_ENGINES" in e2e_src)

    # urutan versi NUMERIK, bukan leksikal; duplikat persis dibuang
    ok &= check("versi diurut numerik ('10.0' sesudah '9.1')",
                mod.normalize_versions("10.0,9.1,1.7.8,8.1") == ["1.7.8", "8.1", "9.1", "10.0"])
    ok &= check("version_key: 10.0 > 9.1 & 1.7.10 > 1.7.8",
                mod.version_key("10.0") > mod.version_key("9.1")
                and mod.version_key("1.7.10") > mod.version_key("1.7.8"))
    ok &= check("duplikat persis dibuang", mod.normalize_versions("9.1,9.1, 8.1") == ["8.1", "9.1"])
    with tempfile.TemporaryDirectory() as rd:
        def _req(cfg, rep):
            try:
                mod.require_config(cfg, rep)
                return None
            except mod.CellConfigError as e:
                return str(e)
        ok &= check("require_config: tanpa psm-config.json di reports -> default sah",
                    _req(None, rd) is None and _req(None, None) is None)
        Path(rd, mod.CONFIG_BASENAME).write_text("{}", encoding="utf-8")
        msg = _req(None, rd)
        ok &= check("require_config: psm-config.json ada tapi --config absen -> error menyebut path",
                    msg is not None and str(Path(rd, mod.CONFIG_BASENAME)) in msg)
        ok &= check("require_config: --config diberikan -> sah",
                    _req(str(Path(rd, mod.CONFIG_BASENAME)), rd) is None)
    try:
        mod.normalize_versions("\u0669.\u0661")  # digit Arab-Indic: \d menerimanya, regex ASCII tidak
        ok &= check("versi berdigit non-ASCII -> error input", False)
    except mod.CellConfigError:
        ok &= check("versi berdigit non-ASCII -> error input", True)
    ok &= check("list string diterima & di-strip",
                mod.normalize_versions([" 9.1", "8.1 "]) == ["8.1", "9.1"])
    ok &= check("None -> default skrip",
                mod.normalize_versions(None) == mod.DEFAULT_TARGET_VERSIONS.split(",")
                and mod.normalize_engines(None) == mod.DEFAULT_E2E_BROWSERS.split(","))
    ok &= check("browser di-lowercase & dedup, urutan tertulis dipertahankan",
                mod.normalize_engines("Firefox, CHROMIUM,firefox") == ["firefox", "chromium"])
    ok &= check("webkit engine sah", mod.normalize_engines(["webkit"]) == ["webkit"])

    # Bad config (I/O matrix): webkitx, 9.1+9.1.0, list kosong, non-dotted -> exit 2
    ok &= check("bad config: engine 'webkitx' -> input error",
                _raises_cfg(mod.normalize_engines, "chromium,webkitx"))
    ok &= check("bad config: 9.1 + 9.1.0 setara numerik -> input error",
                _raises_cfg(mod.normalize_versions, "9.1,9.1.0"))
    ok &= check("bad config: list versi kosong -> input error", _raises_cfg(mod.normalize_versions, []))
    ok &= check("bad config: list browser kosong -> input error", _raises_cfg(mod.normalize_engines, []))
    ok &= check("bad config: string kosong / koma saja -> input error",
                _raises_cfg(mod.normalize_versions, " , "))
    ok &= check("bad config: versi bukan digit bertitik -> input error",
                _raises_cfg(mod.normalize_versions, "9.x")
                and _raises_cfg(mod.normalize_versions, "v9.1")
                and _raises_cfg(mod.normalize_versions, "9."))
    ok &= check("bad config: item non-string / tipe lain -> input error",
                _raises_cfg(mod.normalize_versions, [9.1])
                and _raises_cfg(mod.normalize_engines, 3))

    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "psm-config.json"
        ok &= check("tanpa config -> default 3x2",
                    mod.configured_cells(None) == (["1.7.8", "8.1", "9.1"], ["chromium", "firefox"]))
        cfg.write_text(json.dumps({"psm_target_versions": "9.1,8.1",
                                   "psm_e2e_browsers": None}), encoding="utf-8")
        ok &= check("config: key null -> default skrip; versi diurut",
                    mod.configured_cells(str(cfg)) == (["8.1", "9.1"], ["chromium", "firefox"]))
        cfg.write_text(json.dumps({"psm_e2e_browsers": ["firefox"]}), encoding="utf-8")
        ok &= check("config: key absen -> default; list browser diterima",
                    mod.configured_cells(str(cfg)) == (["1.7.8", "8.1", "9.1"], ["firefox"]))
        for name, body in (("webkitx", {"psm_e2e_browsers": "chromium,webkitx"}),
                           ("9.1+9.1.0", {"psm_target_versions": "9.1,9.1.0"}),
                           ("list kosong", {"psm_target_versions": []}),
                           ("non-dotted", {"psm_target_versions": "nine"})):
            cfg.write_text(json.dumps(body), encoding="utf-8")
            ok &= check(f"configured_cells: bad config {name} -> CellConfigError",
                        _raises_cfg(mod.configured_cells, str(cfg)))
        cfg.write_text("[1, 2]", encoding="utf-8")
        ok &= check("configured_cells: config bukan objek JSON -> CellConfigError",
                    _raises_cfg(mod.configured_cells, str(cfg)))
        cfg.write_text("{rusak", encoding="utf-8")
        ok &= check("configured_cells: config rusak -> CellConfigError",
                    _raises_cfg(mod.configured_cells, str(cfg)))
        ok &= check("configured_cells: config tak terbaca -> CellConfigError",
                    _raises_cfg(mod.configured_cells, str(Path(td) / "tak-ada.json")))
    ok &= test_canary()
    return ok


def test_canary():
    """psm_e2e_canary: SATU normalizer (spec CAP-1 > Design Notes > Canary), error menyebut key."""
    ok = True
    tv, br = ["1.7.8", "8.1", "9.1"], ["chromium", "firefox"]
    nc = mod.normalize_canary
    ok &= check("canary absen/null/kosong/spasi -> versi terbaru x chromium",
                all(nc(v, tv, br) == "9.1:chromium" for v in (None, "", "   ")))
    ok &= check("canary default: versi terbaru NUMERIK ('10.0' sesudah '9.1')",
                nc(None, ["9.1", "10.0"], br) == "10.0:chromium")
    ok &= check("canary default tanpa chromium -> browser terkonfigurasi pertama",
                nc("", tv, ["firefox", "webkit"]) == "9.1:firefox")
    ok &= check("canary ' 9.1 : Chromium ' -> 9.1:chromium (strip + huruf kecil)",
                nc(" 9.1 : Chromium ", tv, br) == "9.1:chromium")
    ok &= check("canary non-default 8.1:firefox sah", nc("8.1:firefox", tv, br) == "8.1:firefox")
    for val in ("9.1", "9.1:chromium:x", ":chromium", "9.1:", "7.0:chromium", "9.1:webkit",
                "9.1.0:chromium", 9.1, 0, False, ["9.1:chromium"], {"v": "9.1"}):
        try:
            nc(val, tv, br)
            ok &= check(f"canary {val!r} -> CellConfigError", False)
        except mod.CellConfigError as e:
            ok &= check(f"canary {val!r} -> CellConfigError menyebut psm_e2e_canary",
                        "psm_e2e_canary" in str(e))
    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "c.json"
        ok &= check("configured_canary tanpa config -> 9.1:chromium",
                    mod.configured_canary(None) == "9.1:chromium")
        cfg.write_text(json.dumps({"psm_target_versions": "8.1,9.1", "psm_e2e_browsers": "firefox",
                                   "psm_e2e_canary": " 8.1:FIREFOX"}), encoding="utf-8")
        ok &= check("configured_canary membaca config & menormalisasi",
                    mod.configured_canary(str(cfg)) == "8.1:firefox")
        cfg.write_text(json.dumps({"psm_e2e_canary": "9.1:webkit", "psm_e2e_enabled": "false"}),
                       encoding="utf-8")
        ok &= check("configured_canary di luar himpunan -> error walau psm_e2e_enabled false",
                    _raises_cfg(mod.configured_canary, str(cfg)))
    src = MOD_PATH.read_text(encoding="utf-8")
    ok &= check("configured_cells tak lagi menyebut 'canary diabaikan'",
                "diabaikan slice ini" not in src)
    return ok


def test_timing_sink():
    """CAP-6: sink durasi fase — nonaktif default, mencatat {seconds, outcome} tiap fase
    (gagal juga), akhiran #n utk pengulangan, browser:<engine> ke phase_durations."""
    import subprocess
    ok = True
    saved = dict(mod._PROGRESS)
    try:
        with tempfile.TemporaryDirectory() as td:
            ok &= check("timing: sink nonaktif secara default", mod._TIMING["sink"] is None)
            with mod.phase("pull", 5):
                pass
            ok &= check("timing: fase tanpa sink aktif tak mencatat apa pun (Lapis 2/5 tak berubah)",
                        mod._TIMING["sink"] is None and mod.timing_deactivate() is None)

            log = Path(td) / "t.progress.log"
            mod.progress_init(str(log))
            mod.progress_version("9.1")
            sink = mod.timing_activate()
            with mod.phase("pull", 5):
                pass
            with mod.phase("pull", 5):  # image DB
                pass
            with mod.phase("wait-healthy", 5) as ph:
                ph.status = "healthy"
            try:
                with mod.phase("wait-healthy", 5):
                    raise subprocess.TimeoutExpired(["docker"], 5)
            except subprocess.TimeoutExpired:
                pass
            try:
                with mod.phase("install", 5):
                    raise RuntimeError("x")
            except RuntimeError:
                pass
            with mod.phase("browser:chromium", None, "3 skenario"):
                pass
            with mod.phase("browser:chromium", None):
                pass
            with mod.phase("browser:firefox", None):
                pass
            got = mod.timing_deactivate()
            ok &= check("timing: deactivate mengembalikan sink yang sama & menonaktifkan",
                        got is sink and mod._TIMING["sink"] is None)
            d = got.as_dict()
            bp, pd = d["boot_phases"], d["phase_durations"]
            ok &= check("timing: fase berulang dapat akhiran #n (pull, pull#2, wait-healthy#2)",
                        set(bp) == {"pull", "pull#2", "wait-healthy", "wait-healthy#2", "install"})
            ok &= check("timing: entri {seconds, outcome}, seconds float 3 desimal",
                        all(set(e) == {"seconds", "outcome"} and isinstance(e["seconds"], float)
                            and round(e["seconds"], 3) == e["seconds"] for e in bp.values()))
            ok &= check("timing: outcome = status END (ok / status kustom / timeout / error)",
                        bp["pull"]["outcome"] == "ok" and bp["wait-healthy"]["outcome"] == "healthy"
                        and bp["wait-healthy#2"]["outcome"] == "timeout"
                        and bp["install"]["outcome"] == "error(RuntimeError)")
            ok &= check("timing: browser:<engine> ke phase_durations engine itu, bukan boot_phases",
                        set(pd) == {"chromium", "firefox"}
                        and set(pd["chromium"]) == {"browser:chromium", "browser:chromium#2"}
                        and set(pd["firefox"]) == {"browser:firefox"}
                        and not any(k.startswith("browser:") for k in bp))
            lines = log.read_text(encoding="utf-8").splitlines()
            ok &= check("timing: baris END log kemajuan tak berubah formatnya",
                        any(re.search(r" END pull ok \d+s$", ln) for ln in lines)
                        and any(re.search(r" END wait-healthy timeout \d+s$", ln) for ln in lines))

            sink2 = mod.timing_activate()
            with mod.phase("pull", 5):
                pass
            ok &= check("timing: sink baru per boot — hitungan #n mulai lagi",
                        set(mod.timing_deactivate().boot_phases) == {"pull"} and sink2 is not sink)

            # CAP-7: fase sel lockstep/konfirmasi ikut ke phase_durations engine-nya; events
            # = (nama, detik, outcome) TANPA akhiran, urut catat (dikirim worker ke proses versi).
            sink3 = mod.timing_activate()
            for name in ("lock-wait:firefox", "browser:firefox", "barrier-wait:firefox",
                         "lock-wait:firefox", "snapshot-db", "rerun-seq:firefox", "reset-db",
                         "browser:firefox"):
                with mod.phase(name, None):
                    pass
            got3 = mod.timing_deactivate()
            ok &= check("timing CAP-7: lock-wait:/barrier-wait:/rerun-seq: ke phase_durations "
                        "engine (#n per nama), bukan boot_phases",
                        set(got3.phase_durations["firefox"]) == {
                            "lock-wait:firefox", "lock-wait:firefox#2", "browser:firefox",
                            "browser:firefox#2", "barrier-wait:firefox", "rerun-seq:firefox"}
                        and set(got3.boot_phases) == {"snapshot-db", "reset-db"})
            ok &= check("timing CAP-7: events tanpa akhiran, urut catat, (nama, detik, outcome)",
                        [e[0] for e in got3.events] == ["lock-wait:firefox", "browser:firefox",
                                                         "barrier-wait:firefox", "lock-wait:firefox",
                                                         "snapshot-db", "rerun-seq:firefox",
                                                         "reset-db", "browser:firefox"]
                        and all(len(e) == 3 and isinstance(e[1], float) and e[2] == "ok"
                                for e in got3.events))
            ok &= check("timing CAP-7: CELL_PHASE_PREFIX tetap 'browser:' (ps-plan-layers _driven), "
                        "CELL_PHASE_PREFIXES memuatnya",
                        mod.CELL_PHASE_PREFIX == "browser:"
                        and mod.CELL_PHASE_PREFIXES == ("browser:", "lock-wait:", "barrier-wait:",
                                                         "rerun-seq:"))
            sink4 = mod.timing_activate()
            for name, secs, outcome in got3.events:
                sink4.record(name, secs, outcome)
            ok &= check("timing CAP-7: catat ulang events ke sink lain = partisi & akhiran yang sama",
                        mod.timing_deactivate().as_dict() == got3.as_dict())

            # progress_attach: sambung ke log yang SUDAH ada tanpa mengosongkannya (worker engine)
            log2 = Path(td) / "w.progress.log"
            log2.write_text("baris proses versi\n", encoding="utf-8")
            mod.progress_attach(str(log2), "8.1", 7)
            with mod.phase("browser:chromium", None):
                pass
            l2 = log2.read_text(encoding="utf-8").splitlines()
            ok &= check("progress_attach: tanpa truncate, versi & slow_after diset, baris ditulis",
                        l2[0] == "baris proses versi" and " v=8.1 " in l2[-1]
                        and " END browser:chromium " in l2[-1]
                        and mod._PROGRESS["slow_after"] == 7)
            mod.progress_attach(None, "8.1")
            ok &= check("progress_attach(None) = log nonaktif", mod._PROGRESS["path"] is None)
    finally:
        mod._TIMING["sink"] = None
        mod._PROGRESS.clear()
        mod._PROGRESS.update(saved)
    return ok


def test_progress_log():
    """Log kemajuan: fase menulis START/ALIVE/SLOW/END, DONE selalu ada, perintah docker
    yang menggantung berbatas waktu — tanpa Docker nyata (subprocess di-monkeypatch)."""
    import subprocess
    import time as _t
    ok = True
    saved = (mod.PROGRESS_HEARTBEAT, mod.PROGRESS_SLOW_AFTER, dict(mod._PROGRESS), mod.subprocess.run)

    def lines(path):
        return Path(path).read_text(encoding="utf-8").splitlines()

    try:
        with tempfile.TemporaryDirectory() as td:
            # nonaktif = no-op: tanpa path tak ada file & tak ada thread denyut
            mod.progress_init(None)
            with mod.phase("x", 5) as ph:
                pass
            ok &= check("progress: tanpa --progress-file -> no-op", ph._thread is None)

            log = Path(td) / "sub" / "a.progress.log"
            log.parent.mkdir()
            log.write_text("sisa run lama\n", encoding="utf-8")
            mod.PROGRESS_HEARTBEAT = 0.05
            mod.progress_init(str(log), slow_after=0.15)
            ok &= check("progress: file dikosongkan saat init (bukan sisa run lama)",
                        lines(log) == [])
            mod.progress_version("9.1")
            with mod.phase("install+phpstan", 600, "detil"):
                _t.sleep(0.4)
            ls = lines(log)
            toks = [ln.split()[5] for ln in ls]
            ok &= check("progress: START dulu, END terakhir",
                        toks[0] == "START" and toks[-1] == "END")
            ok &= check("progress: denyut ALIVE lalu SLOW setelah ambang",
                        "ALIVE" in toks and "SLOW" in toks
                        and toks.index("ALIVE") < toks.index("SLOW"))
            # Ambang per fase (browser E2E sebanding skenario): tanpa --slow-after, fase dgn
            # slow_after besar TIDAK SLOW pada ambang umum; --slow-after operator tetap menang.
            mod._PROGRESS["slow_after"] = None
            saved_sa = mod.PROGRESS_SLOW_AFTER
            mod.PROGRESS_SLOW_AFTER = 0.15
            try:
                n0 = len(lines(log))
                with mod.phase("browser:chromium", None, "14 skenario", slow_after=60):
                    _t.sleep(0.4)
                t_custom = [ln.split()[5] for ln in lines(log)[n0:]]
                n1 = len(lines(log))
                with mod.phase("browser:firefox", None, "14 skenario"):
                    _t.sleep(0.4)
                t_default = [ln.split()[5] for ln in lines(log)[n1:]]
                mod._PROGRESS["slow_after"] = 0.15
                n2 = len(lines(log))
                with mod.phase("browser:webkit", None, "14 skenario", slow_after=60):
                    _t.sleep(0.4)
                t_override = [ln.split()[5] for ln in lines(log)[n2:]]
            finally:
                mod.PROGRESS_SLOW_AFTER = saved_sa
            ok &= check("phase(slow_after=60): melewati ambang umum tanpa SLOW (ALIVE saja)",
                        "ALIVE" in t_custom and "SLOW" not in t_custom)
            ok &= check("phase tanpa slow_after: ambang umum tetap berlaku (SLOW)",
                        "SLOW" in t_default)
            ok &= check("--slow-after operator menang atas slow_after fase", "SLOW" in t_override)
            ok &= check("progress: baris memuat pid/run/versi/fase",
                        all(f"pid={mod.OWNER_PID}" in ln and f"run={mod.RUN_ID}" in ln
                            and " v=9.1 " in ln and "install+phpstan" in ln for ln in ls))
            ok &= check("progress: END membawa status ok + durasi",
                        re.search(r"END install\+phpstan ok \d+s$", ls[-1]) is not None)

            # TimeoutExpired di dalam fase -> END timeout (dan exception tetap naik)
            raised = False
            try:
                with mod.phase("pull", 1):
                    raise subprocess.TimeoutExpired(["docker", "pull"], 1)
            except subprocess.TimeoutExpired:
                raised = True
            ok &= check("progress: TimeoutExpired -> END timeout & tetap dilempar",
                        raised and " END pull timeout " in lines(log)[-1])

            # perintah bongkar menggantung -> berbatas waktu, tak menggantung run
            def hang(cmd, **kw):
                ok_timeout = "timeout" in kw
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout") if ok_timeout else -1)
            mod.subprocess.run = hang
            t0 = _t.monotonic()
            mod._teardown({"mode": "manual", "ps_container": "c1", "db": "c2", "network": "n1"})
            ok &= check("teardown: docker menggantung -> selesai cepat, END menyebut cleanup-orphans",
                        _t.monotonic() - t0 < 2 and "cleanup-orphans" in lines(log)[-1]
                        and " END teardown timeout" in lines(log)[-1])
            ok &= check("health: docker inspect menggantung -> 'unknown' (poll berikutnya mencoba lagi)",
                        mod._health_status("c1") == "unknown")
            ok &= check("bring-up manual: docker menggantung -> error berpesan, bukan hang/crash",
                        (lambda r: r[1] is not None and "timeout" in r[1] and r[0] is not None)(
                            mod._bring_up_manual("/m", "img", "db", "localhost:8000", 5)))
            torn = []
            mod.subprocess.run = lambda cmd, **kw: (torn.append(cmd),
                                                    subprocess.CompletedProcess(cmd, 0, "", ""))[1]
            mod._teardown({"mode": "manual", "ps_container": "c1", "db": "c2", "network": "n1"})
            ok &= check("teardown manual: OOM flag read first, then containers removed with -v "
                        "(no leaked anonymous DB volume), network last",
                        torn == [["docker", "inspect", "--format", "{{.Name}} {{.State.OOMKilled}}",
                                  "c1", "c2"],
                                 ["docker", "rm", "-f", "-v", "c1"], ["docker", "rm", "-f", "-v", "c2"],
                                 ["docker", "network", "rm", "n1"]])
            mod.subprocess.run = saved[3]

            # DONE selalu ditulis — juga saat crash
            ok &= check("DONE: rc normal", mod.run_main_with_progress(lambda: 1) == 1
                        and lines(log)[-1].split()[-2:] == ["DONE", "rc=1"])
            crashed = False
            try:
                mod.run_main_with_progress(lambda: 1 / 0)
            except ZeroDivisionError:
                crashed = True
            ok &= check("DONE: crash tetap menulis rc=crash", crashed and lines(log)[-1].endswith("rc=crash"))

            # kontrak token tertulis di skrip & flag CLI terdaftar di ketiga skrip lapis Docker
            src = MOD_PATH.read_text(encoding="utf-8")
            ok &= check("kontrak token START/ALIVE/SLOW/END/DONE terdokumentasi",
                        all(t in src for t in ("START", "ALIVE", "SLOW", "END", "DONE")))
            for name in ("ps-flashlight-run.py", "ps-e2e-run.py", "ps-scenario-run.py"):
                sp = (MOD_PATH.parent / name).read_text(encoding="utf-8")
                ok &= check(f"{name}: --progress-file terdaftar & DONE dibungkus",
                            re.search(r"add_progress_args\(ap(, append=True)?\)", sp)
                            and "run_main_with_progress(main)" in sp
                            and "progress_init(args.progress_file" in sp)
    finally:
        mod.PROGRESS_HEARTBEAT, mod.PROGRESS_SLOW_AFTER = saved[0], saved[1]
        mod._PROGRESS.clear()
        mod._PROGRESS.update(saved[2])
        mod.subprocess.run = saved[3]
    return ok


def test_job_id():
    """Job ID terlihat + stop terarah: label/nama/log memuatnya, registry per proses,
    --stop-job hanya menyentuh job-nya sendiri (proses + artefak berlabel eksak)."""
    import signal as _sig
    import subprocess
    import time as _t
    ok = True
    saved = (dict(mod._JOB), mod.JOB_REGISTRY, mod.subprocess.run, mod.docker_available,
             mod._remove_artifact, dict(mod._PROGRESS))
    try:
        with tempfile.TemporaryDirectory() as td:
            mod.JOB_REGISTRY = Path(td) / "reg"
            jid = mod.make_job_id("Bank Wire_Module", "flashlight")
            ok &= check("job id: bentuk <module>-<lapis>-<HHMM>-<hex>, slug aman",
                        re.fullmatch(r"bank-wire-module-flashlight-\d{4}-[0-9a-f]{4}", jid) is not None
                        and mod.valid_job_id(jid))
            ok &= check("job id: tolak wildcard/kosong/huruf besar",
                        not any(mod.valid_job_id(x) for x in ("", "*", "a", "Bank-1", "a b c", "x;rm")))

            # tanpa job: nama & label seperti sebelumnya
            mod._JOB.update({"id": None, "entry_path": None})
            ok &= check("tanpa job: tak ada label psm.job & nama tanpa sisipan",
                        mod.LABEL_JOB not in mod.owner_labels() and mod._name_infix() == "")

            log = Path(td) / "p.log"
            mod.progress_init(str(log))
            mod.job_register(jid, module="bankwire", layer="flashlight", versions="9.1")
            entry = mod.JOB_REGISTRY / jid / f"{mod.OWNER_PID}.json"
            ok &= check("job: label psm.job dicap & nama container/project memuat job",
                        mod.owner_labels().get(mod.LABEL_JOB) == jid
                        and mod._project_name("9.1").startswith(f"{mod.CONTAINER_PREFIX}-{jid}-91-"))
            ok &= check("job: registry per proses ditulis (pid/script/progress_file)",
                        entry.is_file() and json.loads(entry.read_text())["pid"] == mod.OWNER_PID
                        and json.loads(entry.read_text())["progress_file"] == str(log))
            ok &= check("job: registry mencatat folder kerja & log mutlak (pembeda dua worktree module sama)",
                        json.loads(entry.read_text())["cwd"] == os.getcwd()
                        and os.path.isabs(json.loads(entry.read_text())["progress_file"]))
            mod.progress("START", "x")
            ok &= check("job: baris log kemajuan memuat job=<id>",
                        f" job={jid} " in log.read_text(encoding="utf-8"))
            ok &= check("job: SIGTERM -> JobStopped (BaseException, bukan Exception)",
                        _sig.getsignal(_sig.SIGTERM) is mod._on_sigterm
                        and issubclass(mod.JobStopped, BaseException)
                        and not issubclass(mod.JobStopped, Exception))
            ok &= check("job: proses sendiri terbaca alive",
                        mod.entry_state(json.loads(entry.read_text())) == ("alive", "alive"))
            mod._job_unregister()
            ok &= check("job: unregister menghapus entry & folder kosong",
                        not entry.exists() and not (mod.JOB_REGISTRY / jid).exists())
            _sig.signal(_sig.SIGTERM, _sig.SIG_DFL)

            # entry_state: konteks asing / PID daur-ulang tak pernah 'alive'
            me = {"pid": mod.OWNER_PID, "host": mod.OWNER_HOST, "boot": mod.OWNER_BOOT,
                  "ns": mod.OWNER_NS, "script": mod._script_token()}
            ok &= check("entry_state: host lain -> foreign",
                        mod.entry_state(me | {"host": "lain"})[0] == "foreign")
            if mod.OWNER_NS:
                ok &= check("entry_state: pid-ns lain -> foreign",
                            mod.entry_state(me | {"ns": "999"})[0] == "foreign")
            ok &= check("entry_state: cmdline tak menyebut skrip -> dead (pid-reused)",
                        mod.entry_state(me | {"script": "bukan-skrip-ini.py"}) == ("dead", "pid-reused"))

            # stop_job end-to-end dgn proses nyata (sleep) & docker tiruan
            victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            other = "other-flashlight-0000-beef"
            for job, proc in ((jid, victim), (other, bystander)):
                d = mod.JOB_REGISTRY / job
                d.mkdir(parents=True)
                (d / f"{proc.pid}.json").write_text(json.dumps(
                    me | {"pid": proc.pid, "script": "-c", "job": job}), encoding="utf-8")
            calls, removed = [], []

            def fake_run(cmd, **kw):
                calls.append(cmd)
                lab = next((c for c in cmd if c.startswith("label=")), "")
                out = ""
                if lab == f"label={mod.LABEL_JOB}={jid}":
                    out = "psm-fl-x-ps-1\n" if "ps" in cmd else "psm-fl-x-net\n"
                return subprocess.CompletedProcess(cmd, 0, out, "")
            mod.subprocess.run = fake_run
            mod.docker_available = lambda: True
            mod._remove_artifact = lambda kind, name: (removed.append((kind, name)), ("removed", None))[1]
            t0 = _t.monotonic()
            r = mod.stop_job(jid, grace=5, poll=0.1)
            victim.wait(timeout=5)
            ok &= check("stop_job: SIGTERM ke proses job ini, selesai cepat",
                        r["status"] == "stopped" and [x["pid"] for x in r["signaled"]] == [victim.pid]
                        and victim.returncode is not None and _t.monotonic() - t0 < 5)
            ok &= check("stop_job: proses job LAIN tak tersentuh", bystander.poll() is None)
            ok &= check("stop_job: artefak dihapus EKSAK per label psm.job (container dulu)",
                        removed == [("container", "psm-fl-x-ps-1"), ("network", "psm-fl-x-net")]
                        and all(f"label={mod.LABEL_JOB}={jid}" in c for c in calls if "--filter" in c))
            ok &= check("stop_job: id tak valid ditolak tanpa menyentuh apa pun",
                        mod.stop_job("*")["status"] == "rejected")
            bystander.kill()
            bystander.wait()
            ok &= check("stop_job: job tak dikenal -> not-found",
                        mod.stop_job("nope-flashlight-0000-0000")["status"] == "not-found")
    finally:
        mod._JOB.clear()
        mod._JOB.update(saved[0])
        (mod.JOB_REGISTRY, mod.subprocess.run, mod.docker_available, mod._remove_artifact) = saved[1:5]
        mod._PROGRESS.clear()
        mod._PROGRESS.update(saved[5])
    return ok


def _slots_sum(texts, argvs):
    """Jumlah label psm.slots di teks compose ter-render + argv `docker run` yang ditangkap."""
    total = sum(int(n) for t in texts for n in re.findall(r'psm\.slots: "(\d+)"', t))
    for argv in argvs:
        for i, a in enumerate(argv):
            if a == "--label" and argv[i + 1].startswith("psm.slots="):
                total += int(argv[i + 1].split("=", 1)[1])
    return total


class _FakeDocker:
    """subprocess.run tiruan: merekam teks compose (dibaca saat `up`) & argv `docker run`."""

    def __init__(self):
        self.compose, self.runs = [], []

    def __call__(self, cmd, **kw):
        import subprocess
        if cmd[:2] == ["docker", "compose"] and "up" in cmd:
            self.compose.append(Path(cmd[cmd.index("-f") + 1]).read_text(encoding="utf-8"))
        if cmd[:2] == ["docker", "run"]:
            self.runs.append(list(cmd))
        out = "cid0\n" if ("ps" in cmd and "-q" in cmd) else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")


def test_cap3_plumbing():
    """CAP-3: helper log path+versi, fase tunggu tanpa SLOW, registry atomik + job_update,
    LOCK_DIR, label psm.slots HANYA di container PS bila diberi cost, daemon_slot_usage."""
    import subprocess
    import time as _t
    ok = True
    print("\n[CAP-3: plumbing slot]")
    saved = (mod.PROGRESS_HEARTBEAT, mod.PROGRESS_SLOW_AFTER, dict(mod._PROGRESS), dict(mod._JOB),
             mod.JOB_REGISTRY, mod.subprocess.run)

    def lines(path):
        return Path(path).read_text(encoding="utf-8").splitlines()

    def toks(path):
        return [ln.split()[5] for ln in lines(path)]
    try:
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "w" / "v.progress.log"
            mod.progress_to(str(log), "8.1", "START", "x", "d")
            ok &= check("progress_to: path & versi per panggilan (folder dibuat, v=8.1)",
                        len(lines(log)) == 1 and " v=8.1 START x d" in lines(log)[0])
            mod.progress_to(str(log), "8.1", "DONE", "", "rc=not-run z", truncate=True)
            ok &= check("progress_to truncate: log = satu baris itu saja",
                        [ln.split()[5:] for ln in lines(log)] == [["DONE", "rc=not-run", "z"]])
            mod.progress_init(str(log), truncate=False)
            mod.progress_version("8.1")
            mod.progress("START", "probe")
            ok &= check("progress_init(truncate=False) mempertahankan baris lama; progress "
                        "mendelegasi ke helper path+versi",
                        toks(log) == ["DONE", "START"] and " v=8.1 START probe" in lines(log)[1])
            mod.progress_init(str(log))
            ok &= check("progress_init default tetap mengosongkan", lines(log) == [])

            # Fase tunggu: START/ALIVE/END ke log yang diberikan, TAK PERNAH SLOW.
            mod.PROGRESS_HEARTBEAT = 0.03
            mod.PROGRESS_SLOW_AFTER = 0
            mod._PROGRESS["slow_after"] = 0.001
            wlog = Path(td) / "wait.log"
            n = {"i": 0}

            def det():
                n["i"] += 1
                return f"claim:x/y=1; beat {n['i']}"
            w = mod.wait_phase(str(wlog), "9.1", "wait-slots", det).start()
            _t.sleep(0.25)
            res = w.end("ok")
            size = len(lines(wlog))
            _t.sleep(0.1)
            tk = toks(wlog)
            ok &= check("wait_phase: START, ALIVE, END ok; detail callable dihitung ulang",
                        tk[0] == "START" and tk[-1] == "END" and "ALIVE" in tk
                        and len({ln.split("beat ")[-1] for ln in lines(wlog)
                                 if " ALIVE " in ln}) > 1
                        and " END wait-slots ok " in lines(wlog)[-1] + " ")
            ok &= check("wait_phase: tak pernah SLOW walau slow_after ~0", "SLOW" not in tk)
            ok &= check("wait_phase: denyut berhenti sebelum END (tak ada baris sesudahnya)",
                        len(lines(wlog)) == size)
            ok &= check("wait_phase: return {seconds, outcome}; end kedua = hasil sama",
                        set(res) == {"seconds", "outcome"} and res["outcome"] == "ok"
                        and res["seconds"] >= 0.2 and w.end("cancelled") is res)
            # start() terputus (JobStopped) sebelum thread denyut jalan: end() tak boleh
            # crash (join thread yang belum di-start) dan tetap menulis END.
            ilog = Path(td) / "interrupted.log"
            wi = mod.wait_phase(str(ilog), "9.1", "wait-slots")
            try:
                with mock.patch.object(mod.threading.Thread, "start",
                                       side_effect=mod.JobStopped()):
                    wi.start()
            except mod.JobStopped:
                pass
            try:
                ri = wi.end("stopped")
            except RuntimeError:
                ri = None
            ok &= check("wait_phase: start() terputus -> end('stopped') tetap menulis END",
                        ri is not None and ri["outcome"] == "stopped"
                        and toks(ilog) == ["START", "END"])
            plog = Path(td) / "phase.log"
            mod.progress_init(str(plog))
            for name in ("wait-slots", "keeper-wait", "lock-wait:firefox", "barrier-wait:chromium"):
                with mod.phase(name):
                    _t.sleep(0.12)
            with mod.phase("install"):
                _t.sleep(0.12)
            pt = [(ln.split()[5], ln.split()[6]) for ln in lines(plog)]
            ok &= check("phase(): fase tunggu tak pernah SLOW; fase biasa tetap bisa SLOW",
                        not any(t == "SLOW" and n != "install" for t, n in pt)
                        and ("SLOW", "install") in pt)
            mod.progress_init(None)

            # Registry atomik + job_update.
            mod.JOB_REGISTRY = Path(td) / "reg"
            mod._JOB.update({"id": None, "entry_path": None, "entry": None})
            ok &= check("job_update tanpa job terdaftar -> False", mod.job_update(x=1) is False)
            jid = "mymod-e2e-1200-abcd"
            mod.job_register(jid, module="mymod", layer="e2e", versions="9.1")
            entry = mod.JOB_REGISTRY / jid / f"{mod.OWNER_PID}.json"
            claims = [{"run": "0123456789ab", "cost": 1}]
            ok &= check("job_update: entri sendiri ditulis ulang (slot_claims), field lain tetap",
                        mod.job_update(slot_claims=claims) is True
                        and json.loads(entry.read_text())["slot_claims"] == claims
                        and json.loads(entry.read_text())["job"] == jid)
            ok &= check("job_update: _registry_entries membaca klaimnya; tak ada sisa temp",
                        mod._registry_entries(jid)[jid][0]["slot_claims"] == claims
                        and [f.name for f in entry.parent.iterdir()] == [entry.name])
            src = MOD_PATH.read_text(encoding="utf-8")
            ok &= check("registry: temp `.<pid>.json.tmp` di folder sama + os.replace (tak cocok *.json)",
                        'f".{OWNER_PID}.json.tmp"' in src and "os.replace(tmp, path)" in src
                        and not Path(f".{mod.OWNER_PID}.json.tmp").match("*.json"))
            mod._job_unregister()
            import signal as _sig
            _sig.signal(_sig.SIGTERM, _sig.SIG_DFL)
            ok &= check("LOCK_DIR = <tmp>/psm-locks (di luar psm-jobs)",
                        mod.LOCK_DIR == Path(_TEST_TMP) / "psm-locks")

            # Label psm.slots: HANYA service/container PS, hanya bila cost diberikan.
            y2 = mod._compose_file_text("db", "img", "localhost:8000", "/m", slot_cost=2)
            ps_part = y2.split("  ps:\n", 1)[1].split("networks:\n", 1)[0]
            ok &= check("compose slot_cost=2: tepat satu psm.slots, di service ps",
                        y2.count(mod.LABEL_SLOTS) == 1 and f'{mod.LABEL_SLOTS}: "2"' in ps_part)
            ok &= check("compose tanpa slot_cost (posisional lama sah): tak ada psm.slots",
                        mod.LABEL_SLOTS not in mod._compose_file_text("db", "img", "d", "/m", "8000:80"))
            ok &= check("_label_flags() (DB/network) tak pernah membawa psm.slots",
                        not any(mod.LABEL_SLOTS in x for x in mod._label_flags()))

            # Boot Lapis 2 (compose & manual) = jumlah psm.slots 0.
            saved_fn = {n: getattr(mod, n) for n in ("compose_available", "image_present",
                                                     "wait_healthy", "_exec", "_teardown")}
            try:
                mod.image_present = lambda ref: True
                # DB healthy (manual: supaya `docker run` PS benar-benar terjadi), PS tidak.
                mod.wait_healthy = lambda c, t, poll=3.0: ("-db-" in c, "x")
                mod._teardown = lambda s: None
                sums = {}
                for orch in ("compose", "manual"):
                    fake = _FakeDocker()
                    mod.subprocess.run = fake
                    mod.compose_available = lambda: True
                    mod.run_one_version(Path(td), "m", "9.1", "9.1.4-nginx", orchestrator=orch,
                                        db_image="db", ps_domain="localhost:8000",
                                        startup_timeout=1, op_timeout=1, allow_pull=False)
                    ps_booted = bool(fake.compose) if orch == "compose" else any(
                        r[-1] == f"{mod.IMAGE}:9.1.4-nginx" for r in fake.runs)
                    sums[orch] = (_slots_sum(fake.compose, fake.runs), ps_booted)
                ok &= check("boot Lapis 2: psm.slots compose 0 / manual 0 (boot memang terjadi)",
                            sums == {"compose": (0, True), "manual": (0, True)})
            finally:
                for n, v in saved_fn.items():
                    setattr(mod, n, v)
                mod.subprocess.run = saved[5]

            # daemon_slot_usage: satu `docker ps` (yang jalan saja), label rusak = 1 (`None`).
            seen = []

            def ps_ok(cmd, **kw):
                seen.append((cmd, kw.get("timeout")))
                return subprocess.CompletedProcess(cmd, 0, "2\tjob-a\thostA\tr1\nx\tjob-b\thostB\tr2\n\n", "")
            mod.subprocess.run = ps_ok
            used, counted, err = mod.daemon_slot_usage()
            ok &= check("daemon_slot_usage: jumlah label (rusak = 1), counted per container",
                        (used, err) == (3, None)
                        and counted == [{"job": "job-a", "host": "hostA", "run": "r1", "cost": 2},
                                        {"job": "job-b", "host": "hostB", "run": "r2", "cost": None}])
            cmd, to = seen[0]
            ok &= check("daemon_slot_usage: docker ps --filter label=psm.slots + status running/"
                        "restarting/created (grup B, B6), tanpa -a, batas DOCKER_CMD_TIMEOUT",
                        len(seen) == 1 and cmd[:2] == ["docker", "ps"] and "-a" not in cmd
                        and f"label={mod.LABEL_SLOTS}" in cmd and to == mod.DOCKER_CMD_TIMEOUT
                        and all(f"status={st}" in cmd
                                for st in ("running", "restarting", "created")))
            mod.subprocess.run = lambda cmd, **kw: subprocess.CompletedProcess(
                cmd, 1, "", "Cannot connect to the Docker daemon\n")
            ok &= check("daemon_slot_usage: exit != 0 -> (None, [], ekor stderr)",
                        mod.daemon_slot_usage() == (None, [], "Cannot connect to the Docker daemon"))

            def to_raise(cmd, **kw):
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
            mod.subprocess.run = to_raise
            u, c, e = mod.daemon_slot_usage()
            ok &= check("daemon_slot_usage: timeout -> error = teks exception",
                        u is None and c == [] and "timed out" in (e or ""))

            def os_raise(cmd, **kw):
                raise OSError("docker: not found")
            mod.subprocess.run = os_raise
            ok &= check("daemon_slot_usage: OSError -> error = teks exception",
                        mod.daemon_slot_usage() == (None, [], "docker: not found"))
            ok &= check("slot_cost_value: int >= 1 saja",
                        [mod.slot_cost_value(x) for x in ("3", 2, "0", "-1", "x", True, None, " 4 ", "\uff16")]
                        == [3, 2, None, None, None, None, None, 4, None])
    finally:
        (mod.PROGRESS_HEARTBEAT, mod.PROGRESS_SLOW_AFTER) = saved[0], saved[1]
        mod._PROGRESS.clear()
        mod._PROGRESS.update(saved[2])
        mod._JOB.clear()
        mod._JOB.update(saved[3])
        mod.JOB_REGISTRY, mod.subprocess.run = saved[4], saved[5]
    return ok


def test_cap5_warm():
    """CAP-5: fase tunggu `idle` (tak pernah SLOW), WARM_DIR + helper kepercayaan, baca/tulis
    privat, dan `owner`/`module` level-job di --list-jobs untuk entri warm (hanya membaca)."""
    import stat as _stat
    import time as _t
    ok = True
    print("\n[CAP-5: WARM_DIR, kepercayaan, idle, list-jobs warm]")
    ok &= check("WARM_DIR = <tmp>/psm-warm-<euid> (per pengguna), bersebelahan dgn "
                "JOB_REGISTRY & LOCK_DIR (bersama)",
                mod.WARM_DIR == Path(_TEST_TMP) / f"psm-warm-{os.geteuid()}"
                and mod.JOB_REGISTRY.name == "psm-jobs" and mod.LOCK_DIR.name == "psm-locks"
                and mod.WARM_DIR.parent == mod.JOB_REGISTRY.parent == mod.LOCK_DIR.parent)
    ok &= check("idle = fase tunggu (juga idle#2); fase lain tetap bukan",
                mod.is_wait_phase("idle") and mod.is_wait_phase("idle#2")
                and "idle" in mod.WAIT_PHASES and not mod.is_wait_phase("idler"))
    saved = (mod.PROGRESS_HEARTBEAT, dict(mod._PROGRESS), mod.WARM_DIR, mod.JOB_REGISTRY,
             mod.docker_available, os.geteuid)
    try:
        with tempfile.TemporaryDirectory() as td:
            # idle lewat fl.phase maupun fl.wait_phase: ALIVE saja, tak pernah SLOW
            log = Path(td) / "k.progress.log"
            mod.PROGRESS_HEARTBEAT = 0.03
            mod.progress_init(str(log), slow_after=0.01)
            with mod.phase("idle"):
                _t.sleep(0.15)
            wp = mod.wait_phase(str(log), "9.1", "idle", detail=lambda: "ttl 59s left").start()
            _t.sleep(0.12)
            wp.end("ttl")
            toks = [ln.split()[5:7] for ln in log.read_text().splitlines()]
            ok &= check("idle: ALIVE berdenyut, tak ada SLOW walau --slow-after kecil; END ttl",
                        ["ALIVE", "idle"] in toks and not any(t[0] == "SLOW" for t in toks)
                        and "ttl 59s left" in log.read_text()
                        and log.read_text().splitlines()[-1].split()[5:8] == ["END", "idle", "ttl"])
            mod._PROGRESS.clear()
            mod._PROGRESS.update(saved[1])

            # warm_dir_status: missing / create 0700 (umask) / mode longgar / symlink / uid lain
            mod.WARM_DIR = Path(td) / "psm-warm"
            ok &= check("warm_dir: tak ada & tanpa create -> missing (tak ada keeper), tak dibuat",
                        mod.warm_dir_status()[0] == "missing" and not mod.WARM_DIR.exists())
            old_mask = os.umask(0o277)
            try:
                st1 = mod.warm_dir_status(create=True)
            finally:
                os.umask(old_mask)
            ok &= check("warm_dir: create -> mkdir 0700 + chmod 0700 meski umask 0277 -> trusted",
                        st1[0] == "trusted"
                        and _stat.S_IMODE(os.lstat(mod.WARM_DIR).st_mode) == 0o700)
            os.chmod(mod.WARM_DIR, 0o755)
            st2 = mod.warm_dir_status(create=True)
            ok &= check("warm_dir: sudah ada ber-mode 0755 -> untrusted & TAK di-chmod",
                        st2[0] == "untrusted"
                        and _stat.S_IMODE(os.lstat(mod.WARM_DIR).st_mode) == 0o755)
            ok &= check("warm_dir: mode longgar milik sendiri -> alasan memuat petunjuk "
                        "`chmod 700 <WARM_DIR>` (tanpa chmod oleh skrip)",
                        f"chmod 700 {mod.WARM_DIR}" in st2[1]
                        and _stat.S_IMODE(os.lstat(mod.WARM_DIR).st_mode) == 0o755)
            os.chmod(mod.WARM_DIR, 0o700)
            real = Path(td) / "real-warm"
            real.mkdir(mode=0o700)
            link = Path(td) / "link-warm"
            link.symlink_to(real)
            mod.WARM_DIR = link
            ok &= check("warm_dir: symlink (ke direktori 0700 milik sendiri) -> untrusted",
                        mod.warm_dir_status()[0] == "untrusted"
                        and mod.warm_dir_status(create=True)[0] == "untrusted")
            mod.WARM_DIR = Path(td) / "psm-warm"
            me = os.geteuid()
            os.geteuid = lambda: me + 1
            ok &= check("warm_dir: milik uid lain -> untrusted", mod.warm_dir_status()[0] == "untrusted")
            ok &= check("warm_dir: milik uid lain -> tanpa petunjuk chmod (bukan milik kita)",
                        "chmod" not in mod.warm_dir_status()[1])
            os.geteuid = saved[5]
            filep = Path(td) / "berkas"
            filep.write_text("x")
            mod.WARM_DIR = filep
            ok &= check("warm_dir: berkas biasa -> untrusted", mod.warm_dir_status()[0] == "untrusted")
            mod.WARM_DIR = Path(td) / "psm-warm"

            # write_private_json / read_private_json
            target = mod.WARM_DIR / "x.json"
            mod.write_private_json(target, {"a": 1})
            ok &= check("write_private_json: mode 0600, isi utuh, tanpa sisa tmp",
                        _stat.S_IMODE(os.lstat(target).st_mode) == 0o600
                        and json.loads(target.read_text()) == {"a": 1}
                        and [p.name for p in mod.WARM_DIR.iterdir()] == ["x.json"])
            mod.write_private_json(target, {"a": 2})
            ok &= check("write_private_json: menimpa atomik (os.replace)",
                        mod.read_private_json(target) == {"a": 2})
            (mod.WARM_DIR / "lnk.json").symlink_to(target)
            (mod.WARM_DIR / "list.json").write_text("[1]")
            (mod.WARM_DIR / "bad.json").write_text("{bukan")
            ok &= check("read_private_json: symlink / bukan dict / rusak / tak ada -> None",
                        mod.read_private_json(mod.WARM_DIR / "lnk.json") is None
                        and mod.read_private_json(mod.WARM_DIR / "list.json") is None
                        and mod.read_private_json(mod.WARM_DIR / "bad.json") is None
                        and mod.read_private_json(mod.WARM_DIR / "nope.json") is None)
            os.geteuid = lambda: me + 1
            ok &= check("read_private_json: milik uid lain -> None",
                        mod.read_private_json(target) is None)
            os.geteuid = saved[5]

            # warm_entry_dir / warm_info / list_jobs
            mod.JOB_REGISTRY = Path(td) / "reg"
            mod.docker_available = lambda: False
            w_sess, w_start, w_none, w_bad, plain = (
                "m-e2e-warm-1200-aaaa", "m-e2e-warm-1200-bbbb", "m-e2e-warm-1200-cccc",
                "m-e2e-warm-1200-dddd", "m-e2e-1200-eeee")
            for j in (w_sess, w_start, w_none, w_bad, plain):
                d = mod.JOB_REGISTRY / j
                d.mkdir(parents=True)
                (d / "1.json").write_text(json.dumps({"job": j, "pid": 1, "host": "lain",
                                                      "script": "ps-e2e-run.py", "module": "m"}))
            for j in (w_sess, w_start, w_none):
                (mod.WARM_DIR / j).mkdir(mode=0o700)
            mod.write_private_json(mod.WARM_DIR / w_sess / "session.json",
                                   {"owner": "a" * 16, "module": "/abs/m", "boot_id": "b"})
            mod.write_private_json(mod.WARM_DIR / w_sess / "starting",
                                   {"owner": "z" * 16, "module": "/lain"})
            mod.write_private_json(mod.WARM_DIR / w_start / "starting",
                                   {"owner": "b" * 16, "module": "/abs/m", "version": "9.1",
                                    "keeper_pid": 1})
            (mod.WARM_DIR / w_none / "session.json").write_text("{rusak")
            (mod.WARM_DIR / w_bad).symlink_to(mod.WARM_DIR / w_sess)
            ok &= check("warm_entry_dir: nama gagal JOB_RE / symlink / tak ada -> None",
                        mod.warm_entry_dir("BAD") is None and mod.warm_entry_dir(w_bad) is None
                        and mod.warm_entry_dir("m-e2e-warm-1200-ffff") is None
                        and mod.warm_entry_dir(w_sess) == mod.WARM_DIR / w_sess)
            before = sorted(str(p) for p in mod.WARM_DIR.rglob("*"))
            jobs = {j["job"]: j for j in mod.list_jobs()["jobs"]}
            ok &= check("list_jobs: owner/module dari session.json (menang atas starting)",
                        (jobs[w_sess].get("owner"), jobs[w_sess].get("module")) == ("a" * 16, "/abs/m"))
            ok &= check("list_jobs: tanpa session.json -> dari starting",
                        (jobs[w_start]["owner"], jobs[w_start]["module"]) == ("b" * 16, "/abs/m"))
            ok &= check("list_jobs: keduanya tak ter-parse / direktori symlink -> null",
                        (jobs[w_none]["owner"], jobs[w_none]["module"]) == (None, None)
                        and (jobs[w_bad]["owner"], jobs[w_bad]["module"]) == (None, None))
            ok &= check("list_jobs: job tanpa direktori warm tak mendapat kunci owner/module; "
                        "processes[].module tetap nama",
                        "owner" not in jobs[plain] and "module" not in jobs[plain]
                        and jobs[w_sess]["processes"][0]["module"] == "m")
            ok &= check("list_jobs: hanya membaca (tak ada yang dihapus)",
                        sorted(str(p) for p in mod.WARM_DIR.rglob("*")) == before)
            os.chmod(mod.WARM_DIR, 0o750)
            jobs = {j["job"]: j for j in mod.list_jobs()["jobs"]}
            ok &= check("list_jobs: WARM_DIR tak dipercaya -> owner/module null",
                        (jobs[w_sess]["owner"], jobs[w_sess]["module"]) == (None, None))
            os.chmod(mod.WARM_DIR, 0o700)
    finally:
        mod.PROGRESS_HEARTBEAT = saved[0]
        mod._PROGRESS.clear()
        mod._PROGRESS.update(saved[1])
        mod.WARM_DIR, mod.JOB_REGISTRY, mod.docker_available, os.geteuid = saved[2:6]
    return ok


def test_compose_dir_and_sigterm():
    """Grup A #1: folder compose <tmp>/psm-fl-* membawa psm-owner.json dan --cleanup-orphans
    mereklaim HANYA yang pemiliknya terbukti mati. Grup A #2: SIGTERM kedua diabaikan."""
    import signal as _sig
    import subprocess
    ok = True
    print("\n[Grup A: folder compose yatim + SIGTERM idempoten]")
    root = Path(tempfile.gettempdir())
    ok &= check("folder compose dicari di temp suite, bukan /tmp asli",
                Path(_TEST_TMP) == root or Path(_TEST_TMP) in root.parents)
    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_proc.wait()
    me = {k: v for k, v in mod.owner_labels().items() if k != mod.LABEL_JOB}

    def mk(name, labels=None, raw=None, link=False):
        d = Path(tempfile.mkdtemp(prefix=mod.COMPOSE_DIR_PREFIX + name + "-"))
        (d / "docker-compose.yml").write_text("services: {}\n")
        f = d / mod.COMPOSE_OWNER_FILE
        if link:
            tgt = d / "real.json"
            tgt.write_text(json.dumps(labels))
            f.symlink_to(tgt)
        elif raw is not None:
            f.write_text(raw)
        elif labels is not None:
            f.write_text(json.dumps(labels))
        return d
    dirs = {
        "dead": mk("dead", me | {mod.LABEL_OWNER_PID: str(dead_proc.pid)}),
        "alive": mk("alive", me),
        "legacy": mk("legacy"),
        "foreign": mk("foreign", me | {mod.LABEL_OWNER_HOST: "host-lain",
                                       mod.LABEL_OWNER_PID: str(dead_proc.pid)}),
        "corrupt": mk("corrupt", raw="{x"),
        "nonstr": mk("nonstr", me | {mod.LABEL_OWNER_PID: dead_proc.pid}),
        "symlink": mk("symlink", me | {mod.LABEL_OWNER_PID: str(dead_proc.pid)}, link=True),
    }
    plain = root / (mod.COMPOSE_DIR_PREFIX + "file-bukan-folder")
    plain.write_text("x")
    saved = mod.docker_available
    mod.docker_available = lambda: False
    try:
        res = mod.cleanup_orphans()
        res2 = mod.cleanup_orphans()
    finally:
        mod.docker_available = saved
    gone = {k for k, d in dirs.items() if not d.exists()}
    ok &= check("cleanup_orphans (tanpa Docker pun): HANYA folder ber-psm-owner.json pemilik "
                "mati dihapus; hidup/tanpa label/host lain/rusak/non-str/symlink/bukan folder "
                "dibiarkan; tmpdirs_pruned dilaporkan; sapuan kedua 0",
                gone == {"dead"} and plain.exists() and res.get("tmpdirs_pruned") == 1
                and res2.get("tmpdirs_pruned") == 0 and res["status"] == "skipped")
    for d in dirs.values():
        _shutil.rmtree(d, ignore_errors=True)
    plain.unlink()

    # Bring-up compose menulis psm-owner.json (label run ini) SEBELUM docker compose up.
    seen = {}
    saved_run = mod.subprocess.run

    def fake_run(cmd, **kw):
        if cmd[:2] == ["docker", "compose"] and "up" in cmd:
            f = Path(cmd[cmd.index("-f") + 1]).parent / mod.COMPOSE_OWNER_FILE
            seen["labels"] = json.loads(f.read_text()) if f.exists() else None
            return subprocess.CompletedProcess(cmd, 1, "", "gagal sengaja")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    mod.subprocess.run = fake_run
    try:
        sess, err = mod._bring_up_compose_inner("/m", "9.1", "img", "db", "localhost:8000", 5)
    finally:
        mod.subprocess.run = saved_run
    ok &= check("bring-up compose: psm-owner.json = owner_labels() sudah ada saat compose up; "
                "folder ber-prefix psm-fl-",
                seen.get("labels") == mod.owner_labels() and err
                and Path(sess["tmpdir"]).name.startswith(mod.COMPOSE_DIR_PREFIX))
    _shutil.rmtree(sess["tmpdir"], ignore_errors=True)

    prev = _sig.getsignal(_sig.SIGTERM)
    try:
        _sig.signal(_sig.SIGTERM, mod._on_sigterm)
        raised = False
        try:
            mod._on_sigterm(_sig.SIGTERM, None)
        except mod.JobStopped:
            raised = True
        ok &= check("_on_sigterm: SIGTERM berikutnya diabaikan (SIG_IGN) lalu JobStopped — "
                    "SIGTERM kedua (--stop-job + ps-run-layer) tak memutus _teardown",
                    raised and _sig.getsignal(_sig.SIGTERM) == _sig.SIG_IGN)
    finally:
        _sig.signal(_sig.SIGTERM, prev)
    return ok


def test_registry_hygiene():
    """--list-jobs memakai DUA panggilan docker berapa pun jumlah job (dulu dua per job: ~1120
    entri mati = ~25 menit), dan --cleanup-orphans membuang entri registry yang `dead` saja."""
    import subprocess
    ok = True
    ok &= check("jaring pengaman suite: registry/lock/warm di bawah temp suite, bukan /tmp asli",
                all(Path(_TEST_TMP) in p.parents for p in (mod.JOB_REGISTRY, mod.LOCK_DIR,
                                                           mod.WARM_DIR))
                and os.environ.get("TMPDIR") == _TEST_TMP)
    saved = (mod.JOB_REGISTRY, mod.subprocess.run, mod.docker_available, mod.WARM_DIR)
    try:
        with tempfile.TemporaryDirectory() as td:
            mod.JOB_REGISTRY = Path(td) / "reg"
            mod.WARM_DIR = Path(td) / "warm"   # missing -> tak ada owner/module
            me = {"host": mod.OWNER_HOST, "boot": mod.OWNER_BOOT, "ns": mod.OWNER_NS}
            dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
            dead_proc.wait()
            seeds = {
                "m-e2e-1200-de01": me | {"pid": dead_proc.pid, "script": "ps-e2e-run.py"},
                "m-e2e-1200-de02": me | {"pid": mod.OWNER_PID, "script": "bukan-skrip-ini.py"},
                "m-e2e-1200-de03": me | {"pid": mod.OWNER_PID, "script": mod._script_token(),
                                         "boot": "boot-lama"} if mod.OWNER_BOOT else None,
                "m-e2e-1200-a11e": me | {"pid": mod.OWNER_PID, "script": mod._script_token()},
                "m-e2e-1200-f0e1": me | {"pid": 1, "script": "x.py", "host": "host-lain"},
            }
            seeds = {j: e for j, e in seeds.items() if e is not None}
            for i in range(200):
                seeds[f"m-scenario-1200-{i:04x}"] = me | {"pid": dead_proc.pid, "script": "t.py"}
            for j, e in seeds.items():
                d = mod.JOB_REGISTRY / j
                d.mkdir(parents=True)
                (d / f"{e['pid']}.json").write_text(json.dumps(e | {"job": j}), encoding="utf-8")
            (mod.JOB_REGISTRY / "m-e2e-1200-a11e" / "rusak.json").write_text("{x")
            calls = []

            def fake_run(cmd, **kw):
                calls.append(cmd)
                out = ""
                if cmd[:3] == ["docker", "ps", "-a"]:
                    out = ("m-e2e-1200-a11e\tpsm-fl-a-ps\nm-e2e-1200-a11e\tpsm-fl-a-db\n"
                           "only-docker-1200-0d0c\tpsm-fl-o-ps\nBAD ID\tpsm-fl-z\n")
                elif cmd[:3] == ["docker", "network", "ls"]:
                    out = "m-e2e-1200-a11e\tpsm-fl-a-net\n"
                return subprocess.CompletedProcess(cmd, 0, out, "")
            mod.subprocess.run = fake_run
            mod.docker_available = lambda: True
            listing = mod.list_jobs()
            jobs = {j["job"]: j for j in listing["jobs"]}
            ok &= check("list_jobs: tepat 2 panggilan docker utk 200+ job (bukan 2 per job)",
                        len(calls) == 2)
            ok &= check("list_jobs: artefak dikelompokkan per label psm.job",
                        jobs["m-e2e-1200-a11e"]["containers"] == ["psm-fl-a-ps", "psm-fl-a-db"]
                        and jobs["m-e2e-1200-a11e"]["networks"] == ["psm-fl-a-net"]
                        and jobs["m-e2e-1200-de01"]["containers"] == [])
            ok &= check("list_jobs: job yang hanya ada di docker ikut; label tak sah dibuang",
                        "only-docker-1200-0d0c" in jobs and "BAD ID" not in jobs
                        and jobs["only-docker-1200-0d0c"]["processes"] == [])
            ok &= check("list_jobs: hanya membaca (registry utuh)",
                        len(list(mod.JOB_REGISTRY.glob("*/*.json"))) == len(seeds) + 1)
            calls.clear()
            mod.subprocess.run = lambda cmd, **kw: (_ for _ in ()).throw(OSError("docker mati"))
            jobs = {j["job"]: j for j in mod.list_jobs()["jobs"]}
            ok &= check("list_jobs: listing docker gagal -> artefak kosong, registry tetap terdaftar",
                        "m-e2e-1200-a11e" in jobs and jobs["m-e2e-1200-a11e"]["containers"] == [])

            mod.docker_available = lambda: False
            res = mod.cleanup_orphans()
            left = {p.parent.name for p in mod.JOB_REGISTRY.glob("*/*.json")}
            n_dead = len(seeds) - 2
            ok &= check("cleanup_orphans: entri dead dibuang walau Docker absen (registry_pruned)",
                        res["status"] == "skipped" and res["registry_pruned"] == n_dead)
            ok &= check("cleanup_orphans: alive, foreign & file rusak tak disentuh",
                        left == {"m-e2e-1200-a11e", "m-e2e-1200-f0e1"}
                        and (mod.JOB_REGISTRY / "m-e2e-1200-a11e" / "rusak.json").exists())
            ok &= check("cleanup_orphans: folder job yang jadi kosong ikut dihapus",
                        sorted(d.name for d in mod.JOB_REGISTRY.iterdir())
                        == ["m-e2e-1200-a11e", "m-e2e-1200-f0e1"])
            ok &= check("cleanup_orphans: sapuan kedua tak membuang apa-apa",
                        mod.cleanup_orphans()["registry_pruned"] == 0)
    finally:
        mod.JOB_REGISTRY, mod.subprocess.run, mod.docker_available, mod.WARM_DIR = saved
    return ok



def test_combined_with_scenarios():
    """Lapis 2 + 5 dalam satu container (`--with-scenarios`, run_one_version_with_scenarios):
    urutan install -> snapshot-db L5 -> phpstan -> residu -> skenario; hasil Lapis 2 sama dgn run
    mandiri atas output shell yang sama; penjaga & jalur galat tak menilai skenario di atas
    keadaan yang berbeda dari run Lapis 5 mandiri."""
    import subprocess as _sp
    ok = True
    ok &= check("INNER_SH = INSTALL_BLOCK_SH + bagian phpstan (pemisahan tak mengubah run mandiri)",
                mod.INNER_SH == mod.INSTALL_BLOCK_SH + mod._PHPSTAN_BODY
                and mod.PHPSTAN_SH.startswith("cd /var/www/html")
                and mod.PHPSTAN_SH.endswith(mod._PHPSTAN_BODY))
    ok &= check("penjaga residu: canary basename tersulih, baseline dipulihkan dari source",
                mod.CANARY_BASENAME in mod.PHPSTAN_RESIDUE_SH
                and "__PSM_CANARY_BASENAME__" not in mod.PHPSTAN_RESIDUE_SH
                and "phpstan-baseline.neon" in mod.PHPSTAN_RESIDUE_SH)
    scen = mod.scenario_module()
    ok &= check("scenario_module: fl ps-scenario-run = modul INI (fase/RUN_ID/log yang sama)",
                scen.fl.RUN_ID == mod.RUN_ID and scen.fl._exec is mod._exec
                and scen.fl.phase is mod.phase)
    spec_ok = {"name": "a", "given": [], "when": "none",
               "then": [{"query": "SELECT 1", "expect": "1"}], "source": "a.json"}
    install_out = "PSM_INSTALL_OK\n"
    phpstan_out = ("PSM_PHPSTAN_GEN=1\nPSM_PHPSTAN_JSON_START\n" + PHPSTAN_JSON
                   + "\nPSM_PHPSTAN_JSON_END\n")
    names = ("compose_available", "image_present", "wait_healthy", "_exec", "_teardown",
             "_bring_up_compose", "_bring_up_manual", "_logs")
    saved = {n: getattr(mod, n) for n in names}

    def run(*, install=install_out, residue="PSM_RESIDUE_OK", phpstan_timeout=False,
            scenarios=(spec_ok,), healthy=True, bring_err=None, snap_ok=True,
            phpstan_out=phpstan_out, sharded=False):
        calls = []

        def fake_exec(session, env, inner, timeout):
            if inner == mod.INSTALL_BLOCK_SH:
                calls.append("install")
                return _sp.CompletedProcess([], 0, install, "")
            if inner == mod.PHPSTAN_SH:
                calls.append("phpstan")
                if phpstan_timeout:
                    raise _sp.TimeoutExpired("x", timeout)
                return _sp.CompletedProcess([], 0, phpstan_out, "")
            if inner == mod.INNER_SH:
                calls.append("inner")
                return _sp.CompletedProcess([], 0, install_out + phpstan_out, "")
            if inner == mod.PHPSTAN_RESIDUE_SH:
                calls.append("residue")
                return _sp.CompletedProcess([], 0, residue + "\n", "")
            if "$MYSQLDUMP --single-transaction" in inner:
                calls.append("snapshot")
                return _sp.CompletedProcess([], 0 if snap_ok else 1, "", "")
            if 'printf "%s" "$DBX"' in inner:
                return _sp.CompletedProcess([], 0, "ps_", "")
            if "$MYSQL -N -B" in inner:
                calls.append("then")
                return _sp.CompletedProcess([], 0, "1\n", "")
            if "$MYSQL <" in inner:
                calls.append("restore")
            return _sp.CompletedProcess([], 0, "", "")
        mod.compose_available = lambda: True
        mod.image_present = lambda ref: True
        mod.wait_healthy = lambda c, t, poll=3.0: (healthy, "healthy" if healthy else "unhealthy")
        mod._exec = fake_exec
        mod._teardown = lambda sess: calls.append("teardown")
        mod._logs = lambda c: "log"
        sess = {"mode": "compose", "ps_container": "c", "compose_file": "/x", "project": "p"}
        mod._bring_up_compose = lambda *a, **k: (None if bring_err else sess, bring_err)
        kw = dict(orchestrator="compose", db_image="db", ps_domain="localhost:8000",
                  startup_timeout=1, op_timeout=5, allow_pull=False)
        with tempfile.TemporaryDirectory() as td:
            res, sres = mod.run_one_version_with_scenarios(Path(td), "m", "9.1", "9.1.4-nginx",
                                                           scen, list(scenarios), **kw,
                                                           sharded=sharded)
            calls.append("|")
            solo = mod.run_one_version(Path(td), "m", "9.1", "9.1.4-nginx", **kw)
        return res, sres, solo, calls

    try:
        res, sres, solo, calls = run()
        order = calls[:calls.index("|")]
        ok &= check("gabungan: urutan install -> snapshot -> phpstan -> residu -> restore+then "
                    "-> teardown", [c for c in order if c != "restore"][:4]
                    == ["install", "snapshot", "phpstan", "residue"]
                    and order.index("restore") > order.index("residue")
                    and order[-1] == "teardown" and order.count("teardown") == 1)
        ok &= check("gabungan: hasil Lapis 2 = run mandiri atas output shell yang sama",
                    {k: v for k, v in res.items()} == {k: v for k, v in solo.items()})
        ok &= check("gabungan: hasil Lapis 5 berbentuk run mandiri (pass, konklusif, install "
                    "ok/no_console, db_prefix, satu skenario)",
                    sres["pass"] is True and sres["conclusive"] is True
                    and sres["install"] == {"ok": True, "no_console": False}
                    and sres["db_prefix"] == "ps_" and len(sres["scenarios"]) == 1
                    and sres["errors"] == [] and sres["orchestrator"] == "compose")
        res, sres, _solo, calls = run(scenarios=())
        ok &= check("tanpa skenario: Lapis 2 lewat jalur mandiri (INNER_SH), Lapis 5 = galat "
                    "'tak punya tests/scenarios'",
                    calls[0] == "inner" and "snapshot" not in calls
                    and sres["errors"] == [scen.NO_SCENARIOS_ERROR] and sres["conclusive"] is False)
        res, sres, _solo, calls = run(install="PSM_INSTALL_FAIL\n")
        order = calls[:calls.index("|")]
        ok &= check("install gagal: phpstan tetap jalan (Lapis 2 seperti mandiri), tanpa snapshot "
                    "& skenario, Lapis 5 galat install",
                    "phpstan" in order and "snapshot" not in order and "then" not in order
                    and res["install"]["ok"] is False and sres["install"]["ok"] is False
                    and "install module gagal — skenario tak bisa dinilai" in sres["errors"])
        res, sres, _solo, calls = run(residue="PSM_RESIDUE_FAIL")
        ok &= check("penjaga residu gagal: skenario TAK dijalankan, Lapis 5 galat (tak konklusif)",
                    "then" not in calls[:calls.index("|")] and sres["conclusive"] is False
                    and any("sisa phpstan" in e for e in sres["errors"]))
        res, sres, _solo, calls = run(phpstan_out=phpstan_out.replace("PSM_PHPSTAN_GEN=1",
                                                                      "PSM_PHPSTAN_GEN=0"))
        ok &= check("phpstan error memblok (neon module): skenario dilewati, Lapis 5 tak konklusif "
                    "menyebut jumlah error; Lapis 2 tetap dinilai",
                    "then" not in calls[:calls.index("|")] and "residue" not in calls[:calls.index("|")]
                    and res["coding_standard"]["errors"] == 2 and res["pass"] is False
                    and sres["conclusive"] is False
                    and any("2 error phpstan" in e for e in sres["errors"]))
        res, sres, _solo, calls = run(phpstan_out=phpstan_out.replace("PSM_PHPSTAN_GEN=1",
                                                                      "PSM_PHPSTAN_GEN=0"),
                                      sharded=True)
        ok &= check("phpstan error memblok TAPI bershard: skenario tetap jalan (shard lain jalan "
                    "penuh; melewati bagian ini tak menghemat waktu), Lapis 2 tetap gagal",
                    "then" in calls[:calls.index("|")] and res["pass"] is False
                    and res["coding_standard"]["errors"] == 2
                    and not any("error phpstan" in e for e in sres["errors"]))
        res, sres, _solo, calls = run(phpstan_timeout=True)
        ok &= check("phpstan timeout: Lapis 2 galat timeout, skenario tak jalan di container itu",
                    "then" not in calls[:calls.index("|")]
                    and any("timeout" in e for e in res["errors"])
                    and any("phpstan melewati batas waktu" in e for e in sres["errors"]))
        res, sres, _solo, calls = run(snap_ok=False)
        ok &= check("snapshot gagal: phpstan tetap jalan, skenario tidak, galat snapshot di Lapis 5",
                    "phpstan" in calls and "then" not in calls[:calls.index("|")]
                    and any("tanpa snapshot" in e for e in sres["errors"]))
        res, sres, _solo, _calls = run(healthy=False)
        ok &= check("tak healthy: galat di kedua lapis, tanpa install",
                    "install" not in _calls and res["errors"] and sres["errors"]
                    and "degrade jujur" in sres["errors"][0])
        res, sres, _solo, _calls = run(bring_err="bring-up boom")
        ok &= check("bring-up gagal: galat yang sama di kedua lapis",
                    res["errors"] == ["bring-up boom"] and sres["errors"] == ["bring-up boom"])
    finally:
        for n, v in saved.items():
            setattr(mod, n, v)

    # CLI: --with-scenarios tanpa -o = exit 2; Docker absen = payload skip Lapis 5 ditulis juga
    import contextlib as _cl
    import io as _io
    import signal as _sig
    saved2 = (sys.argv[:], mod.docker_available, mod.JOB_REGISTRY, dict(mod._JOB))
    with tempfile.TemporaryDirectory() as td:
        m = Path(td) / "m"
        (m / "tests" / "scenarios").mkdir(parents=True)
        (m / "tests" / "scenarios" / "a.json").write_text(
            json.dumps({k: v for k, v in spec_ok.items() if k != "source"}), encoding="utf-8")
        try:
            mod.JOB_REGISTRY = Path(td) / "jobs"
            mod.docker_available = lambda: False
            sys.argv = ["ps-flashlight-run.py", str(m), "--versions", "9.1",
                        "--with-scenarios", str(Path(td) / "s.json")]
            with _cl.redirect_stderr(_io.StringIO()) as err, _cl.redirect_stdout(_io.StringIO()):
                rc = mod.main()
            ok &= check("--with-scenarios tanpa -o -> exit 2", rc == 2
                        and "--with-scenarios" in err.getvalue())
            sys.argv = ["ps-flashlight-run.py", str(m), "--versions", "9.1", "-o",
                        str(Path(td) / "f.json"), "--with-scenarios", str(Path(td) / "s.json")]
            with _cl.redirect_stderr(_io.StringIO()), _cl.redirect_stdout(_io.StringIO()):
                rc = mod.main()
            sp = json.loads((Path(td) / "s.json").read_text())
            fp = json.loads((Path(td) / "f.json").read_text())
            ok &= check("Docker absen: exit 0, kedua payload skip — Lapis 5 berbentuk "
                        "ps-scenario-run (layer, scenario_sources, reason)",
                        rc == 0 and fp["status"] == "skipped" and sp["status"] == "skipped"
                        and sp["layer"] == "scenario" and sp["scenario_sources"] == ["a.json"]
                        and sp["reason"] == "Docker tidak tersedia" and sp["versions"] == {})
            only = Path(td) / "only.json"
            only.write_text('["a.json"]', encoding="utf-8")
            sys.argv = ["ps-flashlight-run.py", str(m), "--versions", "9.1", "-o",
                        str(Path(td) / "f.json"), "--scenario-only-file", str(only)]
            with _cl.redirect_stderr(_io.StringIO()) as err, _cl.redirect_stdout(_io.StringIO()):
                rc = mod.main()
            ok &= check("--scenario-only-file tanpa --with-scenarios -> exit 2", rc == 2
                        and "--scenario-only-file" in err.getvalue())
            only.write_text("[]", encoding="utf-8")
            sys.argv = ["ps-flashlight-run.py", str(m), "--versions", "9.1", "-o",
                        str(Path(td) / "f.json"), "--with-scenarios", str(Path(td) / "s.json"),
                        "--scenario-only-file", str(only)]
            with _cl.redirect_stderr(_io.StringIO()) as err, _cl.redirect_stdout(_io.StringIO()):
                rc = mod.main()
            ok &= check("--scenario-only-file list kosong -> exit 2", rc == 2
                        and "only-file" in err.getvalue())
            # Kabel `sharded`: --scenario-shard k/n (n>1) -> run_one_version_with_scenarios
            # tahu ada shard lain (AQ: skenario tak dilewati saat phpstan gagal).
            seen = []
            real_one = mod.run_one_version_with_scenarios

            def fake_one(*a, sharded=False, **k):
                seen.append(sharded)
                return ({"pass": True}, {"pass": True})
            mod.docker_available = lambda: True
            mod.run_one_version_with_scenarios = fake_one
            try:
                for shard_arg in ("0/3", "0/1", None):
                    sys.argv = ["ps-flashlight-run.py", str(m), "--versions", "9.1", "-o",
                                str(Path(td) / "f.json"), "--with-scenarios",
                                str(Path(td) / "s.json")]
                    if shard_arg:
                        sys.argv += ["--scenario-shard", shard_arg]
                    with _cl.redirect_stderr(_io.StringIO()), _cl.redirect_stdout(_io.StringIO()):
                        mod.main()
            finally:
                mod.run_one_version_with_scenarios = real_one
            ok &= check("CLI: --scenario-shard 0/3 -> sharded True; 0/1 / tanpa shard -> False",
                        seen == [True, False, False])
        finally:
            sys.argv[:], mod.docker_available, mod.JOB_REGISTRY = saved2[0], saved2[1], saved2[2]
            mod._JOB.clear()
            mod._JOB.update(saved2[3])
            _sig.signal(_sig.SIGTERM, _sig.SIG_DFL)
    return ok

def test_container_limits():
    """Memory/CPU limits on both bring-up paths, config override, and the OOM notice."""
    import contextlib as _cl
    import io as _io
    import subprocess
    import tempfile
    ok = True
    print("\n[container limits]")
    saved_limits = {svc: dict(v) for svc, v in mod.CONTAINER_LIMITS.items()}
    saved_run = mod.subprocess.run
    saved_fn = {n: getattr(mod, n) for n in ("wait_healthy",)}

    def restore_limits():
        for svc, v in saved_limits.items():
            mod.CONTAINER_LIMITS[svc] = dict(v)

    def service_block(yml, name):
        """Lines of one compose service (from `  <name>:` to the next 2-space key)."""
        lines, on = [], False
        for ln in yml.splitlines():
            if ln.startswith("  ") and not ln.startswith("   ") or not ln.startswith(" "):
                on = ln.strip() == f"{name}:"
                continue
            if on:
                lines.append(ln.strip())
        return lines

    try:
        ok &= check("defaults: ps 2g / 2 cpus, db 1g / 1 cpu, browser 4g / 2 cpus",
                    mod.DEFAULT_CONTAINER_LIMITS == {"ps": {"memory": "2g", "cpus": "2"},
                                                     "db": {"memory": "1g", "cpus": "1"},
                                                     "browser": {"memory": "4g", "cpus": "2"}}
                    and mod.CONTAINER_LIMITS == mod.DEFAULT_CONTAINER_LIMITS)

        # compose: each service carries ITS limits, swap pinned to memory
        yml = mod._compose_file_text("mariadb:lts", "img:9.1", "localhost:8000", "/x/mod")
        ok &= check("compose: db gets mem_limit/memswap_limit 1g and cpus 1",
                    all(x in service_block(yml, "db")
                        for x in ("mem_limit: 1g", "memswap_limit: 1g", "cpus: 1")))
        ok &= check("compose: ps gets mem_limit/memswap_limit 2g and cpus 2",
                    all(x in service_block(yml, "ps")
                        for x in ("mem_limit: 2g", "memswap_limit: 2g", "cpus: 2")))
        ok &= check("compose: the two services do not share one limit",
                    "mem_limit: 2g" not in service_block(yml, "db")
                    and "mem_limit: 1g" not in service_block(yml, "ps"))

        # manual: the same limits as docker run flags, on the right container
        runs = []
        mod.subprocess.run = lambda cmd, **kw: (runs.append(list(cmd)),
                                                subprocess.CompletedProcess(cmd, 0, "", ""))[1]
        mod.wait_healthy = lambda c, t, poll=3.0: (True, "healthy")
        mod._bring_up_manual_inner("/x/mod", "img:9.1", "mariadb:lts", "localhost:8000", 1)
        by_image = {r[-1]: r for r in runs if r[:2] == ["docker", "run"]}

        def flag(run, name):
            return run[run.index(name) + 1] if name in run else None
        db_run, ps_run = by_image.get("mariadb:lts", []), by_image.get("img:9.1", [])
        ok &= check("manual: db run has --memory 1g --memory-swap 1g --cpus 1",
                    (flag(db_run, "--memory"), flag(db_run, "--memory-swap"), flag(db_run, "--cpus"))
                    == ("1g", "1g", "1"))
        ok &= check("manual: ps run has --memory 2g --memory-swap 2g --cpus 2",
                    (flag(ps_run, "--memory"), flag(ps_run, "--memory-swap"), flag(ps_run, "--cpus"))
                    == ("2g", "2g", "2"))

        # config override; absent keys keep their value; empty and 0 lift the limit
        mod.set_container_limits({"psm_flashlight_ps_memory": "3G", "psm_flashlight_db_cpus": "1.5",
                                  "psm_e2e_browser_memory": "6g", "unrelated": "x"})
        ok &= check("config: given keys applied (memory lower-cased), others untouched",
                    mod.CONTAINER_LIMITS == {"ps": {"memory": "3g", "cpus": "2"},
                                             "db": {"memory": "1g", "cpus": "1.5"},
                                             "browser": {"memory": "6g", "cpus": "2"}})
        mod.set_container_limits({"psm_flashlight_ps_memory": "", "psm_flashlight_ps_cpus": "0"})
        yml_free = mod._compose_file_text("db", "img", "localhost:8000", "/m")
        ok &= check("config: empty / 0 = no limit on that service, the other keeps its own",
                    mod._limit_flags("ps") == []
                    and not any(x.startswith(("mem_limit", "memswap_limit", "cpus"))
                                for x in service_block(yml_free, "ps"))
                    and mod._limit_flags("db") == ["--memory", "1g", "--memory-swap", "1g",
                                                    "--cpus", "1.5"])
        restore_limits()

        # bad values are refused, and a refused config changes nothing
        bad = {"memory without unit": {"psm_flashlight_ps_memory": "2"},
               "memory with words": {"psm_flashlight_db_memory": "2 gb"},
               "negative memory": {"psm_flashlight_ps_memory": "-1g"},
               "cpus not a number": {"psm_flashlight_ps_cpus": "two"},
               "one bad key among good ones": {"psm_flashlight_db_memory": "4g",
                                               "psm_flashlight_db_cpus": "x"}}
        for name, cfg in bad.items():
            raised = False
            try:
                mod.set_container_limits(cfg)
            except mod.CellConfigError:
                raised = True
            ok &= check(f"config refused: {name} (and nothing applied)",
                        raised and mod.CONTAINER_LIMITS == mod.DEFAULT_CONTAINER_LIMITS)

        # --config carries the limits into a script run; a bad value is exit 2
        import argparse
        with tempfile.TemporaryDirectory() as td:
            cfgp = Path(td) / "cfg.json"
            cfgp.write_text(json.dumps({"psm_flashlight_ps_memory": "4g"}), encoding="utf-8")
            ap = argparse.ArgumentParser()
            mod.apply_config_file(ap.parse_args([]), ap, str(cfgp))
            ok &= check("--config: limit key reaches CONTAINER_LIMITS",
                        mod.CONTAINER_LIMITS["ps"]["memory"] == "4g")
            restore_limits()
            cfgp.write_text(json.dumps({"psm_flashlight_ps_memory": "banyak"}), encoding="utf-8")
            code, err = None, _io.StringIO()
            try:
                with _cl.redirect_stderr(err):
                    mod.apply_config_file(ap.parse_args([]), ap, str(cfgp))
            except SystemExit as e:
                code = e.code
            ok &= check("--config: bad limit -> exit 2 naming the key",
                        code == 2 and "psm_flashlight_ps_memory" in err.getvalue())

        # OOM notice: read before removal, named in the teardown phase and on stderr
        def fake_oom(cmd, **kw):
            out = "/x-ps-1 true\n/x-db-1 false\n" if cmd[:2] == ["docker", "inspect"] else ""
            return subprocess.CompletedProcess(cmd, 0, out, "")
        mod.subprocess.run = fake_oom
        ok &= check("oom: only the service whose container was hit is named",
                    mod._oom_services({"mode": "manual", "ps_container": "x-ps-1", "db": "x-db-1"})
                    == ["ps"])
        err = _io.StringIO()
        with _cl.redirect_stderr(err):
            mod._teardown({"mode": "manual", "ps_container": "x-ps-1", "db": "x-db-1"})
        ok &= check("oom: teardown warns on stderr and names the setting to raise",
                    "psm_flashlight_ps_memory" in err.getvalue()
                    and "psm_flashlight_db_memory" not in err.getvalue())

        def boom(cmd, **kw):
            if cmd[:2] == ["docker", "inspect"]:
                raise subprocess.TimeoutExpired(cmd, 1)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        mod.subprocess.run = boom
        ok &= check("oom: a hanging docker inspect reads as 'none', teardown still runs",
                    mod._oom_services({"mode": "manual", "ps_container": "a", "db": "b"}) == [])
    finally:
        restore_limits()
        mod.subprocess.run = saved_run
        for n, v in saved_fn.items():
            setattr(mod, n, v)
    return ok


if __name__ == "__main__":
    sys.exit(main())
