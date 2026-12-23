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
        p.write_text(text, encoding="utf-8")


BASE_ITEM = ("Banner", "diterapkan", {"insert_files": ["mymod.php"], "add_hooks": ["displayHome"]})


def make_repo(td):
    root = Path(td) / "shop"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, {
        ".gitignore": "_bmad/custom/*.user.toml\n",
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
                    and out["copied"] == ["_bmad/custom/config.user.toml"])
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
                    and other["overlaps"] == [{"kind": "hook", "key": "displayPayment",
                                               "ours": "QR", "theirs": "Pengingat"}])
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
    return ok


def test_merge_clean():
    """Dua branch menyentuh keempat titik: semuanya selesai tanpa tangan, merge bisa di-commit."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",), tables=("mymod_reminder",))
        rc, out, _ = run("merge", root / REL)
        ok &= check("merge tanpa konflik -> nothing_to_resolve", rc == 0 and out["status"] == "nothing_to_resolve")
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
                    and out["renumbered"] == {"from": "1.2.0", "to": "1.2.1", "side": "theirs",
                                              "kept": f"{REL}/upgrade/upgrade-1.2.0.php",
                                              "file": f"{REL}/upgrade/upgrade-1.2.1.php"})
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
                    rc == 0 and out["renumbered"]["side"] == "theirs"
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
                    rc == 0 and out["renumbered"]["side"] == "ours"
                    and "milik qr" in read(root, f"{REL}/upgrade/upgrade-1.2.0.php")
                    and "milik cron" in read(root, f"{REL}/upgrade/upgrade-1.2.1.php")
                    and "upgrade_module_1_2_1(" in read(root, f"{REL}/upgrade/upgrade-1.2.1.php"))
        git(root, "merge", "--abort")
        git(root, "merge", "--no-edit", "main", ok=False)
        rc, out, _ = run("merge", root / REL, "--renumber", "theirs")
        ok &= check("--renumber theirs menimpa pilihan otomatis",
                    out["renumbered"]["side"] == "theirs" and "milik cron" in read(root, f"{REL}/upgrade/upgrade-1.2.0.php"))
    with tempfile.TemporaryDirectory() as td:
        root = make_repo(td)
        feature(root, "psm/mymod/qr", "QR", "qr", version="1.2.0")
        feature(root, "psm/mymod/cron", "Pengingat", "cron", hooks=("actionCronJob",), version="1.3.0")
        git(root, "merge", "-q", "--no-edit", "psm/mymod/qr")
        git(root, "merge", "--no-edit", "psm/mymod/cron", ok=False)
        rc, out, _ = run("merge", root / REL)
        ok &= check("nomor berbeda (1.2.0 vs 1.3.0): tak ada penomoran ulang, versi tertinggi dipakai",
                    rc == 0 and out["renumbered"] is None and out["version"] == "1.3.0"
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
    spec = importlib.util.spec_from_file_location("ps_parallel", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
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
    return ok


def main():
    results = [test_start(), test_check(), test_merge_clean(), test_merge_directions(), test_merge_partial(),
               test_pure_rules()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
