#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test untuk ps-static-scan.py — verifikasi akurasi ruleset lintas versi.

Jalankan: uv run scripts/tests/test_ps_static_scan.py
Exit 0 = semua lolos, 1 = ada yang gagal.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCAN = Path(__file__).resolve().parent.parent / "ps-static-scan.py"
_spec = importlib.util.spec_from_file_location("ps_static_scan", SCAN)
assert _spec and _spec.loader
_scan_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_scan_mod)
mod_validate = _scan_mod.validate_extra_rules

GOOD_MAIN = '''<?php
class GoodMod extends Module {
    public function __construct() {
        $this->name = 'goodmod';
        $this->ps_versions_compliancy = ['min' => '1.7.0.0', 'max' => _PS_VERSION_];
    }
}
'''
BAD_MAIN = '''<?php
class BadMod extends Module {
    public function __construct() { $this->name = 'badmod'; }
    public function hookActionAdminLoginControllerBefore($p) {
        $x = Tools::jsonEncode($p);
        $a = new Attribute(1);
        return $x . $a;
    }
}
'''


def make_module(tmp, name, main_src, with_index=True, tpl=None):
    d = tmp / name
    d.mkdir()
    (d / f"{name}.php").write_text(main_src)
    if with_index:
        (d / "index.php").write_text("<?php")
    if tpl is not None:
        sub = d / "views"
        sub.mkdir()
        if with_index:
            (sub / "index.php").write_text("<?php")
        (sub / "x.tpl").write_text(tpl)
    return d


