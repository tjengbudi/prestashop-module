#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Rawat konteks per-module PrestaShop (lapis tak-terderivasi) -> satu file .md.

Pasangan ps-module-inventory.py: inventaris memegang fakta TERDERIVASI (hook,
ObjectModel, file — segar tiap run, memang dibuang tiap run); skrip ini memegang
yang TAK BISA diturunkan dari kode — kenapa keputusan diambil, tabel mana yang
hidup di produksi, konvensi khusus module ini, riwayat validasi.

Artefaknya `<memory-dir>/projects/<module>.md`, satu file tanpa sidecar JSON:
pasangan .md/.json butuh --pair-check justru karena dua file bisa drift. Klaim
mesin hidup sebagai marker di dalam .md, di-parse seperti parse_md_statuses.

Dua disiplin tulis, karena append-only murni tak cukup: bila tabel dihapus,
meng-append "tabel hilang" membiarkan klaim live lama berdiri dan reconcile
drift selamanya.
- seksi jurnal (psm:jurnal) — append-only (note), semantik memlog.
- seksi fakta (psm:fakta) — upsert by (kind,key) (claim/drop).
Keduanya tata bahasa tertutup: drift datang dari kebebasan prosa, bukan mutasi.

Tujuh mode:
- init:       buat artefak berkerangka (rc=2 bila sudah ada).
- note:       tambah satu entri Jurnal di akhir.
- claim:      upsert satu Fakta by (kind,key) — terbaru menang.
- drop:       hapus satu Fakta by (kind,key).
- reconcile:  cocokkan Fakta dengan JSON inventaris (rc=1 bila drift).
- multistore: baca keputusan multistore yang berlaku dari seksi keputusan (read-only;
              aturan bacanya di MULTISTORE_RULE / --help subcommand itu).
- brief:      cetak artefak TANPA seksi jurnal dan ringkasan (read-only) — konvensi,
              keputusan dan fakta saja, untuk pembaca yang harus berkonteks bersih (lensa
              Lapis 3 psm-validate): jurnal memuat vonis dan temuan run sebelumnya.

reconcile menerima JSON inventaris sebagai INPUT, tak memanggil
ps-module-inventory.py sendiri: <skills-dir> adalah token yang di-resolve model
dan tak bisa dihitung skrip, dan tiap workflow yang merekonsiliasi sudah
memegang inventaris di fase yang sama — memanggil ulang = scan dua kali pohon
yang sama dalam satu turn.

note/claim AUTO-INIT bila artefak absen (menyimpang sadar dari memlog, yang
error): di sini ada enam pemanggil, dan mengulang "init dulu" enam kali di
SKILL.md ber-budget adalah biaya prosa sekaligus mode gagal hidup.

Kontrak marker kanonik ada di MARKER_SCHEMA / epilog --help; SKILL.md pemanggil
hanya menunjuk ke sini.
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

# Empat hal yang reconcile bisa BUKTIKAN dari inventaris — himpunan tertutup.
# 'class' = ObjectModel saja (identik reconcile_plan); controller lewat kind=file.
# Konvensi/keputusan sengaja TAK di sini: kalau tak bisa dibuktikan, ia tak boleh
# jadi Fakta, supaya reconcile tak pernah memunculkan drift yang tak punya cara
# diselesaikan. Tempatnya seksi '## Konvensi module' / '## Keputusan'.
KINDS = ("hook", "table", "class", "file")
STATUSES = ("live", "retired", "planned")

# Seksi dikenali lewat ID STABIL, bukan judulnya: judul ditulis dalam bahasa dokumen
# (document_output_language) dan boleh diterjemahkan tangan, jadi parser tak boleh
# bergantung padanya. ID hidup sebagai komentar HTML di baris judul — tak terlihat
# saat dirender: `## Module conventions <!-- psm:konvensi -->`. Artefak lama tanpa
# penanda tetap dikenali lewat judul bawaan (TITLES) dan diberi penanda saat ditulis.
SEC_KONVENSI = "konvensi"
SEC_KEPUTUSAN = "keputusan"
SEC_FAKTA = "fakta"
SEC_JURNAL = "jurnal"
SEC_RINGKASAN = "ringkasan"
SECTIONS = (SEC_KONVENSI, SEC_KEPUTUSAN, SEC_FAKTA, SEC_JURNAL, SEC_RINGKASAN)

# Teks kerangka per bahasa dokumen. Bahasa lain jatuh ke 'en'; model menerjemahkan
# judul & petunjuk sendiri — penanda ID yang membuat itu aman.
TEXTS = {
    "id": {
        "titles": {SEC_KONVENSI: "Konvensi module", SEC_KEPUTUSAN: "Keputusan",
                   SEC_FAKTA: "Fakta terkonsiliasi", SEC_JURNAL: "Jurnal",
                   SEC_RINGKASAN: "Ringkasan"},
        "h1": "Konteks module {module}",
        "seeded": "Diseed {date} dari {src}.",
        "updated": "Diperbarui {date} oleh {who}.",
        "default_src": "inventaris ps-module-inventory + sesi workflow psm",
        "hints": {
            SEC_KONVENSI: "_Konvensi khusus module ini: namespace, layout service, prefix tabel, kesepakatan tim._\n"
                          "_Yang benar untuk PrestaShop umum TIDAK ditulis di sini — rujuk `[[cross-version-patterns]]`,\n"
                          "`[[persistence]]`, `[[services-di]]` di `tech/`._",
            SEC_KEPUTUSAN: "_Butir bertanggal: keputusan yang diambil dan alasannya._",
            SEC_FAKTA: "_Milik `ps-module-context.py` (claim/drop). Jangan sunting tangan._",
            SEC_JURNAL: "_Milik `ps-module-context.py` (note), append-only. Jangan sunting tangan._",
            SEC_RINGKASAN: "_Opsional, dikurasi psm-agent-expert. Tak dibaca workflow._",
        },
        "footer": "Sumber: sesi workflow psm + inventaris ps-module-inventory.py; "
                  "pengetahuan PrestaShop umum di `tech/`.",
    },
    "en": {
        "titles": {SEC_KONVENSI: "Module conventions", SEC_KEPUTUSAN: "Decisions",
                   SEC_FAKTA: "Reconciled facts", SEC_JURNAL: "Journal",
                   SEC_RINGKASAN: "Summary"},
        "h1": "Module context {module}",
        "seeded": "Seeded {date} from {src}.",
        "updated": "Updated {date} by {who}.",
        "default_src": "ps-module-inventory inventory + psm workflow session",
        "hints": {
            SEC_KONVENSI: "_Conventions specific to this module: namespace, service layout, table prefix, team agreements._\n"
                          "_What holds for PrestaShop in general is NOT written here — link `[[cross-version-patterns]]`,\n"
                          "`[[persistence]]`, `[[services-di]]` in `tech/`._",
            SEC_KEPUTUSAN: "_Dated bullets: the decision taken and its reason._",
            SEC_FAKTA: "_Owned by `ps-module-context.py` (claim/drop). Do not edit by hand._",
            SEC_JURNAL: "_Owned by `ps-module-context.py` (note), append-only. Do not edit by hand._",
            SEC_RINGKASAN: "_Optional, curated by psm-agent-expert. Not read by workflows._",
        },
        "footer": "Source: psm workflow sessions + ps-module-inventory.py inventory; "
                  "general PrestaShop knowledge in `tech/`.",
    },
}

