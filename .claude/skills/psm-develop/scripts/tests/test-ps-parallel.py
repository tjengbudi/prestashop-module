#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Tes ps-parallel.py atas repo git sungguhan di folder sementara.

Kontrak: (1) start membuat worktree + branch dan menyalin setelan pribadi; (2) check melaporkan
tumpang-tindih antar rencana yang sedang dikerjakan di worktree lain; (3) merge menyelesaikan
file rencana, memlog, konteks module dan bentrok nomor versi tanpa tangan, dan meninggalkan yang
tak punya satu jawaban benar. Jalankan: uv run scripts/tests/test-ps-parallel.py
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "ps-parallel.py"
INVENTORY = HERE.parent / "ps-module-inventory.py"
REL = "modules/mymod"
CTX = "_bmad/psm/memory/projects/mymod.md"


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def git(cwd, *args, ok=True):
    cp = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                         "-c", "commit.gpgsign=false", "-c", "core.editor=true", *args],
                        capture_output=True, text=True)
    if ok and cp.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {cp.stderr or cp.stdout}")
    return cp


def run(*args):
    cp = subprocess.run([sys.executable, str(SCRIPT), *[str(a) for a in args]],
                        capture_output=True, text=True)
    try:
        out = json.loads(cp.stdout) if cp.stdout.strip() else {}
    except ValueError:
        out = {}
    return cp.returncode, out, cp.stderr


def main_php(version, extra=""):
    return ("<?php\nclass Mymod extends Module\n{\n    public function __construct()\n    {\n"
            f"        $this->name = 'mymod';\n        $this->version = '{version}';\n    }}\n{extra}}}\n")


def plan_md(sections):
    return "# Rencana mymod\n\nMultistore: tidak (source: default)\n\n" + "\n".join(
        f"## {fn}\nStatus: {st}\n{body}\n" for fn, st, body in sections)


def plan_json(items, **extra):
    return json.dumps({"items": [{"function": fn, "status": st, **res} for fn, st, res in items],
                       **extra}, indent=2) + "\n"


def context(keputusan=(), fakta=(), jurnal=()):
    return ("# Konteks module mymod\n\nSeeded 2026-01-01 from x.\n\n"
            "## Module conventions <!-- psm:konvensi -->\n_hint_\n\n"
            "## Decisions <!-- psm:keputusan -->\n" + "\n".join(keputusan) + "\n\n"
            "## Reconciled facts <!-- psm:fakta -->\n" + "\n".join(fakta) + "\n\n"
            "## Journal <!-- psm:jurnal -->\n" + "\n".join(jurnal) + "\n")


def memlog(entries):
    return "---\nskill: psm-develop\nupdated: 2026-01-01T10:00\n---\n\n" + "\n".join(entries) + "\n"


def write(root, files):
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


BASE_ITEM = ("Banner", "diterapkan", {"insert_files": ["mymod.php"], "add_hooks": ["displayHome"]})


def make_repo(td):
    root = Path(td) / "shop"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, {
        ".gitignore": "_bmad/custom/*.user.toml\n.claude/settings.local.json\nmodules/mymod/vendor/\n",
        ".claude/settings.local.json": "{}\n",
        f"{REL}/vendor/autoload.php": "<?php\n",
        "_bmad/config.toml": "[modules.psm]\n",
        "_bmad/custom/config.user.toml": "[modules.psm]\ncommunication_language = \"Indonesia\"\n",
        f"{REL}/mymod.php": main_php("1.1.0"),
        f"{REL}/config.xml": "<module><version><![CDATA[1.1.0]]></version></module>\n",
        f"{REL}/upgrade/upgrade-1.1.0.php": "<?php\nfunction upgrade_module_1_1_0($m) { return true; }\n",
        f"{REL}/.psm-develop-plan.md": plan_md([("Banner", "diterapkan", "banner di home")]),
        f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM], verify_attempts=0),
        f"{REL}/.memlog.md": memlog(["- (event) awal"]),
        CTX: context(jurnal=["- (note) awal"],
                     fakta=["- Fakta: kind=file key=mymod.php status=live sejak=2026-01-01 oleh=psm-develop"]),
    })
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "awal")
    return root


def feature(root, branch, fn, slug, *, version="1.2.0", hooks=("displayPayment",), tables=(),
            base_section=None, multistore=None, shared_code=None):
    """Satu branch fungsi: tiap file psm disentuh, plus skrip upgrade bernomor `version`."""
    git(root, "checkout", "-q", "-b", branch, "main")
    under = version.replace(".", "_")
    res = {"insert_files": [f"{slug}.php"], "add_hooks": list(hooks), "add_tables": list(tables)}
    sections = [("Banner", "diterapkan", base_section or "banner di home"), (fn, "diterapkan", f"rencana {fn}")]
    keputusan = [f"- 2026-02-01 \u2014 multistore={multistore}: dari {slug}"] if multistore else []
    write(root, {
        f"{REL}/{slug}.php": f"<?php\n// {fn}\n",
        f"{REL}/mymod.php": main_php(version, shared_code or ""),
        f"{REL}/upgrade/upgrade-{version}.php":
            f"<?php\n// milik {slug}\nfunction upgrade_module_{under}($m) {{ return '{slug}'; }}\n",
        f"{REL}/.psm-develop-plan.md": plan_md(sections),
        f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, (fn, "diterapkan", res)],
                                                   verify_attempts=1 if slug == "qr" else 2),
        f"{REL}/.memlog.md": memlog(["- (event) awal", f"- (event) {fn} diterapkan"]).replace(
            "10:00", "11:00" if slug == "qr" else "12:00"),
        CTX: context(keputusan=keputusan, jurnal=["- (note) awal", f"- (event by psm-develop) {fn} selesai"],
                     fakta=["- Fakta: kind=file key=mymod.php status=live sejak=2026-01-01 oleh=psm-develop",
                            f"- Fakta: kind=file key={slug}.php status=live sejak=2026-02-01 oleh=psm-develop"]),
    })
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", fn)
    git(root, "checkout", "-q", "main")


def read(root, rel):
    return (Path(root) / rel).read_text(encoding="utf-8")


def commit_on(root, branch, files, msg="ubah", new_from=None):
    """Satu commit berisi `files` di `branch` (dibuat dari `new_from` bila diberi), lalu kembali ke main."""
    git(root, "checkout", "-q", *(["-b", branch, new_from] if new_from else [branch]))
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", msg)
    git(root, "checkout", "-q", "main")


def upgrade_php(version, owner, body="return true;"):
    return f"<?php\n// milik {owner}\nfunction upgrade_module_{version.replace('.', '_')}($m) {{ {body} }}\n"


def unmerged(root):
    return git(root, "diff", "--name-only", "--diff-filter=U").stdout.split()


