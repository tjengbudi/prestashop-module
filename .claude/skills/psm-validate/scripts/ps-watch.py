#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Pantau log kemajuan run Docker (Lapis 2/4/5) — blokir & cetak HANYA baris yang penting.

Pengganti membaca ekor log tiap 30-60 detik: satu proses mengikuti log kemajuan yang
ditulis `ps-run-layer.py` (`<reports>/<module>-<lapis>-<versi>.progress.log`) dan mencetak
satu baris per kejadian yang perlu diketahui orkestrator, lalu keluar begitu tiap log
punya `DONE`. Dirancang untuk monitor latar (mis. Claude Code: Monitor — tiap baris stdout
satu notifikasi); harness tanpa latar memakai `--once` (status sekali, lalu keluar).

Yang dicetak (format log & token: ps-flashlight-run.py > log kemajuan):
  - `START <fase>` — fase mulai (kecuali `lock-wait:*`/`barrier-wait:*`: per langkah lockstep,
    terlalu sering; `ALIVE` tak pernah dicetak). Fase berulang per item (`scenario`, Lapis 5):
    hanya item pertama, lalu `<n> scenario selesai` tiap 25 item; DONE menyebut jumlahnya;
  - `END <fase> <status>` hanya bila status bukan `ok` (timeout, error(...), gagal, port-bentrok,
    `<sub-fase>-failed`, …) — END ok tersirat dari START berikutnya;
  - `SLOW <fase>` — sekali per fase, KECUALI `SLOW browser:<engine>` selagi
    `lock-wait:<engine>`/`barrier-wait:<engine>` engine itu masih terbuka di log yang sama
    (fase luarnya ikut menghitung waktu tunggu; yang menunggu engine lain). Fase tunggu
    (`wait-slots`, `keeper-wait`, `idle`, `lock-wait:*`, `barrier-wait:*`) tak pernah SLOW;
  - `STALL` — tak ada baris baru `--stall` detik (default 180) tanpa `DONE`: diduga macet.
    Sekali per episode; `RESUMED` begitu baris baru datang. Log yang belum punya baris run ini
    (versi masih antre di `--jobs`) hanya STALL bila SEMUA log yang dipantau sunyi;
  - `DONE rc=…` per log, lalu satu baris `ALL-DONE <log>=<rc> …` dan exit 0.
  - `SHARDS <n> <log>,…` — Lapis 5 versi itu dibagi ke n container (ps-run-layer
    `--scenario-shards`): log shard yang disebut ikut dipantau sampai DONE.

Baris mana milik run ini: dengan `--job <id>` hanya baris `job=<id>` (Job ID unik per
pemanggilan; dicetak `JOB <id>` di stderr awal run) — boleh dimulai kapan pun. Tanpa
`--job`: baris bertimestamp >= saat watch mulai dikurangi `--lookback` detik (default 60),
dan tiap log mengunci Job ID baris segar pertamanya. Jalankan watch segera sesudah run
dimulai (giliran yang sama) atau beri `--job`; log yang dikosongkan (run baru) diikuti ulang.

Log: positional (path), dan/atau diturunkan dari `--reports-dir --module --layers --versions`
(atau `--cells` lapis e2e) — nama sama persis dgn ps-run-layer.progress_file.

