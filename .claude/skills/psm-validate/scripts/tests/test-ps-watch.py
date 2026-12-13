#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-watch.py — pemantau log kemajuan (START/END non-ok/SLOW/STALL/DONE).

Jalankan: uv run scripts/tests/test-ps-watch.py
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "ps-watch.py"
_spec = importlib.util.spec_from_file_location("ps_watch", SCRIPT)
pw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pw)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def line(token, phase="", detail="", job="mod-flashlight-1002-a3f9", v="9.1.4", ts=None):
    ts = (ts or datetime.now()).isoformat(timespec="seconds")
    parts = [ts, f"job={job}", "pid=42", "run=abc", f"v={v}", token, phase, detail]
    return " ".join(p for p in parts if p)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(tmp, name="mod-flashlight-9.1.progress.log", lines=(), **kw):
    p = Path(tmp) / name
    p.write_text("".join(x + "\n" for x in lines), encoding="utf-8")
    out, clock = [], Clock()
    w = pw.Watcher([(p, pw.label_of(p))], out=out.append, clock=clock, **kw)
    return p, w, out, clock


def append(p, *lines):
    with open(p, "a", encoding="utf-8") as f:
        for x in lines:
            f.write(x + "\n")


def test_parse_line():
    ok = True
    rec = pw.parse_line(line("ALIVE", "wait-healthy", "45s/180s starting"))
    ok &= check("parse: token, fase, detail, job, v",
                rec["token"] == "ALIVE" and rec["phase"] == "wait-healthy"
                and rec["detail"] == "45s/180s starting" and rec["job"] == "mod-flashlight-1002-a3f9"
                and rec["v"] == "9.1.4")
    rec = pw.parse_line(line("DONE", "", "rc=0"))
    ok &= check("parse: DONE tanpa fase -> detail rc=0", rec["token"] == "DONE"
                and rec["phase"] == "" and rec["detail"] == "rc=0")
    ok &= check("parse: sampah -> None", pw.parse_line("bukan log") is None
                and pw.parse_line("") is None)
    return ok


def test_filters_and_done():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        p, w, out, _c = make(td)
        append(p, line("START", "bring-up", "batas 120s"), line("ALIVE", "bring-up", "15s/120s"),
               line("END", "bring-up", "ok 20s"), line("START", "install+phpstan"),
               line("END", "install+phpstan", "timeout 600s"),
               line("START", "lock-wait:firefox"), line("END", "lock-wait:firefox", "ok 1s"))
        done = w.poll()
        text = "\n".join(out)
        ok &= check("START dicetak, ALIVE & END ok diam",
                    "START bring-up" in text and "ALIVE" not in text and "ok 20s" not in text)
        ok &= check("END non-ok (timeout) dicetak", "END install+phpstan timeout 600s" in text)
        ok &= check("START/END lockstep diam", "lock-wait" not in text)
        ok &= check("belum DONE -> belum selesai", done is False)
        append(p, line("DONE", "", "rc=1"))
        ok &= check("DONE -> selesai", w.poll() is True and "DONE rc=1" in out[-1])
        ok &= check("ALL-DONE meringkas rc tiap log",
                    w.summary() == "ALL-DONE mod-flashlight-9.1=rc=1")
    return ok


def test_slow_rules():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        p, w, out, _c = make(td)
        append(p, line("START", "wait-healthy"), line("SLOW", "wait-healthy", "190s"),
               line("SLOW", "wait-healthy", "205s"), line("SLOW", "wait-slots", "999s"))
        w.poll()
        slows = [x for x in out if " SLOW " in x]
        ok &= check("SLOW sekali per fase; fase tunggu tak pernah SLOW",
                    len(slows) == 1 and "wait-healthy" in slows[0])
        out.clear()
        append(p, line("START", "browser:firefox"), line("START", "lock-wait:firefox"),
               line("SLOW", "browser:firefox", "200s"))
        w.poll()
        ok &= check("SLOW browser:<engine> ditahan selagi lock-wait engine itu terbuka",
                    not [x for x in out if "SLOW" in x])
        append(p, line("SLOW", "browser:chromium", "200s"))
        w.poll()
        ok &= check("SLOW browser engine lain (tanpa lockstep terbuka) dicetak",
                    [x for x in out if "SLOW browser:chromium" in x])
        append(p, line("END", "lock-wait:firefox", "ok 300s"))
        w.poll()
        ok &= check("lockstep engine selesai, browser masih jalan -> SLOW yang ditahan dicetak",
                    [x for x in out if "SLOW browser:firefox" in x])
    return ok


