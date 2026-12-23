#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Kerja paralel atas SATU module: beberapa sesi psm-develop, tiap sesi satu fungsi di worktree
git sendiri, lalu digabung tanpa menyunting file rencana, konteks, atau nomor versi dengan tangan.

Kenapa: semua yang ditulis psm untuk satu module tunggal dan tanpa kunci (source,
.psm-develop-plan.md/.json, konteks module, bukti validate). Dua sesi di satu checkout saling
menimpa. Dengan worktree tiap sesi terisolasi, dan tabrakannya pindah ke saat merge, di empat
tempat yang jawabannya pasti. Skrip ini memegang keempatnya; konflik kode sungguhan tetap milik
model dan pengguna. Aturan pakainya: references/parallel.md.

Tiga subperintah:

  start <module-path> --name <slug> [--base <ref>] [--dir <path>] [--allow-dirty] [--dry-run]
      Buat worktree + branch `psm/<module>/<slug>` dari <ref> (default HEAD) di folder saudara
      repo, dan salin setelan pribadi yang tak ikut git (`_bmad/custom/*.user.toml`). Menolak
      bila module punya perubahan belum di-commit (worktree baru lahir dari isi ter-commit),
      kecuali --allow-dirty.
      Keluaran: {"status": "created", "worktree", "branch", "module_path", "copied", "next"}

  check <module-path>
      Bandingkan rencana module ini dengan rencana module yang sama di worktree lain. Item
      "sedang dikerjakan" di satu worktree = item .psm-develop-plan.json yang baru atau berubah
      terhadap leluhur bersama kedua branch. Tumpang-tindih = dua item sedang dikerjakan (satu
      di sini, satu di sana) yang menyentuh file, tabel, class, atau hook yang sama, atau
      bernama fungsi sama.
      Keluaran: {"module", "worktree", "branch", "in_flight", "others": [{"worktree", "branch",
      "plan_found", "in_flight", "overlaps": [{"kind", "key", "ours", "theirs"}]}], "overlap"}

  merge <module-path> [--renumber auto|ours|theirs] [--mainline <ref>] [--dry-run]
      Dijalankan saat `git merge` / `git rebase` berhenti karena konflik. Menyelesaikan:
      - .psm-develop-plan.md   : per seksi `## <judul>`; seksi kedua sisi dipertahankan;
        `verify_attempts: N` di pembuka = yang terbesar.
      - .psm-develop-plan.json : per item `function`; `verify_attempts` = yang terbesar.
      - .memlog.md             : entri kedua sisi dipertahankan.
      - konteks module (_bmad/psm/memory/projects/<module>.md): lewat
        `ps-module-context.py merge` (jurnal & keputusan digabung, fakta per kunci).
      - upgrade/upgrade-<v>.php yang dibuat kedua branch dengan nomor sama: sisi yang masuk
        belakangan dinomori ke versi patch berikutnya (nama file, nama fungsi
        `upgrade_module_<v>`, `$this->version`, `config.xml`).
      - file utama yang bentrok HANYA di baris `$this->version`: versi tertinggi dipakai.
      Yang tak punya satu jawaban benar ditinggalkan dan dilaporkan: seksi/item yang diubah
      kedua sisi (.md diberi penanda konflik hanya di seksi itu), dua nilai multistore yang
      berlawanan, dan tiap konflik kode lain (`remaining`).
      "Sisi yang masuk belakangan" (--renumber auto): sisi yang BUKAN bagian garis utama
      (--mainline, default origin/HEAD, lalu main, lalu master). Menggabung branch ke garis
      utama atau me-rebase branch ke atasnya -> sisi mereka; menarik garis utama ke branch ->
      sisi kita.
      Keluaran: {"status": "resolved"|"partial"|"nothing_to_resolve", "resolved": [path],
      "unresolved": [{"path", "why"}], "remaining": [path], "renumbered": {...}|null,
      "version": str|null, "notes": [str]}