def load_script():
    spec = importlib.util.spec_from_file_location("ps_parallel", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_start():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        rc, out, _ = run("start", root / REL, "--name", "qr", "--dry-run")
        target = Path(td) / "shop-mymod-qr"
        ok &= check("start --dry-run: melapor tanpa membuat apa pun",
                    rc == 0 and out["status"] == "dry-run" and not target.exists()
                    and out["branch"] == "psm/mymod/qr")
        rc, out, _ = run("start", root / REL, "--name", "qr")
        ok &= check("start: worktree + branch dibuat di sebelah repo, module ada di dalamnya",
                    rc == 0 and out["status"] == "created" and (target / REL / "mymod.php").is_file()
                    and out["module_path"] == str(target / REL)
                    and git(target, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "psm/mymod/qr")
        ok &= check("start: setelan pribadi yang di-gitignore ikut disalin",
                    (target / "_bmad/custom/config.user.toml").is_file()
                    and (target / ".claude/settings.local.json").is_file()
                    and out["copied"] == ["_bmad/custom/config.user.toml", ".claude/settings.local.json"])
        ok &= check("start: isi ter-gitignore yang tak ikut (vendor/) dilaporkan",
                    f"{REL}/vendor/" in out["ignored_not_copied"] and not (target / REL / "vendor").exists())
        rc, st, _ = run("check", target / REL)
        ok &= check("start: fungsi milik worktree tercatat (default = --name) dan terbaca dari worktree itu",
                    out["functions"] == ["qr"] and st["own"]["functions"] == ["qr"] and st["sessions"] == ["psm/mymod/qr"])
        rc, out, _ = run("start", target / REL, "--name", "anak")
        ok &= check("start dari dalam branch paralel tanpa --base -> exit 1, tak dibuat",
                    rc == 1 and out["status"] == "on_parallel_branch" and not (Path(td) / "shop-mymod-anak").exists())
        rc, out, _ = run("start", target / REL, "--name", "anak", "--base", "main", "--dry-run")
        ok &= check("start dari worktree dengan --base: folder tetap di sebelah checkout utama",
                    rc == 0 and out["worktree"] == str(Path(td).resolve() / "shop-mymod-anak"))
        rc, _, err = run("start", root / REL, "--name", "qr")
        ok &= check("start: folder/branch sudah ada -> exit 2", rc == 2 and "sudah ada" in err)
        rc, _, _ = run("start", root / REL, "--name", "QR Dinamis")
        ok &= check("start: nama tak sah -> exit 2", rc == 2)
        (root / REL / "mymod.php").write_text(main_php("1.1.0", "    // belum di-commit\n"))
        rc, out, _ = run("start", root / REL, "--name", "cron")
        ok &= check("start: module punya perubahan belum di-commit -> exit 1, tak dibuat",
                    rc == 1 and out["status"] == "dirty" and not (Path(td) / "shop-mymod-cron").exists())
        rc, out, _ = run("start", root / REL, "--name", "cron", "--allow-dirty")
        ok &= check("start --allow-dirty: tetap dibuat", rc == 0 and out["status"] == "created")
        rc, out, _ = run("start", root / REL, "--name", "pdf", "--function", "Ekspor PDF", "--allow-dirty")
        ok &= check("start --function: nama fungsi dicatat apa adanya",
                    rc == 0 and git(root, "config", "branch.psm/mymod/pdf.psm-function").stdout.strip() == "Ekspor PDF")
        rc, out, _ = run("start", root / REL, "--name", "keempat", "--allow-dirty")
        ok &= check("start: worktree keempat untuk module yang sama -> exit 1 (limit), tak dibuat",
                    rc == 1 and out["status"] == "limit" and len(out["sessions"]) == 3 and len(out["active"]) == 3
                    and not (Path(td) / "shop-mymod-keempat").exists())
        rc, out, _ = run("start", root / REL, "--name", "keempat", "--allow-dirty", "--over-limit")
        ok &= check("start --over-limit: tetap dibuat", rc == 0 and out["status"] == "created")
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        with open(root / CTX, "a", encoding="utf-8") as fh:
            fh.write("- (note) belum di-commit\n")
        rc, out, _ = run("start", root / REL, "--name", "qr")
        ok &= check("start: hanya konteks module yang belum di-commit -> tetap dirty",
                    rc == 1 and out["status"] == "dirty" and out["dirty"] == [CTX])
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        write(root, {f"{REL}/.psm-develop-plan.json": plan_json([
            BASE_ITEM, ("QR", "direncanakan", {}), ("Pengingat", "direncanakan", {})])})
        git(root, "commit", "-qam", "rencana dua fungsi")
        rc, out, _ = run("start", root / REL, "--name", "qr", "--function", "qr")
        ok &= check("start: fungsi dikenali di rencana; item terbuka lain disebut bukan miliknya",
                    rc == 0 and out["functions_not_in_plan"] == [] and out["open_items_at_base"] == ["Pengingat"])
    with tempfile.TemporaryDirectory() as td:
        # A roadmap phase holds several functions (prestawp 2026-12-31: only the first was recorded).
        root = make_repo(td)
        write(root, {f"{REL}/.psm-develop-plan.json": plan_json([
            BASE_ITEM, ("QR", "direncanakan", {}), ("Pengingat", "direncanakan", {}), ("PDF", "direncanakan", {})])})
        git(root, "commit", "-qam", "plan of a phase")
        rc, out, _ = run("start", root / REL, "--name", "phase-2", "--function", "QR",
                         "--function", "Pengingat", "--function", " qr ", "--function", "Later")
        rc2, st, _ = run("check", Path(td) / "shop-mymod-phase-2" / REL)
        ok &= check("start: --function repeats -> every function is owned once, in order",
                    rc == 0 and out["functions"] == ["QR", "Pengingat", "Later"]
                    and out["functions_not_in_plan"] == ["Later"] and out["open_items_at_base"] == ["PDF"]
                    and st["own"]["functions"] == ["QR", "Pengingat", "Later"]
                    and st["in_flight"] == ["Pengingat", "QR"])
        rc, st, _ = run("check", root / REL)
        ok &= check("check: a worktree with one unplanned function counts as unplanned",
                    st["unplanned"] == ["psm/mymod/phase-2"] and st["others"][0]["planned"] is False)
    with tempfile.TemporaryDirectory() as td:
        # carousel keeps psm out of git: its worktrees had no skills until they were copied by hand.
        root = make_repo(td)
        ok &= check("start: psm in git -> the context travels with a merge",
                    run("start", root / REL, "--name", "a", "--dry-run")[1]["context_in_git"] is True)
        git(root, "rm", "-rq", "--cached", "_bmad")
        write(root, {".claude/skills/psm-develop/SKILL.md": "x\n",
                     ".claude/skills/psm-develop/__pycache__/a.pyc": "x",
                     ".claude/agents/mine.md": "tracked\n"})
        with open(root / ".gitignore", "a", encoding="utf-8") as fh:
            fh.write("\n/_bmad/\n/.claude/skills/\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "psm out of git")
        rc, out, err = run("start", root / REL, "--name", "qr")
        w = Path(td) / "shop-mymod-qr"
        ok &= check("start: psm folders ignored as a whole are copied, without caches",
                    rc == 0 and (w / ".claude/skills/psm-develop/SKILL.md").is_file() and (w / CTX).is_file()
                    and not (w / ".claude/skills/psm-develop/__pycache__").exists()
                    and out["copied"][:2] == [".claude/skills", "_bmad"]
                    and not any(p.startswith(("_bmad", ".claude/skills")) for p in out["ignored_not_copied"]))
        ok &= check("start: context_in_git false when the context is ignored; personal settings came along",
                    out["context_in_git"] is False and (w / "_bmad/custom/config.user.toml").is_file())
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "mymod").mkdir()
        rc, _, err = run("start", Path(td) / "mymod", "--name", "x")
        ok &= check("start: bukan repo git -> exit 2", rc == 2 and "git" in err)
    return ok


def test_check():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        rc, out, _ = run("check", root / REL)
        ok &= check("check: tanpa worktree lain -> bersih", rc == 0 and out["others"] == [] and not out["overlap"])
        run("start", root / REL, "--name", "qr")
        run("start", root / REL, "--name", "cron")
        a, b = Path(td) / "shop-mymod-qr", Path(td) / "shop-mymod-cron"
        qr = ("QR", "direncanakan", {"insert_files": ["mymod.php", "qr.php"], "add_hooks": ["displayPayment"]})
        cron = ("Pengingat", "direncanakan",
                {"insert_files": ["cron.php"], "add_hooks": ["displayPayment"], "add_tables": ["mymod_reminder"]})
        write(a, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr])})
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, cron])})
        rc, out, _ = run("check", a / REL)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        ok &= check("check: hook sama di dua rencana yang sedang dikerjakan -> tumpang-tindih, exit 1",
                    rc == 1 and out["overlap"] and out["in_flight"] == ["QR"] and other["in_flight"] == ["Pengingat"]
                    and {"kind": "hook", "key": "displaypayment", "ours": "QR", "theirs": "Pengingat",
                         "routine": False} in other["overlaps"])
        ok &= check("check: item lama yang sama di kedua sisi (mymod.php milik Banner) tak dihitung",
                    all(o["key"] != "displayHome" for o in other["overlaps"]))
        cron[2]["add_hooks"] = ["actionCronJob"]
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, cron])})
        rc, out, _ = run("check", a / REL)
        ok &= check("check: sumber daya berbeda -> bersih, exit 0", rc == 0 and not out["overlap"])
        cron[2]["insert_files"] = ["cron.php", "qr.php"]
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, cron, ("QR", "direncanakan", {})])})
        rc, out, _ = run("check", a / REL)
        kinds = {(o["kind"], o["key"]) for x in out["others"] for o in x["overlaps"]}
        ok &= check("check: file sama dan nama fungsi sama dilaporkan",
                    rc == 1 and ("file", "qr.php") in kinds and ("function", "QR") in kinds)
        (b / REL / ".psm-develop-plan.json").unlink()
        rc, out, _ = run("check", a / REL)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        ok &= check("check: worktree lain tanpa rencana -> plan_found false, bersih",
                    rc == 0 and other["plan_found"] is False)
        write(b, {f"{REL}/.psm-develop-plan.json": "{ bukan json"})
        rc, out, _ = run("check", a / REL)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        ok &= check("check: rencana worktree lain tak terbaca -> dilaporkan, exit 1 (bukan 'kosong')",
                    rc == 1 and other["plan_unreadable"] is True and not out["overlap"])
        write(b, {f"{REL}/.psm-develop-plan.json": json.dumps({"items": [
            {"function": "Pengingat", "add_hooks": 5, "insert_files": "./qr.php", "add_tables": [None, 7]}]})})
        rc, out, _ = run("check", a / REL)
        kinds = {(o["kind"], o["key"]) for x in out["others"] for o in x["overlaps"]}
        ok &= check("check: field bertipe salah tak membuat crash; string tunggal dan './' dinormalkan",
                    rc == 1 and kinds == {("file", "qr.php")})
    with tempfile.TemporaryDirectory() as td:
        # Alur paling umum: psm-plan merencanakan dua fungsi, rencananya di-commit, baru dicabang.
        root = make_repo(td)
        qr = ("QR", "direncanakan", {"insert_files": ["mymod.php", "qr.php"], "add_hooks": ["displayPayment"]})
        cron = ("Pengingat", "direncanakan", {"insert_files": ["mymod.php", "cron.php"], "add_hooks": ["DisplayPayment"]})
        write(root, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr, cron])})
        git(root, "commit", "-qam", "rencana dua fungsi")
        run("start", root / REL, "--name", "qr", "--function", "QR")
        run("start", root / REL, "--name", "cron", "--function", "pengingat")
        a, b = Path(td) / "shop-mymod-qr", Path(td) / "shop-mymod-cron"
        rc, out, _ = run("check", a / REL)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        ok &= check("check: item yang sudah direncanakan sebelum cabang dihitung lewat pemilik worktree",
                    rc == 1 and out["own"]["functions"] == ["QR"] and out["in_flight"] == ["QR"]
                    and other["functions"] == ["pengingat"] and other["in_flight"] == ["Pengingat"]
                    and {"kind": "hook", "key": "displaypayment", "ours": "QR", "theirs": "Pengingat",
                         "routine": False} in other["overlaps"])
        ok &= check("check: file utama yang disentuh keduanya ditandai rutin",
                    {"kind": "file", "key": "mymod.php", "ours": "QR", "theirs": "Pengingat",
                     "routine": True} in other["overlaps"] and out["routine_overlap"] is True)
        cron[2]["add_hooks"] = ["actionCronJob"]
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr, cron])})
        rc, out, _ = run("check", a / REL)
        ok &= check("check: hanya file utama yang sama -> bukan tumpang-tindih, exit 0",
                    rc == 0 and out["overlap"] is False and out["routine_overlap"] is True)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        ok &= check("check: fungsi worktree lain yang sudah punya item rencana -> planned, tak ada 'unplanned'",
                    other["planned"] is True and out["unplanned"] == []
                    and out["version_check"]["ok"] is True and out["version_check"]["main"] == "1.1.0")
        qr2 = ("QR", "direncanakan", {"insert_files": ["mymod.php", "translations/mymod.id.xlf"],
                                      "create_files": ["upgrade/upgrade-1.2.0.php", "classes/Kode.php"]})
        cron2 = ("Pengingat", "direncanakan", {"insert_files": ["translations/mymod.id.xlf"],
                                               "create_files": ["upgrade/upgrade-1.2.0.php", "./classes/Kode.php"]})
        cron0 = ("Pengingat", "direncanakan", {"insert_files": ["mymod.php", "cron.php"], "add_hooks": ["DisplayPayment"]})
        write(a, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr2, cron0])})   # cron0 = seperti di dasar
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr, cron2])})
        rc, out, _ = run("check", a / REL)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        flags = {(o["key"], o["routine"]) for o in other["overlaps"]}
        ok &= check("check: file yang DIBUAT kedua fungsi terlihat; terjemahan dan skrip upgrade rutin, class baru tidak",
                    rc == 1 and flags == {("translations/mymod.id.xlf", True), ("upgrade/upgrade-1.2.0.php", True),
                                          ("classes/Kode.php", False)})
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr])})   # rencana Pengingat belum ditulis
        rc, out, _ = run("check", a / REL)
        other = next(o for o in out["others"] if o["worktree"] == str(b.resolve()))
        ok &= check("check: worktree lain yang fungsinya belum direncanakan -> disebut di 'unplanned' (cek belum lengkap)",
                    rc == 0 and other["planned"] is False and out["unplanned"] == ["psm/mymod/cron"])
        write(a, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr, cron])})
        write(b, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr, cron])})
        rc, out, _ = run("check", root / REL)
        ok &= check("check dari checkout utama: tak punya fungsi sendiri, melihat kedua sesi",
                    rc == 0 and out["own"] is None and out["in_flight"] == []
                    and sorted(out["sessions"]) == ["psm/mymod/cron", "psm/mymod/qr"])
        write(root, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr, cron, ("pengingat stok", "direncanakan", {})])})
        git(root, "config", "branch.psm/mymod/cron.psm-function", "Pengingat  Stok")
        rc, out, _ = run("check", root / REL)
        kinds = {(o["kind"], o["theirs"]) for x in out["others"] for o in x["overlaps"]}
        ok &= check("check: fungsi baru bernama sama dengan milik worktree lain (belum ada itemnya) -> tumpang-tindih",
                    rc == 1 and ("function", "Pengingat  Stok") in kinds)
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        run("start", root / REL, "--name", "qr", "--function", "QR")
        run("start", root / REL, "--name", "cron", "--function", "Pengingat")
        a, b = Path(td) / "shop-mymod-qr", Path(td) / "shop-mymod-cron"
        qr = ("QR", "diterapkan", {"insert_files": ["mymod.php", "shared.php"]})
        cron = ("Pengingat", "diterapkan", {"insert_files": ["shared.php"]})
        write(root, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, ("QR", "direncanakan", qr[2])])})
        rc, out, _ = run("check", root / REL)
        fresh = next(o for o in out["others"] if o["branch"] == "psm/mymod/qr")
        ok &= check("check: worktree baru tanpa commit bukan 'sudah masuk' (fungsinya tetap dihitung)",
                    fresh["merged"] is False and rc == 1
                    and any(o["kind"] == "function" for o in fresh["overlaps"]))
        git(root, "checkout", "-q", "--", ".")
        for wt, item in ((a, qr), (b, cron)):
            write(wt, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, item])})
            git(wt, "add", "-A")
            git(wt, "commit", "-q", "-m", item[0])
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        rc, out, _ = run("check", root / REL)
        got = {o["branch"]: o for o in out["others"]}
        ok &= check("check: worktree yang branch-nya sudah masuk -> merged, tak dihitung tumpang-tindih",
                    got["psm/mymod/qr"]["merged"] is True and got["psm/mymod/qr"]["overlaps"] == []
                    and out["merged_unvalidated"] == ["psm/mymod/qr"])
        ok &= check("check: active = sesi lain yang masih berjalan saja; sessions tetap memuat semuanya",
                    out["active"] == ["psm/mymod/cron"]
                    and sorted(out["sessions"]) == ["psm/mymod/cron", "psm/mymod/qr"])
        rc_b, out_b, _ = run("check", b / REL)
        ok &= check("check: dari worktree sendiri, active tak memuat diri sendiri",
                    out_b["active"] == ["psm/mymod/qr"] and out_b["own"]["functions"] == ["Pengingat"])
        ok &= check("check: worktree lain yang belum masuk tetap dihitung terhadap fungsi yang baru masuk",
                    rc == 1 and got["psm/mymod/cron"]["merged"] is False
                    and any(o["key"] == "shared.php" and o["ours"] == "QR" for o in got["psm/mymod/cron"]["overlaps"]))
        git(root, "merge", "--no-commit", "--no-ff", "psm/mymod/cron", ok=False)
        run("merge", root / REL)
        rc, out, _ = run("check", root / REL)
        got = {o["branch"]: o for o in out["others"]}
        ok &= check("check: branch yang sedang digabungkan (belum di-commit) juga tak dihitung -> exit 0",
                    rc == 0 and out["merging"] is True and not out["overlap"]
                    and got["psm/mymod/cron"]["merged"] is True)
        git(root, "commit", "-q", "--no-edit")
        rc, out, _ = run("check", root / REL)
        ok &= check("check: semua branch sudah masuk -> active kosong walau worktree belum dihapus",
                    out["active"] == [] and len(out["sessions"]) == 2)
        rc, out, _ = run("start", root / REL, "--name", "baru", "--dry-run")
        ok &= check("start: worktree yang sudah masuk tak dihitung ke batas",
                    rc == 0 and out["active"] == [] and len(out["sessions"]) == 2)
        qr2 = ("QR", "diterapkan", {"insert_files": ["mymod.php", "shared.php", "lagi.php"]})
        write(a, {f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, qr2])})
        rc, out, _ = run("check", root / REL)
        got = {o["branch"]: o for o in out["others"]}
        ok &= check("check: worktree yang sudah masuk lalu dikerjakan lagi -> dihitung lagi",
                    rc == 1 and got["psm/mymod/qr"]["merged"] is False and got["psm/mymod/cron"]["merged"] is True)
        rc, out, _ = run("check", b / REL)
        ok &= check("check: dari worktree lain, checkout utama (bukan buatan start) tak pernah 'merged'",
                    all(o["merged"] is False for o in out["others"] if o["worktree"] == str(root.resolve())))
    with tempfile.TemporaryDirectory() as td:
        # Snapshot worktrees (ps-snapshot.py) carry a marker in their own git dir.
        root = make_repo(td)
        head = git(root, "rev-parse", "HEAD").stdout.strip()
        snap, plain, foreign = (Path(td) / n for n in ("snap", "plain", "foreign"))
        for wt in (snap, plain, foreign):
            git(root, "worktree", "add", "--detach", str(wt), head)

        def mark(wt, module):
            gd = Path(git(wt, "rev-parse", "--absolute-git-dir").stdout.strip())
            (gd / "psm-snapshot.json").write_text(json.dumps(
                {"module": module, "rel": REL, "commit": head, "functions": ["QR"]}), encoding="utf-8")
        mark(snap, "mymod")
        mark(foreign, "othermod")
        rc, out, _ = run("check", root / REL)
        listed = {o["worktree"] for o in out["others"]}
        ok &= check("check: a marked worktree of this module is listed under `snapshots`, not `others`",
                    rc == 0 and out["snapshots"] == [{"worktree": str(snap.resolve()), "commit": head,
                                                      "functions": ["QR"]}]
                    and str(snap.resolve()) not in listed)
        ok &= check("check: an unmarked worktree stays in `others`; a snapshot of another module is in neither",
                    str(plain.resolve()) in listed and str(foreign.resolve()) not in listed)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "mymod").mkdir()
        rc, out, _ = run("check", Path(td) / "mymod")
        ok &= check("check: bukan repo git -> git false, exit 0 (bukan galat)",
                    rc == 0 and out["git"] is False and out["others"] == []
                    and out["snapshots"] == [])
        rc, _, err = run("check", Path(td) / "tak-ada")
        ok &= check("check: folder module tak ada -> exit 2", rc == 2 and "bukan folder" in err)
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        base = git(root, "rev-parse", "HEAD").stdout.strip()
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",))
        for slug in ("qr", "cron"):  # seperti dibuat `start`
            git(root, "config", f"branch.psm/mymod/{slug}.psm-module", "mymod")
            git(root, "config", f"branch.psm/mymod/{slug}.psm-base", base)
        rc, out, _ = run("check", root / REL)
        ok &= check("check: branch yang belum masuk tak disebut merged", out["merged_unvalidated"] == [])
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        rc, out, _ = run("check", root / REL)
        ok &= check("check: git berhenti di tengah merge -> merging true",
                    out["merging"] is True and out["merged_unvalidated"] == ["psm/mymod/qr"])
        run("merge", root / REL)
        rc, out, _ = run("check", root / REL)
        ok &= check("check: konflik habis tapi merge belum di-commit -> masih merging",
                    out["merging"] is True and unmerged(root) == [])
        git(root, "commit", "-q", "--no-edit")
        rc, out, _ = run("check", root / REL)
        ok &= check("check: branch yang sudah masuk tapi belum divonis sesudah merge disebut",
                    out["merging"] is False and out["merged_unvalidated"] == ["psm/mymod/cron", "psm/mymod/qr"])
        with open(root / REL / ".memlog.md", "a", encoding="utf-8") as fh:
            fh.write("- (event) pasca-merge psm/mymod/qr: ready\n")
        rc, out, _ = run("check", root / REL)
        ok &= check("check: baris 'pasca-merge <branch>' di memlog menutupnya",
                    out["merged_unvalidated"] == ["psm/mymod/cron"])
    return ok


