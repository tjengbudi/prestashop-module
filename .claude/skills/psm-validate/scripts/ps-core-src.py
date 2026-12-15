#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Salinan source CORE PrestaShop per versi target, diekstrak dari image flashlight lokal — supaya
lensa Lapis 3 (dan orkestrator) memverifikasi signature/perilaku core dengan grep, bukan web.

Kenapa ada: midtrans 2026-12-15, lensa xver memakai 59 web_search + 14x HTTP 404 ke
raw.githubusercontent (branch `9.1.x` tak ada) lalu jatuh ke `develop` — versi yang SALAH — dan
jadi jalur kritis ronde (~15 menit). Image flashlight tiap versi target sudah ada lokal (Lapis 2
memakainya) dan memuat core persis versi itu.

Yang diekstrak: `classes/ controllers/ src/ config/` dari `/var/www/html` image
`prestashop/prestashop-flashlight:<tag>` (tag dari tag map config, sama dgn Lapis 2), ke
`<tmp>/psm-core/<tag>/` (pl.core_src_dir). Cache per image id: image yang sama tak diekstrak
ulang. Image tak ada lokal -> TIDAK di-pull (catatan; lensa jatuh ke web sebagai fallback).
Container sementara dibuat `docker create` (tak pernah jalan) dan dihapus lewat ID-nya sendiri.

Pemakaian (perintah persisnya: `next_commands.core_src` ps-plan-layers):
  uv run scripts/ps-core-src.py --versions 9.1 --config <cfg>

Stdout satu baris JSON: {"core_src": {<versi>: <path>|null}, "notes": [...]}.
Exit: 0 (termasuk sebagian/semua versi tanpa image — lihat notes); 2 input salah.
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
CORE_DIRS = ("classes", "controllers", "src", "config")
WEBROOT = "/var/www/html"
MARKER = ".psm-core.json"


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, _HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _docker(*args, timeout=600):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def image_id(ref):
    try:
        r = _docker("image", "inspect", "--format", "{{.Id}}", ref, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def cached(dest, iid):
    try:
        meta = json.loads((Path(dest) / MARKER).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(meta, dict) and meta.get("image_id") == iid


def extract(ref, iid, dest):
    """Ekstrak CORE_DIRS image `ref` ke `dest` (atomik: folder sementara lalu rename).
    Return None bila sukses, atau pesan galat."""
    dest = Path(dest)
    tmp = dest.with_name(f"{dest.name}.tmp-{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        r = _docker("create", "--label", "psm.purpose=core-src", ref, "true", timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return f"docker create gagal: {e}"
    if r.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        return f"docker create gagal: {r.stderr.strip()[:200]}"
    cid = r.stdout.strip()
    try:
        got = []
        for d in CORE_DIRS:
            cp = _docker("cp", f"{cid}:{WEBROOT}/{d}", str(tmp / d))
            if cp.returncode == 0:
                got.append(d)
        if not got:
            return f"tak satu pun {', '.join(CORE_DIRS)} ada di {WEBROOT} image {ref}"
        (tmp / MARKER).write_text(json.dumps({"image": ref, "image_id": iid, "dirs": got}),
                                  encoding="utf-8")
        shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
        return None
    except (OSError, subprocess.SubprocessError) as e:
        return f"ekstrak gagal: {e}"
    finally:
        try:
            _docker("rm", cid, timeout=120)  # container ini sendiri (ID dari create), tak pernah jalan
        except (OSError, subprocess.SubprocessError):
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", default="1.7.8,8.1,9.1")
    ap.add_argument("--config", help="<cfg> — tag map (psm_flashlight_tag_map) & versi")
    ap.add_argument("--tag-map")
    ap.add_argument("--extra-tag-map")
    args = ap.parse_args(argv)
    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    fl = pl.fl
    if args.config:
        fl.apply_config_file(args, ap, args.config)
    tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
    versions = [v.strip() for v in args.versions.split(",") if v.strip()]
    if not versions:
        print("error: --versions kosong", file=sys.stderr)
        return 2
    out, notes = {}, []
    if not fl.docker_available():
        print(json.dumps({"core_src": {v: None for v in versions},
                          "notes": ["docker tak tersedia — verifikasi core lewat web (fallback)"]}))
        return 0
    for ver in versions:
        tag = fl.resolve_tag(tag_map, ver)
        ref = f"{fl.IMAGE}:{tag}"
        dest = pl.core_src_dir(tag)
        iid = image_id(ref)
        if iid is None:
            out[ver] = None
            notes.append(f"{ver}: image {ref} tak ada lokal (tak di-pull) — Lapis 2 versi itu "
                         "menariknya; sementara itu fallback web")
            continue
        if not cached(dest, iid):
            err = extract(ref, iid, dest)
            if err:
                out[ver] = None
                notes.append(f"{ver}: {err}")
                continue
        out[ver] = str(dest)
    print(json.dumps({"core_src": out, "notes": notes}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
