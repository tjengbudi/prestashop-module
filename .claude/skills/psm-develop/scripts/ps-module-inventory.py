#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Inventaris struktur module PrestaShop existing -> JSON compact, plus validasi rencana.

Deterministik: emit fakta struktur yang dibutuhkan untuk merancang penambahan
fungsi dengan aman, sehingga model tak perlu mem-parse PHP mentah tiap run:
- hook yang sudah terdaftar (registerHook + method hookXxx)
- ObjectModel + nama tabel ($definition['table'], dicari di body class masing-masing)
- controller (front/admin — legacy ModuleAdmin/FrontController + Symfony
  FrameworkBundleAdminController/PrestaShopAdminController)
- daftar file
- versi module & keberadaan folder upgrade/
- looks_like_module: ada .php DAN minimal satu sinyal struktur (versi/hook/
  ObjectModel/controller) — dipakai Gerbang target di SKILL.md
- detection: "direct-parent-only" — class dikenali hanya dari parent langsung;
  inheritance tak langsung (extends subclass konkret) tak terdeteksi

Empat mode:
- default: emit JSON inventaris (peta titik sisip aman).
- --validate-plan <plan.json>: cocokkan item rencana dengan inventaris dan emit
  mismatch deterministik per item (set/list-membership yang punya satu jawaban
  benar per input) — hook direncanakan sudah ada di registered_hooks; titik sisip
  file tak ada; ObjectModel diubah tanpa folder upgrade/. Item ber-status
  'diterapkan' dilewati (hook-nya terdaftar karena item itu sendiri). Penilaian bermaksud
  (apakah $definition yang diubah sedang terpakai) tetap urusan model, bukan skrip.
- --reconcile <plan.json>: saat resume, cek item ber-status 'diterapkan' yang
  buktinya hilang dari inventaris (drift, mis. Budi git-revert) — inversi
  validate-plan. Keputusan atas drift (koreksi status/tanya Budi) tetap milik model.
- --pair-check: cek drift antar pasangan artefak rencana di <module-path>
  (.psm-develop-plan.md vs .json) lewat marker 'Status:' per fungsi di .md —
  json hilang/invalid, .md tanpa marker, status beda, item hilang di salah satu
  sisi. Tak butuh inventaris. Keputusan atas drift tetap milik model.

Skema kanonik pasangan artefak (kontrak bersama psm-plan/psm-develop) ada di
PLAN_SCHEMA / epilog --help; SKILL.md kedua skill hanya menunjuk ke sini.
"""
import argparse
import json
import re
import sys
from pathlib import Path

SKIP_DIRS = {"vendor", "node_modules", ".git"}

PLAN_MD = ".psm-develop-plan.md"
PLAN_JSON = ".psm-develop-plan.json"

PLAN_SCHEMA = """\
Skema kanonik <module-path>/.psm-develop-plan.json (kontrak bersama psm-plan/psm-develop):
  {"items": [{"function": str, "status": str, "add_hooks": [str],
              "insert_files": [str], "create_files": [str], "add_tables": [str],
              "add_classes": [str], "changes_objectmodel": bool}]}
  status: 'direncanakan' saat direncanakan (psm-plan); 'diterapkan' setelah apply
  (psm-develop) — --reconcile hanya memeriksa item 'diterapkan'/'applied'.
  insert_files: file yang SUDAH ADA dan disisipi (--validate-plan menuntutnya ada).
  create_files: file yang DIBUAT fungsi ini — skrip upgrade, class, template, spec (path
  relatif module). Tak dituntut ada sebelum apply; --reconcile menuntutnya ada sesudah
  'diterapkan', dan cek kerja paralel (ps-parallel.py check) memakainya untuk melihat dua
  sesi yang membuat file bernama sama.