def test_merge_clean():
    """Dua branch menyentuh keempat titik: semuanya selesai tanpa tangan, merge bisa di-commit."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",), tables=("mymod_reminder",))
        rc, out, _ = run("merge", root / REL)
        ok &= check("merge tanpa merge yang berjalan -> nothing_to_resolve + petunjuk salah folder",
                    rc == 0 and out["status"] == "nothing_to_resolve" and out["operation"] is None
                    and any("folder tempat git berhenti" in n for n in out["notes"]))
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        cp = git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        unmerged = git(root, "diff", "--name-only", "--diff-filter=U").stdout.split()
        ok &= check("kontrol: git berhenti dengan konflik di file psm dan skrip upgrade",
                    cp.returncode != 0 and f"{REL}/.psm-develop-plan.json" in unmerged
                    and f"{REL}/upgrade/upgrade-1.2.0.php" in unmerged)
        rc, dry, _ = run("merge", root / REL, "--dry-run")
        ok &= check("merge --dry-run: melapor, konflik masih ada",
                    dry.get("dry_run") and git(root, "diff", "--name-only", "--diff-filter=U").stdout.strip())
        rc, out, _ = run("merge", root / REL)
        ok &= check("merge: semua selesai, exit 0, tak ada yang tersisa",
                    rc == 0 and out["status"] == "resolved" and not out["unresolved"] and not out["remaining"]
                    and not git(root, "diff", "--name-only", "--diff-filter=U").stdout.strip())
        md = read(root, f"{REL}/.psm-develop-plan.md")
        ok &= check("rencana .md: seksi kedua branch ada, seksi lama sekali, pembuka utuh",
                    "## QR" in md and "## Pengingat" in md and md.count("## Banner") == 1
                    and md.count("Multistore: tidak (source: default)") == 1 and "<<<<<<<" not in md)
        plan = json.loads(read(root, f"{REL}/.psm-develop-plan.json"))
        ok &= check("rencana .json: item kedua branch, verify_attempts terbesar",
                    [i["function"] for i in plan["items"]] == ["Banner", "QR", "Pengingat"]
                    and plan["verify_attempts"] == 2)
        pair = subprocess.run([sys.executable, str(INVENTORY), str(root / REL), "--pair-check"],
                              capture_output=True, text=True)
        ok &= check("pasangan rencana hasil gabung lolos --pair-check",
                    pair.returncode == 0 and json.loads(pair.stdout)["ok"])
        log = read(root, f"{REL}/.memlog.md")
        ok &= check("memlog: entri kedua branch, cap 'updated' terbaru",
                    "QR diterapkan" in log and "Pengingat diterapkan" in log and log.count("- (event) awal") == 1
                    and "updated: 2026-01-01T12:00" in log)
        ctx = read(root, CTX)
        ok &= check("konteks module: jurnal dan fakta kedua branch",
                    "QR selesai" in ctx and "Pengingat selesai" in ctx and "key=qr.php" in ctx
                    and "key=cron.php" in ctx and ctx.count("key=mymod.php") == 1)
        kept, moved = read(root, f"{REL}/upgrade/upgrade-1.2.0.php"), read(root, f"{REL}/upgrade/upgrade-1.2.1.php")
        ok &= check("skrip upgrade: yang masuk dulu tetap 1.2.0, yang belakangan jadi 1.2.1 + nama fungsinya",
                    "milik qr" in kept and "upgrade_module_1_2_0" in kept and "milik cron" in moved
                    and "upgrade_module_1_2_1(" in moved and "upgrade_module_1_2_0" not in moved
                    and out["renumbered"] == [{"from": "1.2.0", "to": "1.2.1",
                                               "file": f"{REL}/upgrade/upgrade-1.2.1.php", "side": "theirs"}]
                    and out["operation"] == "merge" and "psm/mymod/cron" in out["sides"]["theirs"])
        ok &= check("versi module dan config.xml ikut naik ke 1.2.1",
                    "$this->version = '1.2.1';" in read(root, f"{REL}/mymod.php")
                    and "<![CDATA[1.2.1]]>" in read(root, f"{REL}/config.xml") and out["version"] == "1.2.1")
        cp = git(root, "commit", "-q", "--no-edit", ok=False)
        ok &= check("merge bisa di-commit sesudahnya", cp.returncode == 0
                    and not git(root, "status", "--porcelain").stdout.strip())
    return ok


def test_merge_directions():
    """Sisi yang dinomori ulang = sisi yang bukan garis utama, apa pun arah penggabungannya."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",))
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "checkout", "-q", "psm/mymod/cron")
        git(root, "rebase", "main", ok=False)
        rc, out, _ = run("merge", root / REL)
        ok &= check("rebase branch ke garis utama: sisi mereka (branch) yang dinomori ulang",
                    rc == 0 and out["renumbered"][0]["side"] == "theirs" and out["operation"] == "rebase"
                    and "tujuan rebase" in out["sides"]["ours"]
                    and "milik qr" in read(root, f"{REL}/upgrade/upgrade-1.2.0.php")
                    and "milik cron" in read(root, f"{REL}/upgrade/upgrade-1.2.1.php"))
        cp = git(root, "rebase", "--continue", ok=False)
        ok &= check("rebase bisa dilanjutkan sampai selesai",
                    cp.returncode == 0 and "$this->version = '1.2.1';" in read(root, f"{REL}/mymod.php"))
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",))
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "checkout", "-q", "psm/mymod/cron")
        git(root, "merge", "--no-edit", "main", ok=False)
        rc, out, _ = run("merge", root / REL)
        ok &= check("menarik garis utama ke branch: sisi kita (branch) yang dinomori ulang, bukan garis utama",
                    rc == 0 and out["renumbered"][0]["side"] == "ours"
                    and "milik qr" in read(root, f"{REL}/upgrade/upgrade-1.2.0.php")
                    and "milik cron" in read(root, f"{REL}/upgrade/upgrade-1.2.1.php")
                    and "upgrade_module_1_2_1(" in read(root, f"{REL}/upgrade/upgrade-1.2.1.php"))
        git(root, "merge", "--abort")
        git(root, "merge", "--no-edit", "main", ok=False)
        rc, out, _ = run("merge", root / REL, "--renumber", "theirs")
        ok &= check("--renumber theirs menimpa pilihan otomatis",
                    out["renumbered"][0]["side"] == "theirs" and "milik cron" in read(root, f"{REL}/upgrade/upgrade-1.2.0.php"))
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr", version="1.2.0")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",), version="1.3.0")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        rc, out, _ = run("merge", root / REL)
        ok &= check("nomor berbeda (1.2.0 vs 1.3.0): tak ada penomoran ulang, versi tertinggi dipakai",
                    rc == 0 and out["renumbered"] == [] and out["version"] == "1.3.0"
                    and "$this->version = '1.3.0';" in read(root, f"{REL}/mymod.php")
                    and (root / REL / "upgrade/upgrade-1.2.0.php").is_file()
                    and (root / REL / "upgrade/upgrade-1.3.0.php").is_file())
    return ok


