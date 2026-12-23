#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-module-context.py. Jalankan: uv run scripts/tests/test-ps-module-context.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

CTX = Path(__file__).resolve().parent.parent / "ps-module-context.py"

# Inventaris tiruan: bentuk sama dengan output ps-module-inventory.py.
# implemented_hooks sengaja berprefiks 'hook' dan beda case dari registered_hooks —
# itu justru normalisasi yang harus dicerminkan reconcile.
INV = {
    "module": "ctxmod",
    "registered_hooks": ["displayHeader"],
    "implemented_hooks": ["hookDisplayHeader", "hookActionValidateOrder"],
    "object_models": [{"class": "Banner", "table": "ctxmod_banner"}],
    "files": ["ctxmod.php", "views/templates/hook/banner.tpl"],
}


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


def run(*args, stdin=None):
    return subprocess.run([sys.executable, str(CTX), *args], capture_output=True,
                          text=True, input=stdin)


def stub_resolver(proj, lang):
    """Resolver config psm tiruan: kontraknya `--key document_output_language` -> satu nilai."""
    d = proj / "_bmad" / "psm" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "resolve-psm-config.py").write_text(f"print({lang!r})\n", encoding="utf-8")


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mem = root / "mem"
        prof = mem / "projects" / "ctxmod.md"
        addr = ("--memory-dir", str(mem), "--module", "ctxmod", "--lang", "Indonesia")
        inv_file = root / "inv.json"
        inv_file.write_text(json.dumps(INV), encoding="utf-8")

        # 1 — init menghasilkan kerangka lengkap bergaya rumah KB
        r = run("init", *addr)
        text = prof.read_text(encoding="utf-8") if prof.exists() else ""
        ok &= check("init rc=0", r.returncode == 0)
        ok &= check("init: H1 + provenance baris-3 + 5 seksi + penutup Sumber:",
                    text.startswith("# Konteks module ctxmod")
                    and "\nDiseed " in text
                    and all(f"## {s}" in text for s in
                            ("Konvensi module", "Keputusan", "Fakta terkonsiliasi",
                             "Jurnal", "Ringkasan"))
                    and "Sumber:" in text)

        # 2 — init di file existing = invokasi salah, bukan drift
        ok &= check("init ulang rc=2", run("init", *addr).returncode == 2)

        # 3 — note di artefak absen auto-init (menyimpang sadar dari memlog)
        mem2 = root / "mem2"
        addr2 = ("--memory-dir", str(mem2), "--module", "ctxmod", "--lang", "Indonesia")
        r = run("note", *addr2, "--text", "entri pertama", "--by", "psm-plan")
        ack = json.loads(r.stdout) if r.stdout.strip() else {}
        ok &= check("note auto-init rc=0 + journal=1",
                    r.returncode == 0 and ack.get("journal") == 1
                    and (mem2 / "projects" / "ctxmod.md").exists())

        # 3b — brief: tampilan tanpa jurnal & ringkasan untuk pembaca berkonteks bersih
        memb = root / "memb"
        addrb = ("--memory-dir", str(memb), "--module", "ctxmod", "--lang", "Indonesia")
        run("note", *addrb, "--text", "vonis lama: pemblokir X", "--by", "psm-validate", "--type", "vonis")
        run("claim", *addrb, "--kind", "file", "--key", "a.php", "--status", "live", "--by", "psm-develop")
        profb = memb / "projects" / "ctxmod.md"
        before = profb.read_text(encoding="utf-8")
        r = run("brief", *addrb)
        ok &= check("brief: jurnal & ringkasan tak ikut; konvensi, keputusan, fakta utuh; artefak tak berubah",
                    r.returncode == 0 and "pemblokir X" not in r.stdout and "psm:jurnal" not in r.stdout
                    and "psm:ringkasan" not in r.stdout and "key=a.php" in r.stdout
                    and "psm:konvensi" in r.stdout and "psm:keputusan" in r.stdout
                    and r.stdout.startswith("# Konteks module ctxmod")
                    and profb.read_text(encoding="utf-8") == before)
        r = run("brief", *addrb, "-o", str(root / "brief.md"))
        ok &= check("brief -o: ditulis ke file, stdout = ack JSON",
                    r.returncode == 0 and json.loads(r.stdout)["sections"] == ["konvensi", "keputusan", "fakta"]
                    and "pemblokir X" not in (root / "brief.md").read_text(encoding="utf-8"))
        ok &= check("brief: artefak absen rc=2 (read-only, tak auto-init)",
                    run("brief", "--memory-dir", str(root / "tak-ada"), "--module", "x").returncode == 2
                    and not (root / "tak-ada").exists())

        # 4 — entri mendarat di akhir, kronologis; --text multi-baris dikolapskan
        run("note", *addr, "--text", "entri A", "--by", "psm-plan", "--type", "decision")
        run("note", *addr, "--text", "baris satu\nbaris dua   spasi", "--by", "psm-validate")
        jurnal = prof.read_text(encoding="utf-8").split("## Jurnal")[1].split("## ")[0]
        entries = [ln for ln in jurnal.splitlines() if ln.startswith("- ")]
        ok &= check("note: urutan kronologis, entri terakhir di akhir",
                    len(entries) == 2 and "entri A" in entries[0])
        ok &= check("note: multi-baris dikolapskan jadi satu baris",
                    entries[1].endswith("baris satu baris dua spasi"))

        # 5 — claim (kind,key) sama 2x -> satu baris, terbaru menang
        run("claim", *addr, "--kind", "hook", "--key", "displayHeader",
            "--status", "live", "--by", "psm-develop", "--note", "versi lama")
        r = run("claim", *addr, "--kind", "hook", "--key", "displayHeader",
                "--status", "live", "--by", "psm-develop", "--note", "versi baru")
        fakta = prof.read_text(encoding="utf-8").split("## Fakta terkonsiliasi")[1].split("## ")[0]
        lines = [ln for ln in fakta.splitlines() if "Fakta:" in ln]
        ok &= check("claim: upsert by (kind,key) — satu baris, terbaru menang",
                    len(lines) == 1 and "versi baru" in lines[0] and "versi lama" not in fakta)

        # 6 — himpunan kind tertutup: konvensi bukan Fakta
        ok &= check("claim --kind konvensi rc=2",
                    run("claim", *addr, "--kind", "konvensi", "--key", "namespace",
                        "--status", "live").returncode == 2)

        # 7 — drop menghapus tepat satu, menyisakan saudaranya
        run("claim", *addr, "--kind", "table", "--key", "ctxmod_banner",
            "--status", "live", "--by", "psm-develop")
        run("claim", *addr, "--kind", "class", "--key", "Banner",
            "--status", "live", "--by", "psm-develop")
        run("drop", *addr, "--kind", "class", "--key", "Banner")
        fakta = prof.read_text(encoding="utf-8").split("## Fakta terkonsiliasi")[1].split("## ")[0]
        ok &= check("drop: hapus tepat satu, saudara utuh",
                    "key=Banner " not in fakta and "key=ctxmod_banner" in fakta
                    and "key=displayHeader" in fakta)

        # 8 — reconcile klaim yang semuanya cocok
        r = run("reconcile", *addr, "--inventory", str(inv_file))
        res = json.loads(r.stdout)
        ok &= check("reconcile cocok rc=0 + ok:true",
                    r.returncode == 0 and res["ok"] and not res["drift"])

        # 9 + 11 + 12 — drift dua arah, dan planned diabaikan
        run("claim", *addr, "--kind", "table", "--key", "ctxmod_hilang",
            "--status", "live", "--by", "psm-develop")
        run("claim", *addr, "--kind", "hook", "--key", "actionValidateOrder",
            "--status", "retired", "--by", "psm-cross-version")
        run("claim", *addr, "--kind", "table", "--key", "ctxmod_nanti",
            "--status", "planned", "--by", "psm-plan")
        r = run("reconcile", *addr, "--inventory", str(inv_file))
        res = json.loads(r.stdout)
        kinds = {(d["kind"], d["key"]) for d in res["drift"]}
        ok &= check("reconcile drift rc=1", r.returncode == 1 and not res["ok"])
        ok &= check("drift live_but_missing terdeteksi",
                    ("live_but_missing", "ctxmod_hilang") in kinds)
        ok &= check("drift retired_but_present terdeteksi",
                    ("retired_but_present", "actionValidateOrder") in kinds)
        ok &= check("status=planned diabaikan reconcile",
                    not any(d["key"] == "ctxmod_nanti" for d in res["drift"]))

        # 10 — normalisasi hook: case-fold + awalan 'hook' (cermin reconcile_plan)
        mem3 = root / "mem3"
        addr3 = ("--memory-dir", str(mem3), "--module", "ctxmod", "--lang", "Indonesia")
        run("claim", *addr3, "--kind", "hook", "--key", "displayheader",
            "--status", "live", "--by", "t")
        run("claim", *addr3, "--kind", "hook", "--key", "actionValidateOrder",
            "--status", "live", "--by", "t")
        r = run("reconcile", *addr3, "--inventory", str(inv_file))
        ok &= check("hook case-fold + bare-vs-hook-prefix: tak ada drift palsu",
                    r.returncode == 0 and json.loads(r.stdout)["ok"])

        # 13 — uncovered informasional, TAK PERNAH rc=1 (regresi yang mematikan fitur)
        res3 = json.loads(run("reconcile", *addr3, "--inventory", str(inv_file)).stdout)
        ok &= check("uncovered terisi tapi rc tetap 0",
                    res3["ok"] and "ctxmod_banner" in res3["uncovered"]["table"]
                    and "ctxmod.php" in res3["uncovered"]["file"])

        # 14 — pasangan salah = invokasi salah
        wrong = root / "wrong.json"
        wrong.write_text(json.dumps({**INV, "module": "modul_lain"}), encoding="utf-8")
        ok &= check("inventory module != --module rc=2",
                    run("reconcile", *addr, "--inventory", str(wrong)).returncode == 2)

        # 15 — inventaris rusak = invokasi salah
        bad = root / "bad.json"
        bad.write_text("{ini bukan json", encoding="utf-8")
        ok &= check("inventaris JSON rusak rc=2",
                    run("reconcile", *addr, "--inventory", str(bad)).returncode == 2)

        # 16 — artefak salah -> drift, BUKAN rc=2 (cermin no_markers di pair_check)
        mem4 = root / "mem4"
        addr4 = ("--memory-dir", str(mem4), "--module", "ctxmod", "--lang", "Indonesia")
        run("init", *addr4)
        p4 = mem4 / "projects" / "ctxmod.md"
        p4.write_text(p4.read_text(encoding="utf-8").replace(
            "## Fakta terkonsiliasi <!-- psm:fakta -->\n", "## Fakta terkonsiliasi\n- Fakta: ngawur tanpa field\n"),
            encoding="utf-8")
        r = run("reconcile", *addr4, "--inventory", str(inv_file))
        ok &= check("baris Fakta dirusak tangan -> rc=1 claim_malformed",
                    r.returncode == 1
                    and any(d["kind"] == "claim_malformed" for d in json.loads(r.stdout)["drift"]))

        # 16b — bukti class/table melebar: controller + class utama module, tabel CREATE TABLE
        # mentah (bankwire 2026-12-12: klaim sah atasnya dulu jadi drift palsu)
        memw = root / "memw"
        addrw = ("--memory-dir", str(memw), "--module", "ctxmod", "--lang", "Indonesia")
        for kind, key in (("class", "Ctxmod"), ("class", "Ctxmod::install"),
                          ("class", "CtxmodFrontController"), ("table", "ctxmod_map")):
            run("claim", *addrw, "--kind", kind, "--key", key, "--status", "live", "--by", "t")
        inv_w = root / "inv-wide.json"
        inv_w.write_text(json.dumps({**INV, "module_class": "Ctxmod", "tables": ["ctxmod_map"],
                                     "controllers": [{"type": "front",
                                                      "class": "CtxmodFrontController"}]}),
                         encoding="utf-8")
        r = run("reconcile", *addrw, "--inventory", str(inv_w))
        ok &= check("reconcile: class utama, Class::member, controller, tabel mentah -> tak drift",
                    r.returncode == 0 and json.loads(r.stdout)["ok"])
        r = run("reconcile", *addrw, "--inventory", str(inv_file))
        ok &= check("reconcile: inventaris tanpa bukti itu -> drift (bukti tetap diperiksa)",
                    r.returncode == 1)

        # 17 — toleransi marker: bullet + bold (cermin parse_md_statuses)
        mem5 = root / "mem5"
        addr5 = ("--memory-dir", str(mem5), "--module", "ctxmod", "--lang", "Indonesia")
        run("init", *addr5)
        p5 = mem5 / "projects" / "ctxmod.md"
        p5.write_text(p5.read_text(encoding="utf-8").replace(
            "## Fakta terkonsiliasi <!-- psm:fakta -->\n",
            "## Fakta terkonsiliasi\n- **Fakta:** kind=hook key=displayHeader status=live "
            "sejak=2026-07-30 oleh=t\n"), encoding="utf-8")
        r = run("reconcile", *addr5, "--inventory", str(inv_file))
        ok &= check("marker ber-bold tetap ter-parse (bukan claim_malformed)",
                    r.returncode == 0 and json.loads(r.stdout)["claims_checked"] == 1)

        # 18 — INVARIAN STRUKTURAL: zona terkurasi tak tersentuh jalur tulis skrip.
        # Ini yang membuat "satu jalur tulis" jadi fakta, bukan niat.
        mem6 = root / "mem6"
        addr6 = ("--memory-dir", str(mem6), "--module", "ctxmod", "--lang", "Indonesia")
        run("init", *addr6)
        p6 = mem6 / "projects" / "ctxmod.md"
        prosa_k = ("Namespace PSR-4 `Budi\\CtxMod\\`, service di `config/services.yml`.\n"
                   "Prefix tabel `ctxmod_`. Umum PrestaShop -> [[persistence]].")
        prosa_d = "- 2026-07-12 — Doctrine ditolak, ObjectModel dipakai: target masih 1.7.8."
        t6 = p6.read_text(encoding="utf-8")
        t6 = t6.replace("## Konvensi module <!-- psm:konvensi -->\n", f"## Konvensi module <!-- psm:konvensi -->\n{prosa_k}\n")
        t6 = t6.replace("## Keputusan <!-- psm:keputusan -->\n", f"## Keputusan <!-- psm:keputusan -->\n{prosa_d}\n")
        p6.write_text(t6, encoding="utf-8")
        before = p6.read_text(encoding="utf-8")
        h2_before = [ln for ln in before.splitlines() if ln.startswith("## ")]
        for i in range(3):
            run("note", *addr6, "--text", f"entri {i}", "--by", "psm-develop")
        run("claim", *addr6, "--kind", "hook", "--key", "displayHeader", "--status", "live", "--by", "t")
        run("claim", *addr6, "--kind", "table", "--key", "ctxmod_banner", "--status", "live", "--by", "t")
        run("drop", *addr6, "--kind", "table", "--key", "ctxmod_banner")
        after = p6.read_text(encoding="utf-8")
        sec_k = after.split("## Konvensi module")[1].split("## ")[0]
        sec_d = after.split("## Keputusan")[1].split("## ")[0]
        h2_after = [ln for ln in after.splitlines() if ln.startswith("## ")]
        ok &= check("invarian: '## Konvensi module' byte-identik setelah 6 write",
                    sec_k == before.split("## Konvensi module")[1].split("## ")[0])
        ok &= check("invarian: '## Keputusan' byte-identik setelah 6 write",
                    sec_d == before.split("## Keputusan")[1].split("## ")[0])
        ok &= check("invarian: urutan H2 tak berubah", h2_before == h2_after)

        # 19 — --help mengangkut kontrak marker (SKILL.md hanya menunjuk ke sini)
        h = run("--help").stdout
        ok &= check("--help memuat kontrak marker + himpunan tertutup",
                    "Fakta: kind=" in h
                    and all(k in h for k in ("hook", "table", "class", "file"))
                    and all(s in h for s in ("live", "retired", "planned")))

        # 20 — catatan non-ASCII & yang memuat 'status=' tak merusak parsing
        mem7 = root / "mem7"
        addr7 = ("--memory-dir", str(mem7), "--module", "ctxmod", "--lang", "Indonesia")
        run("claim", *addr7, "--kind", "hook", "--key", "displayHeader", "--status", "live",
            "--by", "t", "--note", "dipakai buat status=aktif — ada tanda—panjang")
        r = run("reconcile", *addr7, "--inventory", str(inv_file))
        ok &= check("catatan bebas (non-ASCII + memuat 'status=') tak merusak parsing",
                    r.returncode == 0 and json.loads(r.stdout)["ok"])

        # 21 — BAHASA DOKUMEN: kerangka mengikuti document_output_language di
        # config psm terdekat (bukan bahasa skrip), seksi berpenanda ID.
        proj = root / "proj"
        stub_resolver(proj, "English")
        memp = proj / "_bmad" / "psm" / "memory"
        addrp = ("--memory-dir", str(memp), "--module", "ctxmod")
        run("init", *addrp)
        tp = (memp / "projects" / "ctxmod.md").read_text(encoding="utf-8")
        ok &= check("lang: config English -> kerangka English berpenanda ID",
                    tp.startswith("# Module context ctxmod") and "\nSeeded " in tp
                    and "## Journal <!-- psm:jurnal -->" in tp
                    and "## Reconciled facts <!-- psm:fakta -->" in tp
                    and "Konvensi" not in tp and "Jurnal" not in tp)
        stub_resolver(proj, "Indonesia")
        run("note", "--memory-dir", str(memp), "--module", "ctxmod2", "--text", "x")
        tp2 = (memp / "projects" / "ctxmod2.md").read_text(encoding="utf-8")
        ok &= check("lang: config Indonesia -> auto-init kerangka Indonesia",
                    tp2.startswith("# Konteks module ctxmod2") and "## Jurnal <!-- psm:jurnal -->" in tp2)
        ok &= check("lang: --lang menang atas config",
                    run("init", "--memory-dir", str(memp), "--module", "ctxmod3", "--lang", "English")
                    .returncode == 0
                    and (memp / "projects" / "ctxmod3.md").read_text(encoding="utf-8")
                    .startswith("# Module context"))

        # 22 — judul diterjemahkan tangan: ID penanda yang dipakai, bukan judulnya
        p8 = memp / "projects" / "ctxmod.md"
        p8.write_text(p8.read_text(encoding="utf-8").replace(
            "## Journal <!-- psm:jurnal -->", "## Bitácora <!-- psm:jurnal -->"), encoding="utf-8")
        r = run("note", *addrp, "--text", "tras traducir", "--by", "t")
        t8 = p8.read_text(encoding="utf-8")
        ok &= check("lang: judul terjemahan tetap dikenali lewat ID (tanpa seksi ganda)",
                    r.returncode == 0 and t8.count("psm:jurnal") == 1
                    and "## Bitácora <!-- psm:jurnal -->" in t8
                    and t8.split("psm:jurnal -->")[1].split("## ")[0].rstrip().endswith("tras traducir"))

        # 23 — artefak lama (judul Indonesia, tanpa penanda) dikenali & diberi penanda
        legacy = memp / "projects" / "legacy.md"
        legacy.write_text("# Konteks module legacy\n\nDiseed 2026-01-01 dari x.\n\n"
                          "## Konvensi module\nprosa lama\n\n## Keputusan\n\n"
                          "## Fakta terkonsiliasi\n\n## Jurnal\n- lama\n\n## Ringkasan\n",
                          encoding="utf-8")
        r = run("note", "--path", str(legacy), "--text", "baru", "--by", "t")
        tl = legacy.read_text(encoding="utf-8")
        ok &= check("lang: artefak lama dikenali, diberi penanda, prosa utuh",
                    r.returncode == 0 and json.loads(r.stdout)["journal"] == 2
                    and "## Jurnal <!-- psm:jurnal -->" in tl and tl.count("psm:jurnal") == 1
                    and "## Konvensi module <!-- psm:konvensi -->\nprosa lama" in tl
                    and "Diperbarui " in tl)  # config proj kini Indonesia (tes 21)

    ok &= multistore_cases()
    print("semua lolos" if ok else "ADA YANG GAGAL")
    return 0 if ok else 1