def test_stall_and_resume():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        p, w, out, clock = make(td, stall=180)
        append(p, line("START", "bring-up"))
        w.poll()
        clock.t += 179
        w.poll()
        ok &= check("sunyi < ambang -> tanpa STALL", not [x for x in out if "STALL" in x])
        clock.t += 2
        w.poll()
        w.poll()
        stalls = [x for x in out if "STALL" in x]
        ok &= check("sunyi >= ambang tanpa DONE -> STALL sekali, menyebut fase & --stop-job",
                    len(stalls) == 1 and "bring-up" in stalls[0]
                    and "--stop-job mod-flashlight-1002-a3f9" in stalls[0])
        append(p, line("ALIVE", "bring-up", "200s"))
        w.poll()
        ok &= check("baris baru sesudah STALL -> RESUMED", "RESUMED" in out[-1])
    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "m-flashlight-8.1.progress.log"
        b = Path(td) / "m-flashlight-9.1.progress.log"
        a.write_text("")
        b.write_text("")
        out, clock = [], Clock()
        w = pw.Watcher([(a, "a"), (b, "b")], out=out.append, clock=clock, stall=180)
        for _ in range(5):
            append(a, line("ALIVE", "install+phpstan"))
            clock.t += 60
            w.poll()
        ok &= check("log antre (belum ada baris) tak STALL selama log lain bergerak",
                    not [x for x in out if "STALL" in x])
        clock.t += 200
        w.poll()
        ok &= check("semua sunyi -> log antre ikut STALL ('belum ada baris run ini')",
                    any("[b] STALL" in x and "belum ada baris" in x for x in out))
    return ok


def test_freshness():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        old = datetime.now() - timedelta(minutes=10)
        p, w, out, _c = make(td, lines=[line("START", "bring-up", ts=old, job="old-job-1"),
                                        line("DONE", "", "rc=0", ts=old, job="old-job-1")],
                             since=datetime.now() - timedelta(seconds=60))
        ok &= check("DONE run LAMA (sebelum --lookback) tak dihitung", w.poll() is False
                    and not out)
        append(p, line("START", "bring-up", job="new-job-2"), line("DONE", "", "rc=0",
                                                                   job="old-job-1"))
        w.poll()
        ok &= check("log mengunci Job ID baris segar pertama; DONE job lain diabaikan",
                    w.logs[0].job == "new-job-2" and w.all_done() is False)
        # log dikosongkan (run baru) -> diikuti ulang dari awal
        p.write_text(line("START", "pull", job="third-job-3") + "\n", encoding="utf-8")
        w.poll()
        ok &= check("log dikosongkan -> kunci job lepas, diikuti dari awal",
                    w.logs[0].job == "third-job-3" and "START pull" in out[-1])
        p.write_text("".join(line("START", f"phase{i}", job="fourth-job-4") + "\n"
                             for i in range(40)), encoding="utf-8")
        w.poll()
        ok &= check("log dikosongkan lalu tumbuh melewati offset lama -> tetap terdeteksi",
                    w.logs[0].job == "fourth-job-4" and "START phase0" in "\n".join(out))
    with tempfile.TemporaryDirectory() as td:
        old = datetime.now() - timedelta(minutes=10)
        p, w, out, _c = make(td, lines=[line("START", "bring-up", ts=old, job="want-1"),
                                        line("DONE", "", "rc=3", ts=old, job="want-1")],
                             job="want-1")
        ok &= check("--job: baris job itu dihitung berapa pun umurnya", w.poll() is True)
    return ok