def run_scan(module_dir, versions, extra_args=None):
    p = subprocess.run(
        ["uv", "run", str(SCAN), str(module_dir), "--versions", versions, *(extra_args or [])],
        capture_output=True, text=True,
    )
    return json.loads(p.stdout), p.returncode


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # 1. Module bersih + compliancy -> lolos semua versi
        good = make_module(tmp, "goodmod", GOOD_MAIN, tpl="<div>{$x|escape:'html'}</div>")
        res, rc = run_scan(good, "1.7.8,8.1,9.1")
        ok &= check("module bersih lolos semua versi", res["pass"] and rc == 0)
        ok &= check("compliancy ada -> tak ada struct-compliancy", all(
            "struct-compliancy" not in [f["id"] for f in v["findings"]] for v in res["versions"].values()))

        # 2. Module buruk: Attribute & jsonEncode -> error di 8/9, bukan 1.7
        bad = make_module(tmp, "badmod", BAD_MAIN)
        res, rc = run_scan(bad, "1.7.8,8.1,9.1")
        v87 = [f["id"] for f in res["versions"]["1.7.8"]["findings"]]
        v81 = [f["id"] for f in res["versions"]["8.1"]["findings"]]
        v91 = [f["id"] for f in res["versions"]["9.1"]["findings"]]
        ok &= check("Attribute kena di 8.1 & 9.1", "cls-attribute" in v81 and "cls-attribute" in v91)
        ok &= check("Attribute TIDAK kena di 1.7.8", "cls-attribute" not in v87)
        ok &= check("jsonEncode kena di 8/9", "mth-tools-jsonencode" in v81 and "mth-tools-jsonencode" in v91)
        ok &= check("login hook (method case-insensitive) kena di 9.1", "hook-admin-login" in v91)
        ok &= check("compliancy hilang kena semua versi", all(
            "struct-compliancy" in [f["id"] for f in v["findings"]] for v in res["versions"].values()))
        ok &= check("module buruk -> overall gagal + exit 1", not res["pass"] and rc == 1)

        # 3. compliancy hanya dalam komentar -> tetap dianggap hilang (pattern butuh '=')
        commented = make_module(tmp, "commod", '<?php\nclass C extends Module {\n// ps_versions_compliancy diatur di tempat lain\n}\n')
        res, _ = run_scan(commented, "8.1")
        ok &= check("compliancy dalam komentar tak dihitung ada",
                    "struct-compliancy" in [f["id"] for f in res["versions"]["8.1"]["findings"]])

        # 4. index.php hilang -> warning struct-index-php
        noindex = make_module(tmp, "noidx", GOOD_MAIN, with_index=False)
        res, _ = run_scan(noindex, "8.1")
        ok &= check("index.php hilang -> struct-index-php",
                    "struct-index-php" in [f["id"] for f in res["versions"]["8.1"]["findings"]])

        # 5. compliancy range: min 9.0 -> gagal di 1.7.8 saja
        ranged = make_module(tmp, "rangemod", GOOD_MAIN.replace("'min' => '1.7.0.0'", "'min' => '9.0'"))
        res, _ = run_scan(ranged, "1.7.8,9.1")
        ok &= check("min 9.0 -> struct-compliancy-range kena di 1.7.8",
                    "struct-compliancy-range" in [f["id"] for f in res["versions"]["1.7.8"]["findings"]])
        ok &= check("min 9.0 -> range TIDAK kena di 9.1",
                    "struct-compliancy-range" not in [f["id"] for f in res["versions"]["9.1"]["findings"]])

        # 5b. min persis versi target ('9.1.0' untuk target 9.1) mencakup garis itu; min di atasnya tidak.
        exact = make_module(tmp, "exactmod", GOOD_MAIN.replace("'min' => '1.7.0.0'", "'min' => '9.1.0'"))
        res, _ = run_scan(exact, "9.1")
        ok &= check("min 9.1.0 -> range TIDAK kena di target 9.1",
                    "struct-compliancy-range" not in [f["id"] for f in res["versions"]["9.1"]["findings"]])
        above = make_module(tmp, "abovemod", GOOD_MAIN.replace("'min' => '1.7.0.0'", "'min' => '9.1.5'"))
        res, _ = run_scan(above, "9.1")
        ok &= check("min 9.1.5 -> range kena di target 9.1",
                    "struct-compliancy-range" in [f["id"] for f in res["versions"]["9.1"]["findings"]])

        # 6. max literal terlalu rendah -> gagal di 9.1; max _PS_VERSION_ aman semua versi
        maxed = make_module(tmp, "maxmod", GOOD_MAIN.replace("'max' => _PS_VERSION_", "'max' => '8.99'"))
        res, _ = run_scan(maxed, "9.1")
        ok &= check("max 8.99 -> struct-compliancy-range kena di 9.1",
                    "struct-compliancy-range" in [f["id"] for f in res["versions"]["9.1"]["findings"]])
        res, _ = run_scan(good, "1.7.8,8.1,9.1")
        ok &= check("max _PS_VERSION_ -> range aman semua versi", all(
            "struct-compliancy-range" not in [f["id"] for f in v["findings"]] for v in res["versions"].values()))
        ok &= check("tanpa composer.json -> tak ada struct-composer-prepend", all(
            "struct-composer-prepend" not in [f["id"] for f in v["findings"]] for v in res["versions"].values()))

        # 7. composer.json tanpa prepend-autoloader=false -> error; dengan -> aman
        comp = make_module(tmp, "compmod", GOOD_MAIN)
        (comp / "composer.json").write_text('{"name": "x/compmod"}')
        res, _ = run_scan(comp, "8.1")
        ok &= check("composer tanpa prepend-autoloader=false -> struct-composer-prepend",
                    "struct-composer-prepend" in [f["id"] for f in res["versions"]["8.1"]["findings"]])
        (comp / "composer.json").write_text('{"config": {"prepend-autoloader": false}}')
        res, _ = run_scan(comp, "8.1")
        ok &= check("prepend-autoloader false -> tak ada struct-composer-prepend",
                    "struct-composer-prepend" not in [f["id"] for f in res["versions"]["8.1"]["findings"]])

        # 7b. --extra-rules MENAMBAH ke ruleset default (determinism-3: aturan knowledge
        # base masuk skrip via merge, bukan hand-scan model / mengganti ruleset inti)
        extra = tmp / "extra-rules.json"
        extra.write_text(json.dumps({"forbidden_functions": [
            {"id": "xtra-marker", "severity": "error", "kind": "function",
             "affects": ["1.7", "8", "9"], "pattern": r"\bpsm_forbidden_marker\s*\(",
             "message": "fungsi terlarang (aturan tambahan)", "fix": "hapus"}]}))
        xmod = make_module(tmp, "xmod", GOOD_MAIN.replace(
            "$this->name = 'goodmod';", "$this->name = 'xmod'; psm_forbidden_marker(1);"))
        res, rc = run_scan(xmod, "8.1", ["--extra-rules", str(extra)])
        ids_x = [f["id"] for f in res["versions"]["8.1"]["findings"]]
        ok &= check("--extra-rules: aturan tambahan kena (xtra-marker) & exit 1",
                    "xtra-marker" in ids_x and rc == 1)
        res, rc = run_scan(xmod, "8.1")
        ok &= check("tanpa --extra-rules: aturan tambahan tak aktif (default utuh)",
                    "xtra-marker" not in [f["id"] for f in res["versions"]["8.1"]["findings"]] and rc == 0)

        # 7c. Gerbang skema --extra-rules: pelanggaran = exit 2 (input rusak), BUKAN
        # exit 1 (kode "module punya error") dan BUKAN drop senyap.
        def run_raw(module_dir, versions, extra_args):
            return subprocess.run(["uv", "run", str(SCAN), str(module_dir), "--versions", versions,
                                   *extra_args], capture_output=True, text=True)

        badgrp = tmp / "bad-group.json"
        badgrp.write_text(json.dumps({"custom_rules": [
            {"id": "x", "severity": "error", "kind": "function", "affects": ["8"],
             "pattern": "x", "message": "m"}]}))
        p = run_raw(xmod, "8.1", ["--extra-rules", str(badgrp)])
        ok &= check("extra-rules grup tak dikenal -> exit 2 & disebut (bukan drop senyap)",
                    p.returncode == 2 and "custom_rules" in p.stderr)
        nopat = tmp / "no-pattern.json"
        nopat.write_text(json.dumps({"forbidden_functions": [
            {"id": "np", "severity": "error", "kind": "function", "affects": ["8"], "message": "m"}]}))
        p = run_raw(xmod, "8.1", ["--extra-rules", str(nopat)])
        ok &= check("extra-rules rule tanpa pattern -> exit 2 (bukan KeyError exit 1)",
                    p.returncode == 2 and "pattern" in p.stderr)
        badre = tmp / "bad-regex.json"
        badre.write_text(json.dumps({"forbidden_functions": [
            {"id": "br", "severity": "error", "kind": "function", "affects": ["8"],
             "pattern": "(unclosed", "message": "m"}]}))
        p = run_raw(xmod, "8.1", ["--extra-rules", str(badre)])
        ok &= check("extra-rules regex tak valid -> exit 2", p.returncode == 2)
        badsev = tmp / "bad-sev.json"
        badsev.write_text(json.dumps({"forbidden_functions": [
            {"id": "bs", "severity": "critical", "kind": "function", "affects": ["8"],
             "pattern": "x", "message": "m"}]}))
        p = run_raw(xmod, "8.1", ["--extra-rules", str(badsev)])
        ok &= check("extra-rules severity di luar enum -> exit 2", p.returncode == 2)
        def _one(rule, grp="forbidden_functions"):
            return mod_validate({grp: [rule]})

        base = {"id": "r", "severity": "error", "kind": "function", "affects": ["8"], "message": "m"}

        ok &= check("extra-rules sehat -> lolos gerbang (tanpa pelanggaran)",
                    mod_validate({"forbidden_functions": [
                        {"id": "good", "severity": "error", "kind": "function", "affects": ["8"],
                         "pattern": r"\bfoo\(", "message": "m"}]}) == [])
        # REGRESI: tipe ELEMEN yang dibaca kode scan, bukan cuma container
        ok &= check("affects [9] angka -> pelanggaran (dulu lolos & rule diam-diam tak menyala)",
                    len(_one({**base, "pattern": "x", "affects": [9]})) == 1)
        ok &= check("affects ['9'] major key -> lolos", _one({**base, "pattern": "x", "affects": ["9"]}) == [])
        # Domain kini MEMUAT minor satu tingkat: perilaku yang beda antar-minor (Hummingbird
        # di 9.1 tapi bukan 9.0) mustahil ditulis selama domainnya major-only — penulis
        # aturan terpaksa memilih antara ditolak skema atau temuan palsu di minor tetangga.
        ok &= check("affects ['9.1'] minor key -> lolos (perilaku khas-minor bisa ditulis)",
                    _one({**base, "pattern": "x", "affects": ["9.1"]}) == [])
        ok &= check("affects ['1.7.8'] minor dari major dua-komponen -> lolos",
                    _one({**base, "pattern": "x", "affects": ["1.7.8"]}) == [])
        # ...tapi gerbangnya tetap gerbang: yang di luar domain masih ditolak, karena
        # alasannya tak berubah — key yang tak pernah punya pasangan = rule mati diam.
        ok &= check("affects ['9.1.4'] patch -> pelanggaran (norm_versions tak pernah emit patch)",
                    len(_one({**base, "pattern": "x", "affects": ["9.1.4"]})) == 1)
        ok &= check("affects ['7.1'] minor dari major TAK dikenal -> pelanggaran",
                    len(_one({**base, "pattern": "x", "affects": ["7.1"]})) == 1)
        ok &= check("affects ['9.x'] bukan angka -> pelanggaran",
                    len(_one({**base, "pattern": "x", "affects": ["9.x"]})) == 1)
        ok &= check("affects ['PS9'] -> pelanggaran (bentuk bebas tetap ditolak)",
                    len(_one({**base, "pattern": "x", "affects": ["PS9"]})) == 1)
        ok &= check("affects [] KOSONG -> pelanggaran (lolos cek tipe tapi rule tak pernah menyala)",
                    len(_one({**base, "pattern": "x", "affects": []})) == 1)
        ok &= check("files [123] -> pelanggaran (dulu TypeError di rglob -> exit 1)",
                    len(_one({**base, "pattern": "x", "files": [123]})) == 1)
        ok &= check("files [''] kosong -> pelanggaran (dulu diam-diam tak memindai apa pun)",
                    len(_one({**base, "pattern": "x", "files": [""]})) == 1)
        ok &= check("extra-rules struktural: expect tak dikenal -> pelanggaran",
                    len(mod_validate({"structure": [
                        {"id": "s", "severity": "error", "kind": "structure", "affects": ["8"],
                         "expect": "ngawur", "message": "m"}]})) == 1)

        # REGRESI: gerbang harus menjaga TIPE tiap field yang disentuh kode pindai,
        # bukan cuma keberadaannya. Empat bentuk di bawah dulu LOLOS gerbang lalu
        # meledak (KeyError/TypeError/re.error) -> exit 1 = kode "module punya error".
        ok &= check("struktural expect=present TANPA pattern -> pelanggaran (dulu KeyError saat scan)",
                    len(_one({**base, "kind": "compliancy", "expect": "present"}, "structure")) == 1)
        ok &= check("struktural expect non-present tanpa pattern -> LOLOS (pattern memang tak dipakai)",
                    _one({**base, "kind": "structure", "expect": "index_php_each_dir"}, "structure") == [])
        ok &= check("pattern non-string -> pelanggaran (dulu TypeError DI DALAM validator)",
                    len(_one({**base, "pattern": 123})) == 1)
        ok &= check("negate_pattern regex rusak -> pelanggaran (dulu tak divalidasi sama sekali)",
                    len(_one({**base, "pattern": "x", "negate_pattern": "("})) == 1)
        ok &= check("negate_pattern non-string -> pelanggaran",
                    len(_one({**base, "pattern": "x", "negate_pattern": 5})) == 1)
        ok &= check("affects bukan list -> pelanggaran (dulu TypeError di loop scan)",
                    len(_one({**base, "pattern": "x", "affects": 9})) == 1)
        ok &= check("files bukan list -> pelanggaran",
                    len(_one({**base, "pattern": "x", "files": "*.php"})) == 1)

        # ...dan benar-benar tak crash lewat CLI (exit 2, bukan traceback exit 1)
        for name, rule in (("nopattern-struct", {**base, "kind": "compliancy", "expect": "present"}),
                           ("pattern-int", {**base, "pattern": 123}),
                           ("negate-broken", {**base, "pattern": "x", "negate_pattern": "("}),
                           ("affects-int", {**base, "pattern": "x", "affects": 9})):
            f = tmp / f"{name}.json"
            grp = "structure" if "struct" in name else "forbidden_functions"
            f.write_text(json.dumps({grp: [rule]}))
            p = run_raw(xmod, "8.1", ["--extra-rules", str(f)])
            ok &= check(f"CLI {name} -> exit 2 bersih (bukan crash exit 1)",
                        p.returncode == 2 and "Traceback" not in p.stderr)

    # 7d. skip-vendor: komponen RELATIF, bukan substring & bukan path absolut
    with tempfile.TemporaryDirectory() as td2:
        tmp2 = Path(td2)
        # (a) module DI BAWAH ancestor bernama vendor/ -> source-nya TETAP dipindai
        deep = tmp2 / "vendor" / "acme" / "shop" / "modules"
        deep.mkdir(parents=True)
        vmod = make_module(deep, "vmod", GOOD_MAIN.replace(
            "$this->name = 'goodmod';", "$this->name = 'vmod'; eval('1;');"))
        res, _ = run_scan(vmod, "8.1")
        ok &= check("module di bawah ancestor vendor/ -> source TETAP dipindai (fn-eval kena)",
                    "fn-eval" in [f["id"] for f in res["versions"]["8.1"]["findings"]])
        # (b) folder bernama myvendor/ BUKAN vendor -> tetap dipindai (dulu substring membuangnya)
        mv = make_module(tmp2, "mvmod", GOOD_MAIN)
        (mv / "myvendor").mkdir()
        (mv / "myvendor" / "index.php").write_text("<?php")
        (mv / "myvendor" / "thing.php").write_text("<?php eval($a);")
        res, _ = run_scan(mv, "8.1")
        occ = [o["file"] for f in res["versions"]["8.1"]["findings"] if f["id"] == "fn-eval"
               for o in f["occurrences"]]
        ok &= check("folder 'myvendor/' tetap dipindai (bukan vendor/)",
                    any("myvendor" in o for o in occ))
        # (c) vendor/ MILIK module tetap dilewati
        (mv / "vendor").mkdir()
        (mv / "vendor" / "dep.php").write_text("<?php eval($b);")
        res, _ = run_scan(mv, "8.1")
        occ = [o["file"] for f in res["versions"]["8.1"]["findings"] if f["id"] == "fn-eval"
               for o in f["occurrences"]]
        ok &= check("vendor/ milik module tetap dilewati", not any(o.startswith("vendor") for o in occ))

    # 8. Kontrak authoring ruleset: pattern/expect konsisten dgn kind (rule salah-tulis
    #    ketahuan di test, bukan KeyError saat scan)
    EXPECTS = {"present", "index_php_each_dir", "composer_prepend_autoloader_false", "compliancy_covers_target"}
    rules_doc = json.loads((SCAN.parent.parent / "assets" / "ps-rules.json").read_text(encoding="utf-8"))
    bad_rules = []
    for grp, items in rules_doc.items():
        if grp == "_meta":
            continue
        for r in items:
            structural = r.get("kind") in ("structure", "compliancy")
            if not all(k in r for k in ("id", "severity", "affects", "kind", "message")):
                bad_rules.append(f"{grp}:{r.get('id', '?')} field wajib hilang")
            elif structural and (r.get("expect") not in EXPECTS or (r["expect"] == "present" and "pattern" not in r)):
                bad_rules.append(f"{r['id']}: expect tak valid utk rule struktural")
            elif not structural and "pattern" not in r:
                bad_rules.append(f"{r['id']}: rule non-struktural tanpa pattern (KeyError saat scan)")
    ok &= check(f"kontrak ruleset: pattern/expect konsisten dgn kind ({bad_rules or 'bersih'})", not bad_rules)
    # _meta.schema = satu-satunya spec yang dibaca penulis aturan KB; ia HARUS sepakat
    # dgn validator & scan (dulu menjanjikan severity 'info' & tak menyebut domain affects)
    schema = rules_doc["_meta"]["schema"]
    ok &= check("_meta.schema: severity sepakat dgn validator (error|warning, tanpa info)",
                "error|warning" in schema and "|info" not in schema)
    ok &= check("_meta.schema: domain affects didokumentasikan (major + minor key)",
                "MAJOR KEY" in schema and "1.7 | 8 | 9" in schema
                and "MINOR KEY" in schema and "minor_rules_skipped" in schema)
    # Dulu daftar major diketik ulang di sini — copy ketiga dari domain yang sama.
    # Pakai pemiliknya, supaya test tak bisa lolos atas definisi yang beda dari skrip.
    ok &= check("ruleset sendiri patuh domain affects & enum severity",
                all(_scan_mod.is_domain_key(a) and r["severity"] in ("error", "warning")
                    for g, items in rules_doc.items() if g != "_meta"
                    for r in items for a in r["affects"]))
    # Aturan khas-minor cuma menyala bila psm_target_versions menyebut minor-nya. Ruleset
    # yang menyebut minor di luar target default = aturan yang tak pernah jalan di jalur
    # kanonik — drift yang senyap justru karena tiap bagiannya sah sendiri-sendiri.
    default_keys = {k for _, keys in
                    _scan_mod.norm_versions(_scan_mod.DEFAULT_TARGETS.split(",")) for k in keys}
    orphan_minor = sorted({a for g, items in rules_doc.items() if g != "_meta"
                           for r in items for a in r["affects"]
                           if a not in _scan_mod.MAJOR_KEYS and a not in default_keys})
    ok &= check(f"aturan minor selaras psm_target_versions default ({orphan_minor or 'bersih'})",
                not orphan_minor)

    # --- determinism-2 (analyze 2026-07-17-1024): "folder mana yang BUKAN source module"
    # punya satu pemilik (is_skipped) tapi dulu cuma satu call site. Dua seam lain
    # hand-roll: cabang glob tak menyaring sama sekali, index_php_each_dir mencocokkan
    # "vendor" di path ABSOLUT (buta node_modules/.git, dan membuang module yang kebetulan
    # berada di bawah ancestor bernama vendor/).
    with tempfile.TemporaryDirectory() as td3:
        t3 = Path(td3)
        m = make_module(t3, "skipmod", GOOD_MAIN)
        for third in ("vendor/acme", "node_modules/pkg", ".git"):
            d = m / third
            d.mkdir(parents=True)
            (d / "bad.php").write_text("<?php eval($x);")
            (d / "bad.tpl").write_text("{$x nofilter}")
        res, rc = run_scan(m, "9.1")
        locs = [o["file"] for f in res["versions"]["9.1"]["findings"] for o in f.get("occurrences", [])]
        ok &= check("seam struktural: index.php tak dituntut di vendor/node_modules/.git",
                    not any(k in l for l in locs for k in ("vendor", "node_modules", ".git")))
        extra = t3 / "extra.json"
        extra.write_text(json.dumps({"forbidden_functions": [
            {"id": "kb-no-eval", "severity": "error", "kind": "function", "message": "eval terlarang",
             "fix": "buang eval", "files": ["*.php"], "pattern": r"eval\(", "affects": ["9"]}]}))
        res, rc = run_scan(m, "9.1", ["--extra-rules", str(extra)])
        ok &= check("seam glob (jalur aturan KB): eval di vendor pihak-ketiga TAK memblok module bersih",
                    res["pass"] and rc == 0)
        nest = t3 / "vendor" / "proj"
        nest.mkdir(parents=True)
        m2 = make_module(nest, "nestmod", BAD_MAIN)
        (m2 / "sub").mkdir()
        (m2 / "sub" / "x.php").write_text("<?php")
        res, _ = run_scan(m2, "9.1")
        ids = [f["id"] for f in res["versions"]["9.1"]["findings"]]
        ok &= check("module DI BAWAH ancestor vendor/ tetap dipindai (bukan diam-diam kosong)",
                    "cls-attribute" in ids and "struct-index-php" in ids)

    # --- determinism-3 (sisi produsen): output WAJIB membawa jejak ruleset yang
    # memproduksinya. Ini kontrak lintas-skrip — ps-plan-layers memutuskan reuse dari
    # jejak ini; tanpa jejak, ia tak punya dasar dan (benar) menolak reuse selamanya.
    with tempfile.TemporaryDirectory() as td5:
        t5 = Path(td5)
        m5 = make_module(t5, "provmod", GOOD_MAIN)
        res, _ = run_scan(m5, "9.1")
        prov = res.get("ruleset")
        ok &= check("output static mencatat jejak ruleset (files + mtime)",
                    isinstance(prov, dict) and len(prov.get("files") or []) == 1
                    and isinstance(prov.get("mtime"), float) and prov["mtime"] > 0)
        x5 = t5 / "extra.json"
        x5.write_text(json.dumps({"removed_hooks": []}))
        res, _ = run_scan(m5, "9.1", ["--extra-rules", str(x5)])
        ok &= check("jejak ruleset ikut memuat --extra-rules (aturan KB bagian dari vonis)",
                    len(res["ruleset"]["files"]) == 2
                    and any("extra.json" in f for f in res["ruleset"]["files"]))

    # --- determinism-5: "bukan module PrestaShop" vs "aku tak bisa memilih" adalah dua
    # jawaban berbeda; meleburnya jadi main_file_found:false membuat stop terminal
    # memvonis module nyata yang nama folder-nya tak cocok.
    with tempfile.TemporaryDirectory() as td4:
        t4 = Path(td4)
        conv = make_module(t4, "convmod", GOOD_MAIN)
        f, reason = _scan_mod.find_main_file(conv)
        ok &= check("konvensi <folder>.php -> ketemu, tanpa alasan", f is not None and reason is None)
        mm = t4 / "clonemod-master"
        mm.mkdir()
        (mm / "clonemod.php").write_text(GOOD_MAIN)
        (mm / "autoload.php").write_text("<?php // helper")
        (mm / "index.php").write_text("<?php")
        f, reason = _scan_mod.find_main_file(mm)
        ok &= check("nama folder tak cocok -> dipilih via 'extends Module' (dulu: 'bukan module')",
                    f is not None and f.name == "clonemod.php" and reason is None)
        empty = t4 / "nomod"
        empty.mkdir()
        (empty / "readme.txt").write_text("hi")
        f, reason = _scan_mod.find_main_file(empty)
        ok &= check("tanpa PHP di root -> no_php_at_root (satu-satunya alasan berhenti)",
                    f is None and reason == "no_php_at_root")
        amb = t4 / "ambmod"
        amb.mkdir()
        (amb / "a.php").write_text("<?php class A extends Module {}")
        (amb / "b.php").write_text("<?php class B extends Module {}")
        f, reason = _scan_mod.find_main_file(amb)
        ok &= check("dua kandidat extends Module -> ambiguous_main_file, bukan 'bukan module'",
                    f is None and reason == "ambiguous_main_file")
        (amb / "helper.php").write_text("<?php class Helper {}")  # bukan Module
        res, _ = run_scan(amb, "9.1")
        # det-3 (ronde-6): kandidat memuat extends_module (find_main_file sudah menghitungnya
        # lalu membuangnya). Model membaca fakta, tak meng-grep source ulang; ia membedakan
        # >=2-extends (rename) dari 0-extends (bukan module) dari field ini.
        cands = res.get("main_file_candidates")
        ok &= check("CLI: main_file_reason + kandidat ber-extends_module disurface",
                    res.get("main_file_reason") == "ambiguous_main_file"
                    and cands == [{"file": "a.php", "extends_module": True},
                                  {"file": "b.php", "extends_module": True},
                                  {"file": "helper.php", "extends_module": False}])

    # determinism-1 (analyze ronde-5, CRITICAL): cakupan aturan itu fakta yang DIHITUNG.
    # Dulu versi di luar domain ruleset dilewati SETIAP aturan lalu keluar pass=true, dan
    # agregat membacanya sbg konklusif lolos -> module ber-eval() siap-rilis di --versions 1.6.
    with tempfile.TemporaryDirectory() as td6:
        t6 = Path(td6)
        evil = make_module(t6, "evilmod", GOOD_MAIN + "<?php eval($x); ?>\n")
        rc_p = subprocess.run(["uv", "run", str(SCAN), str(evil), "--versions", "8.1,1.6"],
                              capture_output=True, text=True)
        ok &= check("versi target di luar domain ruleset -> exit 2 (dulu: pass=true konklusif)",
                    rc_p.returncode == 2 and "1.6" in rc_p.stderr
                    and "domain ruleset" in rc_p.stderr and "Traceback" not in rc_p.stderr)
        # Cerminan gerbang `affects` di sisi aturan: sah di satu arah, sah di arah sebaliknya.
        rc_ok = subprocess.run(["uv", "run", str(SCAN), str(evil), "--versions", "1.7.8,8.1,9.1"],
                               capture_output=True, text=True)
        ok &= check("versi target di dalam domain -> jalan normal (gerbang tak kelebihan sapu)",
                    rc_ok.returncode in (0, 1) and "domain ruleset" not in rc_ok.stderr)

        res, _ = run_scan(evil, "1.7.8,8.1,9.1")
        ok &= check("tiap versi mencatat rules_evaluated > 0 supaya agregat bisa membedakan "
                    "'bersih' dari 'tak dinilai'",
                    all(m.get("rules_evaluated", 0) > 0 for m in res["versions"].values()))

        # Seam yang gerbang domain TAK bisa lihat: --rules MENGGANTI ruleset. File KB yang cuma
        # menyebut major lain membuat target sah lolos gerbang lalu dinilai nol aturan — persis
        # kondisi yang sama, satu seam di sebelah. Angkanya yang menangkapnya, bukan gerbangnya.
        only9 = t6 / "only9.json"
        only9.write_text(json.dumps({"forbidden_functions": [
            {"id": "kb-only9", "severity": "error", "kind": "function", "affects": ["9"],
             "pattern": r"\bmysql_query\b", "message": "kb", "fix": "kb"}]}), encoding="utf-8")
        res9, _ = run_scan(evil, "8.1", extra_args=["--rules", str(only9)])
        ok &= check("--rules yang tak menyebut major target -> rules_evaluated 0 (bukan 'lolos')",
                    res9["versions"]["8.1"]["rules_evaluated"] == 0
                    and res9["versions"]["8.1"]["pass"] is True)

        # Refutasi verifier: gerbang skema dipasang HANYA di kanal MENAMBAH (--extra-rules),
        # sementara --rules MENGGANTI dimuat mentah — jadi rule yang tak akan pernah menyala
        # lolos lewat flag di sebelahnya & module ber-eval() dinyatakan lolos konklusif.
        # rules_evaluated tak menangkapnya: satu rule yang selamat menjaga hitungannya positif.
        dead = t6 / "dead.json"
        dead.write_text(json.dumps({"forbidden_functions": [
            {"id": "kb-idx", "severity": "error", "kind": "function", "affects": ["9"],
             "pattern": r"\bnever_matches_xyz\b", "message": "hidup", "fix": "-"},
            {"id": "kb-eval", "severity": "error", "kind": "function", "affects": [9],
             "pattern": r"\beval\s*\(", "message": "mati: affects angka", "fix": "-"}]}),
            encoding="utf-8")
        rc_dead = subprocess.run(["uv", "run", str(SCAN), str(evil), "--versions", "9.1",
                                  "--rules", str(dead)], capture_output=True, text=True)
        ok &= check("--rules ber-rule mati (affects angka) -> exit 2 seperti --extra-rules "
                    "(dulu: eval() lolos, ready=true)",
                    rc_dead.returncode == 2 and "kb-eval" in rc_dead.stderr
                    and "Traceback" not in rc_dead.stderr)
        rc_live = subprocess.run(["uv", "run", str(SCAN), str(evil), "--versions", "9.1",
                                  "--rules", str(only9)], capture_output=True, text=True)
        ok &= check("--rules yang sah tetap jalan (gerbang tak kelebihan sapu)",
                    rc_live.returncode in (0, 1) and "validasi skema" not in rc_live.stderr)
        ok &= check("ruleset bawaan patuh gerbang yang kini dipasang ke --rules",
                    _scan_mod.validate_extra_rules(
                        json.loads(_scan_mod.DEFAULT_RULES.read_text()), label="ruleset") == [])

        # customization-3: token {project-root} tak terekspansi = path filesystem harfiah.
        # unresolved_path_args satu pemilik.
        ok &= check("unresolved_path_args tangkap token, lewati path bersih & None",
                    _scan_mod.unresolved_path_args(
                        [("-o", "{project-root}/x"), ("--rules", "/abs/ok.json"),
                         ("--extra-rules", None)]) == [("-o", "{project-root}/x")])
        rc_tok = subprocess.run(["uv", "run", str(SCAN), str(evil), "--versions", "9.1",
                                 "-o", "{project-root}/out.json"], capture_output=True, text=True)
        ok &= check("CLI: -o ber-token {project-root} -> exit 2 error input (bukan tulis junk dir)",
                    rc_tok.returncode == 2 and "belum diresolve di -o" in rc_tok.stderr
                    and "Traceback" not in rc_tok.stderr)

        # Gerbang minor end-to-end. Aturan khas-9.1 (theme di-hardcode) TIDAK boleh
        # menyala di 9.0 — kalau menyala, minor key cuma kosmetik dan module yang sah
        # di 9.0 diblok. Sebaliknya, target telanjang '9' harus MELAPORKAN aturan yang
        # tak dinilai; kalau diam, "bersih di 9" menyembunyikan cakupan yang hilang.
        themed = make_module(t6, "thememod", GOOD_MAIN.replace("'goodmod'", "'thememod'"),
                             tpl="<img src=\"/themes/classic/assets/x.png\">")
        res91, rc91 = run_scan(themed, "9.1")
        res90, rc90 = run_scan(themed, "9.0")
        res9, _ = run_scan(themed, "9")
        ok &= check("aturan khas-9.1 (smarty-hardcoded-theme) menyala di 9.1 & memblok",
                    "smarty-hardcoded-theme" in [f["id"] for f in res91["versions"]["9.1"]["findings"]]
                    and rc91 == 1)
        ok &= check("aturan khas-9.1 TIDAK menyala di 9.0 (minor bukan sekadar kosmetik)",
                    "smarty-hardcoded-theme" not in [f["id"] for f in res90["versions"]["9.0"]["findings"]]
                    and rc90 == 0)
        ok &= check("9.1 dinilai penuh -> minor_rules_skipped kosong",
                    res91["versions"]["9.1"]["minor_rules_skipped"] == [])
        ok &= check("9.0 & '9' melaporkan aturan 9.1 tak dinilai (cakupan hilang tak didiamkan)",
                    "9.1" in res90["versions"]["9.0"]["minor_rules_skipped"]
                    and "9.1" in res9["versions"]["9"]["minor_rules_skipped"])
        ok &= check("keys per versi: '9.1' -> major+minor, '9' -> major saja",
                    res91["versions"]["9.1"]["keys"] == ["9", "9.1"]
                    and res9["versions"]["9"]["keys"] == ["9"])
        # Minor key = SEJAK minor itu: perilaku 9.1 (theme literal = error Validator) tetap
        # ada di 9.2. Cocok-persis dulu membuat target 9.2 diam-diam kehilangan aturan 9.1.
        res92, rc92 = run_scan(themed, "9.2")
        ok &= check("aturan khas-9.1 ikut menyala di 9.2 (minor key = sejak minor itu)",
                    "smarty-hardcoded-theme" in [f["id"] for f in res92["versions"]["9.2"]["findings"]]
                    and rc92 == 1 and res92["versions"]["9.2"]["minor_rules_skipped"] == []
                    and res92["versions"]["9.2"]["keys"] == ["9", "9.2"])
        am = _scan_mod.affects_match
        ok &= check("affects_match: major persis; minor sejak, hanya dalam major yang sama",
                    am("9", ("9", "9.2")) and am("9.1", ("9", "9.1")) and am("9.1", ("9", "9.2"))
                    and not am("9.1", ("9", "9.0")) and not am("9.1", ("9",))
                    and not am("8.2", ("9", "9.2")) and not am("9.2", ("9", "9.1"))
                    and am("1.7.7", ("1.7", "1.7.8")) and not am("8", ("9", "9.1")))

    # Komentar bukan kode: pola di dalam komentar tak boleh MEMBLOK rilis. Audiens skill ini
    # adalah module yang sedang dibawa lintas 1.7/8/9, tempat komentar migrasi & cabang legacy
    # ter-comment memang hidup — dan temuan static selalu konklusif, jadi false positive di
    # sini menjatuhkan `ready` tanpa jalan keluar (SKILL.md melarang menilai ulang vonis skrip).
    with tempfile.TemporaryDirectory() as td7:
        t7 = Path(td7)

        def ids(mod_dir, ver="9.1"):
            r, _ = run_scan(mod_dir, ver)
            return [f["id"] for f in r["versions"][ver]["findings"]]

        cmt = make_module(t7, "cmtmod", GOOD_MAIN + (
            "<?php\n"
            "// legacy: Tools::jsonEncode dihapus di PS9, pakai json_encode\n"
            "# Attribute:: juga sudah tidak ada\n"
            "/* blok:\n"
            "   Tools::addonsRequest dibuang\n"
            "*/\n"))
        got = ids(cmt)
        ok &= check("komentar // tak lagi memblok (Tools::jsonEncode dalam komentar)",
                    "mth-tools-jsonencode" not in got)
        ok &= check("komentar # tak lagi memblok (Attribute:: dalam komentar)",
                    "cls-attribute" not in got)
        ok &= check("komentar blok /* */ tak lagi memblok",
                    "mth-tools-addonsrequest" not in got)

        # Kontrol positif — tanpa ini larangan di atas bisa dipenuhi scanner yang buta total.
        real = make_module(t7, "realmod", GOOD_MAIN + "<?php\nTools::jsonEncode($x);\n")
        ok &= check("kode sungguhan TETAP kena (gerbang tak jadi buta)",
                    "mth-tools-jsonencode" in ids(real))

        # `//` di dalam string bukan pembuka komentar — kalau salah dibaca, sisa file ikut
        # dikosongkan dan scanner diam-diam berhenti menilai.
        url = make_module(t7, "urlmod", GOOD_MAIN + (
            '<?php\n$u = "http://example.test/x"; Tools::jsonEncode($y);\n'))
        ok &= check("`//` di dalam string tak dibaca sbg komentar (pola SEBARIS sesudahnya)",
                    "mth-tools-jsonencode" in ids(url))

        # Isi string SENGAJA tak dikosongkan: nama hook hidup di dalam string.
        hook = make_module(t7, "hookmod", GOOD_MAIN + (
            "<?php\n$this->registerHook('actionAdminLoginControllerBefore');\n"))
        ok &= check("nama hook di dalam string TETAP terdeteksi (string tak dikosongkan)",
                    "hook-admin-login" in ids(hook))

        # Nomor baris & snippet harus tetap menunjuk kode asli, bukan spasi.
        lineno = make_module(t7, "linemod", GOOD_MAIN + (
            "<?php\n// baris komentar\n// baris komentar lagi\n"
            "Tools::jsonEncode($z); // ganti dengan json_encode\n"))
        r, _ = run_scan(lineno, "9.1")
        hit = [f for f in r["versions"]["9.1"]["findings"] if f["id"] == "mth-tools-jsonencode"]
        occ = (hit[0]["occurrences"][0] if hit else {})
        # Komentar EKOR hanya ada di teks asli — snippet dari teks yang dikosongkan kehilangannya.
        ok &= check("snippet dilaporkan dari teks ASLI (komentar ekor ikut terbawa)",
                    "ganti dengan json_encode" in occ.get("snippet", ""))
        # Diturunkan, bukan diketik: GOOD_MAIN + <?php + 2 baris komentar -> baris pola.
        expect_line = GOOD_MAIN.count(chr(10)) + 4
        ok &= check("nomor baris menunjuk baris yang benar (pengosongan menjaga panjang)",
                    occ.get("line") == expect_line)

        # Smarty: {* *} adalah komentar .tpl.
        tplmod = make_module(t7, "tplmod", GOOD_MAIN,
                             tpl="{* /themes/classic dibuang di PS9 *}\n<div>{$x|escape:'html'}</div>")
        ok &= check("komentar Smarty {* *} tak lagi memblok",
                    "smarty-hardcoded-theme" not in ids(tplmod))

        # {$smarty.block.parent|child} menyisipkan isi blok induk/anak, bukan data — tak perlu escape.
        blk = make_module(t7, "blkmod", GOOD_MAIN,
                          tpl="{block name='x'}{$smarty.block.parent}<p>{$smarty.block.child}</p>{/block}")
        ok &= check("{$smarty.block.parent|child} tak dilaporkan sebagai smarty-unescaped",
                    "smarty-unescaped" not in ids(blk))
        raw = make_module(t7, "rawmod", GOOD_MAIN, tpl="<p>{$smarty.block.parentx}</p><p>{$title}</p>")
        ok &= check("variabel biasa (dan nama mirip smarty.block) tetap dilaporkan",
                    "smarty-unescaped" in ids(raw))

    # Nama file lapis DITURUNKAN, tak diketik: segmen module yang salah ketik menulis bukti
    # ke himpunan bukti module lain, dan agregat mengkreditkan vonisnya ke sana.
    with tempfile.TemporaryDirectory() as td8:
        t8 = Path(td8)
        m = make_module(t8, "derivmod", GOOD_MAIN)
        rep = t8 / "rep"; rep.mkdir()

        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "9.1",
                            "--reports-dir", str(rep)], capture_output=True, text=True)
        ok &= check("--reports-dir -> nama kanonik diturunkan (<module>-static.json)",
                    r.returncode in (0, 1) and (rep / "derivmod-static.json").exists())

        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "8.1",
                            "--reports-dir", str(rep), "--per-version"],
                           capture_output=True, text=True)
        ok &= check("--per-version -> nama per-versi diturunkan (<module>-static-<versi>.json)",
                    r.returncode in (0, 1) and (rep / "derivmod-static-8.1.json").exists())

        canon = rep / "derivmod-static.json"
        canon.unlink()
        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "8.1,9.1",
                            "--reports-dir", str(rep), "--per-version"],
                           capture_output=True, text=True)
        pv = {v: json.loads((rep / f"derivmod-static-{v}.json").read_text()) for v in ("8.1", "9.1")}
        ok &= check("--per-version dgn >1 versi -> satu file per versi, tiap file persis versinya",
                    r.returncode in (0, 1)
                    and all(set(p["versions"]) == {v} for v, p in pv.items())
                    and all(p["versions"][v]["evidence"]["source_fingerprint"] for v, p in pv.items()))
        ok &= check("--per-version cakupan sempit (tanpa 1.7.8) -> kanonik TAK ditulis",
                    not canon.exists() and "kanonik tak ditulis" in r.stderr)
        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "1.7.8,8.1,9.1",
                            "--reports-dir", str(rep), "--per-version", "--session",
                            "abcdefghij012345"], capture_output=True, text=True)
        whole = json.loads(canon.read_text()) if canon.exists() else {}
        one = json.loads((rep / "derivmod-static-1.7.8.json").read_text())
        ok &= check("--per-version semua target -> kanonik ikut ditulis dalam pass yang sama",
                    set(whole.get("versions", {})) == {"1.7.8", "8.1", "9.1"}
                    and whole["versions"]["9.1"]["evidence"]["session"] == "abcdefghij012345"
                    and one["versions"]["1.7.8"] == whole["versions"]["1.7.8"]
                    and one["pass"] == whole["versions"]["1.7.8"]["pass"])
        cfg = t8 / "cfg.json"
        cfg.write_text(json.dumps({"psm_target_versions": "8.1,9.1"}), encoding="utf-8")
        canon.unlink()
        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "8.1,9.1",
                            "--reports-dir", str(rep), "--per-version", "--config", str(cfg)],
                           capture_output=True, text=True)
        ok &= check("--per-version: target dari --config (8.1,9.1) tercakup -> kanonik ditulis",
                    r.returncode in (0, 1) and canon.exists()
                    and set(json.loads(canon.read_text())["versions"]) == {"8.1", "9.1"})

        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "9.1",
                            "--per-version"], capture_output=True, text=True)
        ok &= check("--per-version tanpa --reports-dir -> exit 2 (nama tak punya asal)",
                    r.returncode == 2)

        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "9.1",
                            "--reports-dir", str(rep), "-o", str(t8 / "x.json")],
                           capture_output=True, text=True)
        ok &= check("--reports-dir + -o -> exit 2 (dua pemilik nama = drift diam-diam)",
                    r.returncode == 2 and not (t8 / "x.json").exists())

        r = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "9.1",
                            "--reports-dir", "{project-root}/rep"], capture_output=True, text=True)
        ok &= check("token {project-root} di --reports-dir ditolak seperti path lain",
                    r.returncode == 2 and "belum diresolve" in r.stderr)

        # --config: SKILL.md menyuruh meneruskannya ke Lapis 1 juga. Ditemukan saat run nyata
        # pertama atas modules/bankwire — prosa menjanjikan flag yang skripnya belum punya.
        cfgp = t8 / "resolved.json"
        cfgp.write_text(json.dumps({"psm_target_versions": "8.1"}), encoding="utf-8")
        r, _ = None, None
        rp = subprocess.run(["uv", "run", str(SCAN), str(m), "--reports-dir", str(rep),
                             "--config", str(cfgp)], capture_output=True, text=True)
        got = json.loads((rep / "derivmod-static.json").read_text())
        ok &= check("--config mengisi --versions dari psm_target_versions",
                    rp.returncode in (0, 1) and list(got["versions"]) == ["8.1"])
        rp2 = subprocess.run(["uv", "run", str(SCAN), str(m), "--reports-dir", str(rep),
                              "--config", str(cfgp), "--versions", "9.1"],
                             capture_output=True, text=True)
        ok &= check("--versions di luar --config -> exit 2 (versi target hanya dari config)",
                    rp2.returncode == 2 and "9.1 di luar versi target" in rp2.stderr
                    and list(json.loads((rep / "derivmod-static.json").read_text())["versions"]) == ["8.1"])
        cfgp.write_text(json.dumps({"psm_target_versions": "8.1,9.1"}), encoding="utf-8")
        rp2 = subprocess.run(["uv", "run", str(SCAN), str(m), "--reports-dir", str(rep),
                              "--config", str(cfgp), "--versions", "9.1"],
                             capture_output=True, text=True)
        got2 = json.loads((rep / "derivmod-static.json").read_text())
        ok &= check("--versions eksplisit menyempitkan --config",
                    rp2.returncode in (0, 1) and list(got2["versions"]) == ["9.1"])
        ev = got2["versions"]["9.1"].get("evidence") or {}
        ok &= check("cap evidence: fingerprint isi (64 hex), session null tanpa --session",
                    len(ev.get("source_fingerprint") or "") == 64 and ev.get("session") is None)
        sess = "abcdefghij012345"
        rp3 = subprocess.run(["uv", "run", str(SCAN), str(m), "--reports-dir", str(rep),
                              "--versions", "9.1", "--session", sess],
                             capture_output=True, text=True)
        got3 = json.loads((rep / "derivmod-static.json").read_text())
        ok &= check("--session -> evidence.session = token, fingerprint sama",
                    rp3.returncode in (0, 1)
                    and got3["versions"]["9.1"]["evidence"] == {
                        "source_fingerprint": ev.get("source_fingerprint"), "session": sess})
        (m / "README.md").write_text("# doc", encoding="utf-8")
        rp4 = subprocess.run(["uv", "run", str(SCAN), str(m), "--reports-dir", str(rep),
                              "--versions", "9.1"], capture_output=True, text=True)
        got4 = json.loads((rep / "derivmod-static.json").read_text())
        ok &= check("README baru tak mengubah fingerprint cap",
                    got4["versions"]["9.1"]["evidence"]["source_fingerprint"]
                    == ev.get("source_fingerprint"))
        rp5 = subprocess.run(["uv", "run", str(SCAN), str(m), "--versions", "9.1",
                              "--session", "BAD"], capture_output=True, text=True)
        ok &= check("--session salah bentuk -> exit 2", rp5.returncode == 2)

    # Artefak kerja BUKAN sasaran Lapis 1. `eval(` di fixture Layer 5 dan kalimat dokumen
    # rencana pernah memvonis module bersih jadi tidak-siap-rilis; saringannya
    # (is_artifact) hilang sekali dalam tulis-ulang scanner tanpa ketahuan — tak ada yang
    # mengujinya.
    with tempfile.TemporaryDirectory() as td9:
        t9 = Path(td9)
        amod = make_module(t9, "artifactmod", GOOD_MAIN)
        (amod / "tests").mkdir()
        (amod / "tests" / "index.php").write_text("<?php", encoding="utf-8")
        (amod / "tests" / "scenarios").mkdir()
        (amod / "tests" / "scenarios" / "index.php").write_text("<?php", encoding="utf-8")
        (amod / "tests" / "scenarios" / "stub.json").write_text(
            json.dumps({"sh": "php -r 'eval(\"class PSM_Stub {}\");'"}), encoding="utf-8")
        # Aturan TANPA `files` (cabang fallback) — hanya itu yang bisa tersesat ke berkas .json.
        (amod / ".psm-develop-plan.json").write_text(
            json.dumps({"note": "hook displaySearch tak dirender Hummingbird di 9.1"}),
            encoding="utf-8")

        def ids9(mod_dir, ver="9.1"):
            r, _ = run_scan(mod_dir, ver)
            return [f["id"] for f in r["versions"][ver]["findings"]]

        ok &= check("fixture tests/ dan dokumen .psm-* tak dinilai Lapis 1",
                    "fn-eval" not in ids9(amod) and "hook-displaysearch" not in ids9(amod))
        # Kontrol positif: kalimat yang sama di berkas .json BIASA tetap dinilai — tanpa ini
        # larangan di atas terpenuhi juga oleh aturan yang tak pernah membaca .json.
        (amod / "notes.json").write_text(
            json.dumps({"note": "hook displaySearch tak dirender Hummingbird di 9.1"}),
            encoding="utf-8")
        ok &= check("kalimat yang sama di .json biasa tetap dinilai (aturan memang membaca .json)",
                    "hook-displaysearch" in ids9(amod))
        (amod / "artifactmod.php").write_text(
            GOOD_MAIN + "<?php\neval($src);\n", encoding="utf-8")
        hits = [f for f in run_scan(amod, "9.1")[0]["versions"]["9.1"]["findings"]
                if f["id"] == "fn-eval"]
        ok &= check("eval() di SOURCE module tetap memblok (saringan tak melebar)",
                    bool(hits) and hits[0]["occurrences"][0]["file"].endswith("artifactmod.php"))

    # --- core_api_traps: jebakan core yang sama di 1.7/8/9 (core-api-traps.md #1, #3) ---
    with tempfile.TemporaryDirectory() as td10:
        t10 = Path(td10)
        trap_src = GOOD_MAIN + '''<?php
class TrapSvc {
    public function a() { return Configuration::getGlobal('X'); }
    public function b() { return \\Configuration::getGlobal('X'); }
    public function c() { return Db::getInstance()->getRow('SELECT id FROM t ORDER BY id LIMIT 1'); }
    public function d() { return Db::getInstance()->getValue("SELECT id FROM t LIMIT " . (int) $n); }
    public function e() { return $db->getRow((new DbQuery())->select('id')->from('t')->limit(1)); }
}
'''
        clean_src = GOOD_MAIN + '''<?php
class CleanSvc {
    public function a() { return Configuration::getGlobalValue('X'); }
    public function b() { return Db::getInstance()->getRow('SELECT id FROM t WHERE id = 1'); }
    public function c() { return Db::getInstance()->executeS('SELECT id FROM t LIMIT 1', true, false); }
    public function d() { return $request->getValue('limit'); }
    public function e() { return Db::getInstance()->getValue('SELECT COUNT(*) FROM (SELECT id FROM t LIMIT 5) x'); }
    // Configuration::getGlobal('X') di komentar tak dinilai
}
'''

        def trap_hits(src, name, ver):
            m = make_module(t10, name, src)
            r, _ = run_scan(m, ver)
            out = {}
            for f in r["versions"][ver]["findings"]:
                if f["id"] in ("api-configuration-getglobal", "db-getrow-with-limit"):
                    out[f["id"]] = (f["severity"], sorted(o["line"] for o in f["occurrences"]))
            return out

        hits = {v: trap_hits(trap_src, f"trapmod{i}", v)
                for i, v in enumerate(("1.7.8", "8.1", "9.1"))}
        g = hits["9.1"].get("api-configuration-getglobal")
        ok &= check("api-configuration-getglobal: Configuration::getGlobal( & \\\\Configuration:: -> error, 2 baris",
                    g is not None and g[0] == "error" and len(g[1]) == 2)
        l = hits["9.1"].get("db-getrow-with-limit")
        ok &= check("db-getrow-with-limit: LIMIT literal, LIMIT ber-concat, DbQuery->limit() -> error, 3 baris",
                    l is not None and l[0] == "error" and len(l[1]) == 3)
        ok &= check("kedua aturan menyala di 1.7.8, 8.1 DAN 9.1 (jebakan lintas-versi)",
                    all(set(h) == {"api-configuration-getglobal", "db-getrow-with-limit"}
                        and h == hits["9.1"] for h in hits.values()))
        ok &= check("bersih: getGlobalValue, getRow tanpa LIMIT, executeS+LIMIT, $request->getValue('limit'), "
                    "LIMIT di subquery, komentar -> tak ada temuan",
                    trap_hits(clean_src, "cleanmod", "9.1") == {})

    # Kasus positif & negatif per aturan (batas versi dicek terhadap source core 1.7.8.11,
    # 8.1.6, 9.1.4). Satu baris per aturan di sini; function pytest-nya di bawah.
    with tempfile.TemporaryDirectory() as td11:
        for label, good, detail in rule_case_results(Path(td11)):
            ok &= check(label + ("" if good else f" ({detail[:160]})"), good)

    # `.zipignore`: path yang tak dikirim ke merchant tak boleh memvonis. Ketiganya
    # adalah function `def test_*` yang juga digerbang pytest (di bawah) — dijalankan
    # dari sini supaya `python3 test-ps-static-scan.py` tak kalah cakupan dari
    # `pytest <file>`, dan sebaliknya.
    with tempfile.TemporaryDirectory() as td9:
        for fn in (test_zipignore_folder_pattern_filters_its_subtree,
                   test_zipignore_scans_all_without_zipignore,
                   test_zipignore_filters_index_php_check_in_dev_dirs,
                   test_legacy_bo_controller_methods_not_called_on_9,
                   test_guarded_occurrences_become_warnings,
                   test_guard_only_file_passes_and_trap_rules_ignore_symbol_guards,
                   test_admin_controller_l_is_fatal_on_9,
                   test_guard_helpers,
                   test_ruleset_text_contract,
                   test_scan_cache_blanks_each_file_once,
                   test_blank_comments_quote_edges):
            probe = Path(td9) / fn.__name__
            probe.mkdir()
            try:
                fn(tmp_path=probe)
                ok &= check(f"pytest-fn: {fn.__name__}", True)
            except AssertionError as e:
                ok &= check(f"pytest-fn: {fn.__name__} ({str(e)[:90]})", False)

    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