def ctx_doc(keputusan, other=""):
    """Artefak berpenanda dengan isi seksi keputusan tertentu (dan seksi lain opsional)."""
    return ("# Konteks module ms\n\nDiseed 2026-01-01 dari x.\n\n"
            "## Konvensi module <!-- psm:konvensi -->\n" + other + "\n"
            "## Keputusan <!-- psm:keputusan -->\n" + keputusan + "\n"
            "## Fakta terkonsiliasi <!-- psm:fakta -->\n\n## Jurnal <!-- psm:jurnal -->\n")


def multistore_cases():
    """Subcommand multistore: aturan baca *Keputusan* (psm-develop/references/multistore.md)."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "projects" / "ms.md"
        path.parent.mkdir(parents=True)

        def ms(keputusan=None, other="", today="2026-06-15", raw=None):
            if raw is not None:
                path.write_text(raw, encoding="utf-8")
            elif keputusan is not None:
                path.write_text(ctx_doc(keputusan, other), encoding="utf-8")
            r = run("multistore", "--path", str(path), "--today", today)
            return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else {})

        code, o = ms()
        ok &= check("multistore: file tak ada -> none, exists false, rc=0",
                    code == 0 and o["value"] == "none" and o["exists"] is False
                    and o["line"] is None and o["malformed"] == [])
        code, o = ms(raw="# Konteks module ms\n\n## Konvensi module <!-- psm:konvensi -->\n"
                         "- 2026-01-01 — multistore=ya: di luar seksi\n")
        ok &= check("multistore: seksi keputusan tak ada -> none (baris di seksi lain tak dihitung)",
                    code == 0 and o["value"] == "none" and o["exists"] is True)
        a = "- 2026-02-01 — multistore=ya: toko kedua dibuka"
        b = "- 2026-03-01 — multistore=tidak: toko kedua ditutup"
        code, o = ms(b + "\n" + a + "\n")
        ok &= check("multistore: tanggal terbaru menang walau bukan baris terakhir",
                    o["value"] == "tidak" and o["line"] == b and o["date"] == "2026-03-01")
        c = "- 2026-03-01 — multistore=ya: dibuka lagi hari yang sama"
        code, o = ms(b + "\n" + c + "\n")
        ok &= check("multistore: tanggal sama -> baris terakhir", o["value"] == "ya" and o["line"] == c)
        f = "- 2026-07-01 — multistore=ya: rencana bulan depan"
        code, o = ms(a + "\n" + f + "\n")
        ok &= check("multistore: tanggal setelah hari ini diabaikan, dilaporkan di future",
                    o["value"] == "ya" and o["line"] == a and o["future"] == [f])
        code, o = ms(f + "\n")
        ok &= check("multistore: hanya baris masa depan -> none", o["value"] == "none" and o["future"] == [f])
        code, o = ms(a + "\n", today="2026-02-01")
        ok &= check("multistore: tanggal = hari ini dihitung", o["value"] == "ya")
        near = ["- 2026-04-01 - multistore=tidak: tanda hubung biasa",
                "- 2026-04-01 — multistore=Ya: huruf besar",
                "- 2026-04-01 — multistore=yes: bahasa Inggris",
                "- 2026-04-01 — multistore = tidak: spasi di sekitar =",
                "- 2026-04-01 — multistore=tidak:",
                "- 2026-13-40 — multistore=tidak: tanggal mustahil",
                "* 2026-04-01 — multistore=tidak: bullet bintang",
                "- 2026-04-01 — Multistore: tidak (pakai titik dua)"]
        prose = "- 2026-04-01 — tabel log global, multistore tak relevan di sini: alasan"
        code, o = ms("\n".join([a, *near, prose]) + "\n")
        ok &= check("multistore: baris mirip tak dihitung, dilaporkan di malformed (prosa biasa tidak)",
                    o["value"] == "ya" and o["line"] == a and o["malformed"] == near)
        code, o = ms("\n".join(near) + "\n")
        ok &= check("multistore: hanya baris rusak -> none + malformed", o["value"] == "none"
                    and len(o["malformed"]) == len(near))
        legacy = ("# Konteks module ms\n\n## Keputusan\n" + a + "\n\n## Jurnal\n- (note) x\n")
        code, o = ms(raw=legacy)
        ok &= check("multistore: artefak lama tanpa penanda dikenali dari judul bawaan", o["value"] == "ya")
        r = run("multistore", "--path", str(path), "--today", "15-06-2026")
        ok &= check("multistore: --today rusak -> rc=2", r.returncode == 2)
        mem = Path(td)
        r = run("multistore", "--memory-dir", str(mem), "--module", "ms", "--today", "2026-06-15")
        ok &= check("multistore: alamat --memory-dir/--module sama dengan --path",
                    r.returncode == 0 and json.loads(r.stdout)["module"] == "ms")
        before = path.read_text(encoding="utf-8")
        run("multistore", "--path", str(path))
        ok &= check("multistore: read-only (file tak berubah)", path.read_text(encoding="utf-8") == before)
        ok &= check("multistore: --help subcommand memuat aturan baca",
                    "multistore=<ya|tidak>: <alasan>" in run("multistore", "--help").stdout)
    ok &= multistore_effective_cases()
    ok &= multistore_all_and_set_cases()
    ok &= merge_cases()
    return ok


def multistore_all_and_set_cases():
    """Ikhtisar semua module (--all) dan penulis baris keputusan (multistore-set)."""
    ok = True
    day = "2026-06-15"
    ya = "- 2026-02-01 \u2014 multistore=ya: toko kedua dibuka"
    with tempfile.TemporaryDirectory() as td:
        mem = Path(td) / "mem"
        (mem / "projects").mkdir(parents=True)
        (mem / "projects" / "lama.md").write_text(ctx_doc(ya), encoding="utf-8")
        (mem / "projects" / "kosong.md").write_text(ctx_doc(""), encoding="utf-8")
        (mem / "projects" / "rusak.md").write_text(ctx_doc("- 2026-02-01 - multistore=Ya: salah bentuk"),
                                                    encoding="utf-8")
        (mem / "projects" / "_prefs.md").write_text(ctx_doc(ya), encoding="utf-8")
        r = run("multistore", "--memory-dir", str(mem), "--all", "--default", "tidak", "--today", day)
        o = json.loads(r.stdout) if r.stdout.strip() else {}
        by = {m["module"]: m for m in o.get("modules", [])}
        ok &= check("--all: tiap module dengan nilai efektifnya; file berawalan _ dilewati",
                    r.returncode == 0 and sorted(by) == ["kosong", "lama", "rusak"]
                    and by["lama"]["effective"] == "ya" and by["lama"]["source"] == "keputusan"
                    and by["kosong"]["effective"] == "tidak" and by["kosong"]["source"] == "default")
        ok &= check("--all: module yang berbeda dari default dan yang barisnya salah bentuk didaftar",
                    o.get("differs_from_default") == ["lama"] and o.get("malformed") == ["rusak"]
                    and o.get("default") == "tidak" and o.get("default_source") == "argument")
        r = run("multistore", "--memory-dir", str(mem), "--all", "--module", "lama")
        ok &= check("--all bersama --module -> rc=2", r.returncode == 2)
        r = run("multistore", "--path", str(mem / "projects" / "lama.md"), "--all")
        ok &= check("--all bersama --path -> rc=2", r.returncode == 2)
        r = run("multistore", "--memory-dir", str(Path(td) / "tak-ada"), "--all", "--default", "tidak")
        ok &= check("--all: folder KB belum ada -> daftar kosong, rc=0",
                    r.returncode == 0 and json.loads(r.stdout)["modules"] == [])

        def setv(module, value, reason, *extra):
            r = run("multistore-set", "--memory-dir", str(mem), "--module", module, "--value", value,
                    "--reason", reason, "--today", day, "--lang", "Indonesia", *extra)
            return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else {}), r.stderr

        def effective(module):
            r = run("multistore", "--memory-dir", str(mem), "--module", module, "--default", "ya", "--today", day)
            return json.loads(r.stdout)

        lama = mem / "projects" / "lama.md"
        code, o, _ = setv("lama", "tidak", "toko kedua\n ditutup", "--by", "psm-develop")
        text = lama.read_text(encoding="utf-8")
        want = f"- {day} \u2014 multistore=tidak: toko kedua ditutup"
        ok &= check("multistore-set: baris baru ditambahkan terakhir, baris lama utuh, alasan satu baris",
                    code == 0 and o["written"] is True and o["line"] == want and o["previous"] == "ya"
                    and ya in text and text.index(ya) < text.index(want)
                    and text.index(want) < text.index("psm:fakta"))
        e = effective("lama")
        ok &= check("multistore-set: baris yang ditulis dibaca kembali sebagai keputusan terbaru",
                    e["value"] == "tidak" and e["line"] == want and e["malformed"] == [])
        code, o, _ = setv("lama", "tidak", "alasan lain")
        ok &= check("multistore-set: nilai sama dengan keputusan terbaru -> tak ada yang ditulis",
                    code == 0 and o["written"] is False and lama.read_text(encoding="utf-8") == text)
        code, o, _ = setv("lama", "tidak", "alasan baru dari Budi", "--even-if-same")
        ok &= check("multistore-set --even-if-same: baris beralasan baru ditambahkan",
                    code == 0 and o["written"] is True
                    and lama.read_text(encoding="utf-8").count("multistore=tidak") == 2)
        code, o, _ = setv("lama", "ya", "dibuka lagi")
        ok &= check("multistore-set: tanggal sama -> baris terakhir menang",
                    code == 0 and effective("lama")["value"] == "ya")
        code, o, _ = setv("baru", "ya", "module baru multi toko")
        ok &= check("multistore-set: artefak belum ada -> dibuat, keputusan terbaca",
                    code == 0 and o["written"] is True and o["previous"] == "none"
                    and effective("baru")["value"] == "ya")
        code, o, _ = setv("rusak", "tidak", "diputuskan ulang")
        ok &= check("multistore-set: baris salah bentuk dibiarkan dan dilaporkan",
                    code == 0 and o["written"] is True and len(o["malformed"]) == 1
                    and "multistore=Ya: salah bentuk" in (mem / "projects" / "rusak.md").read_text(encoding="utf-8")
                    and effective("rusak")["value"] == "tidak")
        code, _, err = setv("lama", "tidak", "   ")
        ok &= check("multistore-set: alasan kosong -> rc=2, tak menulis", code == 2 and "--reason" in err)
        r = run("multistore-set", "--memory-dir", str(mem), "--module", "lama", "--value", "mungkin", "--reason", "x")
        ok &= check("multistore-set: nilai selain ya/tidak -> rc=2", r.returncode == 2)
        r = run("multistore-set", "--memory-dir", str(mem), "--module", "lama", "--value", "ya", "--reason", "x",
                "--today", "15-06-2026")
        ok &= check("multistore-set: --today tak sah -> rc=2", r.returncode == 2)
    return ok


def merge_cases():
    """Gabung tiga arah artefak konteks dua branch (kerja paralel)."""
    ok = True

    def doc(keputusan=(), fakta=(), jurnal=(), konvensi=("_petunjuk_",)):
        return ("# Konteks module ms\n\nDiseed 2026-01-01 dari x.\n\n"
                "## Konvensi module <!-- psm:konvensi -->\n" + "\n".join(konvensi) + "\n\n"
                "## Keputusan <!-- psm:keputusan -->\n" + "\n".join(keputusan) + "\n\n"
                "## Fakta terkonsiliasi <!-- psm:fakta -->\n" + "\n".join(fakta) + "\n\n"
                "## Jurnal <!-- psm:jurnal -->\n" + "\n".join(jurnal) + "\n")

    def fact(key, status="live", sejak="2026-01-01", oleh="psm-develop"):
        return f"- Fakta: kind=file key={key} status={status} sejak={sejak} oleh={oleh}"

    def merge(td, base, ours, theirs):
        paths = {}
        for name, text in (("base", base), ("ours", ours), ("theirs", theirs)):
            if text is not None:
                paths[name] = Path(td) / f"{name}.md"
                paths[name].write_text(text, encoding="utf-8")
        out = Path(td) / "out.md"
        r = run("merge", "--base", str(paths["base"]) if "base" in paths else "-",
                "--ours", str(paths["ours"]), "--theirs", str(paths["theirs"]), "-o", str(out))
        return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else {}), \
            (out.read_text(encoding="utf-8") if out.exists() else ""), r.stderr

    d1 = "- 2026-01-05 \u2014 pakai tabel log: audit"
    with tempfile.TemporaryDirectory() as td:
        base = doc(keputusan=[d1], fakta=[fact("a.php"), fact("lama.php")], jurnal=["- (note) awal"])
        ours = doc(keputusan=[d1, "- 2026-02-01 \u2014 QR di sisi klien: nol dependensi"],
                   fakta=[fact("a.php"), fact("lama.php"), fact("qr.php", sejak="2026-02-01")],
                   jurnal=["- (note) awal", "- (event by psm-develop) QR selesai"])
        theirs = doc(keputusan=[d1, "- 2026-02-02 \u2014 pengingat lewat cron: tanpa antrean"],
                     fakta=[fact("a.php", status="retired", sejak="2026-02-02"), fact("cron.php", sejak="2026-02-02")],
                     jurnal=["- (note) awal", "- (event by psm-develop) pengingat selesai"])
        code, rep, text, _ = merge(td, base, ours, theirs)
        ok &= check("merge: jurnal dan keputusan kedua sisi dipertahankan, sisi kita dulu",
                    code == 0 and rep["ok"] and text.index("QR selesai") < text.index("pengingat selesai")
                    and text.count("- (note) awal") == 1 and "QR di sisi klien" in text
                    and "pengingat lewat cron" in text and text.count(d1) == 1)
        ok &= check("merge: fakta per kunci — baru di tiap sisi masuk, ubahan satu sisi dipakai, "
                    "yang dihapus satu sisi hilang",
                    fact("qr.php", sejak="2026-02-01") in text and fact("cron.php", sejak="2026-02-02") in text
                    and fact("a.php", status="retired", sejak="2026-02-02") in text
                    and "key=a.php status=live" not in text and "lama.php" not in text
                    and rep["fact_conflicts"] == [])
        r = run("reconcile", "--path", str(Path(td) / "out.md"), "--inventory", "-",
                stdin=json.dumps({"files": ["a.php", "qr.php", "cron.php"]}))
        ok &= check("merge: hasilnya tetap artefak yang terbaca skrip (reconcile jalan)", r.returncode in (0, 1)
                    and r.stdout.strip().startswith("{"))

        ours2 = doc(fakta=[fact("x.php", status="planned", sejak="2026-02-01")])
        theirs2 = doc(fakta=[fact("x.php", status="live", sejak="2026-02-03")])
        code, rep, text, _ = merge(td, doc(), ours2, theirs2)
        ok &= check("merge: fakta sama diubah beda di dua sisi -> 'sejak' terbaru menang dan dilaporkan",
                    code == 0 and len(rep["fact_conflicts"]) == 1 and "status=live sejak=2026-02-03" in text
                    and "status=planned" not in text)

        ya = "- 2026-02-01 \u2014 multistore=ya: toko kedua"
        tidak = "- 2026-02-01 \u2014 multistore=tidak: satu toko saja"
        code, rep, text, _ = merge(td, doc(), doc(keputusan=[ya]), doc(keputusan=[tidak]))
        ok &= check("merge: dua sisi menulis nilai multistore berbeda -> rc=1, kedua baris tetap ada",
                    code == 1 and rep["multistore_conflict"] is True and ya in text and tidak in text)
        code, rep, text, _ = merge(td, doc(), doc(keputusan=[ya]), doc(keputusan=[ya]))
        ok &= check("merge: dua sisi menulis baris multistore yang sama -> bersih, satu baris",
                    code == 0 and rep["multistore_conflict"] is False and text.count(ya) == 1)
        code, rep, text, _ = merge(td, doc(keputusan=[ya]), doc(keputusan=[ya]), doc(keputusan=[ya, tidak]))
        ok &= check("merge: hanya satu sisi mengubah nilai multistore -> bersih, nilai itu berlaku",
                    code == 0 and rep["multistore"] == "tidak")

        code, rep, text, _ = merge(td, doc(), doc(konvensi=["_petunjuk_", "Prefix tabel: bw_"]),
                                   doc(konvensi=["_petunjuk_", "Namespace: Bw\\Module"]))
        ok &= check("merge: prosa diubah dua sisi -> kedua baris ada, seksinya dilaporkan",
                    code == 0 and "Prefix tabel: bw_" in text and "Namespace: Bw" in text
                    and rep["prose_merged"] == ["konvensi"])
        code, rep, text, _ = merge(td, doc(keputusan=[ya]), doc(keputusan=[ya]), doc(keputusan=[ya, tidak]))
        ok &= check("merge: satu sisi saja memutuskan dan nilai bergeser -> multistore_one_sided",
                    code == 0 and rep["multistore_one_sided"] is True)
        code, rep, text, _ = merge(td, doc(), doc(keputusan=[ya, tidak]), doc(keputusan=[tidak, ya]))
        ok &= check("merge: nilai TERAKHIR tiap sisi yang dibandingkan (ya,tidak vs tidak,ya) -> konflik",
                    code == 1 and rep["multistore_conflict"] is True)
        code, rep, text, _ = merge(td, doc(), doc(keputusan=[ya, tidak]), doc(keputusan=[tidak]))
        ok &= check("merge: nilai terakhir kedua sisi sama -> bersih",
                    code == 0 and rep["multistore_conflict"] is False and rep["multistore_one_sided"] is False)

        ready = "- (event by psm-validate) validate: ready"
        code, rep, text, _ = merge(td, doc(jurnal=["- (note) awal", ready]),
                                   doc(jurnal=["- (note) awal", ready, "- (event) QR", ready]),
                                   doc(jurnal=["- (note) awal", ready, "- (event) PDF", ready, "- (event) PDF revisi", ready]))
        ok &= check("merge: entri jurnal yang berulang tak hilang",
                    code == 0 and text.count(ready) == 4 and text.count("- (note) awal") == 1
                    and text.index("- (event) QR") < text.index("- (event) PDF") < text.index("PDF revisi"))
        fence_o = ["_petunjuk_", "Service kita:", "```php", "$a = new QrService();", "```"]
        fence_t = ["_petunjuk_", "Service mereka:", "```php", "$b = new PdfService();", "```"]
        code, rep, text, _ = merge(td, doc(), doc(konvensi=fence_o), doc(konvensi=fence_t))
        ok &= check("merge: blok kode kedua sisi utuh (pagar tak hilang)",
                    code == 0 and text.count("```php") == 2 and text.count("```") == 4
                    and "Service mereka:\n```php\n$b = new PdfService();\n```" in text)
        same = ["_petunjuk_", "Prefix tabel: bw_"]
        code, rep, text, _ = merge(td, doc(), doc(konvensi=same), doc(konvensi=same + ["Namespace: Bw"]))
        ok &= check("merge: blok yang ditambahkan kedua sisi persis sama masuk sekali",
                    code == 0 and text.count("Prefix tabel: bw_") == 1 and "Namespace: Bw" in text)
        code, rep, text, _ = merge(td, doc(fakta=[fact("a.php")]), doc(),
                                   doc(fakta=[fact("a.php", status="retired", sejak="2026-03-01")]))
        ok &= check("merge: fakta dihapus satu sisi dan diubah sisi lain -> dipertahankan dan dilaporkan",
                    code == 0 and "status=retired" in text and len(rep["fact_conflicts"]) == 1
                    and "dihapus" in rep["fact_conflicts"][0]["why"])
        r = run("merge", "--base", "-", "--ours", str(Path(td) / "ours.md"), "--theirs",
                str(Path(td) / "theirs.md"), "-o", str(Path(td) / "tak-ada" / "out.md"))
        ok &= check("merge: folder keluaran tak ada -> rc=2, bukan traceback",
                    r.returncode == 2 and "Traceback" not in r.stderr)

        code, rep, text, _ = merge(td, None, doc(jurnal=["- (note) kita"]), doc(jurnal=["- (note) mereka"]))
        ok &= check("merge: tanpa dasar (file dibuat di dua branch) -> gabungan keduanya",
                    code == 0 and "- (note) kita" in text and "- (note) mereka" in text)
        (Path(td) / "bukan.md").write_text("bukan artefak\n", encoding="utf-8")
        r = run("merge", "--base", "-", "--ours", str(Path(td) / "bukan.md"),
                "--theirs", str(Path(td) / "theirs.md"), "-o", str(Path(td) / "o2.md"))
        ok &= check("merge: masukan bukan artefak -> rc=2, tak menulis",
                    r.returncode == 2 and not (Path(td) / "o2.md").exists())
    return ok


def multistore_effective_cases():
    """Nilai efektif dihitung skrip: keputusan module, kalau tak ada default project."""
    ok = True
    ya = "- 2026-02-01 \u2014 multistore=ya: toko kedua dibuka"

    def ms(path, *extra):
        r = run("multistore", "--path", str(path), "--today", "2026-06-15", *extra)
        return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else {}), r.stderr

    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "projects" / "ms.md"
        path.parent.mkdir(parents=True)
        code, o, _ = ms(path)
        ok &= check("efektif: tanpa file, tanpa resolver -> default bawaan tidak",
                    code == 0 and o["value"] == "none" and o["effective"] == "tidak" and o["source"] == "default"
                    and o["default_source"] == "shipped" and o["differs_from_default"] is False)
        code, o, _ = ms(path, "--default", "ya")
        ok &= check("efektif: tanpa keputusan -> --default dipakai",
                    code == 0 and o["effective"] == "ya" and o["source"] == "default" and o["default_source"] == "argument")
        path.write_text(ctx_doc(ya), encoding="utf-8")
        code, o, _ = ms(path, "--default", "tidak")
        ok &= check("efektif: keputusan module menang atas default dan perbedaannya ditandai",
                    code == 0 and o["effective"] == "ya" and o["source"] == "keputusan" and o["default"] == "tidak"
                    and o["differs_from_default"] is True)
        code, o, _ = ms(path, "--default", "ya")
        ok &= check("efektif: keputusan sama dengan default -> tak ditandai berbeda",
                    o["effective"] == "ya" and o["differs_from_default"] is False)
        r = run("multistore", "--path", str(path), "--default", "mungkin")
        ok &= check("efektif: --default selain ya/tidak -> rc=2", r.returncode == 2)

    def project(td, resolver_body):
        root = Path(td)
        scripts = root / "_bmad" / "psm" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "resolve-psm-config.py").write_text(resolver_body, encoding="utf-8")
        path = root / "_bmad" / "psm" / "memory" / "projects" / "ms.md"
        path.parent.mkdir(parents=True)
        return path

    with tempfile.TemporaryDirectory() as td:
        path = project(td, "import sys\nassert sys.argv[-2:] == ['--key', 'psm_multistore_default']\nprint('ya')\n")
        code, o, _ = ms(path)
        ok &= check("efektif: default dibaca dari resolver config psm project",
                    code == 0 and o["default"] == "ya" and o["default_source"] == "config" and o["effective"] == "ya")
        r = run("multistore", "--memory-dir", str(path.parent.parent), "--module", "ms", "--today", "2026-06-15")
        ok &= check("efektif: alamat --memory-dir menemukan resolver yang sama",
                    r.returncode == 0 and json.loads(r.stdout)["default_source"] == "config")
    for name, body in (("resolver gagal", "import sys\nprint('config lama belum dipindah', file=sys.stderr)\nsys.exit(1)\n"),
                       ("resolver mengembalikan nilai asing", "print('barangkali')\n")):
        with tempfile.TemporaryDirectory() as td:
            path = project(td, body)
            path.write_text(ctx_doc(ya), encoding="utf-8")
            code, o, err = ms(path)
            ok &= check(f"efektif: {name} -> rc=1, tanpa JSON, sebabnya di stderr (tak diam-diam 'tidak')",
                        code == 1 and o == {} and "nilai efektif tak diketahui" in err)
            code, o, _ = ms(path, "--default", "tidak")
            ok &= check(f"efektif: {name}, --default diberikan -> resolver tak dipanggil",
                        code == 0 and o["effective"] == "ya")
    return ok


def test_suite():
    """Gerbang pytest: main() mengembalikan 1 bila ada check() yang gagal."""
    return main() == 0


if __name__ == "__main__":
    sys.exit(main())