def test_merge_partial():
    """Yang tak punya satu jawaban benar ditinggalkan dan dilaporkan; sisanya tetap diselesaikan."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr", base_section="banner diubah oleh qr",
                multistore="ya", shared_code="    public function a() { return 'qr'; }\n")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",),
                base_section="banner diubah oleh cron", multistore="tidak",
                shared_code="    public function a() { return 'cron'; }\n")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        rc, out, _ = run("merge", root / REL)
        left = {u["path"]: u["why"] for u in out["unresolved"]}
        ok &= check("merge sebagian: exit 1, status partial", rc == 1 and out["status"] == "partial")
        md = read(root, f"{REL}/.psm-develop-plan.md")
        ok &= check("seksi yang diubah kedua sisi: penanda konflik hanya di seksi itu, seksi lain tergabung",
                    "seksi '## Banner'" in left.get(f"{REL}/.psm-develop-plan.md", "")
                    and md.count("<<<<<<< ours") == 1 and "banner diubah oleh qr" in md
                    and "banner diubah oleh cron" in md and "## QR" in md and "## Pengingat" in md
                    and md.index("## Banner") < md.index("<<<<<<< ours") < md.index("## QR"))
        ok &= check("dua nilai multistore berlawanan: konteks ditinggalkan dengan kedua baris, tak di-add",
                    "multistore berbeda" in left.get(CTX, "") and "multistore=ya" in read(root, CTX)
                    and "multistore=tidak" in read(root, CTX) and "<<<<<<<" not in read(root, CTX)
                    and read(root, CTX).count("- (note) awal") == 1)
        ok &= check("konflik kode di file utama: tak disentuh, masuk remaining, versi yang harus dipasang disebut",
                    out["remaining"] == [f"{REL}/mymod.php"]
                    and any("$this->version ke '1.2.1'" in n for n in out["notes"]))
        still = git(root, "diff", "--name-only", "--diff-filter=U").stdout.split()
        ok &= check("file yang selesai sudah di-add; yang ditinggalkan masih berstatus konflik",
                    f"{REL}/.psm-develop-plan.json" not in still and f"{REL}/.memlog.md" not in still
                    and {f"{REL}/.psm-develop-plan.md", CTX, f"{REL}/mymod.php"} <= set(still))
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "mymod").mkdir()
        rc, _, err = run("merge", Path(td) / "mymod")
        ok &= check("merge: bukan repo git -> exit 2", rc == 2 and "git" in err)
    return ok


def test_pure_rules():
    """Aturan tiga arah yang jarang memicu konflik git, diuji langsung."""
    ok = True
    mod = load_script()
    base = plan_md([("Banner", "diterapkan", "banner"), ("Lama", "diterapkan", "lama")])
    archived = plan_md([("QR", "direncanakan", "qr")])          # sisi kita mengarsip dua seksi lama
    theirs = plan_md([("Banner", "diterapkan", "banner"), ("Lama", "diterapkan", "lama"),
                      ("Pengingat", "direncanakan", "cron")])
    text, bad = mod.merge_plan_md(base, archived, theirs)
    ok &= check("seksi yang diarsip satu sisi dan tak diubah sisi lain tetap terarsip",
                not bad and "## Banner" not in text and "## Lama" not in text
                and "## QR" in text and "## Pengingat" in text)
    changed = plan_md([("Banner", "diterapkan", "banner direvisi"), ("Lama", "diterapkan", "lama")])
    text, bad = mod.merge_plan_md(base, archived, changed)
    ok &= check("seksi yang diarsip satu sisi tapi DIUBAH sisi lain dipertahankan",
                not bad and "banner direvisi" in text and "## Lama" not in text)
    text, bad = mod.merge_plan_md(base, base.replace("tidak (source: default)", "ya (source: keputusan)"),
                                  base.replace("tidak (source: default)", "tidak (source: keputusan)"))
    ok &= check("pembuka diubah kedua sisi secara berbeda -> dilaporkan, diberi penanda konflik",
                bad == ["pembuka (sebelum '##' pertama)"] and "<<<<<<< ours" in text
                and "Multistore: ya" in text and "Multistore: tidak" in text)
    pre = base.replace("Multistore:", "verify_attempts: 0\nMultistore:")
    text, bad = mod.merge_plan_md(pre, pre.replace("verify_attempts: 0", "verify_attempts: 1"),
                                  pre.replace("verify_attempts: 0", "verify_attempts: 2"))
    ok &= check("pembuka yang hanya beda verify_attempts -> yang terbesar, tanpa konflik",
                not bad and "verify_attempts: 2" in text and "<<<<<<<" not in text
                and text.count("verify_attempts:") == 1)
    b = plan_json([BASE_ITEM, ("Lama", "diterapkan", {})], verify_attempts=1)
    o = plan_json([("QR", "direncanakan", {"add_hooks": ["a"]})], verify_attempts=1)
    t = plan_json([BASE_ITEM, ("Lama", "diterapkan", {}), ("Pengingat", "direncanakan", {})], verify_attempts=1)
    text, bad = mod.merge_plan_json(b, o, t)
    ok &= check("json: item yang diarsip satu sisi hilang, item baru kedua sisi ada",
                not bad and [i["function"] for i in json.loads(text)["items"]] == ["QR", "Pengingat"])
    o2 = plan_json([("Banner", "diterapkan", {"add_hooks": ["x"]})])
    t2 = plan_json([("Banner", "batal", {})])
    text, bad = mod.merge_plan_json(plan_json([BASE_ITEM]), o2, t2)
    ok &= check("json: item diubah kedua sisi -> dilaporkan, hasil tetap JSON sah (versi kita)",
                len(bad) == 1 and "Banner" in bad[0] and json.loads(text)["items"][0]["add_hooks"] == ["x"])
    text, bad = mod.merge_plan_json("{}", "{rusak", t2)
    ok &= check("json: satu sisi tak terbaca -> tak ada hasil, dilaporkan", text is None and bad)
    ok &= check("nomor versi: patch berikutnya, juga untuk versi dua dan empat segmen",
                mod.bump_patch("1.2.9") == "1.2.10" and mod.bump_patch("2.0") == "2.1"
                and mod.bump_patch("1.0.0.3") == "1.0.0.4" and max(["1.2.10", "1.2.9"], key=mod.vkey) == "1.2.10")
    bare = base.replace("Multistore: tidak (source: default)\n\n", "")
    top_line = bare.replace("# Rencana mymod\n", "# Rencana mymod\n\nTarget: 9.1\nMultistore: tidak (source: default)\n")
    end_line = bare.replace("# Rencana mymod\n", "# Rencana mymod\n\nTarget: 9.1\n\nMultistore: tidak (source: default)\n")
    text, bad = mod.merge_plan_md(bare.replace("# Rencana mymod\n", "# Rencana mymod\n\nTarget: 9.1\n"), top_line, end_line)
    ok &= check("pembuka: baris Multistore bernilai sama di letak berbeda -> satu baris, tanpa konflik",
                not bad and text.count("Multistore: tidak (source: default)") == 1 and "<<<<<<<" not in text
                and "Target: 9.1" in text)
    text, bad = mod.merge_plan_md(bare, top_line, end_line.replace("Multistore: tidak (source: default)", "Multistore: ya (source: keputusan)"))
    ok &= check("pembuka: baris Multistore bernilai BEDA tetap konflik",
                bad == ["pembuka (sebelum '##' pertama)"])
    text, bad = mod.merge_plan_md(bare, top_line, top_line.replace("Target: 9.1", "Target: 8.1"))
    ok &= check("pembuka: beda di baris lain tetap konflik walau baris Multistore sama",
                bad == ["pembuka (sebelum '##' pertama)"])
    ok &= check("rutin: file utama, config.xml, terjemahan, skrip upgrade; bukan file lain atau jenis lain",
                all(mod.is_routine("mymod", "file", k) for k in ("mymod.php", "config.xml", "translations/mymod.id.xlf",
                                                                  "upgrade/upgrade-1.2.0.php"))
                and not any(mod.is_routine("mymod", "file", k) for k in ("classes/Kode.php", "upgrade/index.php", "other.php"))
                and not mod.is_routine("mymod", "hook", "mymod.php"))
    notes = []
    text, bad = mod.merge_plan_md(base, archived, changed, notes=notes)
    ok &= check("seksi dihapus satu sisi & diubah sisi lain: dipertahankan DAN disebut di catatan",
                not bad and len(notes) == 1 and "Banner" in notes[0])
    wbase = plan_md([("Banner", "diterapkan", "banner di home")])
    wours = wbase + "\n## Warning validate\n<!-- psm:warning-validate verdict=a.json -->\n- `adv-sec-a` — - — milik ours (adversarial)\n"
    wtheirs = wbase + "\n## Warning validate\n<!-- psm:warning-validate verdict=b.json -->\n- `adv-sec-b` — - — milik theirs (adversarial)\n"
    notes = []
    text, bad = mod.merge_plan_md(wbase, wours, wtheirs, notes=notes)
    ok &= check("Warning validate differs on both sides: no conflict, both lists kept, named in the notes",
                not bad and "<<<<<<<" not in text and "milik ours" in text and "milik theirs" in text
                and text.count("## Warning validate") == 1 and any("Warning validate" in x for x in notes))
    joined, added = mod.join_warnings(
        ["## Warning validate", "<!-- psm:warning-validate verdict=a.json ready=true warnings=2 -->",
         "- `w1` — a", "- `w2` — b", ""],
        ["## Warning validate", "<!-- psm:warning-validate verdict=b.json ready=true warnings=2 -->",
         "- `w2` — b", "- `w3` — c"])
    ok &= check("join_warnings: a shared id counts once, the marker carries the new total",
                added == 1 and joined[1].endswith("verdict=a.json ready=true warnings=3 -->")
                and joined[2:] == ["- `w1` — a", "- `w2` — b", "- `w3` — c"])
    text, bad = mod.merge_plan_md(wbase, wbase, wtheirs)
    ok &= check("seksi 'Warning validate' hanya di satu sisi: ikut seperti seksi lain",
                not bad and "milik theirs" in text)
    other = wbase + "\n## QR\nStatus: direncanakan\nversi ours\n"
    text, bad = mod.merge_plan_md(wbase, other, other.replace("versi ours", "versi theirs"))
    ok &= check("seksi lain yang berbeda di dua sisi tetap konflik (aturan khusus hanya untuk Warning validate)",
                bad == ["seksi '## QR'"] and "<<<<<<<" in text)
    text, bad = mod.merge_plan_json(plan_json([BASE_ITEM], catatan="x"), plan_json([BASE_ITEM]),
                                    plan_json([BASE_ITEM], catatan="x"))
    ok &= check("json: kunci atas yang dihapus satu sisi dan tak diubah sisi lain tetap terhapus",
                not bad and "catatan" not in json.loads(text))
    dobel = json.dumps({"items": [{"function": "A"}, {"function": "A"}]})
    tanpa = json.dumps({"items": [{"status": "direncanakan"}]})
    ok &= check("json: item bernama ganda atau tanpa nama -> tak digabung diam-diam",
                mod.merge_plan_json("{}", dobel, plan_json([BASE_ITEM]))[0] is None
                and mod.merge_plan_json("{}", plan_json([BASE_ITEM]), tanpa)[0] is None)
    ready = "- (event) validate: ready"
    log = mod.merge_memlog(memlog(["- (event) awal", ready]), memlog(["- (event) awal", ready, "- (event) QR", ready]),
                           memlog(["- (event) awal", ready, "- (event) PDF", ready, "- (event) PDF revisi", ready]))
    ok &= check("memlog: entri yang berulang tak hilang, urutan tiap sisi utuh",
                log.count(ready) == 4 and log.count("- (event) awal") == 1
                and log.index("QR") < log.index("- (event) PDF") < log.index("PDF revisi"))
    ren = mod.plan_renumber
    ok &= check("penomoran ulang: skrip sisi itu sesudah yang bentrok ikut bergeser, urutannya tetap",
                ren({"1.2.0"}, {"1.1.0", "1.2.0", "1.2.1"}, {"1.1.0", "1.2.0"}, "1.2.0") == {"1.2.0": "1.2.1", "1.2.1": "1.2.2"}
                and ren({"1.2.9", "1.2.10"}, {"1.2.9", "1.2.10"}, {"1.2.9", "1.2.10"}, "1.2.10")
                == {"1.2.9": "1.2.11", "1.2.10": "1.2.12"})
    ok &= check("penomoran ulang: nomor yang sudah di atas urutan tak digeser; di atas versi sisi lain",
                ren({"1.2.0"}, {"1.2.0", "1.3.0"}, {"1.2.0"}, "1.2.0") == {"1.2.0": "1.2.1"}
                and ren({"1.2.0"}, {"1.2.0"}, {"1.2.0", "1.2.1"}, "1.2.1") == {"1.2.0": "1.2.2"})
    ok &= check("nama fungsi upgrade: nomor lama diganti, nomor berawalan sama tak tersentuh",
                mod.renumber_tokens("upgrade_module_1_2_0() upgrade_module_1_2_0_helper() upgrade_module_1_2_01()",
                                    {"1.2.0": "1.2.1"})
                == "upgrade_module_1_2_1() upgrade_module_1_2_1_helper() upgrade_module_1_2_01()")
    ok &= check("nomor lama -> baru sekali jalan: tak berantai, versi lain yang memuatnya tak tersentuh",
                mod.renumber_tokens("1.2.0 lalu 1.2.1. upgrade-1.2.0.php, 2.1.2.0, 1.2.01, 1.2.0.5, v1.2.1",
                                    {"1.2.0": "1.2.1", "1.2.1": "1.2.2"})
                == "1.2.1 lalu 1.2.2. upgrade-1.2.1.php, 2.1.2.0, 1.2.01, 1.2.0.5, v1.2.2")
    ok &= check("versi: baris komentar tak dianggap penetapan versi; config.xml tanpa CDATA terbaca",
                mod.set_version("    // lama: $this->version = '0.0.1';\n    $this->version = '1.2.0';\n", "1.2.1")
                == "    // lama: $this->version = '0.0.1';\n    $this->version = '1.2.1';\n"
                and mod.set_version("<version>1.2.0</version>", "1.2.1", mod.CONFIG_VERSION_RE) == "<version>1.2.1</version>"
                and mod.version_of("$this->version = self::VERSION;") is None)
    return ok


def main3(version, a="", b="", c="", version_line=None):
    """File utama dengan tiga wilayah berjauhan, supaya tiga branch bisa menambah method tanpa bentrok."""
    pad = "".join(f"    // baris {i}\n" for i in range(6))
    line = version_line or f"        $this->version = '{version}';\n"
    return ("<?php\nclass Mymod extends Module\n{\n    public function __construct()\n    {\n"
            f"        $this->name = 'mymod';\n{line}    }}\n{pad}    // wilayah a\n{a}{pad}"
            f"    // wilayah b\n{b}{pad}    // wilayah c\n{c}{pad}}}\n")


def config_xml(version, cdata=True):
    inner = f"<![CDATA[{version}]]>" if cdata else version
    return f"<module>\n  <name>mymod</name>\n  <version>{inner}</version>\n</module>\n"


def bare_repo(td, files, name="shop"):
    """Repo kecil tanpa file psm; `files` ditulis apa adanya."""
    root = Path(td) / name
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "awal")
    return root


def test_merge_renumber():
    """Penomoran ulang: urutan skrip satu branch tetap, sisi yang benar, branch ketiga, rebase."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/pdf", "PDF", "pdf", hooks=("actionPdf",))
        commit_on(root, "psm/mymod/pdf", {
            f"{REL}/upgrade/upgrade-1.2.1.php": upgrade_php("1.2.1", "pdf", "return 'ALTER';"),
            f"{REL}/mymod.php": main_php("1.2.1")}, "pdf: skrip kedua")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root / REL)
        first, second = read(root, f"{REL}/upgrade/upgrade-1.2.1.php"), read(root, f"{REL}/upgrade/upgrade-1.2.2.php")
        ok &= check("branch dengan dua skrip upgrade: keduanya bergeser, urutannya tetap (1.2.0,1.2.1 -> 1.2.1,1.2.2)",
                    rc == 0 and [(r["from"], r["to"]) for r in out["renumbered"]] == [("1.2.0", "1.2.1"), ("1.2.1", "1.2.2")]
                    and "return 'pdf'" in first and "upgrade_module_1_2_1(" in first
                    and "ALTER" in second and "upgrade_module_1_2_2(" in second
                    and "milik qr" in read(root, f"{REL}/upgrade/upgrade-1.2.0.php"))
        ok &= check("versi module mengikuti skrip terakhir (1.2.2), dan merge bisa di-commit",
                    out["version"] == "1.2.2" and "$this->version = '1.2.2';" in read(root, f"{REL}/mymod.php")
                    and "<![CDATA[1.2.2]]>" in read(root, f"{REL}/config.xml")
                    and git(root, "commit", "-q", "--no-edit", ok=False).returncode == 0
                    and not git(root, "status", "--porcelain").stdout.strip())
    with tempfile.TemporaryDirectory() as td:
        # Nomor sisi yang dipindah berlubang: skrip yang bergeser meninggalkan nama lamanya.
        root = bare_repo(td, {f"{REL}/mymod.php": main_php("1.1.0"), f"{REL}/config.xml": config_xml("1.1.0")})
        for slug, later in (("qr", "1.3.0"), ("pdf", "1.2.5")):
            commit_on(root, f"psm/mymod/{slug}", {
                f"{REL}/mymod.php": main_php(later), f"{REL}/config.xml": config_xml(later),
                f"{REL}/upgrade/upgrade-1.2.0.php": upgrade_php("1.2.0", slug),
                f"{REL}/upgrade/upgrade-{later}.php": upgrade_php(later, slug, "return 'kedua';")}, slug, new_from="main")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root / REL)
        names = sorted(p.name for p in (root / REL / "upgrade").glob("*.php"))
        ok &= check("skrip yang bergeser tak meninggalkan file bernomor lama (1.2.5 -> 1.3.2), dan terhapus di index",
                    rc == 0 and names == ["upgrade-1.2.0.php", "upgrade-1.3.0.php", "upgrade-1.3.1.php", "upgrade-1.3.2.php"]
                    and "kedua" in read(root, f"{REL}/upgrade/upgrade-1.3.2.php") and out["version"] == "1.3.2"
                    and "$this->version = '1.3.2';" in read(root, f"{REL}/mymod.php")
                    and git(root, "commit", "-q", "--no-edit", ok=False).returncode == 0
                    and not git(root, "status", "--porcelain").stdout.strip())
    with tempfile.TemporaryDirectory() as td:
        origin = make_repo(td)
        clone = Path(td) / "clone"
        git(td, "clone", "-q", str(origin), str(clone))
        feature(clone, "psm/mymod/qr", "QR", "qr")
        feature(clone, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",))
        git(clone, "merge", "-q", "--no-edit", "psm/mymod/qr")      # main lokal kini di depan origin/main
        git(clone, "checkout", "-q", "psm/mymod/cron")
        git(clone, "merge", "--no-edit", "main", ok=False)
        rc, out, _ = run("merge", clone / REL)
        ok &= check("clone dengan main lokal belum di-push: garis utama tetap dikenali (bukan origin/main saja)",
                    rc == 0 and out["renumbered"][0]["side"] == "ours"
                    and "milik qr" in read(clone, f"{REL}/upgrade/upgrade-1.2.0.php")
                    and "milik cron" in read(clone, f"{REL}/upgrade/upgrade-1.2.1.php"))
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/pdf", "PDF", "pdf", hooks=("actionPdf",))
        commit_on(root, "psm/mymod/pdf", {f"{REL}/upgrade/upgrade-1.2.0.php":
                                          upgrade_php("1.2.0", "pdf", "pdf_seed(); return 'pdf';")}, "pdf: commit kedua")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "checkout", "-q", "psm/mymod/pdf")
        git(root, "rebase", "main", ok=False)
        before = unmerged(root)
        rc, out, _ = run("merge", root / REL)
        ok &= check("rebase atas branch ber-commit lebih dari satu: ditolak, tak ada yang disentuh",
                    rc == 1 and out["status"] == "rebase_multi_commit" and out["resolved"] == []
                    and unmerged(root) == before and before
                    and any("git merge" in n for n in out["notes"]))
        git(root, "rebase", "--abort")
    with tempfile.TemporaryDirectory() as td:
        # Tiga sesi: branch ketiga bentrok dengan versi hasil penomoran ulang branch kedua.
        root = bare_repo(td, {f"{REL}/mymod.php": main3("1.1.0"), f"{REL}/config.xml": config_xml("1.1.0")})
        for slug, region in (("qr", "a"), ("pdf", "b"), ("csv", "c")):
            commit_on(root, f"psm/mymod/{slug}", {
                f"{REL}/mymod.php": main3("1.2.0", **{region: f"    public function {slug}() {{}}\n"}),
                f"{REL}/config.xml": config_xml("1.2.0"),
                f"{REL}/upgrade/upgrade-1.2.0.php": upgrade_php("1.2.0", slug)}, slug, new_from="main")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root / REL)
        git(root, "commit", "-q", "--no-edit")
        ok &= check("branch kedua: 1.2.0 -> 1.2.1", rc == 0 and out["version"] == "1.2.1")
        git(root, "merge", "--no-edit", "psm/mymod/csv", ok=False)
        stuck = unmerged(root)
        rc, out, _ = run("merge", root / REL)
        php = read(root, f"{REL}/mymod.php")
        ok &= check("kontrol: branch ketiga bentrok di file utama dan config.xml hanya pada baris versi",
                    f"{REL}/mymod.php" in stuck and f"{REL}/config.xml" in stuck)
        ok &= check("branch ketiga: file utama & config.xml yang bentrok hanya di versi ikut selesai (1.2.2)",
                    rc == 0 and out["status"] == "resolved" and out["version"] == "1.2.2"
                    and "$this->version = '1.2.2';" in php and all(f"function {x}()" in php for x in ("qr", "pdf", "csv"))
                    and "<![CDATA[1.2.2]]>" in read(root, f"{REL}/config.xml") and "<<<<<<<" not in php
                    and "milik csv" in read(root, f"{REL}/upgrade/upgrade-1.2.2.php")
                    and git(root, "commit", "-q", "--no-edit", ok=False).returncode == 0)
    with tempfile.TemporaryDirectory() as td:
        # Versi bukan nilai literal: skrip tak boleh mengaku sudah menaikkannya.
        const = "        $this->version = self::VERSION;\n"
        root = bare_repo(td, {f"{REL}/mymod.php": main3("", version_line=const).replace(
                                  "{\n    public function __construct", "{\n    const VERSION = '1.1.0';\n    public function __construct"),
                              f"{REL}/config.xml": config_xml("1.1.0", cdata=False)})
        for slug in ("qr", "pdf"):
            commit_on(root, f"psm/mymod/{slug}", {
                f"{REL}/mymod.php": read(root, f"{REL}/mymod.php").replace("'1.1.0'", "'1.2.0'"),
                f"{REL}/config.xml": config_xml("1.2.0", cdata=False),
                f"{REL}/upgrade/upgrade-1.2.0.php": upgrade_php("1.2.0", slug)}, slug, new_from="main")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root / REL)
        left = {u["path"]: u["why"] for u in out["unresolved"]}
        ok &= check("versi lewat const: dilaporkan belum tertulis (partial), bukan 'resolved'",
                    rc == 1 and out["status"] == "partial" and "1.2.1" in left.get(f"{REL}/mymod.php", "")
                    and "VERSION = '1.2.0'" in read(root, f"{REL}/mymod.php"))
        ok &= check("config.xml tanpa CDATA tetap dinaikkan",
                    "<version>1.2.1</version>" in read(root, f"{REL}/config.xml"))
    return ok