Exit: 0 semua log DONE (`--once`: selalu 0 bila input sah); 2 error input; 3 `--timeout` lewat.
Hanya MEMBACA log: tak pernah menghentikan job (itu `ps-flashlight-run.py --stop-job <id>`,
atas izin Budi).
"""
import argparse
import importlib.util
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

_HERE = Path(__file__).resolve().parent
WAIT_PHASES = ("wait-slots", "keeper-wait", "idle")
LOCKSTEP_PREFIXES = ("lock-wait:", "barrier-wait:")
DEFAULT_STALL = 180
DEFAULT_LOOKBACK = 60
DEFAULT_POLL = 2.0
SUFFIX = ".progress.log"
# Fase yang berulang per item (Lapis 5: satu fase `scenario` per skenario — bankwire 185 per
# versi). Tiap START-nya satu notifikasi monitor tanpa kabar baru; yang dicetak: START item
# pertama, satu baris tiap REPEAT_EVERY item selesai, dan END bukan-`ok` / SLOW seperti biasa.
REPEAT_PHASES = ("scenario",)
REPEAT_EVERY = 25


def parse_line(raw):
    """Baris log kemajuan -> dict {ts, job, pid, run, v, token, phase, detail}, atau None.

    Format: `<iso> job=<id> pid=<pid> run=<id> v=<versi> <TOKEN> <fase> <detail>`; baris DONE
    tanpa fase (`DONE rc=0`). Field kosong tak pernah ditulis (progress_line), jadi kunci
    key=value dibaca sampai token pertama tanpa `=`.
    """
    parts = raw.strip().split(" ")
    if len(parts) < 2:
        return None
    try:
        ts = datetime.fromisoformat(parts[0])
    except ValueError:
        return None
    out = {"ts": ts, "job": None, "pid": None, "run": None, "v": None}
    i = 1
    while i < len(parts) and "=" in parts[i] and parts[i].split("=", 1)[0] in out:
        key, val = parts[i].split("=", 1)
        out[key] = val
        i += 1
    if i >= len(parts):
        return None
    token = parts[i]
    rest = parts[i + 1:]
    if token == "DONE":
        out.update(token=token, phase="", detail=" ".join(rest))
    else:
        out.update(token=token, phase=rest[0] if rest else "", detail=" ".join(rest[1:]))
    return out


def base_phase(name):
    return (name or "").split("#", 1)[0]


def is_wait_phase(name):
    b = base_phase(name)
    return b in WAIT_PHASES or b.startswith(LOCKSTEP_PREFIXES)


def is_lockstep(name):
    return base_phase(name).startswith(LOCKSTEP_PREFIXES)


def engine_of(name):
    b = base_phase(name)
    return b.split(":", 1)[1] if ":" in b else None


def end_status(detail):
    """Status baris END (`ok 12s`, `timeout 180s`, `error(X) 3s`) -> kata pertama."""
    return (detail or "").split(" ", 1)[0]


HEAD_BYTES = 64


def _head(path):
    """Awal file (<= HEAD_BYTES) — sidik run: log yang dikosongkan lalu diisi run baru."""
    try:
        with open(path, "rb") as f:
            return f.read(HEAD_BYTES)
    except OSError:
        return b""


class LogState:
    def __init__(self, path, label, job=None):
        self.path, self.label = Path(path), label
        self.fixed_job = job
        self.reset()

    def reset(self):
        self.offset, self.ino, self.buf, self.head = 0, None, "", b""
        self.job = self.fixed_job
        self.done = None          # detail DONE (rc=…) bila sudah
        self.seen = False         # ada baris segar run ini
        self.last_seen = None     # monotonic baris segar terakhir
        self.last = None          # baris segar terakhir (dict)
        self.open_phases = {}     # fase terbuka (START tanpa END) -> True
        self.slow_told = set()
        self.slow_held = {}       # SLOW browser yang ditahan selagi lockstep engine-nya terbuka
        self.stalled = False
        self.repeat_done = {}     # fase berulang -> jumlah item selesai


class Watcher:
    """Pengikut log — murni terhadap waktu: `clock` (monotonic) & `out` diinjeksi test."""

    def __init__(self, logs, *, job=None, since=None, stall=DEFAULT_STALL, out=print,
                 clock=time.monotonic):
        self.logs = [LogState(p, label, job) for p, label in logs]
        self.job, self.since, self.stall = job, since, stall
        self.out, self.clock = out, clock
        self.started = clock()

    # -- baca -------------------------------------------------------------------------------
    def poll(self):
        """Baca byte baru tiap log, proses barisnya, lalu nilai STALL. Return True bila selesai."""
        for st in self.logs:
            for raw in self._read_new(st):
                self.feed(st, raw)
        self.check_stall()
        return self.all_done()

    def _read_new(self, st):
        try:
            stat = os.stat(st.path)
        except OSError:
            return []
        head = _head(st.path)
        if st.ino is not None and (stat.st_ino != st.ino or stat.st_size < st.offset
                                   or (st.head and not head.startswith(st.head))):
            # Log dikosongkan / diganti: run baru (juga bila sudah tumbuh melewati offset lama —
            # awal file-nya berubah). Ikuti dari awal, lupakan kunci job lama (kecuali --job).
            st.reset()
        st.ino = stat.st_ino
        if len(head) > len(st.head):
            st.head = head
        if stat.st_size <= st.offset:
            return []
        try:
            with open(st.path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(st.offset)
                data = f.read()
                st.offset = f.tell()
        except OSError:
            return []
        data = st.buf + data
        lines = data.split("\n")
        st.buf = lines.pop()  # baris terakhir tanpa newline: tunggu sisanya
        return [ln for ln in lines if ln.strip()]

    # -- proses -----------------------------------------------------------------------------
    def fresh(self, st, rec):
        """Baris ini milik run yang dipantau?"""
        if st.job is not None:
            return rec["job"] == st.job
        if self.since is not None and rec["ts"] < self.since:
            return False
        st.job = rec["job"]  # kunci Job ID baris segar pertama
        return True

    def emit(self, st, rec, prefix=None):
        t = rec["ts"].strftime("%H:%M:%S") if rec else datetime.now().strftime("%H:%M:%S")
        head = prefix or rec["token"]
        body = " ".join(x for x in ((rec or {}).get("phase"), (rec or {}).get("detail")) if x)
        v = f" v={rec['v']}" if rec and rec.get("v") else ""
        self.out(f"{t} [{st.label}]{v} {head} {body}".rstrip())

    def feed(self, st, raw):
        rec = parse_line(raw)
        if rec is None or not self.fresh(st, rec):
            return
        now = self.clock()
        if st.stalled:
            st.stalled = False
            self.out(f"{rec['ts'].strftime('%H:%M:%S')} [{st.label}] RESUMED baris baru sesudah "
                     f"sunyi (fase {rec['phase'] or '-'})")
        st.seen, st.last_seen, st.last = True, now, rec
        tok, phase = rec["token"], rec["phase"]
        if tok == "START":
            st.open_phases[phase] = True
            repeat = base_phase(phase) in REPEAT_PHASES
            if not is_lockstep(phase) and not (repeat and st.repeat_done.get(phase, 0) > 0):
                self.emit(st, rec)
            if repeat:
                st.repeat_done.setdefault(phase, 0)
        elif tok == "END":
            st.open_phases.pop(phase, None)
            st.slow_told.discard(phase)
            if is_lockstep(phase):
                self._release_held(st, engine_of(phase))
            elif end_status(rec["detail"]) != "ok":
                self.emit(st, rec)
            if base_phase(phase) in REPEAT_PHASES:
                st.repeat_done[phase] = st.repeat_done.get(phase, 0) + 1
                if st.repeat_done[phase] % REPEAT_EVERY == 0:
                    t = rec["ts"].strftime("%H:%M:%S")
                    self.out(f"{t} [{st.label}] {st.repeat_done[phase]} {phase} selesai")
            st.slow_held.pop(phase, None)  # fase selesai: SLOW yang ditahan tak berarti lagi
        elif tok == "SLOW":
            if is_wait_phase(phase) or phase in st.slow_told:
                return
            eng = engine_of(phase)
            if base_phase(phase).startswith("browser:") and self._lockstep_open(st, eng):
                st.slow_held[phase] = rec
                return
            st.slow_told.add(phase)
            self.emit(st, rec)
        elif tok == "DONE":
            st.done = rec["detail"] or "rc=?"
            st.open_phases.clear()
            counts = "".join(f" ({n} {p})" for p, n in st.repeat_done.items() if n)
            self.emit(st, {**rec, "detail": (rec["detail"] or "") + counts})
        elif tok == "SHARDS":
            # Lapis 5 dibagi ke beberapa container: ps-run-layer menyebut log tiap shard di baris
            # pembuka log versi. Ikuti juga — ALL-DONE baru keluar sesudah tiap shard DONE.
            # Job dikunci ke job baris ini, jadi isi lama log shard (run lain) tak terhitung.
            known = {str(x.path) for x in self.logs}
            for path in [x for x in rec["detail"].split(",") if x]:
                if path not in known:
                    self.logs.append(LogState(path, label_of(path), st.job))
                    known.add(path)
            self.emit(st, rec)
        # ALIVE (dan token tak dikenal): diam — hanya menyegarkan last_seen.

    def _lockstep_open(self, st, engine):
        return any(is_lockstep(p) and engine_of(p) == engine for p in st.open_phases)

    def _release_held(self, st, engine):
        """Lockstep engine selesai: SLOW browser yang ditahan kini berarti — cetak sekali."""
        for phase in [p for p in st.slow_held if engine_of(p) == engine]:
            if self._lockstep_open(st, engine) or phase not in st.open_phases:
                continue
            rec = st.slow_held.pop(phase)
            st.slow_told.add(phase)
            self.emit(st, rec)

    # -- macet --------------------------------------------------------------------------------
    def check_stall(self):
        now = self.clock()
        pending = [st for st in self.logs if st.done is None]
        if not pending:
            return
        quiet_all = all(now - (st.last_seen if st.seen else self.started) >= self.stall
                        for st in pending)
        for st in pending:
            if st.stalled:
                continue
            if st.seen:
                idle = now - st.last_seen
                if idle < self.stall:
                    continue
                last = st.last
                where = f"fase {last['phase'] or '-'} ({last['token']})"
            else:
                idle = now - self.started
                if idle < self.stall or not quiet_all:
                    continue  # versi antre di --jobs: sunyi wajar selama log lain bergerak
                where = "belum ada baris run ini"
            st.stalled = True
            job = st.job or "<id dari baris JOB>"
            self.out(f"{datetime.now().strftime('%H:%M:%S')} [{st.label}] STALL sunyi "
                     f"{int(idle)}s tanpa DONE, {where} — diduga macet: laporkan ke Budi & "
                     f"tawarkan `ps-flashlight-run.py --stop-job {job}` (jangan hentikan sendiri)")

    def all_done(self):
        return all(st.done is not None for st in self.logs)

    def summary(self):
        return "ALL-DONE " + " ".join(f"{st.label}={st.done.replace(' ', '_')}"
                                      for st in self.logs)

    def status_lines(self):
        """`--once`: satu baris status per log (fase terakhir & umurnya)."""
        out = []
        for st in self.logs:
            if not st.seen:
                out.append(f"[{st.label}] belum ada baris run ini")
                continue
            last = st.last
            age = int((datetime.now() - last["ts"]).total_seconds())
            state = f"DONE {st.done}" if st.done else f"{last['token']} {last['phase']}".rstrip()
            out.append(f"[{st.label}] v={last['v'] or '-'} job={st.job} {state} "
                       f"({last['detail']}) baris terakhir {age}s lalu".replace(" ()", ""))
        return out


def _run_layer_progress_file():
    spec = importlib.util.spec_from_file_location("ps_run_layer", _HERE / "ps-run-layer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.progress_file


def _split(raw):
    return [x.strip() for x in str(raw or "").split(",") if x.strip()]


def derive_logs(reports_dir, module, layers, versions):
    """[(path, label)] — nama diturunkan pemiliknya (ps-run-layer.progress_file)."""
    pf = _run_layer_progress_file()
    out = []
    for layer in layers:
        for ver in versions:
            out.append((pf(reports_dir, module, layer, ver), f"{layer}@{ver}"))
    return out


def label_of(path):
    name = Path(path).name
    return name[:-len(SUFFIX)] if name.endswith(SUFFIX) else name


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pantau log kemajuan run Docker psm-validate; "
                                             "cetak hanya START, END non-ok, SLOW, STALL, DONE.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="*", help="Path log kemajuan (*.progress.log)")
    ap.add_argument("--reports-dir", help="Folder laporan (dengan --module/--layers/--versions)")
    ap.add_argument("--module", help="Path folder module")
    ap.add_argument("--layers", help="Lapis dipisah koma: flashlight,scenario,e2e")
    ap.add_argument("--versions", help="Versi dipisah koma")
    ap.add_argument("--cells", help="Alternatif --versions untuk lapis e2e: nilai --cells run-nya")
    ap.add_argument("--job", help="Job ID run (baris `JOB <id>` di stderr run): hanya baris "
                                  "job=<id> yang dihitung")
    ap.add_argument("--stall", type=int, default=DEFAULT_STALL,
                    help=f"Detik tanpa baris baru (tanpa DONE) = STALL (default {DEFAULT_STALL})")
    ap.add_argument("--lookback", type=int, default=DEFAULT_LOOKBACK,
                    help="Tanpa --job: baris segar = bertimestamp >= saat mulai - ini detik "
                         f"(default {DEFAULT_LOOKBACK})")
    ap.add_argument("--poll", type=float, default=DEFAULT_POLL, help="Detik antar baca log")
    ap.add_argument("--timeout", type=float, help="Berhenti (exit 3) sesudah ini detik")
    ap.add_argument("--once", action="store_true",
                    help="Baca sekali, cetak status tiap log (fase terakhir), keluar")
    args = ap.parse_args(argv)

    def err(msg):
        print(f"error: {msg}", file=sys.stderr)
        return 2

    logs = [(p, label_of(p)) for p in args.logs]
    derived = [args.reports_dir, args.module, args.layers]
    if any(derived) or args.versions or args.cells:
        if not all(derived) or not (args.versions or args.cells):
            return err("--reports-dir, --module, --layers dan --versions (atau --cells) "
                       "dipakai bersama")
        if args.versions and args.cells:
            return err("--versions dan --cells saling eksklusif")
        versions = (_split(args.versions) if args.versions
                    else [c.split(":", 1)[0] for c in _split(args.cells)])
        layers = _split(args.layers)
        bad = [x for x in layers if x not in ("flashlight", "scenario", "e2e")]
        if bad:
            return err(f"--layers tak dikenal: {', '.join(bad)} (flashlight|scenario|e2e)")
        if not Path(args.module).is_dir():
            return err(f"--module bukan folder: {args.module}")
        logs += derive_logs(args.reports_dir, args.module, layers, versions)
    if not logs:
        return err("tak ada log untuk dipantau — beri path, atau --reports-dir/--module/"
                   "--layers/--versions")
    if args.stall < 1 or args.poll <= 0:
        return err("--stall >= 1 dan --poll > 0")

    since = None if args.job else datetime.now() - timedelta(seconds=args.lookback)
    out = lambda line: print(line, flush=True)  # noqa: E731 — tiap baris = satu notifikasi
    w = Watcher(logs, job=args.job, since=since, stall=args.stall, out=out)
    if args.once:
        w.out = lambda _line: None
        w.poll()
        for line in w.status_lines():
            print(line, flush=True)
        return 0
    deadline = time.monotonic() + args.timeout if args.timeout else None
    try:
        while True:
            if w.poll():
                out(w.summary())
                return 0
            if deadline is not None and time.monotonic() >= deadline:
                out(f"TIMEOUT watch {int(args.timeout)}s — run belum selesai; pantau lagi")
                return 3
            time.sleep(args.poll)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
