#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Pindai source module PrestaShop terhadap aturan kompatibilitas lintas versi.

Deterministik: input sama -> output sama. Tidak butuh Docker/PHP. Membaca
ruleset dari assets/ps-rules.json (di-embed), mencocokkan regex tiap rule ke
isi file module yang relevan, dan mengeluarkan temuan JSON per versi target.

File yang tak dikirim ke merchant tak ikut memvonis: `.zipignore` di root module
menyaring traversal source DAN pemeriksaan index.php (satu pola per baris, `#`
komentar, `nama/` = folder, sisanya nama file/path relatif, dicocokkan seperti
pembungkus zip: di kedalaman mana pun). Module tanpa `.zipignore` berpindai penuh
seperti sebelumnya. Pola yang dipakai dicatat di `ruleset.dev_paths_filtered`,
supaya run yang lebih bersih terbedakan dari ruleset yang berbeda.

Ini lapisan akurasi #1 (aturan yang diketahui pasti). Lapisan #2 (PHPStan +
coding standard terhadap PS core asli) ditangani ps-flashlight-run.py.
"""
import argparse
import bisect
import functools
import importlib.util
import json
import re
import sys
from pathlib import Path

DEFAULT_RULES = Path(__file__).resolve().parent.parent / "assets" / "ps-rules.json"
# Cerminan `psm_target_versions` (bmod-psm). Konstanta, bukan literal di argparse:
# aturan khas-minor hanya menyala bila target menyebut minor-nya, jadi test perlu
# membandingkan ruleset terhadap daftar ini — dan menyalinnya ke test bikin copy
# yang bisa menyimpang diam-diam dari yang benar-benar dipakai CLI.
DEFAULT_TARGETS = "1.7.8,8.1,9.1"
SCANNED_SUFFIXES = {".php", ".tpl", ".json", ".yml", ".yaml", ".js", ".html", ".twig"}
# Folder yang bukan source module. Satu definisi, dipakai-ulang ps-plan-layers.py.
SKIP_DIRS = {"vendor", "node_modules", ".git"}

# Dev-only: apa yang TIDAK dikirim ke merchant. `.zipignore` di root module adalah
# tempat module menyatakan itu; pembungkus zip lain punya daftar sendiri
# (.gitattributes `export-ignore`, composer.json `archive.exclude`) — dibaca, bukan
# disalin, supaya dua daftar tak bercabang diam-diam.
ZIPIGNORE = ".zipignore"


def is_skipped(path, module_dir):
    """True bila `path` ada DI DALAM folder yang dilewati, RELATIF ke module.

    Komponen relatif, bukan substring & bukan path absolut: substring membuang
    `myvendor/thing.php` (tak pernah dipindai, diam-diam), sedangkan mencocokkan
    path absolut membuang SELURUH module yang kebetulan berada di bawah ancestor
    bernama vendor/ — dua-duanya gagal ke arah yang tak aman.
    """
    try:
        parts = set(Path(path).relative_to(module_dir).parts)
    except ValueError:
        return False
    return bool(SKIP_DIRS & parts)


# Artefak kerja builder yang masih tertinggal di dalam folder module: dokumen
# rencana/ide (ps-plan, psm-develop, psm-ideate) dan fixture Layer 5/e2e. Bukan kode
# yang dikirim ke PrestaShop, bukan sasaran vonis Lapis 1. Tak bisa dititipkan ke
# SKIP_DIRS: ps-plan-layers.py justru MEMBACA artefak ini sebagai input.
ARTIFACT_DIRS = {"tests"}
ARTIFACT_NAMES = (".psm-", "README")


def _rel_parts(path, module_dir):
    """Komponen `path` RELATIF ke `module_dir`; None bila path di luar module_dir.

    Pemilik tunggal komponen relatif untuk kedua gerbang pemilih cakupan
    (is_skipped, is_artifact) — dua-duanya harus melihat komponen relatif, bukan
    substring dan bukan path absolut.
    """
    try:
        return Path(path).relative_to(module_dir).parts
    except ValueError:
        return None


def is_artifact(path, module_dir):
    """True bila `path` dokumen rencana atau fixture uji, BUKAN source module.

    Aturan pola tanpa kunci `files` jatuh ke cabang fallback `iter_files` yang mengambil
    APA SAJA berkas bersambungan dikenal — kalimat dokumen rencana di
    `.psm-develop-plan.json` dan fixture `tests/scenarios/*.json` ikut dinilai, padahal
    keduanya artefak kerja. Komponen RELATIF + awalan nama, sama seperti `is_skipped`:
    `notes.php`/`tests.php` tidak kena, module yang tinggal di bawah ancestor bernama
    `tests/` tetap terpindai penuh, dan berkas DI LUAR `module_dir` selalu False.
    """
    parts = _rel_parts(path, module_dir)
    if parts is None:
        return False
    return bool(ARTIFACT_DIRS & set(parts[:-1])) or path.name.startswith(ARTIFACT_NAMES)


def read_zipignore(module_dir):
    """Pola dev-only dari `.zipignore` di root module; [] bila file itu tak ada.

    Satu pola per baris; baris kosong dan yang berawalan `#` diabaikan. Pola
    berakhiran `/` = folder berikut isinya, sisanya = nama file atau path relatif ke
    module. Urutan dipertahankan: daftar inilah yang dicatat di provenance.
    """
    try:
        raw = (Path(module_dir) / ZIPIGNORE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    pats = []
    for line in raw.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            pats.append(line)
    return pats


def pattern_parts(pattern):
    """Pola -> (komponen path, folder?). `'tests/'` -> (['tests'], True); `'a/b.md'` -> (['a','b.md'], False)."""
    p = pattern.strip()
    folder = p.endswith("/")
    if p.startswith("./"):
        p = p[2:]
    return [c for c in p.split("/") if c and c != "."], folder


def is_dev_path(path, module_dir, patterns):
    """True bila `path` TIDAK dikirim ke merchant: kena salah satu pola `.zipignore`.

    Semantiknya pembungkus zip, bukan path absolut: `tests/` membuang apa pun di bawah
    `tests/` di kedalaman mana pun, `README.md` membuang file bernama itu di kedalaman
    mana pun, `src/Legacy.php` membuang path relatif itu. Komponen RELATIF, bukan
    substring — `mytests/x.php` dan `README.md.bak` harus tetap terpindai, jebakan yang
    sama dengan `vendor/` di is_skipped. Path == module (bagian root) tak pernah kena:
    yang disaring isinya, bukan module itu sendiri.
    """
    if not patterns:
        return False
    try:
        # LIST, bukan tuple `.parts`: tuple tak pernah == list, jadi perbandingan
        # komponen di bawah akan bisu selamanya (filter terbaca sukses, tak menyaring).
        parts = list(Path(path).relative_to(module_dir).parts)
    except ValueError:
        return False
    for pat in patterns:
        comps, folder = pattern_parts(pat)
        if not comps or len(comps) > len(parts):
            continue
        if folder:
            if any(parts[i:i + len(comps)] == comps
                   for i in range(len(parts) - len(comps) + 1)):
                return True
        elif parts[-len(comps):] == comps:
            return True
    return False


RULE_GROUPS = [
    "forbidden_dependencies_ps9", "removed_classes_methods", "removed_hooks",
    "removed_constants", "forbidden_functions", "structure", "smarty",
    # Jebakan core yang SAMA di semua versi (metode yang tak pernah ada, Db::getRow + LIMIT):
    # bukan "dihapus di versi X", jadi tak cocok di grup removed_* — affects-nya 1.7/8/9.
    "core_api_traps",
]


def key_major(key):
    """Major dari sebuah affects-key: '9.1' -> '9', '1.7.8' -> '1.7', '9' -> '9'.

    `1.7` diperlakukan sebagai satu major karena begitulah PrestaShop menomori
    cabangnya: 1.6 dan 1.7 dua dunia berbeda, sementara 1.7.8 minor dari 1.7.
    """
    key = str(key).strip()
    return "1.7" if key.startswith("1.7") else key.split(".")[0]


def is_domain_key(key):
    """True bila `key` sah sebagai `affects`: major, atau minor `<major>.<angka>`.

    Digerbang lewat BENTUK, bukan daftar minor tertutup. Daftar yang di-hardcode
    basi tiap rilis PrestaShop lalu menolak aturan yang sah — persis kelas drift
    yang bikin `psm_target_versions` harus disinkronkan di banyak tempat. Yang
    tetap dijaga adalah alasan gerbang ini ada: minor HARUS bercabang dari major
    yang dikenal ruleset, sehingga 'PS9'/'9.x'/'nine' tetap ditolak alih-alih
    diam-diam tak pernah menyala.

    Satu tingkat minor saja ('9.1', bukan '9.1.4'): itu granularitas yang
    dihasilkan norm_versions dari versi target, jadi key yang lebih dalam tak
    akan pernah punya pasangan — bentuk kegagalan-diam yang sama.
    """
    if not isinstance(key, str):
        return False
    key = key.strip()
    if key in MAJOR_KEYS:
        return True
    major = key_major(key)
    if major not in MAJOR_KEYS:
        return False
    return re.fullmatch(r"\.\d+", key[len(major):]) is not None


def norm_versions(targets):
    """Petakan versi target ke SEMUA affects-key yang berlaku baginya: major + minor.

    '9.1' -> ('9', '9.1'); '1.7.8.11' -> ('1.7', '1.7.8'); '9' -> ('9',).

    Dulu ini cuma menghasilkan major, jadi beda perilaku antar-minor mustahil
    ditulis sebagai aturan: `affects: ["9.1"]` ditolak skema, sementara menulisnya
    `["9"]` membuatnya menyala juga di 9.0 (temuan palsu). Hummingbird/Bootstrap 5
    yang hadir di 9.1 tapi tidak di 9.0 adalah kasus nyatanya.

    Target tanpa komponen minor ('9') cuma menghasilkan major — aturan khas-minor
    tak menyala baginya. Itu dilaporkan lewat `minor_rules_skipped`, tidak didiamkan.
    """
    out = []
    for t in targets:
        t = t.strip()
        major = key_major(t)
        rest = t[len(major):].lstrip(".")
        first = rest.split(".")[0] if rest else ""
        out.append((t, (major, f"{major}.{first}") if first.isdigit() else (major,)))
    return out


def _minor_no(key):
    """Angka minor sebuah key ('9.2' -> 2, '1.7.8' -> 8); None bila key-nya major."""
    major = key_major(key)
    rest = str(key)[len(major):].lstrip(".")
    return int(rest) if rest.isdigit() else None


def affects_match(affect, keys):
    """Aturan ber-`affects` ini berlaku untuk versi ber-`keys` (hasil norm_versions)?

    Major key cocok persis. Minor key berarti "SEJAK minor itu, dalam major yang sama":
    `affects: ['9.1']` menyala untuk target 9.1 DAN 9.2. Perilaku yang lahir di satu minor
    (Hummingbird default, displaySearch hilang, theme literal jadi error Validator) tetap
    ada di minor berikutnya; dulu cocoknya persis, jadi target 9.2 diam-diam kehilangan
    semua aturan 9.1. Target tanpa minor ('9') tetap tak menyalakannya — dilaporkan
    lewat minor_rules_skipped, seperti sebelumnya.
    """
    if affect in keys:
        return True
    want = _minor_no(affect) if isinstance(affect, str) else None
    if want is None or len(keys) < 2 or key_major(affect) != keys[0]:
        return False
    have = _minor_no(keys[1])
    return have is not None and have >= want


def _extends_module(path):
    """True bila file PHP ini mendeklarasikan class turunan Module."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return re.search(r"extends\s+Module\b", text) is not None