# --- `.zipignore`: apa yang tak dikirim ke merchant tak ikut memvonis ------------
# Function `def test_*` supaya digerbang pytest, dan dipanggil main() di atas supaya
# runner skrip langsung tak kalah cakupan.
AUTOLOAD_SRC = "<?php\nclass %s { public function a() { return new PrestaShopAutoload(); } }\n"


def _occ_files(report, rid, ver="9.1"):
    """Himpunan file yang dilaporkan aturan `rid` pada versi `ver`."""
    return sorted({o["file"] for f in report["versions"][ver]["findings"]
                   if f["id"] == rid for o in f["occurrences"]})


def _dev_probe(tmp, name):
    """Module dengan symbol terhapus-P9 yang SAMA di tools/ dan di src/ — bedanya
    hanya mana yang dikirim ke merchant. `tools/` (bukan `tests/`): `tests/` sudah
    disaring is_artifact untuk semua module, jadi hanya folder dev yang dinyatakan module
    sendiri lewat `.zipignore` yang membuktikan filter ini bekerja."""
    d = make_module(tmp, name, GOOD_MAIN)
    (d / "tools" / "phpstan" / "stubs").mkdir(parents=True)
    (d / "tools" / "phpstan" / "stubs" / "x.php").write_text(AUTOLOAD_SRC % "XStub", encoding="utf-8")
    (d / "src" / "Service").mkdir(parents=True)
    (d / "src" / "Service" / "Y.php").write_text(AUTOLOAD_SRC % "YService", encoding="utf-8")
    return d