MARKER_SCHEMA = """\
Marker kanonik di seksi fakta (psm:fakta) (kontrak bersama workflow psm):
  - Fakta: kind=<hook|table|class|file> key=<ident> status=<live|retired|planned>
           sejak=<YYYY-MM-DD> oleh=<skill> [catatan=<bebas, sampai akhir baris>]

Identity = (kind, key); claim meng-upsert, terbaru menang. 'catatan' wajib
field terakhir agar boleh berspasi tanpa kutip. Parsing toleran bullet/bold.

status=live     -> fakta harus ADA di inventaris; hilang = drift live_but_missing
status=retired  -> fakta sengaja ABSEN; muncul lagi = drift retired_but_present
status=planned  -> diabaikan reconcile (belum diterapkan)

Bukti per kind dari inventaris: hook = registered/implemented; table =
ObjectModel + CREATE TABLE; class = ObjectModel + controller + class utama
module; file = daftar file. key class boleh 'Class::member' — yang dibuktikan
kelasnya, member (method/const) tidak.

Zona artefak <memory-dir>/projects/<module>.md — seksi dikenali lewat ID di
penanda judul `## <judul> <!-- psm:<id> -->`, BUKAN lewat judulnya:
  psm:konvensi, psm:keputusan, psm:ringkasan -> prosa terkurasi, disunting
    TANGAN (psm-module-context / psm-agent-expert).
  psm:fakta, psm:jurnal -> milik skrip ini saja; jangan disunting tangan.
Bahasa: judul, petunjuk kerangka, H1, dan baris provenance ditulis dalam bahasa
dokumen (--lang, else document_output_language di config psm, else
English; bawaan Indonesia & English, bahasa lain memakai English). Judul boleh
diterjemahkan tangan asal penanda <!-- psm:<id> --> tetap di baris judul.
Artefak lama tanpa penanda dikenali dari judul bawaan dan diberi penanda saat
ditulis. Token marker (Fakta:, kind=, status=, sejak=, oleh=, catatan=) adalah
kontrak mesin — jangan diterjemahkan.
Tiap write hanya menyentuh satu seksi; isi seksi lain disalin byte-for-byte.
"""

MULTISTORE_RULE = """\
Aturan baca keputusan multistore (kontrak bersama psm-develop/psm-plan/psm-scaffold/
psm-cross-version/psm-optimize/psm-validate; prosa di psm-develop/references/multistore.md):
- Hanya baris di seksi keputusan (psm:keputusan) yang PERSIS berbentuk
    - YYYY-MM-DD — multistore=<ya|tidak>: <alasan>
  (tanda hubung + spasi di awal, tanggal kalender sah, em dash '—' berspasi tunggal,
  'multistore=' huruf kecil tanpa spasi di sekitar '=', nilai 'ya'/'tidak' huruf kecil,
  ':' + spasi, alasan tak kosong) yang dihitung.
- Tanggal terbaru menang; tanggal sama -> baris terakhir di seksi.
- Baris bertanggal setelah hari ini tak dihitung (dilaporkan di 'future').
- Baris mirip yang tak lolos bentuk (memuat 'multistore=' / 'multistore:' + nilai, mis.
  tanda hubung biasa alih-alih '—', 'Ya'/'yes', spasi di sekitar '=') tak dihitung dan
  dilaporkan di 'malformed' — untuk disebut ke Budi, tak pernah diperbaiki diam.
- File atau seksi keputusan tak ada, atau tak ada baris sah -> value 'none'.
- Nilai efektif = keputusan module ('value'); tak ada ('none') -> default project
  psm_multistore_default. Default dibaca dari resolver config psm di `_bmad/psm/scripts/`
  terdekat di atas artefak (atau dari --default); resolver tak ada -> 'tidak' (default bawaan).
  Skill memakai 'effective', tak pernah menggabungkan 'value' dan default sendiri: validate yang
  dulu berhenti di 'none' tetap meninjau scope toko di project yang default-nya 'tidak'.
Keluaran: {"module", "context", "exists", "value": "ya|tidak|none", "date", "line",
"malformed": [baris], "future": [baris], "default": "ya|tidak", "default_source":
"config|argument|shipped", "effective": "ya|tidak", "source": "keputusan|default",
"differs_from_default": bool}. 'differs_from_default' = ada keputusan module yang berlawanan
dengan default project (untuk disebut ke Budi; keputusan tetap menang).
rc=0; rc=1 resolver config ada tetapi gagal (nilai efektif tak diketahui); rc=2 argumen salah.

`multistore --memory-dir <dir> --all` (tanpa --module): semua artefak `projects/*.md` (nama
berawalan `_` dilewati) dalam satu keluaran {"memory_dir", "default", "default_source",
"modules": [{module, value, date, effective, source, differs_from_default, malformed, future}],
"differs_from_default": [module], "malformed": [module]} — untuk melihat sekaligus module mana
yang masih memegang keputusan lama sesudah default project diubah.

Menulis keputusan: `multistore-set --memory-dir <dir> --module <m> --value <ya|tidak> --reason
"<alasan>"` menambahkan baris berbentuk sah, bertanggal hari ini, sebagai baris terakhir seksi
keputusan (auto-init). Baris lama tak pernah diubah. Nilai sama dengan keputusan terbaru -> tak
ada yang ditulis ("written": false), kecuali dengan --even-if-same (alasan baru).
"""