def find_main_file(module_dir):
    """Main module file + alasan bila tak ketemu. Return (path|None, reason|None).

    Konvensi PrestaShop: <namafolder>.php. Bila tak ada, jangan langsung menyerah —
    pilih root .php yang isinya `extends Module`. Penyempitan itu deterministik dan
    menyelesaikan kasus paling lumrah tanpa judgment: folder hasil clone/unzip sering
    bernama mymod-master sementara file utamanya tetap mymod.php.

    Alasannya DIBEDAKAN karena konsumennya beda. `no_php_at_root` = memang bukan module
    PrestaShop; itu satu-satunya yang layak menghentikan run. `ambiguous_main_file` =
    ada kandidat tapi skrip tak bisa memilih — pertanyaan makna, wilayah model. Dulu
    keduanya dilebur jadi `main_file_found: false` yang menghentikan run, jadi module
    nyata yang namanya tak cocok divonis "bukan module PrestaShop".
    """
    cand = module_dir / f"{module_dir.name}.php"
    if cand.is_file():
        return cand, None
    php_root = [p for p in module_dir.glob("*.php") if p.name != "index.php"]
    if not php_root:
        return None, "no_php_at_root"
    if len(php_root) == 1:
        return php_root[0], None
    extends = [p for p in php_root if _extends_module(p)]
    if len(extends) == 1:
        return extends[0], None
    return None, "ambiguous_main_file"


def ruleset_provenance(paths, dev_paths_filtered=()):
    """Jejak ruleset yang MEMPRODUKSI vonis ini: daftar file + mtime termuda.

    Vonis Lapis 1 punya DUA input — source module DAN ruleset — tapi pra-pass kesegaran
    dulu hanya men-stat yang pertama. Akibatnya aturan knowledge-base yang baru ditambahkan
    tak pernah menyala: file lapis lama dinilai "lebih baru dari module" lalu dipakai ulang
    dan melaporkan pass, sementara SKILL.md justru melarang model menilai kesegaran sendiri.
    Dicatat di output supaya reuse diputuskan dari yang DIAKUI file itu, bukan diturunkan
    ulang oleh pembacanya.

    `dev_paths_filtered` ikut dicatat karena ia menggeser vonis tanpa satu pun byte ruleset
    berubah: pola `.zipignore` yang berbeda membuat hasil lebih bersih, dan tanpa itu run
    seperti itu tak terbedakan dari ruleset lain. [] = tak ada `.zipignore`, pindai penuh.
    """
    files = sorted(str(Path(p).resolve()) for p in paths if p)
    newest = 0.0
    for f in files:
        try:
            newest = max(newest, Path(f).stat().st_mtime)
        except OSError:
            pass
    return {"files": files, "mtime": newest,
            "dev_paths_filtered": list(dict.fromkeys(dev_paths_filtered))}


def iter_files(module_dir, glob_filters, dev_paths=()):
    # Cabang glob (`files: ["*.php"]`, jalur yang dipakai aturan knowledge-base) dulu TAK
    # menyaring sama sekali: satu `eval(` di vendor/ pihak-ketiga memblok module yang
    # source-nya bersih. Skip dipakai di KEDUA cabang — satu definisi, is_skipped — dan
    # begitu pula `dev_paths`: apa yang tak sampai ke merchant tak berhak memvonis.
    if glob_filters and "__MAIN__" not in glob_filters:
        seen = set()
        for g in glob_filters:
            for p in module_dir.rglob(g):
                if (p.is_file() and p not in seen and not is_skipped(p, module_dir)
                        and not is_dev_path(p, module_dir, dev_paths)):
                    seen.add(p)
                    yield p
        return
    # Fallback (aturan TANPA `files`): berkas bersambungan-suffix apa pun, termasuk
    # dokumen rencana & fixture uji — artefak kerja, bukan source, disaring is_artifact.
    # Cabang glob di ATAS sengaja TAK memakai saringan ini: aturan yang menyebut `files`
    # memilih cakupannya sendiri (mis. aturan `composer.json`).
    for p in module_dir.rglob("*"):
        if (p.is_file()
                and p.suffix.lower() in SCANNED_SUFFIXES
                and not is_skipped(p, module_dir)
                and not is_artifact(p, module_dir)
                and not is_dev_path(p, module_dir, dev_paths)):
            yield p