def test_zipignore_folder_pattern_filters_its_subtree(tmp_path):
    """`tools/` di .zipignore: symbol di bawah tools/ bisu, symbol SAMA di src/ tetap kena."""
    d = _dev_probe(tmp_path, "zipmod")
    (d / ".zipignore").write_text("# tak dijual\ntools/\n", encoding="utf-8")
    res, _ = run_scan(d, "9.1")
    assert _occ_files(res, "cls-prestashopautoload") == ["src/Service/Y.php"], _occ_files(res, "cls-prestashopautoload")
    assert res["ruleset"]["dev_paths_filtered"] == ["tools/"], res["ruleset"]


def test_zipignore_scans_all_without_zipignore(tmp_path):
    """Module tanpa .zipignore: tak ada yang disaring, provenance mencatat daftar kosong."""
    d = _dev_probe(tmp_path, "nozipmod")
    res, _ = run_scan(d, "9.1")
    assert _occ_files(res, "cls-prestashopautoload") == ["src/Service/Y.php",
                                                         "tools/phpstan/stubs/x.php"], _occ_files(res, "cls-prestashopautoload")
    assert res["ruleset"]["dev_paths_filtered"] == [], res["ruleset"]


def test_zipignore_filters_index_php_check_in_dev_dirs(tmp_path):
    """index.php tak lagi dituntut di folder yang disaring; src/ tetap dituntut."""
    d = make_module(tmp_path, "noidxdev", GOOD_MAIN)
    (d / "tests" / "phpstan").mkdir(parents=True)
    (d / "tests" / "phpstan" / "stub.php").write_text("<?php\n", encoding="utf-8")
    (d / "src" / "Service").mkdir(parents=True)
    (d / "src" / "Service" / "S.php").write_text("<?php\n", encoding="utf-8")
    before = _occ_files(run_scan(d, "9.1")[0], "struct-index-php")
    assert "tests" in before and "tests/phpstan" in before, before
    assert "src" in before and "src/Service" in before, before
    (d / ".zipignore").write_text("tests/\n", encoding="utf-8")
    after = _occ_files(run_scan(d, "9.1")[0], "struct-index-php")
    assert not [x for x in after if x == "tests" or x.startswith("tests/")], after
    assert "src" in after and "src/Service" in after, after


