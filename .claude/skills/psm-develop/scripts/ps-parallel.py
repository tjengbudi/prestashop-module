#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Kerja paralel atas SATU module: beberapa sesi psm-develop, tiap sesi satu fungsi (atau
fungsi-fungsi satu fase roadmap) di worktree git sendiri, lalu digabung tanpa menyunting file rencana, konteks, atau nomor versi dengan tangan.

Kenapa: semua yang ditulis psm untuk satu module tunggal dan tanpa kunci (source,
.psm-develop-plan.md/.json, konteks module, bukti validate). Dua sesi di satu checkout saling
menimpa. Dengan worktree tiap sesi terisolasi, dan tabrakannya pindah ke saat merge, di tempat
yang jawabannya pasti. Skrip ini memegang tempat-tempat itu; konflik kode sungguhan tetap milik
model dan pengguna. Aturan pakainya: references/parallel.md.

Fungsi milik tiap worktree paralel dicatat di config git branch-nya
(`branch.<branch>.psm-module`, `psm-function` — satu nilai per fungsi —, `psm-base`): terbaca dari worktree mana pun dan
hilang sendiri saat branch dihapus.

Tiga subperintah:

  start <module-path> --name <slug> [--function "<nama fungsi>"]... [--base <ref>] [--dir <path>]
        [--allow-dirty] [--over-limit] [--dry-run]
      Buat worktree + branch `psm/<module>/<slug>` dari <ref> (default HEAD) di folder saudara
      checkout utama, catat fungsi miliknya (default: --name; --function boleh diulang), dan
      salin setelan pribadi yang tak ikut git (`_bmad/custom/*.user.toml`,
      `.claude/settings.local.json`). Folder perkakas psm yang seluruhnya di-gitignore
      (.claude/skills, _bmad, ...) ikut disalin: tanpa itu psm tak bisa jalan di worktree.
      Berhenti (exit 1) dengan `status`:
        dirty              module atau konteks module punya perubahan belum di-commit (worktree
                           baru lahir dari isi ter-commit). --allow-dirty melewatinya.
        limit              sudah ada tiga worktree paralel yang masih berjalan untuk module ini
                           (`active`; yang branch-nya sudah masuk tak dihitung). --over-limit
                           melewatinya.
        on_parallel_branch dijalankan dari branch paralel tanpa --base: worktree baru akan
                           mewarisi kerja setengah jadi. Jalankan dari checkout garis utama atau
                           beri --base.
      Keluaran: {"status": "created"|"dry-run"|..., "worktree", "branch", "base", "module_path",
      "functions", "functions_not_in_plan", "open_items_at_base", "sessions", "active", "dirty",
      "copied", "ignored_not_copied", "context_in_git", "next"}
      `open_items_at_base`: item rencana lain yang masih terbuka saat cabang — bukan milik sesi
      baru. `ignored_not_copied`: isi ter-gitignore (mis. vendor/) yang tak ada di worktree baru.
      `context_in_git` false: konteks module di-gitignore, jadi tulisan worktree itu ke sana
      tak ikut merge dan harus diulang di checkout utama.

  check <module-path>
      Keadaan paralel module ini. Di luar repo git: {"git": false, ...}, exit 0.
      Item "sedang dikerjakan" di satu worktree = item milik worktree itu (`psm-function`)
      ditambah item .psm-develop-plan.json yang baru atau berubah terhadap leluhur bersama.
      Tumpang-tindih = dua item sedang dikerjakan (satu di sini, satu di sana) yang menyentuh
      file (`insert_files`, `create_files`), tabel, class, atau hook yang sama, atau bernama
      fungsi sama. File utama module, config.xml, `translations/*` dan skrip `upgrade/` hampir
      selalu disentuh semua fungsi dan diselesaikan saat merge: dilaporkan `routine: true` dan
      tak menaikkan `overlap`.
      Keluaran: {"git", "module", "worktree", "branch", "own": {"functions", "base"}|null,
      "sessions", "active", "merging", "merged_unvalidated": [branch], "unplanned": [branch],
      "version_check": {"upgrade", "main", "config", "ok", "problems", "warnings"}, "plan_found",
      "plan_unreadable", "in_flight", "others": [{"worktree", "branch", "functions", "planned",
      "plan_found", "plan_unreadable", "merged", "in_flight", "overlaps": [{"kind", "key", "ours", "theirs",
      "routine"}]}], "overlap", "routine_overlap"}
      `sessions`: semua worktree buatan `start` untuk module ini (termasuk yang ini).
      `active`: worktree LAIN buatan `start` yang masih berjalan — yang branch-nya sudah masuk
      ke sini dan tak punya kerja baru (`others[].merged`) tak termasuk.
      `unplanned`: worktree lain yang salah satu fungsinya belum punya item rencana — tumpang-tindih
      terhadapnya belum bisa dinilai; cek diulang sebelum commit branch.
      `version_check`: `$this->version` vs skrip upgrade tertinggi vs config.xml.
      `merging`: ada path module ini yang belum ter-merge, atau merge/rebase yang menyentuh
      module ini konfliknya sudah habis tetapi belum di-commit.
      `others[].merged`: branch buatan `start` yang commit-nya sudah masuk ke HEAD (atau sedang
      digabungkan) dan worktree-nya tak punya kerja baru — tak dihitung tumpang-tindih.
      `merged_unvalidated`: branch paralel module ini yang sudah masuk ke HEAD tetapi memlog
      module belum memuat baris `pasca-merge <branch>: ...`.
      `snapshots`: worktree beku buatan `ps-snapshot.py` untuk module ini ({"worktree", "commit",
      "functions"}) — salinan isi garis ini yang sedang divalidasi di latar, bukan sesi lain:
      tak masuk `others` dan tak dihitung tumpang-tindih.

  merge <module-path> [--renumber auto|ours|theirs] [--mainline <ref>] [--dry-run]
      Dijalankan di checkout tempat `git merge` (atau rebase satu commit / cherry-pick) berhenti
      karena konflik. Menyelesaikan dan men-`git add`:
      - .psm-develop-plan.md   : per seksi `## <judul>`; seksi kedua sisi dipertahankan;
        seksi `## Warning validate` yang berbeda di kedua sisi = versi ours ditambah warning
        theirs yang id-nya belum ada (diganti validate sesudah merge);
        `verify_attempts: N` di pembuka = yang terbesar; baris `Multistore:` bernilai sama
        yang ditambahkan kedua sisi di letak berbeda = satu baris.
      - .psm-develop-plan.json : per item `function`; `verify_attempts` = yang terbesar.
      - .psm-develop-plan.archive.md / .archive.json : blok arsip kedua sisi dipertahankan.
      - .psm-plan-facts.json   : per `id`.
      - .psm-roadmap.md        : per seksi fase, aturan sama dengan .psm-develop-plan.md.
      - .memlog.md             : entri kedua sisi dipertahankan.
      - konteks module (_bmad/psm/memory/projects/<module>.md): lewat
        `ps-module-context.py merge` (jurnal & keputusan digabung, fakta per kunci).
      - upgrade/upgrade-<v>.php yang dibuat kedua branch dengan nomor sama: skrip sisi yang
        masuk belakangan — yang bentrok dan skrip miliknya sesudah itu — dinomori ulang berurutan
        di atas versi sisi lain (nama file, nama fungsi `upgrade_module_<v>`, `$this->version`,
        `config.xml`).
      - file utama / config.xml yang bentrok HANYA di versi: versi akhir dipakai.
      Ditinggalkan dan dilaporkan:
        unresolved   {"path", "why"} — tak punya satu jawaban pasti: seksi/item yang diubah kedua
                     sisi (.md diberi penanda konflik hanya di seksi itu; .json memuat versi
                     "ours"), dua nilai multistore yang berlawanan, versi yang tak bisa ditulis
                     skrip.
        awaiting_add file psm yang sudah disunting tangan sejak git/skrip ini menulisnya: tak
                     ditimpa; `git add` bila sudah benar.
        remaining    tiap konflik lain (kode).
      "Sisi yang masuk belakangan" (--renumber auto): pada rebase/cherry-pick commit yang sedang
      dipasang; pada merge sisi yang BUKAN bagian garis utama (--mainline, atau salah satu dari
      origin/HEAD, main, master). `sides` di keluaran menyebut siapa "ours" dan "theirs".
      Rebase atas branch ber-commit lebih dari satu ditolak (`status: rebase_multi_commit`):
      commit berikutnya akan menempel ke skrip upgrade yang salah. Pakai `git merge`.
      Keluaran: {"status": "resolved"|"partial"|"nothing_to_resolve"|"rebase_multi_commit",
      "operation": "merge"|"rebase"|"cherry-pick"|null, "sides", "resolved": [path],
      "unresolved": [{"path", "why"}], "awaiting_add": [path], "remaining": [path],
      "renumbered": [{"from", "to", "file", "side"}], "version": str|null,
      "version_check": {...}, "notes": [str]}
      `version_check` diperiksa di tiap jalan, juga sesudah konflik habis: versi module di
      bawah skrip upgrade tertinggi -> `partial` (skrip itu tak akan pernah dijalankan).