# Pasangan pembuka/penutup komentar per keluarga file. Kunci = suffix; `line` = komentar
# sampai akhir baris, `block` = pasangan (buka, tutup).
_COMMENT_SYNTAX = {
    ".php":  {"line": ("//", "#"), "block": (("/*", "*/"),), "quotes": "'\""},
    ".js":   {"line": ("//",),     "block": (("/*", "*/"),), "quotes": "'\"`"},
    ".tpl":  {"line": (),          "block": (("{*", "*}"),), "quotes": ""},
    ".twig": {"line": (),          "block": (("{#", "#}"),), "quotes": ""},
    ".html": {"line": (),          "block": (("<!--", "-->"),), "quotes": ""},
    ".yml":  {"line": ("#",),      "block": (), "quotes": "'\""},
    ".yaml": {"line": ("#",),      "block": (), "quotes": "'\""},
}


def blank_comments(text, suffix):
    """Ganti ISI KOMENTAR dengan spasi, pertahankan panjang & jumlah baris.

    Kenapa ada: pattern rule mencocokkan baris MENTAH, jadi komentar migrasi seperti
    `// legacy: Tools::jsonEncode dihapus di PS9, pakai json_encode` menghasilkan temuan
    severity=error yang MEMBLOK — padahal ia justru jejak migrasi yang benar. Audiens skill
    ini adalah module yang sedang dibawa lintas 1.7/8/9 (sering oleh psm-cross-version),
    tempat komentar semacam itu dan cabang legacy ter-comment memang hidup. Temuan static
    selalu konklusif dan SKILL.md melarang model menilai ulang vonis skrip, jadi false
    positive di sini menjatuhkan `ready` tanpa jalan keluar.

    Panjang dipertahankan (bukan baris dibuang) supaya nomor baris temuan tetap menunjuk
    baris yang benar, dan `snippet` tetap diambil dari teks ASLI supaya operator membaca
    kode sungguhan, bukan spasi.

    ISI STRING SENGAJA TIDAK DIKOSONGKAN — hanya dilacak supaya `//` di dalam
    `"http://x"` tak salah dibaca sebagai pembuka komentar. Aturan `kind=hook` mencocokkan
    nama hook yang memang hidup DI DALAM string (`registerHook('actionAdmin...')`), dan
    `smarty-hardcoded-theme` mencocokkan kutipnya sendiri; mengosongkan string akan
    mematikan keduanya. Konsekuensi jujur: pola yang muncul di dalam literal string tetap
    dilaporkan. Heredoc/nowdoc PHP juga tak dilacak.
    """
    syn = _COMMENT_SYNTAX.get(suffix)
    if not syn:
        return text
    # Lompat langsung ke token berikutnya (kutip, pembuka blok, pembuka baris) lewat regex,
    # bukan memeriksa tiap karakter: loop per-karakter dulu memakan ~88% waktu pindai
    # module besar (iqitelementor: 210 dari 239 detik). Prioritas di posisi token sama
    # persis dgn loop lama: kutip dulu, lalu blok (urutan deklarasi), lalu baris.
    special = _comment_regex(suffix)
    out = []
    pos = 0  # teks [pos, i) sudah aman disalin apa adanya
    i, n = 0, len(text)
    quotes = syn["quotes"]
    while i < n:
        m = special.search(text, i)
        if not m:
            break
        i = m.start()
        ch = text[i]
        if ch in quotes:
            closer = _quote_regex(ch)
            j = i + 1
            while True:
                q = closer.search(text, j)
                if not q:
                    j = n
                    break
                if q.group() == "\\":
                    j = q.start() + 2
                    continue
                j = q.end()
                break
            i = j
            continue
        hit = None
        for op, cl in syn["block"]:
            if text.startswith(op, i):
                end = text.find(cl, i + len(op))
                hit = n if end == -1 else end + len(cl)
                break
        if hit is None:
            for op in syn["line"]:
                if text.startswith(op, i):
                    end = text.find("\n", i)
                    hit = n if end == -1 else end
                    break
        out.append(text[pos:i])
        out.append(_NON_NEWLINE.sub(" ", text[i:hit]))
        pos = i = hit
    out.append(text[pos:])
    return "".join(out)


_NON_NEWLINE = re.compile(r"[^\n]")


@functools.lru_cache(maxsize=None)
def _comment_regex(suffix):
    syn = _COMMENT_SYNTAX[suffix]
    toks = list(syn["quotes"]) + [op for op, _cl in syn["block"]] + list(syn["line"])
    return re.compile("|".join(re.escape(t) for t in toks))


@functools.lru_cache(maxsize=None)
def _quote_regex(quote_ch):
    return re.compile(r"\\|" + re.escape(quote_ch))


class ScanCache:
    """Memo SATU run pindai: daftar file per cakupan glob & teks (asli + tanpa komentar) per file.

    Tanpa memo, tiap aturan x tiap versi membaca ulang & mengosongkan komentar file yang
    sama: iqitelementor (~330 file teks, puluhan aturan, 3 versi) memanggil blank_comments
    17.503x untuk ~330 file unik. Isi file tak berubah selama satu run, jadi satu kali
    per file cukup. Satu instance per run — jangan dipakai lintas module/run.
    """

    def __init__(self):
        self.files = {}
        self.texts = {}
        self.guards = {}

    def guard_map(self, fpath, scan_text):
        """Struktur blok file PHP, dibangun saat pertama dibutuhkan (hanya file yang punya temuan)."""
        if fpath not in self.guards:
            self.guards[fpath] = GuardMap(scan_text)
        return self.guards[fpath]

    def iter_files(self, module_dir, glob_filters, dev_paths=()):
        key = (str(module_dir), tuple(glob_filters or ()), tuple(dev_paths or ()))
        if key not in self.files:
            self.files[key] = list(iter_files(module_dir, glob_filters, dev_paths))
        return self.files[key]

    def texts_for(self, fpath):
        """(teks asli, teks tanpa komentar) atau None bila tak terbaca."""
        if fpath not in self.texts:
            try:
                text = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.texts[fpath] = None
            else:
                self.texts[fpath] = (text, blank_comments(text, fpath.suffix.lower()))
        return self.texts[fpath]


# --- Penjaga versi/fitur ---------------------------------------------------------------------
# Pindai ini berbasis baris, jadi dulu `if (method_exists(...)) { $c->addJquery(); }` tetap
# dilaporkan error untuk target 9 — padahal baris itu tak pernah dieksekusi di sana, dan error
# static menjatuhkan `ready` tanpa jalan keluar (SKILL.md melarang vonis skrip dinilai ulang).
# Pola version-safe yang dianjurkan knowledge base sendiri ikut kena. Analisis di bawah mengenali
# penjaga yang MEMBUKTIKAN baris itu tak jalan di versi target; kemunculan yang dijaga TIDAK
# dibuang, hanya turun ke warning (lihat `GUARDED_NOTE`) supaya tetap terbaca. Semua yang
# meragukan (kondisi majemuk, `!(...)`, early return, alur lintas fungsi) tetap error.
_GUARD_FN = (r"(?:method_exists|is_callable|class_exists|interface_exists|trait_exists|"
             r"function_exists|property_exists|defined)")
_SYMBOL_GUARD = re.compile(r"(!\s*)?\\?\b" + _GUARD_FN + r"\s*\(((?:[^()]|\([^()]*\))*)\)")
_VER_ARG = r"(_PS_VERSION_|['\"][0-9][0-9.]*['\"])"
_VERSION_GUARD = re.compile(
    r"(!\s*)?\\?\b(?:Tools::)?version_compare\s*\(\s*" + _VER_ARG + r"\s*,\s*" + _VER_ARG
    + r"\s*(?:,\s*['\"](<=|>=|==|!=|<>|<|>|=|lt|le|gt|ge|eq|ne)['\"]\s*\)"
    + r"|\)\s*(<=|>=|===|==|!==|!=|<>|<|>)\s*(-?[01])\b)")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_IF_HEAD = re.compile(r"\s*(else\s*if|elseif|if)\s*\(")