def test_merge_renumber_follow():
    """Sesudah penomoran ulang, rencana dan konteks sisi yang dipindah ikut ke nomor baru."""
    ok = True

    def side(root, branch, fn, slug):
        item = (fn, "diterapkan", {"insert_files": ["mymod.php"],
                                   "create_files": ["upgrade/upgrade-1.2.0.php", f"tests/{slug}.json"]})
        fakta = ["- Fakta: kind=file key=mymod.php status=live sejak=2026-01-01 oleh=psm-develop",
                 "- Fakta: kind=file key=upgrade/upgrade-1.2.0.php status=live sejak=2026-02-01 oleh=psm-develop"]
        commit_on(root, branch, {
            f"{REL}/mymod.php": main_php("1.2.0"),
            f"{REL}/config.xml": config_xml("1.2.0"),
            f"{REL}/upgrade/upgrade-1.2.0.php": "<?php\n/** 1.2.0 \u2014 " + slug + " */\n"
                                                f"function upgrade_module_1_2_0($m) {{ return '{slug}'; }}\n",
            f"{REL}/tests/{slug}.json": json.dumps({"given": "version 1.1.0", "then": f"{slug} at 1.2.0"}) + "\n",
            f"{REL}/.psm-develop-plan.md": plan_md([("Banner", "diterapkan", "banner di home"),
                                                   (fn, "diterapkan", f"versi 1.1.0 -> 1.2.0, upgrade-1.2.0.php "
                                                                      "(upgrade_module_1_2_0)")]),
            f"{REL}/.psm-develop-plan.json": plan_json([BASE_ITEM, item]),
            f"{REL}/.memlog.md": memlog(["- (event) awal", f"- (event) {fn} diterapkan di 1.2.0"]),
            CTX: context(jurnal=["- (note) awal", f"- (event by psm-develop) {fn} 1.2.0"], fakta=fakta),
        }, fn, new_from="main")

    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        side(root, "psm/mymod/qr", "QR", "qr")
        side(root, "psm/mymod/pdf", "PDF", "pdf")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root / REL)
        items = {it["function"]: it for it in json.loads(read(root, f"{REL}/.psm-develop-plan.json"))["items"]}
        ok &= check("penomoran ulang: item rencana sisi yang dipindah menunjuk skrip baru, sisi lain tetap",
                    out["renumbered"] and out["renumbered"][0]["to"] == "1.2.1"
                    and "upgrade/upgrade-1.2.1.php" in items["PDF"]["create_files"]
                    and "upgrade/upgrade-1.2.0.php" in items["QR"]["create_files"]
                    and "upgrade/upgrade-1.2.0.php" not in items["PDF"]["create_files"])
        md = read(root, f"{REL}/.psm-develop-plan.md")
        pdf_sec, qr_sec = md[md.index("## PDF"):], md[md.index("## QR"):md.index("## PDF")]
        ok &= check("penomoran ulang: seksi rencana sisi yang dipindah ikut (nama skrip, fungsi, versi); versi asal tetap",
                    "versi 1.1.0 -> 1.2.1, upgrade-1.2.1.php (upgrade_module_1_2_1)" in pdf_sec
                    and "versi 1.1.0 -> 1.2.0, upgrade-1.2.0.php (upgrade_module_1_2_0)" in qr_sec)
        moved = read(root, f"{REL}/upgrade/upgrade-1.2.1.php")
        ok &= check("penomoran ulang: komentar kepala skrip yang dipindah ikut nomor baru",
                    "/** 1.2.1 " in moved and "upgrade_module_1_2_1(" in moved
                    and "/** 1.2.0 " in read(root, f"{REL}/upgrade/upgrade-1.2.0.php"))
        ctx = read(root, CTX)
        ok &= check("penomoran ulang: skrip bernomor baru diklaim di konteks, klaim lama (milik sisi lain) tetap",
                    ctx.count("key=upgrade/upgrade-1.2.1.php status=live") == 1
                    and ctx.count("key=upgrade/upgrade-1.2.0.php status=live") == 1)
        notes = " | ".join(out["notes"])
        ok &= check("penomoran ulang: yang disesuaikan disebut; spec sisi itu yang masih bernomor lama ditunjuk",
                    "ikut dinomori ulang" in notes and "masih menyebut nomor lama" in notes
                    and f"{REL}/tests/pdf.json" in notes and f"{REL}/tests/qr.json" not in notes
                    and ".memlog.md" not in notes.split("masih menyebut nomor lama")[1])
        ok &= check("penomoran ulang: semuanya ter-stage, merge bisa di-commit",
                    rc == 0 and out["status"] == "resolved" and unmerged(root) == []
                    and git(root, "status", "--porcelain").stdout.strip().count("\n") >= 0
                    and not [ln for ln in git(root, "status", "--porcelain").stdout.splitlines() if ln[1] != " "]
                    and git(root, "commit", "-q", "--no-edit", ok=False).returncode == 0)
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        side(root, "psm/mymod/qr", "QR", "qr")
        side(root, "psm/mymod/pdf", "PDF", "pdf")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root / REL, "--dry-run")
        ok &= check("penomoran ulang --dry-run: melaporkan tanpa menulis",
                    out.get("dry_run") and "ikut dinomori ulang" in " | ".join(out["notes"])
                    and not (root / REL / "upgrade" / "upgrade-1.2.1.php").exists())
    return ok


