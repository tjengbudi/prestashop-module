#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Indeks per lensa Lapis 3 — peta file, outline PHP, dan titik panas lensa, semuanya file:line.

Kenapa ada: waktu Lapis 3 habis di GILIRAN model, bukan di alat. Data omp autoai (83 run lensa,
2026-11..12): median 30 menit per lensa, 49 giliran, 32 `read` — bash total hanya 0,4 jam dari
49 jam. Lensa menjelajahi module dari nol sepotong demi sepotong; di model lokal (~35 dtk per
giliran) jumlah giliran itulah waktunya. Source module utuh terlalu besar untuk ditempel ke
prompt (bankwire 25 ribu baris, iqitelementor 93 ribu), tapi PETA-nya kecil: lensa yang mulai
dari indeks langsung membuka baris yang relevan dengan lensanya.

Indeks ini hanya MENUNJUK. Ia bukan bukti dan bukan temuan: `location` tiap temuan tetap baris
yang dibaca lensa sendiri (adversarial-lens.md > Aturan peninjau 1), dan source di luar indeks
tetap boleh dibuka. Isinya murni source module — tak ada output lapis lain, jadi konteks bersih
lensa (alasan delegasi) tak tercemar. Ditulis di luar folder laporan karena alasan yang sama.

Pemakaian (perintah persisnya: `next_commands.lens_index` ps-plan-layers):
  uv run scripts/ps-lens-index.py <module> --out-dir <dir> --tag <fp16>
    -> <dir>/<module>-<tag>-<lensa>.md untuk sec, cart, xver, perf (sudah ada = tak ditulis ulang)