_ELSE_HEAD = re.compile(r"\s*else\s*\Z")
_OR = re.compile(r"\|\||\bor\b", re.IGNORECASE)
_AND = re.compile(r"&&|\band\b", re.IGNORECASE)
_NEGATED_GROUP = re.compile(r"!\s*\(")
# `method_exists(...) === false`, `false == version_compare(...)`: arah penjaga jadi tak pasti.
_CMP_AFTER = re.compile(r"\s*(?:[!=]==?|<>)")
_CMP_BEFORE = re.compile(r"(?:[!=]==?|<>)\s*\Z")
_HOOK_METHOD_DEF = re.compile(r"\bfunction\s+hook\w*\s*\(", re.IGNORECASE)
_BRACE_OR_SEMI = re.compile(r"[{};]")
_QUOTE = re.compile(r"['\"]")
_CMP = {"<": lambda c, n: c < n, "lt": lambda c, n: c < n, "<=": lambda c, n: c <= n,
        "le": lambda c, n: c <= n, ">": lambda c, n: c > n, "gt": lambda c, n: c > n,
        ">=": lambda c, n: c >= n, "ge": lambda c, n: c >= n, "==": lambda c, n: c == n,
        "===": lambda c, n: c == n, "=": lambda c, n: c == n, "eq": lambda c, n: c == n,
        "!=": lambda c, n: c != n, "!==": lambda c, n: c != n, "<>": lambda c, n: c != n,
        "ne": lambda c, n: c != n}
# Penjaga SIMBOL (`method_exists`, `class_exists`, `defined`, ...) hanya bermakna bila masalah
# aturannya "simbol tak ada di versi ini". Aturan yang simbolnya ada di semua versi dan tetap
# berbahaya (Db::getRow + LIMIT) mematikannya dengan `"symbol_guard": false`; aturan atas
# template/struktur tak pernah memakainya. Penjaga VERSI berlaku untuk semua aturan pola.
NO_SYMBOL_GUARD_KINDS = ("smarty", "structure", "compliancy")
GUARDED_NOTE = ("[dijaga] Kemunculan ini berada di balik cek versi/fitur (field `guard` tiap "
                "kemunculan), jadi tak dieksekusi di versi ini bila penjaganya benar — periksa "
                "penjaganya; pindai tak menjalankannya. Aturannya: ")


def blank_strings(text):
    """Kosongkan ISI string PHP (panjang & baris tetap) — hanya untuk menghitung kurung.

    `blank_comments` sengaja membiarkan isi string; `{`/`}`/`;` di dalam string akan merusak
    pelacakan blok. Kondisi penjaga tetap dibaca dari teks ber-string (nama simbolnya di sana).
    """
    out, pos, i, n = [], 0, 0, len(text)
    while i < n:
        m = _QUOTE.search(text, i)
        if not m:
            break
        start, closer = m.start(), _quote_regex(m.group())
        j = start + 1
        while True:
            q = closer.search(text, j)
            if not q:
                j = n
                break
            if q.group() == "\\":
                j = q.start() + 2
                continue
            j = q.end()
            break
        out.append(text[pos:start + 1])
        out.append(_NON_NEWLINE.sub(" ", text[start + 1:max(start + 1, j - 1)]))
        pos = max(start + 1, j - 1)
        i = j
    out.append(text[pos:])
    return "".join(out)


def _paren_span(blanked, open_pos):
    """Indeks `)` penutup untuk `(` di open_pos (teks ber-string-kosong), atau None."""
    depth = 0
    for k in range(open_pos, len(blanked)):
        ch = blanked[k]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return k
    return None


class GuardMap:
    """Struktur blok satu file PHP: blok `if/elseif/else` mana yang melingkupi sebuah offset."""

    def __init__(self, scan_text):
        self.text = scan_text
        self.blanked = blank_strings(scan_text)
        self.boundaries = []   # offset tiap `{`, `}`, `;` — batas pernyataan
        self.blocks = []       # {open, close, kind, cond, chain}
        stack, closed_at, prev = [], {}, -1
        for m in _BRACE_OR_SEMI.finditer(self.blanked):
            pos, ch = m.start(), m.group()
            if ch == "{":
                stack.append(self._open_block(prev, pos, closed_at))
            elif ch == "}" and stack:
                blk = stack.pop()
                blk["close"] = pos
                closed_at[pos] = blk
            self.boundaries.append(pos)
            prev = pos

    def _open_block(self, prev, pos, closed_at):
        header_b = self.blanked[prev + 1:pos]
        blk = {"open": pos, "close": None, "kind": "other", "cond": "", "chain": []}
        before = closed_at.get(prev) if prev >= 0 and self.blanked[prev] == "}" else None
        chained = before is not None and before["kind"] in ("if", "elseif")
        m = _IF_HEAD.match(header_b)
        if m:
            lparen = prev + 1 + m.end() - 1
            rparen = _paren_span(self.blanked, lparen)
            if rparen is not None and rparen < pos and not self.blanked[rparen + 1:pos].strip():
                blk["kind"] = "if" if m.group(1) == "if" else "elseif"
                blk["cond"] = self.text[lparen + 1:rparen]
                if blk["kind"] == "elseif" and chained:
                    blk["chain"] = before["chain"] + [(before["cond"], before["open"])]
        elif _ELSE_HEAD.match(header_b) and chained:
            blk["kind"] = "else"
            blk["chain"] = before["chain"] + [(before["cond"], before["open"])]
        self.blocks.append(blk)
        return blk

    def line_of(self, offset):
        return self.text.count("\n", 0, offset) + 1

    def conditions(self, offset):
        """[(kondisi, polaritas, offset)] yang mengatur apakah kode di `offset` jalan.

        polaritas True = kode jalan saat kondisi benar (badan `if`); False = saat salah (`else`).
        """
        out = []
        for b in self.blocks:
            if b["open"] < offset and (b["close"] is None or offset < b["close"]):
                if b["kind"] in ("if", "elseif"):
                    out.append((b["cond"], True, b["open"]))
                if b["kind"] in ("elseif", "else"):
                    out.extend((c, False, at) for c, at in b["chain"])
        # Pernyataan tempat offset berada: `if (G) call();` tanpa kurung kurawal, `G && call()`,
        # `G ? call() : x`.
        k = bisect.bisect_left(self.boundaries, offset)
        start = self.boundaries[k - 1] + 1 if k else 0
        expr_from = start
        m = _IF_HEAD.match(self.blanked, start, offset)
        if m:
            rparen = _paren_span(self.blanked, m.end() - 1)
            if rparen is not None and rparen < offset:
                out.append((self.text[m.end():rparen], True, m.start(1)))
                expr_from = rparen + 1
        expr = self.text[expr_from:offset]
        for rx in (_SYMBOL_GUARD, _VERSION_GUARD):
            for g in rx.finditer(expr):
                mid = expr[g.end():].replace("::", "").replace("?:", "").replace("??", "")
                if "?" in mid:
                    out.append((g.group(0), ":" not in mid.split("?", 1)[1], expr_from + g.start()))
                elif _AND.search(mid) and not _OR.search(mid):
                    out.append((g.group(0), True, expr_from + g.start()))
        return out


def target_bounds(target):
    """'9.1' -> ((9,1,0,0), (9,1,99999,99999)): rentang versi nyata yang diwakili sebuah target."""
    parts = [int(x) for x in re.findall(r"\d+", str(target))][:4]
    if not parts:
        return None
    return (tuple(parts + [0] * (4 - len(parts))), tuple(parts + [99999] * (4 - len(parts))))


def _version_truth(m, bounds):
    """Nilai `version_compare(...)` untuk SELURUH rentang target, atau None bila tak pasti."""
    left, right = m.group(2), m.group(3)
    if (left == "_PS_VERSION_") == (right == "_PS_VERSION_"):
        return None
    literal = right if left == "_PS_VERSION_" else left
    lit = [int(x) for x in re.findall(r"\d+", literal)][:4]
    lit = tuple(lit + [0] * (4 - len(lit)))
    op, num = (m.group(4), 0) if m.group(4) else (m.group(5), int(m.group(6)))
    seen = set()
    for ver in bounds:
        c = (ver > lit) - (ver < lit)
        if left != "_PS_VERSION_":
            c = -c
        seen.add(_CMP[op](c, num))
    return seen.pop() if len(seen) == 1 else None


def _compared(cond, m):
    """Penjaga dibandingkan lagi dengan sesuatu (`=== false`, `0 ==`) -> arahnya tak bisa dibaca."""
    return bool(_CMP_AFTER.match(cond, m.end()) or _CMP_BEFORE.search(cond[:m.start()]))