MULTISTORE_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) — multistore=(ya|tidak): (?=\S)(.+)$")
MULTISTORE_NEAR_RE = re.compile(r"multistore\s*(?:=|:\s*(?:ya|tidak|yes|no|y|n)\b)", re.IGNORECASE)
FAKTA_RE = re.compile(r"^\s*(?:[-*]\s+)?Fakta\s*:\s*(.+?)\s*$", re.IGNORECASE)
FIELD_RE = re.compile(r"\b(kind|key|status|sejak|oleh|catatan)=")
H2_RE = re.compile(r"^##\s+(.+?)\s*$")
SEC_ID_RE = re.compile(r"\s*<!--\s*psm:([a-z_]+)\s*-->\s*$")
# Judul bawaan semua bahasa -> ID, untuk artefak yang belum berpenanda.
TITLE_TO_ID = {t.lower(): sid for txt in TEXTS.values() for sid, t in txt["titles"].items()}


def today() -> str:
    return date.today().strftime("%Y-%m-%d")


def write_atomic(path: Path, text: str) -> None:
    """Temp + flush + fsync + rename atomik, supaya crash tak pernah menulis separuh.

    Disalin dari _bmad/scripts/memlog.py (bukan di-import): _bmad/scripts/ adalah
    data runtime project, bukan data instal skill — skill yang pecah saat data
    project absen tak bisa dikirim.
    """
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def resolve(args) -> Path:
    """Artefak, dari salah satu mode addressing: <memory-dir>/projects/<module>.md atau --path."""
    if args.path:
        return Path(args.path)
    return Path(args.memory_dir) / "projects" / f"{args.module}.md"


def module_name(args, path: Path) -> str:
    return args.module if args.module else path.stem


def normalize_lang(value) -> str:
    """Nama bahasa bebas (config/flag) -> kunci TEXTS. Tak dikenal -> 'en'."""
    v = (value or "").strip().lower()
    if v in ("id", "ind") or v.startswith(("indo", "bahasa")):
        return "id"
    return "en"


def doc_lang(args, path: Path) -> str:
    """Bahasa dokumen: --lang menang; else document_output_language dari resolver config psm
    di `_bmad/psm/scripts/` terdekat di atas artefak; else 'en'."""
    if getattr(args, "lang", None):
        return normalize_lang(args.lang)
    for parent in path.resolve().parents:
        resolver = parent / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
        if resolver.is_file():
            cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(parent),
                                 "--key", "document_output_language"], capture_output=True, text=True)
            return normalize_lang(cp.stdout if cp.returncode == 0 else None)
    return "en"


# --- struktur artefak -------------------------------------------------------

def section_key(heading):
    """Baris judul H2 (tanpa '## ') -> (kunci, judul tampil).

    Kunci = ID penanda bila ada, else ID judul bawaan (artefak lama), else judul
    mentah (seksi tak dikenal — dibawa apa adanya)."""
    m = SEC_ID_RE.search(heading)
    if m:
        return m.group(1), heading[:m.start()].strip()
    return TITLE_TO_ID.get(heading.strip().lower(), heading), heading


def split_sections(text):
    """Pecah jadi (head, {kunci: [baris]}, {kunci: judul}) per batas H2.

    head = semua sebelum H2 pertama (H1 + baris provenance). Dict judul juga
    memegang urutan. Seksi tak dikenal ikut terbawa apa adanya — skrip ini tak
    pernah membuang apa yang tak dimilikinya.
    """
    lines = text.splitlines()
    head, sections, order = [], {}, {}
    current = None
    for line in lines:
        h = H2_RE.match(line)
        if h:
            current, title = section_key(h.group(1))
            if current not in sections:
                sections[current] = []
                order[current] = title
            continue
        (sections[current] if current is not None else head).append(line)
    return head, sections, order


def render_doc(head, sections, order) -> str:
    """Seksi milik kontrak selalu ditulis berpenanda ID; seksi asing apa adanya."""
    parts = ["\n".join(head).rstrip("\n")]
    for key, title in order.items():
        heading = f"{title} <!-- psm:{key} -->" if key in SECTIONS else title
        body = "\n".join(sections[key]).strip("\n")
        parts.append(f"## {heading}\n{body}" if body else f"## {heading}")
    return "\n\n".join(parts).rstrip("\n") + "\n"


SEEDED_PREFIXES = ("Diseed ", "Seeded ")
UPDATED_RE = re.compile(r"\s*(?:Diperbarui|Updated) .*$")


def stamp_updated(head, by, lang="en"):
    """Perbarui klausa 'Updated/Diperbarui' di baris provenance (baris-3 gaya rumah KB)."""
    who = by or "workflow psm"
    clause = TEXTS[lang]["updated"].format(date=today(), who=who)
    for i, line in enumerate(head):
        if line.startswith(SEEDED_PREFIXES):
            base = UPDATED_RE.sub("", line).rstrip()
            head[i] = f"{base} {clause}"
            return
    # tak ada baris provenance (artefak disunting tangan sampai hilang) — jangan
    # memaksa; skrip tak memiliki head.


def skeleton(module, source, lang="en") -> str:
    t = TEXTS[lang]
    src = source or t["default_src"]
    out = f"# {t['h1'].format(module=module)}\n\n{t['seeded'].format(date=today(), src=src)}\n\n"
    for sid in SECTIONS:
        out += f"## {t['titles'][sid]} <!-- psm:{sid} -->\n{t['hints'][sid]}\n\n"
    return out + t["footer"] + "\n"


def load_doc(path: Path, args, autoinit_by=None):
    """Baca artefak; auto-init bila absen dan diizinkan. -> (head, sections, order) | rc int."""
    if not path.exists():
        if autoinit_by is None:
            print(f"error: {path} tak ada", file=sys.stderr)
            return 2
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, skeleton(module_name(args, path), None, doc_lang(args, path)))
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.lstrip().startswith("#"):
        print(f"error: {path} tak punya H1 — bukan artefak konteks module", file=sys.stderr)
        return 2
    head, sections, order = split_sections(text)
    titles = TEXTS[doc_lang(args, path)]["titles"]
    for sid in SECTIONS:  # seksi yang hilang (disunting tangan) dipulihkan kosong
        if sid not in sections:
            sections[sid] = []
            order[sid] = titles[sid]
    return head, sections, order


# --- marker Fakta -----------------------------------------------------------