BO_SRC = "<?php\nclass %s extends %s {\n%s}\n"



# --- Penjaga versi/fitur: kemunculan yang terbukti tak jalan di versi target ------------------
# Tiap baris: (kode, harapan di 9.1) — "error", "guarded", atau None (tak dilaporkan aturan ini).
GUARD_LINES = [
    ("class GuardCases {", None),
    ("  public function ok($c) {", None),
    ("    if (method_exists($c, 'addJquery')) {", None),
    ("      $c->addJquery();", "guarded"),
    ("    }", None),
    ("    if (method_exists('Tools', 'displayPrice'))", None),
    ("      echo Tools::displayPrice(1);", "guarded"),
    ("    echo method_exists('Tools', 'displayPrice') ? Tools::displayPrice(2) : 'x';", "guarded"),
    ("    $ok = method_exists('Tools', 'displayPrice') && Tools::displayPrice(3);", "guarded"),
    ("    if (!method_exists('Tools', 'displayPrice')) {", None),
    ("      echo 'new';", None),
    ("    } else {", None),
    ("      echo Tools::displayPrice(4);", "guarded"),
    ("    }", None),
    ("    if (version_compare(_PS_VERSION_, '9.0.0', '<')) { echo Tools::displayPrice(5); }", "guarded"),
    ("    if (version_compare(_PS_VERSION_, '9.0.0') < 0) { echo Tools::displayPrice(6); }", "guarded"),
    ("    if (version_compare('9.0.0', _PS_VERSION_, '>')) { echo Tools::displayPrice(7); }", "guarded"),
    ("    if (version_compare(_PS_VERSION_, '9.0.0', '>=')) {", None),
    ("      echo 'new';", None),
    ("    } elseif (true) {", None),
    ("      echo Tools::displayPrice(8);", "guarded"),
    ("    }", None),
    ("    if (!version_compare(_PS_VERSION_, '9.0.0', '>=')) { echo Tools::displayPrice(20); }", "guarded"),
    ("    echo !method_exists('Tools', 'displayPrice') ? 'new' : Tools::displayPrice(24);", "guarded"),
    ("  }", None),
    ("  public function bad() {", None),
    ("    if (version_compare(_PS_VERSION_, '9.0.0', '>=')) { echo Tools::displayPrice(9); }", "error"),
    ("    if (!method_exists('Tools', 'displayPrice')) { echo Tools::displayPrice(10); }", "error"),
    ("    if (method_exists('Tools', 'displayPrice') || true) { echo Tools::displayPrice(11); }", "error"),
    ("    if (method_exists('Tools', 'encrypt')) { echo Tools::displayPrice(12); }", "error"),
    ("    if (method_exists('Tools', 'displayPrice') === false) { echo Tools::displayPrice(13); }", "error"),
    ("    if (!(version_compare(_PS_VERSION_, '9.0.0', '<'))) { echo Tools::displayPrice(14); }", "error"),
    ("    if (version_compare(_PS_VERSION_, '9.1.3', '<')) { echo Tools::displayPrice(15); }", "error"),
    ("    echo method_exists('Tools', 'getContextLocale') ? 'y' : Tools::displayPrice(16);", "error"),
    ("    if (method_exists('Tools', 'displayPrice')) { $a = 1; }", None),
    ("    echo Tools::displayPrice(17);", "error"),
    ("    $s = \"if (method_exists('Tools', 'displayPrice')) {\";", None),
    ("    echo Tools::displayPrice(18);", "error"),
    ("    if (version_compare(_PS_VERSION_, '9.0.0', '<')) { return; }", None),
    ("    echo Tools::displayPrice(19);", "error"),
    ("    $x = [method_exists('Tools', 'displayPrice'), Tools::displayPrice(21)];", "error"),
    ("    echo method_exists('Tools', 'displayPrice') ? 'y' : Tools::displayPrice(22);", "error"),
    ("    if (!Tools::displayPrice(23) && method_exists('Tools', 'displayPrice')) { $a = 2; }", "error"),
    ("  }", None),
    ("}", None),
]


def _by_kind(report, rid, ver, file):
    """({baris error}, {baris dijaga}) satu aturan di satu versi & file."""
    plain, guarded = set(), set()
    for f in report["versions"][ver]["findings"]:
        if f["id"] != rid:
            continue
        for o in f["occurrences"]:
            if o["file"] == file:
                (guarded if f.get("guarded") else plain).add(o["line"])
    return plain, guarded


def test_guarded_occurrences_become_warnings(tmp_path):
    """Panggilan di balik cek versi/fitur yang BENAR arahnya turun ke warning; yang meragukan tetap error.

    Kasus nyata: `if (method_exists($c, 'addJquery')) { $c->addJquery(); }` dilaporkan error untuk
    target 9 dan menjatuhkan `ready`, padahal baris itu tak dieksekusi di 9.
    """
    d = make_module(tmp_path, "guardmod", GOOD_MAIN)
    rel = "src/GuardCases.php"
    (d / "src").mkdir()
    (d / "src" / "index.php").write_text("<?php")
    (d / rel).write_text("<?php\n" + "\n".join(code for code, _ in GUARD_LINES) + "\n", encoding="utf-8")
    report, rc = run_scan(d, CASE_VERSIONS)
    want_err = {i for i, (_, w) in enumerate(GUARD_LINES, 2) if w == "error"}
    want_grd = {i for i, (_, w) in enumerate(GUARD_LINES, 2) if w == "guarded"}
    got_err, got_grd = set(), set()
    for rid in ("mth-tools-displayprice", "mth-controller-addjquery"):
        e, g = _by_kind(report, rid, "9.1", rel)
        got_err |= e
        got_grd |= g
    assert got_err == want_err, f"error: lebih {sorted(got_err - want_err)}, kurang {sorted(want_err - got_err)}"
    assert got_grd == want_grd, f"dijaga: lebih {sorted(got_grd - want_grd)}, kurang {sorted(want_grd - got_grd)}"
    v = report["versions"]["9.1"]
    guarded_entries = [f for f in v["findings"] if f.get("guarded")]
    assert guarded_entries and all(f["severity"] == "warning" and f["rule_severity"] == "error"
                                   and all("guard" in o for o in f["occurrences"]) for f in guarded_entries)
    assert v["errors"] == sum(1 for f in v["findings"] if f["severity"] == "error") and rc == 1
    for ver in ("1.7.8", "8.1"):
        assert _by_kind(report, "mth-tools-displayprice", ver, rel) == (set(), set()), ver


