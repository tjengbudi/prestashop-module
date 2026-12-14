#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Kandidat code mati di module PrestaShop -> JSON. Statis, tanpa Docker, hitungan detik.

Yang dicari (KANDIDAT, bukan vonis):
- unused_private_method / unused_method / unused_function — nama tak muncul di mana pun selain
  definisinya (PHP, template, JS, YAML/XML/JSON, termasuk string callback seperti
  `'callback' => 'formatPrice'`)
- unregistered_hook_method — method `hookXxx` yang hook-nya tak pernah disebut sebagai string
  (registerHook, array hook, alias lama `header`/`displayHeader`)
- hook_without_method — hook di registerHook tanpa method `hookXxx` (dan module bukan widget):
  bukan code mati, tapi registrasi tanpa penanganan
- unused_template / unused_asset — .tpl/.twig/.js/.css yang namanya tak dirujuk
- config_write_only — key Configuration yang ditulis/dihapus tapi tak pernah dibaca
- unused_class — class module yang namanya tak dirujuk
- unused_table — tabel yang di-CREATE tapi tak pernah disebut di luar CREATE/DROP

Kenapa hanya kandidat: PrestaShop banyak memanggil secara dinamis — hook lewat nama, controller
lewat URL, override method core, `'callback'` HelperList, include Smarty dari variabel, mail
template lewat nama. Komentar dibuang sebelum menghitung rujukan; string dibiarkan (rujukan
dinamis paling sering berupa string). `confidence`: tinggi (private, write-only), sedang,
rendah (public yang mungkin dipanggil core, path template/aset dinamis). Model memeriksa tiap
kandidat di kode sebelum mengusulkan penghapusan.

Dilewati: vendor/, node_modules/, .git/, tests/, translations/, upgrade/, override/, mails/,
_dev/, file bertitik (.psm-*), index.php pelindung folder, subfolder library bawaan (punya
composer.json/LICENSE sendiri, mis. library/veritrans), dan folder `--exclude`.

Pemakaian:
  uv run scripts/ps-dead-code.py <module-path> [-o out.json] [--include-public] [--exclude lib/x]
Exit: 0 = scan jalan (ada kandidat atau tidak), 2 = bukan folder.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

SKIP_DIRS = {"vendor", "node_modules", ".git", "tests", "test", "translations", "upgrade", "override",
             "mails", "_dev"}
CORPUS_EXT = {".php", ".tpl", ".twig", ".js", ".yml", ".yaml", ".xml", ".json", ".html", ".sql", ".neon"}
FILE_KINDS = {".tpl": "unused_template", ".twig": "unused_template", ".js": "unused_asset", ".css": "unused_asset"}
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CLASS_RE = re.compile(r"^\s*(?:(?:abstract|final)\s+)*(class|trait|interface)\s+(\w+)"
                      r"(?:\s+extends\s+([\w\\]+))?(?:\s+implements\s+([\w\\,\s]+))?", re.MULTILINE)
FUNC_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<mods>(?:(?:public|protected|private|static|final|abstract)\s+)*)"
                     r"function\s+&?\s*(?P<name>\w+)\s*\(", re.MULTILINE)