def parse_fakta(line):
    """-> dict field | None (bukan baris Fakta) | {} (baris Fakta tapi rusak).

    Split di batas FIELD_RE supaya 'catatan' boleh berspasi tanpa kutip; bold/
    italic dibuang sebelum match, seperti parse_md_statuses.
    """
    m = FAKTA_RE.match(line.replace("*", ""))
    if not m:
        return None
    rest = m.group(1)
    # 'catatan' adalah teks bebas: begitu ia mulai, berhenti men-split — kalau tidak,
    # catatan yang kebetulan memuat 'status=...' akan dibaca sebagai field.
    cat = re.search(r"\bcatatan=", rest)
    catatan = rest[cat.end():].strip() if cat else None
    if cat:
        rest = rest[:cat.start()]
    bounds = list(FIELD_RE.finditer(rest))
    if not bounds:
        return {}
    out = {}
    for i, b in enumerate(bounds):
        end = bounds[i + 1].start() if i + 1 < len(bounds) else len(rest)
        out[b.group(1)] = rest[b.end():end].strip()
    if catatan is not None:
        out["catatan"] = catatan
    if not out.get("kind") or not out.get("key"):
        return {}
    return out


def render_fakta(f) -> str:
    parts = [f"kind={f['kind']}", f"key={f['key']}", f"status={f['status']}",
             f"sejak={f['sejak']}", f"oleh={f['oleh']}"]
    if f.get("catatan"):
        parts.append(f"catatan={f['catatan']}")
    return "- Fakta: " + " ".join(parts)


def fakta_lines(section):
    """-> [(index, dict|{})] untuk tiap baris Fakta di seksi."""
    return [(i, p) for i, line in enumerate(section)
            for p in [parse_fakta(line)] if p is not None]


def counts(sections):
    return (len(fakta_lines(sections.get(SEC_FAKTA, []))),
            sum(1 for ln in sections.get(SEC_JURNAL, []) if ln.startswith("- ")))


def ack(path: Path, sections) -> None:
    """Echo keadaan baru supaya pemanggil tak perlu membaca ulang file.

    Bentuk ack satu baris (memlog), BUKAN indent=2 seperti reconcile: ini
    konfirmasi tulis, bukan laporan. Dua idiom ini sengaja — jangan diseragamkan.
    """
    c, j = counts(sections)
    print(json.dumps({"ok": True, "context": str(path), "claims": c, "journal": j},
                     ensure_ascii=False))


# --- subcommand -------------------------------------------------------------

def cmd_init(args) -> int:
    path = resolve(args)
    if path.exists():
        print(f"error: {path} sudah ada; pakai note/claim untuk memperbaruinya", file=sys.stderr)
        return 2
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, skeleton(module_name(args, path), args.source, doc_lang(args, path)))
    _, sections, _ = split_sections(path.read_text(encoding="utf-8"))
    ack(path, sections)
    return 0


def cmd_note(args) -> int:
    path = resolve(args)
    doc = load_doc(path, args, autoinit_by=args.by or "workflow psm")
    if isinstance(doc, int):
        return doc
    head, sections, order = doc
    text = " ".join(args.text.split())  # kolapskan ke satu baris — jurnal bukan laporan
    label = args.type or ""
    if args.by:
        label = f"{label} by {args.by}".strip()
    entry = f"- ({label}) {text}" if label else f"- {text}"
    body = [ln for ln in sections[SEC_JURNAL] if ln.strip()]
    body.append(entry)  # selalu di akhir — kronologis
    sections[SEC_JURNAL] = body
    stamp_updated(head, args.by, doc_lang(args, path))
    write_atomic(path, render_doc(head, sections, order))
    ack(path, sections)
    return 0


def cmd_claim(args) -> int:
    if args.kind not in KINDS:
        print(f"error: --kind '{args.kind}' tak dikenal; pilih {'|'.join(KINDS)} "
              "(konvensi/keputusan bukan Fakta — tulis di seksi prosanya)", file=sys.stderr)
        return 2
    if args.status not in STATUSES:
        print(f"error: --status '{args.status}' tak dikenal; pilih {'|'.join(STATUSES)}",
              file=sys.stderr)
        return 2
    path = resolve(args)
    doc = load_doc(path, args, autoinit_by=args.by or "workflow psm")
    if isinstance(doc, int):
        return doc
    head, sections, order = doc
    fakta = {"kind": args.kind, "key": args.key, "status": args.status,
             "sejak": args.since or today(), "oleh": args.by or "workflow psm",
             "catatan": args.note or ""}
    section = sections[SEC_FAKTA]
    replaced = False
    out = []
    for line in section:
        p = parse_fakta(line)
        if p and p.get("kind") == args.kind and p.get("key") == args.key:
            if not replaced:  # upsert by (kind,key) — terbaru menang
                out.append(render_fakta(fakta))
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out = [ln for ln in out if ln.strip()] or out
        out.append(render_fakta(fakta))
    sections[SEC_FAKTA] = out
    stamp_updated(head, args.by, doc_lang(args, path))
    write_atomic(path, render_doc(head, sections, order))
    ack(path, sections)
    return 0


def cmd_drop(args) -> int:
    if args.kind not in KINDS:
        print(f"error: --kind '{args.kind}' tak dikenal; pilih {'|'.join(KINDS)}", file=sys.stderr)
        return 2
    path = resolve(args)
    doc = load_doc(path, args)
    if isinstance(doc, int):
        return doc
    head, sections, order = doc
    section = sections[SEC_FAKTA]
    out = []
    for line in section:
        p = parse_fakta(line)
        if p and p.get("kind") == args.kind and p.get("key") == args.key:
            continue
        out.append(line)
    sections[SEC_FAKTA] = out
    stamp_updated(head, args.by, doc_lang(args, path))
    write_atomic(path, render_doc(head, sections, order))
    ack(path, sections)
    return 0


def build_present(inv):
    """Present-set dari inventaris — identik reconcile_plan (ps-module-inventory.py).

    implemented_hooks berprefiks 'hook' (mis. 'hookDisplayHeader'); normalkan ke
    bentuk bare + lowercase agar cocok dengan registered_hooks (case-insensitive).
    """
    hooks = {h.lower() for h in inv.get("registered_hooks", [])}
    hooks |= {re.sub(r"^hook", "", h, flags=re.IGNORECASE).lower()
              for h in inv.get("implemented_hooks", [])}
    oms = inv.get("object_models", [])
    # class: ObjectModel + controller + class utama module — ketiganya Emit
    # inventaris; tanpa controller/utama, klaim sah atasnya jadi drift palsu
    classes = {o["class"] for o in oms if o.get("class")}
    classes |= {c["class"] for c in inv.get("controllers", []) if c.get("class")}
    if inv.get("module_class"):
        classes.add(inv["module_class"])
    # table: deklarasi ObjectModel + CREATE TABLE mentah (tabel warisan/peta
    # tanpa ObjectModel cuma terbukti lewat SQL-nya sendiri)
    tables = {o["table"] for o in oms if o.get("table")}
    tables |= {t for t in inv.get("tables", []) if t}
    return {
        "hook": hooks,
        "table": tables,
        "class": classes,
        "file": set(inv.get("files", [])),
    }