Exit: 0 beres (start dibuat / check tanpa tumpang-tindih / merge tanpa sisa); 1 ada yang perlu
keputusan; 2 input salah atau (start, merge) bukan repo git.
"""
import argparse
import difflib
import hashlib
import json
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

PLAN_MD = ".psm-develop-plan.md"
PLAN_JSON = ".psm-develop-plan.json"
ARCHIVE_MD = ".psm-develop-plan.archive.md"
ARCHIVE_JSON = ".psm-develop-plan.archive.json"
FACTS_JSON = ".psm-plan-facts.json"
ROADMAP_MD = ".psm-roadmap.md"
MEMLOG = ".memlog.md"
MAX_SESSIONS = 3
TOOLING = (".claude/skills", ".claude/agents", ".agents", ".omp", "_bmad")
RESOURCE_KINDS = (("insert_files", "file"), ("create_files", "file"), ("add_tables", "table"),
                  ("add_classes", "class"), ("add_hooks", "hook"))
VERSION = r"[0-9]+(?:\.[0-9]+)*"
VERSION_RE = re.compile(r"(?m)^([ \t]*\$this->version\s*=\s*['\"])(" + VERSION + r")(['\"])")
CONFIG_VERSION_RE = re.compile(r"(<version>\s*(?:<!\[CDATA\[)?\s*)(" + VERSION
                               + r")(\s*(?:\]\]>)?\s*</version>)")
UPGRADE_RE = re.compile(r"^upgrade-(" + VERSION + r")\.php$")
H2_RE = re.compile(r"^## (.+?)\s*$")
ATTEMPTS_RE = re.compile(r"^(\s*verify_attempts:\s*)(\d+)(\s*)$")
WARNING_SECTION = "Warning validate"   # daftar warning vonis terakhir (ps-warning-notes.py)
PLAN_MULTISTORE_RE = re.compile(r"^Multistore:\s*(ya|tidak)\b")
GIT_MARKER_RE = re.compile(r"(?m)^<<<<<<< ")
CONTEXT_SCRIPT = (Path(__file__).resolve().parents[2] / "psm-module-context" / "scripts"
                  / "ps-module-context.py")


class Fail(Exception):
    """Input salah / bukan repo git — exit 2."""


class NotGit(Fail):
    pass


def dec(raw):
    return raw.decode("utf-8", "surrogateescape")


def enc(text):
    return text.encode("utf-8", "surrogateescape")


def read_file(path):
    """Teks apa adanya: byte yang bukan UTF-8 dan akhir baris CRLF selamat pulang-pergi."""
    return dec(Path(path).read_bytes())


def write_file(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(enc(text))


def like_eol(text, sample):
    """Samakan akhir baris `text` (ber-LF) dengan `sample`."""
    return text.replace("\n", "\r\n") if "\r\n" in (sample or "") else text


class Out(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


def git(cwd, *args, ok=(0,)):
    """Jalankan git; keluaran didekode tanpa mengubah byte maupun akhir baris."""
    raw = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True)
    cp = Out(raw.returncode, dec(raw.stdout), dec(raw.stderr))
    if ok is not None and cp.returncode not in ok:
        raise Fail(f"git {' '.join(args)}: {cp.stderr.strip() or cp.stdout.strip()}")
    return cp


def worktrees(root):
    out, cur = [], {}
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines() + [""]:
        if not line:
            if cur.get("worktree"):
                out.append(cur)
            cur = {}
        else:
            key, _, val = line.partition(" ")
            cur[key] = val
    return out


def locate(module_path):
    """(root checkout, path module relatif POSIX, nama module, awalan path git module)."""
    module = Path(module_path).resolve()
    if not module.is_dir():
        raise Fail(f"bukan folder: {module}")
    cp = git(module, "rev-parse", "--show-toplevel", ok=None)
    if cp.returncode != 0:
        raise NotGit(f"{module} bukan di dalam repo git — kerja paralel butuh git")
    root = Path(cp.stdout.strip()).resolve()
    rel = module.relative_to(root).as_posix()
    if rel != ".":
        return root, rel, module.name, rel + "/"
    # Module = repo itu sendiri: nama folder worktree bukan nama module; pakai checkout utama.
    trees = worktrees(root)
    return root, rel, Path(trees[0]["worktree"]).name if trees else root.name, ""


def vkey(version):
    return tuple(int(x) for x in version.split("."))


def bump_patch(version):
    parts = [int(x) for x in version.split(".")]
    parts[-1] += 1
    return ".".join(str(x) for x in parts)


def emit(obj):
    sys.stdout.buffer.write(enc(json.dumps(obj, indent=2, ensure_ascii=False) + "\n"))


def norm_fn(name):
    return " ".join(str(name).split()).casefold()


def branch_cfg(root, branch, key):
    cp = git(root, "config", "--get", f"branch.{branch}.psm-{key}", ok=None)
    return cp.stdout.strip() if cp.returncode == 0 and cp.stdout.strip() else None


def branch_functions(root, branch):
    """Names of the functions a parallel branch owns, in the order `start` got them."""
    cp = git(root, "config", "--get-all", f"branch.{branch}.psm-function", ok=None)
    return [ln.strip() for ln in cp.stdout.splitlines() if ln.strip()] if cp.returncode == 0 else []


def current_branch(root):
    cp = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", ok=None)
    return cp.stdout.strip() if cp.returncode == 0 else None


def wt_branch(wt):
    return wt["branch"].removeprefix("refs/heads/") if wt.get("branch") else None


SNAPSHOT_MARKER = "psm-snapshot.json"


def snapshot_marker_path(wt_root):
    """Marker file of a snapshot worktree (ps-snapshot.py), kept in its own git dir."""
    cp = git(wt_root, "rev-parse", "--absolute-git-dir", ok=None)
    return (Path(cp.stdout.strip()) / SNAPSHOT_MARKER
            if cp.returncode == 0 and cp.stdout.strip() else None)


def snapshot_marker(wt_root):
    """The marker's content, or None: the worktree is not a snapshot made by ps-snapshot.py."""
    path = snapshot_marker_path(wt_root)
    if not path or not path.is_file():
        return None
    try:
        data = json.loads(read_file(path))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def sessions_of(root, name):
    """Worktree yang masih ada dan branch-nya tercatat memegang fungsi module ini."""
    return [wt for wt in worktrees(root)
            if wt_branch(wt) and Path(wt["worktree"]).is_dir()
            and branch_cfg(root, wt_branch(wt), "module") == name]


def status_z(root, *args):
    """[(XY, path)] dari `git status --porcelain -z` — path apa adanya, tanpa kutip."""
    tokens = git(root, "status", "--porcelain", "-z", *args).stdout.split("\0")
    out, skip = [], False
    for tok in tokens:
        if skip or len(tok) < 4:
            skip = False
            continue
        out.append((tok[:2], tok[3:]))
        skip = tok[0] in "RC"  # entri berikutnya = path asal rename/copy
    return out


def landed(root, wt, rel, context_rel, into):
    """Worktree buatan `start` yang commit-nya sudah masuk ke salah satu `into` dan tak punya
    kerja baru: isinya sudah milik garis itu, bukan lagi kerja sesi lain."""
    branch = wt_branch(wt)
    if not branch or "HEAD" not in wt or wt["HEAD"] == branch_cfg(root, branch, "base"):
        return False  # belum punya commit sendiri: sesi yang baru mulai
    if not any(git(root, "merge-base", "--is-ancestor", wt["HEAD"], ref, ok=None).returncode == 0
               for ref in into if ref):
        return False
    return not status_z(Path(wt["worktree"]), "--", rel, context_rel)


# --- start -------------------------------------------------------------------