REGISTER_RE = re.compile(r"registerHook\s*\(", re.IGNORECASE)
STRING_RE = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"")
CONFIG_WRITE_RE = re.compile(r"Configuration::(?:updateValue|updateGlobalValue|deleteByName)\s*\(\s*['\"]([A-Za-z0-9_]+)['\"]")
CREATE_RE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`'\"]?\s*"
                       r"(?:['\"]\s*\.\s*_DB_PREFIX_\s*\.\s*['\"]|_DB_PREFIX_|PREFIX_?|\{prefix\})?(\w+)", re.IGNORECASE)
DYNAMIC_PATH_RE = {".tpl": re.compile(r"\.\s*['\"][\w/]*\.tpl['\"]|\$\w+\s*\.\s*['\"]\.tpl"),
                   ".js": re.compile(r"\.\s*['\"][\w/.-]*\.js['\"]"),
                   ".css": re.compile(r"\.\s*['\"][\w/.-]*\.css['\"]")}

# Method yang dipanggil core lewat konvensi (Module, controller legacy, ObjectModel, widget,
# payment, HelperForm/List). Prefix: display/ajaxProcess/process/init/render.
CORE_CALLED = {
    "install", "uninstall", "enable", "disable", "reset", "getcontent", "upgrade", "postprocess",
    "initcontent", "init", "setmedia", "display", "redirect", "checkaccess", "viewaccess",
    "canonicalredirection", "getlayout", "getcanonicalurl", "gettemplatevarpage", "getbreadcrumblinks",
    "getbreadcrumb", "initheader", "initfooter", "initcursedpage", "initprocess", "initcontent",
    "initmodal", "inittoolbar", "initpageheadertoolbar", "inittoolbartitle", "initprocess",
    "renderwidget", "getwidgetvariables", "add", "update", "delete", "save", "getfields",
    "validatefields", "validatefieldslang", "toggleStatus".lower(), "getwebserviceparameters",
    "isusingnewtranslationsystem", "validateorder", "checkcurrency", "getsubscribedevents",
    "buildform", "configureoptions", "getblockprefix", "getname", "getparent", "getdata", "setdata",
    "handle", "supports", "getfields", "getdefaultvalues", "getformdata", "setformdata",
    "rendernavigation", "getcarrierordershippingcost", "getordershippingcost", "getpackageshippingcost",
}
CORE_PREFIXES = ("display", "ajaxprocess", "process", "init", "render", "hook", "upgrade_module_")

# Alias hook lama <-> baru (ps_hook_alias) yang sering dipakai module.
HOOK_ALIASES = {
    "neworder": "actionvalidateorder", "updateorderstatus": "actionorderstatusupdate",
    "postupdateorderstatus": "actionorderstatuspostupdate", "paymentconfirm": "actionpaymentconfirmation",
    "createaccount": "actioncustomeraccountadd", "authentication": "actionauthentication",
    "addproduct": "actionproductadd", "updateproduct": "actionproductupdate",
    "deleteproduct": "actionproductdelete", "cart": "actioncartsave", "customeraccount": "displaycustomeraccount",
    "orderconfirmation": "displayorderconfirmation", "paymentreturn": "displaypaymentreturn",
    "backofficeheader": "displaybackofficeheader", "adminorder": "displayadminorder",
    "header": "displayheader", "footer": "displayfooter", "top": "displaytop", "home": "displayhome",
    "leftcolumn": "displayleftcolumn", "rightcolumn": "displayrightcolumn", "payment": "displaypayment",
    "myaccountblock": "displaymyaccountblock", "productfooter": "displayfooterproduct",
    "shoppingcart": "displayshoppingcartfooter", "orderdetail": "displayorderdetail",
}


# ---------------------------------------------------------------------------
# Pembacaan sumber
# ---------------------------------------------------------------------------
LIBRARY_MARKERS = ("composer.json", "LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING")


def bundled_libraries(module_dir, extra=()):
    """Subfolder (bukan root) yang membawa composer.json/LICENSE sendiri = library pihak ketiga
    yang dibundel — bukan code module, jadi tak dipindai. `extra` = path relatif dari --exclude."""
    libs = {str(Path(e)).strip("/") for e in extra if str(e).strip("/")}
    for marker in LIBRARY_MARKERS:
        for f in module_dir.rglob(marker):
            rel = f.parent.relative_to(module_dir)
            if rel.parts and not any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts):
                libs.add(str(rel))
    return sorted(libs)


def iter_files(module_dir, libs=()):
    for p in sorted(module_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(module_dir)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts):
            continue
        if any(str(rel).startswith(lib + "/") for lib in libs):
            continue
        yield p, rel


def strip_comments(text, suffix):
    """Buang komentar (PHP/JS: //, #php, /* */; Smarty {* *}; Twig {# #}), biarkan string.
    Baris dipertahankan (newline tetap) supaya nomor baris sah."""
    if suffix == ".tpl":
        return re.sub(r"\{\*.*?\*\}", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    if suffix == ".twig":
        return re.sub(r"\{#.*?#\}", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    if suffix not in (".php", ".js"):
        return text
    out, i, n = [], 0, len(text)
    quote = None
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        if c in ("'", '"') or (c == "`" and suffix == ".js"):
            quote = c
            out.append(c)
            i += 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            out.append("\n" * text.count("\n", i, end))
            i = end
            continue
        if text.startswith("//", i) or (c == "#" and suffix == ".php" and not text.startswith("#[", i)):
            # `?>` mengakhiri komentar satu baris PHP
            end = text.find("\n", i)
            end = n if end < 0 else end
            if suffix == ".php":
                close = text.find("?>", i, end)
                end = close if close >= 0 else end
            i = end
            continue
        out.append(c)
        i += 1
    return "".join(out)


def body_end(text, pos):
    """Posisi akhir body `{...}` pertama sesudah `pos` (brace dihitung, string dilewati kasar)."""
    i = text.find("{", pos)
    if i < 0:
        return len(text)
    depth, quote = 0, None
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in ("'", '"'):
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text)


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def string_literals(text):
    return [a if a else b for a, b in STRING_RE.findall(text)]