def cmd_reconcile(args) -> int:
    path = resolve(args)
    doc = load_doc(path, args)
    if isinstance(doc, int):
        return doc
    _, sections, _ = doc
    src = sys.stdin.read() if args.inventory == "-" else None
    try:
        inv = json.loads(src if src is not None
                         else Path(args.inventory).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"error: gagal baca inventaris {args.inventory}: {e}", file=sys.stderr)
        return 2
    mod = module_name(args, path)
    if inv.get("module") and inv["module"] != mod:
        print(f"error: inventaris untuk module '{inv['module']}' != konteks '{mod}' "
              "— pasangan salah", file=sys.stderr)
        return 2

    present = build_present(inv)
    drift, claimed = [], {k: set() for k in KINDS}
    for i, p in fakta_lines(sections[SEC_FAKTA]):
        if not p:  # baris Fakta rusak = artefak salah -> drift, bukan invokasi salah -> rc=2
            drift.append({"kind": "claim_malformed", "fact_kind": None, "key": None,
                          "detail": f"baris Fakta di seksi fakta (psm:fakta) tak bisa di-parse "
                                    f"(baris ke-{i + 1} seksi) — perbaiki lewat claim/drop"})
            continue
        kind, key, status = p["kind"], p["key"], p.get("status", "")
        if kind not in KINDS:
            drift.append({"kind": "claim_malformed", "fact_kind": kind, "key": key,
                          "detail": f"kind '{kind}' tak dikenal; pilih {'|'.join(KINDS)}"})
            continue
        if status == "planned":  # belum diterapkan — bukan klaim atas bukti
            continue
        claimed[kind].add(key.lower() if kind == "hook" else key)
        # key class boleh 'Class::member'; yang terbukti di inventaris = kelasnya
        probe = key.split("::", 1)[0] if kind == "class" else key
        hit = (probe.lower() if kind == "hook" else probe) in present[kind]
        if status == "live" and not hit:
            drift.append({"kind": "live_but_missing", "fact_kind": kind, "key": key,
                          "detail": f"{kind} '{key}' diklaim live tapi tak ada di inventaris"})
        elif status == "retired" and hit:
            drift.append({"kind": "retired_but_present", "fact_kind": kind, "key": key,
                          "detail": f"{kind} '{key}' diklaim retired tapi muncul lagi di inventaris"})
        elif status not in STATUSES:
            drift.append({"kind": "claim_malformed", "fact_kind": kind, "key": key,
                          "detail": f"status '{status}' tak dikenal; pilih {'|'.join(STATUSES)}"})

    # uncovered INFORMASIONAL, tak pernah rc=1: konteks adalah lapis tak-terderivasi,
    # bukan cermin lengkap inventaris. Menjadikannya drift = tiap run merah sejak hari pertama.
    uncovered = {k: sorted(present[k] - claimed[k]) for k in KINDS}
    result = {
        "module": mod, "context": str(path), "ok": not drift,
        "claims_checked": sum(len(v) for v in claimed.values()),
        "drift": drift, "uncovered": uncovered,
        "note": "uncovered = fakta inventaris tanpa klaim; informasi, bukan drift. "
                "Keputusan atas drift milik model.",
    }
    out = json.dumps(result, indent=2, ensure_ascii=False)
    (Path(args.output).write_text(out, encoding="utf-8") if args.output else print(out))
    return 0 if result["ok"] else 1


def read_multistore(text, today_iso):
    """Terapkan MULTISTORE_RULE atas teks artefak -> dict hasil (tanpa module/context)."""
    _, sections, _ = split_sections(text)
    best, malformed, future = None, [], []
    for line in sections.get(SEC_KEPUTUSAN, []):
        m = MULTISTORE_RE.match(line)
        valid_date = None
        if m:
            try:
                valid_date = date.fromisoformat(m.group(1)).isoformat()
            except ValueError:
                valid_date = None
        if not m or valid_date is None:
            if MULTISTORE_NEAR_RE.search(line):
                malformed.append(line)
            continue
        if valid_date > today_iso:
            future.append(line)
            continue
        if best is None or valid_date >= best[0]:  # tanggal sama -> baris terakhir
            best = (valid_date, m.group(2), line)
    return {"exists": True, "value": best[1] if best else "none", "date": best[0] if best else None,
            "line": best[2] if best else None, "malformed": malformed, "future": future}


def multistore_default(args, path: Path):
    """(default 'ya'|'tidak', sumbernya) atau melempar RuntimeError bila resolver gagal."""
    if args.default:
        return args.default, "argument"
    for parent in path.resolve().parents:
        resolver = parent / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
        if resolver.is_file():
            cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(parent),
                                 "--key", "psm_multistore_default"], capture_output=True, text=True)
            value = cp.stdout.strip()
            if cp.returncode != 0 or value not in ("ya", "tidak"):
                raise RuntimeError(cp.stderr.strip() or f"resolver mengembalikan {value!r}")
            return value, "config"
    return "tidak", "shipped"


def reference_day(args):
    """Tanggal acuan (--today atau hari ini) sebagai ISO, atau None + pesan bila tak sah."""
    today_iso = args.today or today()
    try:
        date.fromisoformat(today_iso)
    except ValueError:
        print(f"error: --today harus YYYY-MM-DD, dapat {today_iso!r}", file=sys.stderr)
        return None
    return today_iso


def multistore_state(path: Path, today_iso, default):
    """Keputusan + nilai efektif satu artefak (tanpa module/context/default)."""
    if path.exists():
        result = read_multistore(path.read_text(encoding="utf-8", errors="replace"), today_iso)
    else:
        result = {"exists": False, "value": "none", "date": None, "line": None,
                  "malformed": [], "future": []}
    decided = result["value"] != "none"
    return {**result, "effective": result["value"] if decided else default,
            "source": "keputusan" if decided else "default",
            "differs_from_default": decided and result["value"] != default}