def guard_for(conditions, specific, bounds, allow_symbol):
    """Offset penjaga yang membuktikan kode tak jalan di versi target, atau None.

    Kondisi majemuk hanya diterima ke arah yang aman: di badan `if`, penjaga yang SALAH/positif
    cukup selama tak ada `||`; di cabang `else`, selama tak ada `&&`. `!(...)` = tak pasti.
    """
    for cond, polarity, where in conditions:
        if _NEGATED_GROUP.search(cond):
            continue
        compound = _OR.search(cond) if polarity else _AND.search(cond)
        if compound:
            continue
        if bounds:
            for m in _VERSION_GUARD.finditer(cond):
                truth = None if _compared(cond, m) else _version_truth(m, bounds)
                if truth is None:
                    continue
                if m.group(1):
                    truth = not truth
                if truth != polarity:
                    return where
        if allow_symbol and specific:
            for m in _SYMBOL_GUARD.finditer(cond):
                if _compared(cond, m):
                    continue
                if specific in _IDENT.findall(m.group(2)) and bool(m.group(1)) != polarity:
                    return where
    return None


def scan_pattern_rule(rule, module_dir, main_file, dev_paths=(), cache=None, target=None):
    """Rule berbasis regex -> daftar temuan {file, line, snippet[, guard]}.

    `cache` (ScanCache) dibagi antar-aturan & antar-versi dalam satu run; absen = memo
    sekali pakai (perilaku sama, tanpa berbagi). `target` (versi yang sedang dipindai,
    mis. '9.1') menyalakan analisis penjaga: kemunculan di file PHP yang terbukti tak
    dieksekusi di versi itu mendapat field `guard` {line, snippet}; tanpa `target` tak ada
    yang ditandai. `file_must_match` / `file_must_not_match` (regex atas isi file tanpa
    komentar) membatasi aturan ke file yang memuat / tak memuat sebuah pola."""
    cache = cache or ScanCache()
    findings = []
    must = re.compile(rule["file_must_match"]) if rule.get("file_must_match") else None
    must_not = re.compile(rule["file_must_not_match"]) if rule.get("file_must_not_match") else None
    bounds = target_bounds(target) if target else None
    allow_symbol = rule.get("symbol_guard", True) and rule["kind"] not in NO_SYMBOL_GUARD_KINDS
    # Hook muncul dua bentuk: registerHook('actionFoo') & method hookActionFoo() —
    # cocokkan case-insensitive agar keduanya tertangkap.
    flags = re.IGNORECASE if rule["kind"] == "hook" else 0
    pattern = re.compile(rule["pattern"], flags)
    negate = re.compile(rule["negate_pattern"]) if rule.get("negate_pattern") else None
    # __MAIN__ = file module itu sendiri: selalu dikirim, jadi tak pernah disaring.
    files = ([main_file] if rule.get("files") == ["__MAIN__"]
             else cache.iter_files(module_dir, rule.get("files"), dev_paths))
    for fpath in files:
        if not fpath:
            continue
        texts = cache.texts_for(fpath)
        if texts is None:
            continue
        # Dicocokkan atas teks TANPA komentar, dilaporkan dari teks ASLI: nomor baris tetap
        # menunjuk baris yang benar (panjang dipertahankan) dan snippet tetap kode sungguhan.
        text, scan_text = texts
        if (must and not must.search(scan_text)) or (must_not and must_not.search(scan_text)):
            continue
        raw_lines = text.splitlines()
        guardable = bounds is not None and fpath.suffix.lower() == ".php"
        offset = 0
        for i, line in enumerate(scan_text.split("\n"), 1):
            m = pattern.search(line)
            if m and not (negate and negate.search(line)):
                hit = {
                    "file": str(fpath.relative_to(module_dir)),
                    "line": i,
                    "snippet": (raw_lines[i - 1] if i <= len(raw_lines) else line).strip()[:160],
                }
                if guardable:
                    gmap = cache.guard_map(fpath, scan_text)
                    idents = _IDENT.findall(m.group(0))
                    where = guard_for(gmap.conditions(offset + m.start()),
                                      idents[-1] if idents else None, bounds, allow_symbol)
                    if where is not None:
                        gline = gmap.line_of(where)
                        hit["guard"] = {"line": gline,
                                        "snippet": (raw_lines[gline - 1] if gline <= len(raw_lines)
                                                    else "").strip()[:160]}
                    if rule["kind"] == "hook":
                        hit["_hook"] = m.group(0).lower()
                        hit["_def"] = bool(_HOOK_METHOD_DEF.search(line))
                findings.append(hit)
            offset += len(line) + 1
    # Method `hookXxx()` tak bisa "dijaga": ia hanya dipanggil bila hook-nya terdaftar. Bila
    # SEMUA registrasi hook itu di module terbukti dijaga, definisinya ikut dianggap dijaga.
    if rule["kind"] == "hook":
        refs = {}
        for h in findings:
            if "_hook" in h and not h["_def"]:
                refs.setdefault(h["_hook"], []).append(h)
        for h in findings:
            name = h.get("_hook")
            if h.get("_def") and "guard" not in h and refs.get(name) \
                    and all("guard" in r for r in refs[name]):
                first = refs[name][0]
                h["guard"] = {"line": first["line"], "file": first["file"],
                              "snippet": "registrasi hook ini dijaga: " + first["snippet"][:120]}
        for h in findings:
            h.pop("_hook", None)
            h.pop("_def", None)
    return findings


def scan_structure_rule(rule, module_dir, main_file, target_ver=None, dev_paths=()):
    """Rule struktural: ps_versions_compliancy ada & mencakup target, index.php tiap folder, composer prepend-autoloader."""
    expect = rule.get("expect")
    if expect == "present":
        if not main_file:
            return [{"file": "(main module file)", "line": 0, "snippet": "main module file tak ditemukan"}]
        text = main_file.read_text(encoding="utf-8", errors="replace")
        if not re.search(rule["pattern"], text):
            return [{"file": str(main_file.relative_to(module_dir)), "line": 0, "snippet": "ps_versions_compliancy tak ditemukan"}]
        return []
    if expect == "index_php_each_dir":
        missing = []
        # `"vendor" not in p.parts` (path ABSOLUT, buta node_modules/.git) adalah
        # implementasi KETIGA dari "folder mana yang bukan source module" — is_skipped
        # sudah memilikinya, relatif ke module. Folder dev dari `.zipignore` ikut di sini:
        # menuntut index.php di tests/ berarti memvonis folder yang tak pernah dijual.
        for d in [module_dir, *[p for p in module_dir.rglob("*")
                                if p.is_dir() and not is_skipped(p, module_dir)
                                and not is_dev_path(p, module_dir, dev_paths)]]:
            if not (d / "index.php").is_file():
                missing.append({"file": str(d.relative_to(module_dir)) or ".", "line": 0, "snippet": "index.php tidak ada di folder ini"})
        return missing
    if expect == "composer_prepend_autoloader_false":
        composer = module_dir / "composer.json"
        if not composer.is_file():
            return []  # tanpa composer.json tak ada autoloader yang bisa prepend
        try:
            cfg = json.loads(composer.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            cfg = None
        if not isinstance(cfg, dict):
            return [{"file": "composer.json", "line": 0, "snippet": "composer.json bukan JSON object valid"}]
        conf = cfg.get("config")
        if not isinstance(conf, dict) or conf.get("prepend-autoloader") is not False:
            return [{"file": "composer.json", "line": 0, "snippet": "config.prepend-autoloader bukan false"}]
        return []
    if expect == "compliancy_covers_target":
        if not main_file or not target_ver:
            return []
        text = main_file.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"ps_versions_compliancy\s*=\s*(?:\[|array\s*\()(.*?)(?:\]|\))", text, re.S)
        if not m:
            return []  # ketiadaan compliancy sudah urusan struct-compliancy
        body = m.group(1)
        mmin = re.search(r"['\"]min['\"]\s*=>\s*['\"]([0-9.]+)['\"]", body)
        mmax = re.search(r"['\"]max['\"]\s*=>\s*(_PS_VERSION_|['\"]([0-9.]+)['\"])", body)

        def vtup(s):
            return tuple(int(x) for x in s.split(".") if x)

        hits = []
        rel = str(main_file.relative_to(module_dir))
        try:
            # Target "9.1" = garis 9.1.x: min '9.1.0' mencakupnya. Tanpa disamakan panjangnya,
            # (9, 1, 0) > (9, 1) dan kerangka ber-min persis versi target divonis menolak install.
            lo, tv = vtup(mmin.group(1)) if mmin else (), vtup(target_ver)
            width = max(len(lo), len(tv))
            if mmin and lo + (0,) * (width - len(lo)) > tv + (0,) * (width - len(tv)):
                hits.append({"file": rel, "line": 0, "snippet": f"min {mmin.group(1)} > versi target {target_ver}"})
            if mmax and mmax.group(1) != "_PS_VERSION_" and vtup(mmax.group(2)) < vtup(target_ver):
                hits.append({"file": rel, "line": 0, "snippet": f"max {mmax.group(2)} < versi target {target_ver}"})
        except ValueError:
            hits.append({"file": rel, "line": 0, "snippet": "min/max compliancy tak terbaca (bukan angka)"})
        return hits
    return []