Exit: 0 ditulis/ada; 2 input salah (module bukan folder, tag tak sah).
"""
import argparse
import re
import sys
from pathlib import Path

LENSES = ("sec", "cart", "xver", "perf")
LENS_TITLE = {"sec": "keamanan transaksi", "cart": "edge case cart/order/stock",
              "xver": "kompatibilitas lintas versi", "perf": "performa"}
SOURCE_EXT = {".php", ".tpl", ".twig", ".js", ".sql", ".xml", ".yml", ".yaml"}
SKIP_DIRS = {"vendor", "node_modules", ".git", "tests", "translations", "docs", ".analysis"}
TAG_RE = re.compile(r"^[0-9a-f]{8,64}$")
HOT_CAP = 60          # baris per pola; sisanya disebut jumlahnya + regex untuk grep sendiri
LINE_CAP = 160        # potongan teks baris
LONG_LINE = 2000      # baris lebih panjang = kode bundel/minified: tak dipindai (regex jadi lambat)
BUNDLE_AVG = 300      # rata-rata panjang baris file di atas ini = bundel tanpa akhiran .min.js

SQL_WORD = r"\b(SELECT|INSERT|UPDATE|DELETE|REPLACE)\b"
DB_CALL = r"->\s*(execute|executeS|getRow|getValue|query|insert|update|delete)\s*\("
LOOP_RE = re.compile(r"^\s*(foreach|for|while)\s*\(|\bdo\s*\{")

# (label, regex) per lensa. Regex dicocokkan per baris (case-insensitive).
HOTSPOTS = {
    "sec": [
        ("input request", r"Tools::get(Value|IsSet|AllValues)\s*\(|\$_(GET|POST|REQUEST|COOKIE|FILES)\b"),
        ("SQL dinamis (variabel/konkatenasi di query)",
         rf"(?=.*{SQL_WORD})(?=.*(\$\w|'\s*\.|\.\s*')).*"),
        ("panggilan DB", DB_CALL),
        ("sanitasi SQL/validasi", r"\bpSQL\s*\(|bqSQL\s*\(|Validate::is\w+\s*\("),
        ("token/CSRF/izin", r"token|isSubmit\s*\(|checkAccess|tabAccess|Access::|isLogged"),
        ("tulis konfigurasi", r"Configuration::update(Global)?Value\s*\(|configuration`?\s*\("),
        ("klaim/lock/idempotensi", r"FOR\s+UPDATE|GET_LOCK|INSERT\s+IGNORE|ON\s+DUPLICATE|LIMIT\s+1\b"),
        ("harga/jumlah dari klien", r"(price|amount|total|discount|reduction)\w*\s*=\s*.*(Tools::getValue|\$_)"),
    ],
    "cart": [
        ("entitas order/cart/stok",
         r"\b(Cart|Order|OrderHistory|OrderState|OrderDetail|OrderPayment|StockAvailable|"
         r"Currency|Customer|Address)::|new\s+(Cart|Order|OrderHistory|OrderState|OrderPayment)\b"),
        ("transisi status/validasi order",
         r"validateOrder\s*\(|setCurrentState\s*\(|changeIdOrderState\s*\(|addWithemail\s*\(|"
         r"PS_OS_\w+|_PS_OS_\w+"),
        ("jumlah/pajak/mata uang",
         r"total_paid|getOrderTotal\s*\(|ps_round\s*\(|\bround\s*\(|conversion_rate|"
         r"convertPrice|Tax\w*::|id_currency"),
        ("stok", r"quantity|StockAvailable|out_of_stock|updateQuantity"),
        ("scope toko", r"id_shop|Shop::|CONTEXT_(ALL|GROUP|SHOP)|updateGlobalValue|shop_group"),
    ],
    "xver": [
        ("cabang versi", r"_PS_VERSION_|version_compare\s*\(|ps_versions_compliancy"),
        ("hook terdaftar", r"registerHook\s*\(|unregisterHook\s*\("),
        ("controller & container",
         r"extends\s+(ModuleAdminController|FrameworkBundleAdminController|"
         r"PrestaShopAdminController|ModuleFrontController|AdminController)|"
         r"->get\(\s*['\"]prestashop\.|SymfonyContainer|getContainer\s*\(|ServiceLocator"),
        ("template & aset", r"\$this->(display|fetch)\s*\(|registerStylesheet|registerJavascript|"
                            r"addCSS|addJS|\{hook\b|\{\{\s*renderhook"),
        ("upgrade & install", r"function\s+(install|uninstall|upgrade_module_\w+|enable|disable)\s*\("),
    ],
    "perf": [
        ("method hook", r"function\s+hook\w+\s*\("),
        ("panggilan DB", DB_CALL),
        ("cache", r"\bCache::|cache_id|isCached\s*\(|\$this->cache|static\s+\$\w*cache"),
        ("Configuration::get", r"Configuration::get(Multiple)?\s*\("),
        ("query tanpa LIMIT", r"(?=.*\bSELECT\b)(?!.*\bLIMIT\b).*"),
    ],
}


def source_files(module):
    """File source module (relatif, terurut) — vendor/tests/terjemahan/*.min.js tak dihitung."""
    out = []
    for p in sorted(module.rglob("*")):
        rel = p.relative_to(module)
        if not p.is_file() or any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if p.suffix.lower() not in SOURCE_EXT or p.name.endswith(".min.js"):
            continue
        out.append(rel)
    return [rel for rel in out if not is_bundle(module / rel)]


def is_bundle(path):
    """File hasil bundel/minify yang tak bernama *.min.js (iqitelementor: aset editor ribuan KB
    dalam sedikit baris) — bukan source yang ditulis tangan, dan memindainya melumpuhkan regex."""
    try:
        size = path.stat().st_size
        if size < 20000:
            return False
        with open(path, "rb") as f:
            lines = f.read().count(b"\n") + 1
    except OSError:
        return False
    return size / lines > BUNDLE_AVG


def read_lines(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


OUTLINE_RE = re.compile(
    r"^\s*(?:(?:abstract|final)\s+)?(class|interface|trait)\s+(\w+)(?:\s+extends\s+([\w\\]+))?|"
    r"^\s*(?:(?:public|protected|private|static|abstract|final)\s+)*function\s+(\w+)\s*\(")


def outline(lines):
    """[(no, teks)] class/interface/trait + function, berurut."""
    out = []
    for i, ln in enumerate(lines, 1):
        m = OUTLINE_RE.match(ln)
        if not m:
            continue
        if m.group(1):
            out.append((i, f"{m.group(1)} {m.group(2)}" + (f" extends {m.group(3)}" if m.group(3) else "")))
        else:
            out.append((i, f"  function {m.group(4)}()"))
    return out


def loop_lines(lines):
    """Nomor baris yang berada di dalam badan loop (heuristik kurung kurawal) — untuk menandai
    panggilan DB di dalam loop. Komentar/string berkurung bisa menggeser; ini penunjuk, bukan bukti."""
    inside, stack, depth, pending = set(), [], 0, False
    for i, ln in enumerate(lines, 1):
        if LOOP_RE.search(ln):
            pending = True
        if stack:
            inside.add(i)
        for ch in ln:
            if ch == "{":
                depth += 1
                if pending:
                    stack.append(depth)
                    pending = False
            elif ch == "}":
                if stack and stack[-1] == depth:
                    stack.pop()
                depth = max(0, depth - 1)
    return inside


def hotspots(module, files, lens):
    """{label: [(rel, no, teks)]} untuk lensa itu; perf menambah `panggilan DB di dalam loop`."""
    pats = [(label, re.compile(rx, re.IGNORECASE)) for label, rx in HOTSPOTS[lens]]
    out = {label: [] for label, _ in pats}
    if lens == "perf":
        out["panggilan DB di dalam loop"] = []
    db = re.compile(DB_CALL, re.IGNORECASE)
    for rel in files:
        lines = read_lines(module / rel)
        loops = loop_lines(lines) if lens == "perf" and rel.suffix == ".php" else set()
        for i, ln in enumerate(lines, 1):
            text = ln.strip()
            if not text or len(ln) > LONG_LINE or text.startswith(("//", "*", "/*", "#")):
                continue
            for label, rx in pats:
                if rx.search(ln):
                    out[label].append((rel, i, text[:LINE_CAP]))
            if i in loops and db.search(ln):
                out["panggilan DB di dalam loop"].append((rel, i, text[:LINE_CAP]))
    return out


def render(module, files, lens, tag):
    name = module.name
    total = 0
    rows = []
    for rel in files:
        n = len(read_lines(module / rel))
        total += n
        rows.append(f"- `{rel}` — {n} baris")
    parts = [
        f"# Indeks lensa {lens} ({LENS_TITLE[lens]}) — {name} (isi {tag})",
        "",
        "Indeks ini MENUNJUK, tidak membuktikan: buka baris yang ditunjuk dan nilai sendiri. "
        "`location` temuan = baris yang kamu baca di source (bukan baris indeks). Source di luar "
        "indeks tetap boleh dibuka; pola di bawah heuristik — absen di sini bukan berarti aman.",
        "",
        f"## Peta file ({len(files)} file, {total} baris; vendor/tests/terjemahan/bundel *.min.js "
        "tak dihitung)",
        "",
        *rows,
        "",
        "## Outline PHP (baris: class / function)",
        "",
    ]
    for rel in files:
        if rel.suffix != ".php":
            continue
        ol = outline(read_lines(module / rel))
        if ol:
            parts.append(f"### `{rel}`")
            parts += [f"- L{no} {txt.strip() if not txt.startswith('  ') else txt}" for no, txt in ol]
            parts.append("")
    parts += [f"## Titik panas lensa {lens}", ""]
    for label, hits in hotspots(module, files, lens).items():
        rx = dict(HOTSPOTS[lens]).get(label, DB_CALL + " (di dalam foreach/for/while)")
        parts.append(f"### {label} ({len(hits)})")
        if not hits:
            parts += ["- (tak ada)", ""]
            continue
        parts += [f"- `{rel}:{no}` {txt}" for rel, no, txt in hits[:HOT_CAP]]
        if len(hits) > HOT_CAP:
            parts.append(f"- … {len(hits) - HOT_CAP} lagi — grep sendiri: `{rx}`")
        parts.append("")
    return "\n".join(parts) + "\n"


def index_path(out_dir, module_name, tag, lens):
    """Path indeks satu lensa — cermin ps-plan-layers.lens_index_files (pemberi path ke lensa)."""
    return Path(out_dir) / f"{module_name}-{tag}-{lens}.md"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Indeks per lensa Lapis 3 (peta, outline, titik panas).",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", help="Folder module PrestaShop")
    ap.add_argument("--out-dir", required=True, help="Folder tujuan (di luar folder laporan)")
    ap.add_argument("--tag", required=True, help="Penanda isi (16 hex awal layers fingerprint)")
    ap.add_argument("--lenses", default=",".join(LENSES), help="Subset lensa dipisah koma")
    args = ap.parse_args(argv)
    module = Path(args.module).resolve()
    if not module.is_dir():
        print(f"error: bukan folder: {module}", file=sys.stderr)
        return 2
    if not TAG_RE.fullmatch(args.tag):
        print(f"error: --tag {args.tag!r} harus hex 8-64 karakter", file=sys.stderr)
        return 2
    lenses = [x.strip() for x in args.lenses.split(",") if x.strip()]
    bad = [x for x in lenses if x not in LENSES]
    if bad or not lenses:
        print(f"error: lensa tak dikenal: {bad or '(kosong)'} (sec|cart|xver|perf)", file=sys.stderr)
        return 2
    files = source_files(module)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for lens in lenses:
        path = index_path(out, module.name, args.tag, lens)
        if path.is_file():
            print(f"ada: {path}", file=sys.stderr)
            continue
        tmp = path.with_suffix(".tmp")
        tmp.write_text(render(module, files, lens, args.tag), encoding="utf-8")
        tmp.replace(path)
        print(f"ditulis: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