def cmd_start(args):
    root, rel, name, prefix = locate(args.module_path)
    slug = args.name.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise Fail(f"--name '{args.name}' tak sah (huruf kecil, angka, tanda hubung)")
    owned = {}
    for f in args.function or [args.name]:
        if f.strip():
            owned.setdefault(norm_fn(f), " ".join(f.split()))
    functions = list(owned.values())
    if not functions:
        raise Fail("--function kosong")
    branch = f"psm/{name}/{slug}"
    trees = worktrees(root)
    home = Path(trees[0]["worktree"]).resolve() if trees else root
    folder = f"{home.name}-{slug}" if rel == "." else f"{home.name}-{name}-{slug}"
    target = Path(args.dir).resolve() if args.dir else home.parent / folder
    if target.exists():
        raise Fail(f"{target} sudah ada")
    if git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", ok=None).returncode == 0:
        raise Fail(f"branch {branch} sudah ada")
    base = args.base or "HEAD"
    cp = git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", ok=None)
    if cp.returncode != 0:
        raise Fail(f"--base {base} bukan commit")
    base_sha = cp.stdout.strip()

    context_rel = f"_bmad/psm/memory/projects/{name}.md"
    dirty = [p for _xy, p in status_z(root, "--", rel, context_rel)]
    ignored = [p for xy, p in status_z(root, "--ignored", "--", rel, "_bmad", ".claude")
               if xy == "!!" and "__pycache__" not in p and not p.endswith(".pyc")]
    personal = sorted((root / "_bmad" / "custom").glob("*.user.toml"))
    personal += [p for p in [root / ".claude" / "settings.local.json"] if p.is_file()]
    # psm itself, when the project keeps it out of git: a worktree without it cannot run a skill.
    # Only a folder that is ignored as a whole; the parts of a tracked one come with the checkout.
    tooling = [d for d in TOOLING if (root / d).is_dir()
               and git(root, "check-ignore", "-q", d, ok=None).returncode == 0]
    personal = [p for p in personal
                if not any(p.relative_to(root).as_posix().startswith(f"{d}/") for d in tooling)]
    copied = tooling + [p.relative_to(root).as_posix() for p in personal]
    base_plan = plan_items(git(root, "show", f"{base_sha}:{prefix}{PLAN_JSON}", ok=None).stdout)[0]
    planned_fns = {norm_fn(fn) for fn in base_plan}
    sessions = [wt_branch(wt) for wt in sessions_of(root, name)]
    # Batas menghitung sesi yang masih berjalan; worktree yang sudah masuk tinggal dihapus.
    active = [wt_branch(wt) for wt in sessions_of(root, name)
              if not landed(root, wt, rel, context_rel, (base_sha,))]
    here = current_branch(root)
    out = {"worktree": str(target), "branch": branch, "base": base,
           "module_path": str(target / rel) if rel != "." else str(target),
           "functions": functions,
           "functions_not_in_plan": [f for f in functions if norm_fn(f) not in planned_fns],
           "open_items_at_base": sorted(fn for fn, it in base_plan.items()
                                        if norm_fn(fn) not in owned
                                        and it.get("status") not in ("diterapkan", "batal")),
           "sessions": sessions, "active": active, "dirty": dirty, "copied": copied,
           "ignored_not_copied": [p for p in ignored
                                  if p not in copied and not any(f"{p.rstrip('/')}/".startswith(f"{d}/")
                                                                 for d in tooling)][:20],
           "context_in_git": git(root, "check-ignore", "-q", context_rel, ok=None).returncode != 0,
           "next": f"buka sesi baru di {target}, lalu jalankan psm-develop atas "
                   f"{rel if rel != '.' else 'module di sana'} untuk fungsi "
                   + ", ".join(f"'{f}'" for f in functions)}

    def stop(status, why):
        emit({"status": status, **out, "copied": [], "why": why})
        return 1

    if here and not args.base and branch_cfg(root, here, "module"):
        return stop("on_parallel_branch",
                    f"checkout ini ada di branch paralel {here}; worktree baru akan mewarisi kerja "
                    "setengah jadi. Jalankan dari checkout garis utama atau beri --base <garis utama>")
    if len(active) >= MAX_SESSIONS and not args.over_limit:
        return stop("limit", f"sudah ada {len(active)} worktree paralel yang masih berjalan untuk "
                             f"module ini (batas {MAX_SESSIONS}): gabungkan satu dulu, atau "
                             "--over-limit atas keputusan pengguna")
    if dirty and not args.allow_dirty:
        return stop("dirty", "module atau konteks module punya perubahan belum di-commit; worktree "
                             "baru lahir dari isi ter-commit, jadi perubahan itu (termasuk rencana "
                             "yang baru disetujui) tak ikut. Commit dulu, atau --allow-dirty")
    if args.dry_run:
        emit({"status": "dry-run", **out})
        return 0
    git(root, "worktree", "add", "-b", branch, str(target), base_sha)
    for key, val in (("module", name), ("base", base_sha)):
        git(root, "config", f"branch.{branch}.psm-{key}", val)
    for fn in functions:
        git(root, "config", "--add", f"branch.{branch}.psm-function", fn)
    for d in tooling:
        if not (target / d).exists():
            shutil.copytree(root / d, target / d, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    for src in personal:  # setelan pribadi di-gitignore: tak ikut worktree
        dst = target / src.relative_to(root)
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    emit({"status": "created", **out, "sessions": sessions + [branch], "active": active + [branch]})
    return 0


# --- check -------------------------------------------------------------------

def plan_items(text):
    """({function: item}, terbaca?) dari teks .psm-develop-plan.json. Teks kosong = rencana
    kosong yang terbaca; JSON rusak atau bukan bentuk rencana = tak terbaca."""
    if not (text or "").strip():
        return {}, True
    try:
        data = json.loads(text)
    except ValueError:
        return {}, False
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {}, False
    return {str(it.get("function")): it for it in items
            if isinstance(it, dict) and it.get("function")}, True


def in_flight(current, base, owned=()):
    """Item milik worktree ini (`owned`) ditambah item yang baru/berubah terhadap `base`."""
    mine = {norm_fn(fn) for fn in owned}
    return {fn: it for fn, it in current.items() if base.get(fn) != it or norm_fn(fn) in mine}


def resources(item):
    out = set()
    for field, kind in RESOURCE_KINDS:
        values = item.get(field)
        for v in ([values] if isinstance(values, str) else values if isinstance(values, list) else []):
            if not isinstance(v, str) or not v.strip():
                continue
            key = posixpath.normpath(v.strip()) if kind == "file" else v.strip().lower()
            out.add((kind, key))
    return out


def is_routine(name, kind, key):
    """File yang hampir selalu disentuh tiap fungsi dan diselesaikan saat merge: file utama,
    config.xml, file terjemahan, dan skrip upgrade (nomornya diatur ulang `merge`)."""
    return kind == "file" and (key in (f"{name}.php", "config.xml") or key.startswith("translations/")
                               or bool(UPGRADE_RE.match(key.removeprefix("upgrade/")) and key.startswith("upgrade/")))


def version_check(root, rel, name, texts=None, gone=()):
    """Versi module vs skrip upgrade tertinggi vs config.xml. `texts` = isi yang akan ditulis
    (path relatif repo -> teks), `gone` = path yang akan dihapus. File yang masih memuat penanda
    konflik git dilewati (versinya belum bisa dipercaya)."""
    texts = texts or {}
    prefix = "" if rel == "." else rel + "/"

    def text_of(path):
        if path in texts:
            return texts[path]
        return read_file(root / path) if (root / path).is_file() else None

    names = {p.name for p in (root / rel / "upgrade").glob("upgrade-*.php")
             if f"{prefix}upgrade/{p.name}" not in gone}
    names |= {posixpath.basename(p) for p in texts if p.startswith(f"{prefix}upgrade/")}
    versions = [m.group(1) for n in names for m in [UPGRADE_RE.match(n)] if m]
    top = max(versions, key=vkey) if versions else None
    found = {}
    for key, path, pattern in (("main", f"{prefix}{name}.php", VERSION_RE),
                               ("config", f"{prefix}config.xml", CONFIG_VERSION_RE)):
        text = text_of(path)
        found[key] = None if text is None or GIT_MARKER_RE.search(text) else version_of(text, pattern)
    problems = []
    if top and found["main"] and vkey(found["main"]) < vkey(top):
        problems.append(f"$this->version '{found['main']}' di bawah skrip upgrade tertinggi "
                        f"upgrade-{top}.php — skrip itu tak akan pernah dijalankan; set versi ke '{top}'")
    warnings = []
    if found["main"] and found["config"] and found["main"] != found["config"]:
        warnings.append(f"config.xml ({found['config']}) berbeda dari $this->version ({found['main']})")
    return {"upgrade": top, **found, "ok": not problems, "problems": problems, "warnings": warnings}


def unmerged_paths(root):
    return [p for p in git(root, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0") if p]


def cmd_check(args):
    try:
        root, rel, name, prefix = locate(args.module_path)
    except NotGit:
        emit({"git": False, "module": Path(args.module_path).resolve().name, "own": None,
              "sessions": [], "active": [], "merging": False, "merged_unvalidated": [], "unplanned": [], "others": [],
              "snapshots": [],
              "overlap": False, "routine_overlap": False})
        return 0
    head_cp = git(root, "rev-parse", "--verify", "--quiet", "HEAD", ok=None)
    head = head_cp.stdout.strip() if head_cp.returncode == 0 else None
    branch = current_branch(root)
    own = None
    if branch and branch_cfg(root, branch, "module") == name:
        own = {"functions": branch_functions(root, branch), "base": branch_cfg(root, branch, "base")}
    context_rel = f"_bmad/psm/memory/projects/{name}.md"
    # Merge/rebase yang konfliknya sudah habis tetapi belum di-commit masih "sedang menggabung":
    # hasil gabungannya belum divonis dan belum boleh dianggap garis kerja biasa.
    op_kind, op_theirs, _count = operation(root)
    incoming = bool(op_theirs and head and git(
        root, "diff", "--name-only", f"{head}...{op_theirs}", "--", rel, context_rel,
        ok=None).stdout.strip())
    merging = incoming or any(p.startswith(prefix) or p == context_rel for p in unmerged_paths(root))
    plan_path = root / rel / PLAN_JSON
    ours_now, ours_ok = plan_items(read_file(plan_path) if plan_path.is_file() else "")
    others, ours_flight_all, active, snapshots = [], {}, [], []
    for wt in worktrees(root):
        wt_root = Path(wt["worktree"]).resolve()
        if wt_root == root or "HEAD" not in wt or not wt_root.is_dir():
            continue
        # A snapshot (ps-snapshot.py) is a frozen copy of this line's own content under
        # validation, not another session's work: listed apart, never compared for overlap.
        marker = snapshot_marker(wt_root)
        if marker:
            if marker.get("module") == name:
                snapshots.append({"worktree": str(wt_root), "commit": marker.get("commit"),
                                  "functions": marker.get("functions") or []})
            continue
        their_branch = wt_branch(wt)
        owned = (branch_functions(root, their_branch)
                 if their_branch and branch_cfg(root, their_branch, "module") == name else [])
        their_plan = wt_root / rel / PLAN_JSON
        theirs_now, theirs_ok = plan_items(read_file(their_plan) if their_plan.is_file() else "")
        entry = {"worktree": str(wt_root), "branch": their_branch or "detached", "functions": owned,
                 "planned": ({norm_fn(fn) for fn in owned} <= {norm_fn(fn) for fn in theirs_now}
                             if owned else None),
                 "plan_found": their_plan.is_file(), "plan_unreadable": not theirs_ok,
                 "merged": False, "in_flight": [], "overlaps": []}
        # Branch buatan `start` yang commit-nya sudah masuk ke sini (atau sedang digabungkan) dan
        # worktree-nya tak punya kerja baru: isinya sudah milik checkout ini, bukan kerja sesi lain.
        is_session = bool(their_branch and branch_cfg(root, their_branch, "module") == name)
        if (is_session and head
                and landed(root, wt, rel, context_rel, (head, op_theirs if op_kind == "merge" else None))):
            entry["merged"] = True
            others.append(entry)
            continue
        if is_session:
            active.append(their_branch)
        base = {}
        if head:
            mb = git(root, "merge-base", head, wt["HEAD"], ok=None)
            if mb.returncode == 0:
                base = plan_items(git(root, "show", f"{mb.stdout.strip()}:{prefix}{PLAN_JSON}",
                                      ok=None).stdout)[0]
        ours = in_flight(ours_now, base, own["functions"] if own else ())
        theirs = in_flight(theirs_now, base, owned)
        ours_flight_all.update(ours)
        entry["in_flight"] = sorted(theirs)
        # Fungsi milik worktree itu yang belum punya item rencana tetap dihitung lewat namanya.
        their_names = {norm_fn(fn): fn for fn in [*theirs, *owned]}
        for ofn, oit in ours.items():
            if norm_fn(ofn) in their_names:
                entry["overlaps"].append({"kind": "function", "key": ofn, "ours": ofn,
                                          "theirs": their_names[norm_fn(ofn)], "routine": False})
            for tfn, tit in theirs.items():
                for kind, key in sorted(resources(oit) & resources(tit)):
                    entry["overlaps"].append({"kind": kind, "key": key, "ours": ofn, "theirs": tfn,
                                              "routine": is_routine(name, kind, key)})
        others.append(entry)
    if own:
        ours_flight_all.update(in_flight(ours_now, ours_now, own["functions"]))

    merged = []
    if head:
        memlog_path = root / rel / MEMLOG
        memlog_text = read_file(memlog_path) if memlog_path.is_file() else ""
        refs = git(root, "for-each-ref", "--format=%(refname:short) %(objectname)",
                   f"refs/heads/psm/{name}/", ok=None).stdout.splitlines()
        for line in refs:
            ref, _, tip = line.rpartition(" ")
            if (not ref or ref == branch or branch_cfg(root, ref, "module") != name
                    or tip == branch_cfg(root, ref, "base")):
                continue  # branch ini sendiri, bukan buatan `start`, atau belum punya commit
            if (git(root, "merge-base", "--is-ancestor", tip, head, ok=None).returncode == 0
                    and f"pasca-merge {ref}:" not in memlog_text):
                merged.append(ref)
    overlap = any(not o["routine"] for e in others for o in e["overlaps"])
    unreadable = (not ours_ok and not merging) or any(e["plan_unreadable"] for e in others)
    emit({"git": True, "module": name, "worktree": str(root), "branch": branch or "detached",
          "own": own, "sessions": [wt_branch(wt) for wt in sessions_of(root, name)],
          "active": sorted(active),
          "merging": merging, "merged_unvalidated": merged,
          "unplanned": [e["branch"] for e in others if e["planned"] is False and not e["merged"]],
          "version_check": version_check(root, rel, name),
          "plan_found": plan_path.is_file(), "plan_unreadable": not ours_ok,
          "in_flight": sorted(ours_flight_all), "others": others, "snapshots": snapshots,
          "overlap": overlap,
          "routine_overlap": any(o["routine"] for e in others for o in e["overlaps"])})
    return 1 if overlap or unreadable else 0


# --- merge: potongan murni ---------------------------------------------------

def merge_keyed(base, ours, theirs, kept_over_delete=None):
    """Gabung tiga arah dict berurutan -> (hasil, kunci yang diubah kedua sisi secara berbeda).
    Untuk kunci itu hasil memuat pasangan ('conflict', ours, theirs). Kunci yang dihapus satu
    sisi dan diubah sisi lain dipertahankan dan dicatat di `kept_over_delete`."""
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
            continue
        side = o if o is not None else t
        if b is not None and side == b:  # dihapus satu sisi, tak diubah sisi lain -> hilang
            continue
        result[key] = side
        if b is not None and kept_over_delete is not None:
            kept_over_delete.append(key)
    return result, clashes


def added_blocks(base, side):
    """Blok baris yang ditambahkan `side` terhadap `base`, dan indeks baris `base` yang dibuangnya."""
    blocks, gone = [], set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, side, autojunk=False).get_opcodes():
        if tag in ("insert", "replace"):
            blocks.append(side[j1:j2])
        if tag in ("delete", "replace"):
            gone.update(range(i1, i2))
    return blocks, gone


def trim_blank(block):
    block = list(block)
    while block and not block[0].strip():
        block.pop(0)
    while block and not block[-1].strip():
        block.pop()
    return block


def merge_lines(base, ours, theirs):
    """Gabung tiga arah baris log/prosa: sisi kita, lalu tiap blok yang ditambahkan sisi mereka.

    Berbasis urutan, bukan himpunan: entri yang berulang ("validate: ready") dan pagar blok kode
    tidak hilang. Blok yang ditambahkan kedua sisi persis sama masuk sekali. Baris dasar yang
    dibuang sisi mereka dan tak kita ubah ikut hilang."""
    ours_blocks = [trim_blank(b) for b in added_blocks(base, ours)[0]]
    their_blocks, their_gone = added_blocks(base, theirs)
    drop = set()
    for tag, i1, i2, j1, _j2 in difflib.SequenceMatcher(None, base, ours, autojunk=False).get_opcodes():
        if tag == "equal":
            drop.update(j1 + (i - i1) for i in range(i1, i2) if i in their_gone and base[i].strip())
    out = [ln for idx, ln in enumerate(ours) if idx not in drop]
    tail = []
    while out and not out[-1].strip():  # baris kosong penutup tetap di ujung
        tail.append(out.pop())
    for block in their_blocks:
        core = trim_blank(block)
        if not core or core in ours_blocks:
            continue
        # Awal blok yang sudah kita tambahkan sendiri (dua sisi mulai dari baris yang sama) tak
        # diulang — kecuali potongannya membelah blok kode berpagar.
        shared = max((next((i for i, (a, b) in enumerate(zip(core, mine)) if a != b),
                           min(len(core), len(mine))) for mine in ours_blocks), default=0)
        if shared and sum(ln.lstrip().startswith("```") for ln in core[:shared]) % 2 == 0:
            core = trim_blank(core[shared:])
        out += core
    return out + tail[::-1]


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


def conflict_block(ours, theirs, labels=("", "")):
    return [f"<<<<<<< ours{labels[0]}", *ours, "=======", *theirs, f">>>>>>> theirs{labels[1]}"]


def merge_plan_md(base, ours, theirs, labels=("", ""), notes=None):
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
                for side in (op, tp)] if counts else [list(op), list(tp)]
        # Dua sesi menambah baris `Multistore:` bernilai sama di letak berbeda: bukan keputusan
        # yang berlawanan. Selain baris itu (dan baris kosong) kedua pembuka harus sama.
        def without_multistore(side):
            return [ln for ln in side if ln.strip() and not PLAN_MULTISTORE_RE.match(ln)]

        values = [{m.group(1) for ln in side for m in [PLAN_MULTISTORE_RE.match(ln)] if m} for side in norm]
        same_value = len(values[0] | values[1]) == 1
        if norm[0] == norm[1]:
            pre = norm[0]
        elif same_value and without_multistore(norm[0]) == without_multistore(norm[1]):
            pre = norm[0] if values[0] else norm[1]  # sisi yang memuat barisnya; keduanya -> ours
        else:
            pre = conflict_block(op, tp, labels)
            unresolved.append("pembuka (sebelum '##' pertama)")
    kept = []
    merged, clashes = merge_keyed(bs, osec, ts, kept)
    lines = list(pre)
    for key, val in merged.items():
        if lines and lines[-1].strip():
            lines.append("")
        if isinstance(val, tuple) and key == WARNING_SECTION:
            # Daftar warning vonis terakhir tiap branch: bukan isi rencana, dan validate sesudah
            # merge menggantinya utuh. Tak ada yang perlu diputuskan. Until that validate both
            # lists count: keeping ours alone lost the other branch's warnings, and the carousel
            # coordinator copied them into the roadmap by hand (2027-01-01).
            section, added = join_warnings(val[1], val[2])
            lines += section
            if notes is not None:
                notes.append(f"{PLAN_MD}: seksi '## {WARNING_SECTION}' berbeda di kedua sisi — "
                             f"versi ours ditambah {added} warning dari theirs; validate sesudah "
                             "merge menggantinya")
        elif isinstance(val, tuple):
            # Judul sama di kedua sisi: penanda konflik hanya membungkus isi seksi itu.
            lines += [val[1][0], *conflict_block(val[1][1:], val[2][1:], labels)]
        else:
            lines += val
    unresolved += [f"seksi '## {k}'" for k in clashes if k != WARNING_SECTION]
    if notes is not None:
        notes += [f"{PLAN_MD}: seksi '## {k}' dihapus satu sisi dan diubah sisi lain — versi yang "
                  "diubah dipertahankan" for k in kept]
    return like_eol("\n".join(lines).rstrip("\n") + "\n", ours), unresolved


WARNING_ITEM_RE = re.compile(r"^- `([^`]+)`")
WARNING_COUNT_RE = re.compile(r"(<!-- psm:warning-validate [^>]*\bwarnings=)(\d+)")


def join_warnings(ours, theirs):
    """(section lines, number added): ours plus each warning of theirs whose id ours lacks. The
    count in the marker follows, because ps-warning-notes.py reads the trend from it."""
    ids = {m.group(1) for ln in ours for m in [WARNING_ITEM_RE.match(ln)] if m}
    new = [ln for ln in theirs for m in [WARNING_ITEM_RE.match(ln)] if m and m.group(1) not in ids]
    out = list(ours)
    while out and not out[-1].strip():
        out.pop()
    out = [WARNING_COUNT_RE.sub(lambda m: f"{m.group(1)}{len(ids) + len(new)}", ln) for ln in out]
    return out + new, len(new)


def load_json(text):
    try:
        return json.loads(text) if (text or "").strip() else None
    except ValueError:
        return None


def named_items(data, key="function"):
    """{nama: item} dari daftar; None bila ada item tanpa nama atau bernama ganda."""
    out = {}
    for it in data or []:
        name = it.get(key) if isinstance(it, dict) else None
        if not name or str(name) in out:
            return None
        out[str(name)] = it
    return out


def merge_plan_json(base, ours, theirs, notes=None):
    """-> (teks, [bagian tak terselesaikan]). Item yang diubah kedua sisi: versi kita dipakai."""
    b, o, t = load_json(base), load_json(ours), load_json(theirs)
    if not isinstance(o, dict) or not isinstance(t, dict):
        return None, ["JSON salah satu sisi tak terbaca"]
    b = b if isinstance(b, dict) else {}
    sides = [named_items(x.get("items")) for x in (b, o, t)]
    if sides[1] is None or sides[2] is None:
        return None, ["ada item tanpa 'function' atau bernama ganda — gabungkan dengan tangan"]
    unresolved, kept = [], []
    items, _ = merge_keyed(sides[0] or {}, sides[1], sides[2], kept)
    out_items = []
    for fn, val in items.items():
        if isinstance(val, tuple):
            unresolved.append(f"item '{fn}' diubah kedua sisi (versi ours dipakai)")
            val = val[1]
        out_items.append(val)
    if notes is not None:
        notes += [f"{PLAN_JSON}: item '{k}' dihapus satu sisi dan diubah sisi lain — versi yang "
                  "diubah dipertahankan" for k in kept]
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
                unresolved.append(f"kunci '{key}' diubah kedua sisi (versi ours dipakai)")
        else:
            side = ov if key in o else tv
            if not (key in b and side == bv):  # dihapus satu sisi, tak diubah sisi lain -> hilang
                result[key] = side
    result.setdefault("items", out_items)
    return like_eol(json.dumps(result, indent=2, ensure_ascii=False) + "\n", ours), unresolved


def merge_facts_json(base, ours, theirs):
    """.psm-plan-facts.json: daftar fakta ber-`id`. -> (teks, [tak terselesaikan])."""
    b, o, t = load_json(base), load_json(ours), load_json(theirs)
    sides = [named_items(x, "id") if isinstance(x, list) else None for x in (b, o, t)]
    if sides[1] is None or sides[2] is None:
        return None, ["daftar fakta salah satu sisi tak terbaca atau ber-id ganda"]
    merged, clashes = merge_keyed(sides[0] or {}, sides[1], sides[2])
    out = [v[1] if isinstance(v, tuple) else v for v in merged.values()]
    return (like_eol(json.dumps(out, indent=1, ensure_ascii=False) + "\n", ours),
            [f"fakta '{k}' diubah kedua sisi (versi ours dipakai)" for k in clashes])


def merge_archive_json(base, ours, theirs):
    """.archive.json: {"archives": [...]} — blok kedua sisi dipertahankan."""
    b, o, t = load_json(base), load_json(ours), load_json(theirs)
    if not all(isinstance(x, dict) and isinstance(x.get("archives", []), list) for x in (o, t)):
        return None, ["arsip JSON salah satu sisi tak terbaca"]
    known = (b.get("archives", []) if isinstance(b, dict) else []) + o.get("archives", [])
    result = dict(o)
    result["archives"] = o.get("archives", []) + [e for e in t.get("archives", []) if e not in known]
    return like_eol(json.dumps(result, indent=1, ensure_ascii=False) + "\n", ours), []


def merge_log_text(base, ours, theirs):
    """File log tanpa kepala (arsip .md): baris kita, lalu blok baru sisi mereka."""
    out = merge_lines((base or "").splitlines(), ours.splitlines(), theirs.splitlines())
    return like_eol("\n".join(out).rstrip("\n") + "\n", ours)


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
    return like_eol("\n".join(head + merge_lines(bb, ob, tb)).rstrip("\n") + "\n", ours)


def version_of(text, pattern=VERSION_RE):
    m = pattern.search(text or "")
    return m.group(2) if m else None


def set_version(text, version, pattern=VERSION_RE):
    return pattern.sub(lambda m: m.group(1) + version + m.group(3), text, count=1)


def renumber_tokens(text, mapping):
    """Nama skrip, nama fungsi upgrade dan nomor versi lama -> baru, sekali jalan (1.0.8->1.0.9
    dan 1.0.9->1.0.10 tak berantai). Nomor di dalam versi lain (2.1.0.8, 1.0.80) tak disentuh."""
    if not mapping:
        return text
    under = {o.replace(".", "_"): n.replace(".", "_") for o, n in mapping.items()}
    alt = lambda keys: "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))
    text = re.sub(rf"(upgrade_module_)({alt(under)})(?![0-9])",
                  lambda m: m.group(1) + under[m.group(2)], text)
    return re.sub(rf"(?<![0-9.])({alt(mapping)})(?!\.?[0-9])", lambda m: mapping[m.group(1)], text)


def mentions_old(text, mapping):
    return renumber_tokens(text, mapping) != text


def renumber_plan_json(text, functions, mapping):
    """-> (teks, [function yang disesuaikan]). Hanya item milik sisi yang dinomori ulang."""
    data = load_json(text)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return text, []

    def walk(val):
        if isinstance(val, str):
            return renumber_tokens(val, mapping)
        if isinstance(val, list):
            return [walk(v) for v in val]
        if isinstance(val, dict):
            return {k: walk(v) for k, v in val.items()}
        return val

    touched = []
    for i, it in enumerate(items):
        if isinstance(it, dict) and str(it.get("function")) in functions:
            new = walk(it)
            if new != it:
                items[i] = new
                touched.append(str(it.get("function")))
    if not touched:
        return text, []
    return like_eol(json.dumps(data, indent=2, ensure_ascii=False) + "\n", text), touched


def renumber_plan_md(text, sections, mapping):
    """-> (teks, [judul seksi yang disesuaikan]). Hanya seksi '## ' milik sisi yang dinomori ulang."""
    out, seen, current, touched = [], set(), None, []
    for line in text.splitlines(keepends=True):
        m = H2_RE.match(line.rstrip("\r\n"))
        if m:
            current, n = m.group(1), 2
            while current in seen:
                current = f"{m.group(1)} ({n})"
                n += 1
            seen.add(current)
        if current in sections:
            new = renumber_tokens(line, mapping)
            if new != line and current not in touched:
                touched.append(current)
            line = new
        out.append(line)
    return "".join(out), touched


def plan_renumber(clash_versions, move_versions, keep_versions, floor):
    """{versi lama: versi baru} untuk skrip sisi yang dipindah.

    Yang bentrok dan skrip milik sisi itu sesudahnya dinomori berurutan di atas `floor` (versi
    tertinggi sisi yang dipertahankan); skrip yang nomornya sudah di atas urutan itu tak digeser.
    Urutan relatif skrip sisi yang dipindah tak pernah berubah."""
    low = min(clash_versions, key=vkey)
    own = sorted({v for v in move_versions
                  if (v in clash_versions or v not in keep_versions) and vkey(v) >= vkey(low)}
                 | set(clash_versions), key=vkey)
    mapping, last = {}, floor
    for v in own:
        new = max(bump_patch(last), v, key=vkey)
        if new != v:
            mapping[v] = new
        last = new
    return mapping


# --- merge: git ----------------------------------------------------------------

def stage(root, n, path):
    cp = git(root, "show", f":{n}:{path}", ok=None)
    return cp.stdout if cp.returncode == 0 else None


def git_path(root, name):
    return (root / git(root, "rev-parse", "--git-path", name).stdout.strip()).resolve()


def rev(root, ref):
    cp = git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok=None)
    return cp.stdout.strip() if cp.returncode == 0 else None