def cmd_multistore(args) -> int:
    today_iso = reference_day(args)
    if today_iso is None:
        return 2
    if args.all:
        return multistore_all(args, today_iso)
    path = resolve(args)
    try:
        default, default_source = multistore_default(args, path)
    except RuntimeError as e:
        print(f"error: psm_multistore_default tak terbaca, nilai efektif tak diketahui: {e}", file=sys.stderr)
        return 1
    state = multistore_state(path, today_iso, default)
    out = {"module": module_name(args, path), "context": str(path),
           **{k: state[k] for k in ("exists", "value", "date", "line", "malformed", "future")},
           "default": default, "default_source": default_source,
           **{k: state[k] for k in ("effective", "source", "differs_from_default")}}
    print(json.dumps(out, ensure_ascii=False))
    return 0


def multistore_all(args, today_iso) -> int:
    """Semua module di <memory-dir>/projects dalam satu keluaran (lihat MULTISTORE_RULE)."""
    if not args.memory_dir or args.module:
        print("error: --all dipakai dengan --memory-dir saja (tanpa --module / --path)", file=sys.stderr)
        return 2
    projects = Path(args.memory_dir) / "projects"
    try:
        default, default_source = multistore_default(args, projects / "_.md")
    except RuntimeError as e:
        print(f"error: psm_multistore_default tak terbaca, nilai efektif tak diketahui: {e}", file=sys.stderr)
        return 1
    modules = []
    for path in sorted(projects.glob("*.md")) if projects.is_dir() else []:
        if path.name.startswith("_"):  # catatan non-module (mis. preferensi pengguna)
            continue
        state = multistore_state(path, today_iso, default)
        modules.append({"module": path.stem,
                        **{k: state[k] for k in ("value", "date", "effective", "source",
                                                 "differs_from_default", "malformed", "future")}})
    print(json.dumps({"memory_dir": str(Path(args.memory_dir)), "default": default,
                      "default_source": default_source, "modules": modules,
                      "differs_from_default": [m["module"] for m in modules if m["differs_from_default"]],
                      "malformed": [m["module"] for m in modules if m["malformed"]]},
                     indent=2, ensure_ascii=False))
    return 0


def cmd_multistore_set(args) -> int:
    """Tambahkan satu baris keputusan multistore berbentuk sah (lihat MULTISTORE_RULE)."""
    reason = " ".join((args.reason or "").split())  # satu baris; baris baru jadi spasi
    if not reason:
        print("error: --reason kosong — keputusan tanpa alasan tak ditulis", file=sys.stderr)
        return 2
    today_iso = reference_day(args)
    if today_iso is None:
        return 2
    path = resolve(args)
    doc = load_doc(path, args, autoinit_by=args.by or "workflow psm")
    if isinstance(doc, int):
        return doc
    head, sections, order = doc
    before = read_multistore(render_doc(head, sections, order), today_iso)
    report = {"ok": True, "context": str(path), "module": module_name(args, path),
              "previous": before["value"], "malformed": before["malformed"], "future": before["future"]}
    if before["value"] == args.value and not args.even_if_same:
        print(json.dumps({**report, "written": False, "line": before["line"],
                          "why": "sama dengan keputusan terbaru"}, ensure_ascii=False))
        return 0
    line = f"- {today_iso} — multistore={args.value}: {reason}"
    if not MULTISTORE_RE.match(line):  # jaring: baris yang ditulis harus yang dibaca
        print(f"error: baris yang akan ditulis tak lolos bentuk: {line!r}", file=sys.stderr)
        return 2
    body = list(sections[SEC_KEPUTUSAN])
    while body and not body[-1].strip():
        body.pop()
    body.append(line)  # selalu terakhir: tanggal sama -> baris terakhir menang
    sections[SEC_KEPUTUSAN] = body
    stamp_updated(head, args.by, doc_lang(args, path))
    write_atomic(path, render_doc(head, sections, order))
    print(json.dumps({**report, "written": True, "line": line, "value": args.value},
                     ensure_ascii=False))
    return 0


# --- gabung tiga arah (kerja paralel) ---------------------------------------

MERGE_RULE = """\
Gabung tiga arah artefak konteks module sesudah dua branch menulisnya (kerja paralel:
psm-develop/references/parallel.md). Dipanggil `ps-parallel.py merge`; bisa juga langsung:
  merge --base <file|-> --ours <file> --theirs <file> -o <hasil>     ('-' = tak ada dasar)
- Jurnal dan seksi prosa: sisi kita, lalu tiap blok baris yang ditambahkan sisi mereka (entri
  berulang dan blok kode utuh; blok yang ditambahkan kedua sisi persis sama masuk sekali); baris
  yang dihapus satu sisi dan tak diubah sisi lain ikut terhapus. Seksi prosa yang diubah kedua
  sisi disebut di 'prose_merged': baca ulang.
- Fakta: per (kind,key). Berubah di satu sisi -> sisi itu. Berubah di dua sisi dengan isi
  berbeda -> 'sejak' terbaru menang (sama: sisi mereka). Dihapus satu sisi dan diubah sisi lain
  -> yang diubah dipertahankan. Keduanya dilaporkan di 'fact_conflicts'.
- Keputusan: baris kedua sisi dipertahankan. Nilai multistore terakhir yang ditambahkan tiap
  sisi berbeda -> 'multistore_conflict': true dan rc=1 — nilai mana yang berlaku keputusan
  pengguna (tulis lewat multistore-set), bukan urutan merge. Hanya satu sisi yang memutuskan dan
  nilai berlaku bergeser -> 'multistore_one_sided': true (fungsi sisi lain dirancang di bawah
  nilai sebelumnya).
Keluaran: {"ok", "output", "fact_conflicts": [...], "multistore_conflict": bool,
"multistore_one_sided": bool, "prose_merged": [seksi], "multistore": nilai hasil gabung}.
rc=0 bersih; rc=1 ada multistore_conflict; rc=2 input salah.
"""


def added_blocks(base, side):
    """Blok baris yang ditambahkan `side` terhadap `base`, dan indeks baris `base` yang dibuangnya."""
    blocks, gone = [], set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, side, autojunk=False).get_opcodes():
        if tag in ("insert", "replace"):
            blocks.append(side[j1:j2])
        if tag in ("delete", "replace"):
            gone.update(range(i1, i2))
    return blocks, gone


def trim_blank(block):
    block = list(block)
    while block and not block[0].strip():
        block.pop(0)
    while block and not block[-1].strip():
        block.pop()
    return block


