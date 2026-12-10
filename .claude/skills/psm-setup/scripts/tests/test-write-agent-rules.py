#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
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
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("war", HERE.parent / "write-agent-rules.py")
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def project(td, comm="standard Indonesian, no javanese", doc="English"):
    root = Path(td)
    (root / "_bmad").mkdir()
    (root / "_bmad" / "config.yaml").write_text(
        f"document_output_language: {doc}\ncommunication_language: English\npsm:\n  name: x\n",
        encoding="utf-8")
    (root / "_bmad" / "config.user.yaml").write_text(
        f"user_name: Budi\ncommunication_language: {comm}\n", encoding="utf-8")
    return root


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    res: dict = json.loads(out.getvalue()) if out.getvalue() else {}
    return rc, res, err.getvalue()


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
        ok &= check("bahasa percakapan dari config.user.yaml (overlay menang)",
                    "Talk to the user in: standard Indonesian, no javanese" in agents
                    and res["communication_language"] == "standard Indonesian, no javanese")
        ok &= check("bahasa dokumen dari config.yaml", "Write documents and artifacts in: English" in agents)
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
        ok &= check("aturan file skill psm ada di kedua bentuk, dengan folder patch",
                    "## psm skill files" in agents and mod.PATCH_DIR in agents
                    and "`.claude/skills/psm-*`" in rules and mod.PATCH_DIR in rules)
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("jalan ulang tanpa perubahan -> unchanged",
                    rc == 0 and {f["action"] for f in res["files"]} == {"unchanged"})

        (root / "_bmad" / "config.user.yaml").write_text("communication_language: English\n")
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
        ok &= check("tanpa _bmad/config.yaml -> exit 2", rc == 2 and "config.yaml" in err)

    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