STRUCT_EXPECTS = {"present", "index_php_each_dir", "composer_prepend_autoloader_false",
                  "compliancy_covers_target"}
# Domain `affects`: key yang dihasilkan norm_versions — major, atau minor satu
# tingkat di bawahnya ('9.1'). Ditegakkan lewat is_domain_key DAN didokumentasikan
# di ps-rules.json _meta.schema.
MAJOR_KEYS = ("1.7", "8", "9")
DOMAIN_HINT = f"major ({'|'.join(MAJOR_KEYS)}) atau minor satu tingkat (mis. 9.1, 8.2)"


def _check_regex(notes, rid, field, value):
    """Field regex harus string DAN compile. Non-string bikin re.compile lempar
    TypeError (bukan re.error) — kalau tak dijaga, validator sendiri yang meledak."""
    if not isinstance(value, str):
        notes.append(f"{rid}: '{field}' bertipe {type(value).__name__}, harus string")
        return
    try:
        re.compile(value)
    except re.error as e:
        notes.append(f"{rid}: '{field}' bukan regex valid ({e})")


def validate_extra_rules(extra, label="extra-rules"):
    """Validasi ruleset buatan model. Return list pelanggaran (kosong = lolos).

    Dipakai KEDUA kanal ruleset, bukan cuma `--extra-rules`. Dulu hanya kanal MENAMBAH yang
    digerbang sementara `--rules` (MENGGANTI) dimuat mentah — jadi rule yang tak akan pernah
    menyala (affects [9] angka, affects absen/kosong, severity di luar enum) lolos diam-diam
    lewat flag di sebelahnya, dan module ber-eval() dinyatakan `ready` atas ruleset yang tak
    pernah menyentuhnya. Gerbangnya sudah menangkap semua bentuk itu; ia cuma tak dipasang
    di seam yang satunya — bentuk kelalaian yang sama dengan yang dijaga fungsi ini.

    Menjaga TIPE tiap field yang benar-benar disentuh kode pindai — bukan sekadar
    keberadaannya. Tanpa itu aturan tambahan gagal DIAM-DIAM (grup salah-nama -> 0
    rule di-merge, sementara prompt dilarang memindai dengan tangan) atau meledak
    KeyError/TypeError -> exit 1 = kode "module punya error". Pelanggaran = input
    rusak (exit 2), supaya exit 1 tetap berarti satu hal saja: module bermasalah.
    """
    notes = []
    if not isinstance(extra, dict):
        return [f"{label} bukan JSON object — bentuk: {{\"<grup>\": [ {{rule}}, ... ]}}"]
    unknown = [g for g in extra if g not in RULE_GROUPS and g != "_meta"]
    if unknown:
        notes.append(f"grup tak dikenal (rule-nya TAK akan dipakai): {', '.join(sorted(unknown))}"
                     f" — grup sah: {', '.join(RULE_GROUPS)}")
    for grp in RULE_GROUPS:
        items = extra.get(grp, [])
        if not isinstance(items, list):
            notes.append(f"{grp}: bertipe {type(items).__name__}, harus list")
            continue
        for i, r in enumerate(items):
            rid = r.get("id", f"{grp}[{i}]") if isinstance(r, dict) else f"{grp}[{i}]"
            if not isinstance(r, dict):
                notes.append(f"{rid}: bertipe {type(r).__name__}, harus object")
                continue
            missing = [k for k in ("id", "severity", "kind", "message", "affects") if k not in r]
            if missing:
                notes.append(f"{rid}: field wajib hilang: {', '.join(missing)}")
            if r.get("severity") not in ("error", "warning"):
                notes.append(f"{rid}: severity '{r.get('severity')}' di luar enum error|warning")
            # Tipe ELEMEN, bukan cuma container: 'affects': [9] (angka JSON tanpa kutip)
            # lolos cek list lalu rule-nya DIAM-DIAM tak pernah menyala ('9' not in [9]),
            # dan 'files': [123] meledak TypeError di rglob -> exit 1 = kode "module error".
            if "affects" in r:
                if not isinstance(r["affects"], list):
                    notes.append(f"{rid}: 'affects' bertipe {type(r['affects']).__name__}, harus list")
                elif not r["affects"]:
                    # Container KOSONG = seam yang sama dgn elemen salah-tipe: lolos cek
                    # tipe, lalu `key not in []` selalu benar -> rule tak pernah menyala.
                    notes.append(f"{rid}: 'affects' kosong — rule tak akan pernah menyala; "
                                 f"sebut versi terpengaruh ({DOMAIN_HINT})")
                else:
                    for a in r["affects"]:
                        if not isinstance(a, str):
                            notes.append(f"{rid}: affects {a!r} bukan string — tulis sebagai teks "
                                         f"({DOMAIN_HINT}); rule tak akan pernah menyala")
                        elif not is_domain_key(a):
                            notes.append(f"{rid}: affects '{a}' di luar domain — sah: {DOMAIN_HINT}"
                                         " (rule diam-diam tak pernah dipakai)")
            if "files" in r:
                if not isinstance(r["files"], list):
                    notes.append(f"{rid}: 'files' bertipe {type(r['files']).__name__}, harus list")
                else:
                    for fl in r["files"]:
                        if not isinstance(fl, str) or not fl.strip():
                            notes.append(f"{rid}: files {fl!r} harus string tak kosong")
            structural = r.get("kind") in ("structure", "compliancy")
            if structural and r.get("expect") not in STRUCT_EXPECTS:
                notes.append(f"{rid}: expect '{r.get('expect')}' tak dikenal untuk rule struktural"
                             f" — sah: {', '.join(sorted(STRUCT_EXPECTS))}")
            # `pattern` dipakai rule non-struktural DAN rule struktural expect=present.
            if ("pattern" not in r) and (not structural or r.get("expect") == "present"):
                notes.append(f"{rid}: rule ini butuh 'pattern' (kind={r.get('kind')!r}"
                             f"{', expect=present' if structural else ''})")
            if "pattern" in r:
                _check_regex(notes, rid, "pattern", r["pattern"])
            if "negate_pattern" in r:
                _check_regex(notes, rid, "negate_pattern", r["negate_pattern"])
            for field in ("file_must_match", "file_must_not_match"):
                if field in r:
                    _check_regex(notes, rid, field, r[field])
            if "symbol_guard" in r and not isinstance(r["symbol_guard"], bool):
                notes.append(f"{rid}: 'symbol_guard' harus true/false (JSON boolean), "
                             f"bukan {type(r['symbol_guard']).__name__}")
    return notes


def unresolved_path_args(named_paths):
    """Argumen path yang masih memuat token `{project-root}` (mestinya diekspansi pemanggil).

    Token itu hanya bermakna di dalam nilai config; argumen path filesystem harus sudah
    diresolve. Gagal keras mencegah ps-plan-layers exit 0 sambil melihat folder harfiah
    `{project-root}/...` lalu melaporkan 'file lapis belum ada' dengan percaya diri (rerun
    semua lapis mahal). Satu pemilik di ps-static-scan; ps-plan-layers memanggilnya via sibling.
    Mengembalikan daftar (nama, nilai) yang melanggar; pemanggil cetak + return 2 (error input).
    """
    return [(name, val) for name, val in named_paths if val and "{project-root}" in val]