def merge_lines(base, ours, theirs):
    """Gabung tiga arah daftar baris yang urutannya kronologis/longgar (jurnal, prosa): sisi kita,
    lalu tiap blok yang ditambahkan sisi mereka.

    Berbasis urutan, bukan himpunan: entri jurnal yang berulang dan pagar blok kode tidak hilang.
    Blok yang ditambahkan kedua sisi persis sama masuk sekali. Baris dasar yang dibuang sisi
    mereka dan tak kita ubah ikut hilang."""
    ours_blocks = [trim_blank(b) for b in added_blocks(base, ours)[0]]
    their_blocks, their_gone = added_blocks(base, theirs)
    drop = set()
    for tag, i1, i2, j1, _j2 in difflib.SequenceMatcher(None, base, ours, autojunk=False).get_opcodes():
        if tag == "equal":
            drop.update(j1 + (i - i1) for i in range(i1, i2) if i in their_gone and base[i].strip())
    out = [ln for idx, ln in enumerate(ours) if idx not in drop]
    tail = []
    while out and not out[-1].strip():  # baris kosong penutup tetap di ujung
        tail.append(out.pop())
    for block in their_blocks:
        core = trim_blank(block)
        if not core or core in ours_blocks:
            continue
        # Awal blok yang sudah kita tambahkan sendiri (dua sisi mulai dari baris yang sama) tak
        # diulang — kecuali potongannya membelah blok kode berpagar.
        shared = max((next((i for i, (a, b) in enumerate(zip(core, mine)) if a != b),
                           min(len(core), len(mine))) for mine in ours_blocks), default=0)
        if shared and sum(ln.lstrip().startswith("```") for ln in core[:shared]) % 2 == 0:
            core = trim_blank(core[shared:])
        out += core
    return out + tail[::-1]


def merge_fakta(base, ours, theirs):
    """Gabung seksi fakta per (kind,key) -> (baris, konflik)."""
    def index(section):
        facts, other = {}, []
        for ln in section:
            f = parse_fakta(ln)
            if f:
                facts[(f["kind"], f["key"])] = (f, ln)
            else:
                other.append(ln)
        return facts, other

    (bf, bo), (of, oo), (tf, to) = index(base), index(ours), index(theirs)
    conflicts, merged = [], {}
    for key in list(of) + [k for k in tf if k not in of]:
        b, o, t = bf.get(key), of.get(key), tf.get(key)
        if o and t:
            if o[1] == t[1] or (b and t[1] == b[1]):
                merged[key] = o
            elif b and o[1] == b[1]:
                merged[key] = t
            else:  # dua sisi mengubah/menambah dengan isi berbeda
                pick = o if (o[0].get("sejak") or "") > (t[0].get("sejak") or "") else t
                merged[key] = pick
                conflicts.append({"kind": key[0], "key": key[1], "ours": o[1].strip(),
                                  "theirs": t[1].strip(), "kept": pick[1].strip()})
        else:
            side = o or t
            if b and b[1] == side[1]:  # dihapus satu sisi dan tak diubah sisi lain -> hilang
                continue
            merged[key] = side
            if b:  # dihapus satu sisi, diubah sisi lain: yang diubah dipertahankan, dilaporkan
                conflicts.append({"kind": key[0], "key": key[1], "kept": side[1].strip(),
                                  "ours": o[1].strip() if o else None,
                                  "theirs": t[1].strip() if t else None,
                                  "why": "dihapus satu sisi, diubah sisi lain"})
    lines = [ln for ln in merge_lines(bo, oo, to) if ln.strip()]
    return lines + [ln for _f, ln in merged.values()], conflicts


def merge_context(base_text, ours_text, theirs_text, today_iso):
    """-> (teks gabungan, laporan). Aturan: MERGE_RULE."""
    bh, bs, _bo = split_sections(base_text) if base_text else ([], {}, {})
    oh, osec, oorder = split_sections(ours_text)
    th, tsec, torder = split_sections(theirs_text)
    head = th if (oh == bh and th != bh) else oh
    order = dict(oorder)
    for key, title in torder.items():
        order.setdefault(key, title)
    sections, conflicts, prose = {}, [], []
    for key in order:
        b, o, t = bs.get(key, []), osec.get(key, []), tsec.get(key, [])
        if key == SEC_FAKTA:
            sections[key], conflicts = merge_fakta(b, o, t)
        elif o == t or t == b:
            sections[key] = o
        elif o == b:
            sections[key] = t
        else:
            sections[key] = merge_lines(b, o, t)
            if key not in (SEC_JURNAL, SEC_KEPUTUSAN):
                prose.append(key)
    text = render_doc(head, sections, order)

    def last_new(side_sections):
        """Nilai multistore TERAKHIR yang ditambahkan sisi ini (baris sah, tak ada di dasar): itu
        yang berlaku di sisi tersebut. None bila sisi ini tak menambah keputusan."""
        blocks, _gone = added_blocks(bs.get(SEC_KEPUTUSAN, []), side_sections.get(SEC_KEPUTUSAN, []))
        values = [m.group(2) for block in blocks for ln in block for m in [MULTISTORE_RE.match(ln)] if m]
        return values[-1] if values else None

    ours_new, theirs_new = last_new(osec), last_new(tsec)
    clash = bool(ours_new and theirs_new and ours_new != theirs_new)
    value = read_multistore(text, today_iso)["value"]
    before = read_multistore(base_text, today_iso)["value"] if base_text else None
    # Satu sisi saja memutuskan, dan nilainya menggeser yang berlaku: fungsi sisi lain dirancang di
    # bawah nilai lama (keputusan dasar atau default project) — pemanggil perlu meninjaunya.
    one_sided = bool(ours_new) != bool(theirs_new) and value != before
    return text, {"fact_conflicts": conflicts, "multistore_conflict": clash,
                  "multistore_one_sided": one_sided, "prose_merged": prose, "multistore": value}


def cmd_merge(args) -> int:
    def read(path, optional=False):
        if optional and path == "-":
            return ""
        return Path(path).read_text(encoding="utf-8", errors="replace")
    try:
        base, ours, theirs = read(args.base, True), read(args.ours), read(args.theirs)
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for name, text in (("--ours", ours), ("--theirs", theirs)):
        if not text.lstrip().startswith("#"):
            print(f"error: {name} tak punya H1 — bukan artefak konteks module", file=sys.stderr)
            return 2
    text, report = merge_context(base, ours, theirs, today())
    out = Path(args.output)
    try:
        write_atomic(out, text)
    except OSError as e:
        print(f"error: tak bisa menulis {out}: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"ok": not report["multistore_conflict"], "output": str(out), **report},
                     ensure_ascii=False))
    return 1 if report["multistore_conflict"] else 0