def test_guard_only_file_passes_and_trap_rules_ignore_symbol_guards(tmp_path):
    """Module yang semua panggilan lamanya dijaga lolos (0 error); jebakan lintas versi tetap error.

    `Db::getRow()` ada di semua versi, jadi `method_exists('Db', 'getRow')` tak membuktikan apa pun
    untuk `db-getrow-with-limit`; penjaga VERSI tetap berlaku di sana (kode memang tak jalan).
    Aturan yang menilai versi LAMA (`api-theme-getdefaulttheme`: 1.7/8) dijaga ke arah sebaliknya.
    """
    d = make_module(tmp_path, "guardok", GOOD_MAIN)
    (d / "src").mkdir()
    (d / "src" / "index.php").write_text("<?php")
    (d / "src" / "Ok.php").write_text("\n".join([
        "<?php",
        "class Ok {",
        "  public function a($c) {",
        "    if (method_exists($c, 'addJquery')) { $c->addJquery(); }",
        "    if (version_compare(_PS_VERSION_, '9.1.0', '>=')) {",
        "      return \\PrestaShop\\PrestaShop\\Core\\Addon\\Theme\\Theme::getDefaultTheme();",
        "    }",
        "    $hooks = ['displayHeader'];",
        "    if (version_compare(_PS_VERSION_, '9.0.0', '<')) {",
        "      $hooks[] = 'actionAdminLoginControllerLoginAfter';",
        "    }",
        "    return $hooks;",
        "  }",
        "  public function hookActionAdminLoginControllerLoginAfter($params) {}",
        "}", ""]), encoding="utf-8")
    report, rc = run_scan(d, CASE_VERSIONS)
    assert rc == 0 and all(v["errors"] == 0 for v in report["versions"].values()), \
        {k: [(f["id"], f["severity"]) for f in v["findings"]] for k, v in report["versions"].items()}
    assert _by_kind(report, "hook-admin-login", "9.1", "src/Ok.php") == (set(), {10, 14})
    assert _by_kind(report, "api-theme-getdefaulttheme", "1.7.8", "src/Ok.php") == (set(), {6})
    assert _by_kind(report, "api-theme-getdefaulttheme", "9.1", "src/Ok.php") == (set(), set())

    # Hook yang registrasinya TAK semuanya dijaga: definisi method tetap error.
    (d / "src" / "Ok.php").write_text("\n".join([
        "<?php",
        "class Ok {",
        "  public function a() {",
        "    return ['actionAdminLoginControllerLoginAfter'];",
        "  }",
        "  public function hookActionAdminLoginControllerLoginAfter($params) {}",
        "}", ""]), encoding="utf-8")
    report, rc = run_scan(d, CASE_VERSIONS)
    assert rc == 1 and _by_kind(report, "hook-admin-login", "9.1", "src/Ok.php") == ({4, 6}, set())

    # Satu registrasi dijaga, satu tidak: definisi method tetap error (semua harus dijaga).
    (d / "src" / "Ok.php").write_text("\n".join([
        "<?php",
        "class Ok {",
        "  public function a() {",
        "    $h = ['actionAdminLoginControllerLoginAfter'];",
        "    if (version_compare(_PS_VERSION_, '9.0.0', '<')) { $h[] = 'actionAdminLoginControllerLoginAfter'; }",
        "    return $h;",
        "  }",
        "  public function hookActionAdminLoginControllerLoginAfter($params) {}",
        "}", ""]), encoding="utf-8")
    report, rc = run_scan(d, CASE_VERSIONS)
    assert rc == 1 and _by_kind(report, "hook-admin-login", "9.1", "src/Ok.php") == ({4, 8}, {5})

    (d / "src" / "Ok.php").write_text("\n".join([
        "<?php",
        "class Ok {",
        "  public function a() {",
        "    if (method_exists('Db', 'getRow')) {",
        "      return Db::getInstance()->getRow('SELECT 1 AS a LIMIT 1');",
        "    }",
        "    if (version_compare(_PS_VERSION_, '8.0.0', '<')) {",
        "      return Db::getInstance()->getRow('SELECT 1 AS a LIMIT 1');",
        "    }",
        "  }",
        "}", ""]), encoding="utf-8")
    report, rc = run_scan(d, CASE_VERSIONS)
    assert rc == 1
    assert _by_kind(report, "db-getrow-with-limit", "9.1", "src/Ok.php") == ({5}, {8})
    assert _by_kind(report, "db-getrow-with-limit", "1.7.8", "src/Ok.php") == ({5, 8}, set())

    # `symbol_guard: false` (atau kind smarty) mematikan penjaga simbol satu aturan; selain itu ia berlaku.
    (d / "src" / "Ok.php").write_text("\n".join([
        "<?php",
        "class Ok {",
        "  public function a() {",
        "    if (method_exists('Foo', 'gone')) { return Foo::gone(); }",
        "    if (method_exists('Foo', 'trap')) { return Foo::trap(); }",
        "    if (method_exists('Foo', 'tplish')) { return Foo::tplish(); }",
        "    if (method_exists('\\\\PrestaShop\\\\PrestaShop\\\\Core\\\\Addon\\\\Theme\\\\Theme', 'getDefaultTheme')) {",
        "      return \\PrestaShop\\PrestaShop\\Core\\Addon\\Theme\\Theme::getDefaultTheme();",
        "    }",
        "  }",
        "}", ""]), encoding="utf-8")
    extra = tmp_path / "extra.json"
    extra.write_text(json.dumps({"removed_classes_methods": [
        {"id": "x-gone", "severity": "error", "affects": ["9"], "kind": "method",
         "pattern": "\\bFoo::gone\\s*\\(", "message": "m", "fix": "f"},
        {"id": "x-trap", "severity": "error", "affects": ["9"], "kind": "method", "symbol_guard": False,
         "pattern": "\\bFoo::trap\\s*\\(", "message": "m", "fix": "f"}],
        "smarty": [
        {"id": "x-kind", "severity": "error", "affects": ["9"], "kind": "smarty", "files": ["*.php"],
         "pattern": "\\bFoo::tplish\\s*\\(", "message": "m", "fix": "f"}]}), encoding="utf-8")
    report, rc = run_scan(d, CASE_VERSIONS, ["--extra-rules", str(extra)])
    assert _by_kind(report, "x-gone", "9.1", "src/Ok.php") == (set(), {4})
    assert _by_kind(report, "x-trap", "9.1", "src/Ok.php") == ({5}, set())
    assert _by_kind(report, "x-kind", "9.1", "src/Ok.php") == ({6}, set())   # kind smarty: tanpa penjaga simbol
    assert _by_kind(report, "api-theme-getdefaulttheme", "8.1", "src/Ok.php") == (set(), {8})
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"removed_classes_methods": [
        {"id": "x-bad", "severity": "error", "affects": ["9"], "kind": "method", "symbol_guard": "no",
         "pattern": "x", "message": "m"}]}), encoding="utf-8")
    p = subprocess.run(["uv", "run", str(SCAN), str(d), "--versions", "9.1", "--extra-rules", str(bad)],
                       capture_output=True, text=True)
    assert p.returncode == 2 and "symbol_guard" in p.stderr


def test_admin_controller_l_is_fatal_on_9(tmp_path):
    """mth-admincontroller-l: `$this->l()` di controller admin yang tak punya `l()` sendiri.

    Source: `AdminController::l()` ada di 1.7.8.11 & 8.1.6, tak ada di 9.1.4;
    `ModuleAdminController::l()` hanya di 8.1.6; `ModuleFrontController::l()` ada di ketiganya.
    """
    d = make_module(tmp_path, "lmod", GOOD_MAIN)
    admin = d / "controllers" / "admin"
    front = d / "controllers" / "front"
    for folder in (d / "controllers", admin, front):
        folder.mkdir()
        (folder / "index.php").write_text("<?php")
    body = "{\n  public function initContent() { $this->content = $this->l('Hello'); }\n%s}\n"
    own = "  protected function l($string, $class = null) { return $this->module->l($string, get_class($this)); }\n"
    (admin / "AdminLmodPlainController.php").write_text(
        "<?php\nclass AdminLmodPlainController extends ModuleAdminController\n" + body % "")
    (admin / "AdminLmodOwnController.php").write_text(
        "<?php\nclass AdminLmodOwnController extends ModuleAdminController\n" + body % own)
    (admin / "AdminLmodChildController.php").write_text(
        "<?php\nclass AdminLmodChildController extends LmodBaseAdmin\n" + body % "")
    (front / "show.php").write_text(
        "<?php\nclass LmodShowModuleFrontController extends ModuleFrontController\n" + body % "")
    report, rc = run_scan(d, CASE_VERSIONS)
    assert _occ_files(report, "mth-admincontroller-l", "9.1") == ["controllers/admin/AdminLmodPlainController.php"]
    assert rc == 1 and report["versions"]["9.1"]["errors"] == 1
    for ver in ("1.7.8", "8.1"):
        assert _occ_files(report, "mth-admincontroller-l", ver) == [], ver


def test_guard_helpers(tmp_path):
    """Batas versi target, arah `version_compare`, dan pengosongan string (panjang tetap)."""
    m = _scan_mod
    assert m.target_bounds("9.1") == ((9, 1, 0, 0), (9, 1, 99999, 99999))
    assert m.target_bounds("1.7.8") == ((1, 7, 8, 0), (1, 7, 8, 99999))

    def truth(expr, target):
        return m._version_truth(m._VERSION_GUARD.search(expr), m.target_bounds(target))
    assert truth("version_compare(_PS_VERSION_, '9.0.0', '<')", "9.1") is False
    assert truth("version_compare(_PS_VERSION_, '9.0.0', '<')", "8.1") is True
    assert truth("version_compare(_PS_VERSION_, '8.0.0', 'ge')", "1.7.8") is False
    assert truth("version_compare('9.0.0', _PS_VERSION_, '<=')", "9.1") is True
    assert truth("version_compare(_PS_VERSION_, '9.0.0') >= 0", "9.1") is True
    assert truth("version_compare(_PS_VERSION_, '9.1.3', '<')", "9.1") is None      # patch tak diketahui
    assert truth("version_compare(_PS_VERSION_, '9.1.3', '<')", "8.1") is True
    assert truth("version_compare('1.0', '2.0', '<')", "9.1") is None               # bukan soal versi PS
    src = "$a = 'x { y'; $b = \"} ; \\\" {\"; if (1) { }"
    blank = m.blank_strings(src)
    assert len(blank) == len(src) and blank.count("{") == 1 and blank.count("}") == 1
    assert m.blank_strings("no strings {}") == "no strings {}"


def _methods(*names):
    return "".join(f"    public function {n}() {{}}\n" for n in names)


def test_legacy_bo_controller_methods_not_called_on_9(tmp_path):
    """mth-legacy-controller-override: method controller BACK-OFFICE yang tak dipanggil di 9.

    Source 9.1.4: tiap controller BO legacy — core maupun ModuleAdminController module —
    dijalankan `PrestaShopBundle\\Controller\\Admin\\LegacyController` (init -> setMedia ->
    postProcess -> initContent -> fetch template / displayAjax*). run(), checkAccess(),
    initHeader(), initFooter(), display() tak pernah dipanggil; initContent() DIPANGGIL.
    Controller front office tetap lewat Controller::run() (classes/Dispatcher.php), jadi
    override front dan controller front module tak boleh ditandai.
    """
    d = make_module(tmp_path, "bomod", GOOD_MAIN)
    admin = d / "controllers" / "admin"
    front = d / "controllers" / "front"
    ovr_admin = d / "override" / "controllers" / "admin"
    ovr_front = d / "override" / "controllers" / "front"
    for p in (admin, front, ovr_admin, ovr_front):
        p.mkdir(parents=True)
    # baris 3..5: initContent (dipanggil), display & initHeader (tak dipanggil di 9)
    (admin / "AdminBomodController.php").write_text(
        BO_SRC % ("AdminBomodController", "ModuleAdminController",
                  _methods("initContent", "display", "initHeader")), encoding="utf-8")
    (admin / "AdminBomodCleanController.php").write_text(
        BO_SRC % ("AdminBomodCleanController", "ModuleAdminController",
                  _methods("init", "setMedia", "postProcess", "initContent", "renderList",
                           "displayAjaxRefresh", "ajaxProcessSave", "initToolbar")),
        encoding="utf-8")
    (front / "display.php").write_text(
        BO_SRC % ("BomodDisplayModuleFrontController", "ModuleFrontController",
                  _methods("initContent", "initHeader", "display")), encoding="utf-8")
    (ovr_admin / "AdminOrdersController.php").write_text(
        BO_SRC % ("AdminOrdersController", "AdminOrdersControllerCore",
                  _methods("initFooter", "checkAccess", "run", "postProcess")), encoding="utf-8")
    (ovr_front / "CartController.php").write_text(
        BO_SRC % ("CartController", "CartControllerCore",
                  _methods("initContent", "initHeader", "initFooter")), encoding="utf-8")
    res, _ = run_scan(d, "8.1,9.1")
    got = {}
    for f in res["versions"]["9.1"]["findings"]:
        if f["id"] == "mth-legacy-controller-override":
            assert f["severity"] == "warning", f["severity"]
            for o in f["occurrences"]:
                got.setdefault(o["file"], []).append(o["line"])
    assert got == {"controllers/admin/AdminBomodController.php": [4, 5],
                   "override/controllers/admin/AdminOrdersController.php": [3, 4, 5]}, got
    assert _occ_files(res, "mth-legacy-controller-override", "8.1") == [], "affects hanya 9"


# --- Kasus per-aturan --------------------------------------------------------------
# Tiap entri: (id aturan, versi target yang HARUS menyala, path relatif | None,
#              baris POSITIF (harus dilaporkan), baris NEGATIF (kode sah, tak boleh dilaporkan)).
# Versi yang tak disebut tak boleh menyala: itulah batas `affects`-nya. Tiap batas, nama dan
# pengganti di bawah dicek di source core 1.7.8.11 / 8.1.6 / 9.1.4, bukan di dokumen.
V9 = ("9.1",)
V89 = ("8.1", "9.1")
V178 = ("1.7.8", "8.1")
VALL = ("1.7.8", "8.1", "9.1")
CASE_VERSIONS = "1.7.8,8.1,9.1"
PASSWD_FN = ("$fn = method_exists('Validate', 'isAcceptablePasswordLength') "
             "? 'isAcceptablePasswordLength' : '%s';")
