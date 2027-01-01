#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test untuk ps-run-layer.py — orkestrator lapis mahal multi-versi.

Fokus kontrak: (1) hanya lapis yang memang per-versi diterima, static/adversarial ditolak
dengan sebabnya; (2) flag milik skrip ini tak boleh datang dari passthrough — TERMASUK bentuk
menempel `-o/path` dan singkatan awalan, yang pernah lolos lalu MENIMPA file lapis lain;
(3) nama file lapis DITURUNKAN dari (folder laporan, module, lapis), tak bisa diketik;
(4) folder screenshot distempel SEKALI dan semua anak menerima yang sama; (5) versi tanpa
bukti per-versi DIHILANGKAN dan disebut, tak pernah dikarang jadi vonis; (6) exit code
mengikuti kontrak keluarga — lapis yang memang tak tersedia = exit 0 seperti run serial,
bukan vonis gagal; (7) kegagalan pasca-spawn MEMPERTAHANKAN bukti per-versi untuk diagnosis.

Jalur CLI diuji penuh dengan ANAK PALSU (injeksi `_spawn`) — bukan cuma fungsi murninya,
karena jalur CLI tanpa cakupan sudah tiga kali meloloskan kode yang salah di skill ini.
Jalankan: uv run scripts/tests/test-ps-run-layer.py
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
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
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

MOD_PATH = SCRIPTS / "ps-run-layer.py"
spec = importlib.util.spec_from_file_location("ps_run_layer", MOD_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


SESSION = "abcdefghij012345"


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


def _raises(fn, *a):
    try:
        fn(*a)
        return False
    except ValueError:
        return True


def _out_of(cmd):
    return cmd[cmd.index("-o") + 1]


def _ver_of(cmd):
    return cmd[cmd.index("--versions") + 1]


class FakeChildren:
    """Anak palsu: menulis payload lapis ke -o dan mengembalikan exit code yang diminta.

    Merekam tiap perintah supaya test bisa memeriksa apa yang SEBENARNYA diterima anak —
    itu satu-satunya cara membuktikan folder screenshot dibagi, bukan cuma dihitung benar.
    """

    def __init__(self, payload_for=None, code_for=None):
        self.cmds = []
        self.payload_for = payload_for or (lambda ver: {
            "module": "m", "e2e_available": True, "status": "ran", "pass": True,
            "versions": {ver: {"pass": True, "findings": [], "authored_assertions": 1}}})
        self.code_for = code_for or (lambda ver: 0)

    def __call__(self, cmd):
        self.cmds.append(list(cmd))
        ver = _ver_of(cmd)
        payload = self.payload_for(ver)
        if payload is not None:
            Path(_out_of(cmd)).write_text(json.dumps(payload), encoding="utf-8")
        return self.code_for(ver)

    def extra_of(self, flag):
        return [c[c.index(flag) + 1] if flag in c else None for c in self.cmds]


def _no_cleanup():
    return {"mode": "cleanup-orphans", "status": "ran", "removed": [], "skipped": [], "errors": []}


class _EmptyDir:
    """Pengganti WARM_DIR yang tak pernah dibuat (iterdir kosong, path apa pun tak ada)."""

    def iterdir(self):
        return iter(())

    def glob(self, pattern):
        return iter(())

    def __truediv__(self, other):
        return Path("/nonexistent-psm-warm") / other


def _no_keeper(cmd, stderr):
    raise AssertionError("keeper Popen tak diharapkan di test ini")


def _no_stop(job_id, *a, **k):
    return {"mode": "stop-job", "job": job_id, "status": "not-found"}


def _run_full(argv, fake, docker=True, *, usage=None, cleanup=None, seed=None, keeper=None,
              stop=None, health=None, liveness=None, warm_seed=None, after=None):
    """Jalankan main() dengan anak palsu & Docker di-stub. Return (exit_code, stderr, stdout).

    stderr ikut dikembalikan karena beberapa gerbang menghasilkan exit code yang SAMA lewat
    jalur berbeda (lapis serial vs lapis tak dikenal; gerbang bentuk vs raise merge), jadi
    exit code saja tak membuktikan gerbang yang dimaksud yang menyala. stdout memikul baris
    output JSON Lapis 4.

    Tak pernah menyentuh daemon Docker maupun registry `/tmp/psm-jobs` asli: hitungan slot
    (`usage`, default daemon kosong) dan `--cleanup-orphans` (`cleanup`) di-stub; JOB_REGISTRY
    dan LOCK_DIR menunjuk folder temp BARU per panggilan (`seed(registry_dir)` boleh mengisinya
    dulu); SLOT_POLL & PROGRESS_HEARTBEAT dikecilkan.

    Warm (CAP-5): WARM_DIR ikut dialihkan ke folder temp itu (`warm_seed(warm_dir)` boleh
    mengisinya); Popen keeper (`keeper`, default: gagal keras), `fl.stop_job` (`stop`, default
    no-op `not-found` — tak pernah menyentuh daemon), `fl._health_status` (`health`, default
    `healthy`) dan helper liveness (`liveness`, default asli) di-stub; KEEPER_WAIT_TICK,
    WARM_STOP_SETTLE dan JOB_STOP_GRACE dikecilkan. `after(warm_dir)` dipanggil sesudah main()
    selagi folder temp & pengalihan masih ada (untuk memeriksa sisa direktori warm / registry).
    """
    fl = mod.flashlight()
    saved = (mod._spawn, fl.docker_available, fl.daemon_slot_usage, fl.cleanup_orphans,
             fl.JOB_REGISTRY, fl.LOCK_DIR, mod.SLOT_POLL, fl.PROGRESS_HEARTBEAT)
    saved_warm = (fl.WARM_DIR, fl.stop_job, fl._health_status, mod._keeper_popen,
                  mod.keeper_liveness, mod.KEEPER_WAIT_TICK, mod.WARM_STOP_SETTLE,
                  fl.JOB_STOP_GRACE)
    reg_tmp = tempfile.mkdtemp(prefix="psm-test-reg-")
    mod._spawn = fake
    fl.docker_available = lambda: docker
    fl.daemon_slot_usage = usage or (lambda: (0, [], None))
    fl.cleanup_orphans = cleanup or _no_cleanup
    fl.JOB_REGISTRY = Path(reg_tmp) / "psm-jobs"
    fl.LOCK_DIR = Path(reg_tmp) / "psm-locks"
    mod.SLOT_POLL = 0.02
    fl.PROGRESS_HEARTBEAT = 0.02
    fl.WARM_DIR = Path(reg_tmp) / "psm-warm"
    fl.stop_job = stop or _no_stop
    fl._health_status = health or (lambda container: "healthy")
    mod._keeper_popen = keeper or _no_keeper
    if liveness is not None:
        mod.keeper_liveness = liveness
    mod.KEEPER_WAIT_TICK = 0.02
    mod.WARM_STOP_SETTLE = 0.5
    fl.JOB_STOP_GRACE = 3
    if seed:
        seed(fl.JOB_REGISTRY)
    if warm_seed:
        warm_seed(fl.WARM_DIR)
    buf, out = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(out):
            rc = mod.main(argv)
        if after:
            after(fl.WARM_DIR if fl.WARM_DIR.is_dir() else _EmptyDir())
    finally:
        (mod._spawn, fl.docker_available, fl.daemon_slot_usage, fl.cleanup_orphans,
         fl.JOB_REGISTRY, fl.LOCK_DIR, mod.SLOT_POLL, fl.PROGRESS_HEARTBEAT) = saved
        (fl.WARM_DIR, fl.stop_job, fl._health_status, mod._keeper_popen,
         mod.keeper_liveness, mod.KEEPER_WAIT_TICK, mod.WARM_STOP_SETTLE,
         fl.JOB_STOP_GRACE) = saved_warm
        import shutil as _sh0
        _sh0.rmtree(reg_tmp, ignore_errors=True)
    kept = re.search(r"DIPERTAHANKAN untuk diagnosis: (\S+)", buf.getvalue())
    if kept and "/psm-layer-" in kept.group(1) and Path(kept.group(1)).is_dir() \
            and any(a == "e2e" for a in argv):
        import shutil as _sh
        _sh.rmtree(kept.group(1), ignore_errors=True)  # test e2e: tak meninggalkan sampah /tmp
    return rc, buf.getvalue(), out.getvalue()


def _run_main(argv, fake):
    rc, err, _out = _run_full(argv, fake)
    return rc, err


def _mod_dir(tmp, name="mymod"):
    d = Path(tmp) / name
    d.mkdir(parents=True, exist_ok=True)
    return str(d)


def test_pure():
    ok = True
    ok &= check("parse_versions memangkas spasi & membuang kosong",
                mod.parse_versions(" 1.7.8 , 8.1 ,, ") == ["1.7.8", "8.1"])
    ok &= check("parse_versions atas string kosong -> []", mod.parse_versions("") == [])
    # Duplikat = dua anak menulis file bukti yang sama & mem-boot container ber-nama sama.
    ok &= check("parse_versions membuang duplikat (bukan cuma kata di docstring)",
                mod.parse_versions("9.1,9.1,8.1,9.1") == ["9.1", "8.1"])

    ok &= check("reserved: --versions di passthrough terdeteksi",
                mod.reserved_in_passthrough(["--tag-map", "x", "--versions", "9.1"]) == ["--versions"])
    ok &= check("reserved: bentuk --output=… terdeteksi",
                mod.reserved_in_passthrough(["--output=/tmp/x.json"]) == ["--output"])
    # Bentuk MENEMPEL: argparse anak menerimanya, dan ia pernah lolos gerbang lalu menimpa
    # file lapis lain di folder laporan.
    ok &= check("reserved: bentuk menempel -o/path terdeteksi",
                mod.reserved_in_passthrough(["-o/tmp/lain.json"]) == ["-o"])
    ok &= check("reserved: singkatan awalan --version terdeteksi",
                mod.reserved_in_passthrough(["--version", "8.1"]) == ["--versions"])
    ok &= check("reserved: singkatan awalan --outp= terdeteksi",
                mod.reserved_in_passthrough(["--outp=/tmp/x.json"]) == ["--output"])
    ok &= check("reserved: flag lapis biasa lolos",
                mod.reserved_in_passthrough(
                    ["--tag-map", "9.1=9.1.4-nginx", "--extra-tag-map", "8.1=8.1.7",
                     "--orchestrator", "compose", "--headed", "--startup-timeout", "60",
                     "--allow-image-pull", "--screenshot-dir", "/s", "--verbose"]) == [])
    # Slice CAP-2: --config diteruskan skrip ini sendiri, engine tiap versi dipilih di sini.
    ok &= check("reserved: --config/--browsers/--engines (juga bentuk =) tak boleh di passthrough",
                mod.reserved_in_passthrough(["--config", "c.json"]) == ["--config"]
                and mod.reserved_in_passthrough(["--browsers=chromium"]) == ["--browsers"]
                and mod.reserved_in_passthrough(["--engines", "firefox"]) == ["--engines"])
    ok &= check("reserved: singkatan awalan >= 4 karakter atas SELURUH tuple",
                mod.reserved_in_passthrough(["--conf", "c"]) == ["--config"]
                and mod.reserved_in_passthrough(["--brow=x"]) == ["--browsers"]
                and mod.reserved_in_passthrough(["--eng", "x"]) == ["--engines"]
                and mod.reserved_in_passthrough(["--clean"]) == ["--cleanup-orphans"]
                and mod.reserved_in_passthrough(["--stop", "j"]) == ["--stop-job"]
                and mod.reserved_in_passthrough(["--list"]) == ["--list-jobs"])

    rest, base = mod.split_screenshot_dir(["--a", "1", "--screenshot-dir", "/s", "--b", "2"])
    ok &= check("split_screenshot_dir bentuk terpisah", (rest, base) == (["--a", "1", "--b", "2"], "/s"))
    rest2, base2 = mod.split_screenshot_dir(["--screenshot-dir=/s2", "--c"])
    ok &= check("split_screenshot_dir bentuk =", (rest2, base2) == (["--c"], "/s2"))
    rest3, base3 = mod.split_screenshot_dir(["--c"])
    ok &= check("split_screenshot_dir tanpa flag -> base None", (rest3, base3) == (["--c"], None))

    ok &= check("layer_file diturunkan dari (folder, module, lapis)",
                mod.layer_file("/rep", "/x/mymod", "e2e") == "/rep/mymod-e2e.json")
    ok &= check("layer_file: lapis beda -> file beda",
                mod.layer_file("/rep", "/x/mymod", "flashlight") == "/rep/mymod-flashlight.json")

    plan = mod.plan_children("/s/ps-e2e-run.py", "/m", ["9.1", "8.1"], "/tmp/x", ["--browsers", "chromium"])
    ok &= check("plan: satu anak per versi", [v for v, _c, _o in plan] == ["9.1", "8.1"])
    c0 = plan[0][1]
    ok &= check("plan: anak menerima SATU versi", _ver_of(c0) == "9.1")
    ok &= check("plan: -o per versi di direktori temp", _out_of(c0) == str(Path("/tmp/x") / "9.1.json"))
    ok &= check("plan: passthrough diteruskan apa adanya", c0[-2:] == ["--browsers", "chromium"])
    ok &= check("plan: module diteruskan sebagai argumen posisional", "/m" in c0)
    ok &= check("plan: tanpa progress -> tak ada --progress-file", "--progress-file" not in c0)

    # Log kemajuan anak: nama DITURUNKAN di reports dir (bukan folder temp bukti) supaya
    # pemanggil bisa memantau macet selagi run berjalan.
    planp = mod.plan_children("/s/ps-e2e-run.py", "/x/mymod", ["9.1", "8.1"], "/tmp/x",
                              ["--browsers", "chromium"], progress=("/rep", "e2e"))
    cp0, cp1 = planp[0][1], planp[1][1]
    ok &= check("plan: --progress-file per versi diturunkan di reports dir",
                cp0[cp0.index("--progress-file") + 1] == "/rep/mymod-e2e-9.1.progress.log"
                and cp1[cp1.index("--progress-file") + 1] == "/rep/mymod-e2e-8.1.progress.log")
    ok &= check("progress_file: bentuk <module>-<lapis>-<versi>.progress.log",
                mod.progress_file("/rep", "/x/mymod", "flashlight", "1.7.8")
                == "/rep/mymod-flashlight-1.7.8.progress.log")
    planj = mod.plan_children("/s/ps-e2e-run.py", "/x/mymod", ["9.1", "8.1"], "/tmp/x", [],
                              job_id="mymod-e2e-1204-abcd")
    ok &= check("plan: SEMUA anak berbagi satu --job-id (stop-job menghentikan pemanggilan ini)",
                all(c[c.index("--job-id") + 1] == "mymod-e2e-1204-abcd" for _v, c, _o in planj))
    ok &= check("reserved: --job-id/--stop-job/--list-jobs tak boleh di passthrough",
                set(mod.reserved_in_passthrough(["--job-id", "x", "--stop-job", "y", "--list-jobs"]))
                == {"--job-id", "--stop-job", "--list-jobs"}
                and mod.reserved_in_passthrough(["--job=x"]) == ["--job-id"])
    ok &= check("reserved: --progress-file (dan singkatannya) tak boleh di passthrough",
                mod.reserved_in_passthrough(["--progress-file", "/a"]) == ["--progress-file"]
                and mod.reserved_in_passthrough(["--progress=/a"]) == ["--progress-file"])
    return ok


def test_execute_and_collect():
    ok = True
    plan = [("9.1", ["uv", "--versions", "9.1", "-o", "/x/9.1.json"], "/x/9.1.json"),
            ("8.1", ["uv", "--versions", "8.1", "-o", "/x/8.1.json"], "/x/8.1.json")]
    ok &= check("execute mengembalikan exit code tiap versi",
                mod.execute(plan, jobs=2, runner=lambda cmd: 0) == {"9.1": 0, "8.1": 0})

    def boom(cmd):
        raise RuntimeError("runner meledak")
    ok &= check("runner meledak -> versi itu None, bukan crash orkestrator",
                mod.execute(plan, jobs=2, runner=boom) == {"9.1": None, "8.1": None})

    with tempfile.TemporaryDirectory() as tmp:
        p1 = Path(tmp) / "9.1.json"
        p1.write_text(json.dumps({"versions": {"9.1": {"pass": True}}}), encoding="utf-8")
        p2 = Path(tmp) / "8.1.json"
        pl = [("9.1", [], str(p1)), ("8.1", [], str(p2))]
        pairs, missing, rejected = mod.collect(pl, {"9.1": 0, "8.1": 0})
        ok &= check("collect: file ada -> pasangan (versi, payload)", [v for v, _p in pairs] == ["9.1"])
        ok &= check("collect: file tak ada -> missing", missing == ["8.1"])
        ok &= check("collect: tak ada yang ditolak", rejected == [])

        p2.write_text("{bukan json", encoding="utf-8")
        _p, missing_b, _r = mod.collect(pl, {"9.1": 0, "8.1": 0})
        ok &= check("collect: JSON rusak -> missing (bukti tak bisa dipercaya)", missing_b == ["8.1"])

        p2.write_text(json.dumps({"versions": {"7.0": {"pass": True}}}), encoding="utf-8")
        _p, _m, rej_stray = mod.collect(pl, {"9.1": 0, "8.1": 0})
        ok &= check("collect: anak melaporkan versi lain -> rejected",
                    len(rej_stray) == 1 and rej_stray[0][0] == "8.1")

        # Anak yang melewatkan lapis (Docker/Playwright absen) mengemit versions:{} lalu exit 0.
        # Kalau itu dihitung sukses, versinya lenyap dari file kanonik tanpa sepatah kata.
        p2.write_text(json.dumps({"status": "skipped", "reason": "Docker tidak tersedia",
                                  "versions": {}}), encoding="utf-8")
        pairs_e, missing_e, rej_e = mod.collect(pl, {"9.1": 0, "8.1": 0})
        ok &= check("collect: versions kosong -> MISSING (tak diam-diam dianggap sukses)",
                    missing_e == ["8.1"] and rej_e == [])
        ok &= check("collect: payload skip tetap dipakai (ia membawa alasannya)",
                    len(pairs_e) == 2)

        _p, _m, rej_2 = mod.collect(pl, {"9.1": 0, "8.1": 2})
        ok &= check("collect: anak exit 2 -> rejected (error input, bukan vonis)",
                    len(rej_2) == 1 and rej_2[0][0] == "8.1")
    return ok


def test_cli_gates():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren()

        for layer, why in (("static", "sekali di orkestrator"), ("adversarial", "satu reviewer")):
            rc, err = _run_main(["--layer", layer, "--module", m, "--versions", "9.1",
                                 "--reports-dir", rep], fake)
            ok &= check(f"lapis '{layer}' ditolak exit 2 dengan sebabnya", rc == 2 and why in err)
        rc_u, err_u = _run_main(["--layer", "ngawur", "--module", m, "--versions", "9.1",
                                 "--reports-dir", rep], fake)
        ok &= check("lapis tak dikenal -> exit 2 & pesannya beda dari lapis serial",
                    rc_u == 2 and "tak dikenal" in err_u)

        rc_v, err_v = _run_main(["--layer", "flashlight", "--module", m, "--versions", " , ",
                                 "--reports-dir", rep], fake)
        ok &= check("--versions kosong -> exit 2", rc_v == 2 and "kosong" in err_v)
        rc_n, err_n = _run_main(["--layer", "flashlight", "--module", m, "--reports-dir", rep],
                                fake)
        ok &= check("--versions absen (lapis selain e2e) -> exit 2", rc_n == 2 and "kosong" in err_n)
        rc_j, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--jobs", "0"], fake)
        ok &= check("--jobs 0 -> exit 2", rc_j == 2)

        rc_r, err_r = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                                 "--reports-dir", rep, "--", "--versions", "8.1"], fake)
        ok &= check("--versions di passthrough -> exit 2", rc_r == 2 and "--versions" in err_r)

        # Bentuk MENEMPEL pernah lolos gerbang, mengalihkan bukti anak keluar dari temp, dan
        # menimpa file lapis lain di folder laporan.
        korban = Path(rep) / "mymod-static.json"
        korban.write_text('{"module":"mymod","pass":true}', encoding="utf-8")
        rc_a, err_a = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                                 "--reports-dir", rep, "--", f"-o{korban}"], fake)
        ok &= check("bentuk menempel -o<path> di passthrough -> exit 2", rc_a == 2 and "-o" in err_a)
        ok &= check("file lapis lain TIDAK tertimpa",
                    json.loads(korban.read_text())["pass"] is True)
        ok &= check("gerbang menyala SEBELUM anak di-spawn", fake.cmds == [])

        for layer, sess in (("flashlight", []), ("e2e", ["--session", SESSION, "--tier", "0"])):
            rc_t, err_t = _run_main(["--layer", layer, "--module", m, "--versions", "9.1",
                                     "--reports-dir", "{project-root}/rep", *sess], fake)
            ok &= check(f"{layer}: token {{project-root}} di --reports-dir -> exit 2",
                        rc_t == 2 and "belum diresolve" in err_t)
            rc_t2, err_t2 = _run_main(["--layer", layer, "--module", m, "--versions", "9.1",
                                       "--reports-dir", rep, *sess, "--", "--screenshot-dir",
                                       "{project-root}/shots"], fake)
            ok &= check(f"{layer}: token {{project-root}} di --screenshot-dir -> exit 2",
                        rc_t2 == 2 and "belum diresolve" in err_t2)
        ok &= check("tak satu pun gerbang di atas men-spawn anak", fake.cmds == [])
    return ok


def test_output_is_derived():
    """Nama file lapis diturunkan, jadi bukti tak bisa mendarat di module/lapis lain."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        Path(rep).mkdir()
        modA, modB = _mod_dir(tmp, "modA"), _mod_dir(tmp, "modB")
        fake = FakeChildren()
        rc, _ = _run_main(["--layer", "scenario", "--module", modA, "--versions", "9.1",
                           "--reports-dir", rep], fake)
        ok &= check("run modA -> exit 0", rc == 0)
        ok &= check("bukti modA mendarat di modA-scenario.json",
                    (Path(rep) / "modA-scenario.json").is_file())
        ok &= check("tak ada file lapis modB yang tersentuh",
                    not (Path(rep) / "modB-scenario.json").exists())
        ok &= check("tak ada file lapis flashlight yang tersentuh",
                    not (Path(rep) / "modA-flashlight.json").exists())

        rc2, _ = _run_main(["--layer", "flashlight", "--module", modB, "--versions", "9.1",
                            "--reports-dir", rep], FakeChildren())
        ok &= check("run modB flashlight menulis file-nya sendiri",
                    rc2 == 0 and (Path(rep) / "modB-flashlight.json").is_file())
        ok &= check("file modA tetap utuh sesudahnya",
                    json.loads((Path(rep) / "modA-scenario.json").read_text())["module"] == "m")
    return ok


def test_cli_happy_and_degrade():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        shots = str(Path(tmp) / "shots")
        fake = FakeChildren()
        started = time.time()
        rc, _ = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep, "--jobs", "2",
                           "--", "--screenshot-dir", shots], fake)
        out = Path(rep) / "mymod-scenario.json"
        ok &= check("dua versi berbukti & lolos -> exit 0", rc == 0)
        ok &= check("file kanonik memuat kedua versi",
                    set(json.loads(out.read_text())["versions"]) == {"9.1", "8.1"})

        got = fake.extra_of("--screenshot-dir")
        ok &= check("kedua anak menerima folder screenshot yang SAMA",
                    len(set(got)) == 1 and got[0] is not None)
        ok &= check("folder itu sudah berstempel run-<ts>",
                    bool(re.match(r"^run-\d{8}-\d{6}$", Path(got[0]).name)))
        ok &= check("folder berstempel berada di bawah base yang diminta",
                    str(Path(got[0]).parent) == shots)
        # Komposisi nyata: nilai yang diterima anak dilewatkan ke run_shot_dir milik
        # ps-e2e-run — anak asli memanggilnya, jadi idempotensinya harus tahan di sini.
        ok &= check("anak asli tak akan menstempel ulang folder itu",
                    mod.e2e_module().run_shot_dir(got[0]) == got[0])

        stray = sorted(p.name for p in Path(rep).glob("*.json") if p.name != out.name)
        ok &= check("bukti per-versi tak menetap di folder laporan", stray == [])

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: None if ver == "8.1" else {
            "module": "m", "docker_available": True, "status": "ran", "pass": True,
            "versions": {ver: {"pass": True}}})
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                             "--reports-dir", rep], fake)
        ok &= check("versi tanpa bukti -> exit 1 dan DISEBUT", rc == 1 and "8.1" in err)
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("versi tanpa bukti dihilangkan, tak dikarang jadi vonis",
                    set(merged["versions"]) == {"9.1"})

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        # SEMUA anak melewatkan lapis (Docker absen) — bentuk & exit code harus mengikuti
        # run serial: degrade jujur, bukan vonis gagal di runner tanpa Docker.
        fake = FakeChildren(payload_for=lambda ver: {
            "module": "m", "docker_available": False, "status": "skipped",
            "reason": "Docker tidak tersedia — lewati uji flashlight.", "versions": {}})
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                             "--reports-dir", rep], fake)
        ok &= check("lapis tak tersedia sama sekali -> exit 0 (seperti run serial)", rc == 0)
        ok &= check("alasannya disebut, bukan exit senyap", "Docker tidak tersedia" in err)
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("file kanonik memakai bentuk skip, tak mengklaim pass",
                    merged.get("status") == "skipped" and "pass" not in merged)

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(code_for=lambda ver: 2 if ver == "8.1" else 0)
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                             "--reports-dir", rep], fake)
        ok &= check("anak menolak input -> exit 2, file kanonik tak ditulis",
                    rc == 2 and not (Path(rep) / "mymod-flashlight.json").exists())
        # Kegagalan pasca-spawn tak boleh membuang puluhan menit boot Docker.
        keep = re.search(r"DIPERTAHANKAN untuk diagnosis: (\S+)", err)
        ok &= check("bukti per-versi dipertahankan & pathnya disebut",
                    bool(keep) and Path(keep.group(1)).is_dir())
        if keep:
            ok &= check("bukti versi yang berhasil masih ada di sana",
                        (Path(keep.group(1)) / "9.1.json").is_file())
            import shutil as _sh
            _sh.rmtree(keep.group(1), ignore_errors=True)

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: {
            "module": "m", "docker_available": True, "status": "ran", "pass": True,
            "versions": {ver: {"pass": True, "findings": "bukan-list"}}})
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep], fake)
        ok &= check("bukti salah-bentuk -> exit 2 lewat gerbang bentuk (bukan lewat merge)",
                    rc == 2 and "gerbang bentuk" in err)
        ok &= check("bukti salah-bentuk tak jadi file kanonik",
                    not (Path(rep) / "mymod-flashlight.json").exists())
        k = re.search(r"DIPERTAHANKAN untuk diagnosis: (\S+)", err)
        if k:
            import shutil as _sh
            _sh.rmtree(k.group(1), ignore_errors=True)

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: {
            "module": "m", "docker_available": True, "status": "ran",
            "pass": ver == "9.1", "versions": {ver: {"pass": ver == "9.1"}}})
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep], fake)
        ok &= check("satu versi gagal -> exit 1 (pass=AND)", rc == 1)
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("kedua versi tetap dilaporkan", set(merged["versions"]) == {"9.1", "8.1"})
    return ok


def test_freshness_stamp():
    """mtime file lapis = saat run MULAI, bukan saat tulis.

    Gerbang kesegaran ps-plan-layers memakai mtime file lapis sebagai proksi "kapan bukti ini
    diproduksi". Run multi-versi bisa berjalan puluhan menit, jadi stempel waktu-tulis membuat
    source yang diedit DI TENGAH run terbaca lebih tua dari buktinya lalu dipakai ulang.
    Anak sengaja dibuat lambat supaya selisih tulis-vs-mulai lebih besar dari toleransi —
    tanpa itu test lolos walau stempelnya dicopot.
    """
    ok = True
    lag = 2.0
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)

        class SlowChild(FakeChildren):
            def __call__(self, cmd):
                time.sleep(lag)
                return super().__call__(cmd)

        started = time.time()
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                           "--reports-dir", rep], SlowChild())
        out = Path(rep) / "mymod-flashlight.json"
        elapsed = time.time() - started
        ok &= check("run selesai (kontrol)", rc == 0 and out.is_file())
        ok &= check(f"run benar-benar makan waktu >= {lag}s (kalau tidak, test ini hampa)",
                    elapsed >= lag)
        ok &= check("mtime file lapis dekat ke waktu MULAI, bukan waktu tulis",
                    out.stat().st_mtime < started + (lag / 2))
    return ok


def test_merge_rules():
    """Aturan penggabungan bukti per-versi (dulu skrip terpisah, kini milik konsumennya)."""
    ok = True
    a = {"e2e_available": True, "status": "ran", "pass": True, "browsers": ["chromium"],
         "scenario_notes": ["a"], "screenshot_dir": None, "reason": None,
         "versions": {"9.1": {"pass": True, "findings": []}}}
    b = {"e2e_available": True, "status": "ran", "pass": False, "browsers": ["firefox"],
         "scenario_notes": ["b"], "screenshot_dir": "/shots/run-x",
         "reason": "Docker tidak tersedia",
         "versions": {"8.1": {"pass": False, "findings": []}}}
    c = {"e2e_available": False, "status": "skipped", "pass": True, "browsers": ["chromium"],
         "scenario_notes": [], "versions": {}}

    mv = mod.merge_versions_field([a, b, c])
    ok &= check("union 3 payload -> 9.1 & 8.1 (skipped tak menyumbang)",
                set(mv.keys()) == {"9.1", "8.1"})
    ok &= check("urutan versi mengikuti kemunculan payload", list(mv.keys()) == ["9.1", "8.1"])

    top = mod.merge_toplevel([a, b, c], mv)
    ok &= check("pass = AND semua", top["pass"] is False)
    ok &= check("status 'ran' bila ada yang jalan", top["status"] == "ran")
    ok &= check("e2e_available OR", top["e2e_available"] is True)
    ok &= check("browsers di-union urut-stabil", top["browsers"] == ["chromium", "firefox"])
    ok &= check("scenario_notes di-union", top["scenario_notes"] == ["a", "b"])
    ok &= check("skalar null dilewati, nilai yang dilaporkan menang",
                top["reason"] == "Docker tidak tersedia")
    ok &= check("kunci union: null dilewati, hasilnya tetap daftar",
                top.get("screenshot_dir") == ["/shots/run-x"])

    ok &= check("duplikat versi identik -> sah, satu entri",
                list(mod.merge_versions_field([a, a]).keys()) == ["9.1"])
    ok &= check("versi bertumpuk isi beda -> raise ValueError",
                _raises(mod.merge_versions_field,
                        [a, {"versions": {"9.1": {"pass": False, "findings": []}}}]))
    return ok


def _merged_or_none(payloads):
    """merge_toplevel yang meledak -> None, supaya assertion bisa melaporkannya sbg FAIL.

    Tanpa ini regresi di kunci union menghentikan seluruh suite dengan traceback dan
    setiap test sesudahnya diam — kegagalan yang menyamar jadi 'cuma satu yang merah'.
    """
    try:
        return mod.merge_toplevel(payloads, mod.merge_versions_field(payloads))
    except ValueError:
        return None


def test_scalar_conflict():
    """Skalar berbeda antar bukti = konflik, BUKAN 'ambil yang pertama'.

    KECUALI kunci _UNION_KEYS: `screenshot_dir` distempel run-<ts> BARU tiap invokasi
    orkestrator, dan alur terdokumentasi mengonvergensikan versi satu per satu — jadi
    stempel berbeda adalah bukti SEHAT dari dua invokasi, bukan dua klaim bertentangan.
    Dulu ia raise di sini dan menjatuhkan gerbang rilis tanpa input yang bisa diperbaiki.
    """
    ok = True
    s1 = {"screenshot_dir": "/shots/run-A", "versions": {"9.1": {"pass": True}}}
    s2 = {"screenshot_dir": "/shots/run-B", "versions": {"8.1": {"pass": True}}}
    merged = _merged_or_none([s1, s2])
    ok &= check("dua screenshot_dir BERBEDA -> dikumpulkan, nol folder dibuang",
                merged is not None
                and merged["screenshot_dir"] == ["/shots/run-A", "/shots/run-B"])
    same = {"screenshot_dir": "/shots/run-A", "versions": {"8.1": {"pass": True}}}
    ok &= check("screenshot_dir sama -> satu entri, tak diduplikasi",
                mod.merge_toplevel([s1, same], mod.merge_versions_field([s1, same]))
                ["screenshot_dir"] == ["/shots/run-A"])
    ok &= check("screenshot_dir null tak jadi entri hampa",
                mod.merge_toplevel(
                    [{"screenshot_dir": None, "versions": {"9.1": {}}},
                     {"screenshot_dir": "/shots/run-A", "versions": {"8.1": {}}}],
                    {})["screenshot_dir"] == ["/shots/run-A"])
    ok &= check("kunci skalar LAIN tetap raise (union tak bocor ke semua kunci)",
                _raises(mod.merge_toplevel,
                        [{"ps_domain": "a:1", "versions": {"9.1": {}}},
                         {"ps_domain": "b:2", "versions": {"8.1": {}}}], {}))
    m1 = {"module": "mymod", "versions": {"9.1": {"pass": True}}}
    m2 = {"module": "modul-lain", "versions": {"8.1": {"pass": True}}}
    ok &= check("module berbeda antar bukti -> raise",
                _raises(mod.merge_toplevel, [m1, m2], mod.merge_versions_field([m1, m2])))
    n1 = {"reason": None, "versions": {"9.1": {"pass": True}}}
    n2 = {"reason": "Docker tidak tersedia", "versions": {"8.1": {"pass": True}}}
    ok &= check("null bukan klaim tandingan",
                mod.merge_toplevel([n1, n2], mod.merge_versions_field([n1, n2]))
                ["reason"] == "Docker tidak tersedia")
    return ok


def test_shot_dirs_survive_separate_invocations():
    """REPRODUKSI: konvergensi per-versi = N invokasi = N stempel, lalu --merge-only.

    Dulu jalur ini exit 2 'bukti tak konsisten' atas bukti yang sehat, dan tak ada input
    yang bisa diperbaiki — satu-satunya pemulihan adalah mem-boot ulang Docker+browser
    semua versi dalam satu invokasi. Diuji lewat merge nyata, bukan fungsi murni saja.
    """
    ok = True
    payloads = []
    for ver, stamp in (("9.1", "run-20260908-100000"), ("8.1", "run-20260908-101500")):
        payloads.append({
            "module": "mymod", "layer": "e2e", "status": "ran", "pass": True,
            "screenshot_dir": f"/reports/e2e-shots/{stamp}",
            "versions": {ver: {"pass": True, "conclusive": True,
                               "screenshot_dir": f"/reports/e2e-shots/{stamp}/{ver}"}},
        })
    merged = _merged_or_none(payloads)
    ok &= check("dua invokasi terpisah -> merge TIDAK meledak",
                merged is not None and isinstance(merged.get("screenshot_dir"), list))
    ok &= check("kedua folder run terjangkau peninjau visual",
                merged is not None
                and merged["screenshot_dir"] == ["/reports/e2e-shots/run-20260908-100000",
                                                 "/reports/e2e-shots/run-20260908-101500"])
    ok &= check("path per-versi berstempel tetap utuh di entri versinya",
                merged is not None
                and merged["versions"]["9.1"]["screenshot_dir"].endswith("run-20260908-100000/9.1")
                and merged["versions"]["8.1"]["screenshot_dir"].endswith("run-20260908-101500/8.1"))
    return ok


def test_consumed_by_aggregate():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep], FakeChildren())
        ok &= check("orkestrator menulis file kanonik (exit 0)", rc == 0)
        static = Path(rep) / "static.json"
        static.write_text(json.dumps(
            {"module": "m", "main_file_found": True, "pass": True,
             "versions": {"9.1": {"errors": 0, "warnings": 0, "findings": [], "rules_evaluated": 5},
                          "8.1": {"errors": 0, "warnings": 0, "findings": [], "rules_evaluated": 5}}}),
            encoding="utf-8")
        agg = subprocess.run(
            ["uv", "run", str(SCRIPTS / "ps-aggregate.py"), "--static", str(static),
             "--flashlight", str(Path(rep) / "mymod-flashlight.json")],
            capture_output=True, text=True)
        ok &= check("ps-aggregate menerima file kanonik (exit 0/1, bukan 2 salah-bentuk)",
                    agg.returncode in (0, 1))
    return ok


# --- Layer 4 in parts: split cells and --scenario-reuse (ps-e2e-parts.py) -----------------------
def _write_specs(m, specs):
    """{name: requires | None (key absent) | [..]} -> tests/e2e/<name>.json"""
    d = Path(m) / "tests" / "e2e"
    d.mkdir(parents=True, exist_ok=True)
    for name, req in specs.items():
        data = {"name": name, "steps": [{"action": "goto", "path": "/"},
                                        {"action": "expect_text", "text": "x"}]}
        if req is not None:
            data["requires"] = req
        (d / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


class PartChild:
    """Child that drives what `--scenarios` asks for (chosen by the real select_scenarios).
    `fail` = specs with a finding; `lose(names, k)` -> (payload override, rc) or None."""

    def __init__(self, m, fail=(), seconds=30, lose=None, delay=None):
        self.m, self.fail, self.seconds = m, set(fail), seconds
        self.lose, self.delay, self.cmds, self.driven = lose, delay, [], []

    def __call__(self, cmd):
        self.cmds.append(list(cmd))
        e2e, ver = mod.e2e_module(), _ver_of(cmd)
        engine = cmd[cmd.index("--engines") + 1]
        seed = next((c.split("=", 1)[1] for c in cmd if c.startswith("--scenarios=")), None)
        specs, _n = e2e.discover_scenarios(self.m)
        if seed is not None:
            specs, why = e2e.select_scenarios(specs, seed)
            assert why is None, why
        names = [s["name"] for s in specs]
        self.driven.append((f"{ver}:{engine}", names))
        if self.delay:
            time.sleep(self.delay(names))
        got = self.lose(names, len(self.cmds)) if self.lose else None
        if got is not None:
            payload, rc = got
        else:
            fl = mod.flashlight()
            payload = _child_payload(ver, [engine],
                                     tag=fl.resolve_tag(fl.parse_tag_map(None, None), ver))
            cell, t = payload["versions"][ver]["cells"][engine], 0
            everything = ["psm-universal-smoke", *names]
            hits = [n for n in names if n in self.fail]
            cell.update(scenarios_run=everything, scenario_set="partial" if seed else "full",
                        findings=[{"id": f"e2e-{n}", "scenario": n, "severity": "error", "step": 1,
                                   "action": "expect_text", "message": f"{n} broken"} for n in hits],
                        scenario_counts={n: {"assertions": int(n in names), "console_errors": 0}
                                         for n in everything}, scenario_spans={})
            for n in everything:
                cell["scenario_spans"][n] = [t, t + self.seconds * 10**9]
                t += self.seconds * 10**9
            rc = 3 if hits else 0
        if payload is not None:
            Path(_out_of(cmd)).write_text(json.dumps(payload), encoding="utf-8")
        if isinstance(rc, BaseException):
            raise rc
        return rc


def _part_env(tmp, n=30, **cfg):
    rep, m = _e2e_env(tmp)
    _write_specs(m, {f"s{i:02d}": [] for i in range(n)})
    return rep, m, _iso_cfg(tmp, **cfg)


def test_e2e_split_cell():
    ok = True
    names = [f"s{i:02d}" for i in range(30)]
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp)
        fake = PartChild(m)
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox"), fake)
        ok &= check("30 specs, 2 cells, 6 slots: three containers per cell, exit 0",
                    rc == 0 and len(fake.cmds) == 6 and "over 3 containers" in err)
        ok &= check("each spec runs once per browser", all(
            sorted(n for c, ns in fake.driven if c == f"9.1:{b}" for n in ns) == names
            for b in ("chromium", "firefox")))
        recs = _hist(rep, "9.1", "chromium")
        r = recs[0]
        ok &= check("one record per cell: pass, full, all specs, assertions added up",
                    len(recs) == 1 and (r["state"], r["scenario_set"]) == ("pass", "full")
                    and r["scenarios_run"] == ["psm-universal-smoke", *names]
                    and r["authored_assertions"] == 30 and r["browser_mode"] == "isolated")
        ok &= check("the record passes as release-grade evidence", PL.is_passing_gate_grade(
            r, _line(out)["source_fingerprint"], r["image_tag"]))
        ok &= check("record keys as in the contract; shards listed",
                    set(r) == RECORD_FIELDS and [s["scenarios"] for s in r["shards"]] == [11, 11, 11])
        ok &= check("every child has its own claim, output and log", all(
            len({c[c.index(f) + 1] for c in fake.cmds}) == 6 for f in ("--run-id", "-o",
                                                                       "--progress-file")))
        first = (Path(rep) / "mymod-e2e-9.1-chromium.progress.log").read_text().splitlines()[0]
        ok &= check("first line of the cell's log names the other logs (ps-watch follows them)",
                    " SHARDS 3 " in first and "mymod-e2e-9.1-chromium-s1.progress.log" in first
                    and "mymod-e2e-9.1-chromium-s2.progress.log" in first)
        ok &= check("one appended entry per cell",
                    sorted(_line(out)["appended"]) == ["9.1:chromium", "9.1:firefox"])
        ok &= check("every log ends with DONE", all(
            "DONE" in p.read_text().splitlines()[-1] for p in Path(rep).glob("*-e2e-*.progress.log")))
    for label, more, cfg_more in (("psm_e2e_shards=1", [], {"psm_e2e_shards": "1"}),
                                  ("--scenario-shards 1", ["--scenario-shards", "1"], {}),
                                  ("one slot", ["--slots", "1"], {})):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m, cfg = _part_env(tmp, **cfg_more)
            fake = PartChild(m)
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium", more=more), fake)
            r = _hist(rep, "9.1", "chromium")[0]
            ok &= check(f"{label}: one container, no --scenarios, shards null",
                        rc == 0 and len(fake.cmds) == 1 and r["shards"] is None
                        and not any(c.startswith("--scenarios") for c in fake.cmds[0]))
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp, psm_e2e_shards="many")
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), PartChild(m))
        ok &= check("bad psm_e2e_shards -> exit 2 naming the key", rc == 2 and "psm_e2e_shards" in err)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp, n=0)
        _write_specs(m, {f"s{i:02d}": None for i in range(30)})
        fake = PartChild(m)
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), fake)
        ok &= check("specs without `requires`: one container, and the log says why",
                    rc == 0 and len(fake.cmds) == 1 and "30 specs have no `requires` key" in err)
    return ok


def test_e2e_split_failures():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp, psm_e2e_shards="3")
        fake = PartChild(m, fail=["s00"])
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:chromium",
                                        more=["--slots", "1"]), fake)
        r = _hist(rep, "9.1", "chromium")[0]
        ok &= check("fail in the first shard: the cell still runs all its shards, full, exit 3",
                    rc == 3 and [c for c, _n in fake.driven] == ["9.1:chromium"] * 3
                    and (r["state"], r["scenario_set"]) == ("fail", "full"))
        nr = _hist(rep, "8.1", "chromium")
        ok &= check("the cell that had not started: one not-run record",
                    len(nr) == 1 and (nr[0]["state"], nr[0]["reason"])
                    == ("not-run", "fail-fast after 9.1:chromium"))
        ok &= check("logs of the cell that did not run: one DONE line each", all(
            [_tok(ln)[0] for ln in p.read_text().splitlines()] == ["DONE"]
            for p in Path(rep).glob("mymod-e2e-8.1-chromium*.progress.log"))
            and len(list(Path(rep).glob("mymod-e2e-8.1-chromium*.progress.log"))) == 3)
    for label, got, reason in (("crash", (None, 1), "crash"), ("stopped", (None, 143), "stopped")):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m, cfg = _part_env(tmp, psm_e2e_shards="3")
            fake = PartChild(m, lose=lambda ns, k, g=got: g if "s01" in ns else None)
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), fake)
            recs = _hist(rep, "9.1", "chromium")
            ok &= check(f"one shard {label}: a single record, inconclusive {reason}, partial, exit 1",
                        rc == 1 and len(recs) == 1 and (recs[0]["state"], recs[0]["reason"])
                        == ("inconclusive", reason) and recs[0]["scenario_set"] == "partial"
                        and sorted(str(s["missing"]) for s in recs[0]["shards"])
                        == sorted(["None", "None", reason]))
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp, psm_e2e_shards="3")
        fake = PartChild(m, lose=lambda ns, k: ({"status": "input-error"}, 2) if k == 1 else None)
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:chromium",
                                        more=["--slots", "1"]), fake)
        ok &= check("input error in one shard: exit 2, nothing else starts, no record for that cell",
                    rc == 2 and len(fake.cmds) == 1 and _hist(rep, "9.1", "chromium") == []
                    and _hist(rep, "8.1", "chromium")[0]["state"] == "not-run")
    with tempfile.TemporaryDirectory() as tmp:
        # The slots fill up after the first shard: a started cell waits longer than the limit.
        rep, m, cfg = _part_env(tmp, psm_e2e_shards="2")
        full = {"on": False, "n": 0}

        def usage():
            if full["on"]:
                full["n"] += 1
                if full["n"] > 15:
                    full["on"] = False
                return 1, [{"job": "x", "host": "h", "cost": 1, "run": "r"}], None
            return 0, [], None

        class Child(PartChild):
            def __call__(self, cmd):
                rc = super().__call__(cmd)
                full["on"] = len(self.cmds) == 1
                return rc
        fake = Child(m)
        argv = _e2e(rep, m, cfg, "--cells", "9.1:chromium", more=["--slots", "1"],
                    extra=["--startup-timeout", "0"])
        # limit 0: let the first admission through before the clock can run out
        rc, _err, _out = _run_full(argv, fake, usage=usage)
        r = _hist(rep, "9.1", "chromium")[0]
        ok &= check("a started cell outlasts the startup limit while others hold the slots",
                    rc == 0 and len(fake.cmds) == 2 and r["state"] == "pass")
        saved, mod.E2E_SHARD_WAIT = mod.E2E_SHARD_WAIT, 0
        try:
            full.update(on=False, n=-10**6)
            rc, _err, _out = _run_full(argv, Child(m), usage=usage)
        finally:
            mod.E2E_SHARD_WAIT = saved
        r = _hist(rep, "9.1", "chromium")[-1]
        ok &= check("past E2E_SHARD_WAIT: inconclusive no-slots, one record",
                    rc == 1 and (r["state"], r["reason"]) == ("inconclusive", "no-slots")
                    and len(_hist(rep, "9.1", "chromium")) == 2)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp, psm_e2e_shards="3")
        Path(PL.history_path(rep, "mymod", "9.1", "chromium")).mkdir()
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:chromium",
                                       more=["--slots", "1"]), PartChild(m, fail=["s00"]))
        ok &= check("history cannot be written: exit 2, no hang", rc == 2 and out.strip() == "")
    return ok


def test_e2e_split_stop():
    """--stop-job in the middle of a split cell: one `stopped` record, exit 143."""
    ok = True
    fl = mod.flashlight()
    for slots, label in (("3", "all shards running"), ("1", "one shard queued")):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m, cfg = _part_env(tmp, psm_e2e_shards="3")
            fake = PartChild(m, lose=lambda ns, k: (None, fl.JobStopped()) if "s01" in ns else None)
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                            more=["--slots", slots]), fake)
            ok &= check(f"stop with {label}: exit 143, one stopped record", rc == 143 and
                        [(r["state"], r["reason"]) for r in _hist(rep, "9.1", "chromium")]
                        == [("inconclusive", "stopped")])
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp, psm_e2e_shards="3")
        fake = PartChild(m)

        def usage():
            if fake.driven:
                raise fl.JobStopped()
            return 0, [], None
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                        more=["--slots", "1"]), fake, usage=usage)
        ok &= check("stop while no shard runs and two are queued: one stopped record",
                    rc == 143 and [r["reason"] for r in _hist(rep, "9.1", "chromium")] == ["stopped"])
    return ok


def test_e2e_reuse():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, cfg = _part_env(tmp)
        argv = _e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox", more=["--scenario-reuse"])
        fake = PartChild(m, fail=["s07"])
        rc, err, _out = _run_full(argv, fake)
        ok &= check("--scenario-reuse without an old record: every spec runs",
                    rc == 3 and "every spec runs" in err
                    and sum(len(n) for c, n in fake.driven if c == "9.1:chromium") == 30)
        _write_specs(m, {"s07": []})
        p = Path(m) / "tests" / "e2e" / "s07.json"
        p.write_text(p.read_text().replace('"x"', '"y"'), encoding="utf-8")
        fake = PartChild(m)
        rc, err, out = _run_full(argv, fake)
        r = _hist(rep, "9.1", "chromium")[-1]
        ok &= check("only the edited spec runs, one container per cell, exit 0",
                    rc == 0 and [n for _c, n in fake.driven] == [["s07"], ["s07"]])
        ok &= check("the record is full again and says where the rest comes from",
                    (r["state"], r["scenario_set"]) == ("pass", "full")
                    and len(r["scenarios_run"]) == 31 and r["authored_assertions"] == 30
                    and r["scenario_reuse"]["ran"] == 1 and r["scenario_reuse"]["reused"] == 29)
        fp = _line(out)["source_fingerprint"]
        hist = {"9.1:chromium": (_hist(rep, "9.1", "chromium"), False)}
        ok &= check("daily mode: it proves the cell; release view: it does not count",
                    PL.has_passing_evidence(*hist["9.1:chromium"], fp, r["image_tag"])
                    and not PL.has_passing_evidence(
                        *PL.release_view(hist, SESSION)["9.1:chromium"], fp, r["image_tag"]))
        (Path(m) / "mymod.php").write_text("<?php // changed\n", encoding="utf-8")
        fake = PartChild(m)
        _run_full(argv, fake)
        ok &= check("module code changed: every spec runs",
                    sum(len(n) for c, n in fake.driven if c == "9.1:chromium") == 30)
        p.write_text(p.read_text().replace('"y"', '"z"'), encoding="utf-8")
        fake = PartChild(m, fail=["s07"])
        rc, _err, _out = _run_full(argv, fake)
        r = _hist(rep, "9.1", "chromium")[-1]
        ok &= check("the edited spec fails: fail, full, only its finding",
                    rc == 3 and (r["state"], r["scenario_set"]) == ("fail", "full")
                    and [f["scenario"] for f in r["findings"]] == ["s07"])
        p.write_text(p.read_text().replace('"z"', '"w"'), encoding="utf-8")
        fake = PartChild(m, lose=lambda ns, k: (None, 1))
        rc, _err, _out = _run_full(argv, fake)
        r = _hist(rep, "9.1", "chromium")[-1]
        ok &= check("the partial run crashes: inconclusive, nothing joined",
                    rc == 1 and r["state"] == "inconclusive" and r["scenario_reuse"] is None)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m, _c = _part_env(tmp)
        cfg = _cfg(tmp, name="shared.json")
        fake = E2EChild()
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox",
                                       more=["--scenario-reuse"]), fake)
        ok &= check("shared browser mode: neither split nor partial, and said so",
                    len(fake.cmds) == 1 and "only for the isolated browser mode" in err)
    return ok


def test_help_prints_docstring():
    r = subprocess.run(["uv", "run", str(MOD_PATH), "--help"], capture_output=True, text=True)
    return check("--help mencetak docstring (epilog=__doc__)",
                 "KESEGARAN" in r.stdout and r.returncode == 0)


def test_per_version_persist():
    """Mode --per-version: bukti tiap versi menetap di file per-versi sendiri, kanonik tak ditulis.

    Ini yang memungkinkan konvergensi version-first — menjalankan versi lain tak menimpa bukti
    versi yang sudah bersih, beda dengan file kanonik satu-untuk-semua yang selalu ditimpa.
    """
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren()
        started = time.time()
        rc, _ = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep, "--per-version"], fake)
        pv91 = Path(rep) / "mymod-scenario-9.1.json"
        pv81 = Path(rep) / "mymod-scenario-8.1.json"
        ok &= check("per-version: semua versi berbukti -> exit 0", rc == 0)
        ok &= check("per-version: file per-versi DITULIS (nama diturunkan, segmen versi)",
                    pv91.is_file() and pv81.is_file())
        ok &= check("per-version: file KANONIK TAK ditulis (tak menimpa bukti versi lain)",
                    not (Path(rep) / "mymod-scenario.json").exists())
        ok &= check("per-version: tiap file memuat PERSIS versinya",
                    set(json.loads(pv91.read_text())["versions"]) == {"9.1"}
                    and set(json.loads(pv81.read_text())["versions"]) == {"8.1"})
        # mtime = saat run mulai (proksi "kapan bukti diproduksi"), bukan waktu tulis — supaya
        # gerbang kesegaran ps-plan-layers per-versi menyala benar.
        ok &= check("per-version: mtime file = saat run mulai (untuk gerbang kesegaran)",
                    abs(pv91.stat().st_mtime - started) < 5)
        pl = mod.plan_layers()
        ev = json.loads(pv91.read_text())["versions"]["9.1"].get("evidence") or {}
        ok &= check("per-version: tiap versi dicap evidence (fingerprint layers, session null)",
                    ev.get("source_fingerprint") == pl.source_fingerprint(m, rep, scope="layers")
                    and ev.get("session") is None)
        rc, _ = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                           "--reports-dir", rep, "--per-version", "--session", SESSION], fake)
        ev = json.loads(pv91.read_text())["versions"]["9.1"].get("evidence") or {}
        ok &= check("per-version --session: cap evidence.session = token sesi",
                    rc == 0 and ev.get("session") == SESSION)

    # Satu versi tanpa bukti: file itu TAK ditulis (tak dikarang), exit 1, disebut.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: None if ver == "8.1" else {
            "module": "m", "docker_available": True, "status": "ran", "pass": True,
            "versions": {ver: {"pass": True}}})
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                             "--reports-dir", rep, "--per-version"], fake)
        ok &= check("per-version: versi tanpa bukti -> exit 1 & DISEBUT", rc == 1 and "8.1" in err)
        ok &= check("per-version: file 9.1 ditulis, file 8.1 TIDAK (tak dikarang jadi vonis)",
                    (Path(rep) / "mymod-flashlight-9.1.json").is_file()
                    and not (Path(rep) / "mymod-flashlight-8.1.json").exists())

    # Payload skip (versions {}, Docker absen utk versi itu) TAK dipersist jadi file per-versi
    # kosong — versi masuk missing (exit 1). Kalau ditulis, merge-only kelak membacanya sebagai
    # "ada tapi hampa"; jangan produksi sumbernya.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: {
            "module": "m", "docker_available": True, "status": "ran", "pass": True,
            "versions": {ver: {"pass": True}}} if ver == "9.1" else {
            "module": "m", "docker_available": False, "status": "skipped", "versions": {}})
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep, "--per-version"], fake)
        ok &= check("per-version: versi skip (versions {}) -> file per-versi TAK ditulis, exit 1",
                    rc == 1 and (Path(rep) / "mymod-flashlight-9.1.json").is_file()
                    and not (Path(rep) / "mymod-flashlight-8.1.json").exists())

    # Semua versi skip (Docker absen): tak ada file per-versi ditulis, exit 0 (lapis tak tersedia,
    # seperti run serial) — bukan exit 1 yang menuduh runner tanpa Docker gagal.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: {
            "module": "m", "docker_available": False, "status": "skipped", "versions": {}})
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep, "--per-version"], fake)
        ok &= check("per-version: SEMUA skip -> tak ada file per-versi, exit 0 (lapis tak tersedia)",
                    rc == 0 and not list(Path(rep).glob("mymod-flashlight-*.json")))
    return ok



class CombinedChild:
    """Anak ps-flashlight-run palsu untuk `--layer flashlight,scenario`: payload Lapis 2 ke -o,
    payload Lapis 5 ke path `--with-scenarios` (bila ada di argv)."""

    def __init__(self, fl_pass=True, scen_pass=True, scen_missing=(), code=None):
        self.cmds = []
        self.fl_pass, self.scen_pass = fl_pass, scen_pass
        self.scen_missing, self.code = set(scen_missing), code

    def __call__(self, cmd):
        self.cmds.append(list(cmd))
        ver = _ver_of(cmd)
        flm = mod.flashlight()
        tag = flm.resolve_tag(flm.parse_tag_map("", ""), ver)
        Path(_out_of(cmd)).write_text(json.dumps({
            "module": "mymod", "docker_available": True, "status": "ran", "pass": self.fl_pass,
            "versions": {ver: {"pass": self.fl_pass, "tag": tag, "install": {"ok": True},
                               "coding_standard": {"available": True, "errors": 0}}}}),
            encoding="utf-8")
        if "--with-scenarios" in cmd and ver not in self.scen_missing:
            spath = cmd[cmd.index("--with-scenarios") + 1]
            step = {"phase": "then", "ok": self.scen_pass, "detail": "d"}
            Path(spath).write_text(json.dumps({
                "module": "mymod", "layer": "scenario", "docker_available": True,
                "status": "ran", "scenario_sources": ["a.json"], "scenario_notes": [],
                "pass": self.scen_pass,
                "versions": {ver: {"pass": self.scen_pass, "conclusive": True, "tag": tag,
                                   "install": {"ok": True, "no_console": False},
                                   "scenarios": [{"name": "a", "ok": self.scen_pass,
                                                  "conclusive": True, "steps": [step]}],
                                   "errors": [], "inconclusive": []}}}), encoding="utf-8")
        if self.code is not None:
            return self.code
        return 0 if (self.fl_pass and self.scen_pass) else 1


def _scen_mod(tmp):
    m = _mod_dir(tmp)
    d = Path(m) / "tests" / "scenarios"
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.json").write_text('{"name": "a", "then": [{"query": "SELECT 1", "expect": "1"}]}',
                              encoding="utf-8")
    return m


def test_combined_flashlight_scenario():
    """`--layer flashlight,scenario`: SATU anak ps-flashlight-run per versi dgn
    `--with-scenarios`, lalu tiap lapis menulis file buktinya sendiri (bentuk & cap sama dgn run
    mandiri). Tanpa tests/scenarios/*.json -> Lapis 2 saja, Lapis 5 dilewati bersih."""
    ok = True
    pl = mod.plan_layers()
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod(tmp)
        fake = CombinedChild()
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m,
                             "--versions", "9.1,8.1", "--reports-dir", rep, "--per-version",
                             "--session", SESSION], fake)
        ok &= check("gabungan: exit 0, SATU anak per versi (bukan dua boot)",
                    rc == 0 and sorted(_ver_of(c) for c in fake.cmds) == ["8.1", "9.1"])
        ok &= check("gabungan: anak = ps-flashlight-run.py + --with-scenarios, -o terpisah",
                    all("ps-flashlight-run.py" in c[2] and "--with-scenarios" in c
                        and c[c.index("--with-scenarios") + 1] != _out_of(c) for c in fake.cmds))
        ok &= check("gabungan: log kemajuan Lapis 2 per versi",
                    all(c[c.index("--progress-file") + 1].endswith(
                        f"mymod-flashlight-{_ver_of(c)}.progress.log") for c in fake.cmds))
        fp = pl.source_fingerprint(m, rep, scope="layers")
        for layer in ("flashlight", "scenario"):
            files = [Path(rep) / f"mymod-{layer}-{v}.json" for v in ("9.1", "8.1")]
            ok &= check(f"gabungan: file per-versi {layer} ditulis, versinya persis, dicap evidence",
                        all(f.is_file() for f in files)
                        and all(set(json.loads(f.read_text())["versions"]) == {v}
                                and json.loads(f.read_text())["versions"][v]["evidence"]
                                == {"source_fingerprint": fp, "session": SESSION}
                                for f, v in zip(files, ("9.1", "8.1"))))
        sp = json.loads((Path(rep) / "mymod-scenario-9.1.json").read_text())
        ok &= check("gabungan: file Lapis 5 berbentuk ps-scenario-run (layer, scenario_sources, "
                    "scenarios)", sp.get("layer") == "scenario"
                    and sp.get("scenario_sources") == ["a.json"]
                    and sp["versions"]["9.1"]["scenarios"][0]["name"] == "a")
        ok &= check("gabungan: pesan satu container per versi di stderr",
                    "SATU container per versi" in err)
        # Plan membaca keduanya segar: tak ada rerun flashlight/scenario untuk 9.1
        r = subprocess.run(["uv", "run", str(SCRIPTS / "ps-plan-layers.py"), m,
                            "--reports-dir", rep, "--versions", "9.1", "--per-version",
                            "--session", SESSION], capture_output=True, text=True)
        plan = json.loads(r.stdout) if r.returncode == 0 else {}
        rerun = ((plan.get("per_version") or {}).get("9.1") or {}).get("rerun") or []
        ok &= check("gabungan: plan membaca bukti Lapis 2 & 5 segar (tak di rerun 9.1)",
                    r.returncode == 0 and "flashlight" not in rerun and "scenario" not in rerun)
    # Lapis 5 gagal: kedua file tetap ditulis, exit 1
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod(tmp)
        fake = CombinedChild(scen_pass=False)
        rc, _err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                              "9.1", "--reports-dir", rep], fake)
        fl_k = Path(rep) / "mymod-flashlight.json"
        sc_k = Path(rep) / "mymod-scenario.json"
        ok &= check("gabungan kanonik: skenario gagal -> exit 1, kedua file kanonik ditulis, "
                    "Lapis 2 tetap pass", rc == 1 and fl_k.is_file() and sc_k.is_file()
                    and json.loads(fl_k.read_text())["pass"] is True
                    and json.loads(sc_k.read_text())["pass"] is False)
    # Satu versi tanpa bukti Lapis 5 (anak tak menulisnya): Lapis 5 versi itu missing -> exit 1
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod(tmp)
        fake = CombinedChild(scen_missing={"8.1"})
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                             "9.1,8.1", "--reports-dir", rep, "--per-version"], fake)
        ok &= check("gabungan: Lapis 5 8.1 tanpa bukti -> exit 1, file scenario 8.1 tak ditulis, "
                    "flashlight 8.1 tetap ditulis",
                    rc == 1 and "8.1" in err
                    and not (Path(rep) / "mymod-scenario-8.1.json").exists()
                    and (Path(rep) / "mymod-flashlight-8.1.json").is_file())
    # Tanpa tests/scenarios: Lapis 2 saja, tanpa --with-scenarios, tanpa file Lapis 5
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _mod_dir(tmp)
        fake = CombinedChild()
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                             "9.1", "--reports-dir", rep, "--per-version"], fake)
        ok &= check("tanpa skenario: exit 0, anak tanpa --with-scenarios, Lapis 5 dilewati "
                    "bersih (tak ada file), alasan di stderr",
                    rc == 0 and len(fake.cmds) == 1 and "--with-scenarios" not in fake.cmds[0]
                    and (Path(rep) / "mymod-flashlight-9.1.json").is_file()
                    and not list(Path(rep).glob("mymod-scenario*.json"))
                    and "lapis scenario dilewati" in err)
    # Input: --with-scenarios di passthrough, --merge-only gabungan, lapis tak dikenal
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod(tmp)
        fake = CombinedChild()
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                             "9.1", "--reports-dir", rep, "--", "--with-scenarios", "/x.json"],
                            fake)
        ok &= check("--with-scenarios di passthrough -> exit 2 (milik ps-run-layer)",
                    rc == 2 and fake.cmds == [] and "--with-scenarios" in err)
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                             "9.1", "--reports-dir", rep, "--merge-only"], fake)
        ok &= check("--merge-only gabungan -> exit 2 menyebut merge per lapis",
                    rc == 2 and "--merge-only" in err)
        rc, err = _run_main(["--layer", "scenario,flashlight", "--module", m, "--versions",
                             "9.1", "--reports-dir", rep], fake)
        ok &= check("urutan lain (scenario,flashlight) -> exit 2 lapis tak dikenal",
                    rc == 2 and fake.cmds == [])
    return ok

class ShardChild:
    """Anak palsu untuk Lapis 5 yang dibagi: ps-flashlight-run (`--with-scenarios`, shard 0 lewat
    `--scenario-shard`) dan ps-scenario-run (`--shard k/n`) — tiap anak menulis payload Lapis 5
    berisi HANYA skenario shard-nya (round-robin seperti select_shard)."""

    def __init__(self, names, fail=(), lost=(), reject=()):
        self.cmds, self.names, self.only_seen = [], list(names), []
        self.fail, self.lost, self.reject = set(fail), set(lost), set(reject)

    def _shard(self, cmd, flag):
        if flag in cmd:
            parts = [int(x) for x in cmd[cmd.index(flag) + 1].split("/")]
            return parts[0], parts[1], (parts[2] if len(parts) > 2 else 0)
        return 0, 1, 0

    def __call__(self, cmd):
        self.cmds.append(list(cmd))
        ver = _ver_of(cmd)
        flm = mod.flashlight()
        tag = flm.resolve_tag(flm.parse_tag_map("", ""), ver)
        if "ps-flashlight-run.py" in cmd[2]:
            k, n, h = self._shard(cmd, "--scenario-shard")
            Path(_out_of(cmd)).write_text(json.dumps({
                "module": "mymod", "docker_available": True, "status": "ran", "pass": True,
                "versions": {ver: {"pass": True, "tag": tag, "install": {"ok": True},
                                   "coding_standard": {"available": True, "errors": 0}}}}),
                encoding="utf-8")
            spath = cmd[cmd.index("--with-scenarios") + 1]
        else:
            k, n, h = self._shard(cmd, "--shard")
            spath = _out_of(cmd)
        if (ver, k) in self.reject:
            return 2
        if (ver, k) in self.lost:
            return 1
        scen = mod._sibling("ps-scenario-run.py", "ps_scenario_run")
        names = self.names
        for flag in ("--only-file", "--scenario-only-file"):
            if flag in cmd:  # run sebagian: subset dipilih SEBELUM shard (select_only)
                only = set(json.loads(Path(cmd[cmd.index(flag) + 1]).read_text()))
                self.only_seen.append((flag, sorted(only)))
                names = [x for x in names if f"{x}.json" in only]
        mine = [x for i, x in enumerate(names) if scen.shard_of(i, n, h) == k]
        bad = any(x in self.fail for x in mine)
        Path(spath).write_text(json.dumps({
            "module": "mymod", "layer": "scenario", "docker_available": True, "status": "ran",
            "scenario_sources": [f"{x}.json" for x in self.names], "scenario_notes": [],
            "pass": not bad,
            "versions": {ver: {"pass": not bad, "conclusive": True, "tag": tag,
                               "install": {"ok": True, "no_console": False},
                               "scenarios": [{"name": x, "source": f"{x}.json",
                                              "ok": x not in self.fail, "conclusive": True,
                                              "steps": []} for x in mine],
                               "errors": [], "inconclusive": []}}}), encoding="utf-8")
        return 1 if bad else 0


def _scen_mod_n(tmp, n):
    m = _mod_dir(tmp)
    d = Path(m) / "tests" / "scenarios"
    d.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        (d / f"s{i:02d}.json").write_text(
            json.dumps({"name": f"s{i:02d}", "then": [{"query": "SELECT 1", "expect": "1"}]}),
            encoding="utf-8")
    return m


def test_scenario_reuse():
    """--scenario-reuse: hanya spec berubah/baru + yang dulu gagal dijalankan; hasil lama lain
    digabung ke bukti baru bercap isi sekarang; perubahan selain spec / image lain -> penuh."""
    ok = True
    names = [f"s{i:02d}" for i in range(7)]
    tags = ["--", "--tag-map", "9.1=9.1.4-nginx,8.1=8.1.6-nginx"]
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 7)
        (Path(m) / "mymod.php").write_text("<?php // v1\n", encoding="utf-8")
        base = ["--layer", "flashlight,scenario", "--module", m, "--versions", "9.1,8.1",
                "--reports-dir", rep, "--per-version", "--session", SESSION]
        rc, _e = _run_main(base + tags, ShardChild(names, fail={"s05"}))
        old = json.loads((Path(rep) / "mymod-scenario-9.1.json").read_text())
        old_fp = old["versions"]["9.1"]["evidence"]["source_fingerprint"]
        ok &= check("reuse: run penuh awal exit 1 (s05 gagal)", rc == 1)
        d = Path(m) / "tests" / "scenarios"
        (d / "s02.json").write_text(json.dumps({"name": "s02", "note": "diperbaiki",
                                                "then": [{"query": "SELECT 2", "expect": "2"}]}),
                                    encoding="utf-8")
        (d / "s07.json").write_text(json.dumps({"name": "s07", "then": [
            {"query": "SELECT 1", "expect": "1"}]}), encoding="utf-8")
        fake = ShardChild(names + ["s07"])
        rc, err = _run_main(base + ["--scenario-reuse"] + tags, fake)
        fls = [c for c in fake.cmds if "ps-flashlight-run.py" in c[2]]
        only = [o for f, o in fake.only_seen if f == "--scenario-only-file"]
        ok &= check("reuse: anak gabungan menerima --scenario-only-file = spec berubah/baru + "
                    "yang dulu gagal (s02, s05, s07), tanpa shard tambahan",
                    rc == 0 and len(fls) == 2 and len(fake.cmds) == 2
                    and only == [["s02.json", "s05.json", "s07.json"]] * 2)
        sp = json.loads((Path(rep) / "mymod-scenario-9.1.json").read_text())
        v = sp["versions"]["9.1"]
        reused = [x["name"] for x in v["scenarios"] if x.get("reused_from")]
        ok &= check("reuse: file Lapis 5 memuat SEMUA skenario urut sumber; 5 dipakai ulang "
                    "dgn reused_from cap lama",
                    [x["name"] for x in v["scenarios"]] == names + ["s07"]
                    and reused == ["s00", "s01", "s03", "s04", "s06"]
                    and all(x["reused_from"] == {"source_fingerprint": old_fp, "session": SESSION}
                            for x in v["scenarios"] if x.get("reused_from")))
        ok &= check("reuse: scenario_reuse {ran 3, reused 5}, evidence = isi sekarang, pass",
                    v["scenario_reuse"]["ran"] == 3 and v["scenario_reuse"]["reused"] == 5
                    and v["evidence"]["source_fingerprint"] != old_fp
                    and v["pass"] is True and sp["pass"] is True)
        ok &= check("reuse: stderr menyebut run sebagian per versi",
                    "Lapis 5 sebagian — 3 skenario dijalankan, 5 dipakai ulang" in err)
        # Kode module berubah -> penuh, tanpa daftar
        (Path(m) / "mymod.php").write_text("<?php // v2\n", encoding="utf-8")
        fake = ShardChild(names + ["s07"])
        rc, err = _run_main(base + ["--scenario-reuse"] + tags, fake)
        v = json.loads((Path(rep) / "mymod-scenario-9.1.json").read_text())["versions"]["9.1"]
        ok &= check("reuse: PHP berubah -> Lapis 5 penuh (tanpa only-file), alasan di stderr",
                    rc == 0 and not any("--scenario-only-file" in c for c in fake.cmds)
                    and "Lapis 5 penuh (ada file selain spec" in err
                    and len(v["scenarios"]) == 8 and "scenario_reuse" not in v)
        # Spec berubah, tapi image berbeda dari bukti lama -> hasil lama tak digabung
        (d / "s03.json").write_text(json.dumps({"name": "s03", "then": [
            {"query": "SELECT 3", "expect": "3"}]}), encoding="utf-8")
        f91 = Path(rep) / "mymod-scenario-9.1.json"
        prev = json.loads(f91.read_text())
        prev["versions"]["9.1"]["tag"] = "9.1.3-nginx"  # bukti lama dari image lain
        f91.write_text(json.dumps(prev), encoding="utf-8")
        rc, err = _run_main(base + ["--scenario-reuse"] + tags, ShardChild(names + ["s07"]))
        ok &= check("reuse: image lain -> versi itu tak berbukti (file lama tak ditimpa, "
                    "exit 1), versi lain tergabung",
                    rc == 1 and "image berbeda dari bukti lama" in err
                    and json.loads(f91.read_text())["versions"]["9.1"]["tag"] == "9.1.3-nginx"
                    and "scenario_reuse" in json.loads((Path(rep) / "mymod-scenario-8.1.json")
                                                       .read_text())["versions"]["8.1"])
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 3)
        fake = ShardChild(names[:3])
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--scenario-reuse"], fake)
        rc2, _e = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--", "--only-file", "x.json"], fake)
        ok &= check("reuse: --scenario-reuse di lapis flashlight / --only-file di passthrough -> "
                    "exit 2 tanpa anak", rc == 2 and rc2 == 2 and not fake.cmds)
        # Tanpa bukti lama: penuh, mandiri
        rc, err = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--scenario-reuse"], fake)
        ok &= check("reuse: bukti lama tak ada -> penuh, exit 0",
                    rc == 0 and "Lapis 5 penuh (bukti lama tak ada" in err
                    and not any("--only-file" in c for c in fake.cmds))
    return ok


def test_scenario_fresh_skip():
    """--scenario-reuse atas bukti Lapis 5 yang SUDAH segar untuk isi sekarang: run gabungan
    hanya Lapis 2 (file Lapis 5 tak disentuh), run Lapis 5 saja = tak ada yang dijalankan.
    Spec berubah / image lain / tanpa flag -> jalan seperti biasa."""
    ok = True
    names = [f"s{i:02d}" for i in range(4)]
    for per_version in (True, False):
        pv = ["--per-version"] if per_version else []
        label = "per-versi" if per_version else "kanonik"
        with tempfile.TemporaryDirectory() as tmp:
            rep = str(Path(tmp) / "reports")
            m = _scen_mod_n(tmp, 4)
            base = ["--layer", "flashlight,scenario", "--module", m, "--versions", "9.1",
                    "--reports-dir", rep, "--session", SESSION] + pv
            rc, _e = _run_main(base, ShardChild(names))
            sfile = Path(rep) / ("mymod-scenario-9.1.json" if per_version else "mymod-scenario.json")
            before = sfile.read_bytes()
            fake = ShardChild(names)
            rc, err = _run_main(base + ["--scenario-reuse"], fake)
            ok &= check(f"segar ({label}): run gabungan hanya Lapis 2 — anak tanpa "
                        "--with-scenarios, file Lapis 5 tak disentuh, alasan di stderr",
                        rc == 0 and len(fake.cmds) == 1
                        and "--with-scenarios" not in fake.cmds[0]
                        and sfile.read_bytes() == before
                        and "Lapis 5 dilewati: bukti sudah segar" in err)
            fake = ShardChild(names)
            rc, err = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                                 "--reports-dir", rep, "--scenario-reuse"] + pv, fake)
            ok &= check(f"segar ({label}): --layer scenario --scenario-reuse -> exit 0 tanpa anak",
                        rc == 0 and not fake.cmds and "lapis scenario dilewati" in err
                        and sfile.read_bytes() == before)
            fake = ShardChild(names)
            rc, err = _run_main(base + ["--scenario-reuse", "--", "--tag-map", "9.1=9.1.3-nginx"],
                                fake)
            ok &= check(f"segar tapi image lain ({label}) -> Lapis 5 tetap dijalankan",
                        any("--with-scenarios" in c for c in fake.cmds)
                        and "Lapis 5 dilewati" not in err)
            fake = ShardChild(names)
            rc, err = _run_main(base, fake)
            ok &= check(f"tanpa --scenario-reuse ({label}) -> Lapis 5 tetap dijalankan penuh",
                        any("--with-scenarios" in c for c in fake.cmds)
                        and "dilewati" not in err)
            d = Path(m) / "tests" / "scenarios"
            (d / "s01.json").write_text(json.dumps({"name": "s01", "then": [
                {"query": "SELECT 9", "expect": "9"}]}), encoding="utf-8")
            fake = ShardChild(names)
            rc, err = _run_main(base + ["--scenario-reuse"], fake)
            only = [o for f, o in fake.only_seen if f == "--scenario-only-file"]
            ok &= check(f"spec berubah ({label}) -> tak dilewati, run sebagian s01 saja",
                        "Lapis 5 dilewati" not in err and only == [["s01.json"]])
    return ok


def test_unmerged_lens_warning():
    """Run lapis Docker ber---session sementara ronde lensa Lapis 3 sesi itu belum digabung dan isi
    sudah berubah -> PERINGATAN di stderr (path kembalian + perintah gabung); tanpa --session
    atau tanpa ronde tertunda -> diam."""
    ok = True
    pl = mod.plan_layers()
    names = [f"s{i:02d}" for i in range(2)]
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 2)
        base = ["--layer", "flashlight", "--module", m, "--versions", "9.1", "--reports-dir", rep]
        rc, err = _run_main(base + ["--session", SESSION], ShardChild(names))
        ok &= check("tanpa ronde lensa tertunda -> tanpa peringatan",
                    "ronde lensa Lapis 3" not in err)
        old_fp, _mf = pl.file_manifest(m, rep, scope="layers")  # isi saat lensa diminta
        saved = pl.save_spawn_snapshot(m, rep, "mymod", old_fp, SESSION)
        rc, err = _run_main(base + ["--session", SESSION], ShardChild(names))
        ok &= check("ronde diminta atas isi SEKARANG (lensa mungkin masih jalan) -> diam",
                    saved is not None and "ronde lensa Lapis 3" not in err)
        (Path(m) / "mymod.php").write_text("<?php // ditambal dari temuan lensa\n",
                                           encoding="utf-8")
        rc, err = _run_main(base + ["--session", SESSION], ShardChild(names))
        ok &= check("isi berubah, tanpa bukti lensa diluncurkan -> CATATAN (bukan PERINGATAN)",
                    "CATATAN: ronde lensa Lapis 3" in err and "PERINGATAN: ronde lensa" not in err)
        Path(pl.lens_path(rep, "mymod", "sec", old_fp, SESSION)).write_text("{}", encoding="utf-8")
        rc, err = _run_main(base + ["--session", SESSION], ShardChild(names))
        ok &= check("isi berubah sesudah ronde diminta, belum digabung -> PERINGATAN + path "
                    "kembalian bercap isi lama + lenses_merge",
                    f"PERINGATAN: ronde lensa Lapis 3 atas isi {old_fp[:16]}" in err
                    and f"mymod-lens-sec-{SESSION}-{old_fp[:16]}.json" in err
                    and "--lenses-only" in err)
        rc, err = _run_main(base, ShardChild(names))
        ok &= check("tanpa --session -> diam", "ronde lensa Lapis 3" not in err)
    return ok


def test_changed_during_run():
    """Module diedit selagi lapis Docker jalan -> PERINGATAN di stderr menyebut file-nya."""
    ok = True
    pl = mod.plan_layers()
    lines = []
    got = mod.warn_if_changed({"a.php": "f:1", "b.php": "f:1"}, {"a.php": "f:2", "b.php": "f:1"},
                              "flashlight", lines.append, pl)
    ok &= check("warn_if_changed: file berubah disebut; tanpa perubahan diam",
                got == ["a.php"] and "SELAMA run flashlight: a.php" in lines[0]
                and mod.warn_if_changed({"a": "f:1"}, {"a": "f:1"}, "x", lines.append, pl) == []
                and len(lines) == 1)
    names = [f"s{i:02d}" for i in range(3)]

    class Editing(ShardChild):
        def __call__(self, cmd):
            (Path(cmd[3]) / "mymod.php").write_text("<?php // diedit di tengah run\n",
                                                    encoding="utf-8")
            return super().__call__(cmd)
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 3)
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--per-version"], Editing(names))
        ok &= check("run gabungan: module diedit di tengah run -> PERINGATAN menyebut mymod.php",
                    "PERINGATAN: isi module berubah SELAMA run flashlight+scenario: mymod.php"
                    in err)
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--per-version"], ShardChild(names))
        ok &= check("run tanpa edit -> tanpa peringatan", "PERINGATAN" not in err)
    return ok


def test_scenario_shards():
    """Lapis 5 dibagi ke beberapa container per versi: shard 0 = anak utama (flashlight
    gabungan `--scenario-shard 0/n` atau ps-scenario-run `--shard 0/n`), shard 1..n-1 = anak
    ps-scenario-run `--shard k/n` dgn log sendiri; buktinya digabung jadi SATU file per versi
    berbentuk run tanpa shard. Shard tanpa bukti = versi itu tak berbukti Lapis 5."""
    ok = True
    ok &= check("scenario_shards auto: 185 skenario, 1 versi, slot 6 -> 5 (>=40 per shard)",
                mod.scenario_shards(185, 1, 6) == 5)
    ok &= check("scenario_shards auto: 185 skenario, 3 versi, slot 6 -> 2 per versi",
                mod.scenario_shards(185, 3, 6) == 2)
    ok &= check("scenario_shards auto: 30 skenario -> 1 (shard tambahan tak sepadan)",
                mod.scenario_shards(30, 1, 6) == 1)
    ok &= check("scenario_shards eksplisit dipangkas ke jumlah skenario; 1 skenario -> 1",
                mod.scenario_shards(3, 1, 6, 8) == 3 and mod.scenario_shards(1, 1, 6, 4) == 1)
    ok &= check("scenario_passthrough: hanya flag ps-scenario-run (+nilai) yang lolos",
                mod.scenario_passthrough(["--tag-map", "9.1=x", "--phpstan-level", "5",
                                          "--allow-image-pull", "--timeout=30", "--verbose",
                                          "--config", "c.json"])
                == ["--tag-map", "9.1=x", "--allow-image-pull", "--timeout=30",
                    "--config", "c.json"])
    names = [f"s{i:02d}" for i in range(7)]
    # Gabungan, 2 versi, 3 shard eksplisit
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 7)
        fake = ShardChild(names)
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                             "9.1,8.1", "--reports-dir", rep, "--per-version",
                             "--scenario-shards", "3", "--session", SESSION, "--",
                             "--tag-map", "9.1=9.1.4-nginx,8.1=8.1.6-nginx",
                             "--phpstan-level", "5"], fake)
        fls = [c for c in fake.cmds if "ps-flashlight-run.py" in c[2]]
        scs = [c for c in fake.cmds if "ps-scenario-run.py" in c[2]]
        ok &= check("gabungan+shard: exit 0, 1 anak flashlight + 2 anak scenario per versi",
                    rc == 0 and len(fls) == 2 and len(scs) == 4)
        ok &= check("gabungan+shard: flashlight = shard 0/3 (melewati 2 putaran: phpstan) dgn "
                    "--progress-append",
                    all(c[c.index("--scenario-shard") + 1] == "0/3/2" and "--progress-append" in c
                        for c in fls))
        ok &= check("gabungan+shard: anak scenario --shard 1/3/2 & 2/3/2, log sendiri, passthrough "
                    "tersaring (tanpa --phpstan-level), job sama",
                    sorted(c[c.index("--shard") + 1] for c in scs)
                    == ["1/3/2", "1/3/2", "2/3/2", "2/3/2"]
                    and all(c[c.index("--progress-file") + 1].endswith(
                        f"mymod-scenario-{_ver_of(c)}-s{c[c.index('--shard') + 1][0]}"
                        ".progress.log") for c in scs)
                    and all("--phpstan-level" not in c and "--tag-map" in c for c in scs)
                    and len({c[c.index("--job-id") + 1] for c in fake.cmds}) == 1)
        sp = json.loads((Path(rep) / "mymod-scenario-9.1.json").read_text())
        ok &= check("gabungan+shard: file Lapis 5 per versi berisi SEMUA skenario urut sumber",
                    [x["name"] for x in sp["versions"]["9.1"]["scenarios"]] == names
                    and sp["pass"] is True and "evidence" in sp["versions"]["9.1"])
        head = (Path(rep) / "mymod-flashlight-9.1.progress.log").read_text().splitlines()[0]
        ok &= check("gabungan+shard: log versi dibuka baris SHARDS yang menyebut log shard",
                    " SHARDS 3 " in head and "mymod-scenario-9.1-s1.progress.log" in head
                    and "mymod-scenario-9.1-s2.progress.log" in head)
        ok &= check("gabungan+shard: pesan pembagian di stderr", "dibagi 3 container" in err)
    # Mandiri: shard gagal -> exit 1, file tetap lengkap
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 7)
        fake = ShardChild(names, fail={"s05"})
        rc, _err = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                              "--reports-dir", rep, "--per-version", "--scenario-shards", "2"],
                             fake)
        sp = json.loads((Path(rep) / "mymod-scenario-9.1.json").read_text())
        ok &= check("mandiri+shard: anak utama ps-scenario-run --shard 0/2, skenario gagal di "
                    "shard 1 -> exit 1, file lengkap & pass False",
                    rc == 1 and any(c[c.index("--shard") + 1] == "0/2" for c in fake.cmds)
                    and len(sp["versions"]["9.1"]["scenarios"]) == 7
                    and sp["versions"]["9.1"]["pass"] is False)
    # Shard hilang -> versi tak berbukti Lapis 5, flashlight tetap ditulis
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 7)
        fake = ShardChild(names, lost={("8.1", 2)})
        rc, err = _run_main(["--layer", "flashlight,scenario", "--module", m, "--versions",
                             "9.1,8.1", "--reports-dir", rep, "--per-version",
                             "--scenario-shards", "3"], fake)
        ok &= check("shard hilang: exit 1, scenario 8.1 tak ditulis, 9.1 & flashlight 8.1 ada",
                    rc == 1 and "8.1#s2" in err
                    and not (Path(rep) / "mymod-scenario-8.1.json").exists()
                    and (Path(rep) / "mymod-scenario-9.1.json").is_file()
                    and (Path(rep) / "mymod-flashlight-8.1.json").is_file())
    # Shard menolak input -> exit 2
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 7)
        fake = ShardChild(names, reject={("9.1", 1)})
        rc, _err = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                              "--reports-dir", rep, "--scenario-shards", "3"], fake)
        ok &= check("shard exit 2 -> run exit 2", rc == 2)
    # Validasi flag
    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _scen_mod_n(tmp, 7)
        fake = ShardChild(names)
        rc1, _e = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--scenario-shards", "2"], fake)
        rc2, _e = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--scenario-shards", "0"], fake)
        rc3, _e = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--", "--shard", "0/2"], fake)
        ok &= check("--scenario-shards di lapis flashlight / nilai 0 / --shard di passthrough "
                    "-> exit 2 tanpa anak", (rc1, rc2, rc3) == (2, 2, 2) and fake.cmds == [])
        fake = ShardChild(names)
        rc, _e = _run_main(["--layer", "scenario", "--module", m, "--versions", "9.1",
                            "--reports-dir", rep], fake)
        ok &= check("auto dgn 7 skenario -> tanpa shard (satu anak, tanpa --shard)",
                    rc == 0 and len(fake.cmds) == 1 and "--shard" not in fake.cmds[0])
    return ok


def _write_pv(rep, layer, ver, mtime, top=None):
    """Tulis satu file lapis per-versi persisten (bentuk seperti keluaran --per-version)."""
    p = Path(rep) / f"mymod-{layer}-{ver}.json"
    payload = {"module": "m", "docker_available": True, "status": "ran", "pass": True,
               "versions": {ver: {"pass": True}}}
    if top:
        payload.update(top)
    p.write_text(json.dumps(payload), encoding="utf-8")
    os.utime(p, (mtime, mtime))
    return p


def test_merge_only():
    """--merge-only: satukan file per-versi persisten jadi kanonik, tanpa men-spawn apa pun."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "flashlight", "1.7.8", 100)  # tertua
        _write_pv(rep, "flashlight", "8.1", 300)
        _write_pv(rep, "flashlight", "9.1", 200)
        fake = FakeChildren()
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "1.7.8,8.1,9.1",
                           "--reports-dir", rep, "--merge-only"], fake)
        out = Path(rep) / "mymod-flashlight.json"
        ok &= check("merge-only: exit 0 & kanonik ditulis", rc == 0 and out.is_file())
        ok &= check("merge-only TAK men-spawn anak sama sekali (hanya menyatukan)", fake.cmds == [])
        merged = json.loads(out.read_text())
        ok &= check("merge-only: kanonik = union ketiga versi",
                    set(merged["versions"]) == {"1.7.8", "8.1", "9.1"})
        # mtime = bukti TERTUA: kanonik tak boleh tampak lebih segar dari bukti terbasinya, jadi
        # source yang diedit sesudah salah satu versi dikonvergensi tetap membasikan kanonik.
        ok &= check("merge-only: mtime kanonik = min(bukti), bukan sekarang",
                    abs(out.stat().st_mtime - 100) < 1)

    # Versi tanpa file per-versi -> dihilangkan (bukan dikarang), exit 1, disebut.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "flashlight", "8.1", 300)
        _write_pv(rep, "flashlight", "9.1", 200)
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "1.7.8,8.1,9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        ok &= check("merge-only: versi hilang -> exit 1 & DISEBUT", rc == 1 and "1.7.8" in err)
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("merge-only: versi hilang dihilangkan dari kanonik (ready jatuh di agregat)",
                    set(merged["versions"]) == {"8.1", "9.1"})

    # Nol file per-versi -> kanonik TAK ditulis (tak ada bukti untuk disatukan), exit 1.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        ok &= check("merge-only: nol bukti -> exit 1, kanonik TAK ditulis",
                    rc == 1 and not (Path(rep) / "mymod-flashlight.json").exists())

    # Skalar top-level bertentangan -> bukti tak konsisten -> exit 2 (bukan pilih senyap).
    # Dipakai ps_domain, BUKAN screenshot_dir: yang terakhir kini kunci union (stempel run
    # berbeda antar invokasi adalah bukti sehat), jadi memakainya di sini akan menguji
    # kebalikan dari kontrak yang berlaku.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "scenario", "8.1", 100, top={"ps_domain": "localhost:8000"})
        _write_pv(rep, "scenario", "9.1", 200, top={"ps_domain": "shop.test:9000"})
        rc, err = _run_main(["--layer", "scenario", "--module", m, "--versions", "8.1,9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        ok &= check("merge-only: skalar top-level bertentangan -> exit 2",
                    rc == 2 and "berbeda antar bukti" in err
                    and not (Path(rep) / "mymod-scenario.json").exists())

    # Kontrol positif untuk kelas yang baru dibuka: stempel run berbeda LOLOS dan terkumpul.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "scenario", "8.1", 100, top={"screenshot_dir": "/shots/run-A"})
        _write_pv(rep, "scenario", "9.1", 200, top={"screenshot_dir": "/shots/run-B"})
        rc, err = _run_main(["--layer", "scenario", "--module", m, "--versions", "8.1,9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        canon = Path(rep) / "mymod-scenario.json"
        ok &= check("merge-only: stempel run berbeda -> exit 0 & kedua folder terkumpul",
                    rc == 0 and canon.exists()
                    and json.loads(canon.read_text())["screenshot_dir"]
                        == ["/shots/run-A", "/shots/run-B"])

    # File per-versi terpotong (versions bukan object) -> gerbang bentuk -> exit 2 (tak menyelinap).
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "flashlight", "8.1", 100)
        bad = Path(rep) / "mymod-flashlight-9.1.json"
        bad.write_text(json.dumps({"module": "m", "versions": {"9.1": "bukan-object"}}), encoding="utf-8")
        os.utime(bad, (200, 200))
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "8.1,9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        ok &= check("merge-only: file per-versi cacat -> gerbang bentuk -> exit 2",
                    rc == 2 and "gerbang bentuk" in err
                    and not (Path(rep) / "mymod-flashlight.json").exists())

    # Review-A: file per-versi KOSONG (versions {}) = tak berbukti -> versi masuk missing (exit 1
    # & disebut), BUKAN menyelinap hilang dengan exit 0 (present-kosong dulu lebih longgar dari
    # absen — kebalikan arah degrade jujur). Cermin guard collect() di jalur run nyata.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "flashlight", "8.1", 100)
        empty = Path(rep) / "mymod-flashlight-9.1.json"
        empty.write_text(json.dumps({"module": "m", "status": "skipped", "versions": {}}),
                         encoding="utf-8")
        os.utime(empty, (200, 200))
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "8.1,9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("merge-only: file KOSONG -> versi itu missing (exit 1 & disebut), bukan exit 0",
                    rc == 1 and "9.1" in err and set(merged["versions"]) == {"8.1"})

    # Review-B: file salah-label (nama -9.1 tapi isi versi 8.1) -> exit 2, bukan diam-diam merge
    # 8.1 & biarkan 9.1 tak berbukti. Identitas by-construction DITEGAKKAN pada baca (merge-only
    # memakan file yang tak ditulisnya sendiri). Cermin guard stray di collect().
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "scenario", "8.1", 100)
        mis = Path(rep) / "mymod-scenario-9.1.json"
        mis.write_text(json.dumps({"module": "m", "status": "ran", "pass": True,
                                   "versions": {"8.1": {"pass": True}}}), encoding="utf-8")
        os.utime(mis, (200, 200))
        rc, err = _run_main(["--layer", "scenario", "--module", m, "--versions", "8.1,9.1",
                             "--reports-dir", rep, "--merge-only"], FakeChildren())
        ok &= check("merge-only: file salah-label (isi versi lain) -> exit 2 (identitas ditegakkan)",
                    rc == 2 and "salah-label" in err
                    and not (Path(rep) / "mymod-scenario.json").exists())

    # Review-C: kanonik ber-pass:false tanpa versi hilang -> exit 1 (dulu `1 if missing else 0`
    # MENGABAIKAN pass -> exit 0, gerbang CI terbaca hijau atas lapis yang gagal).
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        _write_pv(rep, "flashlight", "8.1", 100)
        fail = Path(rep) / "mymod-flashlight-9.1.json"
        fail.write_text(json.dumps({"module": "m", "status": "ran", "pass": False,
                                    "versions": {"9.1": {"pass": False}}}), encoding="utf-8")
        os.utime(fail, (200, 200))
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "8.1,9.1",
                           "--reports-dir", rep, "--merge-only"], FakeChildren())
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("merge-only: ada versi gagal (pass:false) -> exit 1 (exit code tak berbohong)",
                    rc == 1 and merged.get("pass") is False)

    # Seluruh lapis tak tersedia (semua file skip) -> exit 0 degrade jujur + kanonik skip-shape,
    # MENGIKUTI run serial. Bukan exit 1 (itu akan menjatuhkan runner tanpa Docker jadi "gagal").
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        for v in ("8.1", "9.1"):
            p = Path(rep) / f"mymod-flashlight-{v}.json"
            p.write_text(json.dumps({"module": "m", "status": "skipped",
                                     "reason": "Docker tidak tersedia", "versions": {}}),
                         encoding="utf-8")
            os.utime(p, (100, 100))
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "8.1,9.1",
                           "--reports-dir", rep, "--merge-only"], FakeChildren())
        merged = json.loads((Path(rep) / "mymod-flashlight.json").read_text())
        ok &= check("merge-only: SEMUA skip -> exit 0 (degrade jujur, seperti run serial)",
                    rc == 0 and merged.get("status") == "skipped" and "pass" not in merged)
    return ok


def test_modes_exclusive_and_passthrough():
    """Guard: dua mode saling eksklusif; merge-only menolak passthrough (tak ada yang dijalankan)."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--per-version", "--merge-only"], FakeChildren())
        ok &= check("--per-version + --merge-only -> exit 2 (saling eksklusif)",
                    rc == 2 and "saling eksklusif" in err)
        rc2, err2 = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                               "--reports-dir", rep, "--merge-only", "--", "--tag-map", "x"],
                              FakeChildren())
        ok &= check("--merge-only + passthrough -> exit 2 (tak ada yang dijalankan)",
                    rc2 == 2 and "passthrough" in err2)
    return ok


# --- Lapis 4: histori per sel (spec-psm-e2e-cap2-cap6-cell-evidence) ---------------------
# Kunci Fields kontrak (cell-contract.md > Evidence record > Fields) + boot_wall_clock & boot_log.
CONTRACT_FIELDS = (
    "version", "browser", "started_at", "finished_at", "boot", "boot_id", "session",
    "browser_mode", "scenario_set", "scenarios_run", "source_fingerprint", "image_tag", "run_id",
    "job_id", "tier", "state", "conclusive", "reason", "errors", "install", "launch_error",
    "bo_authed", "findings", "inconclusive", "authored_assertions", "scenario_notes",
    "browser_notes", "parallel_only", "console_errors", "screenshots", "scenario_spans",
    "phase_durations", "boot_phases", "keeper_boot", "wall_clock", "extra_modules",
    "skipped_scenarios")
RECORD_FIELDS = set(CONTRACT_FIELDS) | {"boot_wall_clock", "boot_log", "code_fingerprint",
                                        "scenario_counts", "spec_files", "spec_free_fingerprint",
                                        "scenario_reuse", "shards"}
PL = mod.plan_layers()


def _iso(offset=0.0):
    from datetime import datetime, timedelta, timezone
    return (datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)
            + timedelta(seconds=offset)).isoformat(timespec="microseconds")


def _child_payload(ver, engines, *, kind="pass", available=None, tag=None):
    """Output anak berbentuk ps-e2e-run (sel dari _new_cell milik anak asli)."""
    e2e = mod.e2e_module()
    vres = {"run_id": "c0ffee000001", "boot": "cold", "boot_id": "c0ffee000001",
            "image_tag": tag or f"{ver}-img", "browser_mode": "sequential",
            "boot_phases": {"pull": {"seconds": 1.0, "outcome": "ok"}},
            "boot_wall_clock": 42.5, "boot_log": None, "errors": [],
            "install": {"ok": True}, "scenario_notes": [], "cells": {}}
    for i, e in enumerate(engines):
        cell = e2e._new_cell()
        if kind in ("install", "boot"):
            pass  # engine tak pernah jalan: started_at/finished_at None, tanpa browser:<engine>
        else:
            cell.update({"started_at": _iso(10 * i), "finished_at": _iso(10 * i + 7.25),
                         "scenarios_run": ["psm-universal-smoke", "a"],
                         "findings": ([{"scenario": "a", "action": "expect_text", "step": 3}]
                                      if kind == "fail" else []),
                         "inconclusive": [], "authored_assertions": 2, "bo_authed": True,
                         "console_errors": 0, "screenshots": [],
                         "phase_durations": {f"browser:{e}": {"seconds": 7.2,
                                                                "outcome": "ok"}}})
        vres["cells"][e] = cell
    if kind == "install":
        vres["install"] = {"ok": False, "output": "boom"}
        vres["errors"] = ["install gagal"]
    if kind == "boot":
        vres["install"] = None
        vres["errors"] = ["wait-healthy: timeout"]
        vres["boot_log"] = "db: crash"
    return {"module": "mymod", "status": "ran", "e2e_available": True,
            "browsers": list(engines),
            "browsers_available": list(engines) if available is None else available,
            "versions": {ver: vres}}


# Sentinel input-error yang ditulis ps-e2e-run ke -o sebelum exit 2 (Runner > Output).
_INPUT_ERR = {"status": "input-error"}


class E2EChild:
    """Anak ps-e2e-run palsu. `behave(ver, engines) -> (payload|None|str, rc)`; str = teks mentah.

    Merekam perintah & urutan selesai; `delay` per versi mengatur urutan selesai.
    """

    def __init__(self, behave=None, delay=None, hook=None):
        self.cmds, self.done = [], []
        self.behave = behave or (lambda ver, engines: (_child_payload(ver, engines), 0))
        self.delay = delay or {}
        self.hook = hook

    def __call__(self, cmd):
        self.cmds.append(list(cmd))
        ver = _ver_of(cmd)
        engines = cmd[cmd.index("--engines") + 1].split(",")
        time.sleep(self.delay.get(ver, 0))
        if self.hook:
            self.hook(ver)
        payload, rc = self.behave(ver, engines)
        if isinstance(payload, str):
            Path(_out_of(cmd)).write_text(payload, encoding="utf-8")
        elif payload is not None:
            Path(_out_of(cmd)).write_text(json.dumps(payload), encoding="utf-8")
        self.done.append(ver)
        if isinstance(rc, BaseException):
            raise rc
        return rc

    def arg(self, flag):
        return [c[c.index(flag) + 1] if flag in c else None for c in self.cmds]


def _cfg(tmp, versions="1.7.8,8.1,9.1", browsers="chromium,firefox", name="psm-config.json",
         **more):
    """Config test Lapis 4. Test lama (CAP-3/5/7) memegang mode `shared` — satu container per
    versi — supaya tetap jadi regresi mode opt-in itu; mode default `isolated` diuji
    `test_e2e_isolated_*` (key absen, atau `psm_e2e_browser_mode=None` di sini = absen)."""
    p = Path(tmp) / name
    data = {"psm_target_versions": versions, "psm_e2e_browsers": browsers,
            "psm_e2e_browser_mode": "shared"}
    data.update(more)
    data = {k: v for k, v in data.items() if v is not None}
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


def _e2e_env(tmp):
    rep = str(Path(tmp) / "reports")
    Path(rep).mkdir(exist_ok=True)
    m = _mod_dir(tmp)
    Path(m, "mymod.php").write_text("<?php\n", encoding="utf-8")
    return rep, m


def _e2e(rep, m, cfg, *scope, extra=(), session=SESSION, more=(), tier="0"):
    """argv run Lapis 4; `--tier` (wajib) default `0`, `tier=None` = tanpa `--tier`."""
    argv = ["--layer", "e2e", "--module", m, "--reports-dir", rep, *scope]
    if cfg:
        argv += ["--config", cfg]
    if session:
        argv += ["--session", session]
    if tier is not None:
        argv += ["--tier", tier]
    argv += list(more)
    if extra:
        argv += ["--", *extra]
    return argv


def _hist(rep, ver, browser):
    return PL.read_history(PL.history_path(rep, "mymod", ver, browser), ver, browser)[0]


def _line(out):
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return json.loads(lines[-1]) if lines else None


def _no_layer_files(rep):
    return not list(Path(rep).glob("mymod-e2e*.json"))


def test_e2e_input_errors():
    """Tiap error input Lapis 4 -> exit 2 SEBELUM spawn, tanpa baris output."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        inside_shots = str(Path(m) / "shots")
        cases = [
            ("tanpa --cells/--versions", _e2e(rep, m, cfg)),
            ("--cells DAN --versions", _e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                            "--versions", "9.1")),
            ("--session absen", _e2e(rep, m, cfg, "--versions", "9.1", session=None)),
            ("--session salah bentuk", _e2e(rep, m, cfg, "--versions", "9.1", session="ABC")),
            ("--session 15 karakter", _e2e(rep, m, cfg, "--versions", "9.1",
                                           session="abcdefghij01234")),
            ("token --cells tanpa ':'", _e2e(rep, m, cfg, "--cells", "9.1")),
            ("token --cells kosong", _e2e(rep, m, cfg, "--cells", "9.1:chromium,,8.1:firefox")),
            ("token --cells koma di ujung", _e2e(rep, m, cfg, "--cells", "9.1:chromium,")),
            ("browser kosong di sel", _e2e(rep, m, cfg, "--cells", "9.1:chromium+")),
            ("browser berulang di satu sel", _e2e(rep, m, cfg, "--cells",
                                                  "9.1:chromium+chromium")),
            ("versi berulang di --cells", _e2e(rep, m, cfg, "--cells",
                                               "9.1:chromium,9.1:firefox")),
            ("versi --cells bukan string terkonfigurasi", _e2e(rep, m, cfg, "--cells",
                                                               "9.1.0:chromium")),
            ("browser di luar himpunan", _e2e(rep, m, cfg, "--cells", "9.1:webkit")),
            ("versi di luar himpunan", _e2e(rep, m, cfg, "--cells", "7.0:chromium")),
            ("--versions bukan string terkonfigurasi", _e2e(rep, m, cfg, "--versions", "9.1.0")),
            ("--versions kosong", _e2e(rep, m, cfg, "--versions", " , ")),
            ("--per-version", _e2e(rep, m, cfg, "--versions", "9.1", more=["--per-version"])),
            ("reports dir = akar module", _e2e(m, m, cfg, "--versions", "9.1")),
            ("--screenshot-dir di module, di luar reports", _e2e(
                rep, m, cfg, "--versions", "9.1", extra=["--screenshot-dir", inside_shots])),
            ("--browsers di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                               extra=["--browsers", "chromium"])),
            ("--engines di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                              extra=["--engines=chromium"])),
            ("--config di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                             extra=["--config", cfg])),
            ("singkatan --brow di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                                     extra=["--brow", "chromium"])),
            ("config tak terbaca", _e2e(rep, m, str(Path(tmp) / "absen.json"),
                                        "--versions", "9.1")),
            ("config engine webkitx", _e2e(rep, m, _cfg(tmp, browsers="chromium,webkitx",
                                                     name="webkitx.json"),
                                           "--versions", "9.1")),
        ]
        cfg_bad = {
            "config 9.1 + 9.1.0": {"psm_target_versions": "9.1,9.1.0"},
            "config list kosong": {"psm_target_versions": []},
            "config versi tak bertitik": {"psm_target_versions": "9.x"},
            "config bukan objek": [1, 2],
            "config tag map bukan string": {"psm_flashlight_tag_map": {"9.1": "x"}},
            "config startup timeout bukan bilangan": {"psm_flashlight_startup_timeout": "abc"},
            "config slot wait is not a number": {"psm_e2e_slot_wait": "long"},
            "config slot wait below 1": {"psm_e2e_slot_wait": "0"},
        }
        for i, (name, data) in enumerate(cfg_bad.items()):
            p = Path(tmp) / f"bad{i}.json"
            p.write_text(json.dumps(data), encoding="utf-8")
            cases.append((name, _e2e(rep, m, str(p), "--versions", "9.1")))
        cases += [
            ("--cells dgn lapis flashlight", ["--layer", "flashlight", "--module", m,
                                               "--reports-dir", rep, "--versions", "9.1",
                                               "--cells", "9.1:chromium"]),
            ("--session salah bentuk dgn lapis scenario", ["--layer", "scenario", "--module", m,
                                                           "--reports-dir", rep, "--versions",
                                                           "9.1", "--session", "BAD"]),
            ("--session dgn --merge-only lapis flashlight", ["--layer", "flashlight", "--module",
                                                             m, "--reports-dir", rep,
                                                             "--versions", "9.1", "--merge-only",
                                                             "--session", SESSION]),
        ]
        for name, argv in cases:
            fake = E2EChild()
            rc, err, out = _run_full(argv, fake)
            ok &= check(f"input error: {name} -> exit 2, tak spawn, tanpa baris output",
                        rc == 2 and fake.cmds == [] and out.strip() == "" and "error" in err)
        ok &= check("tak ada histori tertulis oleh error input",
                    not list(Path(rep).glob("*.jsonl")))
        # Kontrol positif: --screenshot-dir di dalam reports dir yang ada DI DALAM module sah.
        rep_in = str(Path(m) / "reports")
        Path(rep_in).mkdir()
        fake = E2EChild()
        rc, err, _out = _run_full(_e2e(rep_in, m, cfg, "--versions", "9.1",
                                       extra=["--screenshot-dir", str(Path(rep_in) / "shots")]),
                                  fake)
        ok &= check("kontrol: reports & screenshot dir di dalam module (screenshot di reports) sah",
                    rc == 0 and len(fake.cmds) == 1)
        ok &= check("kontrol: --config 'startup timeout' bilangan string diterima",
                    _run_full(_e2e(rep, m, _cfg(tmp, name="t60.json",
                                        psm_flashlight_startup_timeout="60"),
                                   "--versions", "9.1"), E2EChild())[0] == 0)
    return ok


def test_reserved_on_other_layers():
    """Cek reserved (termasuk --config/--browsers/--engines & singkatannya) berlaku SEMUA lapis."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        for extra in (["--browsers", "chromium"], ["--config=x.json"], ["--engines", "firefox"],
                      ["--conf", "x"], ["--engi", "x"]):
            for layer in ("flashlight", "scenario"):
                fake = FakeChildren()
                rc, err = _run_main(["--layer", layer, "--module", m, "--versions", "9.1",
                                     "--reports-dir", rep, "--", *extra], fake)
                ok &= check(f"{layer}: passthrough {extra[0]} -> exit 2, tak spawn",
                            rc == 2 and fake.cmds == [] and "passthrough" in err)
        # --config diteruskan ke tiap anak lapis lain, dan --versions harus bagian darinya.
        good = Path(tmp) / "cfg.json"
        good.write_text('{"psm_target_versions": "8.1,9.1"}', encoding="utf-8")
        fake = FakeChildren()
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1,8.1",
                           "--reports-dir", rep, "--config", str(good)], fake)
        ok &= check("flashlight: --config diteruskan ke SETIAP anak",
                    rc == 0 and fake.extra_of("--config") == [str(good)] * 2)
        for layer in ("flashlight", "scenario"):
            fake = FakeChildren()
            rc, err = _run_main(["--layer", layer, "--module", m, "--versions", "1.7.8,9.1",
                                 "--reports-dir", rep, "--config", str(good)], fake)
            ok &= check(f"{layer}: --versions di luar --config -> exit 2, tak spawn",
                        rc == 2 and fake.cmds == [] and "1.7.8 bukan versi terkonfigurasi" in err)
        bogus = Path(tmp) / "bogus.json"
        bogus.write_text('{"psm_e2e_browsers": "webkitx"}', encoding="utf-8")
        fake = FakeChildren()
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep, "--config", str(bogus)], fake)
        ok &= check("flashlight: --config rusak -> exit 2, tak spawn", rc == 2 and fake.cmds == [])
    # --config yang melebar dari psm_target_versions project ditolak di sini, sebelum anak mana pun.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "_bmad" / "psm" / "scripts").mkdir(parents=True)
        (root / "_bmad" / "config.toml").write_text("[modules.psm]\n", encoding="utf-8")
        (root / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py").write_text(
            'print("9.1")\n', encoding="utf-8")
        m = _mod_dir(str(root))
        rep = str(root / "rep")
        Path(rep).mkdir()
        wide = root / "rep" / "wide.json"
        wide.write_text('{"psm_target_versions": "8.1,9.1"}', encoding="utf-8")
        for layer in ("flashlight", "scenario"):
            fake = FakeChildren()
            rc, err = _run_main(["--layer", layer, "--module", m, "--versions", "8.1,9.1",
                                 "--reports-dir", rep, "--config", str(wide)], fake)
            ok &= check(f"{layer}: --config melebar dari config project -> exit 2, tak spawn",
                        rc == 2 and fake.cmds == [] and "di luar psm_target_versions project" in err)
        wide.write_text('{"psm_target_versions": "8.1,9.1", '
                        '"psm_target_versions_confirmed_by": "psm-cross-version"}', encoding="utf-8")
        fake = FakeChildren()
        rc, _ = _run_main(["--layer", "flashlight", "--module", m, "--versions", "8.1,9.1",
                           "--reports-dir", rep, "--config", str(wide)], fake)
        ok &= check("flashlight: --config melebar bertanda persetujuan -> jalan", rc == 0 and len(fake.cmds) == 2)
    return ok


def test_e2e_ac3():
    """AC3: --versions 9.1 + anak sukses -> tepat satu rekaman per browser terkonfigurasi 9.1."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild()
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1"), fake)
        line = _line(out)
        ok &= check("AC3: exit 0", rc == 0)
        ok &= check("AC3: satu anak, --versions 9.1, --engines = browser terkonfigurasi",
                    len(fake.cmds) == 1 and _ver_of(fake.cmds[0]) == "9.1"
                    and fake.arg("--engines") == ["chromium,firefox"])
        ok &= check("AC3: anak menerima --config, tanpa --browsers",
                    fake.arg("--config") == [cfg] and "--browsers" not in fake.cmds[0])
        ok &= check("AC3: tepat satu rekaman per browser 9.1",
                    len(_hist(rep, "9.1", "chromium")) == 1
                    and len(_hist(rep, "9.1", "firefox")) == 1)
        ok &= check("AC3: versi lain tak tersentuh",
                    sorted(p.name for p in Path(rep).glob("*.jsonl"))
                    == ["mymod-e2e-9.1-chromium.jsonl", "mymod-e2e-9.1-firefox.jsonl"])
        ok &= check("AC3: tak ada <module>-e2e*.json", _no_layer_files(rep))
        cells = line.pop("cells", None) or {}
        ok &= check("baris output: ran, appended, fingerprint = source_fingerprint sekarang",
                    line == {"e2e_status": "ran", "reason": None,
                             "appended": ["9.1:chromium", "9.1:firefox"],
                             "source_fingerprint": PL.source_fingerprint(m, rep)})
        ok &= check("baris output: cells = vonis per sel run ini + path histori .jsonl-nya",
                    sorted(cells) == ["9.1:chromium", "9.1:firefox"]
                    and all(c["history"].endswith(f"mymod-e2e-{k.replace(':', '-')}.jsonl")
                            and Path(c["history"]).is_file()
                            and c["state"] == _hist(rep, *k.split(":"))[-1]["state"]
                            for k, c in cells.items()))
        ok &= check("baris output adalah satu-satunya isi stdout", len(out.strip().splitlines()) == 1)
    return ok


def test_e2e_record_fields():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, browsers="chromium,firefox",
                   psm_flashlight_tag_map="1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx")
        job = "mymod-e2e-1200-abcd"

        def behave(ver, engines):
            return _child_payload(ver, engines, tag="9.1.4-nginx"), 0
        child = E2EChild(behave)
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:firefox",
                                       more=["--job-id", job]), child)
        recs = _hist(rep, "9.1", "firefox")
        r = recs[0] if recs else {}
        ok &= check("rekaman: kunci PERSIS Fields + boot_wall_clock + boot_log",
                    set(r) == RECORD_FIELDS and set(mod.RECORD_KEYS) == RECORD_FIELDS)
        ok &= check("rekaman: field runner (session, fingerprint, job_id, tier 0, keeper_boot null)",
                    r.get("session") == SESSION and r.get("job_id") == job
                    and r.get("source_fingerprint") == _line(out)["source_fingerprint"]
                    and type(r.get("tier")) is int and r.get("tier") == 0
                    and r.get("keeper_boot") is None)
        ok &= check("rekaman: state/conclusive/reason dari derive_state",
                    (r.get("state"), r.get("conclusive"), r.get("reason")) == ("pass", True, None))
        ok &= check("rekaman: field level-versi anak disalin apa adanya",
                    r.get("boot") == "cold" and r.get("boot_id") == "c0ffee000001"
                    and r.get("run_id") == child.arg("--run-id")[0]
                    and r.get("image_tag") == "9.1.4-nginx"
                    and r.get("browser_mode") == "sequential" and r.get("boot_wall_clock") == 42.5
                    and r.get("boot_phases") == {"pull": {"seconds": 1.0, "outcome": "ok"}}
                    and r.get("boot_log") is None and r.get("install") == {"ok": True}
                    and r.get("errors") == [] and r.get("scenario_notes") == [])
        ok &= check("rekaman: field sel anak (timestamp, phase_durations, scenario_set)",
                    r.get("started_at") == _iso(0) and r.get("finished_at") == _iso(7.25)
                    and (r.get("phase_durations") or {}).get("browser:firefox")
                    == {"seconds": 7.2, "outcome": "ok"}
                    and set(r["phase_durations"]) == {"browser:firefox", "wait-slots"}
                    and r["phase_durations"]["wait-slots"]["outcome"] == "ok"
                    and r.get("scenario_set") == "full" and r.get("authored_assertions") == 2)
        ok &= check("rekaman: wall_clock = finished_at - started_at", r.get("wall_clock") == 7.25)
        ok &= check("rekaman: pembaca plan menilainya passing gate-grade",
                    bool(recs) and PL.is_passing_gate_grade(
                        r, PL.source_fingerprint(m, rep), "9.1.4-nginx"))
        ok &= check("hanya sel yang diminta (9.1:firefox) yang di-append",
                    rc == 0 and _hist(rep, "9.1", "chromium") == [])

        # Rekaman crash punya kunci yang sama persis.
        rc2, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", "8.1:chromium"),
                                E2EChild(lambda v, e: (None, 1)))
        c = (_hist(rep, "8.1", "chromium") or [{}])[0]
        ok &= check("rekaman crash: kunci PERSIS sama", set(c) == RECORD_FIELDS and rc2 == 1)
    return ok


def test_e2e_crash_and_shape():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fl = mod.flashlight()
        crash_child = E2EChild(lambda v, e: (None, 1))
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1"), crash_child)
        recs = _hist(rep, "9.1", "chromium") + _hist(rep, "9.1", "firefox")
        ok &= check("crash: anak exit 1 tanpa output -> exit 1", rc == 1)
        ok &= check("crash: satu rekaman inconclusive/crash per sel diadmisi",
                    len(recs) == 2 and all((r["state"], r["conclusive"], r["reason"])
                                           == ("inconclusive", False, "crash") for r in recs))
        ok &= check("crash: run_id = RUN_ID klaim versi (--run-id anak), image_tag = tag ter-resolve",
                    all(r["run_id"] == crash_child.arg("--run-id")[0] != fl.RUN_ID
                        and r["image_tag"] == mod.flashlight().DEFAULT_TAG_MAP["9.1"] for r in recs))
        ok &= check("crash: field level-versi lain null, timestamp diisi (UTC valid)",
                    all(r["boot"] is None and r["install"] is None and r["boot_log"] is None
                        and PL.parse_utc(r["started_at"]) and PL.parse_utc(r["finished_at"])
                        and r["wall_clock"] >= 0 for r in recs))
        ok &= check("crash: baris output ran", _line(out)["e2e_status"] == "ran")

        shapes = {
            "JSON rusak": ("{bukan json", 1),
            "versi nyasar": (lambda v, e: {**_child_payload(v, e),
                                           "versions": {**_child_payload(v, e)["versions"],
                                                        "7.0": {"cells": {}}}}, 3),
            "cells bukan objek": (lambda v, e: {**_child_payload(v, e),
                                                "versions": {v: {"cells": ["x"]}}}, 1),
            "bukan objek": ("[1, 2]", 0),
        }
        for name, (payload, code) in shapes.items():
            ver = "8.1"
            before = len(_hist(rep, ver, "chromium"))

            def behave(v, e, payload=payload, code=code):
                return (payload(v, e) if callable(payload) else payload), code
            rc_s, _e2, out_s = _run_full(_e2e(rep, m, cfg, "--cells", "8.1:chromium"),
                                         E2EChild(behave))
            new = _hist(rep, ver, "chromium")[before:]
            ok &= check(f"bentuk salah ({name}) -> crash, bukan exit 2",
                        rc_s == 1 and len(new) == 1 and new[0]["reason"] == "crash"
                        and _line(out_s)["appended"] == ["8.1:chromium"])

        # Sel di luar yang diadmisi tak di-append; engine diadmisi tanpa sel padahal tersedia -> crash.
        def extra_cell(v, e):
            p = _child_payload(v, ["chromium", "firefox"])
            del p["versions"][v]["cells"]["chromium"]
            p["browsers_available"] = ["chromium", "firefox"]
            return p, 0
        rc_x, err_x, _o = _run_full(_e2e(rep, m, cfg, "--cells", "1.7.8:chromium"),
                                    E2EChild(extra_cell))
        ok &= check("sel tak diadmisi (firefox) tak di-append & dicatat di stderr",
                    _hist(rep, "1.7.8", "firefox") == [] and "firefox" in err_x)
        ok &= check("engine diadmisi tersedia tapi tanpa sel -> crash",
                    rc_x == 1 and [r["reason"] for r in _hist(rep, "1.7.8", "chromium")] == ["crash"])
    return ok


def test_e2e_install_boot_failure():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        for kind, reason, ver in (("install", "install", "9.1"), ("boot", "errors", "8.1")):
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--versions", ver),
                                       E2EChild(lambda v, e, k=kind: (_child_payload(v, e, kind=k), 1)))
            recs = _hist(rep, ver, "chromium") + _hist(rep, ver, "firefox")
            ok &= check(f"{kind} gagal -> satu rekaman per engine, reason {reason} (bukan crash)",
                        rc == 1 and len(recs) == 2
                        and all((r["state"], r["reason"]) == ("inconclusive", reason) for r in recs))
            ok &= check(f"{kind} gagal: started_at/finished_at diisi ps-run-layer",
                        all(PL.parse_utc(r["started_at"]) and PL.parse_utc(r["finished_at"])
                            for r in recs))
        boot = _hist(rep, "8.1", "chromium")[0]
        ok &= check("boot gagal: install null, errors & boot_log dari anak",
                    boot["install"] is None and boot["errors"] == ["wait-healthy: timeout"]
                    and boot["boot_log"] == "db: crash")
    return ok


def test_e2e_probe_drop_and_fail():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)

        def drop(v, e):
            p = _child_payload(v, ["chromium"], available=["chromium"])
            return p, 0
        drop_child = E2EChild(drop)
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1"), drop_child)
        ff = (_hist(rep, "9.1", "firefox") or [{}])[0]
        ok &= check("probe drop: firefox -> browser-unavailable",
                    (ff.get("state"), ff.get("reason")) == ("inconclusive", "browser-unavailable"))
        ok &= check("probe drop: field level-versi anak ikut di rekaman browser-unavailable",
                    ff.get("boot") == "cold" and ff.get("run_id") == drop_child.arg("--run-id")[0]
                    and ff.get("scenario_set") is None)
        ok &= check("probe drop: chromium tetap pass; exit 1 (ada inconclusive)",
                    _hist(rep, "9.1", "chromium")[0]["state"] == "pass" and rc == 1
                    and _line(out)["appended"] == ["9.1:chromium", "9.1:firefox"])

        rc3, _e, out3 = _run_full(_e2e(rep, m, cfg, "--cells", "8.1:chromium+firefox"),
                                  E2EChild(lambda v, e: (_child_payload(v, e, kind="fail"), 3)))
        ok &= check("sel fail -> rekaman fail, exit 3, baris output ran",
                    rc3 == 3 and _hist(rep, "8.1", "firefox")[0]["state"] == "fail"
                    and _line(out3)["e2e_status"] == "ran")
    return ok


def _log_lines(rep, ver):
    p = Path(rep) / f"mymod-e2e-{ver}.progress.log"
    return p.read_text(encoding="utf-8").splitlines() if p.is_file() else []


def _tok(line):
    """(TOKEN, sisa) satu baris log kemajuan: <iso> job= pid= run= v= TOKEN ..."""
    parts = line.split()
    return (parts[5] if len(parts) > 5 else None), " ".join(parts[6:])


def test_e2e_child_exit2():
    """I/O 'Child exit 2': sel antre -> not-run `input-error after <ver>`, versi itu nihil, exit 2."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild(lambda v, e: (_INPUT_ERR, 2) if v == "1.7.8"
                        else (_child_payload(v, e), 0))
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                      "1.7.8:chromium,8.1:chromium,9.1:firefox",
                                      more=["--slots", "1"]), fake)
        ok &= check("anak pertama exit 2 (--slots 1) -> tak ada anak lain dimulai",
                    [_ver_of(c) for c in fake.cmds] == ["1.7.8"])
        ok &= check("anak exit 2 -> versi itu sendiri tanpa rekaman, exit 2",
                    rc == 2 and _hist(rep, "1.7.8", "chromium") == [])
        nr = _hist(rep, "8.1", "chromium") + _hist(rep, "9.1", "firefox")
        ok &= check("anak exit 2 -> sel antre not-run `input-error after 1.7.8`",
                    len(nr) == 2 and all((r["state"], r["conclusive"], r["reason"])
                                         == ("not-run", False, "input-error after 1.7.8")
                                         for r in nr))
        ok &= check("anak exit 2 -> baris output ran, appended = sel not-run",
                    {k: v for k, v in _line(out).items() if k != "cells"}
                    == {"e2e_status": "ran", "reason": None,
                                   "appended": ["8.1:chromium", "9.1:firefox"],
                                   "source_fingerprint": PL.source_fingerprint(m, rep)})
        ok &= check("anak exit 2 -> log versi antre = satu baris DONE rc=not-run <reason>",
                    all([_tok(ln) for ln in _log_lines(rep, v)]
                        == [("DONE", "rc=not-run input-error after 1.7.8")]
                        for v in ("8.1", "9.1")))

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        # 8.1 cepat & exit 2; 9.1 sedang jalan (lambat) tetap selesai & di-append; 1.7.8 antre.
        fake = E2EChild(lambda v, e: (_INPUT_ERR, 2) if v == "8.1"
                        else (_child_payload(v, e), 0),
                        delay={"9.1": 0.4})
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                       "9.1:chromium,8.1:chromium,1.7.8:chromium",
                                       more=["--slots", "2"]), fake)
        ok &= check("exit 2: anak yang sedang jalan selesai & rekamannya di-append",
                    rc == 2 and len(_hist(rep, "9.1", "chromium")) == 1
                    and _line(out)["appended"] == ["1.7.8:chromium", "9.1:chromium"])
        ok &= check("exit 2: versi antre tak dimulai (not-run), versi exit 2 tanpa rekaman",
                    "1.7.8" not in [_ver_of(c) for c in fake.cmds]
                    and [r["reason"] for r in _hist(rep, "1.7.8", "chromium")]
                    == ["input-error after 8.1"]
                    and _hist(rep, "8.1", "chromium") == [])

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        # Exit 2 menang atas fail dan skipped.
        def behave(v, e):
            return {"9.1": (_child_payload(v, e, kind="fail"), 3),
                    "8.1": ({"status": "skipped", "reason": "Playwright absen",
                             "versions": {}}, 0),
                    "1.7.8": (_INPUT_ERR, 2)}[v]
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                       "9.1:chromium,8.1:chromium,1.7.8:chromium",
                                       more=["--slots", "3"]), E2EChild(behave))
        ok &= check("exit 2 mengalahkan fail & skipped (ran, exit 2)",
                    rc == 2 and _line(out)["e2e_status"] == "ran"
                    and _line(out)["reason"] is None)
    return ok


def test_review_patches():
    """Patch review: singkatan --screenshot-dir tertangkap; browser --cells case-insensitive."""
    ok = True
    ok &= check("singkatan --screen <dir> diangkat dari passthrough",
                mod.split_screenshot_dir(["--screen", "/x", "--headed"]) == (["--headed"], "/x"))
    ok &= check("singkatan --screenshot-d=<dir> diangkat dari passthrough",
                mod.split_screenshot_dir(["--screenshot-d=/y"]) == ([], "/y"))
    ok &= check("prefix < 4 karakter tak dianggap --screenshot-dir",
                mod.split_screenshot_dir(["--s", "z"]) == (["--s", "z"], None))
    ok &= check("--cells 9.1:Chromium+FIREFOX dinormalkan huruf kecil",
                mod.parse_cells("9.1:Chromium+FIREFOX", ["9.1"], ["chromium", "firefox"])
                == [("9.1", ["chromium", "firefox"])])
    return ok


def test_require_config():
    """psm-config.json ada di reports tapi --config absen -> exit 2 sebelum spawn (run & view)."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        Path(rep, "psm-config.json").write_text('{"psm_target_versions": "1.7.6,9.1"}',
                                                encoding="utf-8")
        fake = E2EChild()
        rc, err, out = _run_full(_e2e(rep, m, None, "--versions", "9.1"), fake)
        ok &= check("run e2e tanpa --config padahal psm-config.json ada -> exit 2, tak spawn",
                    rc == 2 and fake.cmds == [] and out.strip() == "" and "--config" in err)
        fake = E2EChild()
        rc, err, _out = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                   "--merge-only"], fake)
        ok &= check("merge-only e2e tanpa --config padahal psm-config.json ada -> exit 2",
                    rc == 2 and "--config" in err)
    return ok


def test_e2e_stopped():
    ok = True
    fl = mod.flashlight()
    # SIGTERM ke SATU anak (bukan --stop-job pemanggil) = versi itu tak berbukti, saudaranya lanjut.
    for label, code in (("rc 143", 143), ("rc -15", -15)):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp)
            fake = E2EChild(lambda v, e, s=code: (None, s) if v == "9.1"
                            else (_child_payload(v, e), 0))
            rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                           "8.1:chromium,9.1:chromium,1.7.8:chromium",
                                           more=["--slots", "1"]), fake)
            ok &= check(f"anak di-SIGTERM ({label}): run lanjut, baris output ada, exit 1",
                        rc == 1 and _line(out)["e2e_status"] == "ran"
                        and sorted(_line(out)["appended"])
                        == ["1.7.8:chromium", "8.1:chromium", "9.1:chromium"])
            h91 = _hist(rep, "9.1", "chromium")
            ok &= check(f"anak di-SIGTERM ({label}): sel versi itu = inconclusive stopped (bukan "
                        "crash), saudara di-append",
                        [(x["state"], x["reason"], x["conclusive"]) for x in h91]
                        == [("inconclusive", "stopped", False)]
                        and len(_hist(rep, "1.7.8", "chromium")) == 1
                        and [_ver_of(c) for c in fake.cmds] == ["8.1", "9.1", "1.7.8"])
    for label, stop in (("JobStopped", fl.JobStopped()),):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp)
            fake = E2EChild(lambda v, e, s=stop: (None, s) if v == "9.1"
                            else (_child_payload(v, e), 0))
            rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                           "8.1:chromium,9.1:chromium,1.7.8:chromium",
                                           more=["--slots", "1"]), fake)
            ok &= check(f"stop ({label}): exit 143, tanpa baris output",
                        rc == 143 and out.strip() == "")
            ok &= check(f"stop ({label}): rekaman anak yang sudah selesai tetap",
                        len(_hist(rep, "8.1", "chromium")) == 1)
            ok &= check(f"stop ({label}): sel in-flight = stopped; yang belum mulai tanpa rekaman",
                        [x["reason"] for x in _hist(rep, "9.1", "chromium")] == ["stopped"]
                        and _hist(rep, "1.7.8", "chromium") == []
                        and [_ver_of(c) for c in fake.cmds] == ["8.1", "9.1"])
            t178 = [_tok(ln) for ln in _log_lines(rep, "1.7.8")]
            ok &= check(f"stop ({label}): versi antre: END wait-slots stopped lalu DONE rc=stopped",
                        any(t == "END" and d.startswith("wait-slots stopped") for t, d in t178)
                        and t178[-1] == ("DONE", "rc=stopped")
                        and [_tok(ln) for ln in _log_lines(rep, "9.1")][-1]
                        == ("DONE", "rc=stopped"))
    return ok


def test_e2e_skipped():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild()
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1,8.1"), fake, docker=False)
        line = _line(out)
        ok &= check("Docker absen sebelum spawn -> skipped, exit 0, tak spawn",
                    rc == 0 and fake.cmds == [] and line["e2e_status"] == "skipped"
                    and line["appended"] == [] and "Docker" in (line["reason"] or ""))
        ok &= check("Docker absen -> nihil di-append", not list(Path(rep).glob("*.jsonl")))

        skip = {"module": "mymod", "e2e_available": False, "status": "skipped",
                "reason": "Playwright tak terpasang", "versions": {}}
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1,8.1"),
                                  E2EChild(lambda v, e: (skip, 0) if v == "9.1"
                                           else (_child_payload(v, e, kind="boot"), 1)))
        line = _line(out)
        ok &= check("anak skipped (+ anak lain inconclusive) -> skipped, exit 0, alasan anak",
                    rc == 0 and line["e2e_status"] == "skipped"
                    and line["reason"] == "Playwright tak terpasang")
        ok &= check("anak skipped: sel-nya tak di-append; rekaman anak lain tetap di-append",
                    _hist(rep, "9.1", "chromium") == [] and len(_hist(rep, "8.1", "firefox")) == 1
                    and line["appended"] == ["8.1:chromium", "8.1:firefox"])

        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1,8.1"),
                                  E2EChild(lambda v, e: (skip, 0) if v == "9.1"
                                           else (_child_payload(v, e, kind="fail"), 3)))
        ok &= check("anak skipped + rekaman fail -> ran, exit 3",
                    rc == 3 and _line(out)["e2e_status"] == "ran" and _line(out)["reason"] is None)
    return ok


def test_e2e_completion_order():
    """Rekaman di-append begitu anak di-reap, dalam URUTAN SELESAI (bukan urutan --cells)."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        seen = {}

        def hook(ver):
            if ver == "8.1":  # anak lambat: saat ia selesai, 9.1 (cepat) sudah harus ter-append
                seen["9.1"] = len(_hist(rep, "9.1", "chromium"))
        fake = E2EChild(delay={"8.1": 0.6}, hook=hook)
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", "8.1:chromium,9.1:chromium",
                                       more=["--slots", "2"]), fake)
        ok &= check("anak cepat di-append SEBELUM anak lambat selesai", seen.get("9.1") == 1)
        ok &= check("appended mengikuti urutan selesai",
                    rc == 0 and _line(out)["appended"] == ["9.1:chromium", "8.1:chromium"])
    return ok


def test_e2e_tag_resolution():
    """image_tag rekaman tanpa output anak: --tag-map passthrough > psm_flashlight_tag_map >
    default; --extra-tag-map menambah di atas keduanya."""
    ok = True
    cases = (
        ("default skrip", {}, [], mod.flashlight().DEFAULT_TAG_MAP["9.1"]),
        ("config psm_flashlight_tag_map", {"psm_flashlight_tag_map": "9.1=9.1.9"}, [], "9.1.9"),
        ("--tag-map passthrough mengalahkan config", {"psm_flashlight_tag_map": "9.1=9.1.9"},
         ["--tag-map", "9.1=9.1.7"], "9.1.7"),
        ("--tag-map= bentuk sama", {}, ["--tag-map=9.1=9.1.6"], "9.1.6"),
        ("--extra-tag-map di atas config", {"psm_flashlight_tag_map": "9.1=9.1.9,8.1=8.1.1"},
         ["--extra-tag-map", "9.1=9.1.8"], "9.1.8"),
        ("--extra-tag-map tak menyentuh versi lain", {"psm_flashlight_tag_map": "9.1=9.1.9"},
         ["--extra-tag-map", "8.1=8.1.8"], "9.1.9"),
    )
    for name, more_cfg, extra, want in cases:
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp, **more_cfg)
            fake = E2EChild(lambda v, e: (None, 1))
            _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium", extra=extra), fake)
            got = [r["image_tag"] for r in _hist(rep, "9.1", "chromium")]
            ok &= check(f"tag: {name} -> {want}", got == [want])
            ok &= check(f"tag: {name}: passthrough tag diteruskan ke anak apa adanya",
                        all(x in fake.cmds[0] for x in extra))
    return ok


def test_e2e_screenshots_line():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        shots = str(Path(rep) / "e2e-shots")
        fake = E2EChild()
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1,8.1",
                                      extra=["--screenshot-dir", shots]), fake)
        got = fake.arg("--screenshot-dir")
        stamped = re.search(r"^screenshots: (\S+)$", err, re.M)
        ok &= check("stderr: 'screenshots: <folder run berstempel>'",
                    rc == 0 and bool(stamped) and stamped.group(1) == got[0]
                    and Path(got[0]).parent == Path(shots))
        ok &= check("semua anak menerima folder berstempel yang SAMA", len(set(got)) == 1)
        ok &= check("baris output tetap berbentuk kontrak",
                    set(_line(out)) == {"e2e_status", "reason", "appended", "cells",
                                        "source_fingerprint"})
    return ok


def test_e2e_append_error():
    """Error OS saat append -> exit 2 menyebut path, SESUDAH anak yang sedang jalan selesai."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        blocker = PL.history_path(rep, "mymod", "9.1", "chromium")
        Path(blocker).mkdir()  # path histori berupa folder -> open() gagal
        fake = E2EChild(delay={"8.1": 0.3})
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1,8.1",
                                      more=["--slots", "2"]), fake)
        ok &= check("append gagal -> exit 2 menyebut path", rc == 2 and str(blocker) in err)
        ok &= check("append gagal: sel lain & anak yang sedang jalan tetap di-append",
                    len(_hist(rep, "9.1", "firefox")) == 1 and len(_hist(rep, "8.1", "chromium")) == 1
                    and len(_hist(rep, "8.1", "firefox")) == 1)
        ok &= check("append gagal: TANPA baris output (galat lingkungan, bukan exit 2 anak "
                    "yang mengakhiri loop E2E)", out.strip() == "")
    return ok


def test_e2e_merge_only_view():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, versions="8.1,9.1", browsers="chromium,firefox")
        hp = PL.history_path(rep, "mymod", "9.1", "chromium")
        old = {"version": "9.1", "browser": "chromium", "started_at": _iso(0), "state": "fail"}
        new = {"version": "9.1", "browser": "chromium", "started_at": _iso(-60), "state": "pass"}
        PL.append_record(hp, old)
        PL.append_record(hp, new)
        with open(hp, "a", encoding="utf-8") as f:
            f.write("{rusak\n")
        legacy = Path(rep) / "mymod-e2e.json"
        legacy.write_text('{"module": "mymod", "pass": true, "versions": {}}', encoding="utf-8")
        fake = E2EChild()
        rc, err, out = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                  "--config", cfg, "--merge-only"], fake)
        view = json.loads(legacy.read_text()) if legacy.is_file() else {}
        ok &= check("merge-only e2e: exit 0, tak spawn",
                    rc == 0 and fake.cmds == [] and out.strip() == "")
        ok &= check("merge-only e2e: tampilan menimpa file legacy dgn {module, view, cells}",
                    set(view) == {"module", "view", "cells"} and view["view"] is True
                    and view["module"] == "mymod")
        ok &= check("merge-only e2e: tiap sel terkonfigurasi ada; tanpa rekaman valid = null",
                    set(view.get("cells", {})) == {"8.1", "9.1"}
                    and view["cells"]["8.1"] == {"chromium": None, "firefox": None}
                    and view["cells"]["9.1"]["firefox"] is None)
        ok &= check("merge-only e2e: sel = rekaman valid TERBARU (urutan append, bukan started_at)",
                    view.get("cells", {}).get("9.1", {}).get("chromium") == new)
        ok &= check("merge-only e2e: tak menulis histori", len(list(Path(rep).glob("*.jsonl"))) == 1)
        for name, more in (("--versions", ["--versions", "9.1"]),
                           ("--cells", ["--cells", "9.1:chromium"]),
                           ("--session", ["--session", SESSION]),
                           ("passthrough", ["--", "--tag-map", "x"])):
            rc2, err2, _o = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                       "--config", cfg, "--merge-only", *more], E2EChild())
            ok &= check(f"merge-only e2e + {name} -> exit 2", rc2 == 2 and "merge-only" in err2)
        for name, more, needle in (("--jobs", ["--jobs", "7"], "--slots"),
                                   ("--slots", ["--slots", "2"], "--merge-only")):
            rc2, err2, _o = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                       "--config", cfg, "--merge-only", *more], E2EChild())
            ok &= check(f"merge-only e2e + {name} -> exit 2 (menyebut {needle})",
                        rc2 == 2 and needle in err2)
        rc3, _e, _o = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                 "--config", cfg, "--merge-only", "--per-version"], E2EChild())
        ok &= check("merge-only e2e + --per-version -> exit 2", rc3 == 2)
        bad = _cfg(tmp, browsers="webkitx", name="bad.json")
        rc4, _e, _o = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                 "--config", bad, "--merge-only"], E2EChild())
        ok &= check("merge-only e2e: config tak sah -> exit 2", rc4 == 2)
        rc5, _e, _o = _run_full(["--layer", "e2e", "--module", m, "--reports-dir",
                                 str(Path(tmp) / "tak-ada"), "--config", cfg, "--merge-only"],
                                E2EChild())
        ok &= check("merge-only e2e: tulis gagal -> exit 2", rc5 == 2)
    return ok


# --- CAP-3: fail-fast, not-run, slot sedaemon (spec-psm-e2e-cap3-failfast-slots) -----------
FL = mod.flashlight()
THREE = "9.1:chromium,8.1:chromium,1.7.8:chromium"


def _spawned(fake):
    return [_ver_of(c) for c in fake.cmds]


def _seed_entry(reg, job, pid, claims, **over):
    """Entri registry run LAIN di folder registry temp (bukan /tmp/psm-jobs asli)."""
    d = Path(reg) / job
    d.mkdir(parents=True, exist_ok=True)
    entry = {"job": job, "pid": pid, "host": FL.OWNER_HOST, "boot": FL.OWNER_BOOT,
             "ns": FL.OWNER_NS, "slot_claims": claims}
    entry.update(over)
    path = d / f"{pid}.json"
    path.write_text(json.dumps(entry), encoding="utf-8")
    return path


def _usage(used=0, counted=(), err=None):
    return lambda: (used if err is None else None, list(counted) if err is None else [], err)


def test_e2e_failfast_ac():
    """I/O 'AC fail-fast' + AC 1: --slots 1, daemon kosong, 9.1 gagal -> 8.1 & 1.7.8 tak
    pernah di-spawn, not-run `fail-fast after 9.1:chromium`, log = satu DONE, exit 3."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild(lambda v, e: (_child_payload(v, e, kind="fail"), 3) if v == "9.1"
                        else (_child_payload(v, e), 0))
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", THREE, more=["--slots", "1"]),
                                  fake, usage=_usage(0))
        ok &= check("AC fail-fast: exit 3, hanya 9.1 di-spawn", rc == 3 and _spawned(fake) == ["9.1"])
        ok &= check("AC 1: baris output `appended` memuat KETIGA sel",
                    _line(out)["e2e_status"] == "ran"
                    and sorted(_line(out)["appended"]) == sorted(THREE.split(",")))
        ok &= check("AC 1: tiap histori tepat satu rekaman",
                    all(len(_hist(rep, v, "chromium")) == 1 for v in ("9.1", "8.1", "1.7.8")))
        nr = [_hist(rep, v, "chromium")[0] for v in ("8.1", "1.7.8")]
        ok &= check("AC fail-fast: not-run, conclusive false, reason `fail-fast after 9.1:chromium`",
                    all((r["state"], r["conclusive"], r["reason"])
                        == ("not-run", False, "fail-fast after 9.1:chromium") for r in nr))
        ok &= check("not-run: wait-slots yang dibatalkan tercatat `cancelled` di phase_durations",
                    all(set(r["phase_durations"]) == {"wait-slots"}
                        and r["phase_durations"]["wait-slots"]["outcome"] == "cancelled"
                        for r in nr))
        ok &= check("not-run: run_id ps-run-layer, timestamp UTC valid, kunci rekaman persis",
                    all(r["run_id"] == FL.RUN_ID and PL.parse_utc(r["started_at"])
                        and PL.parse_utc(r["finished_at"]) and set(r) == RECORD_FIELDS
                        for r in nr))
        ok &= check("not-run tak pernah gate-grade",
                    not any(PL.is_gate_grade(r, PL.source_fingerprint(m, rep), r["image_tag"])
                            for r in nr))
        ok &= check("AC fail-fast: log 8.1 & 1.7.8 = satu baris DONE rc=not-run, tanpa bring-up",
                    all([_tok(ln) for ln in _log_lines(rep, v)]
                        == [("DONE", "rc=not-run fail-fast after 9.1:chromium")]
                        and "bring-up" not in "".join(_log_lines(rep, v))
                        for v in ("8.1", "1.7.8")))
        f91 = _hist(rep, "9.1", "chromium")[0]
        ok &= check("9.1: rekaman fail, wait-slots ok (diadmisi pass pertama) + browser:chromium",
                    f91["state"] == "fail"
                    and f91["phase_durations"]["wait-slots"]["outcome"] == "ok"
                    and "browser:chromium" in f91["phase_durations"])
    # Engine gagal PERTAMA menurut urutan psm_e2e_browsers yang menamai sel pemicu.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, browsers="firefox,chromium")
        fake = E2EChild(lambda v, e: (_child_payload(v, e, kind="fail"), 3) if v == "9.1"
                        else (_child_payload(v, e), 0))
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox,8.1:chromium",
                                        more=["--slots", "1"]), fake)
        ok &= check("dua engine gagal: sel pemicu = yang pertama di psm_e2e_browsers (firefox)",
                    rc == 3 and [r["reason"] for r in _hist(rep, "8.1", "chromium")]
                    == ["fail-fast after 9.1:firefox"])
    return ok


def test_e2e_fail_in_flight():
    """I/O 'Fail in flight': --slots 2, 9.1 gagal saat 8.1 jalan, 1.7.8 antre."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild(lambda v, e: (_child_payload(v, e, kind="fail"), 3) if v == "9.1"
                        else (_child_payload(v, e), 0), delay={"8.1": 0.5})
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", THREE, more=["--slots", "2"]), fake)
        ok &= check("fail in flight: exit 3; 1.7.8 tak di-spawn", rc == 3
                    and sorted(_spawned(fake)) == ["8.1", "9.1"])
        ok &= check("fail in flight: 8.1 (sedang jalan) selesai & di-append (pass)",
                    [r["state"] for r in _hist(rep, "8.1", "chromium")] == ["pass"])
        ok &= check("fail in flight: 1.7.8 not-run, di-append SAAT pemicu (sebelum 8.1)",
                    [r["state"] for r in _hist(rep, "1.7.8", "chromium")] == ["not-run"]
                    and _line(out)["appended"] == ["9.1:chromium", "1.7.8:chromium", "8.1:chromium"])
    return ok


def test_e2e_no_failfast_cases():
    """I/O 'Exit 1 child' + exit-3 anak ber-output rusak (crash): tak ada fail-fast."""
    ok = True
    for label, behave, want_rc in (
            ("anak pertama inconclusive (exit 1)",
             lambda v, e: (_child_payload(v, e, kind="boot"), 1) if v == "9.1"
             else (_child_payload(v, e), 0), 1),
            ("anak exit 3 tapi output rusak -> crash",
             lambda v, e: ("{rusak", 3) if v == "9.1" else (_child_payload(v, e), 0), 1)):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp)
            fake = E2EChild(behave)
            rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", THREE, more=["--slots", "1"]),
                                      fake)
            recs = [r for v in ("9.1", "8.1", "1.7.8") for r in _hist(rep, v, "chromium")]
            ok &= check(f"{label}: tanpa fail-fast, sisa versi tetap jalan, exit {want_rc}",
                        rc == want_rc and _spawned(fake) == ["9.1", "8.1", "1.7.8"]
                        and not any(r["state"] == "not-run" for r in recs) and len(recs) == 3)
            if "crash" in label:
                ok &= check("exit 3 + output rusak -> rekaman crash (bukan fail)",
                            [r["reason"] for r in _hist(rep, "9.1", "chromium")] == ["crash"])
    return ok


def test_e2e_batch_fail_and_exit2():
    """`fail` (lebih awal di rencana) dan exit 2 di-reap dalam SATU batch -> alasan
    `fail-fast after <ver fail>:…` untuk sel antre, exit 2."""
    import threading
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        go = threading.Event()
        calls = {"n": 0}

        def behave(v, e):
            if v in ("9.1", "8.1"):
                go.wait(10)
            return {"9.1": (_child_payload(v, e, kind="fail"), 3), "8.1": (_INPUT_ERR, 2),
                    "1.7.8": (_child_payload(v, e), 0)}[v]

        def usage():
            calls["n"] += 1
            if calls["n"] == 2:  # hitungan pass kedua "menggantung": kedua anak selesai di sini
                go.set()
                time.sleep(0.4)
            return 0, [], None
        fake = E2EChild(behave)
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", THREE, more=["--slots", "2"]),
                                  fake, usage=usage)
        ok &= check("satu batch: exit 2 (anak exit 2 tetap membuat run exit 2), baris ran",
                    rc == 2 and _line(out)["e2e_status"] == "ran")
        ok &= check("satu batch: urut rencana -> alasan = fail-fast after 9.1:chromium",
                    [r["reason"] for r in _hist(rep, "1.7.8", "chromium")]
                    == ["fail-fast after 9.1:chromium"] and "1.7.8" not in _spawned(fake))
        ok &= check("satu batch: 9.1 fail di-append, 8.1 (exit 2) tanpa rekaman",
                    [r["state"] for r in _hist(rep, "9.1", "chromium")] == ["fail"]
                    and _hist(rep, "8.1", "chromium") == [])
    return ok


def test_e2e_foreign_full():
    """I/O 'Foreign full': hitungan daemon = slot selamanya, `-- --startup-timeout 1` ->
    tiap sel no-slots, tak ada anak di-spawn, exit 1; `errors` menyebut isi cap."""
    ok = True
    counted = [{"job": "other-e2e-0900-beef", "host": "hostA", "run": "r1", "cost": 2},
               {"job": "orphan-e2e-0800-dead", "host": "hostB", "run": "r2", "cost": None}]
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild()
        t0 = time.monotonic()
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox,8.1:chromium",
                                      more=["--slots", "3"], extra=["--startup-timeout", "1"]),
                                 fake, usage=_usage(3, counted))
        took = time.monotonic() - t0
        recs = _hist(rep, "9.1", "chromium") + _hist(rep, "9.1", "firefox") + _hist(rep, "8.1", "chromium")
        want_err = ["other-e2e-0900-beef@hostA=2", "orphan-e2e-0800-dead@hostB=?"]
        ok &= check("foreign full: tak ada anak di-spawn, exit 1, ~startup-timeout ditunggu",
                    fake.cmds == [] and rc == 1 and took >= 0.9)
        ok &= check("foreign full: tiap sel no-slots (inconclusive, conclusive false)",
                    len(recs) == 3 and all((r["state"], r["conclusive"], r["reason"])
                                           == ("inconclusive", False, "no-slots") for r in recs))
        ok &= check("foreign full: errors = container terhitung <job>@<host>=<cost> (label rusak =?)",
                    all(r["errors"] == want_err for r in recs))
        ok &= check("foreign full: phase_durations = {wait-slots: no-slots}, run_id ps-run-layer",
                    all(set(r["phase_durations"]) == {"wait-slots"}
                        and r["phase_durations"]["wait-slots"]["outcome"] == "no-slots"
                        and r["run_id"] == FL.RUN_ID for r in recs))
        ok &= check("foreign full: baris output ran, appended ketiga sel",
                    _line(out)["e2e_status"] == "ran" and len(_line(out)["appended"]) == 3)
        for v in ("9.1", "8.1"):
            toks = [_tok(ln) for ln in _log_lines(rep, v)]
            ok &= check(f"foreign full: log {v} START wait-slots ... END no-slots + DONE rc=no-slots",
                        toks[0][0] == "START" and toks[-2][0] == "END"
                        and toks[-2][1].startswith("wait-slots no-slots")
                        and toks[-1] == ("DONE", "rc=no-slots"))
            alive = [d for t, d in toks if t == "ALIVE"]
            ok &= check(f"foreign full: ALIVE {v} menyebut isi cap, sisa budget & pass terakhir",
                        any("other-e2e-0900-beef@hostA=2, orphan-e2e-0800-dead@hostB=?" in d
                            and "budget" in d and "last pass" in d for d in alive))
    return ok


def test_e2e_own_queue():
    """I/O 'Own queue': --slots 1, dua versi, anak lebih lama dari startup timeout -> versi
    kedua menunggu melewatinya lalu jalan. + cleanup sekali, sesudah semua START wait-slots &
    sebelum hitungan pertama; klaim registry; tak ada SLOW."""
    ok = True
    saved = (FL.PROGRESS_SLOW_AFTER, dict(FL._PROGRESS))
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        calls = {"usage": 0, "cleanup": []}

        def usage():
            calls["usage"] += 1
            return 0, [], None

        def cleanup():
            calls["cleanup"].append({"usage_before": calls["usage"],
                                     "logs": {v: [_tok(ln) for ln in _log_lines(rep, v)]
                                              for v in ("9.1", "8.1")}})
            time.sleep(0.15)  # denyut ALIVE 'cleanup-orphans running' sempat ditulis
            return _no_cleanup()
        reg_claims = {}

        def hook(ver):
            entries = FL._registry_entries()
            own = [e for es in entries.values() for e in es if e.get("pid") == FL.OWNER_PID]
            reg_claims[ver] = [c["run"] for e in own for c in e.get("slot_claims") or []]
        fake = E2EChild(delay={"9.1": 1.5}, hook=hook)
        FL.PROGRESS_SLOW_AFTER = 0
        FL._PROGRESS["slow_after"] = 0.001
        try:
            rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:chromium",
                                           more=["--slots", "1"],
                                           extra=["--startup-timeout", "1"]),
                                      fake, usage=usage, cleanup=cleanup)
        finally:
            FL.PROGRESS_SLOW_AFTER = saved[0]
            FL._PROGRESS.clear()
            FL._PROGRESS.update(saved[1])
        r81 = (_hist(rep, "8.1", "chromium") or [{}])[0]
        ok &= check("own queue: kedua versi jalan berurutan, exit 0, tanpa no-slots",
                    rc == 0 and fake.done == ["9.1", "8.1"] and r81.get("state") == "pass")
        ws = (r81.get("phase_durations") or {}).get("wait-slots") or {}
        ok &= check("own queue: 8.1 menunggu MELEWATI startup timeout (wait-slots ok >= 1.2s)",
                    ws.get("outcome") == "ok" and ws.get("seconds", 0) >= 1.2)
        claims = dict(zip(_spawned(fake), fake.arg("--run-id")))
        ok &= check("klaim: registry memuat klaim versi itu saat spawn; klaim 9.1 dilepas saat reap",
                    reg_claims.get("9.1") == [claims["9.1"]] and reg_claims.get("8.1") == [claims["8.1"]])
        alive81 = [d for t, d in (_tok(ln) for ln in _log_lines(rep, "8.1")) if t == "ALIVE"]
        ok &= check("own queue: ALIVE wait-slots 8.1 menyebut klaim 9.1 & 'own queue'",
                    any("claim:" in d and claims["9.1"] in d and "own queue" in d for d in alive81))
        ok &= check("ALIVE wait-slots 'cleanup-orphans running' selama pembersihan",
                    any("cleanup-orphans running" in d for d in alive81))
        ok &= check("cleanup dipanggil TEPAT sekali, sebelum hitungan pertama",
                    len(calls["cleanup"]) == 1 and calls["cleanup"][0]["usage_before"] == 0)
        ok &= check("cleanup: saat itu log SETIAP versi antre sudah berisi START wait-slots",
                    bool(calls["cleanup"]) and all(
                        toks and toks[0][0] == "START" and toks[0][1].startswith("wait-slots")
                        for toks in calls["cleanup"][0]["logs"].values()))
        ok &= check("tak ada fase tunggu yang menulis SLOW (slow_after ~0)",
                    not any(_tok(ln)[0] == "SLOW" for v in ("9.1", "8.1")
                            for ln in _log_lines(rep, v)))
    return ok


def test_e2e_slots_suffice():
    """Slot cukup: cleanup tetap sekali & sebelum hitungan; tiap anak (dua engine) menerima
    --run-id <klaim> --progress-append --slot-cost 2 TANPA --sequential-browsers (CAP-7: biaya n
    paralel); log ditutup DONE bila anak tak menulisnya."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        calls = {"usage": 0, "cleanup": []}

        def usage():
            calls["usage"] += 1
            return 0, [], None

        def cleanup():
            calls["cleanup"].append((calls["usage"], {v: [_tok(ln) for ln in _log_lines(rep, v)]
                                                      for v in ("9.1", "8.1")}))
            return _no_cleanup()
        fake = E2EChild(lambda v, e: (_child_payload(v, e), 1 if v == "8.1" else 0))
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1,8.1"), fake,
                                  usage=usage, cleanup=cleanup)
        ok &= check("slot cukup (default 6): kedua versi diadmisi pass pertama",
                    rc == 0 and sorted(_spawned(fake)) == ["8.1", "9.1"] and calls["usage"] == 1)
        ok &= check("slot cukup: cleanup sekali, sebelum hitungan, sesudah START wait-slots tiap log",
                    len(calls["cleanup"]) == 1 and calls["cleanup"][0][0] == 0
                    and all(t and t[0][0] == "START" for t in calls["cleanup"][0][1].values()))
        ok &= check("cleanup: ringkasannya di stderr", "cleanup-orphans otomatis" in err)
        ids = fake.arg("--run-id")
        ok &= check("tiap anak: --run-id <klaim hex12 unik> --progress-append --slot-cost 2, "
                    "tanpa --sequential-browsers",
                    all(re.fullmatch(r"[0-9a-f]{12}", i or "") for i in ids) and len(set(ids)) == 2
                    and fake.arg("--slot-cost") == ["2", "2"]
                    and all("--progress-append" in c and "--sequential-browsers" not in c
                            for c in fake.cmds))
        recs = _hist(rep, "9.1", "chromium") + _hist(rep, "8.1", "firefox")
        ok &= check("pass pertama: rekaman membawa wait-slots outcome ok",
                    all(r["phase_durations"]["wait-slots"]["outcome"] == "ok" for r in recs))
        t91 = [_tok(ln) for ln in _log_lines(rep, "9.1")]
        ok &= check("log: START wait-slots, END wait-slots ok, lalu DONE rc=<exit anak> (anak "
                    "tiruan tak menulis DONE)",
                    t91[0][0] == "START" and ("END", t91[1][1]) == t91[1]
                    and t91[1][1].startswith("wait-slots ok") and t91[-1] == ("DONE", "rc=0")
                    and [_tok(ln) for ln in _log_lines(rep, "8.1")][-1] == ("DONE", "rc=1"))
    return ok


def test_e2e_count_error():
    """I/O 'Count error': docker ps gagal = penuh -> no-slots sesudah batas (config 0 di sini),
    `errors` = `docker count failed: <ekor stderr>`."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, psm_flashlight_startup_timeout="0")
        fake = E2EChild()
        msg = "Cannot connect to the Docker daemon.\n   Is the docker daemon running?"
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), fake,
                                   usage=_usage(err=msg))
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("count error: tak spawn, no-slots, exit 1",
                    fake.cmds == [] and rc == 1 and r.get("reason") == "no-slots")
        ok &= check("count error: errors = 'docker count failed: ' + ekor (whitespace diringkas)",
                    r.get("errors") == ["docker count failed: Cannot connect to the Docker daemon. "
                                        "Is the docker daemon running?"])
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, psm_flashlight_startup_timeout="0")
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), E2EChild(),
                                   usage=_usage(err="x" * 300 + "TAIL"))
        e = (_hist(rep, "9.1", "chromium") or [{}])[0].get("errors") or [""]
        ok &= check("count error: ekor dibatasi 200 karakter terakhir",
                    e[0] == "docker count failed: " + ("x" * 196 + "TAIL"))
    return ok


def test_e2e_slot_wait():
    """A full cap held by other runs is waited out up to psm_e2e_slot_wait, not the startup limit
    (carousel and prestawp 2027-01-01: 20 runs ended as no-slots after 180 s)."""
    ok = True
    counted = [{"job": "other-e2e-0900-beef", "host": "hostA", "run": "r1", "cost": 1}]
    with tempfile.TemporaryDirectory() as tmp:
        for raw, want in ((None, 3600), ("", 3600), ("5", 300), (90, 5400)):
            over = {} if raw is None else {"psm_e2e_slot_wait": raw}
            got = mod.read_e2e_config(_cfg(tmp, name="w.json", **over), FL)["slot_wait"]
            ok &= check(f"slot wait: config {raw!r} -> {want} s", got == want)

        rep, m = _e2e_env(tmp)
        calls = []

        def busy_then_free():
            calls.append(1)
            return (1, counted, None) if len(calls) < 4 else (0, [], None)

        fake = E2EChild()
        cfg = _cfg(tmp, psm_flashlight_startup_timeout="0")
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                        more=["--slots", "1"]), fake, usage=busy_then_free)
        recs = _hist(rep, "9.1", "chromium")
        ok &= check("slot wait: past the startup limit the cell still waits, then runs",
                    rc == 0 and len(fake.cmds) == 1 and len(calls) >= 4
                    and [r["state"] for r in recs] == ["pass"])

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        calls = []

        def busy_fail_free():   # one failed count between good ones is no broken daemon
            calls.append(1)
            n = len(calls)
            return (1, counted, None) if n in (1, 3) else (None, [], "timeout") if n == 2 \
                else (0, [], None)

        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, _cfg(tmp, psm_flashlight_startup_timeout="60"),
                                        "--cells", "9.1:chromium", more=["--slots", "1"]),
                                   fake, usage=busy_fail_free)
        ok &= check("slot wait: a single failed docker count does not end the wait",
                    rc == 0 and len(fake.cmds) == 1)
    return ok


def test_e2e_claim_counting():
    """Klaim + container PS-nya = 1; klaim + container DB-nya saja (tak berlabel) = 1; klaim
    entri mati / asing = 0; cost klaim rusak = 1 (`=?`)."""
    import subprocess as sp
    ok = True
    job = "other-e2e-0900-beef"
    sleeper = sp.Popen(["sleep", "30"])
    dead = sp.Popen(["true"])
    dead.wait()
    try:
        cases = [
            ("klaim + container PS-nya (slot 1) -> penuh oleh container saja", "1",
             [{"run": "aaaaaaaaaaaa", "cost": 1}], sleeper.pid, {},
             [{"job": job, "host": "hostA", "run": "aaaaaaaaaaaa", "cost": 1}],
             ["other-e2e-0900-beef@hostA=1"]),
            ("klaim + container PS-nya (slot 2) -> = 1, masih muat", "2",
             [{"run": "aaaaaaaaaaaa", "cost": 1}], sleeper.pid, {},
             [{"job": job, "host": "hostA", "run": "aaaaaaaaaaaa", "cost": 1}], None),
            ("klaim tanpa container PS (DB tak berlabel) -> klaim = 1", "1",
             [{"run": "bbbbbbbbbbbb", "cost": 1}], sleeper.pid, {}, [],
             [f"claim:{job}/bbbbbbbbbbbb=1"]),
            ("klaim cost rusak -> dihitung 1, tampil =?", "1",
             [{"run": "cccccccccccc", "cost": "x"}], sleeper.pid, {}, [],
             [f"claim:{job}/cccccccccccc=?"]),
            ("klaim entri mati -> 0", "1", [{"run": "dddddddddddd", "cost": 1}], dead.pid, {},
             [], None),
            ("klaim entri host lain -> 0", "1", [{"run": "eeeeeeeeeeee", "cost": 1}],
             sleeper.pid, {"host": "host-lain"}, [], None),
        ]
        for label, slots, claims, pid, over, counted, want_err in cases:
            with tempfile.TemporaryDirectory() as tmp:
                rep, m = _e2e_env(tmp)
                cfg = _cfg(tmp)
                fake = E2EChild()
                used = sum(c["cost"] for c in counted)
                rc, _err, _out = _run_full(
                    _e2e(rep, m, cfg, "--cells", "9.1:chromium", more=["--slots", slots],
                         extra=["--startup-timeout", "0"]), fake,
                    usage=_usage(used, counted),
                    seed=lambda reg, c=claims, p=pid, o=over: _seed_entry(reg, job, p, c, **o))
                r = (_hist(rep, "9.1", "chromium") or [{}])[0]
                if want_err is None:
                    ok &= check(f"{label}: diadmisi", rc == 0 and _spawned(fake) == ["9.1"])
                else:
                    ok &= check(f"{label}: no-slots, errors {want_err}",
                                fake.cmds == [] and r.get("reason") == "no-slots"
                                and r.get("errors") == want_err)
    finally:
        sleeper.kill()
        sleeper.wait()
    return ok


def test_e2e_ac2_foreign_claim():
    """AC 2: --slots 1, --startup-timeout besar, entri registry `alive` milik run lain memegang
    satu klaim -> run menunggu di wait-slots (ALIVE menyebut claim:<job>/<run>=1) dan diadmisi
    begitu klaim itu dilepas."""
    import subprocess as sp
    import threading
    ok = True
    job, run = "other-e2e-0900-beef", "0123456789ab"
    sleeper = sp.Popen(["sleep", "60"])
    state = {}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp)
            log = Path(rep) / "mymod-e2e-9.1.progress.log"

            def seed(reg):
                state["entry"] = _seed_entry(reg, job, sleeper.pid, [{"run": run, "cost": 1}])

            def watcher():
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    text = log.read_text(encoding="utf-8") if log.is_file() else ""
                    if any(" ALIVE wait-slots " in ln and f"claim:{job}/{run}=1" in ln
                           for ln in text.splitlines()):
                        state["seen"] = True
                        break
                    time.sleep(0.02)
                time.sleep(0.2)  # tetap menunggu sebentar: tak boleh diadmisi selama klaim ada
                state["spawned_before_release"] = bool(fake.cmds)
                entry = state.get("entry")
                if entry is not None:
                    data = json.loads(entry.read_text(encoding="utf-8"))
                    data.pop("slot_claims", None)
                    entry.write_text(json.dumps(data), encoding="utf-8")
                state["released"] = time.monotonic()
            fake = E2EChild(hook=lambda v: state.setdefault("spawn_at", time.monotonic()))
            th = threading.Thread(target=watcher, daemon=True)
            th.start()
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                            more=["--slots", "1"],
                                            extra=["--startup-timeout", "600"]),
                                       fake, usage=_usage(0), seed=seed)
            th.join(timeout=30)
            ok &= check("AC 2: ALIVE wait-slots menyebut claim:<job>/<run>=1", state.get("seen") is True)
            ok &= check("AC 2: tak diadmisi selama klaim asing ada",
                        state.get("spawned_before_release") is False)
            ok &= check("AC 2: diadmisi begitu klaim dilepas, exit 0",
                        rc == 0 and _spawned(fake) == ["9.1"]
                        and state.get("spawn_at", 0) >= state.get("released", float("inf")))
    finally:
        sleeper.kill()
        sleeper.wait()
    return ok


def test_e2e_slots_input_errors():
    """I/O 'Bad input' (sisi runner) + flag RESERVED baru; kontrol positif sumber nilai slot."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        bad_x = _cfg(tmp, name="sx.json", psm_e2e_slots="x")
        bad_0 = _cfg(tmp, name="s0.json", psm_e2e_slots="0")
        cases = [
            ("--slots 0", _e2e(rep, m, cfg, "--versions", "9.1", more=["--slots", "0"]), None),
            ("--slots -1", _e2e(rep, m, cfg, "--versions", "9.1", more=["--slots=-1"]), None),
            ("--slots x", _e2e(rep, m, cfg, "--versions", "9.1", more=["--slots", "x"]), None),
            ("--slots 1.5", _e2e(rep, m, cfg, "--versions", "9.1", more=["--slots", "1.5"]), None),
            ("psm_e2e_slots 'x'", _e2e(rep, m, bad_x, "--versions", "9.1"), "psm_e2e_slots"),
            ("psm_e2e_slots '0'", _e2e(rep, m, bad_0, "--versions", "9.1"), "psm_e2e_slots"),
            ("psm_e2e_slots 'x' walau --slots 2", _e2e(rep, m, bad_x, "--versions", "9.1",
                                                        more=["--slots", "2"]), "psm_e2e_slots"),
            ("--jobs 2 --layer e2e", _e2e(rep, m, cfg, "--versions", "9.1", more=["--jobs", "2"]),
             "--slots"),
            ("--startup-timeout passthrough bukan bilangan",
             _e2e(rep, m, cfg, "--versions", "9.1", extra=["--startup-timeout", "abc"]),
             "--startup-timeout"),
            ("--slots dgn lapis flashlight", ["--layer", "flashlight", "--module", m,
                                              "--reports-dir", rep, "--versions", "9.1",
                                              "--slots", "2"], "--slots"),
        ]
        for flag in ("--run-id", "--slot-cost", "--progress-append", "--sequential-browsers"):
            cases.append((f"{flag} di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                                         extra=[flag, "1"]), flag))
        cases += [("--run-id=x di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                                     extra=["--run-id=0123456789ab"]), "--run-id"),
                  ("singkatan --slo di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                                          extra=["--slo", "2"]), "--slot-cost"),
                  ("singkatan --sequ di passthrough", _e2e(rep, m, cfg, "--versions", "9.1",
                                                           extra=["--sequ"]), "--sequential")]
        for name, argv, needle in cases:
            fake = E2EChild()
            rc, err, out = _run_full(argv, fake)
            ok &= check(f"input: {name} -> exit 2, tak spawn, tanpa baris output",
                        rc == 2 and fake.cmds == [] and out.strip() == ""
                        and (needle is None or needle in err))
        for flag in ("--run-id", "--slot-cost", "--progress-append", "--sequential-browsers"):
            ok &= check(f"RESERVED_PASSTHROUGH memuat {flag}", flag in mod.RESERVED_PASSTHROUGH)
        # Kontrol positif: sumber N = --slots > psm_e2e_slots > 6; kosong = default.
        for label, c, more, want in (
                ("default 6", cfg, [], "6 slot"),
                ("psm_e2e_slots kosong = default", _cfg(tmp, name="se.json", psm_e2e_slots=""),
                 [], "6 slot"),
                ("psm_e2e_slots '2'", _cfg(tmp, name="s2.json", psm_e2e_slots="2"), [], "2 slot"),
                ("--slots 4 menang atas psm_e2e_slots '2'", _cfg(tmp, name="s2b.json",
                                                                 psm_e2e_slots="2"),
                 ["--slots", "4"], "4 slot")):
            rc, err, _out = _run_full(_e2e(rep, m, c, "--cells", "9.1:chromium",
                                           more=[*more, "--verbose"]), E2EChild())
            ok &= check(f"slot: {label} -> {want}", rc == 0 and f"{want} sedaemon" in err)
    return ok


def test_e2e_child_not_run_kept():
    """Sel `not-run` dari anak (fail-fast antar-engine) dipertahankan tanpa derive_state."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)

        def behave(v, e):
            p = _child_payload(v, e, kind="fail")
            p["versions"][v]["cells"]["firefox"] = mod.e2e_module()._not_run_cell(
                f"fail-fast after {v}:chromium")
            return p, 3
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox"),
                                   E2EChild(behave))
        ff = (_hist(rep, "9.1", "firefox") or [{}])[0]
        ok &= check("anak not-run: state/conclusive/reason dipertahankan (bukan derive_state)",
                    (ff.get("state"), ff.get("conclusive"), ff.get("reason"))
                    == ("not-run", False, "fail-fast after 9.1:chromium")
                    and PL.derive_state(ff, "firefox")["state"] != "not-run")
        ok &= check("anak not-run: sisanya seperti sel yang tak di-drive (timestamp diisi, "
                    "phase_durations = wait-slots saja, field level-versi disalin)",
                    PL.parse_utc(ff.get("started_at")) and PL.parse_utc(ff.get("finished_at"))
                    and set(ff.get("phase_durations") or {}) == {"wait-slots"}
                    and ff.get("scenario_set") is None and ff.get("boot") == "cold")
        ok &= check("anak not-run: chromium fail, exit 3",
                    rc == 3 and _hist(rep, "9.1", "chromium")[0]["state"] == "fail")
    return ok


def test_e2e_own_exception():
    """ps-run-layer sendiri meledak (exception di pass admisi): tunggu terbuka berakhir
    `cancelled`, log antre ditutup DONE rc=crash, lalu exception dilempar ulang."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)

        def boom():
            raise RuntimeError("hitungan meledak")
        raised = False
        try:
            _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), E2EChild(), usage=boom)
        except RuntimeError:
            raised = True
        toks = [_tok(ln) for ln in _log_lines(rep, "9.1")]
        ok &= check("exception sendiri: dilempar ulang; END wait-slots cancelled + DONE rc=crash",
                    raised and any(t == "END" and d.startswith("wait-slots cancelled")
                                   for t, d in toks) and toks[-1] == ("DONE", "rc=crash"))
    return ok


def test_e2e_append_error_cancels():
    """Galat append menghentikan admisi: tak ada not-run/no-slots menyusul, tunggu terbuka
    berakhir `cancelled`, log versi antre ditutup DONE rc=2."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        Path(PL.history_path(rep, "mymod", "9.1", "chromium")).mkdir()
        fake = E2EChild(lambda v, e: (_child_payload(v, e, kind="fail"), 3))
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:chromium",
                                       more=["--slots", "1"]), fake)
        toks = [_tok(ln) for ln in _log_lines(rep, "8.1")]
        ok &= check("append error: exit 2 tanpa baris output, 8.1 tak di-spawn & tanpa rekaman",
                    rc == 2 and out.strip() == "" and _spawned(fake) == ["9.1"]
                    and _hist(rep, "8.1", "chromium") == [])
        ok &= check("append error: wait-slots 8.1 END cancelled, lalu DONE rc=2",
                    any(t == "END" and d.startswith("wait-slots cancelled") for t, d in toks)
                    and toks[-1] == ("DONE", "rc=2"))
    return ok


# --- CAP-1: --tier & canary (spec-psm-e2e-cap1-tiered-gate > Design Notes > Runner) ---------
def test_e2e_tier_bad_input():
    """I/O 'Bad input' sisi runner: --tier absen/2, --tier dgn lapis lain atau --merge-only,
    canary di luar himpunan -> exit 2 sebelum spawn."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        webkit = _cfg(tmp, name="webkit.json", psm_e2e_canary="9.1:webkit")
        webkit_off = _cfg(tmp, name="webkit-off.json", psm_e2e_canary="9.1:webkit",
                          psm_e2e_enabled=False)
        cases = [
            ("e2e tanpa --tier", _e2e(rep, m, cfg, "--versions", "9.1", tier=None), "--tier"),
            ("--tier 2", _e2e(rep, m, cfg, "--versions", "9.1", tier="2"), "--tier"),
            ("--tier x", _e2e(rep, m, cfg, "--cells", "9.1:chromium", tier="x"), "--tier"),
            ("--tier kosong", _e2e(rep, m, cfg, "--cells", "9.1:chromium", tier=""), "--tier"),
            ("--tier dgn lapis flashlight", ["--layer", "flashlight", "--module", m,
                                             "--reports-dir", rep, "--versions", "9.1",
                                             "--tier", "0"], "--tier"),
            ("--tier dgn lapis scenario", ["--layer", "scenario", "--module", m,
                                           "--reports-dir", rep, "--versions", "9.1",
                                           "--tier", "1"], "--tier"),
            ("--tier dgn --merge-only e2e", ["--layer", "e2e", "--module", m, "--reports-dir",
                                             rep, "--config", cfg, "--merge-only",
                                             "--tier", "0"], "--tier"),
            ("--tier dgn --merge-only flashlight", ["--layer", "flashlight", "--module", m,
                                                    "--reports-dir", rep, "--versions", "9.1",
                                                    "--merge-only", "--tier", "0"], "--tier"),
            ("canary 9.1:webkit tak terkonfigurasi", _e2e(rep, m, webkit, "--versions", "9.1"),
             "psm_e2e_canary"),
            ("canary 9.1:webkit walau psm_e2e_enabled false",
             _e2e(rep, m, webkit_off, "--cells", "9.1:chromium"), "psm_e2e_canary"),
        ]
        for raw in ("9.1", "9.1:chromium:x", "7.0:chromium", 91):
            c = _cfg(tmp, name=f"canary-{raw}.json".replace(":", "_"), psm_e2e_canary=raw)
            cases.append((f"canary {raw!r}", _e2e(rep, m, c, "--versions", "9.1"),
                          "psm_e2e_canary"))
        for name, argv, needle in cases:
            fake = E2EChild()
            rc, err, out = _run_full(argv, fake)
            ok &= check(f"input: {name} -> exit 2, tak spawn, tanpa baris output, menyebut {needle}",
                        rc == 2 and fake.cmds == [] and out.strip() == "" and needle in err)
        ok &= check("tak ada histori tertulis oleh error input --tier/canary",
                    not list(Path(rep).glob("*.jsonl")))
        # Kontrol positif: canary sah (bentuk longgar) dan tier 1 diterima.
        loose = _cfg(tmp, name="loose.json", psm_e2e_canary=" 8.1 : Firefox ")
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, loose, "--cells", "9.1:chromium", tier="1"), fake)
        ok &= check("kontrol: canary ' 8.1 : Firefox ' + --tier 1 -> exit 0, anak di-spawn",
                    rc == 0 and len(fake.cmds) == 1)
        ok &= check("kontrol: merge-only e2e tanpa --tier tetap sah",
                    _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                               "--config", cfg, "--merge-only"], E2EChild())[0] == 0)
    return ok


def test_e2e_tier_stamped():
    """`tier` = bilangan bulat JSON di SETIAP jenis rekaman: hasil anak, crash,
    browser-unavailable, no-slots, not-run."""
    ok = True

    def tiers(rep, cells):
        recs = [r for v, b in cells for r in _hist(rep, v, b)]
        return recs, [r.get("tier") for r in recs]

    def is_int(vals, want):
        return bool(vals) and all(type(t) is int and t == want for t in vals)

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        rc, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium", tier="1"), E2EChild())
        recs, ts = tiers(rep, [("9.1", "chromium")])
        ok &= check("tier: rekaman hasil anak (pass) -> tier 1 int",
                    rc == 0 and [r["state"] for r in recs] == ["pass"] and is_int(ts, 1))
        rc, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", "8.1:chromium+firefox"),
                               E2EChild(lambda v, e: (None, 1)))
        recs, ts = tiers(rep, [("8.1", "chromium"), ("8.1", "firefox")])
        ok &= check("tier: rekaman crash -> tier 0 int",
                    rc == 1 and [r["reason"] for r in recs] == ["crash", "crash"] and is_int(ts, 0))
        rc, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", "1.7.8:chromium+firefox", tier="1"),
                               E2EChild(lambda v, e: (_child_payload(v, ["chromium"],
                                                                     available=["chromium"]), 0)))
        recs, ts = tiers(rep, [("1.7.8", "firefox")])
        ok &= check("tier: rekaman browser-unavailable -> tier 1 int",
                    [r["reason"] for r in recs] == ["browser-unavailable"] and is_int(ts, 1))
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild()
        rc, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium", tier="1",
                                    more=["--slots", "1"], extra=["--startup-timeout", "0"]),
                               fake, usage=_usage(1, [{"job": "x-e2e-0900-beef", "host": "h",
                                                       "run": "r", "cost": 1}]))
        recs, ts = tiers(rep, [("9.1", "chromium")])
        ok &= check("tier: rekaman no-slots -> tier 1 int",
                    fake.cmds == [] and [r["reason"] for r in recs] == ["no-slots"]
                    and is_int(ts, 1))
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild(lambda v, e: (_child_payload(v, e, kind="fail"), 3) if v == "9.1"
                        else (_child_payload(v, e), 0))
        rc, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", THREE, tier="1",
                                    more=["--slots", "1"]), fake, usage=_usage(0))
        recs, ts = tiers(rep, [("9.1", "chromium"), ("8.1", "chromium"), ("1.7.8", "chromium")])
        ok &= check("tier: rekaman fail anak + not-run fail-fast -> tier 1 int",
                    rc == 3 and [r["state"] for r in recs] == ["fail", "not-run", "not-run"]
                    and is_int(ts, 1))
        line = PL.history_path(rep, "mymod", "8.1", "chromium").read_text().strip()
        ok &= check("tier: tertulis di baris histori sebagai angka JSON, bukan string",
                    '"tier": 1' in line or '"tier":1' in line)
    return ok


def test_e2e_tier_passthrough():
    """`--ti 30` sesudah `--` tetap sampai ke anak (= --timeout); `--tier`/`--tie` ditolak."""
    ok = True
    ok &= check("RESERVED_PASSTHROUGH memuat --tier", "--tier" in mod.RESERVED_PASSTHROUGH)
    ok &= check("reserved_in_passthrough: --ti lolos, --tie/--tier/--tier=1 tertangkap",
                mod.reserved_in_passthrough(["--ti", "30"]) == []
                and mod.reserved_in_passthrough(["--tie", "1"]) == ["--tier"]
                and mod.reserved_in_passthrough(["--tier", "1"]) == ["--tier"]
                and mod.reserved_in_passthrough(["--tier=1"]) == ["--tier"])
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild()
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                       extra=["--ti", "30"]), fake)
        cmd = fake.cmds[0] if fake.cmds else []
        ok &= check("--ti 30 sesudah `--` -> exit 0, anak menerima `--ti 30` apa adanya",
                    rc == 0 and len(fake.cmds) == 1 and "--ti" in cmd
                    and cmd[cmd.index("--ti") + 1] == "30")
        for extra in (["--tier", "1"], ["--tie", "1"], ["--tier=0"]):
            fake = E2EChild()
            rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium", extra=extra),
                                     fake)
            ok &= check(f"{extra[0]} sesudah `--` -> exit 2, tak spawn, menyebut --tier",
                        rc == 2 and fake.cmds == [] and out.strip() == "" and "--tier" in err)
    # Argparse anak asli memetakan `--ti` ke `--timeout` (bukti singkatan itu memang milik anak).
    p = subprocess.run([sys.executable, str(SCRIPTS / "ps-e2e-run.py"), "/tidak/ada", "--ti",
                        "bukan-angka"], capture_output=True, text=True, timeout=60)
    ok &= check("anak ps-e2e-run: `--ti` diurai sebagai --timeout",
                p.returncode == 2 and "--timeout" in p.stderr)
    return ok


# --- CAP-7: browser paralel — admisi biaya n / biaya 1, state yang diset anak -------------
SIX = "9.1:chromium+firefox,8.1:chromium+firefox,1.7.8:chromium+firefox"


def _cost_of(fake):
    """{versi: (--slot-cost, ada --sequential-browsers?)} per anak yang di-spawn."""
    return {_ver_of(c): (c[c.index("--slot-cost") + 1] if "--slot-cost" in c else None,
                         "--sequential-browsers" in c) for c in fake.cmds}


def _seed_hist(rep, ver, browser, *reasons, corrupt_tail=False, mode=None):
    """Histori sel berisi rekaman minimal (urutan = urutan append; terakhir = terbaru).
    `mode` = `browser_mode` tiap rekaman (null bila tak diberikan)."""
    path = PL.history_path(rep, "mymod", ver, browser)
    for i, reason in enumerate(reasons):
        PL.append_record(path, {"version": ver, "browser": browser, "started_at": _iso(i),
                                "state": "inconclusive" if reason else "pass",
                                "reason": reason, "browser_mode": mode})
    if corrupt_tail:
        with open(path, "a", encoding="utf-8") as f:
            f.write("{rusak\n")
    return path


def test_e2e_cap7_admission():
    """I/O 'Admission' & 'Admission short': biaya n paralel bila n slot bebas, else biaya 1
    `--sequential-browsers`; klaim slot membawa biaya yang sama; tak muat = tunggu."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        calls = {"n": 0}

        def usage():
            calls["n"] += 1
            return 0, [], None
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", SIX, more=["--slots", "6"]),
                                   fake, usage=usage)
        ok &= check("Admission: --slots 6, hitungan 0 -> tiga anak di pass pertama, biaya 2 "
                    "masing-masing, tanpa --sequential-browsers",
                    rc == 0 and calls["n"] == 1 and _cost_of(fake)
                    == {v: ("2", False) for v in ("9.1", "8.1", "1.7.8")})
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        seen, claims = {}, {}
        fake = E2EChild(delay={"9.1": 0.3, "8.1": 0.3},
                        hook=lambda v: claims.setdefault(v, [
                            c for es in FL._registry_entries().values() for e in es
                            if e.get("pid") == FL.OWNER_PID for c in e.get("slot_claims") or []]))

        def spawn(cmd):
            seen[_ver_of(cmd)] = list(fake.done)  # anak yang sudah selesai saat ini di-spawn
            return fake(cmd)
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", SIX, more=["--slots", "3"]),
                                  spawn, usage=_usage(0))
        cost = _cost_of(fake)
        ok &= check("Admission short: 9.1 biaya 2 paralel; 8.1 biaya 1 --sequential-browsers",
                    rc == 0 and cost.get("9.1") == ("2", False)
                    and cost.get("8.1") == ("1", True))
        ok &= check("Admission short: 1.7.8 menunggu (di-spawn baru sesudah anak lain di-reap)",
                    seen.get("9.1") == [] and seen.get("8.1") == [] and seen.get("1.7.8")
                    and _hist(rep, "1.7.8", "chromium")[0]["phase_durations"]["wait-slots"]
                    ["seconds"] > 0)
        ok &= check("Admission short: klaim slot di registry membawa biaya admisi (2 dan 1)",
                    sorted(c["cost"] for c in claims.get("9.1") or []) == [1, 2])
        ok &= check("Admission short: fallback sekuensial di-log menyebut versinya",
                    "8.1" in err and "--sequential-browsers" in err)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:firefox",
                                        more=["--slots", "6"]), fake, usage=_usage(0))
        ok &= check("satu engine: biaya 1, tanpa --sequential-browsers",
                    rc == 0 and _cost_of(fake) == {"9.1": ("1", False), "8.1": ("1", False)})
    return ok


def _iso_cfg(tmp, **more):
    """Config mode default `isolated` (key absen)."""
    return _cfg(tmp, psm_e2e_browser_mode=None, **more)


def _unit_of(cmd):
    """`<ver>:<engines>` satu anak (versi + --engines)."""
    return f"{_ver_of(cmd)}:{cmd[cmd.index('--engines') + 1]}"


def _cell_log(rep, ver, browser):
    p = Path(rep) / f"mymod-e2e-{ver}-{browser}.progress.log"
    return p.read_text(encoding="utf-8").splitlines() if p.is_file() else []


def test_e2e_isolated_default():
    """Mode browser default `isolated` (cell-contract.md > Runner > Browser mode): satu anak
    satu-engine per sel (biaya 1, tanpa --sequential-browsers), -o & log kemajuan per sel,
    rekaman `browser_mode: isolated`, histori parallel-unconfirmed tak memaksa apa pun."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _iso_cfg(tmp)
        _seed_hist(rep, "8.1", "firefox", "parallel-unconfirmed")
        fake = E2EChild()
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", SIX, more=["--slots", "6"]),
                                 fake, usage=_usage(0))
        units = sorted(_unit_of(c) for c in fake.cmds)
        ok &= check("isolated: enam anak, satu per sel, masing-masing satu engine",
                    rc == 0 and units == sorted(f"{v}:{b}" for v in ("9.1", "8.1", "1.7.8")
                                                for b in ("chromium", "firefox")))
        ok &= check("isolated: tiap anak --slot-cost 1, tanpa --sequential-browsers",
                    all(c[c.index("--slot-cost") + 1] == "1" and "--sequential-browsers" not in c
                        for c in fake.cmds))
        outs = [_out_of(c) for c in fake.cmds]
        logs = [c[c.index("--progress-file") + 1] for c in fake.cmds]
        runs = [c[c.index("--run-id") + 1] for c in fake.cmds]
        ok &= check("isolated: -o, --progress-file dan klaim --run-id unik per sel",
                    len(set(outs)) == 6 and len(set(logs)) == 6 and len(set(runs)) == 6)
        ok &= check("isolated: log kemajuan per sel <module>-e2e-<ver>-<browser>.progress.log",
                    sorted(Path(x).name for x in logs)
                    == sorted(f"mymod-e2e-{v}-{b}.progress.log" for v in ("9.1", "8.1", "1.7.8")
                              for b in ("chromium", "firefox"))
                    and all(_tok(ln)[0] for ln in _cell_log(rep, "8.1", "firefox")))
        recs = [_hist(rep, v, b)[-1] for v in ("9.1", "8.1", "1.7.8")
                for b in ("chromium", "firefox")]
        ok &= check("isolated: rekaman browser_mode `isolated`, pass, kunci rekaman persis",
                    all(r["browser_mode"] == "isolated" and r["state"] == "pass"
                        and set(r) == RECORD_FIELDS for r in recs))
        ok &= check("isolated: histori parallel-unconfirmed tak dibaca untuk memaksa sekuensial",
                    "parallel-unconfirmed" not in err and "--sequential-browsers" not in err)
        ok &= check("isolated: mode dicetak di stderr; baris output memuat keenam sel",
                    "mode browser: isolated" in err
                    and sorted(_line(out)["appended"]) == sorted(
                        f"{v}:{b}" for v in ("9.1", "8.1", "1.7.8")
                        for b in ("chromium", "firefox")))
    # Slot terbatas: --slots 2 -> paling banyak dua container sel serentak
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _iso_cfg(tmp)
        live, peak = [0], [0]
        lock = __import__("threading").Lock()
        fake = E2EChild()

        def spawn(cmd):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            try:
                time.sleep(0.1)
                return fake(cmd)
            finally:
                with lock:
                    live[0] -= 1
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox,8.1:chromium",
                                        more=["--slots", "2"]), spawn, usage=_usage(0))
        ok &= check("isolated --slots 2: tiga sel jalan, paling banyak dua serentak, sel ketiga "
                    "menunggu wait-slots", rc == 0 and len(fake.cmds) == 3 and peak[0] == 2
                    and _hist(rep, "8.1", "chromium")[0]["phase_durations"]["wait-slots"]
                    ["seconds"] > 0)
    # Satu sel per versi (mis. --cells 9.1:chromium): kunci unit tetap versi, log tetap per sel
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _iso_cfg(tmp)
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), fake)
        ok &= check("isolated satu sel: satu anak, log mymod-e2e-9.1-chromium.progress.log",
                    rc == 0 and len(fake.cmds) == 1
                    and Path(fake.arg("--progress-file")[0]).name
                    == "mymod-e2e-9.1-chromium.progress.log"
                    and _hist(rep, "9.1", "chromium")[0]["browser_mode"] == "isolated")
    return ok


def test_e2e_isolated_failfast():
    """Fail-fast di mode isolated: sel gagal pertama (urutan selesai) -> sel antre `not-run`
    `fail-fast after <ver>:<browser>`, sel in-flight (browser lain versi yang sama) selesai;
    log sel yang tak dimulai = satu baris DONE rc=not-run; exit 3."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _iso_cfg(tmp)
        def behave(v, e):
            if (v, e) == ("9.1", ["chromium"]):
                return _child_payload(v, e, kind="fail"), 3
            time.sleep(0.4)  # 9.1:firefox masih in-flight saat 9.1:chromium di-reap
            return _child_payload(v, e), 0
        fake = E2EChild(behave)
        rc, _err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                       "9.1:chromium+firefox,8.1:chromium+firefox",
                                       more=["--slots", "2"]), fake, usage=_usage(0))
        ok &= check("isolated fail-fast: exit 3, hanya kedua sel 9.1 di-spawn",
                    rc == 3 and sorted(_unit_of(c) for c in fake.cmds)
                    == ["9.1:chromium", "9.1:firefox"])
        ok &= check("isolated fail-fast: 9.1:firefox (in-flight) selesai & di-append pass",
                    [r["state"] for r in _hist(rep, "9.1", "firefox")] == ["pass"])
        nr = [_hist(rep, "8.1", b)[0] for b in ("chromium", "firefox")]
        ok &= check("isolated fail-fast: 8.1 x2 not-run `fail-fast after 9.1:chromium`",
                    all((r["state"], r["reason"]) == ("not-run", "fail-fast after 9.1:chromium")
                        for r in nr) and all(r["browser_mode"] is None for r in nr))
        ok &= check("isolated fail-fast: log sel 8.1 = satu baris DONE rc=not-run",
                    all([_tok(ln) for ln in _cell_log(rep, "8.1", b)]
                        == [("DONE", "rc=not-run fail-fast after 9.1:chromium")]
                        for b in ("chromium", "firefox")))
        ok &= check("isolated fail-fast: appended memuat keempat sel",
                    sorted(_line(out)["appended"]) == ["8.1:chromium", "8.1:firefox",
                                                       "9.1:chromium", "9.1:firefox"])
    # no-slots: cap penuh sampai batas -> tiap sel antre no-slots, log per sel DONE rc=no-slots
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _iso_cfg(tmp)
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox",
                                        more=["--slots", "1"],
                                        extra=["--startup-timeout", "0"]), fake,
                                   usage=_usage(1, [{"job": "x", "host": "h", "cost": 1,
                                                     "run": "r"}]))
        ok &= check("isolated no-slots: tak ada anak, kedua sel inconclusive no-slots, exit 1",
                    rc == 1 and fake.cmds == []
                    and all(_hist(rep, "9.1", b)[0]["reason"] == "no-slots"
                            for b in ("chromium", "firefox"))
                    and all(_tok(_cell_log(rep, "9.1", b)[-1]) == ("DONE", "rc=no-slots")
                            for b in ("chromium", "firefox")))
    return ok


def test_e2e_browser_mode_config():
    """`psm_e2e_browser_mode`: absen/kosong = isolated; `shared` = satu anak per versi (CAP-7);
    strip + huruf kecil; nilai lain / bukan string = exit 2 menyebut key-nya, tanpa spawn."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        for val, want in (("", 6), (" Isolated ", 6), ("SHARED", 3)):
            cfg = _cfg(tmp, name=f"c-{len(val)}-{want}.json", psm_e2e_browser_mode=val)
            fake = E2EChild()
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", SIX, more=["--slots", "6"]),
                                       fake, usage=_usage(0))
            ok &= check(f"psm_e2e_browser_mode {val!r}: {want} anak", rc == 0
                        and len(fake.cmds) == want)
        for val in ("parallel", "per-cell", 1, ["isolated"]):
            cfg = _cfg(tmp, name="bad.json", psm_e2e_browser_mode=val)
            fake = E2EChild()
            rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", SIX), fake)
            ok &= check(f"psm_e2e_browser_mode {val!r}: exit 2 menyebut key, tanpa spawn/output",
                        rc == 2 and "psm_e2e_browser_mode" in err and fake.cmds == []
                        and out.strip() == "")
    return ok


def test_e2e_cap7_unconfirmed_history():
    """I/O 'Unconfirmed history': rekaman TERBARU satu sel terkonfigurasi ber-reason
    `parallel-unconfirmed` -> biaya 1 `--sequential-browsers`, berapa pun slot bebas."""
    ok = True
    for label, seed, want91, want81 in (
            ("8.1:firefox terbaru parallel-unconfirmed",
             lambda rep: _seed_hist(rep, "8.1", "firefox", None, "parallel-unconfirmed"),
             ("2", False), ("1", True)),
            ("parallel-unconfirmed LAMA, terbaru pass -> tak dipaksa",
             lambda rep: _seed_hist(rep, "8.1", "firefox", "parallel-unconfirmed", None),
             ("2", False), ("2", False)),
            ("sel terkonfigurasi di luar --cells (8.1:firefox) tetap memaksa 8.1",
             lambda rep: _seed_hist(rep, "8.1", "firefox", "parallel-unconfirmed"),
             ("2", False), ("1", True)),
            ("ekor histori rusak -> dipaksa sekuensial (rekaman terbaru tak diketahui)",
             lambda rep: _seed_hist(rep, "8.1", "chromium", None, corrupt_tail=True),
             ("2", False), ("1", True)),
            # Grup C butir 5: worker crash / gagal luncur di mode paralel -> run berikut sekuensial
            ("8.1:chromium terbaru paralel crash (worker)",
             lambda rep: _seed_hist(rep, "8.1", "chromium", "crash", mode="parallel"),
             ("2", False), ("1", True)),
            ("8.1:firefox terbaru paralel launch-error",
             lambda rep: _seed_hist(rep, "8.1", "firefox", "launch-error", mode="parallel"),
             ("2", False), ("1", True)),
            ("crash anak seutuhnya (browser_mode null) -> tak dipaksa",
             lambda rep: _seed_hist(rep, "8.1", "chromium", "crash"),
             ("2", False), ("2", False)),
            ("launch-error di mode sekuensial -> tak dipaksa",
             lambda rep: _seed_hist(rep, "8.1", "chromium", "launch-error", mode="sequential"),
             ("2", False), ("2", False)),
            ("paralel crash LAMA, terbaru pass -> tak dipaksa",
             lambda rep: _seed_hist(rep, "8.1", "chromium", "crash", None, mode="parallel"),
             ("2", False), ("2", False))):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp, browsers="chromium,firefox,webkit")
            seed(rep)
            cells = ("9.1:chromium+firefox,8.1:chromium+webkit" if "di luar" in label
                     else "9.1:chromium+firefox,8.1:chromium+firefox")
            fake = E2EChild()
            rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", cells, more=["--slots", "6"]),
                                      fake, usage=_usage(0))
            cost = _cost_of(fake)
            ok &= check(f"{label}: 9.1 {want91}, 8.1 {want81}",
                        rc == 0 and cost.get("9.1") == want91 and cost.get("8.1") == want81)
            if want81[1]:
                ok &= check(f"{label}: alasan pemaksaan di-log", "8.1" in err
                            and ("parallel-unconfirmed" in err or "rusak" in err
                                 or "parallel crash" in err or "parallel launch-error" in err))
    return ok


def test_e2e_cap7_child_set_states():
    """State yang DISET anak (`parallel-unconfirmed`, `sequential-reset`, `crash`) dipertahankan
    tanpa derive_state; `errors` sel ditambahkan SESUDAH `errors` level-versi, tak ke saudara."""
    ok = True
    v_err = ["catatan level-versi"]

    def behave_pu(v, e):
        p = _child_payload(v, e)
        vres = p["versions"][v]
        vres["errors"] = list(v_err)
        vres["browser_mode"] = "parallel"
        vres["cells"]["chromium"].update(
            state="inconclusive", conclusive=False, reason="parallel-unconfirmed",
            errors=["reset-db: exit 1"], findings=[],
            parallel_only=[{"scenario": "a", "action": "expect_text", "step": 3}])
        return p, 1

    def behave_sr(v, e):
        p = _child_payload(v, e)
        vres = p["versions"][v]
        vres["errors"] = list(v_err)
        e2e = mod.e2e_module()
        vres["cells"]["chromium"] = e2e._child_state(e2e._new_cell(), "crash")
        vres["cells"]["firefox"] = e2e._child_state(e2e._new_cell(), "sequential-reset",
                                                    ["reset-files: timeout"])
        return p, 1
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox"),
                                   E2EChild(behave_pu), usage=_usage(0))
        ch = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ff = (_hist(rep, "9.1", "firefox") or [{}])[0]
        ok &= check("parallel-unconfirmed: state/conclusive/reason dipertahankan (bukan "
                    "derive_state)",
                    (ch.get("state"), ch.get("conclusive"), ch.get("reason"))
                    == ("inconclusive", False, "parallel-unconfirmed")
                    and PL.derive_state(ch, "chromium")["reason"] != "parallel-unconfirmed")
        ok &= check("parallel-unconfirmed: errors = level-versi lalu level-sel; parallel_only "
                    "dibawa", ch.get("errors") == [*v_err, "reset-db: exit 1"]
                    and ch.get("parallel_only") == [{"scenario": "a", "action": "expect_text",
                                                     "step": 3}])
        ok &= check("saudara (firefox, state derive_state): errors = level-versi saja",
                    ff.get("reason") != "parallel-unconfirmed" and ff.get("errors") == v_err
                    and set(ff) == RECORD_FIELDS and set(ch) == RECORD_FIELDS)
        ok &= check("parallel-unconfirmed -> exit 1", rc == 1)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox"),
                                   E2EChild(behave_sr), usage=_usage(0))
        ch = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ff = (_hist(rep, "9.1", "firefox") or [{}])[0]
        ok &= check("crash worker (diset anak): inconclusive/crash dipertahankan, errors tanpa "
                    "tambahan sel, timestamp diisi",
                    (ch.get("state"), ch.get("reason")) == ("inconclusive", "crash")
                    and ch.get("errors") == v_err and bool(PL.parse_utc(ch.get("started_at")))
                    and bool(PL.parse_utc(ch.get("finished_at"))))
        ok &= check("sequential-reset: dipertahankan, errors = level-versi + sub-fase sel",
                    (ff.get("state"), ff.get("conclusive"), ff.get("reason"))
                    == ("inconclusive", False, "sequential-reset")
                    and ff.get("errors") == [*v_err, "reset-files: timeout"])
        ok &= check("crash/sequential-reset -> exit 1", rc == 1)
    return ok


def test_e2e_cap7_engine_worker_reserved():
    """`--engine-worker` (mode internal anak) DILARANG di passthrough, singkatannya juga."""
    ok = check("RESERVED_PASSTHROUGH memuat --engine-worker",
               "--engine-worker" in mod.RESERVED_PASSTHROUGH)
    ok &= check("--engine-worker & singkatan --engine-w tertangkap",
                mod.reserved_in_passthrough(["--engine-worker"]) == ["--engine-worker"]
                and mod.reserved_in_passthrough(["--engine-w"]) == ["--engine-worker"])
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        for extra in (["--engine-worker"], ["--engine-wo"]):
            fake = E2EChild()
            rc, err, out = _run_full(_e2e(rep, m, cfg, "--versions", "9.1", extra=extra), fake)
            ok &= check(f"{extra[0]} di passthrough -> exit 2, tak spawn, tanpa baris output",
                        rc == 2 and fake.cmds == [] and out.strip() == ""
                        and "--engine-worker" in err)
    return ok


# ---------------------------------------------------------------------------
# CAP-4: --scenarios-from-failed (failed set dari histori sel -> --scenarios=<seed> anak)
# ---------------------------------------------------------------------------
def _flag_eq(cmd, flag):
    """Nilai token `--flag=value` di argv (E2EChild.arg hanya membaca token SESUDAH flag)."""
    vals = [tok.split("=", 1)[1] for tok in cmd if tok.startswith(flag + "=")]
    return vals[0] if len(vals) == 1 else (None if not vals else vals)


def _scen_tokens(cmd):
    return [tok for tok in cmd if tok.startswith("--scenarios")]


def _rec_full(rep, ver, browser, state="fail", findings=(), inconclusive=(), scenario_set="full",
              **more):
    """Rekaman valid di histori sel (scenario_set/failed set yang dibaca runner), lengkap
    INCOMPLETE_KEYS supaya pass/fail-nya konklusif (failed set hanya dari rekaman konklusif)."""
    path = PL.history_path(rep, "mymod", ver, browser)
    n = len(PL.read_history(path, ver, browser)[0])
    rec = {"version": ver, "browser": browser, "started_at": _iso(100 + n), "state": state,
           "reason": None, "scenario_set": scenario_set, "session": "s" * 16,
           "source_fingerprint": "fp", "image_tag": "9.1.4-nginx", "boot": "cold",
           "install": {"ok": True}, "authored_assertions": 1, "scenario_notes": [],
           "browser_notes": [],
           "findings": [{"scenario": s, "step": 1, "action": "expect_text"} for s in findings],
           "inconclusive": [{"scenario": s} for s in inconclusive]}
    rec.update(more)
    PL.append_record(path, rec)


def _partial_child(fake_ref):
    """behave anak palsu: sel mencap `partial` bila argv-nya membawa token `--scenarios=`."""
    def behave(ver, engines):
        payload = _child_payload(ver, engines)
        if any(t.startswith("--scenarios=") for t in fake_ref[0].cmds[-1]):
            for cell in payload["versions"][ver]["cells"].values():
                cell["scenario_set"] = "partial"
        return payload, 0
    return behave


def _sff_lines(err):
    return [ln for ln in err.splitlines() if ln.startswith("scenarios-from-failed:")]


def test_e2e_cap4_scenarios_from_failed():
    """AC (a) + baris 'Runner resolve' / 'Runner fallback' / 'Runner pick'."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        sff = ["--scenarios-from-failed"]

        def run(more=sff):
            ref = [None]
            fake = E2EChild(behave=_partial_child(ref))
            ref[0] = fake
            rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium", more=more),
                                     fake)
            return rc, err, fake

        # AC (a): rekaman full terbaru gagal di X -> tepat satu token --scenarios=X
        _rec_full(rep, "9.1", "chromium", findings=["X"])
        rc, err, fake = run()
        ok &= check("AC (a): argv anak punya TEPAT satu elemen --scenarios*, = --scenarios=X",
                    rc == 0 and len(fake.cmds) == 1
                    and _scen_tokens(fake.cmds[0]) == ["--scenarios=X"]
                    and _flag_eq(fake.cmds[0], "--scenarios") == "X")
        ok &= check("AC (a): scenario_set rekaman yang di-append disalin verbatim dari anak (partial)",
                    _hist(rep, "9.1", "chromium")[-1]["scenario_set"] == "partial")
        rc, err, fake = run(more=())
        ok &= check("AC (a): tanpa --scenarios-from-failed tak ada elemen argv --scenarios*",
                    rc == 0 and _scen_tokens(fake.cmds[0]) == []
                    and _hist(rep, "9.1", "chromium")[-1]["scenario_set"] == "full"
                    and _sff_lines(err) == [])
        # Runner resolve: findings X + inconclusive Y (urut) -> --scenarios=X,Y
        _rec_full(rep, "9.1", "chromium", findings=["Y"], inconclusive=["X"])
        _rec_full(rep, "9.1", "chromium", findings=["Y", "X"], inconclusive=["Y"])
        rc, err, fake = run()
        ok &= check("Runner resolve: findings + inconclusive, diurutkan, satu token --scenarios=X,Y",
                    _scen_tokens(fake.cmds[0]) == ["--scenarios=X,Y"])

    def pick(*recs, label, want, reason=None):
        nonlocal ok
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _cfg(tmp)
            for kw in recs:
                _rec_full(rep, "9.1", "chromium", **kw)
            fake = E2EChild()
            rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                           more=["--scenarios-from-failed"]), fake)
            toks = _scen_tokens(fake.cmds[0]) if fake.cmds else None
            if want is None:
                lines = _sff_lines(err)
                ok &= check(f"Runner pick: {label} -> tanpa --scenarios, satu baris alasan stderr",
                            rc == 0 and toks == [] and len(lines) == 1
                            and (reason is None or reason in lines[0]))
            else:
                ok &= check(f"Runner pick: {label} -> --scenarios={want}",
                            rc == 0 and toks == [f"--scenarios={want}"])

    fx = {"findings": ["X"]}
    pick(fx, {"state": "fail", "findings": ["Z"], "scenario_set": "partial"},
         label="full fail {X} lalu partial fail {Z} lebih baru", want="X")
    pick(fx, {"state": "inconclusive", "reason": "crash", "scenario_set": None},
         label="full fail {X} lalu rekaman crash (scenario_set null) lebih baru", want="X")
    pick({"findings": ["X"], "source_fingerprint": "basi"},
         label="full fail {X} ber-source_fingerprint beda (basi)", want="X")
    pick({"findings": ["X"], "boot": "warm"}, label="full fail {X} warm", want="X")
    pick(fx, {"state": "pass"}, label="full fail {X} lalu full pass lebih baru", want=None,
         reason="kosong")
    pick({"findings": ["X", "a,b"]}, label="failed set {X, 'a,b'}", want=None, reason="'a,b'")
    pick({"findings": ["X", " a"]}, label="failed set {X, ' a'} (spasi depan)", want=None,
         reason="' a'")
    pick({"findings": ["X", "a "]}, label="failed set {X, 'a '} (spasi belakang)", want=None,
         reason="'a '")
    # Grup C butir 2 (deferred item 26, diputuskan Budi 2026-11-30): failed set dari rekaman full
    # KONKLUSIF terbaru — inconclusive full sesudah fail {X} dilewati -> tetap --scenarios=X.
    pick(fx, {"state": "inconclusive", "reason": "errors"},
         label="full fail {X} lalu full inconclusive (dilewati)", want="X")
    pick(fx, {"state": "inconclusive", "reason": "parallel-unconfirmed",
              "findings": [], "parallel_only": [{"scenario": "Q"}]},
         label="full fail {X} lalu full parallel-unconfirmed (dilewati)", want="X")
    pick(fx, {"state": "pass", "authored_assertions": None},
         label="full fail {X} lalu pass incomplete-record (tak konklusif, dilewati)", want="X")
    pick({"state": "inconclusive", "reason": "errors", "findings": ["X"]},
         label="hanya full inconclusive (tak ada rekaman full konklusif)", want=None,
         reason="belum punya")
    pick({"state": "fail", "findings": ["Z"], "scenario_set": "partial"},
         label="hanya rekaman partial (tak ada rekaman full)", want=None, reason="belum punya")

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        argv = _e2e(rep, m, cfg, "--cells", "9.1:chromium", more=["--scenarios-from-failed"])
        fake = E2EChild()
        rc, err, _out = _run_full(argv, fake)
        lines = _sff_lines(err)
        ok &= check("Runner fallback: tanpa histori -> tanpa --scenarios, satu baris alasan stderr",
                    rc == 0 and _scen_tokens(fake.cmds[0]) == [] and len(lines) == 1
                    and "belum punya rekaman scenario_set full" in lines[0])
        # Ekor rusak tak mengubah apa pun (rekaman valid saja)
        _rec_full(rep, "9.1", "chromium", findings=["X"])
        with open(PL.history_path(rep, "mymod", "9.1", "chromium"), "a", encoding="utf-8") as f:
            f.write("{rusak\n")
        fake = E2EChild()
        rc, err, _out = _run_full(argv, fake)
        ok &= check("ekor histori rusak: rekaman valid tetap dibaca -> --scenarios=X",
                    _scen_tokens(fake.cmds[0]) == ["--scenarios=X"])
        # Docker absen: dilewati SEBELUM resolve -> tak ada baris alasan, tak ada anak
        fake = E2EChild()
        rc, err, out = _run_full(argv, fake, docker=False)
        ok &= check("Docker absen: skipped, histori tak dibaca (tanpa baris scenarios-from-failed)",
                    rc == 0 and fake.cmds == [] and _sff_lines(err) == []
                    and _line(out)["e2e_status"] == "skipped")
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        # Histori tak terbaca (path = folder) -> PlanInputError -> run penuh, satu baris path+alasan
        hp = PL.history_path(rep, "mymod", "9.1", "chromium")
        hp.mkdir(parents=True)
        fake = E2EChild()
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                       more=["--scenarios-from-failed"]), fake)
        lines = _sff_lines(err)
        ok &= check("histori tak terbaca -> tanpa --scenarios, satu baris menyebut path & alasan",
                    len(fake.cmds) == 1 and _scen_tokens(fake.cmds[0]) == [] and len(lines) == 1
                    and str(hp) in lines[0] and "tak terbaca" in lines[0])
    return ok


def test_e2e_cap4_bad_input():
    """Baris 'Bad runner input': --scenarios-from-failed > 1 sel, lapis lain, --merge-only;
    `--scenarios`/`--sce` di passthrough -> exit 2 sebelum spawn."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        sff = ["--scenarios-from-failed"]
        cases = [
            ("--cells 9.1:chromium+firefox", _e2e(rep, m, cfg, "--cells", "9.1:chromium+firefox",
                                                  more=sff), "TEPAT SATU sel"),
            ("--versions 9.1 dgn dua browser terkonfigurasi",
             _e2e(rep, m, cfg, "--versions", "9.1", more=sff), "TEPAT SATU sel"),
            ("--cells dua versi", _e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:firefox",
                                       more=sff), "TEPAT SATU sel"),
            ("lapis flashlight", ["--layer", "flashlight", "--module", m, "--reports-dir", rep,
                                  "--versions", "9.1", *sff], "--scenarios-from-failed"),
            ("--merge-only e2e", ["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                  "--config", cfg, "--merge-only", *sff],
             "--scenarios-from-failed"),
            ("-- --scenarios x", _e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                      extra=["--scenarios", "x"]), "--scenarios"),
            ("-- --sce x", _e2e(rep, m, cfg, "--cells", "9.1:chromium", extra=["--sce", "x"]),
             "--scenarios"),
            ("-- --scenarios=x", _e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                      extra=["--scenarios=x"]), "--scenarios"),
        ]
        for name, argv, needle in cases:
            fake = E2EChild()
            rc, err, out = _run_full(argv, fake)
            ok &= check(f"input: {name} -> exit 2, tak spawn, tanpa baris output, menyebut {needle}",
                        rc == 2 and fake.cmds == [] and out.strip() == "" and needle in err
                        and _sff_lines(err) == [])
        ok &= check("tak ada histori tertulis/dibaca oleh error input --scenarios-from-failed",
                    not list(Path(rep).glob("*.jsonl")))
        ok &= check("RESERVED_PASSTHROUGH memuat --scenarios", "--scenarios" in mod.RESERVED_PASSTHROUGH)
        ok &= check("singkatan minimum --sce: --sce/--scenario tertangkap, --scr/--sc tidak",
                    mod.reserved_in_passthrough(["--sce"]) == ["--scenarios"]
                    and mod.reserved_in_passthrough(["--scenario=a"]) == ["--scenarios"]
                    and mod.reserved_in_passthrough(["--scr", "x"]) == []
                    and mod.reserved_in_passthrough(["--sc", "x"]) == [])
        # Kontrol positif: --scr… tetap sampai ke --screenshot-dir anak; --versions satu browser sah
        shots = str(Path(rep) / "shots")
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium",
                                        extra=["--scr", shots]), fake)
        got = fake.arg("--screenshot-dir")
        ok &= check("kontrol: passthrough --scr <dir> tetap jadi --screenshot-dir anak (distempel)",
                    rc == 0 and len(fake.cmds) == 1 and got[0] is not None
                    and got[0].startswith(shots + "/run-") and _scen_tokens(fake.cmds[0]) == [])
        one = _cfg(tmp, name="one.json", browsers="firefox")
        fake = E2EChild()
        rc, _err, _out = _run_full(_e2e(rep, m, one, "--versions", "9.1", more=sff), fake)
        ok &= check("kontrol: --versions 9.1 dgn satu browser terkonfigurasi = satu sel, sah",
                    rc == 0 and len(fake.cmds) == 1)
    return ok


# ---------------------------------------------------------------------------
# CAP-5: container warm (--warm) — rantai runner, rekaman, Teardown, input error
# ---------------------------------------------------------------------------
import fcntl as _fcntl
import signal as _signal
import threading as _threading

WARM_CELL = "9.1:chromium"
WARM_ID_RE = re.compile(r"^mymod-e2e-warm-\d{4}-[0-9a-f]{4}$")
# PID di atas pid_max Linux terbesar (2^22): kill() selalu ESRCH — keeper palsu tak pernah
# menyinyal proses nyata.
SAFE_PID = 4194304 + 4242


class FakeProc:
    """Proses keeper palsu (Popen): poll/wait/terminate/kill; `exit(rc)` = keeper keluar."""

    def __init__(self, pid=SAFE_PID):
        self.pid, self.returncode = pid, None
        self.terminated = self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        deadline = time.monotonic() + (timeout or 0)
        while self.returncode is None and time.monotonic() < deadline:
            time.sleep(0.01)
        if self.returncode is None:
            raise subprocess.TimeoutExpired("keeper", timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        if self.returncode is None:
            self.returncode = -15

    def kill(self):
        self.killed = True
        if self.returncode is None:
            self.returncode = -9

    def exit(self, rc):
        self.returncode = rc


class FakeKeeper:
    """Popen keeper palsu: merekam argv; `act(proc, wid, cmd)` (perilaku keeper) jalan di thread
    sesudah `delay`. `exc` = Popen melempar (spawn gagal)."""

    def __init__(self, act=None, delay=0.0, exc=None):
        self.cmds, self.procs, self.wids = [], [], []
        self.act, self.delay, self.exc = act, delay, exc
        self.starting_seen = []

    def __call__(self, cmd, stderr):
        if self.exc is not None:
            raise self.exc
        self.cmds.append(list(cmd))
        wid = cmd[cmd.index("--job-id") + 1]
        self.wids.append(wid)
        proc = FakeProc()
        self.procs.append(proc)
        if self.act:
            _threading.Thread(target=self._run, args=(proc, wid, list(cmd)), daemon=True).start()
        return proc

    def _run(self, proc, wid, cmd):
        time.sleep(self.delay)
        self.starting_seen.append(FL.read_private_json(FL.WARM_DIR / wid / "starting"))
        self.act(proc, wid, cmd)


class StopRec:
    """`fl.stop_job` palsu: merekam warm-id (+ hook saat dipanggil)."""

    def __init__(self, hook=None):
        self.calls, self.hook = [], hook

    def __call__(self, job_id, *a, **k):
        self.calls.append(job_id)
        if self.hook:
            self.hook(job_id)
        return {"mode": "stop-job", "job": job_id, "status": "stopped"}


def _live(fl, wid, info):
    return "live"


def _tag(ver):
    return FL.resolve_tag(FL.parse_tag_map(None, None), ver)


def _session_payload(m, ver, *, cmd=None, cfg=None, owner=SESSION, **over):
    """session.json keeper yang LOLOS pre-iteration check (requested = warm_requested argv keeper)."""
    argv = cmd[2:] if cmd else [m, "--versions", ver, *(["--config", cfg] if cfg else [])]
    st = os.stat(os.path.realpath(m))
    p = {"owner": owner, "keeper_pid": SAFE_PID, "module": os.path.realpath(m),
         "module_inode": [st.st_dev, st.st_ino], "version": ver, "image_tag": _tag(ver),
         "requested": mod.e2e_module().warm_requested(argv),
         "resolved": {"orchestrator": "compose", "ps_domain": "localhost:8123", "port": 8123},
         "session": {"mode": "compose", "project": "p", "compose_file": "/x/c.yml",
                     "tmpdir": "/x", "ps_container": "psm-fl-x-ps"},
         "progress_file": None, "boot_id": "keeperboot01",
         "boot_phases": {"pull": {"seconds": 1.0, "outcome": "ok"},
                         "wait-healthy": {"seconds": 20.0, "outcome": "ok"}},
         "wall_clock": 33.5}
    p.update(over)
    return p


def _trusted_dir(warm_dir):
    if not warm_dir.exists():
        os.mkdir(warm_dir, 0o700)
        os.chmod(warm_dir, 0o700)


def _write_keeper(wid, *, session=None, starting=None, lease=True, register=True):
    """Direktori keeper di WARM_DIR (dialihkan). Keeper ber-session.json juga terdaftar di
    registry (seperti keeper nyata: job_register sebelum boot), kecuali `register=False`."""
    _trusted_dir(FL.WARM_DIR)
    d = FL.WARM_DIR / wid
    d.mkdir(mode=0o700, exist_ok=True)
    if lease and not (d / "lease").exists():
        os.close(os.open(d / "lease", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    if starting is not None:
        FL.write_private_json(d / "starting", starting)
    if session is not None:
        FL.write_private_json(d / "session.json", session)
        if register:
            _seed_entry(FL.JOB_REGISTRY, wid, session.get("keeper_pid") or SAFE_PID, [],
                        run=session.get("boot_id"), script="ps-e2e-run.py")


def _act_session(m, **over):
    """Perilaku keeper: lease + session.json (boot_id = RUN_ID klaimnya)."""
    def act(proc, wid, cmd):
        ver = cmd[cmd.index("--versions") + 1]
        payload = _session_payload(m, ver, cmd=cmd, keeper_pid=proc.pid,
                                   boot_id=cmd[cmd.index("--run-id") + 1])
        payload.update(over)
        _write_keeper(wid, session=payload)
    return act


def _act_exit(rc, result=None, raw=None):
    """Perilaku keeper: keluar `rc` sebelum session.json; `-o` = result (dict) / raw (teks)."""
    def act(proc, wid, cmd):
        out = Path(cmd[cmd.index("-o") + 1])
        if result is not None:
            FL.write_private_json(out, result)
        elif raw is not None:
            out.write_text(raw, encoding="utf-8")
        proc.exit(rc)
    return act


def _warm_behave(ref, *, kind="pass", cell_reason=None, cell_errors=None, rc=None):
    """Anak palsu: iterasi (`--use-warm` di argv) -> payload boot warm; selain itu dingin."""
    def behave(ver, engines):
        cmd = ref[0].cmds[-1]
        p = _child_payload(ver, engines, kind=kind if "--use-warm" in cmd else "pass",
                           tag=_tag(ver))
        code = 3 if kind == "fail" else 0
        if "--use-warm" in cmd:
            vres = p["versions"][ver]
            run = cmd[cmd.index("--run-id") + 1]
            vres.update(boot="warm", boot_id=f"keeperboot01#{run}", run_id=run)
            if cell_reason:
                e2e = mod.e2e_module()
                for e in engines:
                    cell = vres["cells"][e]
                    e2e._child_state(cell, cell_reason, cell_errors)
                    if cell_errors is None:
                        cell.pop("errors", None)
                    for k in ("findings", "inconclusive", "parallel_only", "scenario_set"):
                        cell[k] = None
                code = 1
        return p, (code if rc is None else rc)
    return behave


def _warm_child(**kw):
    ref = [None]
    fake = E2EChild(_warm_behave(ref, **kw))
    ref[0] = fake
    return fake


def _warm_argv(rep, m, cfg, cell=WARM_CELL, more=(), extra=()):
    return _e2e(rep, m, cfg, "--cells", cell, more=["--warm", *more], extra=extra)


def _iter_cmds(fake):
    return [c for c in fake.cmds if "--use-warm" in c]


def _cold_cmds(fake):
    return [c for c in fake.cmds if "--use-warm" not in c]


def _phase_tokens(rep, ver):
    return [(_tok(ln)[0], ln.split()[6] if len(ln.split()) > 6 else "") for ln in
            _log_lines(rep, ver)]


def _warm_cfg(tmp, **more):
    return _cfg(tmp, versions="8.1,9.1", browsers="chromium,firefox", **more)


def test_e2e_warm_start():
    """Baris Start + AC `boot: warm` / is_gate_grade false + argv keeper + dua Job ID."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper(_act_session(m), delay=0.15)
        fake = _warm_child()
        stop = StopRec()
        after = {}

        def inspect(warm_dir):
            after["session"] = any(warm_dir.glob("*/session.json"))
            ents = [json.loads(f.read_text()) for f in FL.JOB_REGISTRY.glob("*/*.json")]
            after["claims"] = [c for e in ents if e.get("pid") == FL.OWNER_PID
                               for c in (e.get("slot_claims") or [])]
        rc, err, out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, stop=stop,
                                 liveness=_live, after=inspect)
        ok &= check("Start: exit 0, satu keeper di-spawn, satu iterasi, tanpa anak dingin",
                    rc == 0 and len(keeper.cmds) == 1 and len(_iter_cmds(fake)) == 1
                    and _cold_cmds(fake) == [])
        kc = keeper.cmds[0] if keeper.cmds else []
        wid = keeper.wids[0] if keeper.wids else ""

        def val(flag):
            return kc[kc.index(flag) + 1] if flag in kc else None
        ok &= check("keeper: Job ID warm <module>-e2e-warm-<HHMM>-<hex>", bool(WARM_ID_RE.match(wid)))
        ok &= check("keeper argv: sys.executable ps-e2e-run.py <module> --versions 9.1 --keep-warm",
                    kc[:3] == [sys.executable, str(SCRIPTS / "ps-e2e-run.py"), m]
                    and val("--versions") == "9.1" and "--keep-warm" in kc)
        ok &= check("keeper argv: --slot-cost 1, --warm-ttl 60 (default), --warm-owner <session>",
                    val("--slot-cost") == "1" and val("--warm-ttl") == "60"
                    and val("--warm-owner") == SESSION)
        ok &= check("keeper argv: --progress-file <reports>/<warm-id>.progress.log, -o "
                    "<WARM_DIR>/<warm-id>.result.json, --config diteruskan",
                    val("--progress-file") == str(Path(rep) / f"{wid}.progress.log")
                    and val("-o").endswith(f"/psm-warm/{wid}.result.json")
                    and val("--config") == cfg)
        ok &= check("keeper argv: tanpa --engines/--scenarios/--progress-append",
                    not any(t.startswith(("--engines", "--scenarios", "--progress-append"))
                            for t in kc))
        st = keeper.starting_seen[0] if keeper.starting_seen else None
        ok &= check("`starting` ditulis sesudah Popen: owner, module realpath, versi, keeper_pid",
                    st == {"owner": SESSION, "module": os.path.realpath(m), "version": "9.1",
                           "keeper_pid": SAFE_PID})
        ic = _iter_cmds(fake)[0] if _iter_cmds(fake) else []
        claim = val("--run-id")
        irun = ic[ic.index("--run-id") + 1] if "--run-id" in ic else None
        ok &= check("iterasi: --use-warm <warm-id>, tanpa --slot-cost, RUN_ID baru != klaim",
                    ic[ic.index("--use-warm") + 1] == wid and "--slot-cost" not in ic
                    and irun and irun != claim and "--progress-append" in ic
                    and ic[ic.index("--engines") + 1] == "chromium")
        recs = _hist(rep, "9.1", "chromium")
        r = recs[0] if recs else {}
        ok &= check("rekaman: satu, boot warm, run_id = RUN_ID iterasi, kunci persis",
                    len(recs) == 1 and r.get("boot") == "warm" and r.get("run_id") == irun
                    and set(r) == RECORD_FIELDS and r.get("state") == "pass")
        ok &= check("AC: rekaman warm nyata -> is_gate_grade false",
                    r and not PL.is_gate_grade(r, PL.source_fingerprint(m, rep), _tag("9.1")))
        ok &= check("keeper_boot = {boot_id, boot_phases, wall_clock} dari session.json",
                    r.get("keeper_boot") == {"boot_id": claim,
                                             "boot_phases": _session_payload(m, "9.1")["boot_phases"],
                                             "wall_clock": 33.5})
        pd = r.get("phase_durations") or {}
        ok &= check("phase_durations: wait-slots & keeper-wait outcome ok",
                    pd.get("wait-slots", {}).get("outcome") == "ok"
                    and pd.get("keeper-wait", {}).get("outcome") == "ok"
                    and "browser:chromium" in pd and "wait-slots#2" not in pd)
        lines = _log_lines(rep, "9.1")
        kw_alive = [ln for ln in lines if " ALIVE keeper-wait " in ln]
        ok &= check("log versi: START/END keeper-wait; ALIVE menyebut <reports>/<warm-id>.progress.log",
                    any(" START keeper-wait " in ln for ln in lines)
                    and any(" END keeper-wait ok" in ln for ln in lines)
                    and bool(kw_alive) and all(f"{wid}.progress.log" in ln for ln in kw_alive))
        both = [ln for ln in err.splitlines() if wid in ln and "mymod-e2e-" in ln.replace(wid, "")]
        ok &= check("SATU baris log memuat Job ID run ini DAN warm Job ID (stderr)", len(both) >= 1)
        ok &= check("stdout = hanya baris output JSON", len(out.strip().splitlines()) == 1
                    and _line(out)["appended"] == [WARM_CELL])
        ok &= check("keeper tak dihentikan (pass); klaim keeper dilepas, direktori milik keeper tetap",
                    stop.calls == [] and after.get("session") is True
                    and after.get("claims") == [])
    # psm_e2e_warm_ttl dari config -> --warm-ttl
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp, psm_e2e_warm_ttl="15")
        keeper = FakeKeeper(_act_session(m))
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                                   liveness=_live)
        kc = keeper.cmds[0] if keeper.cmds else []
        ok &= check("psm_e2e_warm_ttl=15 di config -> keeper --warm-ttl 15",
                    rc == 0 and "--warm-ttl" in kc and kc[kc.index("--warm-ttl") + 1] == "15")
    # no-slots seperti sel dingin
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper(_act_session(m))
        rc, _err, _out = _run_full(
            _warm_argv(rep, m, cfg, more=["--slots", "1"], extra=["--startup-timeout", "0"]),
            _warm_child(), keeper=keeper, liveness=_live,
            usage=_usage(1, [{"job": "other", "host": "h", "cost": 1, "run": "r1"}]))
        recs = _hist(rep, "9.1", "chromium")
        ok &= check("cap penuh: keeper tak di-spawn, rekaman no-slots (seperti sel dingin), exit 1",
                    rc == 1 and keeper.cmds == [] and [x["reason"] for x in recs] == ["no-slots"])
    return ok



def test_e2e_isolated_warm():
    """Mode isolated + `--warm` (satu sel): keeper per versi tetap satu, iterasi satu engine;
    keeper-wait & DONE di log PER SEL; rekaman `boot: warm`, `browser_mode: isolated`, tak
    pernah gate-grade."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, versions="8.1,9.1", psm_e2e_browser_mode=None)
        keeper = FakeKeeper(_act_session(m), delay=0.15)
        fake = _warm_child()
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, stop=StopRec(),
                                   liveness=_live)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        toks = [_tok(ln)[0] for ln in _cell_log(rep, "9.1", "chromium")]
        ok &= check("isolated warm: satu keeper, satu iterasi, tanpa anak dingin",
                    rc == 0 and len(keeper.cmds) == 1 and len(_iter_cmds(fake)) == 1
                    and _cold_cmds(fake) == [])
        ok &= check("isolated warm: rekaman boot warm, browser_mode isolated, bukan gate-grade",
                    r.get("boot") == "warm" and r.get("browser_mode") == "isolated"
                    and not PL.is_gate_grade(r, PL.source_fingerprint(m, rep), r.get("image_tag")))
        ok &= check("isolated warm: log per sel memuat keeper-wait & DONE; log per versi tak ada",
                    "DONE" in toks and any("keeper-wait" in ln
                                           for ln in _cell_log(rep, "9.1", "chromium"))
                    and not (Path(rep) / "mymod-e2e-9.1.progress.log").exists())
    return ok

def _reuse_seed(m, wid="mymod-e2e-warm-1200-aaaa", **over):
    def seed(warm_dir):
        _trusted_dir(warm_dir)
        _write_keeper(wid, session=_session_payload(m, "9.1", **over))
    return seed


def test_e2e_warm_reuse():
    """Baris Reuse: keeper hidup ber-session.json -> tanpa admisi/keeper-wait, keeper_boot null."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        wid = "mymod-e2e-warm-1200-aaaa"
        counts = []

        def usage():
            counts.append(1)
            return (0, [], None)
        fake = _warm_child()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, usage=usage, liveness=_live,
                                  warm_seed=_reuse_seed(m, wid))
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("Reuse: exit 0, tanpa keeper Popen (default gagal keras), tanpa hitungan slot",
                    rc == 0 and counts == [])
        ic = _iter_cmds(fake)
        ok &= check("Reuse: satu iterasi --use-warm <warm-id> yang ada",
                    len(fake.cmds) == 1 and len(ic) == 1 and ic[0][ic[0].index("--use-warm") + 1] == wid)
        pd = r.get("phase_durations") or {}
        ok &= check("Reuse: wait-slots ok, tanpa keeper-wait; keeper_boot null; boot warm",
                    pd.get("wait-slots", {}).get("outcome") == "ok" and "keeper-wait" not in pd
                    and r.get("keeper_boot") is None and r.get("boot") == "warm")
        toks = _phase_tokens(rep, "9.1")
        ok &= check("Reuse: log versi tanpa keeper-wait / bring-up / wait-healthy (sisi runner)",
                    not any(ph in ("keeper-wait", "bring-up", "wait-healthy") for _t, ph in toks))
        ok &= check("Reuse: satu baris log dgn kedua Job ID", any(wid in ln and "mymod-e2e-" in
                                                                  ln.replace(wid, "") for ln in
                                                                  err.splitlines()))
    return ok


def test_e2e_warm_lease_touch():
    """Lease: diambil non-blocking selama iterasi, mtime di-utime (jam idle keeper)."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        wid = "mymod-e2e-warm-1200-aaaa"
        seen = {}

        def hook(ver):
            lease = FL.WARM_DIR / wid / "lease"
            fd = os.open(lease, os.O_RDWR)
            try:
                try:
                    _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                    seen["busy"] = False
                except BlockingIOError:
                    seen["busy"] = True
            finally:
                os.close(fd)
            seen["mtime"] = os.stat(lease).st_mtime

        def seed(warm_dir):
            _reuse_seed(m, wid)(warm_dir)
            os.utime(warm_dir / wid / "lease", (1000, 1000))
        ref = [None]
        fake = E2EChild(_warm_behave(ref), hook=hook)
        ref[0] = fake
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live, warm_seed=seed)
        ok &= check("lease dipegang selama anak iterasi jalan (flock lain = sibuk)",
                    rc == 0 and seen.get("busy") is True)
        ok &= check("lease di-utime sesudah flock (mtime bukan lagi 1000)",
                    seen.get("mtime", 1000) > 1000)
    return ok


def test_e2e_warm_keeper_start():
    """Baris Keeper start fails + Spawn gagal + keeper exit 2."""
    ok = True
    res = {"errors": ["wait-healthy: timeout"], "boot_phases": {"pull": {"seconds": 2.0,
                                                                          "outcome": "ok"}}}
    # "-o hilang" (rc 1 tanpa berkas -o) kini = keeper-gone (fallback dingin), bukan keeper-start:
    # keeper menulis -o SETIAP keluar sebelum session.json, jadi -o yang tak ada berarti ia sudah
    # melewati session.json — diuji di test_e2e_warm_review_patches.
    for label, act, exp_err, exp_bp in (
            ("-o sah", _act_exit(1, result=res), res["errors"], res["boot_phases"]),
            ("-o salah bentuk", _act_exit(1, raw='{"errors": "x"}'),
             ["keeper exited rc=1 without result"], None)):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            keeper = FakeKeeper(act, delay=0.05)
            fake = _warm_child()
            stop = StopRec()
            left = {}
            rc, err, out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, stop=stop,
                                     liveness=_live,
                                     after=lambda wd: left.setdefault("x", sorted(
                                         x.name for x in wd.iterdir())))
            recs = _hist(rep, "9.1", "chromium")
            r = recs[0] if recs else {}
            claim = keeper.cmds[0][keeper.cmds[0].index("--run-id") + 1] if keeper.cmds else None
            ok &= check(f"keeper-start ({label}): exit 1, tanpa anak, satu rekaman inconclusive",
                        rc == 1 and fake.cmds == [] and len(recs) == 1
                        and (r.get("state"), r.get("reason")) == ("inconclusive", "keeper-start"))
            ok &= check(f"keeper-start ({label}): errors/boot_phases dari -o",
                        r.get("errors") == exp_err and r.get("boot_phases") == exp_bp)
            pd = r.get("phase_durations") or {}
            ok &= check(f"keeper-start ({label}): boot warm, boot_id = run_id = klaim keeper; "
                        "wait-slots + keeper-wait(keeper-start); sesi ini",
                        r.get("boot") == "warm" and r.get("boot_id") == claim
                        and r.get("run_id") == claim and r.get("session") == SESSION
                        and set(pd) == {"wait-slots", "keeper-wait"}
                        and pd["keeper-wait"]["outcome"] == "keeper-start"
                        and r.get("keeper_boot") is None)
            ok &= check(f"keeper-start ({label}): -o & direktori warm dihapus, keeper tak "
                        "dihentikan", stop.calls == [] and left.get("x") == [])
    # Popen OSError -> keeper-start `keeper spawn failed`, tanpa keeper-wait
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper(exc=OSError("no such interpreter"))
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                                   liveness=_live)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("spawn gagal: keeper-start, errors [keeper spawn failed: ...], boot_phases "
                    "null, tanpa keeper-wait, exit 1",
                    rc == 1 and r.get("reason") == "keeper-start"
                    and r.get("errors") == ["keeper spawn failed: no such interpreter"]
                    and r.get("boot_phases") is None
                    and set(r.get("phase_durations") or {}) == {"wait-slots"})
    # keeper exit 2 -> tanpa rekaman, keeper-wait input-error, log stderr keeper, exit 2
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper(_act_exit(2), delay=0.05)
        rc, err, out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                                 liveness=_live)
        wid = keeper.wids[0] if keeper.wids else "x"
        ok &= check("keeper exit 2: exit 2, tanpa rekaman, log menyebut <warm-id>.stderr.log",
                    rc == 2 and _hist(rep, "9.1", "chromium") == []
                    and f"{wid}.stderr.log" in err)
        ok &= check("keeper exit 2: keeper-wait END input-error",
                    any(" END keeper-wait input-error" in ln for ln in _log_lines(rep, "9.1")))
    return ok


def test_e2e_warm_plan_ac():
    """AC plan: cold full fail -> e2e_warm true; keeper stub keluar sebelum session.json ->
    rekaman keeper-start (sesi ini, boot warm) -> plan berikut e2e_warm false."""
    ok = True

    def plan(m, rep, cfg):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = PL.main([m, "--session", SESSION, "--reports-dir", rep, "--config", cfg])
        return json.loads(buf.getvalue()) if rc == 0 else {}
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp, versions="9.1", browsers="chromium")
        rc, _e, _o = _run_full(_e2e(rep, m, cfg, "--cells", WARM_CELL),
                               E2EChild(lambda v, e: (_child_payload(v, e, kind="fail",
                                                                     tag=_tag(v)), 3)))
        d0 = plan(m, rep, cfg)
        ok &= check("kontrol: satu rekaman cold full fail -> focus, e2e_warm true",
                    rc == 3 and d0.get("e2e_step") == "focus" and d0.get("e2e_warm") is True)
        keeper = FakeKeeper(_act_exit(1, result={"errors": ["bring-up: boom"],
                                                 "boot_phases": None}))
        rc, _e, _o = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                               liveness=_live)
        recs = _hist(rep, "9.1", "chromium")
        last = recs[-1] if recs else {}
        ok &= check("rekaman ter-append: keeper-start, sesi ini, boot warm",
                    rc == 1 and len(recs) == 2 and last.get("reason") == "keeper-start"
                    and last.get("session") == SESSION and last.get("boot") == "warm")
        d1 = plan(m, rep, cfg)
        ok &= check("plan berikut (sesi sama): e2e_warm false", d1.get("e2e_warm") is False)
    return ok


def test_e2e_warm_keeper_stopped_by_other():
    """Baris Keeper stopped by another: rc 143/-15 sebelum session.json -> tanpa keeper-start,
    -o & direktori dihapus, log keeper-stopped, fallback dingin (wait-slots#2)."""
    ok = True
    for code in (143, -15):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            keeper = FakeKeeper(_act_exit(code, result={"errors": [], "boot_phases": None}),
                                delay=0.05)
            fake = _warm_child()
            stop = StopRec()
            cleanups = []

            def cleanup():
                cleanups.append(1)
                return _no_cleanup()
            left = {}
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, stop=stop,
                                      liveness=_live, cleanup=cleanup,
                                      after=lambda wd: left.setdefault("x", sorted(
                                          x.name for x in wd.iterdir())))
            recs = _hist(rep, "9.1", "chromium")
            r = recs[0] if recs else {}
            wid = keeper.wids[0] if keeper.wids else "x"
            claim = keeper.cmds[0][keeper.cmds[0].index("--run-id") + 1] if keeper.cmds else None
            cc = _cold_cmds(fake)
            ok &= check(f"rc {code}: tanpa keeper-start; satu rekaman dingin dari fallback; exit 0",
                        rc == 0 and len(recs) == 1 and r.get("boot") == "cold"
                        and r.get("reason") is None and "keeper-stopped" in err)
            ok &= check(f"rc {code}: anak dingin --slot-cost 1, RUN_ID baru (bukan klaim keeper), "
                        "tanpa --use-warm",
                        len(cc) == 1 and _iter_cmds(fake) == [] and "--slot-cost" in cc[0]
                        and cc[0][cc[0].index("--run-id") + 1] not in (claim, None)
                        and r.get("run_id") == cc[0][cc[0].index("--run-id") + 1])
            pd = r.get("phase_durations") or {}
            ok &= check(f"rc {code}: phase_durations wait-slots, keeper-wait(keeper-stopped), "
                        "wait-slots#2",
                        set(pd) >= {"wait-slots", "keeper-wait", "wait-slots#2"}
                        and pd["keeper-wait"]["outcome"] == "keeper-stopped"
                        and pd["wait-slots#2"]["outcome"] == "ok")
            ok &= check(f"rc {code}: -o & direktori warm dihapus; keeper tak dihentikan run ini; "
                        "cleanup-orphans jalan lagi sebelum hitungan wait-slots#2",
                        left.get("x") == [] and stop.calls == [] and len(cleanups) == 2)
            toks = _phase_tokens(rep, "9.1")
            ok &= check(f"rc {code}: log versi tak dikosongkan lagi (wait-slots, keeper-wait, "
                        "wait-slots#2 berurutan)",
                        [ph for t, ph in toks if t == "START" and ph.startswith(("wait-slots",
                                                                                 "keeper-wait"))]
                        == ["wait-slots", "keeper-wait", "wait-slots#2"])
    return ok


def test_e2e_warm_starting_found():
    """Baris Starting keeper found: keeper-wait tanpa keeper kedua; keluar tanpa session.json ->
    fallback keeper-gone (tanpa keeper-start)."""
    ok = True
    wid = "mymod-e2e-warm-1200-bbbb"
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        starting = {"owner": SESSION, "module": os.path.realpath(m), "version": "9.1",
                    "keeper_pid": SAFE_PID + 1}

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(wid, starting=starting, lease=False)

            def later():
                time.sleep(0.2)
                _write_keeper(wid, session=_session_payload(m, "9.1"))
            _threading.Thread(target=later, daemon=True).start()
        fake = _warm_child()
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live,
                                   warm_seed=seed)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        pd = r.get("phase_durations") or {}
        ok &= check("starting ditemukan: tak ada keeper kedua (Popen gagal keras), keeper-wait ok "
                    "lalu iterasi di keeper itu",
                    rc == 0 and len(_iter_cmds(fake)) == 1
                    and pd.get("keeper-wait", {}).get("outcome") == "ok"
                    and r.get("keeper_boot") is None and r.get("boot") == "warm")
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        starting = {"owner": SESSION, "module": os.path.realpath(m), "version": "9.1",
                    "keeper_pid": SAFE_PID + 1}
        t0 = [None]

        def liveness(fl, w, info):
            if t0[0] is None:
                t0[0] = time.monotonic()
            return "live" if time.monotonic() - t0[0] < 0.2 else "dead"

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(wid, starting=starting, lease=False)
        fake = _warm_child()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=liveness,
                                  warm_seed=seed)
        recs = _hist(rep, "9.1", "chromium")
        r = recs[0] if recs else {}
        pd = r.get("phase_durations") or {}
        ok &= check("starting keeper keluar tanpa session.json: fallback dingin, log keeper-gone, "
                    "tanpa keeper-start",
                    rc == 0 and len(recs) == 1 and r.get("boot") == "cold"
                    and "keeper-gone" in err
                    and pd.get("keeper-wait", {}).get("outcome") == "keeper-gone"
                    and "wait-slots#2" in pd)
    return ok


def test_e2e_warm_untrusted_dir():
    """Baris Untrusted warm dir: symlink, mode longgar, uid lain -> sel dingin biasa di
    wait-slots pertama; tanpa keeper Popen, tanpa docker exec, tanpa keeper-start."""
    ok = True
    real_geteuid = os.geteuid
    for label in ("symlink", "mode 0755", "uid lain"):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            health_calls = []

            def seed(warm_dir, label=label):
                if label == "symlink":
                    target = Path(tmp) / "elsewhere"
                    os.mkdir(target, 0o700)
                    os.symlink(target, warm_dir)
                elif label == "mode 0755":
                    os.mkdir(warm_dir, 0o700)
                    os.chmod(warm_dir, 0o755)
                else:
                    os.mkdir(warm_dir, 0o700)
                    os.geteuid = lambda: real_geteuid() + 1

            def health(c):
                health_calls.append(c)
                return "healthy"
            fake = _warm_child()
            try:
                rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, warm_seed=seed,
                                          health=health)
            finally:
                os.geteuid = real_geteuid
            recs = _hist(rep, "9.1", "chromium")
            r = recs[0] if recs else {}
            ok &= check(f"untrusted ({label}): sel dingin, tanpa keeper Popen/attach/health, log "
                        "warm-dir-untrusted",
                        rc == 0 and len(recs) == 1 and r.get("boot") == "cold"
                        and _iter_cmds(fake) == [] and len(_cold_cmds(fake)) == 1
                        and health_calls == [] and "warm-dir-untrusted" in err)
            ok &= check(f"untrusted ({label}): satu wait-slots, tanpa keeper-wait/wait-slots#2",
                        set(r.get("phase_durations") or {}) == {"wait-slots", "browser:chromium"})
    return ok


def test_e2e_warm_lease_held_and_gone():
    """Baris Lease held, Keeper gone (lease ENOENT / session.json hilang sesudah flock), Keeper dead."""
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    # lease sibuk
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        held = {}

        def seed(warm_dir):
            _reuse_seed(m, wid)(warm_dir)
            fd = os.open(warm_dir / wid / "lease", os.O_RDWR)
            _fcntl.flock(fd, _fcntl.LOCK_EX)
            held["fd"] = fd
        stop = StopRec()
        fake = _warm_child()
        try:
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live,
                                      warm_seed=seed, stop=stop)
        finally:
            if "fd" in held:
                os.close(held["fd"])
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("lease sibuk: fallback dingin, alasan dilog, keeper tak dihentikan",
                    rc == 0 and r.get("boot") == "cold" and "lease-held" in err
                    and stop.calls == [] and _iter_cmds(fake) == [])
    # lease ENOENT
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(wid, session=_session_payload(m, "9.1"), lease=False)
        stop = StopRec()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=_live,
                                  warm_seed=seed, stop=stop)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("lease ENOENT: keeper-gone, fallback dingin, keeper tak dihentikan",
                    rc == 0 and r.get("boot") == "cold" and "keeper-gone" in err
                    and stop.calls == [])
    # session.json hilang sesudah lookup (liveness lookup menghapusnya)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        calls = []

        def liveness(fl, w, info):
            calls.append(w)
            if len(calls) == 1:
                (fl.WARM_DIR / w / "session.json").unlink()
            return "live"
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=liveness,
                                  warm_seed=_reuse_seed(m, wid))
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("session.json tak ada sesudah flock: keeper-gone, fallback dingin",
                    rc == 0 and r.get("boot") == "cold" and "keeper-gone" in err)
    # keeper dead: hidup di lookup, mati di pre-iteration check
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        calls = []

        def liveness(fl, w, info):
            calls.append(w)
            return "live" if len(calls) == 1 else "dead"
        stop = StopRec()
        left = {}
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=liveness,
                                  warm_seed=_reuse_seed(m, wid), stop=stop,
                                  after=lambda wd: left.setdefault("x", (wd / wid).exists()))
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("keeper dead: direktori sesi dihapus, tanpa --stop-job, fallback dingin, "
                    "log keeper-dead",
                    rc == 0 and r.get("boot") == "cold" and "keeper-dead" in err
                    and stop.calls == [] and left.get("x") is False)
    return ok


def test_e2e_warm_mismatch():
    """Baris Mismatch: tiap nilai yang dibandingkan / kunci hilang / salah tipe / tak healthy ->
    fl.stop_job(warm-id), fallback dingin, alasan dilog."""
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    cases = [
        ("tag", {"image_tag": "9.1.0-other"}, None),
        ("requested orchestrator", {"requested": "ORCH"}, None),
        ("requested PS_DOMAIN", {"requested": "DOMAIN"}, None),
        ("DB image", {"requested": "DB"}, None),
        ("admin path", {"requested": "ADMIN"}, None),
        ("module inode", {"module_inode": [1, 2]}, None),
        ("kunci hilang (requested)", {"requested": None}, None),
        ("salah tipe (module_inode str)", {"module_inode": "1,2"}, None),
        ("container tak healthy", {}, "unhealthy"),
    ]
    for label, over, health in cases:
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            sess = _session_payload(m, "9.1")
            req = dict(sess["requested"])
            if over.get("requested") == "ORCH":
                req["orchestrator"] = "manual" if req["orchestrator"] != "manual" else "compose"
                over = {"requested": req}
            elif over.get("requested") == "DOMAIN":
                req["ps_domain"] = "other:9999"
                over = {"requested": req}
            elif over.get("requested") == "DB":
                req["db_image"] = "mysql:5.7"
                over = {"requested": req}
            elif over.get("requested") == "ADMIN":
                req["admin_path"] = "admin-other"
                over = {"requested": req}
            sess.update(over)
            if "requested" in over and over["requested"] is None:
                del sess["requested"]

            def seed(warm_dir, sess=sess):
                _trusted_dir(warm_dir)
                _write_keeper(wid, session=sess)
            stop = StopRec()
            fake = _warm_child()
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live,
                                      warm_seed=seed, stop=stop,
                                      health=(lambda c, h=health: h) if health else None)
            r = (_hist(rep, "9.1", "chromium") or [{}])[0]
            ok &= check(f"mismatch ({label}): --stop-job warm-id, fallback dingin, alasan dilog",
                        rc == 0 and stop.calls == [wid] and r.get("boot") == "cold"
                        and _iter_cmds(fake) == [] and "mismatch:" in err)
    # module / versi berbeda (session.json ditulis ulang sesudah lookup)
    for label, key, val in (("module", "module", "/elsewhere/mymod"), ("versi", "version", "8.1")):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            calls = []

            def liveness(fl, w, info, key=key, val=val, m=m):
                calls.append(w)
                if len(calls) == 1:
                    FL.write_private_json(fl.WARM_DIR / w / "session.json",
                                          _session_payload(m, "9.1", **{key: val}))
                return "live"
            stop = StopRec()
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=liveness,
                                      warm_seed=_reuse_seed(m, wid), stop=stop)
            ok &= check(f"mismatch ({label}): --stop-job, fallback dingin",
                        rc == 0 and stop.calls == [wid] and "mismatch:" in err)
    return ok


def test_e2e_warm_reset_fails():
    """Baris Reset fails: sel warm-reset (errors sub-fase), keeper dihentikan, exit 1; seed
    failed-only tetap dari rekaman full sebelumnya."""
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        _rec_full(rep, "9.1", "chromium", findings=["checkout"], inconclusive=["bo-x"])
        lease_busy = {}

        def hook(job_id):
            fd = os.open(FL.WARM_DIR / wid / "lease", os.O_RDWR)
            try:
                _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                lease_busy["v"] = False
            except BlockingIOError:
                lease_busy["v"] = True
            finally:
                os.close(fd)
        stop = StopRec(hook)
        fake = _warm_child(cell_reason="warm-reset", cell_errors=["reset-opcache: no php-fpm"])
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg, more=["--scenarios-from-failed"]),
                                   fake, liveness=_live, warm_seed=_reuse_seed(m, wid), stop=stop)
        recs = _hist(rep, "9.1", "chromium")
        r = recs[-1] if recs else {}
        ok &= check("warm-reset: inconclusive dipertahankan, errors = level-versi + sub-fase sel",
                    rc == 1 and (r.get("state"), r.get("reason")) == ("inconclusive", "warm-reset")
                    and r.get("errors") == ["reset-opcache: no php-fpm"])
        ok &= check("warm-reset: findings/inconclusive/parallel_only/scenario_set null",
                    all(r.get(k) is None for k in ("findings", "inconclusive", "parallel_only",
                                                   "scenario_set")))
        ok &= check("warm-reset: keeper dihentikan SEBELUM lease dilepas",
                    stop.calls == [wid] and lease_busy.get("v") is True)
        ic = _iter_cmds(fake)
        ok &= check("--scenarios-from-failed + --warm: iterasi membawa --scenarios=<seed>",
                    len(ic) == 1 and _flag_eq(ic[0], "--scenarios") == "bo-x,checkout")
        # Run failed-only berikutnya: seed tetap dari rekaman full sebelumnya.
        fake2 = _warm_child()
        rc2, _err, _out = _run_full(_warm_argv(rep, m, cfg, more=["--scenarios-from-failed"]),
                                    fake2, liveness=_live, warm_seed=_reuse_seed(m, wid))
        ic2 = _iter_cmds(fake2)
        ok &= check("seed failed-only bertahan melewati rekaman warm-reset",
                    rc2 == 0 and len(ic2) == 1 and _flag_eq(ic2[0], "--scenarios") == "bo-x,checkout")
    return ok


def test_e2e_warm_iteration_outcomes():
    """Baris Iteration lost (crash / rc 143 / rc None) & Keeper stopped mid-iteration."""
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    for label, behave, exp_reason, exp_rc in (
            ("output rusak", lambda v, e: ("{not json", 1), "crash", 1),
            ("rc None (runner meledak)", lambda v, e: (None, RuntimeError("boom")), "crash", 1),
            ("rc 143", lambda v, e: (None, 143), "stopped", 1)):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            stop = StopRec()
            fake = E2EChild(behave)
            rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live,
                                       warm_seed=_reuse_seed(m, wid), stop=stop)
            recs = _hist(rep, "9.1", "chromium")
            ok &= check(f"iteration lost ({label}): crash / stopped, keeper dihentikan",
                        rc == exp_rc and stop.calls == [wid]
                        and [x["reason"] for x in recs] == ([exp_reason] if exp_reason else []))
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        stop = StopRec()
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(cell_reason="stopped"),
                                   liveness=_live, warm_seed=_reuse_seed(m, wid), stop=stop)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("keeper stopped mid-iteration: sel inconclusive stopped (findings null), exit 1, "
                    "runner tak menghentikan keeper",
                    rc == 1 and (r.get("state"), r.get("reason")) == ("inconclusive", "stopped")
                    and r.get("findings") is None and stop.calls == [])
    return ok


def test_e2e_warm_other_owner():
    """Baris Other owner: keeper hidup sesi lain diabaikan; owner ini memulai keeper-nya sendiri."""
    ok = True
    other = "mymod-e2e-warm-1200-cccc"
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(other, session=_session_payload(m, "9.1", owner="zzzzzzzzzzzzzzzz"))
        keeper = FakeKeeper(_act_session(m))
        stop = StopRec()
        fake = _warm_child()
        left = {}
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, liveness=_live,
                                   warm_seed=seed, stop=stop,
                                   after=lambda wd: left.setdefault(
                                       "x", (wd / other / "session.json").exists()))
        ic = _iter_cmds(fake)
        ok &= check("other owner: keeper sendiri di-spawn, iterasi di keeper itu, keeper asing "
                    "tak disentuh (tak di-attach/dihentikan/dihapus)",
                    rc == 0 and len(keeper.cmds) == 1 and len(ic) == 1
                    and ic[0][ic[0].index("--use-warm") + 1] == keeper.wids[0]
                    and stop.calls == [] and left.get("x") is True)
    return ok


def test_e2e_warm_teardown():
    """Teardown: run tanpa --warm menghentikan keeper owner ini (semua versi, hidup / masih
    starting) SEBELUM hitungan slot pertama; run --warm yang versi lain; Lapis 2/5 tak pernah."""
    ok = True
    k91, k81, kfor, kdead = ("mymod-e2e-warm-1200-a091", "mymod-e2e-warm-1200-a081",
                             "mymod-e2e-warm-1200-f091", "mymod-e2e-warm-1200-dead")
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        events = []

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(k91, session=_session_payload(m, "9.1"))
            _write_keeper(k81, session=_session_payload(m, "8.1"))
            _write_keeper(kfor, session=_session_payload(m, "9.1", owner="zzzzzzzzzzzzzzzz"))
            _write_keeper(kdead, session=_session_payload(m, "8.1"))

        def liveness(fl, w, info):
            return "dead" if w == kdead else "live"

        def usage():
            events.append("count")
            return (0, [], None)

        def stop_hook(job_id):
            events.append(f"stop:{job_id}")
            time.sleep(0.08)  # denyut ALIVE wait-slots selama keeper dihentikan
        left = {}
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium,8.1:chromium"),
                                   E2EChild(), liveness=liveness, warm_seed=seed,
                                   stop=StopRec(stop_hook), usage=usage,
                                   after=lambda wd: left.setdefault(
                                       "x", sorted(x.name for x in wd.iterdir())))
        stops = [e for e in events if e.startswith("stop:")]
        ok &= check("non-warm: keeper owner ini (9.1 & 8.1) dihentikan, asing & mati tidak",
                    rc == 0 and sorted(stops) == sorted([f"stop:{k91}", f"stop:{k81}"]))
        ok &= check("non-warm: semua stop SEBELUM hitungan slot pertama",
                    events and events.index("count") > max(events.index(s) for s in stops))
        ok &= check("non-warm: keeper mati -> direktorinya dihapus tanpa stop; asing tetap",
                    kdead not in left.get("x", [kdead]) and kfor in left.get("x", []))
        alive = [ln for ln in _log_lines(rep, "9.1") if " ALIVE wait-slots " in ln]
        ok &= check("non-warm: ALIVE wait-slots menyebut `stopping keepers`",
                    any("stopping keepers" in ln for ln in alive))
    # run --warm 9.1: keeper 8.1 owner ini dihentikan, keeper 9.1 dipakai
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(k91, session=_session_payload(m, "9.1"))
            _write_keeper(k81, session=_session_payload(m, "8.1"))
        stop = StopRec()
        fake = _warm_child()
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live, warm_seed=seed,
                                   stop=stop)
        ic = _iter_cmds(fake)
        ok &= check("--warm 9.1: keeper 8.1 dihentikan, keeper 9.1 di-attach",
                    rc == 0 and stop.calls == [k81] and len(ic) == 1
                    and ic[0][ic[0].index("--use-warm") + 1] == k91)
    # keeper hidup HANYA lewat `starting` (helper liveness ASLI, proses nyata ber-cmdline keeper)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        kst = "mymod-e2e-warm-1200-5a5a"
        dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                                  "--keep-warm", kst])
        try:
            def seed(warm_dir):
                _trusted_dir(warm_dir)
                _write_keeper(kst, starting={"owner": SESSION, "module": os.path.realpath(m),
                                             "version": "8.1", "keeper_pid": dummy.pid})
            stop = StopRec()
            t0 = time.monotonic()
            rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), E2EChild(),
                                       warm_seed=seed, stop=stop)
            try:
                dummy.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            ok &= check("keeper `starting` saja (liveness asli): SIGTERM keeper_pid lalu --stop-job",
                        rc == 0 and dummy.returncode == -_signal.SIGTERM and stop.calls == [kst]
                        and time.monotonic() - t0 < 10)
        finally:
            if dummy.poll() is None:
                dummy.kill()
                dummy.wait()
    # Lapis 2 tak pernah menghentikan keeper
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(k91, session=_session_payload(m, "9.1"))
        stop = StopRec()
        rc, _err = None, None
        rc, _err, _out = _run_full(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                                    "--reports-dir", rep], FakeChildren(), liveness=_live,
                                   warm_seed=seed, stop=stop)
        ok &= check("Lapis 2 (flashlight): keeper tak pernah dihentikan", stop.calls == [])
    return ok


def _with_sigterm(fn):
    """Jalankan fn dgn penangkap SIGTERM = fl._on_sigterm (JobStopped di thread utama), lalu pulihkan."""
    prev = _signal.getsignal(_signal.SIGTERM)
    _signal.signal(_signal.SIGTERM, FL._on_sigterm)
    try:
        return fn()
    finally:
        _signal.signal(_signal.SIGTERM, prev)


def _sigterm_after(delay):
    t = _threading.Timer(delay, lambda: os.kill(os.getpid(), _signal.SIGTERM))
    t.daemon = True
    t.start()
    return t


def test_e2e_warm_stopped_in_keeper_wait():
    """Baris Stopped in keeper-wait: rekaman `stopped` DULU, lalu keeper stop; exit 143."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def act(proc, wid, cmd):  # keeper terdaftar (registry), tak pernah menulis session.json
            _seed_entry(FL.JOB_REGISTRY, wid, SAFE_PID, [], run="feedfeedfeed")
        keeper = FakeKeeper(act)
        at_stop = {}
        stop = StopRec(lambda j: at_stop.setdefault("n", len(_hist(rep, "9.1", "chromium"))))
        fake = _warm_child()

        left = {}

        def run():
            _sigterm_after(0.4)
            return _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, stop=stop,
                             liveness=_live, after=lambda wd: left.setdefault(
                                 "x", sorted(x.name for x in wd.iterdir())))
        rc, _err, out = _with_sigterm(run)
        recs = _hist(rep, "9.1", "chromium")
        r = recs[0] if recs else {}
        wid = keeper.wids[0] if keeper.wids else "x"
        claim = keeper.cmds[0][keeper.cmds[0].index("--run-id") + 1] if keeper.cmds else None
        ok &= check("stop di keeper-wait: exit 143, tanpa baris output, tanpa iterasi",
                    rc == 143 and out.strip() == "" and fake.cmds == [])
        ok &= check("rekaman stopped: inconclusive, errors [], boot_phases & keeper_boot null, "
                    "boot warm",
                    len(recs) == 1 and (r.get("state"), r.get("reason")) == ("inconclusive",
                                                                             "stopped")
                    and r.get("errors") == [] and r.get("boot_phases") is None
                    and r.get("keeper_boot") is None and r.get("boot") == "warm")
        ok &= check("rekaman stopped (run penelur): run_id = klaim, boot_id = `run` entri registry "
                    "keeper", r.get("run_id") == claim and r.get("boot_id") == "feedfeedfeed")
        pd = r.get("phase_durations") or {}
        ok &= check("rekaman stopped: keeper-wait ditutup `stopped`",
                    set(pd) == {"wait-slots", "keeper-wait"}
                    and pd["keeper-wait"]["outcome"] == "stopped")
        ok &= check("urutan: rekaman di-append SEBELUM keeper stop; keeper disinyal via Popen lalu "
                    "--stop-job; direktori warm dihapus",
                    at_stop.get("n") == 1 and stop.calls == [wid]
                    and keeper.procs and keeper.procs[0].terminated
                    and left.get("x") == [])
        ok &= check("log versi: DONE rc=stopped", [_tok(ln) for ln in _log_lines(rep, "9.1")][-1]
                    == ("DONE", "rc=stopped"))
    # run yang TIDAK menelurkan keeper (starting ditemukan): run_id = RUN_ID ps-run-layer
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        wid = "mymod-e2e-warm-1200-5b5b"
        dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            def seed(warm_dir):
                _trusted_dir(warm_dir)
                _write_keeper(wid, starting={"owner": SESSION, "module": os.path.realpath(m),
                                             "version": "9.1", "keeper_pid": dummy.pid})

            def liveness(fl, w, info):
                return "live" if dummy.poll() is None else "dead"
            stop = StopRec()

            def run():
                _sigterm_after(0.4)
                return _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=liveness,
                                 warm_seed=seed, stop=stop)
            rc, _err, _out = _with_sigterm(run)
            r = (_hist(rep, "9.1", "chromium") or [{}])[0]
            ok &= check("stop di keeper-wait (bukan penelur): rekaman stopped, run_id = RUN_ID "
                        "ps-run-layer, boot_id null; keeper_pid di-SIGTERM lalu --stop-job",
                        rc == 143 and r.get("reason") == "stopped" and r.get("run_id") == FL.RUN_ID
                        and r.get("boot_id") is None and stop.calls == [wid]
                        and dummy.wait(timeout=5) == -_signal.SIGTERM)
        finally:
            if dummy.poll() is None:
                dummy.kill()
                dummy.wait()
    return ok


def test_e2e_warm_run_stopping_skips_keeper_stop():
    """Keeper stop dilewati bila run ini sendiri sedang dihentikan (Mismatch, Reset fails,
    Iteration lost): exit 143, tanpa --stop-job."""
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    # Mismatch saat run dihentikan
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def health(c):
            os.kill(os.getpid(), _signal.SIGTERM)
            time.sleep(0.3)
            return "unhealthy"
        stop = StopRec()
        fake = _warm_child()
        rc, _err, _out = _with_sigterm(lambda: _run_full(
            _warm_argv(rep, m, cfg), fake, liveness=_live, warm_seed=_reuse_seed(m, wid),
            stop=stop, health=health))
        ok &= check("mismatch saat run dihentikan: exit 143, tanpa --stop-job, tanpa fallback; "
                    "sel diadmisi = stopped",
                    rc == 143 and stop.calls == [] and fake.cmds == []
                    and [x["reason"] for x in _hist(rep, "9.1", "chromium")] == ["stopped"])
        ok &= check("mismatch saat run dihentikan: log versi DONE rc=stopped",
                    [_tok(ln) for ln in _log_lines(rep, "9.1")][-1] == ("DONE", "rc=stopped"))
    # warm-reset saat run dihentikan
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def hook(ver):
            os.kill(os.getpid(), _signal.SIGTERM)
            time.sleep(0.3)
        ref = [None]
        fake = E2EChild(_warm_behave(ref, cell_reason="warm-reset", cell_errors=["reset-db: x"]),
                        hook=hook)
        ref[0] = fake
        stop = StopRec()
        rc, _err, _out = _with_sigterm(lambda: _run_full(
            _warm_argv(rep, m, cfg), fake, liveness=_live, warm_seed=_reuse_seed(m, wid),
            stop=stop))
        ok &= check("warm-reset saat run dihentikan: exit 143, keeper tak dihentikan; hasil anak "
                    "yang sudah keluar tetap dicatat (warm-reset), bukan stopped",
                    rc == 143 and stop.calls == []
                    and [x["reason"] for x in _hist(rep, "9.1", "chromium")] == ["warm-reset"])
    # rc 143 iterasi + stop run (sinyal satu loop): tunggu Event, lewati keeper stop
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def behave(v, e):
            # SIGTERM run ini tiba SESUDAH rc 143 anak (satu loop --stop-job): task menunggu
            # Event <= WARM_STOP_SETTLE sebelum menganggapnya Iteration lost.
            _sigterm_after(0.2)
            return None, 143
        stop = StopRec()
        rc, _err, _out = _with_sigterm(lambda: _run_full(
            _warm_argv(rep, m, cfg), E2EChild(behave), liveness=_live,
            warm_seed=_reuse_seed(m, wid), stop=stop))
        ok &= check("iterasi rc 143 + run dihentikan: exit 143, keeper tak dihentikan, sel = "
                    "satu rekaman stopped",
                    rc == 143 and stop.calls == []
                    and [x["reason"] for x in _hist(rep, "9.1", "chromium")] == ["stopped"])
    return ok


def test_e2e_warm_executor_errors():
    """Galat executor: lease symlink (lease-error) & exception di keeper-wait (warm-error) ->
    fallback dingin, tanpa keeper stop, tanpa rekaman warm."""
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            _write_keeper(wid, session=_session_payload(m, "9.1"), lease=False)
            os.symlink(Path(tmp) / "x-lease", warm_dir / wid / "lease")
            (Path(tmp) / "x-lease").write_text("")
        stop = StopRec()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=_live,
                                  warm_seed=seed, stop=stop)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("lease symlink (O_NOFOLLOW): lease-error dilog, fallback dingin, tanpa stop",
                    rc == 0 and r.get("boot") == "cold" and "lease-error:" in err
                    and stop.calls == [])
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        class BadProc(FakeProc):
            def poll(self):
                raise RuntimeError("poll meledak")

        class BadKeeper(FakeKeeper):
            def __call__(self, cmd, stderr):
                self.cmds.append(list(cmd))
                self.wids.append(cmd[cmd.index("--job-id") + 1])
                p = BadProc()
                self.procs.append(p)
                return p
        keeper = BadKeeper()
        stop = StopRec()
        fake = _warm_child()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper, liveness=_live,
                                  stop=stop)
        recs = _hist(rep, "9.1", "chromium")
        r = recs[0] if recs else {}
        pd = r.get("phase_durations") or {}
        claim = keeper.cmds[0][keeper.cmds[0].index("--run-id") + 1] if keeper.cmds else None
        cc = _cold_cmds(fake)
        ok &= check("exception di keeper-wait: warm-error dilog, keeper-wait END warm-error, "
                    "fallback dingin dgn klaim baru, keeper dibiarkan",
                    rc == 0 and len(recs) == 1 and r.get("boot") == "cold" and "warm-error" in err
                    and pd.get("keeper-wait", {}).get("outcome") == "warm-error"
                    and stop.calls == [] and not keeper.procs[0].terminated
                    and len(cc) == 1 and cc[0][cc[0].index("--run-id") + 1] != claim)
    return ok


def test_e2e_warm_bad_input():
    """Baris Bad input: --warm dgn 2/0 sel, lapis lain, --merge-only; flag warm di passthrough;
    psm_e2e_warm_ttl tak sah (warm atau tidak); passthrough yang ditolak parser anak."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        for label, argv in (
                ("2 sel", _warm_argv(rep, m, cfg, cell="9.1:chromium+firefox")),
                ("2 versi", _warm_argv(rep, m, cfg, cell="9.1:chromium,8.1:chromium")),
                ("--versions = 2 sel", _e2e(rep, m, cfg, "--versions", "9.1", more=["--warm"])),
                ("0 sel", _warm_argv(rep, m, cfg, cell=""))):
            fake = E2EChild()
            rc, err, out = _run_full(argv, fake)
            ok &= check(f"--warm {label}: exit 2, tak spawn, tanpa baris output",
                        rc == 2 and fake.cmds == [] and out.strip() == "")
        rc, err, _out = _run_full(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                                   "--reports-dir", rep, "--warm"], FakeChildren())
        ok &= check("--warm di lapis lain: exit 2", rc == 2 and "--warm" in err)
        rc, err, _out = _run_full(["--layer", "e2e", "--module", m, "--reports-dir", rep,
                                   "--config", cfg, "--merge-only", "--warm"], E2EChild())
        ok &= check("--warm dgn --merge-only: exit 2", rc == 2 and "--warm" in err)
        for flag in (["--use-warm", "x"], ["--keep-warm"], ["--warm-owner", SESSION],
                     ["--warm-ttl", "5"], ["--use-w", "x"], ["--keep"], ["--warm-o", "x"],
                     ["--warm-t=5"]):
            fake = E2EChild()
            rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells", WARM_CELL, extra=flag), fake)
            ok &= check(f"passthrough {flag[0]}: exit 2 (reserved), tak spawn",
                        rc == 2 and fake.cmds == [] and out.strip() == "")
        for bad in ("0", "-1", "abc", "1.5", True):
            fake = E2EChild()
            c = _warm_cfg(tmp, name=f"c-{bad}.json", psm_e2e_warm_ttl=bad)
            rc, err, _out = _run_full(_e2e(rep, m, c, "--cells", WARM_CELL), fake)
            rcw, errw, _o = _run_full(_warm_argv(rep, m, c), E2EChild(),
                                      keeper=FakeKeeper(_act_session(m)), liveness=_live)
            ok &= check(f"psm_e2e_warm_ttl={bad!r}: exit 2 (run biasa & --warm), tak ada keeper",
                        rc == 2 and rcw == 2 and fake.cmds == [] and "psm_e2e_warm_ttl" in err)
        c = _warm_cfg(tmp, name="c-empty.json", psm_e2e_warm_ttl="")
        keeper = FakeKeeper(_act_session(m))
        rc, _err, _out = _run_full(_warm_argv(rep, m, c), _warm_child(), keeper=keeper,
                                   liveness=_live)
        kc = keeper.cmds[0] if keeper.cmds else []
        ok &= check("psm_e2e_warm_ttl kosong = default 60",
                    rc == 0 and kc[kc.index("--warm-ttl") + 1] == "60")
        fake = E2EChild()
        rc, err, out = _run_full(_warm_argv(rep, m, cfg, extra=["--orchestrator", "bogus"]),
                                 fake, keeper=FakeKeeper(_act_session(m)), liveness=_live)
        ok &= check("--warm + passthrough ditolak parser ps-e2e-run (warm_requested): exit 2, "
                    "tanpa keeper/anak", rc == 2 and fake.cmds == [] and out.strip() == "")
    ok &= check("DEFAULT_E2E_WARM_TTL = 60", mod.DEFAULT_E2E_WARM_TTL == 60)
    ok &= check("CHILD_SET_REASONS memuat warm-reset & stopped; CELL_ERROR_REASONS warm-reset",
                {"warm-reset", "stopped"} <= set(mod.CHILD_SET_REASONS)
                and "warm-reset" in mod.CELL_ERROR_REASONS
                and "stopped" not in mod.CELL_ERROR_REASONS)
    return ok


def test_e2e_warm_liveness_helper():
    """keeper_liveness (helper asli): entri registry alive/foreign/dead; tanpa entri -> PID
    `starting` hidup DAN cmdline memuat --keep-warm + warm-id."""
    ok = True
    wid = "mymod-e2e-warm-1200-1e1e"
    saved = FL.JOB_REGISTRY
    reg = Path(tempfile.mkdtemp(prefix="psm-test-reg-")) / "psm-jobs"
    FL.JOB_REGISTRY = reg
    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                              "--keep-warm", wid])
    plain = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ok &= check("tanpa entri, PID starting hidup + cmdline --keep-warm <warm-id> -> live",
                    mod.keeper_liveness(FL, wid, {"keeper_pid": dummy.pid}) == "live")
        ok &= check("tanpa entri, PID hidup tapi cmdline bukan keeper -> dead",
                    mod.keeper_liveness(FL, wid, {"keeper_pid": plain.pid}) == "dead")
        ok &= check("tanpa entri, PID mati / bukan int -> dead",
                    mod.keeper_liveness(FL, wid, {"keeper_pid": SAFE_PID}) == "dead"
                    and mod.keeper_liveness(FL, wid, {"keeper_pid": "1"}) == "dead"
                    and mod.keeper_liveness(FL, wid, None) == "dead")
        path = _seed_entry(reg, wid, os.getpid(), [], script=mod.flashlight()._script_token())
        ok &= check("entri registry alive -> live (apa pun starting)",
                    mod.keeper_liveness(FL, wid, {"keeper_pid": SAFE_PID}) == "live")
        path.unlink()
        _seed_entry(reg, wid, os.getpid(), [], host="other-host")
        ok &= check("entri registry foreign (host lain) -> foreign, walau PID starting hidup",
                    mod.keeper_liveness(FL, wid, {"keeper_pid": dummy.pid}) == "foreign")
        for f in (reg / wid).glob("*.json"):
            f.unlink()
        _seed_entry(reg, wid, SAFE_PID, [])
        ok &= check("entri registry mati -> dead (PID starting tak dipakai lagi)",
                    mod.keeper_liveness(FL, wid, {"keeper_pid": dummy.pid}) == "dead")
    finally:
        FL.JOB_REGISTRY = saved
        for pr in (dummy, plain):
            pr.kill()
            pr.wait()
        import shutil as _sh
        _sh.rmtree(reg.parent, ignore_errors=True)
    return ok


def test_e2e_warm_review_patches():
    """Patch review CAP-5 (runner): health transient, keeper stop terbatas di jalur stop, keeper
    di-SIGKILL, crash menghentikan keeper penelur, foreign di attach, module tak bisa di-stat,
    keeper keluar tanpa -o, keeper-start yang belum di-reap saat stop, keeper_boot bertipe,
    keeper exit 2 mempertahankan bukti."""
    import types as _types
    from concurrent.futures import Future as _Future
    ok = True
    wid = "mymod-e2e-warm-1200-aaaa"
    # (1) health `unknown` / `gone` saat daemon tak terjangkau: sementara -> warm-error, keeper
    # TAK dihentikan; `gone` dgn daemon terjangkau tetap Mismatch.
    for label, health, docker_after, exp_stop in (
            ("unknown (inspect timeout)", "unknown", True, False),
            ("gone + daemon tak terjangkau", "gone", False, False),
            ("gone + daemon terjangkau (kontrol)", "gone", True, True)):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)

            def hfn(c, h=health, d=docker_after):
                FL.docker_available = lambda: d  # dipulihkan _run_full
                return h
            stop = StopRec()
            fake = _warm_child()
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=_live,
                                      warm_seed=_reuse_seed(m, wid), stop=stop, health=hfn)
            r = (_hist(rep, "9.1", "chromium") or [{}])[0]
            if exp_stop:
                ok &= check(f"health {label}: Mismatch -> --stop-job, fallback dingin",
                            rc == 0 and stop.calls == [wid] and "mismatch:" in err
                            and r.get("boot") == "cold")
            else:
                ok &= check(f"health {label}: warm-error, keeper TAK dihentikan, fallback dingin",
                            rc == 0 and stop.calls == [] and "warm-error:" in err
                            and "mismatch:" not in err and r.get("boot") == "cold"
                            and _iter_cmds(fake) == [])
    # (2) on_stop: keeper stop terbatas (WARM_STOP_BOUND, stop_job grace kecil) — keeper yang
    # mengabaikan SIGTERM di-SIGKILL; run tetap sampai finish("stopped") & exit 143.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        class StubbornProc(FakeProc):
            def terminate(self):
                self.terminated = True  # SIGTERM diabaikan

        class StubbornKeeper(FakeKeeper):
            def __call__(self, cmd, stderr):
                self.cmds.append(list(cmd))
                self.wids.append(cmd[cmd.index("--job-id") + 1])
                p = StubbornProc()
                self.procs.append(p)
                return p
        keeper = StubbornKeeper()
        seen = {}

        def stop(job_id, *a, **k):
            seen.setdefault("t", time.monotonic())
            seen.setdefault("calls", []).append((job_id, k.get("grace")))
            return {"mode": "stop-job", "job": job_id, "status": "stopped"}
        saved_bound = mod.WARM_STOP_BOUND
        mod.WARM_STOP_BOUND = 0.3

        def run():
            def fire():
                seen["sig"] = time.monotonic()
                os.kill(os.getpid(), _signal.SIGTERM)
            t = _threading.Timer(0.4, fire)
            t.daemon = True
            t.start()
            return _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper, stop=stop,
                             liveness=_live)
        try:
            rc, _err, _out = _with_sigterm(run)
        finally:
            mod.WARM_STOP_BOUND = saved_bound
        p = keeper.procs[0] if keeper.procs else FakeProc()
        wid2 = keeper.wids[0] if keeper.wids else "x"
        ok &= check("stop di keeper-wait, keeper bandel: SIGTERM lalu SIGKILL sesudah "
                    "WARM_STOP_BOUND, stop_job(grace=WARM_STOP_JOB_GRACE), exit 143",
                    rc == 143 and p.terminated and p.killed
                    and seen.get("calls") == [(wid2, mod.WARM_STOP_JOB_GRACE)]
                    and mod.WARM_STOP_JOB_GRACE < FL.JOB_STOP_GRACE)
        ok &= check("stop terbatas: stop_job dipanggil jauh sebelum JOB_STOP_GRACE (bukan "
                    "menunggu tenggat penuh)",
                    "t" in seen and "sig" in seen and seen["t"] - seen["sig"] < 2.5)
        ok &= check("stop terbatas: rekaman stopped tetap, log versi DONE rc=stopped",
                    [x.get("reason") for x in _hist(rep, "9.1", "chromium")] == ["stopped"]
                    and [_tok(ln) for ln in _log_lines(rep, "9.1")][-1] == ("DONE", "rc=stopped"))
    # (3) keeper yang di-SIGKILL (137 / -9) sebelum session.json = keeper-stopped
    for code in (137, -9):
        with tempfile.TemporaryDirectory() as tmp:
            rep, m = _e2e_env(tmp)
            cfg = _warm_cfg(tmp)
            keeper = FakeKeeper(_act_exit(code), delay=0.05)
            stop = StopRec()
            left = {}
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                                      stop=stop, liveness=_live,
                                      after=lambda wd: left.setdefault("x", sorted(
                                          x.name for x in wd.iterdir())))
            recs = _hist(rep, "9.1", "chromium")
            pd = (recs[0] if recs else {}).get("phase_durations") or {}
            ok &= check(f"keeper rc {code} (SIGKILL): keeper-stopped, tanpa keeper-start, fallback "
                        "dingin, direktori dihapus",
                        rc == 0 and [x.get("boot") for x in recs] == ["cold"]
                        and recs[0].get("reason") is None and "keeper-stopped" in err
                        and pd.get("keeper-wait", {}).get("outcome") == "keeper-stopped"
                        and left.get("x") == [] and stop.calls == [])
    # (8) keeper keluar bukan-nol TANPA berkas -o = sudah melewati session.json -> keeper-gone
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper(_act_exit(1), delay=0.05)
        stop = StopRec()
        left = {}
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                                  stop=stop, liveness=_live,
                                  after=lambda wd: left.setdefault("x", sorted(
                                      x.name for x in wd.iterdir())))
        recs = _hist(rep, "9.1", "chromium")
        pd = (recs[0] if recs else {}).get("phase_durations") or {}
        ok &= check("keeper rc 1 tanpa -o: keeper-gone (fallback dingin, tanpa rekaman "
                    "keeper-start), keeper-wait END keeper-gone, direktori dihapus",
                    rc == 0 and [x.get("boot") for x in recs] == ["cold"]
                    and recs[0].get("reason") is None and "keeper-gone:" in err
                    and pd.get("keeper-wait", {}).get("outcome") == "keeper-gone"
                    and left.get("x") == [] and stop.calls == [])
    # (4) run meledak (KeyboardInterrupt) saat keeper-wait: keeper penelur tanpa session.json
    # dihentikan (terbatas) & direktorinya dihapus — tak yatim sampai TTL.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper()  # tak pernah menulis session.json, keluar hanya bila disinyal
        stop = StopRec()
        deleted = []
        orig_delete = mod.delete_warm

        def rec_delete(fl, w):
            deleted.append(w)
            return orig_delete(fl, w)
        prev_int = _signal.getsignal(_signal.SIGINT)
        raised = False
        try:
            mod.delete_warm = rec_delete
            _signal.signal(_signal.SIGINT, _signal.default_int_handler)
            t = _threading.Timer(0.4, lambda: os.kill(os.getpid(), _signal.SIGINT))
            t.daemon = True
            t.start()
            _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper, stop=stop,
                      liveness=_live)
        except KeyboardInterrupt:
            raised = True
        finally:
            mod.delete_warm = orig_delete
            _signal.signal(_signal.SIGINT, prev_int)
        wid4 = keeper.wids[0] if keeper.wids else "x"
        ok &= check("crash (KeyboardInterrupt) di keeper-wait: dilempar ulang, keeper penelur "
                    "disinyal lalu --stop-job, direktorinya dihapus, DONE rc=crash",
                    raised and keeper.procs and keeper.procs[0].terminated
                    and stop.calls == [wid4] and wid4 in deleted
                    and _hist(rep, "9.1", "chromium") == []
                    and [_tok(ln) for ln in _log_lines(rep, "9.1")][-1] == ("DONE", "rc=crash"))
    # (5) keeper `foreign` saat attach: fallback tanpa menghapus direktori, tanpa stop
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        calls = []

        def liveness(fl, w, info):
            calls.append(w)
            return "live" if len(calls) == 1 else "foreign"
        stop = StopRec()
        left = {}
        fake = _warm_child()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, liveness=liveness,
                                  warm_seed=_reuse_seed(m, wid), stop=stop,
                                  after=lambda wd: left.setdefault(
                                      "x", (wd / wid / "session.json").exists()))
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("attach: keeper kini foreign -> fallback dingin, direktori TAK dihapus, "
                    "tanpa --stop-job",
                    rc == 0 and r.get("boot") == "cold" and _iter_cmds(fake) == []
                    and left.get("x") is True and stop.calls == [] and "keeper-dead" not in err)
    # (6) os.stat(module realpath) gagal di pre-iteration check = Mismatch
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        calls = []

        def liveness(fl, w, info, m=m):
            calls.append(w)
            if len(calls) == 2:  # sesudah lookup, sebelum pre-iteration check
                os.rename(m, m + "-moved")
            return "live"
        stop = StopRec()
        rc, err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), liveness=liveness,
                                  warm_seed=_reuse_seed(m, wid), stop=stop)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        ok &= check("module tak bisa di-stat: Mismatch (--stop-job, fallback dingin, alasan "
                    "dilog), bukan warm-error",
                    rc == 0 and stop.calls == [wid] and "mismatch:" in err and "stat" in err
                    and "warm-error" not in err and r.get("boot") == "cold")
    # (11) keeper_boot: boot_phases hanya dict, wall_clock hanya int/float (bukan bool)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        keeper = FakeKeeper(_act_session(m, boot_phases=["x"], wall_clock=True))
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), _warm_child(), keeper=keeper,
                                   liveness=_live)
        r = (_hist(rep, "9.1", "chromium") or [{}])[0]
        claim = keeper.cmds[0][keeper.cmds[0].index("--run-id") + 1] if keeper.cmds else None
        ok &= check("keeper_boot: boot_phases bukan dict & wall_clock bool -> null; boot_id str",
                    rc == 0 and r.get("keeper_boot") == {"boot_id": claim, "boot_phases": None,
                                                         "wall_clock": None})
    # (10) on_stop: task sudah kembali `keeper-start` tapi belum di-reap -> rekaman tetap di-append
    fut = _Future()
    fut.set_result(("keeper-start", ["bring-up: boom"], None))
    appended = []
    ns = _types.SimpleNamespace(
        warm=True, kw_lock=_threading.Lock(), stop_event=_threading.Event(), kw_window=False,
        kw_closed=True, warm_id=wid, warm_future=fut, running={fut: "9.1"}, warm_ver="9.1",
        claim_of={"9.1": "c1a1m0000001"}, log=lambda msg: None, settled=set(),
        _warm_record=lambda ver, reason, errors, bp, boot_id, run_id: {
            "version": ver, "reason": reason, "errors": errors, "boot_id": boot_id,
            "run_id": run_id},
        _append=lambda rec, force=False: appended.append((rec, force)))
    mod._SlotRun.on_stop(ns)
    ok &= check("on_stop: keeper-start belum di-reap -> rekaman keeper-start di-append (force), "
                "task dibuang dari running",
                appended == [({"version": "9.1", "reason": "keeper-start",
                               "errors": ["bring-up: boom"], "boot_id": "c1a1m0000001",
                               "run_id": "c1a1m0000001"}, True)]
                and ns.running == {} and ns.stop_event.is_set())
    fut2 = _Future()
    fut2.set_result(("fallback", "keeper-gone"))
    appended.clear()
    ns.warm_future, ns.running = fut2, {fut2: "9.1"}
    mod._SlotRun.on_stop(ns)
    ok &= check("on_stop: task fallback -> tanpa rekaman", appended == [] and ns.running == {})
    # (15) keeper exit 2 -> exit2 DAN keep (bukti run dipertahankan, seperti _on_reaped)
    fut3 = _Future()
    fut3.set_result(("input-error", 2))
    fired = []
    ns3 = _types.SimpleNamespace(
        warm_future=fut3, warm_flag=_threading.Event(), warm_id=wid, warm_spawned=True,
        args=_types.SimpleNamespace(reports_dir="/r"), exit2=False, keep=False, settled=set(),
        log=lambda msg: None, _release_claim=lambda ver: None, _fire=fired.append)
    mod._SlotRun._on_warm_reaped(ns3, "9.1", fut3)
    ok &= check("keeper exit 2: exit2 & keep diset, pemicu input-error",
                ns3.exit2 is True and ns3.keep is True and fired == ["input-error after 9.1"])
    return ok


def test_group_a_children():
    """Grup A #2/#3/#6: anak `_spawn` dilacak dan dihentikan saat run ini stop/crash (juga yang
    belum terdaftar di registry, mis. masih uv sync); singkatan flag ditolak."""
    ok = True
    print("\n[Grup A: anak in-flight dihentikan saat stop/crash; tanpa singkatan flag]")
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]

    def live_count():
        with mod._CHILDREN_LOCK:
            return sum(1 for p in mod._CHILDREN["procs"] if p.poll() is None)

    def wait_live(n, timeout=10):
        deadline = time.monotonic() + timeout
        while live_count() < n and time.monotonic() < deadline:
            time.sleep(0.02)
        return live_count() >= n

    # (1) _spawn NYATA: dilacak selama hidup; stop_children -> SIGTERM, rc -15; sesudahnya tak ada
    # anak baru (rc -15 tanpa spawn); children_reset memulihkan.
    mod.children_reset()
    res = {}
    th = _threading.Thread(target=lambda: res.setdefault("rc", mod._spawn(sleeper)))
    th.start()
    tracked = wait_live(1)
    t0 = time.monotonic()
    sent = mod.stop_children()
    th.join(10)
    with tempfile.TemporaryDirectory() as td:
        marker = Path(td) / "lahir"
        rc_after = mod._spawn([sys.executable, "-c", f"open({str(marker)!r}, 'w')"])
        born = marker.exists()
        mod.children_reset()
        rc_reset = mod._spawn([sys.executable, "-c", f"open({str(marker)!r}, 'w')"])
        born_reset = marker.exists()
    ok &= check("_spawn nyata dilacak; stop_children men-SIGTERM-nya -> rc -15 cepat; registry "
                "anak kosong lagi",
                tracked and sent == 1 and res.get("rc") == -15 and time.monotonic() - t0 < 10
                and live_count() == 0 and not mod._CHILDREN["procs"])
    ok &= check("sesudah stop: _spawn tak menelurkan anak (rc -15, STOPPED_CODES); children_reset "
                "memulihkan",
                rc_after == -15 and rc_after in mod.STOPPED_CODES and not born
                and rc_reset == 0 and born_reset)

    # (2) KeyboardInterrupt: anak TAK disinyal (Ctrl-C sudah ke process group), tapi tak ada anak
    # baru.
    mod.children_reset()
    th = _threading.Thread(target=lambda: res.__setitem__("kb", mod._spawn(sleeper)))
    th.start()
    wait_live(1)
    n = mod._stop_children_on(KeyboardInterrupt())
    still = live_count()
    blocked = mod._spawn([sys.executable, "-c", "pass"])
    mod.stop_children()
    th.join(10)
    ok &= check("KeyboardInterrupt: anak tak di-SIGTERM (masih hidup), _spawn baru diblok",
                n == 0 and still == 1 and blocked == -15)

    # (3) execute() (Lapis 2/5) dgn _spawn NYATA: JobStopped di thread utama -> anak dihentikan,
    # JobStopped merambat, tak menunggu 30 s.
    mod.children_reset()
    plan = [(v, sleeper, f"/dev/null/{v}") for v in ("8.1", "9.1")]
    err = io.StringIO()
    t0 = time.monotonic()
    stopped = False
    _sigterm_after(0.8)
    try:
        with contextlib.redirect_stderr(err):
            _with_sigterm(lambda: mod.execute(plan, 2))
    except FL.JobStopped:
        stopped = True
    ok &= check("execute + JobStopped: anak in-flight di-SIGTERM, JobStopped merambat < 15 s",
                stopped and time.monotonic() - t0 < 15 and live_count() == 0
                and "menghentikan 2 anak" in err.getvalue())

    # (4) run_e2e: jalur stop & crash memanggil stop_children.
    calls = []
    saved = mod.stop_children
    mod.stop_children = lambda log=None: calls.append("stop") or 0
    try:
        def boom():
            raise RuntimeError("boom")  # runner sendiri meledak (hitungan slot), bukan anaknya
        for label, exc, usage in (("JobStopped", FL.JobStopped(), None),
                                  ("crash", None, boom)):
            calls.clear()
            with tempfile.TemporaryDirectory() as tmp:
                rep, m = _e2e_env(tmp)
                cfg = _cfg(tmp)
                fake = E2EChild(lambda v, e, s=exc: (None, s) if v == "9.1" and s
                                else (_child_payload(v, e), 0))
                try:
                    rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells",
                                                    "8.1:chromium,9.1:chromium",
                                                    more=["--slots", "1"]), fake, usage=usage)
                except RuntimeError:
                    rc = "raised"
                ok &= check(f"run_e2e {label}: stop_children dipanggil sekali",
                            calls == ["stop"] and rc == (143 if label == "JobStopped" else "raised"))
    finally:
        mod.stop_children = saved
        mod.children_reset()

    # (5) allow_abbrev=False: `--scenarios` sebelum `--` tak lagi menyalakan --scenarios-from-failed.
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        argv = _e2e(rep, m, cfg, "--cells", "9.1:chromium", more=["--scenarios", "x"])
        e = io.StringIO()
        code = None
        try:
            with contextlib.redirect_stderr(e):
                mod.main(argv)
        except SystemExit as se:
            code = se.code
        ok &= check("--scenarios sebelum `--`: argparse menolak (exit 2), bukan singkatan "
                    "--scenarios-from-failed", code == 2 and "--scenarios" in e.getvalue())
    return ok


def test_group_d_keeper_spawn_sigterm():
    """Grup D (CAP-5 sisa review): SIGTERM yang datang DI DALAM Popen keeper ditunda sampai handle
    Popen & `starting` tersimpan, jadi jalur stop menghentikan keeper itu (bukan yatim sampai TTL)."""
    ok = True
    print("\n[Grup D: SIGTERM di tengah spawn keeper ditunda]")
    got = {}

    def inner():
        with mod.sigterm_deferred():
            os.kill(os.getpid(), _signal.SIGTERM)
            time.sleep(0.05)
            got["inside"] = True
    raised = False
    try:
        _with_sigterm(inner)
    except FL.JobStopped:
        raised = True
    ok &= check("sigterm_deferred: blok selesai dulu, lalu JobStopped dilempar handler lama",
                got.get("inside") is True and raised)

    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        class SigKeeper(FakeKeeper):
            def __call__(self, cmd, stderr):
                proc = super().__call__(cmd, stderr)
                os.kill(os.getpid(), _signal.SIGTERM)  # sesudah fork, sebelum handle disimpan
                time.sleep(0.05)
                return proc
        keeper = SigKeeper()
        stop = StopRec()
        rc, _err, out = _with_sigterm(lambda: _run_full(_warm_argv(rep, m, cfg), _warm_child(),
                                                        keeper=keeper, stop=stop,
                                                        liveness=_live))
        wid = keeper.wids[0] if keeper.wids else "x"
        recs = _hist(rep, "9.1", "chromium")
        ok &= check("SIGTERM di dalam Popen keeper: exit 143, keeper disinyal lewat handle Popen "
                    "lalu --stop-job, rekaman stopped",
                    rc == 143 and keeper.procs and keeper.procs[0].terminated
                    and stop.calls == [wid] and len(recs) == 1
                    and recs[0].get("reason") == "stopped")
    return ok


def test_cap5_starting_write_oserror():
    """Sisa review CAP-5 (edge-case-11): `starting` gagal ditulis SESUDAH Popen (OSError) -> satu
    baris peringatan, keeper tetap dilacak lewat handle Popen (iterasi jalan setelah session.json),
    tak ada rekaman keeper-start, tak ada keeper yatim."""
    ok = True
    print("\n[CAP-5: `starting` gagal ditulis sesudah Popen]")
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)

        class NoStartingKeeper(FakeKeeper):
            def _run(self, proc, wid, cmd):
                time.sleep(self.delay)
                self.starting_seen.append(os.path.lexists(FL.WARM_DIR / wid / "starting"))
                self.act(proc, wid, cmd)
        keeper = NoStartingKeeper(_act_session(m), delay=0.15)
        fake = _warm_child()
        orig = FL.write_private_json

        def flaky(path, data, *a, **k):
            if Path(path).name == "starting":
                raise OSError(28, "No space left on device")
            return orig(path, data, *a, **k)
        FL.write_private_json = flaky
        try:
            rc, err, _out = _run_full(_warm_argv(rep, m, cfg), fake, keeper=keeper,
                                      stop=StopRec(), liveness=_live)
        finally:
            FL.write_private_json = orig
        recs = _hist(rep, "9.1", "chromium")
        ok &= check("starting OSError: exit 0, satu keeper, satu iterasi warm, tanpa anak dingin",
                    rc == 0 and len(keeper.cmds) == 1 and len(_iter_cmds(fake)) == 1
                    and _cold_cmds(fake) == [])
        ok &= check("starting OSError: `starting` memang tak ada, peringatan di stderr",
                    keeper.starting_seen == [False] and "gagal ditulis" in err
                    and "No space left" in err)
        ok &= check("starting OSError: rekaman iterasi warm biasa (bukan keeper-start)",
                    len(recs) == 1 and recs[0].get("boot") == "warm"
                    and recs[0].get("reason") != "keeper-start")
    return ok


def test_cap5_warm_garbage():
    """Sisa CAP-5 kosmetik: sweep_dead_warm (folder keeper mati sesi mana pun; tanpa file /
    -o yatim hanya bila > 24 jam) dan prune_keeper_logs (> 7 hari)."""
    ok = True
    print("\n[CAP-5: sapu folder warm mati & pangkas log keeper]")
    W = FL.WARM_DIR
    W.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = time.time()
    day = 86400

    def mk(wid, files, age=0):
        d = W / wid
        d.mkdir(mode=0o700)
        for name, data in files.items():
            FL.write_private_json(d / name, data)
        os.utime(d, (now - age, now - age))
        return d
    ids = {k: f"other-e2e-warm-0101-{k}" for k in
           ("deadsess", "deadstart", "live", "foreign", "emptyold", "emptynew", "badold")}
    info = {"owner": "zzzzzzzzzzzzzzzz", "module": "/m", "version": "9.1", "keeper_pid": 1}
    mk(ids["deadsess"], {"session.json": info})
    mk(ids["deadstart"], {"starting": info})
    mk(ids["live"], {"session.json": info})
    mk(ids["foreign"], {"session.json": info})
    mk(ids["emptyold"], {}, age=2 * day)
    mk(ids["emptynew"], {})
    bad = mk(ids["badold"], {}, age=2 * day)
    (bad / "session.json").write_text("{rusak")
    os.utime(bad, (now - 2 * day, now - 2 * day))
    orphan_old = W / "other-e2e-warm-0101-oold.result.json"
    orphan_new = W / "other-e2e-warm-0101-onew.result.json"
    with_dir = W / f"{ids['live']}.result.json"
    for f in (orphan_old, orphan_new, with_dir):
        f.write_text("{}")
    os.utime(orphan_old, (now - 2 * day, now - 2 * day))
    os.utime(with_dir, (now - 2 * day, now - 2 * day))
    states = {ids["live"]: "live", ids["foreign"]: "foreign"}
    orig = mod.keeper_liveness
    mod.keeper_liveness = lambda fl, wid, inf: states.get(wid, "dead")
    try:
        removed = set(mod.sweep_dead_warm(FL, now=now))
    finally:
        mod.keeper_liveness = orig
    left = {x.name for x in W.iterdir()}
    ok &= check("sweep: keeper mati (session.json / starting) sesi lain dihapus",
                ids["deadsess"] not in left and ids["deadstart"] not in left
                and {ids["deadsess"], ids["deadstart"]} <= removed)
    ok &= check("sweep: live & foreign tak disentuh",
                ids["live"] in left and ids["foreign"] in left)
    ok &= check("sweep: folder tanpa file terbaca dihapus hanya bila > 24 jam",
                ids["emptyold"] not in left and ids["badold"] not in left
                and ids["emptynew"] in left)
    ok &= check("sweep: -o yatim > 24 jam dihapus; yang baru / yang foldernya ada tetap",
                orphan_old.name not in left and orphan_new.name in left and with_dir.name in left)
    # folder sesi pemanggil dilewati (sudah dinilai pindaiannya sendiri), liveness tak dipanggil
    own = mk("other-e2e-warm-0101-own", {"session.json": {**info, "owner": SESSION}})
    seen = []
    mod.keeper_liveness = lambda fl, wid, inf: seen.append(wid) or "dead"
    try:
        mod.sweep_dead_warm(FL, now=now, skip_owner=SESSION)
    finally:
        mod.keeper_liveness = orig
    ok &= check("sweep: folder ber-owner sesi pemanggil dilewati (tak dinilai, tak dihapus)",
                own.exists() and own.name not in seen)
    for x in list(W.iterdir()):
        _shutil.rmtree(x, ignore_errors=True) if x.is_dir() else x.unlink()

    with tempfile.TemporaryDirectory() as rep:
        r = Path(rep)
        files = {n: r / n for n in ("mymod-e2e-warm-0101-aaaa.progress.log",
                                    "mymod-e2e-warm-0101-aaaa.stderr.log",
                                    "mymod-e2e-warm-0102-bbbb.progress.log",
                                    "lain-e2e-warm-0101-cccc.progress.log",
                                    "mymod-e2e-9.1.progress.log")}
        for f in files.values():
            f.write_text("x")
        for n in ("mymod-e2e-warm-0101-aaaa.progress.log", "mymod-e2e-warm-0101-aaaa.stderr.log",
                  "lain-e2e-warm-0101-cccc.progress.log", "mymod-e2e-9.1.progress.log"):
            os.utime(files[n], (now - 8 * day, now - 8 * day))
        n = mod.prune_keeper_logs(r, "mymod", now=now)
        left = {x.name for x in r.iterdir()}
        ok &= check("prune: log keeper module ini > 7 hari dihapus (progress & stderr), "
                    "yang baru, module lain dan log run biasa tetap",
                    n == 2 and left == {"mymod-e2e-warm-0102-bbbb.progress.log",
                                        "lain-e2e-warm-0101-cccc.progress.log",
                                        "mymod-e2e-9.1.progress.log"})
    # Terpasang di Teardown run e2e biasa: keeper mati sesi lain disapu, log lama dipangkas
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        dead = "mymod-e2e-warm-0101-dddd"
        old_log = Path(rep) / f"{dead}.progress.log"
        old_log.write_text("x")
        os.utime(old_log, (now - 8 * day, now - 8 * day))

        def seed(warm_dir):
            _trusted_dir(warm_dir)
            d = warm_dir / dead
            d.mkdir(mode=0o700)
            FL.write_private_json(d / "session.json", {**info, "owner": "zzzzzzzzzzzzzzzz"})
        got = {}
        rc, err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "9.1:chromium"), E2EChild(),
                                  liveness=lambda fl, w, inf: "dead", warm_seed=seed,
                                  after=lambda wd: got.setdefault("left", sorted(
                                      x.name for x in wd.iterdir())))
        ok &= check("Teardown run e2e: folder keeper mati sesi lain disapu & log keeper > 7 hari "
                    "dipangkas, keduanya dilog",
                    rc == 0 and got.get("left") == [] and not old_log.exists()
                    and "sisa keeper mati" in err and "log keeper > 7 hari" in err)
    return ok


def test_group_b_slots():
    """Grup B (CAP-3 sisa): B1 cleanup diulang selagi antre, B2 klaim runner mati yang anaknya
    hidup, B3 FIFO antar-run (cadangan utk penunggu lebih lama), B4 wall_clock not-run 0, B5
    hitungan docker di luar slots.lock."""
    import subprocess as sp
    ok = True
    print("\n[Grup B: slot & admisi]")
    job = "other-e2e-0900-beef"
    sleeper = sp.Popen(["sleep", "60"])
    dead = sp.Popen(["true"])
    dead.wait()
    try:
        def run(seed, slots="1", timeout="0", usage=None, cleanup=None):
            with tempfile.TemporaryDirectory() as tmp:
                rep, m = _e2e_env(tmp)
                cfg = _cfg(tmp)
                fake = E2EChild()
                rc, err, _out = _run_full(
                    _e2e(rep, m, cfg, "--cells", "9.1:chromium", more=["--slots", slots],
                         extra=["--startup-timeout", timeout]), fake,
                    usage=usage or _usage(0), seed=seed, cleanup=cleanup)
                return rc, err, fake, (_hist(rep, "9.1", "chromium") or [{}])[0]

        # B2: runner mati + anak hidup (Job ID sama) -> klaimnya tetap dihitung
        def seed_b2(reg):
            _seed_entry(reg, job, dead.pid, [{"run": "aaaaaaaaaaaa", "cost": 1}])
            _seed_entry(reg, job, sleeper.pid, [])
        rc, err, fake, r = run(seed_b2)
        ok &= check("B2: klaim runner mati yang anaknya (Job ID sama) hidup tetap dihitung -> "
                    "no-slots",
                    fake.cmds == [] and r.get("reason") == "no-slots"
                    and f"claim:{job}/aaaaaaaaaaaa=1" in (r.get("errors") or []))
        rc, err, fake, r = run(lambda reg: _seed_entry(reg, job, dead.pid,
                                                        [{"run": "aaaaaaaaaaaa", "cost": 1}]))
        ok &= check("B2: runner mati tanpa entri hidup lain di Job ID-nya -> klaim tak dihitung",
                    rc == 0 and _spawned(fake) == ["9.1"])

        # B3: penunggu lebih lama (hidup) mendapat 1 slot cadangan; yang lebih muda tidak
        rc, err, fake, r = run(lambda reg: _seed_entry(reg, job, sleeper.pid, [],
                                                        slot_wait_since=1.0))
        ok &= check("B3: run hidup lain menunggu lebih lama -> 1 slot dicadangkan -> no-slots, "
                    "token reserve",
                    fake.cmds == [] and r.get("reason") == "no-slots"
                    and f"reserve:{job}=1" in (r.get("errors") or []))
        rc, err, fake, r = run(lambda reg: _seed_entry(reg, job, sleeper.pid, [],
                                                        slot_wait_since=time.time() + 3600))
        ok &= check("B3: penunggu yang lebih MUDA tak dicadangkan -> diadmisi",
                    rc == 0 and _spawned(fake) == ["9.1"])
        rc, err, fake, r = run(lambda reg: _seed_entry(reg, job, dead.pid, [],
                                                        slot_wait_since=1.0))
        ok &= check("B3: penunggu lebih lama yang MATI diabaikan -> diadmisi",
                    rc == 0 and _spawned(fake) == ["9.1"])
        rc, err, fake, r = run(lambda reg: _seed_entry(reg, job, sleeper.pid, [],
                                                        slot_wait_since=1.0), slots="2")
        ok &= check("B3: cap 2, satu cadangan -> sisa 1 slot, tetap diadmisi",
                    rc == 0 and _spawned(fake) == ["9.1"])
        # run ini mempublikasikan slot_wait_since selama menunggu; B5: hitungan di luar lock
        seen = {}

        def usage_probe():
            FL.LOCK_DIR.mkdir(parents=True, exist_ok=True)
            fd = os.open(FL.LOCK_DIR / "slots.lock", os.O_RDWR | os.O_CREAT, 0o666)
            try:
                _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                seen.setdefault("free", []).append(True)
                _fcntl.flock(fd, _fcntl.LOCK_UN)
            except BlockingIOError:
                seen.setdefault("free", []).append(False)
            finally:
                os.close(fd)
            for e in FL._registry_entries().get(FL._JOB.get("id"), []):
                if e.get("pid") == FL.OWNER_PID:
                    seen.setdefault("since", []).append(e.get("slot_wait_since"))
            return 1, [{"job": "x", "host": "h", "run": "zzzzzzzzzzzz", "cost": 1}], None
        rc, err, fake, r = run(None, usage=usage_probe)
        ok &= check("B5: docker count dijalankan saat slots.lock TAK dipegang",
                    seen.get("free") and all(seen["free"]))
        ok &= check("B3: selama menunggu, entri registry run ini memuat slot_wait_since (epoch)",
                    seen.get("since") and all(isinstance(x, float) for x in seen["since"]))

        # B1: cleanup diulang selagi masih antre (cap penuh), paling sering tiap CLEANUP_REPEAT
        calls = []

        def cleanup():
            calls.append(time.monotonic())
            return {"status": "ok", "removed": [], "skipped": [], "errors": []}
        saved = mod.CLEANUP_REPEAT
        mod.CLEANUP_REPEAT = 0.2
        try:
            run(None, timeout="1", cleanup=cleanup,
                usage=_usage(1, [{"job": "x", "host": "h", "run": "zzzzzzzzzzzz", "cost": 1}]))
        finally:
            mod.CLEANUP_REPEAT = saved
        gaps = [b - a for a, b in zip(calls, calls[1:])]
        ok &= check("B1: cleanup-orphans diulang selagi versi antre, berjarak >= CLEANUP_REPEAT",
                    len(calls) >= 3 and all(g >= 0.2 for g in gaps))
        calls.clear()
        run(None, cleanup=cleanup)
        ok &= check("B1: tanpa antrean tertahan cleanup hanya sekali", len(calls) == 1)
    finally:
        sleeper.kill()
        sleeper.wait()

    # B4: rekaman not-run -> wall_clock 0 (timestamp tetap)
    ctx = {"run_id": "r", "tags": {"9.1": "t"}, "session": SESSION, "fingerprint": "fp",
           "job_id": "j", "tier": 1}
    cell = {"state": "not-run", "conclusive": False, "reason": "fail-fast after 9.1:chromium",
            "started_at": "2026-11-30T10:00:00.000000+00:00",
            "finished_at": "2026-11-30T10:05:00.000000+00:00"}
    rec = mod.build_record(PL, "9.1", "firefox", vres={"run_id": "r"}, cell=cell, reason=None,
                           admitted="2026-11-30T10:00:00.000000+00:00", ctx=ctx)
    ok &= check("B4: not-run dari anak -> wall_clock 0, timestamp dipertahankan",
                rec["state"] == "not-run" and rec["wall_clock"] == 0.0
                and rec["finished_at"] == "2026-11-30T10:05:00.000000+00:00")
    cell2 = dict(cell, state=None, reason=None, conclusive=None)
    rec2 = mod.build_record(PL, "9.1", "firefox", vres={"run_id": "r"}, cell=cell2,
                            reason="crash", admitted=cell["started_at"], ctx=ctx)
    ok &= check("B4: sel lain tetap finished_at - started_at", rec2["wall_clock"] == 300.0)
    return ok


def test_group_e_stopped_records():
    """Grup E: rekaman `stopped` (Evidence record > Storage) untuk sel diadmisi yang anaknya masih
    jalan saat run ini dihentikan; reap = bagian kritis (SIGTERM tak memotong append)."""
    ok = True
    print("\n[Grup E: rekaman stopped saat run dihentikan]")
    # (1) SIGTERM sungguhan di thread utama selagi anak 9.1 masih jalan (future belum selesai).
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)

        def hook(ver):
            if ver == "9.1":
                _sigterm_after(0.1)
                time.sleep(0.6)
        fake = E2EChild(hook=hook)
        rc, _err, out = _with_sigterm(lambda: _run_full(
            _e2e(rep, m, cfg, "--cells", "8.1:chromium,9.1:chromium"), fake))
        time.sleep(0.8)  # anak palsu 9.1 selesai SESUDAH stop: tak boleh menambah rekaman
        h81, h91 = _hist(rep, "8.1", "chromium"), _hist(rep, "9.1", "chromium")
        cmd91 = next((c for c in fake.cmds if _ver_of(c) == "9.1"), [])
        claim = cmd91[cmd91.index("--run-id") + 1] if "--run-id" in cmd91 else None
        ok &= check("run dihentikan, anak 9.1 in-flight: exit 143, 8.1 pass tetap, 9.1 tepat satu "
                    "rekaman inconclusive stopped ber-run_id klaimnya",
                    rc == 143 and out.strip() == "" and [x["state"] for x in h81] == ["pass"]
                    and [(x["state"], x["reason"], x["conclusive"]) for x in h91]
                    == [("inconclusive", "stopped", False)]
                    and claim is not None and h91[0]["run_id"] == claim
                    and isinstance(h91[0]["wall_clock"], (int, float)))
    # (2) SIGTERM di tengah append rekaman anak yang di-reap: kedua engine tetap tercatat utuh,
    # tanpa rekaman stopped susulan.
    pl = mod.plan_layers()
    orig = pl.append_record
    calls = []

    def append_sig(path, rec):
        calls.append(rec["browser"])
        if len(calls) == 1:
            os.kill(os.getpid(), _signal.SIGTERM)
            time.sleep(0.05)
        return orig(path, rec)
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        pl.append_record = append_sig
        try:
            rc, _err, _out = _with_sigterm(lambda: _run_full(
                _e2e(rep, m, cfg, "--versions", "9.1"), E2EChild()))
        finally:
            pl.append_record = orig
        hc, hf = _hist(rep, "9.1", "chromium"), _hist(rep, "9.1", "firefox")
        ok &= check("SIGTERM di tengah append: exit 143, chromium & firefox masing-masing satu "
                    "rekaman pass (reap tak terpotong, tanpa stopped dobel)",
                    rc == 143 and [x["state"] for x in hc] == ["pass"]
                    and [x["state"] for x in hf] == ["pass"])
    return ok


def test_group_e_uv_exit2():
    """Grup E: exit 2 TANPA sentinel input-error = kegagalan `uv run` (infra): sel diadmisi
    `crash`, anak berikutnya tetap jalan, tanpa not-run; keeper warm tak dihentikan."""
    ok = True
    print("\n[Grup E: exit 2 uv tanpa sentinel]")
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _cfg(tmp)
        fake = E2EChild(lambda v, e: (None, 2) if v == "1.7.8" else (_child_payload(v, e), 0))
        rc, err, out = _run_full(_e2e(rep, m, cfg, "--cells",
                                      "1.7.8:chromium,8.1:chromium,9.1:firefox",
                                      more=["--slots", "1"]), fake)
        h178 = _hist(rep, "1.7.8", "chromium")
        ok &= check("exit 2 tanpa sentinel: semua anak tetap dimulai, sel 1.7.8 = inconclusive "
                    "crash, saudara pass, exit 1 (bukan 2), baris output ran",
                    [_ver_of(c) for c in fake.cmds] == ["1.7.8", "8.1", "9.1"]
                    and [(x["state"], x["reason"]) for x in h178] == [("inconclusive", "crash")]
                    and [x["state"] for x in _hist(rep, "8.1", "chromium")] == ["pass"]
                    and [x["state"] for x in _hist(rep, "9.1", "firefox")] == ["pass"]
                    and rc == 1 and _line(out)["e2e_status"] == "ran"
                    and "TANPA sentinel input-error" in err)
        # Teks -o rusak / status lain tetap bukan sentinel.
        fake = E2EChild(lambda v, e: ({"status": "ran"}, 2) if v == "1.7.8"
                        else (_child_payload(v, e), 0))
        rc, _err, _out = _run_full(_e2e(rep, m, cfg, "--cells", "1.7.8:chromium,8.1:chromium",
                                        more=["--slots", "1"]), fake)
        ok &= check("exit 2 dgn -o berstatus lain: bukan sentinel -> crash, run lanjut",
                    rc == 1 and [_ver_of(c) for c in fake.cmds] == ["1.7.8", "8.1"]
                    and _hist(rep, "1.7.8", "chromium")[-1]["reason"] == "crash")
    # Iterasi warm exit 2 tanpa sentinel: crash, keeper TAK dihentikan (container tak disentuh).
    wid = "mymod-e2e-warm-1200-aaaa"
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = _e2e_env(tmp)
        cfg = _warm_cfg(tmp)
        stop = StopRec()
        rc, _err, _out = _run_full(_warm_argv(rep, m, cfg), E2EChild(lambda v, e: (None, 2)),
                                   liveness=_live, warm_seed=_reuse_seed(m, wid), stop=stop)
        recs = _hist(rep, "9.1", "chromium")
        ok &= check("iterasi warm exit 2 tanpa sentinel: crash, keeper tak dihentikan, exit 1",
                    rc == 1 and stop.calls == [] and [x["reason"] for x in recs] == ["crash"])
    return ok


def test_failure_lines():
    """Run Lapis 2/5 gagal -> baris `GAGAL <lapis> <versi>: <sebab>` (midtrans 2026-12-15: hanya
    `ditulis:` + exit 1, agen merakit jq atas bentuk yang salah)."""
    ok = True
    fl = {"versions": {"9.1": {"pass": False, "errors": [], "install": {"ok": True},
                               "coding_standard": {"errors": 7, "error_messages": [
                                   {"file": "/var/www/html/modules/m/classes/A.php", "line": 12,
                                    "message": "Undefined variable $x"}] * 4}}}}
    sc = {"versions": {"9.1": {"pass": False, "errors": ["boom"], "scenarios": [
        {"name": "ok-one", "ok": True, "steps": []},
        {"name": "rows", "ok": False, "steps": [
            {"phase": "given", "step": "sql", "ok": True, "detail": ""},
            {"phase": "then", "step": "SELECT COUNT(*)", "ok": False,
             "detail": "dapat='0' harap='1'"}]}]}}}
    good = {"versions": {"8.1": {"pass": True, "errors": []}}}
    lines = mod.failure_lines("flashlight", [("9.1", fl), ("8.1", good)])
    ok &= check("flashlight: jumlah error phpstan + 3 pesan pertama (nama file:baris), versi lolos diam",
                len(lines) == 1 and lines[0].startswith("GAGAL flashlight 9.1: phpstan 7 error: A.php:12 Undefined")
                and lines[0].endswith(" …"))
    lines = mod.failure_lines("scenario", [("9.1", sc)])
    ok &= check("scenario: galat + skenario gagal dgn langkah pertama yang gagal",
                lines == ["GAGAL scenario 9.1: galat: boom",
                          "GAGAL scenario 9.1: skenario rows: then SELECT COUNT(*) -> dapat='0' harap='1'"])
    many = {"versions": {"9.1": {"pass": False, "errors": [f"e{i}" for i in range(8)]}}}
    lines = mod.failure_lines("scenario", [("9.1", many)])
    ok &= check("dibatasi 5 baris per versi + baris sisa", len(lines) == 6 and "3 lagi" in lines[-1])
    with tempfile.TemporaryDirectory() as tmp:
        rep, m = tmp, _mod_dir(tmp)
        fake = FakeChildren(payload_for=lambda ver: {"module": "m", "status": "ran", "pass": False,
                                                     **fl},
                            code_for=lambda ver: 1)
        rc, err = _run_main(["--layer", "flashlight", "--module", m, "--versions", "9.1",
                             "--reports-dir", rep], fake)
        ok &= check("run gagal -> stderr memuat baris GAGAL penyebabnya (terpasang di settle_layer)",
                    rc == 1 and "GAGAL flashlight 9.1: phpstan 7 error" in err)
    return ok


def test_shadow_events():
    """Mode bayangan: run penuh dibandingkan dgn bukti yang AKAN dipakai ulang (kelas tpl)."""
    ok = True
    pl = mod.plan_layers()

    def payload(good):
        return lambda ver: {"module": "mymod", "docker_available": True, "status": "ran",
                            "pass": good, "versions": {ver: {
                                "pass": good, "tag": "t", "errors": [],
                                "install": {"ok": good, "no_verdict": False}}}}

    with tempfile.TemporaryDirectory() as tmp:
        rep = str(Path(tmp) / "reports")
        m = _mod_dir(tmp)
        (Path(m) / "mymod.php").write_text("<?php // v1", encoding="utf-8")
        tpl = Path(m) / "views" / "templates" / "hook" / "a.tpl"
        tpl.parent.mkdir(parents=True)
        tpl.write_text("{* v1 *}", encoding="utf-8")
        argv = ["--layer", "flashlight", "--module", m, "--versions", "9.1",
                "--reports-dir", rep, "--per-version"]
        log = pl.shadow_log_path(rep, "mymod")

        rc, _ = _run_main(argv, FakeChildren(payload_for=payload(True)))
        ok &= check("bayangan: run pertama -> manifest tersimpan, belum ada event",
                    rc == 0 and any(pl.manifest_dir(rep).glob("mymod-*.json"))
                    and not log.exists())
        tpl.write_text("{* v2 *}", encoding="utf-8")
        rc, _ = _run_main(argv, FakeChildren(payload_for=payload(True)))
        evs = pl.read_shadow_log(rep, "mymod")
        ok &= check("bayangan: hanya tpl berubah, hasil sama -> event match kelas tpl",
                    len(evs) == 1 and evs[0]["outcome"] == "match"
                    and evs[0]["classes"] == ["tpl"] and evs[0]["layer"] == "flashlight"
                    and evs[0]["changed"] == ["views/templates/hook/a.tpl"])
        tpl.write_text("{* v3 *}", encoding="utf-8")
        rc, _ = _run_main(argv, FakeChildren(payload_for=payload(False)))
        evs = pl.read_shadow_log(rep, "mymod")
        ok &= check("bayangan: tpl berubah & install kini gagal -> event miss",
                    len(evs) == 2 and evs[1]["outcome"] == "miss"
                    and evs[1]["after"]["blocking"] == ["flashlight-install"])
        (Path(m) / "mymod.php").write_text("<?php // v2", encoding="utf-8")
        rc, _ = _run_main(argv, FakeChildren(payload_for=payload(False)))
        ok &= check("bayangan: PHP berubah -> bukan kandidat, tak ada event baru",
                    len(pl.read_shadow_log(rep, "mymod")) == 2)
        tpl.write_text("{* v4 *}", encoding="utf-8")
        argv_s = ["--layer", "scenario", "--module", m, "--versions", "9.1",
                  "--reports-dir", rep, "--per-version"]
        _run_main(argv_s, FakeChildren())
        tpl.write_text("{* v5 *}", encoding="utf-8")
        _run_main(argv_s, FakeChildren())
        evs = pl.read_shadow_log(rep, "mymod")
        ok &= check("bayangan: lapis scenario tanpa skenario -> event inconclusive (tak dihitung)",
                    evs[-1]["layer"] == "scenario" and evs[-1]["outcome"] == "inconclusive")
    return ok


def main():
    ok = True
    for name, fn in (("test_pure", test_pure),
                     ("test_review_patches", test_review_patches),
                     ("test_require_config", test_require_config),
                     ("test_execute_and_collect", test_execute_and_collect),
                     ("test_group_a_children", test_group_a_children),
                     ("test_group_d_keeper_spawn_sigterm", test_group_d_keeper_spawn_sigterm),
                     ("test_cap5_starting_write_oserror", test_cap5_starting_write_oserror),
                     ("test_cap5_warm_garbage", test_cap5_warm_garbage),
                     ("test_group_b_slots", test_group_b_slots),
                     ("test_group_e_stopped_records", test_group_e_stopped_records),
                     ("test_group_e_uv_exit2", test_group_e_uv_exit2),
                     ("test_cli_gates", test_cli_gates),
                     ("test_output_is_derived", test_output_is_derived),
                     ("test_cli_happy_and_degrade", test_cli_happy_and_degrade),
                     ("test_freshness_stamp", test_freshness_stamp),
                     ("test_merge_rules", test_merge_rules),
                     ("test_scalar_conflict", test_scalar_conflict),
                     ("test_shot_dirs_survive_separate_invocations",
                      test_shot_dirs_survive_separate_invocations),
                     ("test_per_version_persist", test_per_version_persist),
                     ("test_combined_flashlight_scenario", test_combined_flashlight_scenario),
                     ("test_scenario_shards", test_scenario_shards),
                     ("test_scenario_reuse", test_scenario_reuse),
                     ("test_scenario_fresh_skip", test_scenario_fresh_skip),
                     ("test_unmerged_lens_warning", test_unmerged_lens_warning),
                     ("test_changed_during_run", test_changed_during_run),
                     ("test_shadow_events", test_shadow_events),
                     ("test_merge_only", test_merge_only),
                     ("test_modes_exclusive_and_passthrough", test_modes_exclusive_and_passthrough),
                     ("test_consumed_by_aggregate", test_consumed_by_aggregate),
                     ("test_e2e_input_errors", test_e2e_input_errors),
                     ("test_reserved_on_other_layers", test_reserved_on_other_layers),
                     ("test_e2e_ac3", test_e2e_ac3),
                     ("test_e2e_record_fields", test_e2e_record_fields),
                     ("test_e2e_crash_and_shape", test_e2e_crash_and_shape),
                     ("test_e2e_install_boot_failure", test_e2e_install_boot_failure),
                     ("test_e2e_probe_drop_and_fail", test_e2e_probe_drop_and_fail),
                     ("test_e2e_child_exit2", test_e2e_child_exit2),
                     ("test_e2e_stopped", test_e2e_stopped),
                     ("test_e2e_skipped", test_e2e_skipped),
                     ("test_e2e_completion_order", test_e2e_completion_order),
                     ("test_e2e_tag_resolution", test_e2e_tag_resolution),
                     ("test_e2e_screenshots_line", test_e2e_screenshots_line),
                     ("test_e2e_append_error", test_e2e_append_error),
                     ("test_e2e_merge_only_view", test_e2e_merge_only_view),
                     ("test_e2e_failfast_ac", test_e2e_failfast_ac),
                     ("test_e2e_fail_in_flight", test_e2e_fail_in_flight),
                     ("test_e2e_no_failfast_cases", test_e2e_no_failfast_cases),
                     ("test_e2e_batch_fail_and_exit2", test_e2e_batch_fail_and_exit2),
                     ("test_e2e_foreign_full", test_e2e_foreign_full),
                     ("test_e2e_own_queue", test_e2e_own_queue),
                     ("test_e2e_slots_suffice", test_e2e_slots_suffice),
                     ("test_e2e_count_error", test_e2e_count_error),
                     ("test_e2e_slot_wait", test_e2e_slot_wait),
                     ("test_e2e_claim_counting", test_e2e_claim_counting),
                     ("test_e2e_ac2_foreign_claim", test_e2e_ac2_foreign_claim),
                     ("test_e2e_slots_input_errors", test_e2e_slots_input_errors),
                     ("test_e2e_child_not_run_kept", test_e2e_child_not_run_kept),
                     ("test_e2e_append_error_cancels", test_e2e_append_error_cancels),
                     ("test_e2e_own_exception", test_e2e_own_exception),
                     ("test_e2e_tier_bad_input", test_e2e_tier_bad_input),
                     ("test_e2e_tier_stamped", test_e2e_tier_stamped),
                     ("test_e2e_tier_passthrough", test_e2e_tier_passthrough),
                     ("test_e2e_isolated_default", test_e2e_isolated_default),
                     ("test_e2e_isolated_failfast", test_e2e_isolated_failfast),
                     ("test_e2e_browser_mode_config", test_e2e_browser_mode_config),
                     ("test_e2e_cap7_admission", test_e2e_cap7_admission),
                     ("test_e2e_cap7_unconfirmed_history", test_e2e_cap7_unconfirmed_history),
                     ("test_e2e_cap7_child_set_states", test_e2e_cap7_child_set_states),
                     ("test_e2e_cap7_engine_worker_reserved",
                      test_e2e_cap7_engine_worker_reserved),
                     ("test_e2e_cap4_scenarios_from_failed",
                      test_e2e_cap4_scenarios_from_failed),
                     ("test_e2e_cap4_bad_input", test_e2e_cap4_bad_input),
                     ("test_e2e_warm_start", test_e2e_warm_start),
                     ("test_e2e_isolated_warm", test_e2e_isolated_warm),
                     ("test_e2e_warm_reuse", test_e2e_warm_reuse),
                     ("test_e2e_warm_lease_touch", test_e2e_warm_lease_touch),
                     ("test_e2e_warm_keeper_start", test_e2e_warm_keeper_start),
                     ("test_e2e_warm_plan_ac", test_e2e_warm_plan_ac),
                     ("test_e2e_warm_keeper_stopped_by_other",
                      test_e2e_warm_keeper_stopped_by_other),
                     ("test_e2e_warm_starting_found", test_e2e_warm_starting_found),
                     ("test_e2e_warm_untrusted_dir", test_e2e_warm_untrusted_dir),
                     ("test_e2e_warm_lease_held_and_gone", test_e2e_warm_lease_held_and_gone),
                     ("test_e2e_warm_mismatch", test_e2e_warm_mismatch),
                     ("test_e2e_warm_reset_fails", test_e2e_warm_reset_fails),
                     ("test_e2e_warm_iteration_outcomes", test_e2e_warm_iteration_outcomes),
                     ("test_e2e_warm_other_owner", test_e2e_warm_other_owner),
                     ("test_e2e_warm_teardown", test_e2e_warm_teardown),
                     ("test_e2e_warm_stopped_in_keeper_wait",
                      test_e2e_warm_stopped_in_keeper_wait),
                     ("test_e2e_warm_run_stopping_skips_keeper_stop",
                      test_e2e_warm_run_stopping_skips_keeper_stop),
                     ("test_e2e_warm_executor_errors", test_e2e_warm_executor_errors),
                     ("test_e2e_warm_bad_input", test_e2e_warm_bad_input),
                     ("test_e2e_warm_liveness_helper", test_e2e_warm_liveness_helper),
                     ("test_e2e_warm_review_patches", test_e2e_warm_review_patches),
                     ("test_e2e_split_cell", test_e2e_split_cell),
                     ("test_e2e_split_failures", test_e2e_split_failures),
                     ("test_e2e_split_stop", test_e2e_split_stop),
                     ("test_e2e_reuse", test_e2e_reuse),
                     ("test_help_prints_docstring", test_help_prints_docstring),
                     ("test_failure_lines", test_failure_lines)):
        print(f"{name}:")
        ok &= fn()
    print()
    print("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