def operation(root):
    """(jenis, commit sisi mereka, jumlah commit branch yang di-rebase | None)."""
    for folder in ("rebase-merge", "rebase-apply"):
        state = git_path(root, folder)
        if state.is_dir():
            count = None
            try:
                onto = (state / "onto").read_text().strip()
                orig = (state / "orig-head").read_text().strip()
                cp = git(root, "rev-list", "--count", f"{onto}..{orig}", ok=None)
                count = int(cp.stdout.strip()) if cp.returncode == 0 else None
            except (OSError, ValueError):
                pass
            return "rebase", rev(root, "REBASE_HEAD"), count
    for kind, ref in (("merge", "MERGE_HEAD"), ("cherry-pick", "CHERRY_PICK_HEAD")):
        sha = rev(root, ref)
        if sha:
            return kind, sha, None
    return None, None, None


def op_stamp(root):
    """Cap file penanda operasi yang sedang berjalan (MERGE_HEAD dkk.): berubah tiap kali
    operasi itu dimulai ulang, walau commit-nya sama."""
    for name in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD"):
        path = git_path(root, name)
        if path.is_file():
            return f"{name}:{path.stat().st_mtime_ns}"
    return None


def side_to_renumber(root, choice, mainline, kind, theirs):
    """'ours' | 'theirs' + catatan. Sisi yang BUKAN bagian garis utama dinomori ulang."""
    if choice in ("ours", "theirs"):
        return choice, f"sisi yang dinomori ulang ditetapkan --renumber {choice}"
    if kind == "rebase":
        return "theirs", "rebase: commit branch yang sedang dipasang (theirs) yang dinomori ulang"
    if mainline:
        candidates = [mainline]
    else:
        cp = git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", ok=None)
        candidates = ([cp.stdout.strip()] if cp.returncode == 0 else []) + ["main", "master"]
    mains = [c for c in dict.fromkeys(candidates) if rev(root, c)]
    if not theirs or not mains:
        return "theirs", ("garis utama tak dikenali — sisi theirs dinomori ulang; bila keliru "
                          "ulangi dengan --renumber ours atau --mainline <ref>")

    def on_main(commit):
        # `main` lokal yang belum di-push ada di depan origin/main: cukup leluhur salah satunya.
        return any(git(root, "merge-base", "--is-ancestor", commit, m, ok=None).returncode == 0
                   for m in mains)

    if on_main(theirs) and not on_main("HEAD"):
        return "ours", f"sisi theirs bagian dari garis utama ({', '.join(mains)}): sisi ours dinomori ulang"
    return "theirs", f"garis utama = {', '.join(mains)}: sisi theirs dinomori ulang"