RULE_CASES = [
    # R1 — hanya actionAdminProductsController* yang mati di 9; hook generik masih dipicu
    # AdminController::postProcess() 9.1 (classes/controller/AdminController.php:973-1010).
    ("hook-admin-product-legacy", V9, None,
     ["$this->registerHook('actionAdminProductsControllerSaveAfter');",
      "public function hookActionAdminProductsControllerActivateBefore($p) {}"],
     ["$this->registerHook('actionAdminDeleteBefore');",
      "$this->registerHook('actionAdminActivateAfter');",
      "public function hookActionAdminSortBefore($p) {}",
      "public function hookActionAdminDeactivateAfter($p) {}",
      "$this->registerHook('actionAdminOrdersControllerSaveAfter');"]),
    # R2 — tujuh nama yang ada di 1.7.8/8.1; SetMedia & displayAdminLogin tetap ada di 9.1.
    ("hook-admin-login", V9, None,
     [f"$this->registerHook('actionAdminLoginController{n}');"
      for n in ("Before", "LoginBefore", "LoginAfter", "ForgotBefore", "ForgotAfter",
                "ResetBefore", "ResetAfter")],
     ["$this->registerHook('actionAdminLoginControllerSetMedia');",
      "$this->registerHook('displayAdminLogin');",
      "$this->registerHook('actionBackOfficeLoginForm');"]),
    ("mth-translate-getadmintranslation", V9, None,
     ["$t = Translate::getAdminTranslation('Teks', 'AdminFoo');"],
     ["$t = $this->trans('Teks', [], 'Modules.Mymod.Admin');"]),
    ("fn-ajaxdie", V9, None,
     ["$this->ajaxDie(json_encode($data));"],
     ["$this->ajaxRender(json_encode($data)); exit;"]),
    # R7 — Inflector/Workflow ikut monolit symfony/symfony di 1.7.8 & 8.1: break khusus-9.
    ("dep-symfony-components", VALL, None,
     [r"use Symfony\Component\Uid\Uuid;",
      r"use Symfony\Component\RateLimiter\RateLimiterFactory;",
      "$pkg = 'symfony/notifier';"],
     [r"use Symfony\Component\Workflow\Workflow;",
      r"use Symfony\Component\Inflector\Inflector;",
      "$pkg = 'symfony/workflow';"]),
    ("dep-symfony-monolith-components", V9, None,
     [r"use Symfony\Component\Workflow\Workflow;",
      r"use Symfony\Component\Inflector\Inflector;",
      r"use Symfony\Component\Debug\Debug;",
      r"use Symfony\Component\Ldap\Ldap;",
      "$pkg = 'symfony/inflector';"],
     [r"use Symfony\Component\String\Inflector\EnglishInflector;",
      r"use Symfony\Component\ErrorHandler\Debug;",
      r"use Symfony\Component\Uid\Uuid;",
      "$pkg = 'symfony/workflow-extra';"]),
    # R8 — pengganti lewat nama metode: cabang 1.7.8 tak terbaca sbg panggilan langsung.
    ("mth-validate-ispasswd", V89, None,
     ["$ok = Validate::isPasswd($p);"],
     [PASSWD_FN % "isPlaintextPassword", "$ok = Validate::$fn($p);",
      "$ok = Validate::isHashedPassword($hash);"]),
    ("mth-validate-isplaintextpassword", V9, None,
     ["$ok = Validate::isPlaintextPassword($p);"],
     [PASSWD_FN % "isPlaintextPassword", "$ok = Validate::$fn($p);"]),
    ("mth-validate-ispasswdadmin", V9, None,
     ["$ok = Validate::isPasswdAdmin($p);"],
     [PASSWD_FN % "isPasswdAdmin", "$ok = Validate::$fn($p);"]),
    # R9 — `ProductAttribute` tak ada di 1.7.8: pengganti yang dianjurkan memilih saat runtime.
    ("cls-attribute", V89, None,
     ["$a = new Attribute(1);", "$rows = Attribute::getAttributes($idLang);"],
     ["$attrClass = class_exists('ProductAttribute') ? 'ProductAttribute' : 'Attribute';",
      "$attr = new $attrClass($id);",
      "$rows = $attrClass::getAttributes($idLang);",
      r"$flags = \Attribute::TARGET_CLASS;"]),
    # R10 — _PS_HOST_MODE_ hanya terdefinisi bersyarat di 1.7.8; pemakaiannya `defined()`.
    ("const-smarty-dir", V89, None,
     ["require_once _PS_PEAR_XML_PARSER_PATH_ . 'Parser.php';", "$d = _PS_TAASC_PATH_;",
      "$s = _PS_SMARTY_DIR_;", "$t = _PS_TCPDF_PATH_;", "$w = _PS_SWIFT_DIR_;"],
     ["$hosted = defined('_PS_HOST_MODE_');", "$d = _PS_TOOL_DIR_;"]),
    # R11 — AdminSecurity masih dihormati 9.1 (warning); DemoRestricted/ModuleActivated hilang.
    ("dep-psbundle-annotation", V9, None,
     [r"use PrestaShopBundle\Security\Annotation\AdminSecurity;"],
     [r"use PrestaShopBundle\Security\Annotation\DemoRestricted;",
      r"use PrestaShopBundle\Security\Annotation\ModuleActivated;",
      r"use PrestaShopBundle\Security\Attribute\AdminSecurity;"]),
    ("dep-psbundle-annotation-removed", V9, None,
     [r"use PrestaShopBundle\Security\Annotation\DemoRestricted;",
      r"use PrestaShopBundle\Security\Annotation\ModuleActivated;"],
     [r"use PrestaShopBundle\Security\Annotation\AdminSecurity;",
      r"use PrestaShopBundle\Security\Attribute\DemoRestricted;"]),
    # R12 — hanya TEMPLATE yang mencetak variabelnya; controller core 1.7.8/8.1/9.1 sendiri
    # menulis `'HOOK_DISPLAYORDERDETAIL' => Hook::exec('displayOrderDetail', ...)`.
    ("hook-orderdetail-var", V9, "views/templates/front/order-detail.tpl",
     ["{$HOOK_DISPLAYORDERDETAIL nofilter}"],
     ["{hook h='displayOrderDetail'}"]),
    ("hook-orderdetail-var", V9, None,
     [],
     ["$vars = ['HOOK_DISPLAYORDERDETAIL' => Hook::exec('displayOrderDetail', ['order' => $order])];"]),
    ("hook-displaysearch", V9, None,
     ["$this->registerHook('displaySearch');", "public function hookDisplaySearch($params) {}"],
     ["$this->registerHook('displaySearchResults');", "$this->registerHook('displayTop');"]),
    # R16
    ("dep-tactician", V9, None,
     [r"use League\Tactician\CommandBus;"],
     ["$bus = $this->get('prestashop.core.command_bus');", "$bus->handle($command);"]),
    ("dep-tactician-handler-tag", V9, "config/services.yml",
     [r"      - { name: tactician.handler, command: Vendor\Cmd }"],
     [r"      - { name: messenger.message_handler, handles: Vendor\Cmd, method: handle }"]),
    ("dep-tactician-handler-tag", V9, None,
     [],
     ["$tag = 'tactician.handler';"]),
    ("dep-framework-extra", V9, None,
     [r"use Sensio\Bundle\FrameworkExtraBundle\Configuration\Template;"],
     ["return $this->render('@Modules/mymod/views/templates/admin/x.html.twig', []);"]),
    ("cls-framework-admin-controller", V9, None,
     ["class MyController extends FrameworkBundleAdminController {}"],
     []),
    ("dep-swiftmailer", V9, None,
     ["$m = new Swift_Message('s');"],
     ["Mail::send($idLang, 'tpl', 'Subjek', [], $to);"]),
    ("cls-prestashopautoload", V9, None,
     ["PrestaShopAutoload::getInstance()->generateIndex();"],
     [r"$autoload = 'PrestaShop\\Autoload\\PrestashopAutoload';",
      "$autoload::getInstance()->generateIndex();"]),
    # R4 — Theme::getDefaultTheme() hanya ada di 9.1 (src/Core/Addon/Theme/Theme.php:42).
    ("api-theme-getdefaulttheme", V178, None,
     ["$theme = Theme::getDefaultTheme();"],
     ["$theme = Context::getContext()->shop->theme_name;",
      "$theme = method_exists(Theme::class, 'getDefaultTheme') ? Theme::getDefaultTheme() : _THEME_NAME_;",
      "$theme = MyTheme::getDefaultTheme();"]),
    ("smarty-hardcoded-theme", V9, None,
     ["$css = '/themes/classic/assets/css/theme.css';"],
     ["$css = _THEME_DIR_ . 'assets/css/theme.css';",
      "$name = Context::getContext()->shop->theme_name;"]),
    # --- Dihapus di 9 (ada di 1.7.8 & 8.1) ---
    ("mth-tools-displayprice", V9, None,
     ["echo Tools::displayPrice($price);", "echo Tools::displayNumber($n);"],
     ["echo Tools::getContextLocale($this->context)->formatPrice($price, $currency->iso_code);",
      "Tools::displayPriceSmarty($params, $smarty);",
      "echo MyTools::displayPrice($price);",
      "$cb = 'Tools::displayPrice';"]),
    ("mth-tools-encrypt", V9, None,
     ["$h = Tools::encrypt($pw);", "$h = Tools::encryptIV($data);"],
     ["$h = Tools::hash($pw);", "$h = Tools::hashIV($data);", "$h = $this->encrypt($pw);"]),
    ("mth-tools-removed-9", V9, None,
     ["$u = Tools::link_rewrite($s);", "Tools::redirectLink($url);", "$b = Tools::getBytes(16);",
      "$s = Tools::stripslashes($s);", "Tools::safePostVars();", "Tools::generateIndex();",
      "$u = Tools::replaceByAbsoluteURL($m);", "$d = Tools::getDescriptionClean($d);",
      "$a = Tools::arrayReplaceRecursive($a, $b);"],
     ["$u = Tools::str2url($s);", "Tools::redirect($url);", "Tools::redirectAdmin($url);",
      "$b = random_bytes(16);", "$s = stripslashes($s);",
      "$a = array_replace_recursive($a, $b);",
      # Bentuk terjaga yang dipakai module nyata (callable string + is_callable): bukan panggilan.
      "$generator = 'Tools::generateIndex';",
      "if (is_callable($generator)) { call_user_func($generator); }"]),
    ("mth-order-getorderbycartid", V9, None,
     ["$id = Order::getOrderByCartId((int) $cart->id);"],
     ["$id = Order::getIdByCartId((int) $cart->id);"]),
    # Cart::getDiscounts() ada di ketiga versi — hanya penerima bernama `order` yang kena.
    ("mth-order-discounts", V9, None,
     ["$rules = $order->getDiscounts();", "$this->order->addDiscount($id, 'x', 5.0);",
      "$rules = $params['order']->getDiscounts();"],
     ["$rules = $cart->getDiscounts();", "$rules = $this->context->cart->getDiscounts();",
      "$rules = $order->getCartRules();", "$rows = $orderSubtotals->getDiscounts();",
      "$order->addCartRule($id, 'x', ['tax_incl' => 5.0, 'tax_excl' => '0.00']);"]),
    ("mth-cart-containsproduct", V9, None,
     ["$in = $cart->containsProduct($idProduct);",
      "$in = $this->context->cart->containsProduct($idProduct, $ipa);",
      "$in = $params['cart']->containsProduct($idProduct);"],
     ["$q = $cart->getProductQuantity($idProduct, $ipa);",
      "$in = $bundle->containsProduct($idProduct);"]),
    ("mth-currency-getconversationrate", V9, None,
     ["$rate = $currency->getConversationRate();"],
     ["$rate = $currency->getConversionRate();"]),
    ("mth-controller-addjquery", V9, None,
     ["$this->context->controller->addJquery();"],
     ["$this->context->controller->addJqueryUI('ui.sortable');",
      "$this->context->controller->addJqueryPlugin('fancybox');"]),
    ("mth-module-removed-9", V9, None,
     ["$m = Module::isEnabledForMobileDevices($this->name);",
      "$html = $this->displayFlags($languages, $defaultLang, $ids, 'title', true);"],
     ["$m = Module::isEnabled($this->name);",
      "$ok = method_exists('Module', 'isEnabledForMobileDevices');"]),
    ("const-removed-9", V9, None,
     ["$dir = _PS_PROD_IMG_DIR_;", "$p = _PS_PRICE_COMPUTE_PRECISION_;",
      "$p = _PS_PRICE_DISPLAY_PRECISION_;", "$v = _PS_JQUERY_VERSION_;",
      "if (!defined('_CAN_LOAD_FILES_')) { exit; }"],
     ["$dir = _PS_IMG_DIR_ . 'p/';", "$dir = _PS_PRODUCT_IMG_DIR_;",
      "$p = Context::getContext()->getComputingPrecision();",
      "if (!defined('_PS_VERSION_')) { exit; }"]),
    ("const-ssl-enabled-everywhere", V9, None,
     ["$ssl = Configuration::get('PS_SSL_ENABLED') && Configuration::get('PS_SSL_ENABLED_EVERYWHERE');"],
     ["$ssl = (bool) Configuration::get('PS_SSL_ENABLED');", "$secure = Tools::usingSecureMode();"]),
    # --- Dihapus di 8 (ada hanya di 1.7.8) ---
    # ConfigurationKPI::getInt() ada di ketiga versi.
    ("mth-configuration-getint", V89, None,
     ["$v = Configuration::getInt('MYMOD_TITLE');"],
     ["$v = ConfigurationKPI::getInt('MYMOD_KPI');",
      "$v = Configuration::getConfigInMultipleLangs('MYMOD_TITLE');",
      "$v = MyConfiguration::getInt('X');", "$v = (int) Configuration::get('X');"]),
    ("mth-imagetype-getformatedname", V89, None,
     ["$t = ImageType::getFormatedName('home');"],
     ["$t = ImageType::getFormattedName('home');"]),
    ("mth-tools-removed-8", V89, None,
     ["$c = Tools::getCldr($this->context);", "Tools::display404Error();",
      "$s = Tools::getSafeModeStatus();"],
     ["$l = Tools::getContextLocale($this->context);",
      "Tools::redirect('index.php?controller=pagenotfound');"]),
    ("mth-media-getjquerypath", V89, None,
     ["$js = Media::getJqueryPath();"],
     ["Media::addJsDef(['mymod' => 1]);"]),
    ("mth-product-combinaison", V89, None,
     ["$c = $product->getAttributeCombinaisons($idLang);",
      "$product->addAttributeCombinaison($ipa, $ids);"],
     ["$c = $product->getAttributeCombinations($idLang);",
      "(new Combination((int) $ipa))->setAttributes($ids);"]),
    ("mth-orderpayment-getbyorderid", V89, None,
     ["$p = OrderPayment::getByOrderId($idOrder);"],
     ["$p = OrderPayment::getByOrderReference($order->reference);",
      "$p = $order->getOrderPayments();"]),
    ("mth-translate-getgenericadmintranslation", V89, None,
     ["$t = Translate::getGenericAdminTranslation('Teks', $key, $lang);"],
     ["$t = Translate::getModuleTranslation($this, 'Teks', 'mymod');"]),
    # Customer::isLogged() / Employee::isLoggedBack() ada di ketiga versi.
    ("mth-cookie-islogged", V89, None,
     ["if ($this->context->cookie->isLogged()) {}", "if ($cookie->isLoggedBack()) {}"],
     ["if ($this->context->customer->isLogged()) {}",
      "if ($this->context->employee->isLoggedBack()) {}",
      "if ($customer->isLogged(true)) {}"]),
    ("mth-frontcontroller-addmedia", V89, None,
     ["$this->context->controller->addMedia($uri);", "$controller->removeMedia($uri);"],
     ["$this->context->controller->registerStylesheet('mymod-css', 'modules/mymod/views/css/x.css');",
      "$gallery->addMedia($file);"]),
]