def register_hook_names(text):
    """Nama hook literal di argumen registerHook(...) — string tunggal maupun array."""
    names = []
    for m in REGISTER_RE.finditer(text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        names += [s for s in string_literals(text[m.end():i - 1]) if re.fullmatch(r"\w+", s)]
    return names


def hook_known(hook, literals):
    """Hook (lowercase) disebut sebagai string, langsung atau lewat alias/varian display*?"""
    variants = {hook, HOOK_ALIASES.get(hook, ""), "display" + hook}
    variants |= {k for k, v in HOOK_ALIASES.items() if v == hook}
    if hook.startswith("display"):
        variants.add(hook[len("display"):])
    return any(v and v in literals for v in variants)


# ---------------------------------------------------------------------------
# Analisis
# ---------------------------------------------------------------------------
def analyze(module_dir, include_public=False, exclude=()):
    texts, notes = {}, []
    libs = bundled_libraries(module_dir, exclude)
    if libs:
        notes.append(f"dilewati sebagai library bawaan/--exclude: {', '.join(libs)}")
    for p, rel in iter_files(module_dir, libs):
        if p.suffix.lower() in CORPUS_EXT and not (p.name == "index.php" and p.stat().st_size < 1200):
            try:
                raw = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            texts[str(rel)] = strip_comments(raw, p.suffix.lower())
    corpus = "\n".join(texts.values())
    idents = Counter(IDENT_RE.findall(corpus))
    lower_corpus = corpus.lower()
    # Per file: satu apostrof lepas di teks template/JS tak boleh menggeser pasangan kutip file lain.
    literals = {s.lower() for t in texts.values() for s in string_literals(t)}
    # `__NAMESPACE__ . '\Control_' . ucwords($id)` -> prefix 'control_' (segmen sesudah `\` terakhir)
    class_prefixes = {lit.rsplit("\\", 1)[-1] for lit in literals}
    php = {k: v for k, v in texts.items() if k.endswith(".php")}
    candidates = []

    def add(kind, name, file, line, confidence, reason):
        candidates.append({"kind": kind, "name": name, "file": file, "line": line,
                           "confidence": confidence, "reason": reason})

    # --- method, fungsi, hook, class ---
    defined_hooks, has_widget = set(), "renderwidget" in {k.lower() for k in idents}
    for rel, text in php.items():
        classes = [(m.start(), m.group(1), m.group(2), m.group(3), m.group(4), body_end(text, m.end()))
                   for m in CLASS_RE.finditer(text)]
        for m in FUNC_RE.finditer(text):
            name, mods = m.group("name"), m.group("mods")
            owner = None
            for start, kind, cname, parent, impl, end in classes:
                if start < m.start() < end:
                    owner = (kind, cname, parent, impl)
            line = line_of(text, m.start())
            low = name.lower()
            if low.startswith("__") or "abstract" in mods or (owner and owner[0] == "interface"):
                continue
            if re.match(r"hook[A-Z]", name) and owner and idents[name] <= 1:
                hook = low[4:]
                defined_hooks.add(hook)
                if not hook_known(hook, literals):
                    add("unregistered_hook_method", name, rel, line, "sedang",
                        f"hook '{name[4:5].lower() + name[5:]}' tak pernah disebut sebagai string "
                        "(registerHook/array hook/alias) — tak akan dipanggil core")
                continue
            if idents[name] > 1:
                continue
            if owner is None:
                if low.startswith("upgrade_module_"):
                    continue
                add("unused_function", name, rel, line, "sedang", "fungsi global tak dirujuk di mana pun")
                continue
            visibility = "private" if "private" in mods else "protected" if "protected" in mods else "public"
            if visibility == "private":
                add("unused_private_method", name, rel, line, "tinggi", f"private di {owner[1]}, tak dirujuk")
                continue
            core_like = low in CORE_CALLED or low.startswith(CORE_PREFIXES) or low.endswith("action")
            external_parent = bool(owner[2]) and not re.search(rf"\bclass\s+{re.escape(owner[2].split(chr(92))[-1])}\b", corpus)
            if core_like:
                continue
            if visibility == "public" and (external_parent or owner[3]) and not include_public:
                continue
            conf = "sedang" if visibility == "protected" and not external_parent else "rendah"
            add("unused_method", name, rel, line, conf,
                f"{visibility} di {owner[1]}, tak dirujuk"
                + ("; mungkin override/dipanggil core (parent di luar module)" if external_parent else ""))
        for start, kind, cname, parent, impl, _end in classes:
            if kind != "class" or cname.lower() == module_dir.name.lower() or cname.endswith("Controller"):
                continue
            if idents[cname] <= 1:
                low_c = cname.lower()
                prefix = next((lit for lit in class_prefixes if 4 <= len(lit) < len(low_c) and low_c.startswith(lit)), None)
                if prefix:
                    add("unused_class", cname, rel, line_of(text, start), "rendah",
                        f"nama class tak dirujuk langsung, tapi prefix '{prefix}' ada sebagai string — mungkin dirakit dinamis")
                else:
                    add("unused_class", cname, rel, line_of(text, start), "sedang", "nama class tak dirujuk di luar deklarasinya")

    registered = {h.lower() for t in php.values() for h in register_hook_names(t)}
    for hook in sorted(registered):
        if hook not in defined_hooks and not any(hook_known(d, {hook}) for d in defined_hooks) and not has_widget:
            add("hook_without_method", hook, None, None, "sedang",
                "terdaftar via registerHook tapi tak ada method hook-nya (dan module bukan widget)")

    # --- template & aset ---
    dynamic = {ext: any(rx.search(t) for t in texts.values()) for ext, rx in DYNAMIC_PATH_RE.items()}
    for ext, flag in dynamic.items():
        if flag:
            notes.append(f"ada path {ext} yang dirakit dinamis — kandidat {ext} berkeyakinan rendah")
    for p, rel in iter_files(module_dir, libs):
        ext = p.suffix.lower()
        if ext not in FILE_KINDS or str(rel).startswith("views/templates/admin/_configure/") or p.name.endswith(".map"):
            continue
        base = p.name.lower()
        if base in lower_corpus:
            continue
        stem = p.stem.lower()
        if ext in (".js", ".css") and (p.with_name(p.stem + ".min" + p.suffix).name.lower() in lower_corpus
                                       or (stem.endswith(".min") and stem[:-4] + ext in lower_corpus)):
            continue  # sumber/varian minify dari aset yang dirujuk
        if ext in (".tpl", ".twig") and stem in literals:
            continue
        conf = "rendah" if dynamic.get(ext if ext != ".twig" else ".tpl") else "sedang"
        add(FILE_KINDS[ext], str(rel), str(rel), None, conf, f"nama file '{p.name}' tak dirujuk")

    # --- Configuration write-only ---
    writes = {}
    for rel, text in php.items():
        for m in CONFIG_WRITE_RE.finditer(text):
            writes.setdefault(m.group(1), (rel, line_of(text, m.start())))
    for key, (rel, line) in sorted(writes.items()):
        total = sum(t.count(f"'{key}'") + t.count(f'"{key}"') for t in texts.values())
        write_calls = sum(len(re.findall(r"Configuration::(?:updateValue|updateGlobalValue|deleteByName)\s*\(\s*['\"]"
                                         + re.escape(key) + r"['\"]", t)) for t in php.values())
        if total - write_calls <= 0:
            add("config_write_only", key, rel, line, "tinggi", "ditulis/dihapus tapi tak pernah dibaca")

    # --- tabel ---
    tables = {}
    for rel, text in texts.items():
        for m in CREATE_RE.finditer(text):
            tables.setdefault(m.group(1), (rel, line_of(text, m.start())))
    for table, (rel, line) in sorted(tables.items()):
        rx = re.compile(rf"(?<![A-Za-z0-9]){re.escape(table)}\b")
        uses = sum(1 for t in texts.values() for ln in t.splitlines()
                   if rx.search(ln) and not re.search(r"\b(CREATE|DROP)\s+TABLE\b", ln, re.I))
        if not uses:
            add("unused_table", table, rel, line, "sedang", "di-CREATE tapi tak disebut di luar CREATE/DROP")

    order = {"tinggi": 0, "sedang": 1, "rendah": 2}
    candidates.sort(key=lambda c: (order[c["confidence"]], c["kind"], c["file"] or "", c["line"] or 0))
    return {"module": module_dir.name, "files_scanned": len(texts), "skipped_libraries": libs, "candidates": candidates,
            "counts": dict(Counter(c["kind"] for c in candidates)), "notes": notes,
            "note": "Kandidat, bukan vonis. Periksa tiap kandidat di kode (panggilan dinamis, override "
                    "core, URL controller) sebelum mengusulkan penghapusan."}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kandidat code mati module PrestaShop.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--include-public", action="store_true",
                    help="sertakan method public di class turunan core/ber-interface (banyak false positive)")
    ap.add_argument("--exclude", action="append", default=[],
                    help="folder relatif yang dilewati (library bawaan tanpa composer.json/LICENSE); boleh berulang")
    ap.add_argument("-o", "--output")
    args = ap.parse_args(argv)
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    out = json.dumps(analyze(module_dir, args.include_public, args.exclude), indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(out + "\n", encoding="utf-8")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