Exit: 0 beres (start dibuat / check tanpa tumpang-tindih / merge tanpa sisa); 1 ada yang perlu
keputusan (module kotor, tumpang-tindih, konflik tersisa); 2 input salah atau bukan repo git.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLAN_MD = ".psm-develop-plan.md"
PLAN_JSON = ".psm-develop-plan.json"
MEMLOG = ".memlog.md"
RESOURCE_KINDS = (("insert_files", "file"), ("add_tables", "table"),
                  ("add_classes", "class"), ("add_hooks", "hook"))
VERSION_RE = re.compile(r"(\$this->version\s*=\s*['\"])([0-9]+(?:\.[0-9]+)*)(['\"])")
CONFIG_VERSION_RE = re.compile(r"(<version>\s*<!\[CDATA\[)([0-9]+(?:\.[0-9]+)*)(\]\]>\s*</version>)")
UPGRADE_RE = re.compile(r"^upgrade-([0-9]+(?:\.[0-9]+)*)\.php$")
H2_RE = re.compile(r"^## (.+?)\s*$")
ATTEMPTS_RE = re.compile(r"^(\s*verify_attempts:\s*)(\d+)(\s*)$")
CONTEXT_SCRIPT = (Path(__file__).resolve().parents[2] / "psm-module-context" / "scripts"
                  / "ps-module-context.py")


class Fail(Exception):
    """Input salah / bukan repo git — exit 2."""


def git(cwd, *args, ok=(0,)):
    cp = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if ok is not None and cp.returncode not in ok:
        raise Fail(f"git {' '.join(args)}: {cp.stderr.strip() or cp.stdout.strip()}")
    return cp


def locate(module_path):
    """(root repo, path module relatif POSIX, nama module)."""
    module = Path(module_path).resolve()
    if not module.is_dir():
        raise Fail(f"bukan folder: {module}")
    cp = git(module, "rev-parse", "--show-toplevel", ok=None)
    if cp.returncode != 0:
        raise Fail(f"{module} bukan di dalam repo git — kerja paralel butuh git")
    root = Path(cp.stdout.strip()).resolve()
    return root, module.relative_to(root).as_posix(), module.name


def vkey(version):
    return tuple(int(x) for x in version.split("."))


def bump_patch(version):
    parts = [int(x) for x in version.split(".")]
    parts[-1] += 1
    return ".".join(str(x) for x in parts)