# Pengganti yang DIANJURKAN teks `fix`: tak boleh memicu aturan apa pun di versi mana pun —
# fix yang menjatuhkan target lain (atau ditolak pindai ini sendiri) adalah bug ruleset.
PORTABLE_FIXES = [
    "$attrClass = class_exists('ProductAttribute') ? 'ProductAttribute' : 'Attribute'; $attr = new $attrClass($id);",
    PASSWD_FN % "isPlaintextPassword" + " $ok = Validate::$fn($p);",
    PASSWD_FN % "isPasswdAdmin" + " $ok = Validate::$fn($p);",
    "$t = $this->trans('Teks', [], 'Modules.Mymod.Admin');",
    "$this->ajaxRender(json_encode($data)); exit;",
    "$theme = Context::getContext()->shop->theme_name; $dir = _PS_THEME_DIR_;",
    "echo Tools::getContextLocale($this->context)->formatPrice($amount, $currency->iso_code);",
    "$h = Tools::hash($pw); $i = Tools::hashIV($data);",
    "$u = Tools::str2url($s); Tools::redirect($url); $b = random_bytes(16);",
    "$id = Order::getIdByCartId((int) $cart->id);",
    "$rules = $order->getCartRules(); $order->addCartRule($id, 'x', ['tax_incl' => 5.0, 'tax_excl' => '0.00']);",
    "$q = $cart->getProductQuantity($idProduct, $ipa, $idCustomization); $inCart = !empty($q['quantity']);",
    "$rate = $currency->getConversionRate();",
    "$dir = _PS_IMG_DIR_ . 'p/'; $precision = Context::getContext()->getComputingPrecision();",
    "$secure = Tools::usingSecureMode(); $base = $this->context->link->getBaseLink();",
    "$v = Configuration::getConfigInMultipleLangs('MYMOD_TITLE'); $t = ImageType::getFormattedName('home');",
    "$c = $product->getAttributeCombinations($idLang); (new Combination((int) $ipa))->setAttributes($ids);",
    "$p = OrderPayment::getByOrderReference($order->reference);",
    "$logged = $this->context->customer->isLogged(); $bo = $this->context->employee->isLoggedBack();",
    "$this->context->controller->registerStylesheet('mymod-css', 'modules/mymod/views/css/x.css');",
    "$bus = $this->get('prestashop.core.command_bus'); $bus->handle($command);",
    "Mail::send($idLang, 'tpl', 'Subjek', [], $to);",
    "$generator = 'Tools::generateIndex'; if (is_callable($generator)) { call_user_func($generator); }",
    "$this->registerHook('actionProductUpdate'); $this->registerHook('actionObjectProductUpdateAfter');",
]
PORTABLE_FILE = "src/Fixes/Portable.php"


def _case_path(index, rel):
    return rel or f"src/Cases/Case{index:02d}.php"


def _write_cases(mod_dir, column):
    """Tulis baris kolom `column` (3 = positif, 4 = negatif) tiap kasus ke berkasnya sendiri."""
    for i, case in enumerate(RULE_CASES):
        lines = case[column]
        if not lines:
            continue
        rel = _case_path(i, case[2])
        f = mod_dir / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        head = "<?php\n" if rel.endswith(".php") else ""
        f.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


def _line_hits(report):
    """{(versi, id aturan, file): [nomor baris]} dari satu laporan pindai."""
    out = {}
    for ver, v in report["versions"].items():
        for f in v["findings"]:
            for o in f["occurrences"]:
                out.setdefault((ver, f["id"], o["file"]), []).append(o["line"])
    return out


def rule_case_results(tmp):
    """Jalankan RULE_CASES: dua pindai (module positif, module negatif), satu vonis per kasus.

    Return [(label, lolos, rincian)]. Positif: SEMUA baris dilaporkan di tiap versi yang
    disebut dan TAK SATU PUN di versi lain. Negatif: tak satu baris pun dilaporkan aturan itu
    di versi mana pun.
    """
    known = {r["id"] for grp, items in json.loads(_scan_mod.DEFAULT_RULES.read_text(encoding="utf-8")).items()
             if grp != "_meta" for r in items}
    pos = make_module(tmp, "posmod", GOOD_MAIN)
    neg = make_module(tmp, "negmod", GOOD_MAIN)
    _write_cases(pos, 3)
    _write_cases(neg, 4)
    fixes = neg / PORTABLE_FILE
    fixes.parent.mkdir(parents=True, exist_ok=True)
    fixes.write_text("<?php\n" + "\n".join(PORTABLE_FIXES) + "\n", encoding="utf-8")
    pos_hits = _line_hits(run_scan(pos, CASE_VERSIONS)[0])
    neg_hits = _line_hits(run_scan(neg, CASE_VERSIONS)[0])
    out = []
    for i, (rid, versions, rel, pos_lines, neg_lines) in enumerate(RULE_CASES):
        rel = _case_path(i, rel)
        if rid not in known:
            out.append((f"{rid}: aturan ada di ruleset", False, "id tak dikenal — kasus basi"))
            continue
        if pos_lines:
            first = 2 if rel.endswith(".php") else 1
            want = list(range(first, first + len(pos_lines)))
            got = {v: sorted(pos_hits.get((v, rid, rel), [])) for v in VALL}
            good = all(got[v] == (want if v in versions else []) for v in VALL)
            out.append((f"{rid}: {len(pos_lines)} baris kena di {'/'.join(versions)} saja",
                        good, f"baris per versi {got}, mau {want}"))
        if neg_lines:
            got = {v: sorted(neg_hits.get((v, rid, rel), [])) for v in VALL}
            out.append((f"{rid}: {len(neg_lines)} baris kode sah tak dilaporkan",
                        not any(got.values()), f"baris terlapor {got}"))
    leaked = sorted({(v, rid, tuple(lines)) for (v, rid, f), lines in neg_hits.items()
                     if f == PORTABLE_FILE})
    out.append((f"pengganti yang dianjurkan `fix` bersih di 1.7.8/8.1/9.1 ({len(PORTABLE_FIXES)} baris)",
                not leaked, f"terlapor: {leaked}"))
    return out


def test_rule_cases_positive_and_negative(tmp_path):
    """Tiap aturan yang diubah/baru: kasus positif di versi yang benar, kasus negatif bersih."""
    bad = [f"{label} -> {detail}" for label, good, detail in rule_case_results(tmp_path) if not good]
    assert not bad, "; ".join(bad)


def test_ruleset_text_contract(tmp_path):
    """Isi `message`/`fix` yang pernah keliru terhadap source core tak boleh kembali."""
    doc = json.loads(_scan_mod.DEFAULT_RULES.read_text(encoding="utf-8"))
    rules = [r for grp, items in doc.items() if grp != "_meta" for r in items]
    ids = [r["id"] for r in rules]
    assert len(ids) == len(set(ids)), sorted(i for i in set(ids) if ids.count(i) > 1)
    by = {r["id"]: r for r in rules}
    empty = sorted(r["id"] for r in rules if not r.get("message") or not r.get("fix"))
    assert not empty, empty
    # W18: Controller::ajaxDie() method protected, bukan fungsi global; ajaxRender() ada di ketiganya.
    assert by["fn-ajaxdie"]["kind"] == "method", by["fn-ajaxdie"]["kind"]
    assert "ajaxRender(" in by["fn-ajaxdie"]["fix"] and "Fungsi global" not in by["fn-ajaxdie"]["message"]
    # W4: trans($id, array $parameters, $domain) — domain argumen KETIGA; transCount tak ada.
    fix = by["mth-translate-getadmintranslation"]["fix"]
    assert "$this->trans('Teks', [], 'Modules." in fix and "$this->trans('Teks', 'Domain" not in fix, fix
    # W19: ProductAttribute tak ada di 1.7.8 — fix harus memilih saat runtime.
    assert "class_exists('ProductAttribute')" in by["cls-attribute"]["fix"], by["cls-attribute"]["fix"]
    # W12: Theme::getDefaultTheme() hanya 9.1 — tak boleh dianjurkan sebagai cara membaca theme.
    fix = by["smarty-hardcoded-theme"]["fix"]
    assert "shop->theme_name" in fix and "JANGAN pakai `Theme::getDefaultTheme()`" in fix, fix
    assert by["api-theme-getdefaulttheme"]["affects"] == ["1.7", "8"], by["api-theme-getdefaulttheme"]
    # W6: PasswordPolicyConfiguration/password_verify bukan validator plaintext.
    for rid in ("mth-validate-ispasswd", "mth-validate-isplaintextpassword", "mth-validate-ispasswdadmin"):
        assert "isAcceptablePasswordLength" in by[rid]["fix"], (rid, by[rid]["fix"])
    # I13: PrestaShopAdminController hanya ada di 9.1 — bukan fix lintas versi.
    assert "TETAP extends `FrameworkBundleAdminController`" in by["cls-framework-admin-controller"]["fix"]
    # W10: nama yang tak pernah ada tak boleh kembali ke pola.
    assert "ControllerAfter" not in by["hook-admin-login"]["pattern"], by["hook-admin-login"]["pattern"]
    # I13: _PS_TCPDF_DIR_ tak pernah ada di versi mana pun.
    assert "_PS_TCPDF_DIR_" not in by["const-smarty-dir"]["pattern"], by["const-smarty-dir"]["pattern"]
    # I1: tak seragam "false diam-diam" — 8.1 melempar PrestaShopException (DbPDO::_query());
    # 1.7.8 dan 9.1 diam, 9.1 hanya karena array_merge() di DbPDO::getPDO() menggeser ATTR_ERRMODE.
    msg = by["db-getrow-with-limit"]["message"]
    assert "PrestaShopException" in msg and "array_merge()" in msg, msg


def test_scan_cache_blanks_each_file_once(tmp_path):
    """Satu ScanCache: tiap file dibaca & dikosongkan komentarnya SEKALI, berapa pun aturannya.

    Dulu tiap aturan x tiap versi memproses ulang file yang sama (iqitelementor: 17.503
    panggilan blank_comments untuk ~330 file, ~88% waktu pindai)."""
    d = make_module(tmp_path, "cachemod", GOOD_MAIN + "<?php\n// foo\nfoo();\n")
    (d / "src").mkdir()
    (d / "src" / "A.php").write_text("<?php\nfoo(); /* foo */\n", encoding="utf-8")
    calls, walks = [], []
    real, real_iter = _scan_mod.blank_comments, _scan_mod.iter_files

    def counting(text, suffix):
        calls.append(suffix)
        return real(text, suffix)

    def counting_iter(module_dir, glob_filters, dev_paths=()):
        walks.append(tuple(glob_filters or ()))
        return real_iter(module_dir, glob_filters, dev_paths)

    _scan_mod.blank_comments, _scan_mod.iter_files = counting, counting_iter
    try:
        cache = _scan_mod.ScanCache()
        rules = [{"kind": "method", "pattern": "foo\\("},
                 {"kind": "method", "pattern": "bar"},
                 {"kind": "method", "files": ["*.php"], "pattern": "foo\\("}]
        hits = [len(_scan_mod.scan_pattern_rule(r, d, None, (), cache)) for _v in range(3) for r in rules]
    finally:
        _scan_mod.blank_comments, _scan_mod.iter_files = real, real_iter
    # Satu traversal per cakupan glob (fallback + `*.php`), bukan per aturan x versi.
    assert sorted(walks) == [(), ("*.php",)], walks
    php = sorted(p for p in d.rglob("*.php"))
    assert len(calls) == len(php), (len(calls), [str(p) for p in php])
    # Temuan tetap sama di tiap putaran (memo tak mengubah hasil), komentar tetap tak dihitung.
    assert hits == [2, 0, 2] * 3, hits


def test_blank_comments_quote_edges(tmp_path):
    """Tepi kutip yang dijaga versi berbasis lompatan regex (semantik = loop per-karakter lama)."""
    bc = _scan_mod.blank_comments
    # Kutip ter-escape tak menutup string: `//` sesudahnya masih di dalam string.
    s = "$a = 'it\\'s // x'; // c\n"
    assert bc(s, ".php") == "$a = 'it\\'s // x';     \n", repr(bc(s, ".php"))
    # String tak tertutup: sisa file dianggap string, tak ada yang dikosongkan.
    s = "$a = \"abc // d\n/* e */"
    assert bc(s, ".php") == s
    # Backslash di karakter terakhir tak meledak.
    assert bc("'\\", ".php") == "'\\"
    # Blok tak tertutup mengosongkan sampai akhir, baris baru dipertahankan.
    assert bc("a /* b\nc", ".php") == "a     \n ", repr(bc("a /* b\nc", ".php"))
    # Suffix tanpa sintaks komentar: teks dikembalikan apa adanya.
    assert bc("// x", ".json") == "// x"


def test_full_check_suite_under_pytest():
    """Rangkaian check main() di atas ikut digerbang pytest.

    Filenya bernama `test-*.py` (dipick up python_files) tapi isinya satu main()
    ber-`check()` — tanpa pembungkus ini `pytest <file>` melaporkan 'no tests ran'
    (exit 5) dan tak satu pun check di main() pernah dijalankan.
    """
    return main() == 0


if __name__ == "__main__":
    sys.exit(main())