Marker pasangan di <module-path>/.psm-develop-plan.md (dibaca --pair-check):
tiap fungsi adalah seksi '## <function>' yang memuat baris 'Status: <status>';
<function> harus sama persis dengan field 'function' di .json.
"""


def iter_php(module_dir):
    for p in module_dir.rglob("*.php"):
        if not any(part in SKIP_DIRS for part in p.relative_to(module_dir).parts):
            yield p


def build_inventory(module_dir):
    registered_hooks = set()       # dari registerHook('x')
    implemented_hooks = set()       # dari method hookX()
    object_models = []              # {class, table, file}
    controllers = []                # {type, class, file}
    tables = set()                  # nama tabel dari CREATE TABLE (juga tanpa ObjectModel)
    table_refs = []                 # (ref, rel) — nama tabel via konstanta kelas, diselesaikan belakangan
    class_consts = {}               # ClassName -> {CONST: literal} — pemecah 'Foo::TABLE'
    file_consts = {}                # rel file -> {CONST: literal} — pemecah 'self::TABLE'
    declared = set()                # class/trait/interface/enum yang dideklarasikan
    module_class = None             # class utama module, dari file <module>.php
    module_version = None
    php_count = 0
    # class utama = class di file <module>.php yang turun dari *Module*; tanpa gaya
    # bukti untuknya, klaim 'Fakta: kind=class key=<Module>' jadi drift palsu
    main_php = module_dir.name + ".php"

    ADMIN_PARENTS = ("ModuleAdminController", "FrameworkBundleAdminController",
                     "PrestaShopAdminController")

    reg_re = re.compile(r"registerHook\(\s*['\"]([A-Za-z0-9_]+)['\"]", re.IGNORECASE)
    hookm_re = re.compile(r"function\s+hook([A-Za-z0-9_]+)\s*\(")
    table_re = re.compile(r"['\"]table['\"]\s*=>\s*['\"]([A-Za-z0-9_]+)['\"]")
    class_re = re.compile(r"class\s+([A-Za-z0-9_]+)\s+extends\s+([A-Za-z0-9_\\]+)")
    # SEMUA tipe yang dideklarasikan (class tanpa extends, abstract/final, trait, interface,
    # enum) — bukti keberadaan untuk reconcile `add_classes`. class_re di atas hanya melihat
    # `class X extends Y` (dipakai menggolongkan ObjectModel/controller), jadi trait/interface/
    # class mandiri dulu jadi class_missing palsu (iqitelementor 2026-12-15). Berjangkar awal
    # baris: `new class`, `Foo::class`, dan baris docblock `* class X` tak ikut.
    decl_re = re.compile(r"^[ \t]*(?:(?:abstract|final|readonly)[ \t]+)*"
                         r"(?:class|trait|interface|enum)[ \t]+([A-Za-z_][A-Za-z0-9_]*)",
                         re.MULTILINE)
    ver_re = re.compile(r"\$this->version\s*=\s*['\"]([^'\"]+)['\"]")
    # bentuk PrestaShop: 'CREATE TABLE IF NOT EXISTS `' . $prefix . 'bankwire_order` ('
    # — tabel mentah tanpa ObjectModel, yang table_re (deklarasi ObjectModel) tak lihat
    # Nama tabel boleh juga direferensikan lewat konstanta kelas:
    # 'CREATE TABLE IF NOT EXISTS `' . $prefix . CacheRepository::TABLE_COST . '` ('
    # — string konstanta itu sendiri dikumpulkan const_re, lalu direferensikan lewat
    # table_refs (Foo::CONST) atau self::/static::CONST, karena regex ini tak bisa
    # membaca nilai konstanta (mycarrier_rj 2026-12-20: 4 tabel raw-SQL drift palsu).
    create_re = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?"
        # prefix tabel disambung variabel di tengah string: `' . _DB_PREFIX_ . ` —
        # kutip penutup potongan itu ADA saat nama ditulis literal di dalam string
        # (' . $p . 'my_table` (') dan TAK ADA saat nama konstanta PHP
        # (' . $prefix . self::TABLE . '` ('), jadi kutipnya opsional
        r"(?:['\"]\s*\.\s*\$?\w+\s*\.\s*['\"]?)?"
        r"`?\s*((?:(?:[A-Za-z_][A-Za-z0-9_]*)::[A-Za-z_][A-Za-z0-9_]*|[A-Za-z0-9_]{2,}))"
        # nama konstanta ditutup potongan string yang boleh belum tertutup di baris ini
        # (` . CarrierMap::TABLE . '` (\n  id INT ...) — cukup kutip pembukanya saja
        r"(?:\s*\.\s*['\"][^'\"]*)?`{0,1}\s*\(",
        re.IGNORECASE)
    # const NAME = 'literal', dengan modifier visibility/final di depannya — hanya nilai
    # bergaya identifier/nama tabel yang dikumpulkan; nilai lain tak pernah dipakai resolve
    const_re = re.compile(
        r"^[ \t]*(?:(?:public|protected|private|final)[ \t]+)*const[ \t]+([A-Za-z_][A-Za-z0-9_]*)"
        r"[ \t]*=[ \t]*['\"]([A-Za-z_][A-Za-z0-9_]{1,})['\"]",
        re.MULTILINE)

    for f in iter_php(module_dir):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        php_count += 1
        rel = str(f.relative_to(module_dir))
        for m in reg_re.finditer(text):
            registered_hooks.add(m.group(1))
        for m in hookm_re.finditer(text):
            implemented_hooks.add("hook" + m.group(1))
        consts = dict(const_re.findall(text))
        if consts:
            file_consts[rel] = consts
            for m in decl_re.finditer(text):
                class_consts.setdefault(m.group(1), {}).update(consts)
        for m in create_re.finditer(text):
            name = m.group(1)
            if "::" in name:
                table_refs.append((name, rel))
            else:
                tables.add(name)
        if module_version is None:
            vm = ver_re.search(text)
            if vm:
                module_version = vm.group(1)
        declared.update(m.group(1) for m in decl_re.finditer(text))
        class_matches = list(class_re.finditer(text))
        for i, cm in enumerate(class_matches):
            cls, parent = cm.group(1), cm.group(2).lstrip("\\")
            if module_class is None and rel == main_php and "Module" in parent:
                module_class = cls
            if "ObjectModel" in parent:
                # cari 'table' hanya di body class ini (sampai class berikutnya),
                # bukan file-wide — file multi-class tak boleh saling menular tabel
                region = text[cm.end():class_matches[i + 1].start()] if i + 1 < len(class_matches) else text[cm.end():]
                tm = table_re.search(region)
                object_models.append({"class": cls, "table": tm.group(1) if tm else None, "file": rel})
            elif "ModuleFrontController" in parent:
                controllers.append({"type": "front", "class": cls, "file": rel})
            elif any(a in parent for a in ADMIN_PARENTS):
                controllers.append({"type": "admin", "class": cls, "file": rel})

    # selesaikan nama tabel yang direferensikan lewat konstanta; nilai konstanta yang
    # tak terbiar (konstanta computed / kelas di luar folder) dilewati, bukan ditebak
    for ref, rel in table_refs:
        owner, _, const = ref.rpartition("::")
        if owner.lower() in ("self", "static", "parent"):
            src = file_consts.get(rel)
        else:
            src = class_consts.get(owner)
        val = (src or {}).get(const)
        if val:
            tables.add(val)

    file_list = sorted(str(p.relative_to(module_dir)) for p in module_dir.rglob("*")
                       if p.is_file() and not any(d in p.relative_to(module_dir).parts for d in SKIP_DIRS))

    return {
        "module": module_dir.name,
        "module_path": str(module_dir),
        "module_version": module_version,
        "registered_hooks": sorted(registered_hooks),
        "implemented_hooks": sorted(implemented_hooks),
        "object_models": object_models,
        "controllers": controllers,
        "tables": sorted(tables),
        "module_class": module_class,
        "declared_classes": sorted(declared),
        "has_upgrade_dir": (module_dir / "upgrade").is_dir(),
        "file_count": len(file_list),
        "files": file_list,
        # aturan pasti Gerbang target: ada .php DAN minimal satu sinyal struktur
        "looks_like_module": php_count > 0 and bool(
            module_version or registered_hooks or implemented_hooks or object_models or controllers),
        "detection": "direct-parent-only",
    }


def is_applied(item):
    """Status item rencana = sudah diterapkan (satu definisi untuk validate & reconcile)."""
    return str(item.get("status", "")).strip().lower() in ("diterapkan", "applied")


def validate_plan(inv, plan):
    """Cocokkan item rencana dengan inventaris; emit mismatch deterministik per item.

    Bentuk plan: {"items": [{"function": str, "add_hooks": [str],
    "insert_files": [str], "changes_objectmodel": bool}]}. Hanya cek yang
    punya satu jawaban benar per input; penilaian bermaksud tetap milik model.

    Item ber-status 'diterapkan'/'applied' DILEWATI: hook-nya terdaftar karena item itu
    sendiri sudah diterapkan, jadi hook_already_registered di sana konflik palsu (iqitelementor
    2026-12-15). Bukti item terapan adalah urusan --reconcile, kebalikannya.
    """
    # nama hook PrestaShop case-insensitive; normalkan agar konsisten dgn reconcile_plan
    registered = {h.lower() for h in inv["registered_hooks"]}
    files = set(inv["files"])
    has_upgrade = inv["has_upgrade_dir"]
    mismatches = []
    for item in plan.get("items", []):
        if is_applied(item):
            continue
        fn = item.get("function", "?")
        for h in item.get("add_hooks", []):
            if h.lower() in registered:
                mismatches.append({"function": fn, "kind": "hook_already_registered",
                                   "detail": f"hook '{h}' sudah ada di registered_hooks"})
        for path in item.get("insert_files", []):
            if path not in files:
                mismatches.append({"function": fn, "kind": "insert_file_missing",
                                   "detail": f"titik sisip '{path}' tak ada di module"})
        if item.get("changes_objectmodel") and not has_upgrade:
            mismatches.append({"function": fn, "kind": "objectmodel_change_without_upgrade",
                               "detail": "mengubah ObjectModel tanpa folder upgrade/ — sediakan upgrade script"})
    return {"module": inv["module"], "ok": not mismatches, "mismatches": mismatches}


def reconcile_plan(inv, plan):
    """Cek drift status 'diterapkan' saat resume: item yang plan klaim sudah
    diterapkan tapi buktinya hilang dari inventaris (mis. Budi git-revert).

    Inversi validate_plan: di sini bukti yang *ada* itu benar; yang *hilang* itu drift.
    Bentuk plan sama; hanya item dengan status 'diterapkan'/'applied' yang dicek.
    """
    # implemented_hooks berprefiks 'hook' (mis. 'hookDisplayHeader'); normalkan ke
    # bentuk bare + lowercase agar cocok dengan add_hooks/registered_hooks (case-insensitive)
    present_hooks = {h.lower() for h in inv["registered_hooks"]}
    present_hooks |= {re.sub(r"^hook", "", h, flags=re.IGNORECASE).lower() for h in inv["implemented_hooks"]}
    files = set(inv["files"])
    tables = {o["table"] for o in inv["object_models"] if o["table"]} | set(inv.get("tables", []))
    classes = {o["class"] for o in inv["object_models"]} | set(inv.get("declared_classes", []))
    classes |= {c["class"] for c in inv.get("controllers", []) if c.get("class")}
    if inv.get("module_class"):
        classes.add(inv["module_class"])
    drift = []
    for item in plan.get("items", []):
        if not is_applied(item):
            continue
        fn = item.get("function", "?")
        for h in item.get("add_hooks", []):
            if h.lower() not in present_hooks:
                drift.append({"function": fn, "kind": "hook_missing",
                              "detail": f"hook '{h}' diklaim diterapkan tapi tak ada di registered/implemented"})
        for path in list(item.get("insert_files") or []) + list(item.get("create_files") or []):
            if path not in files:
                drift.append({"function": fn, "kind": "file_missing",
                              "detail": f"file '{path}' diklaim diterapkan tapi tak ada di module"})
        for t in item.get("add_tables", []):
            if t not in tables:
                drift.append({"function": fn, "kind": "table_missing",
                              "detail": f"tabel/ObjectModel '{t}' diklaim diterapkan tapi tak ada di inventaris"})
        for c in item.get("add_classes", []):
            # key boleh 'Class::member'; yang terbukti di inventaris = kelasnya
            # FQCN (`Vendor\Ns\Foo`) dibandingkan nama pendeknya — inventaris tak melacak namespace
            if c.split("::", 1)[0].rsplit("\\", 1)[-1] not in classes:
                drift.append({"function": fn, "kind": "class_missing",
                              "detail": f"class '{c}' diklaim diterapkan tapi tak ada di inventaris"})
    return {"module": inv["module"], "ok": not drift, "drift": drift}


def parse_md_statuses(md_text):
    """Ambil {function: status} dari marker pasangan di .md: seksi '## <function>'
    yang memuat baris 'Status: <status>' (toleran bullet/bold; H2 saja)."""
    status_re = re.compile(r"^\s*(?:-\s+)?Status\s*:\s*(\S+)", re.IGNORECASE)
    statuses = {}
    current = None
    for line in md_text.splitlines():
        h = re.match(r"^##\s+(.+?)\s*$", line)
        if h:
            current = h.group(1)
            continue
        # bold/italic di sekitar marker tak mengubah makna — buang sebelum match
        m = status_re.match(line.replace("*", ""))
        if m and current is not None and current not in statuses:
            statuses[current] = m.group(1)
    return statuses


def pair_check(module_dir):
    """Cek drift antar pasangan artefak rencana (.md vs .json) di module_dir.

    Deterministik murni: json hilang/invalid, .md hilang, .md tanpa marker
    (format lama), status beda per fungsi, item hilang di salah satu sisi.
    Regenerasi/koreksi tetap kerja model; skrip hanya memvonis drift.
    """
    md_path = module_dir / PLAN_MD
    json_path = module_dir / PLAN_JSON
    issues = []

    def result():
        return {"module": module_dir.name, "ok": not issues, "pair_drift": issues}

    if not md_path.exists() and not json_path.exists():
        return None  # tak ada pasangan sama sekali — error, bukan drift
    if not json_path.exists():
        issues.append({"function": None, "kind": "json_missing",
                       "detail": f"{PLAN_JSON} tak ada — regenerasi dari status terkini {PLAN_MD}"})
        return result()
    try:
        plan = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        issues.append({"function": None, "kind": "json_invalid",
                       "detail": f"gagal baca {PLAN_JSON}: {e}"})
        return result()
    json_statuses = {str(it.get("function", "?")): str(it.get("status", ""))
                     for it in plan.get("items", [])}
    if not md_path.exists():
        issues.append({"function": None, "kind": "md_missing",
                       "detail": f"{PLAN_MD} tak ada padahal {PLAN_JSON} ada"})
        return result()
    md_text = md_path.read_text(encoding="utf-8", errors="replace")
    md_statuses = parse_md_statuses(md_text)
    if not md_statuses and not json_statuses and "<!-- psm:plan-archive -->" in md_text:
        return result()  # siklus lama sudah diarsip (ps-plan-archive.py), belum ada item baru
    if not md_statuses:
        issues.append({"function": None, "kind": "no_markers",
                       "detail": f"tak ada marker 'Status:' per seksi '## <function>' di {PLAN_MD} "
                                 "(format lama?) — backfill marker dari status terkini sebelum mengandalkan pair-check"})
        return result()
    for fn, st in md_statuses.items():
        if fn not in json_statuses:
            issues.append({"function": fn, "kind": "missing_in_json",
                           "detail": f"fungsi '{fn}' ada di .md tapi tak ada di items[] .json"})
        elif st.lower() != json_statuses[fn].lower():
            issues.append({"function": fn, "kind": "status_mismatch",
                           "detail": f"status .md '{st}' != .json '{json_statuses[fn]}'"})
    for fn in json_statuses:
        if fn not in md_statuses:
            issues.append({"function": fn, "kind": "missing_in_md",
                           "detail": f"fungsi '{fn}' ada di .json tapi tak ada seksi '## {fn}' ber-Status di .md"})
    return result()


def main():
    ap = argparse.ArgumentParser(
        description="Inventaris struktur module PrestaShop + validasi/rekonsiliasi/pair-check rencana -> JSON.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=PLAN_SCHEMA)
    ap.add_argument("module_path", help="Path folder module")
    ap.add_argument("-o", "--output", help="Tulis JSON ke file (default stdout)")
    ap.add_argument("--validate-plan", metavar="PLAN.json",
                    help="Cocokkan rencana dengan inventaris, emit mismatch per item (rc=1 bila ada mismatch)")
    ap.add_argument("--reconcile", metavar="PLAN.json",
                    help="Cek drift status 'diterapkan' vs bukti aktual saat resume (rc=1 bila ada drift)")
    ap.add_argument("--pair-check", action="store_true",
                    help=f"Cek drift pasangan {PLAN_MD} vs {PLAN_JSON} di <module-path> via marker 'Status:' (rc=1 bila drift)")
    args = ap.parse_args()

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2

    if args.pair_check:
        result = pair_check(module_dir)
        if result is None:
            print(f"error: tak ada pasangan artefak rencana di {module_dir}", file=sys.stderr)
            return 2
        out = json.dumps(result, indent=2, ensure_ascii=False)
        (Path(args.output).write_text(out, encoding="utf-8") if args.output else print(out))
        return 0 if result["ok"] else 1

    inv = build_inventory(module_dir)

    if args.validate_plan or args.reconcile:
        plan_path = Path(args.validate_plan or args.reconcile)
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"error: gagal baca plan {plan_path}: {e}", file=sys.stderr)
            return 2
        result = validate_plan(inv, plan) if args.validate_plan else reconcile_plan(inv, plan)
        out = json.dumps(result, indent=2, ensure_ascii=False)
        (Path(args.output).write_text(out, encoding="utf-8") if args.output else print(out))
        return 0 if result["ok"] else 1

    out = json.dumps(inv, indent=2, ensure_ascii=False)
    (Path(args.output).write_text(out, encoding="utf-8") if args.output else print(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
