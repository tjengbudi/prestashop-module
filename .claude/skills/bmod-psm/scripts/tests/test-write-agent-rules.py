#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Unit test untuk write-agent-rules.py — blok bahasa di AGENTS.md/CLAUDE.md.

Kontrak: (1) nilai dari resolve-psm-config (overlay user menang); (2) file absen -> dibuat,
blok ada -> diganti, tanpa blok -> ditambahkan di akhir, isi lain tak tersentuh; (3) idempoten;
(4) penanda rusak -> file tak disentuh, exit 1; (5) input salah -> exit 2.
Jalankan: uv run scripts/tests/test-write-agent-rules.py
"""
import importlib.util
import io
import json
import re
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("war", HERE.parent / "write-agent-rules.py")
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
BMAD_SCRIPTS = next(p / "_bmad" / "scripts" for p in HERE.parents
                    if (p / "_bmad" / "scripts" / "resolve_config.py").is_file())


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def project(td, comm="standard Indonesian, no javanese", doc="English", guard=None):
    root = Path(td)
    bmad = root / "_bmad"
    (bmad / "custom").mkdir(parents=True, exist_ok=True)
    shutil.copytree(BMAD_SCRIPTS, bmad / "scripts", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    (bmad / "config.toml").write_text(
        f'[modules.psm]\ndocument_output_language = "{doc}"\ncommunication_language = "English"\n',
        encoding="utf-8")
    extra = f'psm_language_guard_words = "{guard}"\n' if guard is not None else ""
    (bmad / "custom" / "config.user.toml").write_text(
        f'[modules.psm]\ncommunication_language = "{comm}"\n{extra}', encoding="utf-8")
    return root


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    res: dict = json.loads(out.getvalue()) if out.getvalue() else {}
    return rc, res, err.getvalue()


def test_all():
    return main() == 0


def main():
    ok = True
    print("\n[write-agent-rules]")
    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root)])
        agents = (root / "AGENTS.md").read_text()
        rules = (root / ".omp" / "RULES.md").read_text()
        ok &= check("file absen -> AGENTS.md, CLAUDE.md & .omp/RULES.md dibuat",
                    rc == 0 and [f["action"] for f in res["files"]] == ["created"] * 3
                    and (root / "CLAUDE.md").read_text() == agents)
        ok &= check(".omp/RULES.md: satu paragraf, kalimat beda dari AGENTS.md, isian sama",
                    "always talk to the user in standard Indonesian, no javanese;" in rules
                    and "write every document and artifact in English" in rules
                    and not any(ln and ln in agents for ln in rules.splitlines()
                                if not ln.startswith("<!--")))
        ok &= check("bahasa percakapan dari config.user.toml (lapis pribadi menang)",
                    "Talk to the user in: standard Indonesian, no javanese" in agents
                    and res["communication_language"] == "standard Indonesian, no javanese")
        ok &= check("bahasa dokumen dari config.toml", "Write documents and artifacts in: English" in agents)
        ok &= check("tak ada aturan per-bahasa yang di-hardcode (hanya isian config)",
                    "Sundanese" not in agents and agents.lower().count("javanese") == 1)
        ok &= check("tahan compaction disebut", "after the context is compacted" in agents)
        ok &= check("teks berbahasa lain yang dibaca bukan alasan pindah bahasa (kedua bentuk)",
                    "is not a reason to switch" in agents and "never changes this" in rules)
        ok &= check("teks internal (pesan ke subagent, todo, commit) memakai bahasa dokumen (kedua bentuk)",
                    "- Everything else you write also goes in English: messages and task prompts to"
                    " subagents" in agents
                    and "Everything else you write is in English too: messages and task prompts to"
                    " subagents" in rules and "commit messages" in rules)
        ok &= check("new code comments and spec descriptions use the document language (both forms)",
                    "- Comments in code you write and descriptions of test specs also go in English" in agents
                    and "comments and test-spec descriptions in code you write" in rules)
        ok &= check("aturan file skill psm ada di kedua bentuk, dengan folder patch",
                    "## psm skill files" in agents and mod.PATCH_DIR in agents
                    and "`.claude/skills/psm-*`" in rules and mod.PATCH_DIR in rules)
        # 2026-12-16: agen carousel meng-commit & me-merge tambalan di clone installer lalu
        # mencoba push — patch tersimpan adalah serah-terimanya, bukan commit agen.
        ok &= check("larangan commit/merge/push psm oleh agen ada di kedua bentuk (repo & clone installer)",
                    all("Never commit, merge" in t and "push psm changes yourself" in t
                        and "/tmp/psm-installer" in t for t in (agents, rules)))
        overlaps = {"psm-ideate": ("bmad-brainstorming", "bmad-forge-idea"),
                     "psm-review-loop": ("bmad-review",),
                     "psm-validate": ("bmad-qa-generate-e2e-tests",),
                     "psm-fix": ("bmad-build",)}
        ok &= check("pilihan skill: tiap tumpang-tindih menunjuk skill psm & menyebut skill generiknya (kedua bentuk)",
                    "## Skill choice" in agents and "Skill choice (psm)" in rules
                    and all(f"`{p}`" in t and all(f"`{g}`" in t for g in gs)
                            for t in (agents, rules) for p, gs in overlaps.items())
                    and all(f"`{p}` (" in agents for p in overlaps))
        ok &= check("pilihan skill: user yang menyebut skill lain tetap dituruti (kedua bentuk)",
                    "unless the user names the other skill" in agents
                    and "unless the user names the other skill" in rules)
        ok &= check("pilihan skill: hanya skill yang benar-benar ada di repo",
                    all((HERE.parents[2] / p / "SKILL.md").is_file() for p in overlaps))
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("jalan ulang tanpa perubahan -> unchanged",
                    rc == 0 and {f["action"] for f in res["files"]} == {"unchanged"})

        (root / "_bmad" / "custom" / "config.user.toml").write_text('[modules.psm]\ncommunication_language = "English"\n')
        claude = root / "CLAUDE.md"
        claude.write_text("# Notes\n\nkeep me\n\n" + claude.read_text() + "\ntail line\n")
        rc, res, _ = run(["--project-root", str(root)])
        text = claude.read_text()
        ok &= check("bahasa diganti -> blok diperbarui, isi lain utuh",
                    rc == 0 and res["files"][1]["action"] == "updated"
                    and text.startswith("# Notes\n\nkeep me\n\n") and text.endswith("\ntail line\n")
                    and "Talk to the user in: English" in text and "javanese" not in text.lower()
                    and text.count(mod.END) == 1)
        ok &= check("isian bebas tersalin persis (tanpa tafsir)",
                    mod.build_block("Basa Jawa krama, ora campur", "Bahasa Indonesia").count(
                        "Talk to the user in: Basa Jawa krama, ora campur\n") == 1)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        (root / "AGENTS.md").write_text("# Project\n\nexisting rules\n")
        rc, res, _ = run(["--project-root", str(root), "--files", "AGENTS.md"])
        text = (root / "AGENTS.md").read_text()
        ok &= check("tanpa blok -> ditambahkan di akhir, isi lama utuh",
                    rc == 0 and res["files"][0]["action"] == "appended"
                    and text.startswith("# Project\n\nexisting rules\n\n" + mod.START))

        broken = "x\n" + mod.START + "\nno end\n"
        (root / "AGENTS.md").write_text(broken)
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("penanda rusak -> file tak disentuh, exit 1, file lain tetap diproses",
                    rc == 1 and res["status"] == "error" and (root / "AGENTS.md").read_text() == broken
                    and [f["action"] for f in res["files"]] == ["error", "created", "created"])

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root), "--dry-run"])
        ok &= check("--dry-run -> lapor created, tak menulis",
                    rc == 0 and res["files"][0]["action"] == "created" and not (root / "AGENTS.md").exists())
        rc, _, err = run(["--project-root", "{project-root}"])
        ok &= check("token {project-root} ditolak -> exit 2", rc == 2 and "real path" in err)
        rc, _, err = run(["--project-root", str(Path(td) / "nope")])
        ok &= check("tanpa config BMad -> exit 2", rc == 2 and "bmad setup" in err)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        run(["--project-root", str(root)])
        before = {p.name: p.read_bytes() for p in (root / "AGENTS.md", root / "CLAUDE.md", root / ".omp" / "RULES.md")}
        # Config psm 1.x tertinggal: bahasa yang ter-resolve bukan setelan project yang sebenarnya.
        (root / "_bmad" / "config.yaml").write_text("psm:\n  communication_language: Javanese\n", encoding="utf-8")
        rc, res, err = run(["--project-root", str(root)])
        after = {p.name: p.read_bytes() for p in (root / "AGENTS.md", root / "CLAUDE.md", root / ".omp" / "RULES.md")}
        ok &= check("config lama belum dipindah -> exit 2, perintah migrasi, blok aturan tak disentuh",
                    rc == 2 and res == {} and "migrate-config.py" in err and "nothing written" in err
                    and after == before)
        (root / "_bmad" / "config.yaml").unlink()
        (root / "_bmad" / "config.toml").write_text("[modules.psm\n", encoding="utf-8")
        rc, res, err = run(["--project-root", str(root)])
        ok &= check("config BMad rusak -> exit 2 dengan sebabnya, tak menulis default",
                    rc == 2 and res == {} and "tak terbaca" in err
                    and (root / "AGENTS.md").read_bytes() == before["AGENTS.md"])

    ok &= guard_tests()
    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


def guard_condition_of(text):
    """Pull the TTSR condition out of the rule frontmatter (single-quoted YAML)."""
    m = re.search(r"^condition: '(.*)'$", text, re.M)
    return m.group(1).replace("''", "'") if m else ""


def guard_tests():
    ok = True
    print("\n[language guard]")
    words = "ora, wis iki,kuwi, mung, sing, mlaku, banjur, Ora"
    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root)])
        guard = root / mod.GUARD_FILE
        ok &= check("tanpa daftar kata -> tak ada penjaga (absent)",
                    rc == 0 and res["language_guard"]["action"] == "absent" and not guard.exists())

        project(td, guard=words)
        rc, res, _ = run(["--project-root", str(root)])
        text = guard.read_text() if guard.exists() else ""
        ok &= check("daftar kata -> .omp/rules/psm-language-guard.md dibuat, kata unik",
                    rc == 0 and res["language_guard"]["action"] == "created"
                    and res["language_guard"]["words"] == 8)
        ok &= check("aturan TTSR: memotong output, berulang tiap giliran, tanpa scope (prosa + semua tool)",
                    text.startswith("---\n") and "\ninterruptMode: always\n" in text
                    and "\nrepeatMode: always\n" in text and "\nscope:" not in text
                    and mod.GUARD_MARK in text)
        ok &= check("pengingat memakai bahasa dari config",
                    "messages to the user in standard Indonesian, no javanese" in text
                    and "in English. Reading text" in text)
        cond = guard_condition_of(text)
        pat = re.compile(cond[4:], re.I) if cond.startswith("(?i)") else None
        hit = lambda s: bool(pat and pat.search(s))
        ok &= check("kondisi diawali (?i) dan terbaca sebagai regex", pat is not None)
        ok &= check("dua kata penanda berdekatan -> kena",
                    hit("Sisih rong gawe sing mlaku; iki sing kelakon")
                    and hit("Kucerocokkan properti (deprecation PHP 8.1 kuwi bug tenanan, ora mung crita)")
                    and hit("Layer 5 lagi mlaku; banjur 6 sel E2E."))
        ok &= check("tanda baca/markdown di antara kata tetap kena",
                    hit("**Ora** mung spec") and hit("hasilnya `ora` mung"))
        ok &= check("satu kata saja, slug berstrip, atau identifier -> tak kena",
                    not hit("Validasi belum ijo, kuwi saja.") and not hit("adv-alur-koreksi-unit-ora-kiwo-mung-x")
                    and not hit("$ora_mung = sing_x;") and not hit("Rencana ini sudah selesai dan diuji."))
        ok &= check("kata berjauhan (> celah) atau beda baris -> tak kena",
                    not hit("ora a b c d e f mung") and not hit("selesai ora\nmung lanjut"))
        ok &= check("daftar kata tak di-hardcode di skrip",
                    not any(w in Path(mod.__file__).read_text().split() for w in ("kuwi", "mung", "mlaku")))
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("jalan ulang -> unchanged", rc == 0 and res["language_guard"]["action"] == "unchanged")

        project(td, guard="")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("daftar dikosongkan -> file penjaga milik psm dihapus",
                    rc == 0 and res["language_guard"]["action"] == "removed" and not guard.exists())

        project(td, guard="ora, o-ra")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("kata tak sah -> error, exit 1, tak menulis",
                    rc == 1 and res["language_guard"]["action"] == "error" and "o-ra" in
                    res["language_guard"]["error"] and not guard.exists())

        project(td, guard="ora, mung")
        guard.parent.mkdir(parents=True, exist_ok=True)
        guard.write_text("<!-- psm:language-guard (managed by psm-setup; generated from psm_language_guard_words) -->\nlama\n")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("file penjaga buatan psm 1.x (penanda lama) -> dikenali dan diperbarui",
                    rc == 0 and res["language_guard"]["action"] == "updated" and mod.GUARD_MARK in guard.read_text())
        guard.write_text("my own rule\n")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("file penjaga tanpa penanda psm -> tak disentuh, exit 1",
                    rc == 1 and res["language_guard"]["action"] == "error"
                    and guard.read_text() == "my own rule\n")
    return ok


if __name__ == "__main__":
    sys.exit(main())