def emit(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


# --- start -------------------------------------------------------------------

def cmd_start(args):
    root, rel, name = locate(args.module_path)
    slug = args.name.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise Fail(f"--name '{args.name}' tak sah (huruf kecil, angka, tanda hubung)")
    branch = f"psm/{name}/{slug}"
    target = Path(args.dir).resolve() if args.dir else root.parent / f"{root.name}-{name}-{slug}"
    if target.exists():
        raise Fail(f"{target} sudah ada")
    if git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", ok=None).returncode == 0:
        raise Fail(f"branch {branch} sudah ada")
    base = args.base or "HEAD"
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", ok=None).returncode != 0:
        raise Fail(f"--base {base} bukan commit")
    dirty = [ln[3:] for ln in git(root, "status", "--porcelain", "--", rel).stdout.splitlines()]
    user_files = sorted((root / "_bmad" / "custom").glob("*.user.toml"))
    out = {"worktree": str(target), "branch": branch, "base": base,
           "module_path": str(target / rel), "dirty": dirty,
           "copied": [p.relative_to(root).as_posix() for p in user_files],
           "next": f"buka sesi baru di {target}, lalu jalankan psm-develop atas {rel}"}
    if dirty and not args.allow_dirty:
        emit({"status": "dirty", **out, "copied": [],
              "why": "module punya perubahan belum di-commit; worktree baru lahir dari isi "
                     "ter-commit, jadi perubahan itu tak ikut. Commit dulu, atau --allow-dirty"})
        return 1
    if args.dry_run:
        emit({"status": "dry-run", **out})
        return 0
    git(root, "worktree", "add", "-b", branch, str(target), base)
    for src in user_files:  # setelan pribadi (bahasa percakapan) di-gitignore: tak ikut worktree
        dst = target / src.relative_to(root)
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    emit({"status": "created", **out})
    return 0


# --- check -------------------------------------------------------------------

def worktrees(root):
    out, cur = [], {}
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines() + [""]:
        if not line:
            if cur.get("worktree"):
                out.append(cur)
            cur = {}
        elif " " in line:
            key, val = line.split(" ", 1)
            cur[key] = val
    return out


def plan_items(text):
    """{function: item} dari teks .psm-develop-plan.json; teks rusak/kosong -> {}."""
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    return {str(it.get("function")): it for it in items or []
            if isinstance(it, dict) and it.get("function")}


def in_flight(current, base):
    return {fn: it for fn, it in current.items() if base.get(fn) != it}


def resources(item):
    return {(kind, str(v)) for field, kind in RESOURCE_KINDS for v in item.get(field) or []}


def cmd_check(args):
    root, rel, name = locate(args.module_path)
    head = git(root, "rev-parse", "HEAD").stdout.strip()
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    plan_path = root / rel / PLAN_JSON
    ours_now = plan_items(plan_path.read_text(encoding="utf-8", errors="replace")
                          if plan_path.is_file() else "")
    others, any_overlap = [], False
    ours_flight_all = {}
    for wt in worktrees(root):
        wt_root = Path(wt["worktree"]).resolve()
        if wt_root == root or "HEAD" not in wt:
            continue
        their_plan = wt_root / rel / PLAN_JSON
        entry = {"worktree": str(wt_root),
                 "branch": (wt.get("branch") or "detached").replace("refs/heads/", ""),
                 "plan_found": their_plan.is_file(), "in_flight": [], "overlaps": []}
        if their_plan.is_file():
            mb = git(root, "merge-base", head, wt["HEAD"], ok=None)
            base_text = ""
            if mb.returncode == 0:
                base_text = git(root, "show", f"{mb.stdout.strip()}:{rel}/{PLAN_JSON}", ok=None).stdout
            base = plan_items(base_text)
            ours = in_flight(ours_now, base)
            theirs = in_flight(plan_items(their_plan.read_text(encoding="utf-8", errors="replace")), base)
            ours_flight_all.update(ours)
            entry["in_flight"] = sorted(theirs)
            for ofn, oit in ours.items():
                for tfn, tit in theirs.items():
                    if ofn == tfn:
                        entry["overlaps"].append({"kind": "function", "key": ofn,
                                                  "ours": ofn, "theirs": tfn})
                    for kind, key in sorted(resources(oit) & resources(tit)):
                        entry["overlaps"].append({"kind": kind, "key": key,
                                                  "ours": ofn, "theirs": tfn})
            any_overlap = any_overlap or bool(entry["overlaps"])
        others.append(entry)
    emit({"module": name, "worktree": str(root), "branch": branch,
          "plan_found": plan_path.is_file(), "in_flight": sorted(ours_flight_all),
          "others": others, "overlap": any_overlap})
    return 1 if any_overlap else 0


# --- merge: potongan murni ---------------------------------------------------

def merge_keyed(base, ours, theirs):
    """Gabung tiga arah dict berurutan -> (hasil, kunci yang diubah kedua sisi secara berbeda).
    Untuk kunci itu hasil memuat pasangan ('conflict', ours, theirs)."""
    result, clashes = {}, []
    for key in list(ours) + [k for k in theirs if k not in ours]:
        b, o, t = base.get(key), ours.get(key), theirs.get(key)
        if o is not None and t is not None:
            if o == t or t == b:
                result[key] = o
            elif o == b:
                result[key] = t
            else:
                result[key] = ("conflict", o, t)
                clashes.append(key)
        elif o is not None:
            if not (b is not None and o == b):  # dihapus sisi mereka, tak kita ubah -> hilang
                result[key] = o
        elif not (b is not None and t == b):
            result[key] = t
    return result, clashes


def merge_lines(base, ours, theirs):
    """Gabung tiga arah baris log: sisi kita, lalu baris baru sisi mereka."""
    base_set, ours_set, theirs_set = set(base), set(ours), set(theirs)
    out = [ln for ln in ours if not (ln in base_set and ln not in theirs_set and ln.strip())]
    seen = set(out)
    for ln in theirs:
        if ln.strip() and ln not in seen and not (ln in base_set and ln not in ours_set):
            out.append(ln)
            seen.add(ln)
    return out


def split_plan_md(text):
    """(preamble, {judul: [baris isi]}) per batas '## '. Judul dobel diberi akhiran agar tak hilang."""
    pre, sections, current = [], {}, None
    for line in (text or "").splitlines():
        m = H2_RE.match(line)
        if m:
            current = m.group(1)
            n = 2
            while current in sections:
                current = f"{m.group(1)} ({n})"
                n += 1
            sections[current] = [line]
        elif current is None:
            pre.append(line)
        else:
            sections[current].append(line)
    # Baris kosong di ujung hanya pemisah: seksi terakhir tak punya, seksi di tengah punya. Tanpa
    # dipangkas, seksi yang sama terbaca "berubah" begitu ada seksi baru di belakangnya.
    for block in (pre, *sections.values()):
        while block and not block[-1].strip():
            block.pop()
    return pre, sections


def conflict_block(ours, theirs):
    return ["<<<<<<< ours", *ours, "=======", *theirs, ">>>>>>> theirs"]


def merge_plan_md(base, ours, theirs):
    """-> (teks, [bagian tak terselesaikan])."""
    (bp, bs), (op, osec), (tp, ts) = split_plan_md(base), split_plan_md(ours), split_plan_md(theirs)
    unresolved = []
    if op == tp or tp == bp:
        pre = op
    elif op == bp:
        pre = tp
    else:
        # Dua branch menaikkan `verify_attempts` masing-masing: cap rancang-ulang memakai yang
        # terbesar. Bila hanya itu bedanya, pembuka selesai tanpa tangan.
        counts = [int(m.group(2)) for ln in op + tp for m in [ATTEMPTS_RE.match(ln)] if m]
        top = str(max(counts)) if counts else ""
        norm = [[ATTEMPTS_RE.sub(lambda m: m.group(1) + top + m.group(3), ln) for ln in side]
                for side in (op, tp)]
        if counts and norm[0] == norm[1]:
            pre = norm[0]
        else:
            pre = conflict_block(op, tp)
            unresolved.append("pembuka (sebelum '##' pertama)")
    merged, clashes = merge_keyed(bs, osec, ts)
    lines = list(pre)
    for key, val in merged.items():
        if lines and lines[-1].strip():
            lines.append("")
        if isinstance(val, tuple):
            # Judul sama di kedua sisi: penanda konflik hanya membungkus isi seksi itu.
            lines += [val[1][0], *conflict_block(val[1][1:], val[2][1:])]
        else:
            lines += val
    unresolved += [f"seksi '## {k}'" for k in clashes]
    return "\n".join(lines).rstrip("\n") + "\n", unresolved


def merge_plan_json(base, ours, theirs):
    """-> (teks, [bagian tak terselesaikan]). Item yang diubah kedua sisi: versi kita dipakai."""
    def load(text):
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    b, o, t = load(base), load(ours), load(theirs)
    if o is None or t is None:
        return None, ["JSON salah satu sisi tak terbaca"]
    b = b or {}
    unresolved = []
    items, _ = merge_keyed(plan_items(json.dumps(b)), plan_items(json.dumps(o)),
                           plan_items(json.dumps(t)))
    out_items = []
    for fn, val in items.items():
        if isinstance(val, tuple):
            unresolved.append(f"item '{fn}' diubah kedua sisi (versi kita dipakai)")
            val = val[1]
        out_items.append(val)
    result = {}
    for key in list(o) + [k for k in t if k not in o]:
        if key == "items":
            result[key] = out_items
            continue
        bv, ov, tv = b.get(key), o.get(key), t.get(key)
        if key in o and key in t:
            if ov == tv or tv == bv:
                result[key] = ov
            elif ov == bv:
                result[key] = tv
            elif key == "verify_attempts" and isinstance(ov, int) and isinstance(tv, int):
                result[key] = max(ov, tv)  # cap rancang-ulang: yang terbesar, tak pernah mundur
            else:
                result[key] = ov
                unresolved.append(f"kunci '{key}' diubah kedua sisi (versi kita dipakai)")
        else:
            result[key] = ov if key in o else tv
    if "items" not in result:
        result["items"] = out_items
    return json.dumps(result, indent=2, ensure_ascii=False) + "\n", unresolved


def merge_memlog(base, ours, theirs):
    def split(text):
        lines = (text or "").splitlines()
        if lines and lines[0].strip() == "---" and "---" in [x.strip() for x in lines[1:]]:
            end = [x.strip() for x in lines[1:]].index("---") + 1
            return lines[:end + 1], lines[end + 1:]
        return [], lines

    bb, (oh, ob), (th, tb) = split(base)[1], split(ours), split(theirs)
    head = oh or th
    stamp = max((ln for ln in oh + th if ln.startswith("updated:")), default=None)
    if stamp:
        head = [stamp if ln.startswith("updated:") else ln for ln in head]
    return "\n".join(head + merge_lines(bb, ob, tb)).rstrip("\n") + "\n"


def version_of(text):
    m = VERSION_RE.search(text or "")
    return m.group(2) if m else None


def set_version(text, version, pattern=VERSION_RE):
    return pattern.sub(lambda m: m.group(1) + version + m.group(3), text, count=1)


# --- merge: git ----------------------------------------------------------------

def stage(root, n, path):
    cp = git(root, "show", f":{n}:{path}", ok=None)
    return cp.stdout if cp.returncode == 0 else None


def side_to_renumber(root, choice, mainline):
    """'ours' | 'theirs' + catatan. Sisi yang BUKAN bagian garis utama dinomori ulang."""
    if choice in ("ours", "theirs"):
        return choice, f"sisi yang dinomori ulang ditetapkan --renumber {choice}"
    theirs = None
    for ref in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD"):
        cp = git(root, "rev-parse", "--verify", "--quiet", ref, ok=None)
        if cp.returncode == 0:
            theirs = cp.stdout.strip()
            break
    candidates = [mainline] if mainline else []
    if not candidates:
        cp = git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", ok=None)
        candidates = ([cp.stdout.strip()] if cp.returncode == 0 else []) + ["main", "master"]
    main = next((c for c in candidates
                 if git(root, "rev-parse", "--verify", "--quiet", f"{c}^{{commit}}", ok=None).returncode == 0),
                None)
    if not theirs or not main:
        return "theirs", ("garis utama tak dikenali — sisi mereka dinomori ulang; "
                          "bila keliru ulangi dengan --renumber ours atau --mainline <ref>")

    def on_main(commit):
        return git(root, "merge-base", "--is-ancestor", commit, main, ok=None).returncode == 0

    if on_main(theirs) and not on_main("HEAD"):
        return "ours", f"sisi mereka bagian dari {main}: sisi kita yang dinomori ulang"
    return "theirs", f"garis utama = {main}: sisi mereka yang dinomori ulang"


def cmd_merge(args):
    root, rel, name = locate(args.module_path)
    unmerged = [p for p in git(root, "diff", "--name-only", "--diff-filter=U").stdout.splitlines() if p]
    report = {"status": "nothing_to_resolve", "resolved": [], "unresolved": [], "remaining": [],
              "renumbered": None, "version": None, "notes": []}
    if not unmerged:
        emit(report)
        return 0
    writes, adds = {}, []          # path -> teks ; path yang di-`git add`
    main_file = f"{rel}/{name}.php"
    context_suffix = f"_bmad/psm/memory/projects/{name}.md"
    upgrade_prefix = f"{rel}/upgrade/"
    final_version = None

    def done(path, text):
        writes[path] = text
        adds.append(path)
        report["resolved"].append(path)

    def left(path, text, why):
        if text is not None:
            writes[path] = text
        report["unresolved"].append({"path": path, "why": why})

    for path in unmerged:
        b, o, t = stage(root, 1, path), stage(root, 2, path), stage(root, 3, path)
        upgrade = UPGRADE_RE.match(path[len(upgrade_prefix):]) if path.startswith(upgrade_prefix) else None
        if o is None or t is None:  # dihapus di satu sisi: bukan urusan skrip ini
            report["remaining"].append(path)
        elif path == f"{rel}/{PLAN_MD}":
            text, bad = merge_plan_md(b, o, t)
            (left(path, text, "; ".join(bad)) if bad else done(path, text))
        elif path == f"{rel}/{PLAN_JSON}":
            text, bad = merge_plan_json(b, o, t)
            (left(path, text, "; ".join(bad)) if bad else done(path, text))
        elif path == f"{rel}/{MEMLOG}":
            done(path, merge_memlog(b, o, t))
        elif path == context_suffix or path.endswith("/" + context_suffix):
            with tempfile.TemporaryDirectory(prefix="psm-merge-") as td:
                files = {}
                for tag, text in (("base", b), ("ours", o), ("theirs", t)):
                    if text is not None:
                        files[tag] = Path(td) / f"{tag}.md"
                        files[tag].write_text(text, encoding="utf-8")
                out = Path(td) / "out.md"
                cp = subprocess.run([sys.executable, str(CONTEXT_SCRIPT), "merge", "--base",
                                     str(files["base"]) if "base" in files else "-", "--ours",
                                     str(files["ours"]), "--theirs", str(files["theirs"]),
                                     "-o", str(out)], capture_output=True, text=True)
                merged = out.read_text(encoding="utf-8") if out.is_file() else None
            try:
                info = json.loads(cp.stdout) if cp.stdout.strip() else {}
            except ValueError:
                info = {}
            if cp.returncode == 0 and merged is not None:
                done(path, merged)
                if info.get("fact_conflicts"):
                    report["notes"].append(f"{path}: {len(info['fact_conflicts'])} fakta diubah kedua "
                                           "sisi ('sejak' terbaru dipakai) — reconcile akan memeriksanya")
            elif cp.returncode == 1 and merged is not None:
                left(path, merged, "kedua branch mencatat nilai multistore berbeda — tanyakan ke "
                                   "pengguna, tulis lewat ps-module-context.py multistore-set, lalu git add")
            else:
                left(path, None, f"ps-module-context.py merge gagal: {cp.stderr.strip()}")
        elif upgrade and b is None:
            old = upgrade.group(1)
            side, note = side_to_renumber(root, args.renumber, args.mainline)
            keep, move = (t, o) if side == "ours" else (o, t)
            known = [old] + [m.group(1) for p in (root / rel / "upgrade").glob("upgrade-*.php")
                             for m in [UPGRADE_RE.match(p.name)] if m]
            for text in (stage(root, 2, main_file), stage(root, 3, main_file),
                         (root / main_file).read_text(encoding="utf-8", errors="replace")
                         if (root / main_file).is_file() else None):
                if version_of(text):
                    known.append(version_of(text))
            new = bump_patch(max(known + ([final_version] if final_version else []), key=vkey))
            new_path = f"{upgrade_prefix}upgrade-{new}.php"
            moved = move.replace(f"upgrade_module_{old.replace('.', '_')}",
                                 f"upgrade_module_{new.replace('.', '_')}")
            done(path, keep)
            writes[new_path] = moved
            adds.append(new_path)
            final_version = new
            report["renumbered"] = {"from": old, "to": new, "side": side, "kept": path, "file": new_path}
            report["notes"].append(note)
            if f"upgrade_module_{new.replace('.', '_')}" not in moved:
                report["notes"].append(f"{new_path}: fungsi upgrade_module_{old.replace('.', '_')} tak "
                                       "ditemukan — namai fungsinya sendiri")
        else:
            report["remaining"].append(path)

    # Versi module: file utama yang bentrok hanya di baris versi, lalu versi hasil penomoran ulang.
    if main_file in report["remaining"]:
        o, t = stage(root, 2, main_file), stage(root, 3, main_file)
        vo, vt = version_of(o), version_of(t)
        if vo and vt and set_version(o, "0") == set_version(t, "0"):
            top = max([vo, vt] + ([final_version] if final_version else []), key=vkey)
            report["remaining"].remove(main_file)
            done(main_file, set_version(o, top))
            final_version = top
        elif final_version:
            report["notes"].append(f"{main_file} masih konflik: saat menyelesaikannya set "
                                   f"$this->version ke '{final_version}'")
    elif final_version and (root / main_file).is_file():
        text = (root / main_file).read_text(encoding="utf-8", errors="replace")
        cur = version_of(text)
        if cur and vkey(cur) < vkey(final_version):
            writes[main_file] = set_version(text, final_version)
            adds.append(main_file)
    config_xml = f"{rel}/config.xml"
    if final_version and config_xml not in unmerged and (root / config_xml).is_file():
        text = (root / config_xml).read_text(encoding="utf-8", errors="replace")
        m = CONFIG_VERSION_RE.search(text)
        if m and vkey(m.group(2)) < vkey(final_version):
            writes[config_xml] = set_version(text, final_version, CONFIG_VERSION_RE)
            adds.append(config_xml)
    report["version"] = final_version
    if report["renumbered"]:
        report["notes"].append("rencana, konteks module dan spec yang menyebut "
                               f"upgrade-{report['renumbered']['from']}.php milik sisi yang dinomori "
                               "ulang perlu disesuaikan (reconcile konteks akan menandainya)")
    report["status"] = "resolved" if not report["unresolved"] and not report["remaining"] else "partial"
    if not args.dry_run:
        for path, text in writes.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        if adds:
            git(root, "add", "--", *dict.fromkeys(adds))
    else:
        report["dry_run"] = True
    emit(report)
    return 0 if report["status"] == "resolved" else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kerja paralel atas satu module: worktree, cek "
                                 "tumpang-tindih, dan penggabung saat merge.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ps = sub.add_parser("start", help="buat worktree + branch untuk satu fungsi")
    ps.add_argument("module_path")
    ps.add_argument("--name", required=True, help="nama pendek fungsi (slug), jadi nama branch & folder")
    ps.add_argument("--base", help="commit awal (default HEAD)")
    ps.add_argument("--dir", help="folder worktree (default: <repo>-<module>-<slug> di sebelah repo)")
    ps.add_argument("--allow-dirty", action="store_true",
                    help="lanjut walau module punya perubahan belum di-commit")
    ps.add_argument("--dry-run", action="store_true")
    ps.set_defaults(func=cmd_start)
    pc = sub.add_parser("check", help="cek tumpang-tindih rencana dengan worktree lain")
    pc.add_argument("module_path")
    pc.set_defaults(func=cmd_check)
    pm = sub.add_parser("merge", help="selesaikan konflik file psm saat merge/rebase")
    pm.add_argument("module_path")
    pm.add_argument("--renumber", choices=("auto", "ours", "theirs"), default="auto",
                    help="sisi yang skrip upgrade-nya dinomori ulang bila nomornya bentrok")
    pm.add_argument("--mainline", help="ref garis utama untuk --renumber auto")
    pm.add_argument("--dry-run", action="store_true", help="hanya lapor, tak menulis & tak git add")
    pm.set_defaults(func=cmd_merge)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