def describe(root, sha):
    if not sha:
        return "?"
    names = git(root, "for-each-ref", "--points-at", sha, "--format=%(refname:short)", "refs/heads",
                ok=None).stdout.split()
    return names[0] if names else sha[:10]


def merge_file(ours, base, theirs):
    """`git merge-file` atas tiga teks -> hasil bila bersih, else None."""
    with tempfile.TemporaryDirectory(prefix="psm-merge-") as td:
        paths = []
        for tag, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = Path(td) / tag
            p.write_bytes(enc(text))
            paths.append(str(p))
        cp = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True)
    return dec(cp.stdout) if cp.returncode == 0 else None


def version_only(root, path, target, pattern):
    """Konflik yang hilang begitu ketiga sisi memakai versi `target` -> teks, else None."""
    b, o, t = stage(root, 1, path), stage(root, 2, path), stage(root, 3, path)
    if o is None or t is None:
        return None
    o, t = set_version(o, target, pattern), set_version(t, target, pattern)
    if o == t:
        return o
    return merge_file(o, set_version(b, target, pattern), t) if b is not None else None


def digest(text):
    return hashlib.sha256(enc(text)).hexdigest()


def cmd_merge(args):
    root, rel, name, prefix = locate(args.module_path)
    kind, theirs_sha, rebase_count = operation(root)
    report = {"status": "nothing_to_resolve", "operation": kind, "sides": None, "resolved": [],
              "unresolved": [], "awaiting_add": [], "remaining": [], "renumbered": [],
              "version": None, "version_check": None, "notes": []}
    if kind == "rebase" and rebase_count != 1:
        report["status"] = "rebase_multi_commit"
        report["notes"].append(
            f"branch yang di-rebase punya {rebase_count if rebase_count is not None else 'beberapa'} "
            "commit: sesudah penomoran ulang, commit berikutnya menempel ke skrip upgrade yang "
            "salah. Batalkan (`git rebase --abort`) lalu gabungkan dengan `git merge`, atau "
            "jadikan satu commit dulu")
        emit(report)
        return 1
    unmerged = unmerged_paths(root)
    state_path = git_path(root, "psm-parallel-merge.json")
    if not unmerged:
        if not args.dry_run:
            state_path.unlink(missing_ok=True)  # tak ada lagi yang dijaga
        if kind is None:
            report["notes"].append("tak ada merge/rebase yang sedang berhenti di checkout ini — "
                                   "jalankan di folder tempat git berhenti")
        # Konflik sudah habis, tetapi versi yang tertinggal saat menyelesaikan file utama dengan
        # tangan tetap harus tertangkap sebelum merge di-commit.
        report["version_check"] = version_check(root, rel, name)
        if kind and not report["version_check"]["ok"]:
            report["status"] = "partial"
            report["notes"] += report["version_check"]["problems"]
        emit(report)
        return 1 if report["status"] == "partial" else 0
    if kind == "rebase":
        report["sides"] = {"ours": "tujuan rebase (garis yang sudah ada)",
                           "theirs": f"commit branch yang di-rebase ({describe(root, theirs_sha)})"}
    else:
        report["sides"] = {"ours": f"checkout ini ({current_branch(root) or 'HEAD'})",
                           "theirs": f"yang digabungkan ({describe(root, theirs_sha)})"}
    labels = tuple(f" — {report['sides'][k]}" for k in ("ours", "theirs"))

    main_file, config_xml = f"{prefix}{name}.php", f"{prefix}config.xml"
    context_rel = f"_bmad/psm/memory/projects/{name}.md"
    upgrade_prefix = f"{prefix}upgrade/"
    writes, adds, removes = {}, [], []   # path -> teks ; path yang di-`git add` ; path dihapus
    handled = set()

    # Penjaga suntingan tangan: file psm yang sudah berubah sejak git/skrip ini menulisnya.
    # Catatannya hanya berlaku untuk merge yang sedang berjalan ini: merge yang dibatalkan lalu
    # diulang (commit sama) menulis ulang file penandanya, jadi capnya ikut dibandingkan.
    stamp = op_stamp(root)
    state = load_json(state_path.read_text(encoding="utf-8")) if state_path.is_file() else None
    written = (state.get("written", {}) if isinstance(state, dict) and state.get("head") == theirs_sha
               and state.get("stamp") == stamp else {})
    new_written = {}

    def hand_edited(path):
        target = root / path
        if not target.is_file():
            return False
        work = read_file(target)
        if path in written:
            return digest(work) != written[path]
        return not GIT_MARKER_RE.search(work)

    def done(path, text):
        writes[path] = text
        adds.append(path)
        report["resolved"].append(path)

    def left(path, text, why):
        if text is not None:
            writes[path] = text
            new_written[path] = digest(text)
        report["unresolved"].append({"path": path, "why": why})

    def settle(path, text, bad):
        left(path, text, "; ".join(bad)) if bad else done(path, text)

    def merge_context_file(path, b, o, t):
        with tempfile.TemporaryDirectory(prefix="psm-merge-") as td:
            files = {}
            for tag, text in (("base", b), ("ours", o), ("theirs", t)):
                if text is not None:
                    files[tag] = Path(td) / f"{tag}.md"
                    files[tag].write_bytes(enc(text))
            out = Path(td) / "out.md"
            cp = subprocess.run([sys.executable, str(CONTEXT_SCRIPT), "merge", "--base",
                                 str(files["base"]) if "base" in files else "-", "--ours",
                                 str(files["ours"]), "--theirs", str(files["theirs"]),
                                 "-o", str(out)], capture_output=True, text=True)
            merged = read_file(out) if out.is_file() else None
        info = load_json(cp.stdout) or {}
        if cp.returncode not in (0, 1) or merged is None:
            return left(path, None, f"ps-module-context.py merge gagal: {cp.stderr.strip()}")
        merged = like_eol(merged, o)
        if info.get("fact_conflicts"):
            report["notes"].append(f"{path}: {len(info['fact_conflicts'])} fakta diubah kedua sisi "
                                   "atau dihapus satu sisi — periksa lewat reconcile")
        if info.get("prose_merged"):
            report["notes"].append(f"{path}: seksi {', '.join(info['prose_merged'])} diubah kedua "
                                   "sisi; kedua isinya dipertahankan — baca ulang seksi itu")
        if info.get("multistore_one_sided"):
            report["notes"].append(
                f"{path}: hanya satu sisi mencatat keputusan multistore; nilai gabungan = "
                f"{info.get('multistore')}. Fungsi sisi lain dirancang di bawah nilai sebelumnya — "
                "tinjau lewat references/multistore.md")
        if cp.returncode == 1:
            return left(path, merged, "kedua sisi mencatat nilai multistore berbeda — tanyakan ke "
                                      "pengguna, tulis lewat ps-module-context.py multistore-set, "
                                      "lalu git add")
        done(path, merged)

    simple = {f"{prefix}{PLAN_MD}": lambda b, o, t: merge_plan_md(b, o, t, labels, report["notes"]),
              f"{prefix}{PLAN_JSON}": lambda b, o, t: merge_plan_json(b, o, t, report["notes"]),
              f"{prefix}{FACTS_JSON}": merge_facts_json,
              f"{prefix}{ROADMAP_MD}": lambda b, o, t: merge_plan_md(b, o, t, labels),
              f"{prefix}{ARCHIVE_JSON}": merge_archive_json,
              f"{prefix}{ARCHIVE_MD}": lambda b, o, t: (merge_log_text(b, o, t), []),
              f"{prefix}{MEMLOG}": lambda b, o, t: (merge_memlog(b, o, t), [])}
    clashes = {}  # versi -> path skrip upgrade yang dibuat kedua sisi
    for path in unmerged:
        is_context = path == context_rel or path.endswith("/" + context_rel)
        upgrade = UPGRADE_RE.match(path[len(upgrade_prefix):]) if path.startswith(upgrade_prefix) else None
        if not (path in simple or is_context or upgrade):
            continue  # file utama & config.xml ditangani di bawah; sisanya konflik kode
        b, o, t = stage(root, 1, path), stage(root, 2, path), stage(root, 3, path)
        if o is None or t is None:  # dihapus di satu sisi: bukan urusan skrip ini
            continue
        if upgrade:
            if b is None:
                handled.add(path)
                if hand_edited(path):
                    report["awaiting_add"].append(path)
                else:
                    clashes[upgrade.group(1)] = (path, o, t)
            continue
        handled.add(path)
        if hand_edited(path):
            report["awaiting_add"].append(path)
            if path in written:
                new_written[path] = written[path]
        elif is_context:
            merge_context_file(path, b, o, t)
        else:
            settle(path, *simple[path](b, o, t))

    # Skrip upgrade bernomor sama di kedua sisi: sisi yang masuk belakangan dinomori ulang.
    final_version = None
    keep_main = move_main = None
    if clashes:
        side, note = side_to_renumber(root, args.renumber, args.mainline, kind, theirs_sha)
        report["notes"].append(note)
        move_ref, keep_ref = ("HEAD", theirs_sha) if side == "ours" else (theirs_sha, "HEAD")

        def versions_in(ref):
            if not ref:
                return set()
            names = git(root, "ls-tree", "--name-only", ref, upgrade_prefix, ok=None).stdout.splitlines()
            return {m.group(1) for n in names for m in [UPGRADE_RE.match(posixpath.basename(n))] if m}

        def main_version(ref):
            return version_of(git(root, "show", f"{ref}:{main_file}", ok=None).stdout) if ref else None

        keep_versions, move_versions = versions_in(keep_ref), versions_in(move_ref)
        keep_main, move_main = main_version(keep_ref), main_version(move_ref)
        floor = max([*keep_versions, *clashes, *([keep_main] if keep_main else [])], key=vkey)
        mapping = plan_renumber(set(clashes), move_versions, keep_versions, floor)
        for old in sorted(mapping, key=vkey):
            new, old_path = mapping[old], f"{upgrade_prefix}upgrade-{old}.php"
            new_path = f"{upgrade_prefix}upgrade-{new}.php"
            if old in clashes:
                _path, o, t = clashes[old]
                keep, move = (t, o) if side == "ours" else (o, t)
                done(old_path, keep)
            elif (root / old_path).is_file():
                move = read_file(root / old_path)
                removes.append(old_path)
            else:
                continue  # skrip sisi itu yang tak ikut ke pohon kerja (mis. cherry-pick)
            moved = renumber_tokens(move, mapping)  # sekali jalan: tak berantai
            writes[new_path] = moved
            adds.append(new_path)
            report["renumbered"].append({"from": old, "to": new, "file": new_path, "side": side})
            if f"upgrade_module_{new.replace('.', '_')}" not in moved:
                report["notes"].append(f"{new_path}: fungsi upgrade_module_{old.replace('.', '_')} tak "
                                       "ditemukan — namai fungsinya sendiri")
        removes = [p for p in removes if p not in writes]

        # Rencana dan konteks sisi yang dipindah ikut ke nomor baru: item/seksi yang baru atau
        # berubah di sisi itu saja — nama lama kini milik fungsi sisi lain.
        base_ref = (git(root, "merge-base", "HEAD", theirs_sha, ok=None).stdout.strip()
                    if kind == "merge" else f"{theirs_sha}^")

        def at(ref, path):
            cp = git(root, "show", f"{ref}:{path}", ok=None) if ref else None
            return cp.stdout if cp and cp.returncode == 0 else ""

        def current(path):
            """Teks yang boleh disesuaikan: hasil run ini, atau file yang digabung git tanpa konflik."""
            if any(u["path"] == path for u in report["unresolved"]) or path in report["awaiting_add"]:
                return None
            if path in writes:
                return writes[path]
            return read_file(root / path) if path not in unmerged and (root / path).is_file() else None

        def rewrite(path, text):
            writes[path] = text
            if path not in adds:
                adds.append(path)

        plan_json_path, plan_md_path = f"{prefix}{PLAN_JSON}", f"{prefix}{PLAN_MD}"
        moved_fns = set(in_flight(plan_items(at(move_ref, plan_json_path))[0],
                                  plan_items(at(base_ref, plan_json_path))[0]))
        base_sections = split_plan_md(at(base_ref, plan_md_path))[1]
        moved_sections = {k for k, v in split_plan_md(at(move_ref, plan_md_path))[1].items()
                          if base_sections.get(k) != v}
        followed, by_hand = [], []
        for path, fn, keys in ((plan_json_path, renumber_plan_json, moved_fns),
                               (plan_md_path, renumber_plan_md, moved_sections)):
            if not mentions_old(at(move_ref, path), mapping):
                continue
            text = current(path)
            if text is None:
                by_hand.append(path)
                continue
            new_text, touched = fn(text, keys, mapping)
            if touched:
                rewrite(path, new_text)
                followed.append(f"{path} ({', '.join(touched)})")
        context_paths = [p for p in git(root, "ls-files", "-z", "--", context_rel, f"*/{context_rel}",
                                        ok=None).stdout.split("\0") if p]
        for ctx in context_paths[:1]:
            theirs_ctx = at(move_ref, ctx)
            claims = [mapping[o] for o in sorted(mapping, key=vkey)
                      if re.search(rf"kind=file\s+key=upgrade/upgrade-{re.escape(o)}\.php\s", theirs_ctx)]
            text = current(ctx) if claims else None
            if claims and text is None:
                by_hand.append(ctx)
            for new in claims if text is not None else []:
                with tempfile.TemporaryDirectory(prefix="psm-merge-") as td:
                    tmp = Path(td) / posixpath.basename(ctx)
                    tmp.write_bytes(enc(text))
                    cp = subprocess.run([sys.executable, str(CONTEXT_SCRIPT), "claim", "--path", str(tmp),
                                         "--kind", "file", "--key", f"upgrade/upgrade-{new}.php",
                                         "--status", "live", "--by", "psm-develop"],
                                        capture_output=True, text=True)
                    if cp.returncode == 0:
                        text = like_eol(read_file(tmp), text)
                        followed.append(f"{ctx} (fakta upgrade/upgrade-{new}.php)")
                    else:
                        by_hand.append(ctx)
            if claims and text is not None:
                rewrite(ctx, text)
        if followed:
            report["notes"].append("ikut dinomori ulang: " + "; ".join(followed))
        # Catatan riwayat (memlog, arsip, jurnal konteks) menyebut nomor saat kejadiannya: dibiarkan.
        skip = {plan_json_path, plan_md_path, main_file, config_xml, *context_paths,
                *(f"{prefix}{f}" for f in (MEMLOG, ARCHIVE_MD, ARCHIVE_JSON, FACTS_JSON,
                                              ROADMAP_MD))}
        changed = git(root, "diff", "--name-only", "-z", base_ref, move_ref, "--", rel,
                      ok=None).stdout.split("\0")
        stale = sorted(dict.fromkeys(by_hand + [
            p for p in changed
            if p and p not in skip and not p.startswith(upgrade_prefix) and (root / p).is_file()
            and mentions_old(read_file(root / p), mapping)]))
        if stale:
            report["notes"].append("masih menyebut nomor lama sisi yang dinomori ulang — sesuaikan "
                                   "sendiri: " + ", ".join(stale))
        tops = [*mapping.values(), *([keep_main] if keep_main else []),
                *([mapping.get(move_main, move_main)] if move_main else [])]
        final_version = max(tops, key=vkey) if tops else None

    # Versi module di file utama dan config.xml.
    for path, pattern, what in ((main_file, VERSION_RE, "$this->version"),
                                (config_xml, CONFIG_VERSION_RE, "<version>")):
        if path in unmerged:
            if hand_edited(path):
                handled.add(path)
                report["awaiting_add"].append(path)
                continue
            sides = [version_of(stage(root, n, path), pattern) for n in (2, 3)]
            target = max([v for v in [*sides, final_version] if v], key=vkey, default=None)
            text = version_only(root, path, target, pattern) if target else None
            if text is None or version_of(text, pattern) != target:
                if target:  # konflik lain di file itu, atau versinya bukan nilai literal
                    report["notes"].append(f"{path} masih konflik: saat menyelesaikannya set {what} "
                                           f"ke '{target}'")
                continue
            handled.add(path)
            done(path, text)
            if path == main_file:
                final_version = target
        elif final_version and (root / path).is_file():
            text = read_file(root / path)
            cur = version_of(text, pattern)
            if cur is None:
                report["unresolved"].append({"path": path, "why": f"{what} tak terbaca sebagai nilai "
                                             f"literal — set versi module ke '{final_version}' sendiri"})
            elif vkey(cur) < vkey(final_version):
                writes[path] = set_version(text, final_version, pattern)
                adds.append(path)

    report["version"] = final_version
    report["remaining"] = [p for p in unmerged if p not in handled]
    if report["awaiting_add"]:
        report["notes"].append("awaiting_add: sudah disunting sejak ditulis git/skrip ini, tak "
                               "ditimpa — `git add` bila isinya sudah benar")
    report["version_check"] = version_check(root, rel, name, writes, removes)
    report["notes"] += report["version_check"]["problems"] + report["version_check"]["warnings"]
    clean = not (report["unresolved"] or report["remaining"] or report["awaiting_add"]
                 or report["version_check"]["problems"])
    report["status"] = "resolved" if clean else "partial"
    if not args.dry_run:
        for path, text in writes.items():
            write_file(root / path, text)
        for path in removes:
            (root / path).unlink(missing_ok=True)
        staged = [p for p in dict.fromkeys(adds + removes)
                  if not any(u["path"] == p for u in report["unresolved"])]
        if staged:
            git(root, "add", "-A", "--", *staged)
        if new_written:
            write_file(state_path, json.dumps({"head": theirs_sha, "stamp": stamp, "written": new_written}))
        else:
            state_path.unlink(missing_ok=True)
    else:
        report["dry_run"] = True
    emit(report)
    return 0 if clean else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kerja paralel atas satu module: worktree, cek "
                                 "tumpang-tindih, dan penggabung saat merge.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ps = sub.add_parser("start", help="buat worktree + branch untuk satu fungsi")
    ps.add_argument("module_path")
    ps.add_argument("--name", required=True, help="nama pendek fungsi (slug), jadi nama branch & folder")
    ps.add_argument("--function", action="append",
                    help="nama fungsi milik worktree ini, persis seperti di rencana bila sudah "
                    "direncanakan (default: --name); ulangi untuk tiap fungsi sebuah fase")
    ps.add_argument("--base", help="commit awal (default HEAD)")
    ps.add_argument("--dir", help="folder worktree (default: <repo>-<module>-<slug> di sebelah "
                    "checkout utama)")
    ps.add_argument("--allow-dirty", action="store_true",
                    help="lanjut walau module punya perubahan belum di-commit")
    ps.add_argument("--over-limit", action="store_true",
                    help=f"lanjut walau sudah ada {MAX_SESSIONS} worktree paralel untuk module ini")
    ps.add_argument("--dry-run", action="store_true")
    ps.set_defaults(func=cmd_start)
    pc = sub.add_parser("check", help="keadaan paralel module: pemilik, tumpang-tindih, merge")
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