def configured_targets(config_path):
    """psm_target_versions terkonfigurasi (string versi penuh), atau None bila tak terbaca.

    Pemiliknya ps-flashlight-run (configured_cells; impor malas, seperti --config di main) —
    tanpa --config = default skrip, sama seperti plan & agregat."""
    if not config_path:
        return [full for full, _k in norm_versions(DEFAULT_TARGETS.split(","))]
    fl_path = Path(__file__).resolve().parent / "ps-flashlight-run.py"
    try:
        spec = importlib.util.spec_from_file_location("ps_flashlight_run", fl_path)
        fl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fl)
        return list(fl.configured_cells(config_path)[0])
    except Exception:  # config tak sah: biar plan/agregat yang exit 2; di sini cuma tak kanonik
        return None


def split_per_version(result, full_ver):
    """Payload file per-versi: top-level sama, `versions` hanya versi itu, `pass` versi itu."""
    entry = result["versions"][full_ver]
    return {**result, "versions": {full_ver: entry}, "pass": bool(entry.get("pass"))}


def write_per_version(result, args, module_dir, versions):
    """--per-version: satu file per versi + kanonik bila cakupannya penuh. Return exit code.

    Satu pindai menghasilkan bukti semua versi (pindai statis murah & deterministik), jadi
    menuliskannya per versi DAN kanonik sekaligus menggantikan N pindai per-versi + 1 pindai
    kanonik. Kanonik hanya ditulis bila versi yang dipindai mencakup SEMUA psm_target_versions:
    kanonik bercakupan sempit akan menimpa kanonik penuh dan menjatuhkan `ready` versi lain.
    """
    reports = Path(args.reports_dir)
    for full_ver, _keys in versions:
        path = reports / f"{module_dir.name}-static-{full_ver}.json"
        path.write_text(json.dumps(split_per_version(result, full_ver), indent=2,
                                   ensure_ascii=False), encoding="utf-8")
        print(f"ditulis: {path}", file=sys.stderr)
    targets = configured_targets(args.config)
    scanned = {full for full, _k in versions}
    if targets and set(targets) <= scanned:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
        print(f"ditulis: {args.output} (kanonik: semua versi terkonfigurasi)", file=sys.stderr)
    else:
        print("kanonik tak ditulis: versi yang dipindai tak mencakup semua psm_target_versions",
              file=sys.stderr)
    return 0 if result["pass"] else 1