def cmd_brief(args) -> int:
    path = resolve(args)
    if not path.exists():
        print(f"error: {path} tak ada", file=sys.stderr)
        return 2
    head, sections, order = split_sections(path.read_text(encoding="utf-8", errors="replace"))
    keep = {k: t for k, t in order.items() if k not in (SEC_JURNAL, SEC_RINGKASAN)}
    text = render_doc(head, {k: sections[k] for k in keep}, keep)
    if args.output:
        write_atomic(Path(args.output), text)
        print(json.dumps({"ok": True, "context": str(path), "output": args.output,
                          "sections": list(keep)}, ensure_ascii=False))
    else:
        sys.stdout.write(text)
    return 0


def add_target(sp) -> None:
    """Tiap subcommand mengalamati artefak sama: folder KB + nama module, atau path eksplisit."""
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--memory-dir", help="folder KB psm; artefak = <memory-dir>/projects/<module>.md")
    g.add_argument("--path", help="path artefak eksplisit (alternatif --memory-dir)")
    sp.add_argument("--module", help="nama module (wajib bersama --memory-dir)")
    sp.add_argument("--lang", help="bahasa dokumen untuk kerangka/judul baru (mis. English); "
                    "default: document_output_language dari config psm, else English")


def main() -> int:
    p = argparse.ArgumentParser(
        description="Rawat konteks per-module PrestaShop (lapis tak-terderivasi) -> satu file .md.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=MARKER_SCHEMA)
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init", help="buat artefak berkerangka (rc=2 bila sudah ada)")
    add_target(pi)
    pi.add_argument("--source", help="sumber seed untuk baris provenance")
    pi.set_defaults(func=cmd_init)

    pn = sub.add_parser("note", help="tambah satu entri seksi jurnal (psm:jurnal) di akhir (auto-init)")
    add_target(pn)
    pn.add_argument("--text", required=True)
    pn.add_argument("--type", help="jenis entri, dirender jadi tag inline")
    pn.add_argument("--by", help="skill/agen penulis entri")
    pn.set_defaults(func=cmd_note)

    pc = sub.add_parser("claim", help="upsert satu Fakta by (kind,key) di seksi fakta (psm:fakta) (auto-init)")
    add_target(pc)
    pc.add_argument("--kind", required=True, choices=KINDS, metavar="KIND",
                    help=f"salah satu: {'|'.join(KINDS)}")
    pc.add_argument("--key", required=True, help="identifier (nama hook/tabel/class/path file)")
    pc.add_argument("--status", required=True, choices=STATUSES, metavar="STATUS",
                    help=f"salah satu: {'|'.join(STATUSES)}")
    pc.add_argument("--since", help="tanggal YYYY-MM-DD (default: hari ini)")
    pc.add_argument("--by", help="skill/agen yang mengklaim")
    pc.add_argument("--note", help="catatan bebas (dirender terakhir, boleh berspasi)")
    pc.set_defaults(func=cmd_claim)

    pd = sub.add_parser("drop", help="hapus satu Fakta by (kind,key)")
    add_target(pd)
    pd.add_argument("--kind", required=True, choices=KINDS, metavar="KIND",
                    help=f"salah satu: {'|'.join(KINDS)}")
    pd.add_argument("--key", required=True)
    pd.add_argument("--by", help="skill/agen yang menghapus")
    pd.set_defaults(func=cmd_drop)

    pr = sub.add_parser("reconcile", help="cocokkan Fakta dengan JSON inventaris (rc=1 bila drift)")
    add_target(pr)
    pr.add_argument("--inventory", required=True, metavar="FILE",
                    help="JSON ps-module-inventory.py ('-' = stdin)")
    pr.add_argument("-o", "--output", help="Tulis JSON ke file (default stdout)")
    pr.set_defaults(func=cmd_reconcile)

    pm = sub.add_parser("multistore", help="keputusan multistore yang berlaku (read-only, JSON)",
                        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=MULTISTORE_RULE)
    add_target(pm)
    pm.add_argument("--today", help="tanggal acuan YYYY-MM-DD untuk aturan tanggal-depan (default: hari ini)")
    pm.add_argument("--default", choices=("ya", "tidak"),
                    help="default project bila pemanggil sudah memegangnya (default: resolver config psm)")
    pm.add_argument("--all", action="store_true",
                    help="semua module di <memory-dir>/projects sekaligus (tanpa --module)")
    pm.set_defaults(func=cmd_multistore)

    pb = sub.add_parser("brief", help="cetak artefak tanpa jurnal & ringkasan (read-only; rc=2 bila absen)")
    add_target(pb)
    pb.add_argument("-o", "--output", help="tulis ke file ini (default: stdout)")
    pb.set_defaults(func=cmd_brief)

    ps = sub.add_parser("multistore-set", help="tambah satu baris keputusan multistore (auto-init)",
                        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=MULTISTORE_RULE)
    add_target(ps)
    ps.add_argument("--value", required=True, choices=("ya", "tidak"))
    ps.add_argument("--reason", required=True, help="alasan keputusan, satu baris")
    ps.add_argument("--by", help="skill/pelaku yang menulis (untuk cap 'Updated')")
    ps.add_argument("--even-if-same", action="store_true",
                    help="tulis juga bila nilainya sama dengan keputusan terbaru (alasan baru)")
    ps.add_argument("--today", help="tanggal baris YYYY-MM-DD (default: hari ini)")
    ps.set_defaults(func=cmd_multistore_set)

    pg = sub.add_parser("merge", help="gabung tiga arah artefak konteks dua branch (kerja paralel)",
                        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=MERGE_RULE)
    pg.add_argument("--base", required=True, help="versi leluhur bersama ('-' = tak ada)")
    pg.add_argument("--ours", required=True)
    pg.add_argument("--theirs", required=True)
    pg.add_argument("-o", "--output", required=True, help="file hasil gabungan")
    pg.set_defaults(func=cmd_merge, memory_dir=None, module=None, path=None)

    args = p.parse_args()
    if args.memory_dir and not args.module and not getattr(args, "all", False):
        print("error: --memory-dir butuh --module", file=sys.stderr)
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