def test_merge_bytes():
    """Encoding, akhir baris, dan file biner: tak ada yang rusak, tak ada crash."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        latin = main_php("1.1.0").replace("'mymod';", "'mymod'; // M\u00f3dulo").replace("\n", "\r\n").encode("latin-1")
        crlf = lambda text: text.replace("\n", "\r\n")
        root = bare_repo(td, {f"{REL}/mymod.php": latin, f"{REL}/config.xml": crlf(config_xml("1.1.0")),
                              f"{REL}/.memlog.md": crlf(memlog(["- (event) awal"])),
                              f"{REL}/logo.png": b"\x89PNG\r\n\x1a\n" + bytes(range(256))})
        for slug in ("qr", "pdf"):
            commit_on(root, f"psm/mymod/{slug}", {
                f"{REL}/mymod.php": latin.replace(b"1.1.0", b"1.2.0"),
                f"{REL}/config.xml": crlf(config_xml("1.2.0")),
                f"{REL}/.memlog.md": crlf(memlog(["- (event) awal", f"- (event) {slug} diterapkan"])),
                f"{REL}/logo.png": b"\x89PNG\r\n\x1a\n" + slug.encode() + bytes(range(255, 0, -1)),
                f"{REL}/upgrade/upgrade-1.2.0.php": crlf(upgrade_php("1.2.0", slug))}, slug, new_from="main")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, err = run("merge", root / REL)
        ok &= check("file biner yang bentrok tak membuat crash: masuk remaining, sisanya tetap diselesaikan",
                    rc == 1 and "Traceback" not in err and out.get("remaining") == [f"{REL}/logo.png"]
                    and f"{REL}/.memlog.md" in out["resolved"] and out["version"] == "1.2.1")
        php = (root / REL / "mymod.php").read_bytes()
        ok &= check("file utama non-UTF-8: byte aslinya utuh, hanya versi yang berubah",
                    b"M\xf3dulo" in php and b"'1.2.1'" in php and b"\xef\xbf\xbd" not in php)
        def only_crlf(rel):
            raw = (root / rel).read_bytes()
            return raw.count(b"\n") > 0 and raw.count(b"\r\n") == raw.count(b"\n")
        ok &= check("file ber-CRLF tetap CRLF (file utama, config.xml, memlog, skrip upgrade baru)",
                    all(only_crlf(f"{REL}/{f}") for f in ("mymod.php", "config.xml", ".memlog.md",
                                                           "upgrade/upgrade-1.2.1.php")))
        log = (root / REL / ".memlog.md").read_text(encoding="utf-8")
        ok &= check("memlog ber-CRLF: entri kedua sisi ada", "qr diterapkan" in log and "pdf diterapkan" in log)
    return ok


def test_merge_bookkeeping():
    """Arsip rencana, fakta rencana, jalan ulang sesudah suntingan tangan, module di akar repo."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        def extra(slug):
            return {f"{REL}/.psm-develop-plan.archive.md":
                        f"<!-- psm:plan-archive date=2026-02-0{1 if slug == 'qr' else 2}T10:00 label=\"{slug}\" from=.psm-develop-plan.md -->\n"
                        f"## Lama {slug}\nStatus: diterapkan\nisi\n",
                    f"{REL}/.psm-develop-plan.archive.json": json.dumps({"archives": [
                        {"date": "2026-02-01T10:00", "label": slug, "plan": ".psm-develop-plan.md",
                         "items": [{"function": f"Lama {slug}"}]}]}, indent=1) + "\n",
                    f"{REL}/.psm-plan-facts.json": json.dumps([
                        {"id": f"fakta-{slug}", "claim": slug, "probe": {"sh": "true"}, "expect": ""}]) + "\n",
                    f"{REL}/.psm-roadmap.md": roadmap(slug)}

        def roadmap(done=None):
            phases = [(1, "qr"), (2, "cron"), (3, "later"), *([(f"3{done[0]}", f"follow-up of {done}")] if done else [])]
            return "# Roadmap\n\n" + "\n".join(
                f"## Phase {n} — {s} <!-- psm:phase {n} -->\nStatus: {'done' if s == done else 'open'}\n"
                for n, s in phases)
        (root / REL / ".psm-roadmap.md").write_text(roadmap(), encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "roadmap")
        feature(root, "psm/mymod/qr", "QR", "qr")
        commit_on(root, "psm/mymod/qr", extra("qr"))
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",))
        commit_on(root, "psm/mymod/cron", extra("cron"))
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        rc, out, _ = run("merge", root / REL)
        archive = read(root, f"{REL}/.psm-develop-plan.archive.md")
        ok &= check("arsip rencana dan fakta rencana ikut digabung, tak tersisa konflik",
                    rc == 0 and out["status"] == "resolved" and out["remaining"] == []
                    and "## Lama qr" in archive and "## Lama cron" in archive and "<<<<<<<" not in archive
                    and archive.index("Lama qr") < archive.index("Lama cron")
                    and [a["label"] for a in json.loads(read(root, f"{REL}/.psm-develop-plan.archive.json"))["archives"]] == ["qr", "cron"]
                    and [f["id"] for f in json.loads(read(root, f"{REL}/.psm-plan-facts.json"))] == ["fakta-qr", "fakta-cron"])
        roadmap_text = read(root, f"{REL}/.psm-roadmap.md")
        ok &= check("roadmap: phases finished and added by each branch are all kept",
                    f"{REL}/.psm-roadmap.md" in out["resolved"] and roadmap_text.count("Status: done") == 2
                    and "follow-up of qr" in roadmap_text and "follow-up of cron" in roadmap_text)
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr", base_section="banner diubah oleh qr", multistore="ya")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",),
                base_section="banner diubah oleh cron", multistore="tidak")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        rc, out, _ = run("merge", root / REL)
        md_path, ctx_path = root / REL / ".psm-develop-plan.md", root / CTX
        fixed_md = "\n".join(ln for ln in md_path.read_text().splitlines()
                             if not ln.startswith(("<<<<<<<", "=======", ">>>>>>>"))) + "\n"
        md_path.write_text(fixed_md)
        fixed_ctx = ctx_path.read_text() + "- 2026-03-01 \u2014 multistore=ya: keputusan pengguna sesudah merge\n"
        ctx_path.write_text(fixed_ctx)
        rc, out, _ = run("merge", root / REL)
        ok &= check("kontrol: tak ada bentrok versi -> version_check tak mengeluh",
                    out["version_check"]["problems"] == [])
        ok &= check("jalan ulang: file yang sudah disunting tangan tak ditimpa, dilaporkan awaiting_add",
                    rc == 1 and md_path.read_text() == fixed_md and ctx_path.read_text() == fixed_ctx
                    and set(out["awaiting_add"]) == {f"{REL}/.psm-develop-plan.md", CTX})
        git(root, "merge", "--abort")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)      # merge yang sama, diulang dari awal
        rc, out, _ = run("merge", root / REL)
        ok &= check("merge dibatalkan lalu diulang: catatan jalan sebelumnya tak dipakai (bukan 'awaiting_add' palsu)",
                    out["awaiting_add"] == [] and "seksi '## Banner'" in
                    {u["path"]: u["why"] for u in out["unresolved"]}.get(f"{REL}/.psm-develop-plan.md", "")
                    and md_path.read_text().count("<<<<<<< ours") == 1)
        md_path.write_text(fixed_md)
        ctx_path.write_text(fixed_ctx)
        git(root, "add", "--", f"{REL}/.psm-develop-plan.md", CTX)
        rc, out, _ = run("merge", root / REL)
        ok &= check("sesudah git add: tak ada lagi yang menunggu", rc == 0 and out["awaiting_add"] == []
                    and out["unresolved"] == [])
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",))
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        by_hand = "<?php\n// digabung tangan\nfunction upgrade_module_1_2_0($m) { return 'qr+cron'; }\n"
        write(root, {f"{REL}/upgrade/upgrade-1.2.0.php": by_hand})   # diselesaikan tangan sebelum skrip jalan
        rc, out, _ = run("merge", root / REL)
        ok &= check("skrip upgrade yang sudah diselesaikan tangan (tanpa penanda git) tak ditimpa atau dinomori ulang",
                    rc == 1 and read(root, f"{REL}/upgrade/upgrade-1.2.0.php") == by_hand
                    and out["awaiting_add"] == [f"{REL}/upgrade/upgrade-1.2.0.php"] and out["renumbered"] == []
                    and not (root / REL / "upgrade/upgrade-1.2.1.php").exists())
    with tempfile.TemporaryDirectory() as td:
        # Konflik kode di file utama diselesaikan tangan, versinya tertinggal: harus tetap tertangkap.
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr", shared_code="    public function a() { return 'qr'; }\n")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",),
                shared_code="    public function a() { return 'cron'; }\n")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        run("merge", root / REL)
        write(root, {f"{REL}/mymod.php": main_php("1.2.0", "    public function a() { return 'qr+cron'; }\n")})
        git(root, "add", "--", f"{REL}/mymod.php")
        rc, out, _ = run("merge", root / REL)
        ok &= check("konflik habis tapi versi file utama tertinggal di bawah skrip upgrade -> partial, exit 1",
                    rc == 1 and out["status"] == "partial" and out["version_check"]["ok"] is False
                    and out["version_check"]["main"] == "1.2.0" and out["version_check"]["upgrade"] == "1.2.1"
                    and any("upgrade-1.2.1.php" in n for n in out["notes"]))
        rc, st, _ = run("check", root / REL)
        ok &= check("check ikut melaporkan versi yang tertinggal", st["version_check"]["ok"] is False)
        write(root, {f"{REL}/mymod.php": main_php("1.2.1", "    public function a() { return 'qr+cron'; }\n")})
        git(root, "add", "--", f"{REL}/mymod.php")
        rc, out, _ = run("merge", root / REL)
        ok &= check("versi dibetulkan -> tak ada lagi yang tersisa, exit 0",
                    rc == 0 and out["status"] == "nothing_to_resolve" and out["version_check"]["ok"] is True)
    with tempfile.TemporaryDirectory() as td:
        ctx = "_bmad/psm/memory/projects/mymod.md"
        root = bare_repo(td, {"mymod.php": main_php("1.1.0"), "config.xml": config_xml("1.1.0"),
                              ".psm-develop-plan.md": plan_md([("Banner", "diterapkan", "banner")]),
                              ".psm-develop-plan.json": plan_json([BASE_ITEM]),
                              ".memlog.md": memlog(["- (event) awal"]), ctx: context(jurnal=["- (note) awal"])},
                         name="mymod")
        for slug, fn in (("qr", "QR"), ("pdf", "PDF")):
            commit_on(root, f"psm/mymod/{slug}", {
                "mymod.php": main_php("1.2.0"), "config.xml": config_xml("1.2.0"),
                "upgrade/upgrade-1.2.0.php": upgrade_php("1.2.0", slug),
                ".psm-develop-plan.md": plan_md([("Banner", "diterapkan", "banner"), (fn, "diterapkan", slug)]),
                ".psm-develop-plan.json": plan_json([BASE_ITEM, (fn, "diterapkan", {})]),
                ".memlog.md": memlog(["- (event) awal", f"- (event) {fn} diterapkan"]),
                ctx: context(jurnal=["- (note) awal", f"- (event) {fn} selesai"])}, slug, new_from="main")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/pdf", ok=False)
        rc, out, _ = run("merge", root)
        ok &= check("module di akar repo: semua file psm dan nomor versi tetap diselesaikan",
                    rc == 0 and out["status"] == "resolved" and out["version"] == "1.2.1"
                    and [i["function"] for i in json.loads(read(root, ".psm-develop-plan.json"))["items"]] == ["Banner", "QR", "PDF"]
                    and "milik pdf" in read(root, "upgrade/upgrade-1.2.1.php")
                    and "QR selesai" in read(root, ctx) and "PDF selesai" in read(root, ctx))
        git(root, "commit", "-q", "--no-edit")
        rc, out, _ = run("start", root, "--name", "csv", "--dry-run")
        ok &= check("module di akar repo: nama module = nama checkout utama, juga dari dalam worktree",
                    out["branch"] == "psm/mymod/csv" and out["worktree"] == str(Path(td).resolve() / "mymod-csv"))
        run("start", root, "--name", "csv")
        rc, out, _ = run("check", Path(td) / "mymod-csv")
        ok &= check("module di akar repo: check dari worktree mengenali module dan pemiliknya",
                    out["module"] == "mymod" and out["own"]["functions"] == ["csv"])
    return ok


def main():
    results = [test_start(), test_check(), test_merge_clean(), test_merge_directions(), test_merge_partial(),
               test_merge_renumber(), test_merge_renumber_follow(), test_merge_bytes(), test_merge_bookkeeping(), test_pure_rules()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
