#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-core-src.py — ekstrak source core dari image flashlight (docker dipalsukan):
cache per image id, image absen tak di-pull, container sementara dihapus lewat ID-nya; plus
next_commands.core_src / adversarial.core_src_dirs di plan.

Jalankan: uv run scripts/tests/test-ps-core-src.py
"""
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
PLAN = HERE / "ps-plan-layers.py"
S = "abcdefghij012345"


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cs = _load("ps-core-src.py", "ps_core_src")
# Tag default 9.1 diturunkan dari peta kanonik, bukan diketik ulang (bump tag tak memecah test).
TAG91 = _load("ps-flashlight-run.py", "ps_flashlight_run_cs").DEFAULT_TAG_MAP["9.1"]


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


class FakeDocker:
    """Palsu `docker`: image ada bila di `images` (ref -> id); `cp` menyalin dari pohon palsu."""

    def __init__(self, images, tree):
        self.images, self.tree, self.calls = images, tree, []

    def __call__(self, *args, timeout=600):
        self.calls.append(args)
        ok = subprocess.CompletedProcess(args, 0, "", "")
        if args[:2] == ("image", "inspect"):
            ref = args[-1]
            return (subprocess.CompletedProcess(args, 0, self.images[ref] + "\n", "")
                    if ref in self.images else subprocess.CompletedProcess(args, 1, "", "no"))
        if args[0] == "create":
            return subprocess.CompletedProcess(args, 0, "cid123\n", "")
        if args[0] == "cp":
            src = Path(self.tree) / args[1].split(":", 1)[1].lstrip("/")
            if not src.exists():
                return subprocess.CompletedProcess(args, 1, "", "no such")
            import shutil
            shutil.copytree(src, args[2])
            return ok
        return ok


def run_main(fake, argv, tmpdir):
    buf = io.StringIO()
    with mock.patch.object(cs, "_docker", fake), \
            mock.patch.object(tempfile, "tempdir", tmpdir), \
            contextlib.redirect_stdout(buf):
        pl = cs._load("ps-plan-layers.py", "ps_plan_layers")
        with mock.patch.object(pl.fl, "docker_available", lambda: True), \
                mock.patch.object(cs, "_load", lambda *a: pl):
            rc = cs.main(argv)
    return rc, json.loads(buf.getvalue() or "{}")


def test_extract():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        tree = Path(td) / "img" / "var" / "www" / "html"
        for d in ("classes", "controllers", "src"):
            (tree / d).mkdir(parents=True)
            (tree / d / "X.php").write_text("<?php // core\n", encoding="utf-8")
        tmp = str(Path(td) / "tmp")
        Path(tmp).mkdir()
        ref = f"prestashop/prestashop-flashlight:{TAG91}"
        fake = FakeDocker({ref: "sha256:aaa"}, Path(td) / "img")
        rc, out = run_main(fake, ["--versions", "9.1,8.1"], tmp)
        dest = Path(tmp) / "psm-core" / TAG91
        ok &= check("9.1: diekstrak ke <tmp>/psm-core/<tag> (classes/controllers/src; config absen "
                    "dilewati), marker ber-image id",
                    rc == 0 and out["core_src"]["9.1"] == str(dest)
                    and (dest / "classes" / "X.php").is_file() and not (dest / "config").exists()
                    and json.loads((dest / ".psm-core.json").read_text())["image_id"] == "sha256:aaa")
        ok &= check("8.1: image tak ada lokal -> null + catatan, tak di-pull",
                    out["core_src"]["8.1"] is None and any("8.1" in n for n in out["notes"])
                    and not any(c[0] == "pull" for c in fake.calls))
        ok &= check("container sementara dihapus lewat ID dari create",
                    ("rm", "cid123") in fake.calls)
        fake2 = FakeDocker({ref: "sha256:aaa"}, Path(td) / "img")
        rc, out = run_main(fake2, ["--versions", "9.1"], tmp)
        ok &= check("image id sama -> cache dipakai, tanpa docker create",
                    rc == 0 and out["core_src"]["9.1"] == str(dest)
                    and not any(c[0] == "create" for c in fake2.calls))
        fake3 = FakeDocker({ref: "sha256:bbb"}, Path(td) / "img")
        rc, out = run_main(fake3, ["--versions", "9.1"], tmp)
        ok &= check("image id berubah -> diekstrak ulang",
                    any(c[0] == "create" for c in fake3.calls)
                    and json.loads((dest / ".psm-core.json").read_text())["image_id"] == "sha256:bbb")
        empty = FakeDocker({ref: "sha256:ccc"}, Path(td) / "kosong")
        rc, out = run_main(empty, ["--versions", "9.1"], tmp)
        ok &= check("image tanpa folder core -> null + catatan, cache lama tak dirusak",
                    out["core_src"]["9.1"] is None and out["notes"]
                    and (dest / "classes" / "X.php").is_file())
    return ok


def test_plan():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod = Path(td) / "mymod"
        mod.mkdir()
        (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module {}\n", encoding="utf-8")
        rep = Path(td) / "rep"
        rep.mkdir()
        cfg = rep / "psm-config.json"
        cfg.write_text(json.dumps({"psm_target_versions": "8.1,9.1"}), encoding="utf-8")
        r = subprocess.run([sys.executable, str(PLAN), str(mod), "--reports-dir", str(rep),
                            "--session", S, "--config", str(cfg), "--per-version",
                            "--multistore", "tidak"], capture_output=True, text=True)
        d = json.loads(r.stdout) if r.returncode == 0 else {}
        adv = d.get("adversarial") or {}
        cmd = (d.get("next_commands") or {}).get("core_src") or ""
        ok &= check("plan: spawn -> next_commands.core_src (--versions cakupan run + --config) & "
                    "core_src_dirs per versi (tag map config)",
                    adv.get("spawn") is True and "ps-core-src.py" in cmd
                    and "--versions 8.1,9.1" in cmd and f"--config {cfg}" in cmd
                    and adv.get("core_src_dirs", {}).get("9.1", "").endswith(f"psm-core/{TAG91}"))
    return ok


def main():
    results = [f() for f in (test_extract, test_plan)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