def test_cli():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod = Path(td) / "mymod"
        mod.mkdir()
        rep = Path(td) / "rep"
        rep.mkdir()
        log = rep / "mymod-scenario-8.1.progress.log"

        def writer():
            time.sleep(0.5)
            append(log, line("START", "scenario"))
            time.sleep(0.3)
            append(log, line("DONE", "", "rc=0"))

        log.write_text("")
        t = threading.Thread(target=writer)
        t.start()
        r = subprocess.run([sys.executable, str(SCRIPT), "--reports-dir", str(rep), "--module",
                            str(mod), "--layers", "scenario", "--versions", "8.1", "--poll",
                            "0.1", "--timeout", "20"], capture_output=True, text=True)
        t.join()
        ok &= check("CLI: nama log diturunkan, START & DONE tercetak, ALL-DONE, exit 0",
                    r.returncode == 0 and "START scenario" in r.stdout
                    and "ALL-DONE scenario@8.1=rc=0" in r.stdout)
        r = subprocess.run([sys.executable, str(SCRIPT), str(log), "--once"],
                           capture_output=True, text=True)
        ok &= check("--once: status satu baris per log, exit 0",
                    r.returncode == 0 and "DONE rc=0" in r.stdout)
        r = subprocess.run([sys.executable, str(SCRIPT), str(rep / "nope.progress.log"),
                            "--poll", "0.1", "--timeout", "0.5"], capture_output=True, text=True)
        ok &= check("--timeout lewat -> exit 3", r.returncode == 3 and "TIMEOUT" in r.stdout)
        r = subprocess.run([sys.executable, str(SCRIPT), "--reports-dir", str(rep)],
                           capture_output=True, text=True)
        ok &= check("flag turunan tak lengkap -> exit 2", r.returncode == 2)
        r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
        ok &= check("tanpa log -> exit 2", r.returncode == 2)
        r = subprocess.run([sys.executable, str(SCRIPT), "--reports-dir", str(rep), "--module",
                            str(mod), "--layers", "static", "--versions", "8.1"],
                           capture_output=True, text=True)
        ok &= check("lapis tak dikenal -> exit 2", r.returncode == 2)
    return ok


def test_derived_name_matches_run_layer():
    pf = pw._run_layer_progress_file()
    with tempfile.TemporaryDirectory() as td:
        got = pw.derive_logs(td, td, ["flashlight"], ["9.1"])
        return check("nama log = ps-run-layer.progress_file",
                     got == [(pf(td, td, "flashlight", "9.1"), "flashlight@9.1")])


def test_shards_followed():
    """Baris `SHARDS n <log>,…` (ps-run-layer, Lapis 5 dibagi): log shard ikut dipantau dgn job
    yang sama; ALL-DONE baru sesudah log versi DAN tiap shard DONE. Isi lama log shard dari job
    lain tak terhitung."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        s1 = Path(td) / "mod-scenario-9.1-s1.progress.log"
        s2 = Path(td) / "mod-scenario-9.1-s2.progress.log"
        s2.write_text(line("DONE", "", "rc=0", job="mod-old-0000-ffff") + "\n", encoding="utf-8")
        p, w, out, _c = make(td, job="mod-flashlight-1002-a3f9")
        append(p, line("SHARDS", "3", f"{s1},{s2}"), line("START", "bring-up"))
        w.poll()
        ok &= check("SHARDS: dicetak, dua log shard ditambahkan",
                    any("SHARDS 3" in x for x in out) and len(w.logs) == 3)
        append(p, line("DONE", "", "rc=0"))
        append(s1, line("DONE", "", "rc=0"))
        ok &= check("versi + shard 1 DONE, shard 2 baru punya DONE job lama -> belum selesai",
                    w.poll() is False)
        append(s2, line("DONE", "", "rc=1"))
        ok &= check("semua DONE -> selesai, ALL-DONE menyebut tiap shard",
                    w.poll() is True and "mod-scenario-9.1-s2=rc=1" in w.summary())
    return ok


def test_repeat_condensed():
    """Fase berulang `scenario` (Lapis 5): hanya START pertama, satu baris tiap 25 selesai, END
    bukan-ok tetap dicetak, DONE menyebut jumlahnya — bukan satu notifikasi per skenario."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        p, w, out, _c = make(td, name="mod-scenario-9.1.progress.log")
        lines = []
        for i in range(60):
            lines.append(line("START", "scenario", f"batas 600s s{i:02d}"))
            lines.append(line("END", "scenario", "timeout 600s" if i == 30 else "ok 12s"))
        append(p, *lines, line("DONE", "", "rc=1"))
        w.poll()
        text = "\n".join(out)
        ok &= check("START skenario hanya yang pertama", text.count("START scenario") == 1)
        ok &= check("ringkasan tiap 25: 25 & 50", "25 scenario selesai" in text
                    and "50 scenario selesai" in text and "75 scenario" not in text)
        ok &= check("END bukan-ok tetap dicetak", "END scenario timeout 600s" in text)
        ok &= check("DONE menyebut jumlah item", "DONE rc=1 (60 scenario)" in text)
        ok &= check("total baris kecil (bukan 60+)", len(out) <= 6)
    return ok


def main():
    results = [f() for f in (test_parse_line, test_filters_and_done, test_slow_rules,
                             test_stall_and_resume, test_freshness, test_cli,
                             test_derived_name_matches_run_layer, test_shards_followed,
                             test_repeat_condensed)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