def main():
    ap = argparse.ArgumentParser(description="Pindai module PrestaShop terhadap aturan kompatibilitas lintas versi "
                                     "(path yang disaring .zipignore module tak dinilai).",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", help="Path folder module PrestaShop")
    ap.add_argument("--versions", default=DEFAULT_TARGETS,
                    help=f"Versi target dipisah koma (default: {DEFAULT_TARGETS}). Sebut minor-nya "
                         "(9.1, bukan 9) — aturan khas-minor tak dinilai untuk target telanjang.")
    ap.add_argument("--rules", default=str(DEFAULT_RULES), help="Path ps-rules.json (default: assets/ps-rules.json)")
    ap.add_argument("--extra-rules", help="Path JSON aturan TAMBAHAN (skema sama ps-rules.json) — "
                                          "di-merge ke ruleset; --rules MENGGANTI, ini MENAMBAH. "
                                          "Untuk aturan dari knowledge base tanpa menyalin ruleset inti.")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py — --versions diisi dari "
                                     "psm_target_versions bila tak diberikan eksplisit. Flag "
                                     "eksplisit selalu menang.")
    ap.add_argument("--reports-dir", help="Folder laporan. Nama file lapis DITURUNKAN di sini "
                                          "(<module>-static.json, atau <module>-static-<versi>.json "
                                          "dengan --per-version) alih-alih diketik lewat -o.")
    ap.add_argument("--per-version", action="store_true",
                    help="Dengan --reports-dir: tulis file lapis PER-VERSI "
                         "`<module>-static-<versi>.json` untuk TIAP versi --versions (satu pindai; "
                         "tiap file bercakupan persis satu versi). Bila versi yang dipindai "
                         "mencakup semua psm_target_versions (--config, else default skrip), "
                         "pass yang sama juga menulis file kanonik `<module>-static.json` — "
                         "Lapis 1 cukup sekali per iterasi, tanpa pindai kanonik terpisah.")
    ap.add_argument("--session", help="Token sesi validasi [a-z0-9]{16} (ps-plan-layers.py "
                                      "--new-session). Dicap di `versions[ver].evidence.session` "
                                      "— gerbang rilis (`--release`) hanya menerima bukti sesinya "
                                      "sendiri. Absen = null (bukti tetap dicap fingerprint isi).")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    bad = unresolved_path_args([("--rules", args.rules), ("--extra-rules", args.extra_rules),
                                ("-o", args.output), ("--reports-dir", args.reports_dir)])
    if bad:
        for name, val in bad:
            print(f"error: token '{{project-root}}' belum diresolve di {name}: {val!r} — resolve "
                  "ke root project dulu; ini path filesystem, bukan nilai config.", file=sys.stderr)
        return 2

    # --config dan aturan "versi target hanya dari config project" diterapkan lewat pemilik
    # tunggalnya di ps-flashlight-run. Menyalin fungsinya ke sini akan jadi implementasi kedua
    # yang mendrift diam-diam. Tanpa sibling itu dan tanpa --config, pindai jalan seperti dulu.
    fl_path = Path(__file__).resolve().parent / "ps-flashlight-run.py"
    try:
        spec = importlib.util.spec_from_file_location("ps_flashlight_run", fl_path)
        if not (spec and spec.loader):
            raise ImportError(f"spec tak terbentuk untuk {fl_path}")
        _fl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_fl)
    except (OSError, ImportError, SyntaxError) as e:
        if args.config:
            print(f"error: --config butuh skrip sibling {fl_path.name} ({e}) — salin folder "
                  "scripts/ utuh, atau beri --versions langsung", file=sys.stderr)
            return 2
        _fl = None
    if _fl is not None:
        _fl.apply_target_config(args, ap, args.module_path)

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    # Cap bukti (evidence): fingerprint ISI cakupan "layers" dihitung SEBELUM pindai, lewat
    # pemiliknya ps-plan-layers (dimuat malas — ia sendiri memuat skrip ini). Plan memakai cap
    # ini untuk kesegaran berbasis isi; gerbang rilis memakai `session`-nya.
    _pl_path = Path(__file__).resolve().parent / "ps-plan-layers.py"
    try:
        _spec = importlib.util.spec_from_file_location("ps_plan_layers", _pl_path)
        if not (_spec and _spec.loader):
            raise ImportError(f"spec tak terbentuk untuk {_pl_path}")
        _pl = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_pl)
    except (OSError, ImportError, SyntaxError) as e:
        print(f"error: skrip sibling {_pl_path.name} tak bisa dimuat ({e}) — salin folder "
              "scripts/ utuh", file=sys.stderr)
        return 2
    if args.session is not None and not _pl.valid_session(args.session):
        print(f"error: --session tak valid: {args.session!r} — harus [a-z0-9]{{16}} "
              "(dari ps-plan-layers.py --new-session)", file=sys.stderr)
        return 2
    try:
        layers_fp, layers_manifest = _pl.file_manifest(module_dir, args.reports_dir,
                                                       scope="layers")
    except _pl.PlanInputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    # Manifest fingerprint ini untuk mode bayangan (file mana berubah sejak bukti ini).
    _pl.save_manifest(args.reports_dir, module_dir.name, layers_fp, layers_manifest)
    try:
        rules = json.loads(Path(args.rules).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"error: gagal baca ruleset: {e}", file=sys.stderr)
        return 2
    violations = validate_extra_rules(rules, label="ruleset")
    if violations:
        print("error: ruleset tak lolos validasi skema:", file=sys.stderr)
        for n in violations:
            print(f"  - {n}", file=sys.stderr)
        print("perbaiki ruleset lalu jalankan ulang "
              f"(skema: {DEFAULT_RULES.name} _meta.schema)", file=sys.stderr)
        return 2
    if args.extra_rules:
        try:
            extra = json.loads(Path(args.extra_rules).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"error: gagal baca extra-rules: {e}", file=sys.stderr)
            return 2
        violations = validate_extra_rules(extra)
        if violations:
            print("error: extra-rules tak lolos validasi skema:", file=sys.stderr)
            for n in violations:
                print(f"  - {n}", file=sys.stderr)
            print("perbaiki file aturan tambahan lalu jalankan ulang "
                  f"(skema: {DEFAULT_RULES.name} _meta.schema)", file=sys.stderr)
            return 2
        for grp in RULE_GROUPS:
            rules.setdefault(grp, []).extend(extra.get(grp, []))

    main_file, main_reason = find_main_file(module_dir)
    # Dibaca SEKALI di sini: tiap traversal (source DAN index.php) harus melihat daftar yang
    # sama, dan provenance mencatat pola yang sama — bukan daftar yang direkonstruksi nanti.
    dev_paths = read_zipignore(module_dir)
    if args.verbose:
        print(f"module={module_dir.name} main_file={main_file} reason={main_reason} "
              f"dev_paths_filtered={len(dev_paths)}", file=sys.stderr)

    all_rules = []
    for grp in RULE_GROUPS:
        all_rules.extend(rules.get(grp, []))

    versions = norm_versions(args.versions.split(","))

    # Nama file lapis DITURUNKAN, tak diketik. Cermin layer_file()/per_version_file() di
    # ps-run-layer.py, yang docstring-nya menegaskan nama itu tak boleh diketik pemanggil:
    # segmen module yang salah ketik menulis bukti ke himpunan bukti module LAIN, dan
    # ps-aggregate mengkredit vonisnya ke sana tanpa satu gerbang pun menyadarinya.
    if args.reports_dir:
        if args.output:
            print("error: --reports-dir dan -o saling eksklusif — pilih nama turunan ATAU "
                  "path yang kamu ketik sendiri", file=sys.stderr)
            return 2
        fulls = [full for full, _k in versions]
        dup = sorted({full for full in fulls if fulls.count(full) > 1})
        if args.per_version and dup:
            print(f"error: --per-version: versi berulang di --versions: {', '.join(dup)}",
                  file=sys.stderr)
            return 2
        # norm_versions -> [(full_ver, keys)]; yang masuk nama file adalah versi penuhnya,
        # sama seperti per_version_file() di ps-run-layer.py. Mode per-versi menulis SATU file
        # per versi (di bawah), tiap file bercakupan persis versinya — plan menolak cakupan lebih.
        args.output = str(Path(args.reports_dir) / f"{module_dir.name}-static.json")
    elif args.per_version:
        print("error: --per-version butuh --reports-dir (nama file diturunkan dari sana)",
              file=sys.stderr)
        return 2

    # Gerbang domain di sisi TARGET — cerminan gerbang `affects` di sisi ATURAN.
    # validate_extra_rules sudah menolak rule ber-affects di luar MAJOR_KEYS dengan alasan
    # "rule tak akan pernah menyala"; versi target yang major-nya di luar domain itu kondisi
    # yang SAMA dilihat dari arah sebaliknya — SETIAP aturan dilewati, hasilnya 0 error, lalu
    # terbaca konklusif lolos. Module ber-eval() pernah dinyatakan siap-rilis di `--versions 1.6`
    # begitu. Ketiadaan aturan bukan bukti, jadi ini kekeliruan pemanggil (exit 2), bukan vonis.
    off_domain = [full for full, keys in versions if keys[0] not in MAJOR_KEYS]
    if off_domain:
        print(f"error: versi target di luar domain ruleset: {', '.join(off_domain)}", file=sys.stderr)
        print(f"  ruleset ini hanya menilai major: {', '.join(MAJOR_KEYS)}", file=sys.stderr)
        print("nol aturan akan dinilai untuk versi itu — dan 0 error di sana bukan lolos",
              file=sys.stderr)
        return 2

    result = {"module": module_dir.name, "module_path": str(module_dir),
              "main_file_found": main_file is not None,
              "ruleset": ruleset_provenance([args.rules, args.extra_rules], dev_paths),
              "versions": {}}
    if main_reason:
        result["main_file_reason"] = main_reason
        # extends_module DIHITUNG di sini (find_main_file sudah menjalankannya lalu membuangnya) —
        # emit faktanya, jangan suruh model meng-grep source ulang. ambiguous_main_file muncul
        # HANYA saat len(extends) != 1, jadi model membedakan 0-extends (bukan module PrestaShop)
        # dari >=2-extends (butuh rename) dari fakta ini, bukan dari menebak.
        result["main_file_candidates"] = [
            {"file": p.name, "extends_module": _extends_module(p)}
            for p in sorted(module_dir.glob("*.php"), key=lambda x: x.name)
            if p.name != "index.php"]
    overall_errors = 0
    scan_cache = ScanCache()

    for full_ver, keys in versions:
        # Berapa aturan yang BENAR-BENAR dinilai di versi ini. Gerbang domain di atas menjaga
        # major yang tak dikenal ruleset bawaan, tapi `--rules` MENGGANTI ruleset: file KB yang
        # cuma menyebut major "9" membuat target 8.1 lolos gerbang lalu dinilai nol aturan.
        # Agregat butuh angkanya untuk membedakan "bersih" dari "tak dinilai".
        applicable = [r for r in all_rules
                      if any(affects_match(a, keys) for a in r.get("affects", []))]
        # Aturan khas-MINOR yang tak dinilai karena targetnya ditulis telanjang ('9' bukan
        # '9.1'): cakupan yang HILANG, bentuk yang sama dgn rules_evaluated == 0 — cuma
        # sebagian. Didiamkan, ia jadi "bersih di 9" yang sebenarnya berarti "aturan
        # Hummingbird tak pernah dijalankan". Dihitung di sini, digerbang di agregat.
        skipped = sorted({a for r in all_rules for a in r.get("affects", [])
                          if isinstance(a, str) and not affects_match(a, keys)
                          and key_major(a) == keys[0] and a not in MAJOR_KEYS})
        v_findings = []
        for rule in applicable:
            if rule["kind"] in ("structure", "compliancy"):
                hits = scan_structure_rule(rule, module_dir, main_file, full_ver, dev_paths)
            else:
                hits = scan_pattern_rule(rule, module_dir, main_file, dev_paths, scan_cache,
                                         target=full_ver)
            guarded = [h for h in hits if "guard" in h]
            hits = [h for h in hits if "guard" not in h]
            if hits:
                v_findings.append({
                    "id": rule["id"], "severity": rule["severity"], "kind": rule["kind"],
                    "message": rule["message"], "fix": rule.get("fix", ""),
                    "occurrences": hits, "count": len(hits),
                })
            if guarded:
                # Tak dibuang: penjaga dibaca, bukan dijalankan. Warning tak memblok `ready`.
                v_findings.append({
                    "id": rule["id"], "severity": "warning", "kind": rule["kind"],
                    "message": GUARDED_NOTE + rule["message"], "fix": rule.get("fix", ""),
                    "occurrences": guarded, "count": len(guarded),
                    "guarded": True, "rule_severity": rule["severity"],
                })
        errs = sum(1 for f in v_findings if f["severity"] == "error")
        warns = sum(1 for f in v_findings if f["severity"] == "warning")
        overall_errors += errs
        result["versions"][full_ver] = {
            "major": keys[0], "keys": list(keys), "errors": errs, "warnings": warns,
            "rules_evaluated": len(applicable),
            "minor_rules_skipped": skipped,
            "pass": errs == 0, "findings": v_findings,
        }

    result["pass"] = overall_errors == 0
    _pl.stamp_versions(result, layers_fp, args.session)
    if args.per_version:
        return write_per_version(result, args, module_dir, versions)
    out = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"ditulis: {args.output}", file=sys.stderr)
    else:
        print(out)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
