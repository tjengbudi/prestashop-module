#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Lapis 5 — jalankan SKENARIO KONDISI-RUSAK module di flashlight -> JSON temuan.

Empat lapis lain menguji module dari keadaan BERSIH: pindai source, install di core asli,
review konteks-bersih, dan drive browser. Tak satu pun bisa melahirkan keadaan RUSAK —
baris config yang membayangi, OrderState duplikat yang keduanya memegang order, template
core yang tertimpa, file yang tak bisa ditulis. Padahal justru di sanalah cacat kelas berat
bersembunyi: upgrade dari build cacat, tombol Reset, multistore, uninstall separuh jalan.

Sampai lapis ini ada, kondisi itu dirakit ulang dengan tangan oleh peninjau adversarial tiap
ronde — puluhan sampai ratusan langkah, berbeda-beda tiap kali, dan hilang begitu ronde
selesai. Lapis ini membuatnya DEKLARATIF dan DAPAT DIULANG: module menuliskannya sekali,
mesin menjalankannya tiap run.

Bentuk skenario (`<module>/tests/scenarios/*.json`):

  {
    "name": "duplicate-order-states-both-with-orders",
    "description": "kenapa kondisi ini mungkin terjadi di toko nyata",
    "given": ["UPDATE `{prefix}configuration` SET ...",        # SQL, atau
              {"sh": "chmod 0555 /var/www/html/mails/en"}],    # perintah shell
    "when":  "upgrade",                                        # install|upgrade|uninstall|reset|none
    "then":  [{"query": "SELECT COUNT(*) FROM `{prefix}order_state` WHERE ...",
               "expect": "1"}]
  }

Kunci lain (top-level selain name/description/given/when/then/note; entri `then` selain
query/expect/note), tipe yang salah, atau tabel `ps_` yang diketik = skenario dilewati dgn
catatan — terbaca sebelum boot lewat `ps-spec-lint.py`. `notes` diterima sebagai ejaan jamak
dari `note` dan dinormalisasi ke `note` sebelum digerbang, jadi ejaan tunggal tetap kanonik di
seluruh hilir.

`{prefix}` disubstitusi dari `database_prefix` instalasi — skenario tak boleh mengetik `ps_`,
karena toko nyata sering memakai prefix lain dan skenario yang mengetiknya akan hijau palsu
(query menunjuk tabel yang tak ada -> error -> tertangkap, tapi hanya kalau kita menggerbang;
lebih baik tak punya permukaannya). `{version}` (di `given`, `query`, dan `expect` string)
disubstitusi dari `<version>` config.xml modul — skenario tak boleh mengetik versi rilis,
sebab assertion pasca-upgrade menilai stamp versi yang ditulis modul sendiri dan literal mati
patah tiap bump versi. Versi tak terbaca padahal token dipakai = skenario tak konklusif.

ISOLASI: DB di-snapshot SEKALI sesudah install, lalu DIPULIHKAN — bersama cache runtime di
`var/cache` — sebelum tiap skenario. Tanpa itu skenario jadi urut-bergantung — yang satu
meninggalkan jejak untuk berikutnya — dan "deterministik" tinggal klaim. Snapshot/restore
memakai mysqldump/mysql yang ada di image; cache dikuras dengan rm -rf folder cache milik
container itu sendiri (php-fpm tidak dihentikan, cache dibangun ulang proses berikutnya).

Run gabungan Lapis 2 + 5 (`ps-flashlight-run.py --with-scenarios`, lewat `ps-run-layer.py
--layer flashlight,scenario`) memakai fungsi yang SAMA (prepare_version, drive_scenarios,
result_shell) di container Lapis 2: snapshot diambil sesudah install dan SEBELUM phpstan, jadi
isolasinya identik dgn run mandiri ini; bentuk output tak berubah.

SHARD (`--shard k/n`, diset `ps-run-layer.py --scenario-shards`): container ini menjalankan hanya
skenario ke-k dari tiap n (round-robin urutan nama file) — karena isolasi per skenario, satu
versi boleh dibagi ke n container. `scenario_sources` tetap daftar lengkap; ps-run-layer
menyatukan payload shard (merge_shards) jadi satu file bukti berbentuk run tanpa shard.

RUN SEBAGIAN (`--only-file`, diset `ps-run-layer.py --scenario-reuse`): hanya skenario yang
disebut yang dijalankan (dipilih sebelum shard); ps-run-layer lalu menggabung hasil lama skenario
lain (merge_reused) sehingga file bukti tetap berbentuk run penuh.

Exit: 0 = jalan (atau degrade jujur: Docker/image absen), 1 = ada skenario gagal,
2 = error input (skenario cacat bentuk, module bukan folder, versi tak dikenal).

Pemakaian:
  uv run scripts/ps-scenario-run.py <module-path> --versions 9.1 --reports-dir <dir>
"""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def load_sibling(path, name):
    """Muat skrip sibling by-path. Gagal = exit 2 berpesan, bukan traceback telanjang."""
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if not (spec and spec.loader):
            raise ImportError(f"spec tak terbentuk untuk {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (OSError, ImportError, SyntaxError) as e:
        print(f"error: skrip sibling tak bisa dimuat: {Path(path).name} ({e})", file=sys.stderr)
        print("skrip psm-validate saling bergantung — salin folder scripts/ utuh", file=sys.stderr)
        sys.exit(2)


fl = load_sibling(_HERE / "ps-flashlight-run.py", "ps_flashlight_run")

SCENARIO_DIR = "tests/scenarios"
WHEN_ACTIONS = ("none", "install", "upgrade", "uninstall", "reset")
BASELINE_PATH = "/tmp/psm-scenario-baseline.sql"
# Restore MySQL saja tidak cukup: var/cache/prod bertahan lintas proses PHP dan berisi keadaan
# SEBELUM restore — container Symfony ter-compile, class_index, pool terjemahan, dan (bila toko
# menyalakan `ps_cache_enable`) nilai `ps_configuration` lewat adapter Filesystem. Kode core
# (`Configuration::get()`, `Module::getHooks()`, rantai `runUpgradeModule`) lalu membaca dunia
# lama padahal DB sudah kembali ke snapshot: fixture yang menanam baris lewat SQL tak terlihat,
# dan `when: upgrade` memutuskan dari state yang salah. Yang dikuras hanya jalur cache container
# ini (bukan folder container lain); `test` di ujungnya adalah beban bukti — rc!=0 berarti
# direktorinya masih ada, jadi kegagalan terbaca sebagai "cache belum kosong", bukan asumsi.
# Dibuktikan di 1.7.8.11 + 8.1.6 + 9.1.4: sesudah dikuras HTTP BO/FO tetap melayang dan
# `bin/console prestashop:module upgrade bankwire` pulang "succeeded" — folder dibangun ulang
# dengan pemilik www-data yang sama.
CACHE_PURGE = ('rm -rf /var/www/html/var/cache/prod /var/www/html/var/cache/dev; '
               'test ! -e /var/www/html/var/cache/prod -a ! -e /var/www/html/var/cache/dev')
SQL_TIMEOUT = 120

# Batas potongan detail langkah & pesan galat. 200/400 pernah memotong pesan intinya:
# `bin/console` menaruh notice/exception di depan lalu blok usage Symfony di belakang, jadi
# laporan cuma menyisakan baris usage — alasan sebenarnya hilang sebelum sampai ke laporan.
DETAIL_LIMIT = 2000

# Penanda console ABORT DI CORE (galat PHP/Symfony, bukan module yang menolak aksi). Muncul di
# output `when` berarti aksinya tidak pernah selesai: menilai `then` di atasnya akan melaporkan
# kegagalan produk atas puing yang ditinggalkan core, bukan atas aksi yang diuji.
CORE_ABORT_MARKS = ("Undefined index", "Error thrown while running command")

# Prelude shell: baca kredensial DB dari parameters.php (seragam di 1.7.8/8.1/9.1) lalu
# ekspor sebagai variabel. Host bisa berbentuk "host:port" — dipisah di sini, bukan di tiap
# pemanggil, supaya satu tempat saja yang tahu bentuknya.
DB_PRELUDE = r'''
eval "$(php -r '
$p = include "/var/www/html/app/config/parameters.php";
$d = $p["parameters"];
$h = $d["database_host"]; $port = "3306";
if (strpos($h, ":") !== false) { list($h, $port) = explode(":", $h, 2); }
printf("DBH=%s; DBPORT=%s; DBU=%s; DBPW=%s; DBN=%s; DBX=%s;",
    escapeshellarg($h), escapeshellarg($port), escapeshellarg($d["database_user"]),
    escapeshellarg($d["database_password"]), escapeshellarg($d["database_name"]),
    escapeshellarg($d["database_prefix"]));
')"
# `mysql`/`mysqldump` di image MariaDB adalah alias usang yang mencetak peringatan
# deprecation ke stderr. Peringatan itu pernah tercampur ke nilai query dan membuat setiap
# assertion gagal dengan alasan palsu — pilih binary bernama benar bila ada.
MYSQL_BIN=$(command -v mariadb || command -v mysql)
MYSQLDUMP_BIN=$(command -v mariadb-dump || command -v mysqldump)
MYSQL="$MYSQL_BIN -h $DBH -P $DBPORT -u $DBU -p$DBPW $DBN"
MYSQLDUMP="$MYSQLDUMP_BIN -h $DBH -P $DBPORT -u $DBU -p$DBPW $DBN"
'''


# ---------------------------------------------------------------------------
# Fungsi murni (teruji tanpa Docker)
# ---------------------------------------------------------------------------
def discover_scenarios(module_dir):
    """Baca `<module>/tests/scenarios/*.json`. Return (scenarios, notes).

    Spec cacat bentuk DILEWATI dengan catatan, tidak menggagalkan run: satu file rusak tak
    boleh membuat seluruh lapis tak konklusif, tapi ia juga tak boleh hilang senyap —
    catatannya naik ke output dan operator melihat apa yang tak dinilai.
    """
    scen_dir = Path(module_dir) / SCENARIO_DIR
    scenarios, notes = [], []
    if not scen_dir.is_dir():
        return scenarios, notes

    for path in sorted(scen_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            notes.append(f"{path.name}: JSON tak terbaca ({e}) — dilewati")
            continue
        problem = validate_scenario(data)
        if problem:
            notes.append(f"{path.name}: {problem} — dilewati")
            continue
        data["source"] = path.name
        scenarios.append(data)
    return scenarios, notes


SCENARIO_KEYS = ("name", "description", "given", "when", "then", "note")
# Alias ejaan jamak untuk kunci catatan TOP-LEVEL saja (file skenario authored menulis `notes`).
# Ejaan tunggal tetap KANONIK: `SCENARIO_KEYS` di atas tak ditambah, alias dipindahkan ke `note`
# oleh `_normalize_note_key` di puncak `validate_scenario` — satu titik sehingga tiap pemanggil
# (discover_scenarios, ps-spec-lint) hanya pernah melihat `note`, dan kunci lain yang mirip
# (`notez`, `n0te`) tetap menghasilkan SATU pesan "kunci tak dikenal".
NOTE_KEY_ALIAS = "notes"
# Entri `then` tak ikut punya alias: catatan per-assertion belum pernah ditulis di sana, jadi
# daftarnya tetap sempit — `notes` di dalam entri `then` = salah tempat, bukan alias.
THEN_KEYS = ("query", "expect", "note")
# Nama tabel ber-prefix `ps_` yang diketik langsung (bukan `{prefix}`): hanya posisi tabel, supaya
# nilai seperti `name = 'ps_checkout'` (nama module) tak ikut tertangkap.
_HARDCODED_PREFIX_RE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE)\s+`?ps_\w", re.IGNORECASE)
# information_schema menyimpan nama tabel BER-prefix: `TABLE_NAME = 'mymod_state'` (tanpa
# `{prefix}`) tak pernah cocok -> COUNT selalu 0, dan `expect: 0` hijau palsu (PaymentConfirmation
# 2026-12-16, delapan skenario). Hanya `=` dan `IN (...)`; `LIKE` boleh berpola bebas.
_TABLE_NAME_EQ_RE = re.compile(r"\bTABLE_NAME\s*=\s*'([^']*)'", re.IGNORECASE)
_TABLE_NAME_IN_RE = re.compile(r"\bTABLE_NAME\s+IN\s*\(([^)]*)\)", re.IGNORECASE)
# `ps_configuration.date_add/date_upd` NOT NULL tanpa default di 1.7.8/8.1/9.1: INSERT yang tak
# mengisinya gagal ERROR 1364 di MariaDB strict (PaymentConfirmation 2026-12-16).
_CONFIG_INSERT_RE = re.compile(
    r"\bINSERT\s+(?:IGNORE\s+)?INTO\s+`?\{prefix\}configuration`?\s*(\([^)]*\)|SET\b.*)",
    re.IGNORECASE | re.DOTALL)


def sql_problem(sql):
    """Alasan satu baris bila pernyataan SQL skenario pasti salah, None bila tidak.

    Pemilik tunggal cek isi SQL (given string & query `then`): tabel `ps_` yang diketik,
    TABLE_NAME information_schema tanpa `{prefix}`, dan INSERT konfigurasi tanpa kolom tanggal.
    """
    if _HARDCODED_PREFIX_RE.search(sql):
        return f"nama tabel `ps_` diketik langsung — pakai `{{prefix}}`: {sql.strip()[:60]!r}"
    names = _TABLE_NAME_EQ_RE.findall(sql)
    for group in _TABLE_NAME_IN_RE.findall(sql):
        names += re.findall(r"'([^']*)'", group)
    for name in names:
        if not name.startswith("{prefix}"):
            return (f"TABLE_NAME '{name}' tanpa `{{prefix}}` — information_schema menyimpan nama "
                    f"ber-prefix, jadi perbandingan ini tak pernah cocok: {sql.strip()[:60]!r}")
    m = _CONFIG_INSERT_RE.search(sql)
    if m and not (re.search(r"\bdate_add\b", m.group(1), re.IGNORECASE)
                  and re.search(r"\bdate_upd\b", m.group(1), re.IGNORECASE)):
        return ("INSERT ke `{prefix}configuration` tanpa `date_add` dan `date_upd` — keduanya NOT "
                f"NULL tanpa default (ERROR 1364): {sql.strip()[:60]!r}")
    return None


def given_problem(given):
    """None bila daftar `given` sah, atau alasan satu baris kenapa tidak.

    Pemilik tunggal bentuk `given` — Lapis 5 di sini, dan Lapis 4 (`ps-e2e-run`, spec E2E
    yang menanam kondisi sebelum langkah browser) memakai fungsi INI, bukan salinannya:
    dua salinan aturan akan mendrift, dan yang tertinggal menerima entri yang tak pernah
    membentuk apa pun. String = pernyataan SQL (`{prefix}`, bukan `ps_` yang diketik),
    `{"sh": "..."}` = perintah shell; kunci lain di objek ditolak (`{"sql": ...}` akan jadi
    perintah kosong yang "berhasil").
    """
    if not isinstance(given, list):
        return "`given` harus list"
    for g in given:
        if isinstance(g, dict):
            if "sh" not in g:
                return "entri `given` objek tanpa kunci `sh`"
            if set(g) != {"sh"}:
                return "entri `given` objek hanya boleh berkunci `sh`"
            if not isinstance(g["sh"], str) or not g["sh"].strip():
                return "entri `given` `sh` harus string tak kosong"
        elif not isinstance(g, str):
            return "entri `given` harus string SQL atau {\"sh\": ...}"
        elif not g.strip():
            return "entri `given` SQL kosong"
        elif sql_problem(g):
            return sql_problem(g)
    return None


def _normalize_note_key(data):
    """Pindahkan `notes` ke ejaan kanonik `note` pada dict skenario (in place).

    Return None bila tak ada yang perlu dinormalisasi atau pemindahan berhasil, atau alasan satu
    baris bila kedua ejaan ada sekaligus — dua catatan yang mungkin bertentangan lebih jujur
    ditolak daripada salah satunya dipilih diam-diam.
    """
    if NOTE_KEY_ALIAS not in data:
        return None
    if "note" in data:
        return f"punya `note` dan `{NOTE_KEY_ALIAS}` sekaligus — pilih satu (`note`)"
    data["note"] = data.pop(NOTE_KEY_ALIAS)
    return None


def validate_scenario(data):
    """Return None bila bentuknya sah, atau alasan satu baris kenapa tidak.

    Pemilik aturan bentuk skenario Lapis 5 — dicek sebelum boot (`discover_scenarios`, juga
    `ps-spec-lint.py`), jadi kunci salah ketik (`givne`: kondisi tak pernah dibentuk, skenario
    lolos palsu) atau `ps_` yang diketik tak menunggu container."""
    if not isinstance(data, dict):
        return "bukan objek JSON"
    if not isinstance(data.get("name"), str) or not data["name"]:
        return "tanpa `name`"
    problem = _normalize_note_key(data)
    if problem:
        return problem
    extra = sorted(k for k in data if k not in SCENARIO_KEYS)
    if extra:
        return f"kunci tak dikenal ({', '.join(extra)}; sah: {', '.join(SCENARIO_KEYS)})"
    when = data.get("when", "none")
    if when not in WHEN_ACTIONS:
        return f"`when` tak dikenal: {when!r} — sah: {'|'.join(WHEN_ACTIONS)}"
    problem = given_problem(data.get("given", []))
    if problem:
        return problem
    sqls = []  # SQL `given` sudah dicek isinya (sql_problem) di given_problem
    then = data.get("then", [])
    if not isinstance(then, list) or not then:
        return "`then` kosong — skenario tanpa assertion tak membuktikan apa pun"
    for a in then:
        if not isinstance(a, dict) or "query" not in a or "expect" not in a:
            return "entri `then` harus {\"query\": ..., \"expect\": ...}"
        extra = sorted(k for k in a if k not in THEN_KEYS)
        if extra:
            return f"entri `then` berkunci tak dikenal ({', '.join(extra)}; sah: {', '.join(THEN_KEYS)})"
        if not isinstance(a["query"], str) or not a["query"].strip():
            return "entri `then` `query` harus string tak kosong"
        e = a["expect"]
        if isinstance(e, bool) or not isinstance(e, (str, int, float)):
            return f"entri `then` `expect` harus string atau angka (dapat {e!r})"
        sqls.append(a["query"])
    for sql in sqls:
        problem = sql_problem(sql)
        if problem:
            return problem
    return None


def substitute_tokens(sql, prefix, version=""):
    """Ganti `{prefix}` dengan prefix tabel instalasi dan `{version}` dengan versi
    modul yang dideklarasikan config.xml.

    Token kedua ada supaya skenario tak mengetik versi rilis: assertion `then`
    pasca-upgrade menilai versi yang STAMP-nya ditulis modul sendiri — literal
    yang diketik mati assertionnya patah di bump versi berikutnya (hijau palsu
    sesaat, merah palsu selamanya; ditemukan 2026-11-24 saat 2.0.6->2.0.8).
    """
    out = (sql or "").replace("{prefix}", prefix)
    return out.replace("{version}", version) if version else out


def read_declared_version(module_dir):
    """Versi modul dari config.xml ('' bila tak terbaca)."""
    try:
        xml = (Path(module_dir) / "config.xml").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"<version><!\[CDATA\[(.*?)\]\]></version>", xml, re.S) \
        or re.search(r"<version>\s*(.*?)\s*</version>", xml, re.S)
    return m.group(1).strip() if m else ""


def compare_expect(actual, expected):
    """Bandingkan hasil query dengan yang diharapkan — string, dinormalkan spasi.

    Sengaja perbandingan STRING, bukan numerik: `expect` ditulis operator sebagai teks, dan
    memaksa cast akan diam-diam menyamakan "0" dengan "" (query tanpa baris) — dua keadaan
    yang berbeda arti.
    """
    return re.sub(r"\s+", " ", str(actual)).strip() == re.sub(r"\s+", " ", str(expected)).strip()


# ---------------------------------------------------------------------------
# Eksekusi di container
# ---------------------------------------------------------------------------
def _sh(session, inner, timeout=SQL_TIMEOUT):
    """Jalankan blok shell di container PS, dengan prelude kredensial DB terpasang."""
    return fl._exec(session, {}, DB_PRELUDE + "\n" + inner, timeout)


def read_db_prefix(session):
    """Prefix tabel instalasi. '' bila tak terbaca — pemanggil menandainya tak konklusif."""
    cp = _sh(session, 'printf "%s" "$DBX"')
    return (cp.stdout or "").strip() if cp.returncode == 0 else ""


def snapshot_db(session):
    """Dump DB sekali sesudah install. Return (ok, pesan)."""
    cp = _sh(session, f'$MYSQLDUMP --single-transaction --routines > {BASELINE_PATH} 2>/dev/null')
    if cp.returncode != 0:
        return False, f"mysqldump gagal (rc={cp.returncode}): {(cp.stderr or '').strip()[-DETAIL_LIMIT:]}"
    return True, ""


def restore_db(session):
    """Pulihkan DB ke snapshot + kuras cache runtime. Return (ok, pesan).

    Restore MySQL saja membuat skenario tak urut-bergantung, tapi belum membuatnya membaca
    keadaan `given`: cache runtime masih berisi keadaan sebelum restore (lihat CACHE_PURGE).
    Purge yang gagal pulang (False, pesan) — runner menandainya tak konklusif dengan sebab
    yang jelas, bukan sebagai kegagalan module.
    """
    cp = _sh(session, f'$MYSQL < {BASELINE_PATH} 2>/dev/null')
    if cp.returncode != 0:
        return False, f"restore snapshot gagal (rc={cp.returncode})"
    cp = _sh(session, CACHE_PURGE)
    if cp.returncode != 0:
        return False, f"cache runtime gagal dikuras (rc={cp.returncode})"
    return True, ""


def run_sql(session, sql):
    """Jalankan satu pernyataan SQL. Return (ok, stderr-terpotong)."""
    payload = sql.replace("'", "'\\''")
    cp = _sh(session, f"$MYSQL -e '{payload}' 2>&1")
    return cp.returncode == 0, (cp.stdout or "").strip()[-DETAIL_LIMIT:]


def query_scalar(session, sql):
    """Jalankan query & kembalikan skalar pertama sebagai string. (ok, nilai|error)."""
    payload = sql.replace("'", "'\\''")
    # stderr sengaja TIDAK digabung ke stdout: kanal nilai harus murni. Peringatan klien
    # (mis. alias usang) yang bocor ke sini terbaca sebagai hasil query dan menggagalkan
    # assertion dengan alasan yang bukan miliknya.
    cp = _sh(session, f"$MYSQL -N -B -e '{payload}'")
    out = (cp.stdout or "").strip()
    if cp.returncode != 0:
        return False, ((cp.stderr or "") + " " + out).strip()[-DETAIL_LIMIT:]
    # -N -B: tanpa header, dipisah tab. Ambil sel pertama baris pertama.
    first = out.splitlines()[0] if out.splitlines() else ""
    return True, first.split("\t")[0] if first else ""


DEPRECATED_LINE = re.compile(r"^\s*(?:PHP\s+)?Deprecated:")


def _step_detail(cp, limit=DETAIL_LIMIT):
    """Detail langkah shell: stdout DAN stderr, terpotong dari ekor.

    Mengambil stdout-saja membuang pesan intinya: `given` berupa shell/PHP menulis galat
    (parse error, permission denied) di stderr sementara stdout terisi keluaran lain, jadi
    langkah terbaca baik padahal programnya tidak pernah jalan.
    """
    dropped = 0
    parts = []
    for text in (cp.stdout or "", cp.stderr or ""):
        keep = []
        for line in text.splitlines():
            if DEPRECATED_LINE.match(line):
                dropped += 1
            else:
                keep.append(line)
        if "\n".join(keep).strip():
            parts.append("\n".join(keep).strip())
    body = "\n".join(parts)
    # Noise Deprecated core/module lain (ps_mbo: ratusan baris Guzzle) dulu mengisi seluruh ekor
    # 2000 karakter dan menenggelamkan sentinel langkahnya (pengiriman 2026-12-15, ~6 menit).
    note = f"[{dropped} baris Deprecated dibuang]" if dropped else ""
    if note:
        body = f"{note}\n{body[-(limit - len(note) - 1):]}" if body else note
    return body[-limit:] if not note else body


def _core_abort(detail):
    """Penanda abort-core di output `when` ('' bila bersih)."""
    for mark in CORE_ABORT_MARKS:
        if mark in (detail or ""):
            return mark
    return ""


def module_action(session, mod_name, action, timeout):
    """Jalankan aksi siklus-hidup module lewat bin/console. Return (ok, output-terpotong)."""
    if action == "none":
        return True, ""
    if action in ("upgrade", "reset"):
        # Hangatkan Module::$_INSTANCE sebelum console jalan. ModuleCore::__construct() (1.7.8
        # classes/module/Module.php:346-360) men-null-kan Module::$modules_cache bila
        # Context::controller BUKAN Controller; dengan instance dingin buku yang ditulis
        # initUpgradeModule() (:525) cuma berisi 2 kunci, runUpgradeModule() lalu membaca
        # `number_upgraded` (:572) dan `upgraded_to` (:589) yang tidak ada, notice PHP 7 berubah
        # jadi exception, dan upgradeModuleVersion() (:590) tidak pernah jalan — rantai upgrade
        # mati di tengah. Menyentuh file utama module membuat
        # ModuleRepository::getModule() mengambil cabang filemtime -> rebuild ->
        # LegacyModule::getInstanceByName(), yang mengisi $_INSTANCE sebelum initUpgradeModule.
        fl._exec(session, {}, f'touch /var/www/html/modules/{mod_name}/{mod_name}.php', timeout)
    cmd = (f'cd /var/www/html && php -d memory_limit=-1 bin/console prestashop:module '
           f'--no-interaction {action} {mod_name} 2>&1')
    cp = fl._exec(session, {}, cmd, timeout)
    return cp.returncode == 0, _step_detail(cp)


def run_scenario(session, scenario, mod_name, prefix, timeout, version=""):
    """Terapkan given -> jalankan when -> nilai then. Return dict hasil satu skenario."""
    out = {"name": scenario["name"], "source": scenario.get("source", ""),
           "ok": True, "conclusive": True, "steps": [], "note": ""}

    if not version and "{version}" in json.dumps(scenario):
        # Token tak terlubangi = assertion menilai '{version}' sebagai teks. Lebih
        # baik tak menilai daripada memberi vonis yang tak berarti.
        out.update(ok=False, conclusive=False,
                   note="versi modul tak terbaca dari config.xml — token {version} tak bisa dinilai")
        return out

    ok, err = restore_db(session)
    if not ok:
        out.update(ok=False, conclusive=False, note=err)
        return out

    for g in scenario.get("given", []):
        if isinstance(g, dict):
            cp = fl._exec(session, {}, g["sh"], timeout)
            good, detail = cp.returncode == 0, _step_detail(cp)
            label = f"sh: {g['sh'][:60]}"
        else:
            good, detail = run_sql(session, substitute_tokens(g, prefix, version))
            label = f"sql: {g[:60]}"
        out["steps"].append({"phase": "given", "step": label, "ok": good, "detail": detail})
        if not good:
            # `given` yang gagal berarti kondisi rusaknya TAK TERBENTUK. Menilai `then` di
            # atasnya akan melaporkan lolos/gagal atas keadaan yang bukan yang dimaksud —
            # jadi ini tak konklusif, bukan gagal.
            out.update(ok=False, conclusive=False, note="given gagal — kondisi tak terbentuk")
            return out

    when = scenario.get("when", "none")
    good, detail = module_action(session, mod_name, when, timeout)
    out["steps"].append({"phase": "when", "step": when, "ok": good, "detail": detail})
    # `when` yang gagal BUKAN otomatis tak konklusif: "upgrade menolak jalan di kondisi ini"
    # bisa jadi persis yang diuji. Biarkan `then` yang memutuskan — KECUALI console-nya abort
    # di core (CORE_ABORT_MARKS): aksinya tidak pernah selesai, jadi `then` akan menilai puing
    # yang ditinggalkan core, bukan keadaan yang dimaksud skenario.
    abort = _core_abort(detail)
    if abort:
        out.update(ok=False, conclusive=False, note=f"core abort: {abort}")
        return out

    for a in scenario.get("then", []):
        good, actual = query_scalar(session, substitute_tokens(a["query"], prefix, version))
        if not good:
            out["steps"].append({"phase": "then", "step": a["query"][:60], "ok": False,
                                 "detail": f"query error: {actual}"})
            out.update(ok=False, conclusive=False, note="query `then` error — assertion tak dinilai")
            return out
        # `expect` boleh angka (validate_scenario) — token hanya ada di string.
        expected = (substitute_tokens(a["expect"], prefix, version)
                    if isinstance(a["expect"], str) else a["expect"])
        match = compare_expect(actual, expected)
        out["steps"].append({"phase": "then", "step": a["query"][:60], "ok": match,
                             "detail": f"dapat={actual!r} harap={expected!r}"})
        if not match:
            out["ok"] = False

    return out


# ---------------------------------------------------------------------------
# Orkestrasi per versi
# ---------------------------------------------------------------------------
# Kunci `install` yang direkam Lapis 5 di hasil versinya. Lebih ringkas dari milik Lapis 4
# (tanpa no_psroot/no_verdict): bentuk keluaran lapis ini dipertahankan apa adanya.
INSTALL_FIELDS = ("ok", "no_console")


def install_module(session, mod_name, timeout):
    """Salin + install module via PS console di container. Return (info, err_or_None).

    Install-nya sendiri milik ps-flashlight-run (satu writer + satu reader sentinel, dibagi dgn
    Lapis 4); di sini hanya proyeksi ke INSTALL_FIELDS. Error -> ({"ok": False}, pesan), apa adanya.
    """
    info, err = fl.install_module(session, mod_name, timeout)
    if err:
        return info, err
    return {k: info[k] for k in INSTALL_FIELDS}, None


NO_SCENARIOS_ERROR = "module tak punya tests/scenarios/*.json — lapis tak menilai apa pun"


def new_version_res(full_ver, tag):
    """Hasil satu versi Lapis 5 sebelum apa pun jalan (bentuk evidence tetap)."""
    return {"version": full_ver, "tag": tag, "image": f"{fl.IMAGE}:{tag}", "install": {"ok": False},
            "scenarios": [], "errors": [], "inconclusive": [], "pass": True, "conclusive": False}


def no_scenarios(res):
    """Nol skenario BUKAN lolos: tak ada yang dibuktikan. Konklusivitas tetap False supaya
    agregat tak menghitungnya sebagai lapis yang menegakkan sesuatu. Return res."""
    res["errors"].append(NO_SCENARIOS_ERROR)
    return res


def prepare_version(res, session, module_dir, op_timeout):
    """Sesudah install sukses: prefix tabel, versi config.xml, lalu `snapshot-db` (titik isolasi
    tiap skenario). Return ctx {prefix, declared} atau None (galat sudah di `res["errors"]`).

    Dipakai run Lapis 5 mandiri DAN run gabungan Lapis 2+5 (`ps-flashlight-run.py
    --with-scenarios`), yang memanggilnya SEBELUM phpstan — snapshot = keadaan pasca-install
    yang sama persis dgn run mandiri, apa pun yang phpstan tulis sesudahnya."""
    prefix = read_db_prefix(session)
    if not prefix:
        res["errors"].append("prefix tabel tak terbaca dari parameters.php")
        return None
    res["db_prefix"] = prefix
    declared = read_declared_version(module_dir)
    res["module_version"] = declared

    with fl.phase("snapshot-db", op_timeout):
        snap_ok, snap_err = snapshot_db(session)
    if not snap_ok:
        # Tanpa snapshot tak ada isolasi, dan skenario urut-bergantung adalah persis
        # yang lapis ini ada untuk dihindari. Lebih baik tak menilai daripada menilai
        # keadaan yang tak diketahui.
        res["errors"].append(snap_err + " — tanpa snapshot skenario tak terisolasi")
        return None
    return {"prefix": prefix, "declared": declared}


def drive_scenarios(res, session, scenarios, mod_name, ctx, op_timeout):
    """Jalankan tiap skenario terisolasi (restore snapshot + kuras cache di awal tiap skenario)."""
    for scenario in scenarios:
        with fl.phase("scenario", op_timeout, str(scenario.get("name", ""))):
            out = run_scenario(session, scenario, mod_name, ctx["prefix"], op_timeout,
                               ctx["declared"])
        res["scenarios"].append(out)
        if not out["conclusive"]:
            res["inconclusive"].append({"scenario": out["name"], "note": out["note"]})
        elif not out["ok"]:
            res["pass"] = False

    # Konklusif bila ADA skenario yang benar-benar dinilai.
    res["conclusive"] = any(s["conclusive"] for s in res["scenarios"])
    return res


# --- Shard: satu versi dibagi ke beberapa container ----------------------------------------
# Skenario saling terisolasi (restore snapshot + kuras cache di awal TIAP skenario), jadi urutan
# dan container mana yang menjalankannya tak mengubah vonisnya — himpunan skenario satu versi
# boleh dibagi ke N container yang masing-masing boot + install + snapshot sendiri. Diukur di
# autoai (bankwire 9.1): 185 skenario berurutan x ~20 dtk = 60 menit dalam SATU container,
# sementara boot + install + snapshot hanya ~45 dtk. `ps-run-layer.py` memilih N dan menyatukan
# hasilnya (merge_shards) menjadi file bukti berbentuk SAMA PERSIS dgn run tanpa shard.
SHARD_RE = re.compile(r"^(\d+)/(\d+)(?:/(\d+))?$")


def parse_shard(raw):
    """`k/n` atau `k/n/h` -> (k, n, h) dgn 0 <= k < n, n >= 1, h >= 0 (h = putaran awal yang
    dilewati shard 0, default 0). Lain itu -> ValueError (pesan berisi bentuknya)."""
    m = SHARD_RE.fullmatch(str(raw or "").strip())
    if not m:
        raise ValueError(f"--shard {raw!r}: bentuk harus k/n atau k/n/h (mis. 0/4, 0/4/2)")
    k, n, h = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if n < 1 or k >= n:
        raise ValueError(f"--shard {raw!r}: butuh 0 <= k < n dan n >= 1")
    return k, n, h


def shard_of(i, n, h=0):
    """Shard pemilik skenario ke-i (urutan nama file). Round-robin — bukan potongan berurutan —
    supaya skenario berat yang namanya berdekatan (satu keluarga `upgrade-*`) tersebar. `h`
    putaran pertama melewati shard 0: di run gabungan Lapis 2+5 container shard 0 juga
    menjalankan phpstan (bankwire 9.1: ~25 dtk = satu-dua skenario), jadi ia diberi lebih sedikit
    supaya semua shard selesai berdekatan."""
    if n <= 1:
        return 0
    head = h * (n - 1)
    if i < head:
        return 1 + i % (n - 1)
    return (i - head) % n


def select_shard(scenarios, k, n, h=0):
    """Skenario milik shard k dari n (shard_of atas urutan discover_scenarios)."""
    return [s for i, s in enumerate(scenarios) if shard_of(i, n, h) == k]


def _scenario_order(sources):
    index = {s: i for i, s in enumerate(sources or [])}
    return lambda s: index.get((s or {}).get("source", ""), len(index))


def merge_shards(payloads):
    """Satukan payload shard (urut k) jadi SATU payload Lapis 5 berbentuk run tanpa shard.

    Top-level (module, layer, scenario_sources, scenario_notes, status, reason) dari shard 0 —
    tiap shard membaca folder skenario yang sama, jadi isinya sama. Per versi: `scenarios`
    digabung lalu diurut ulang sesuai `scenario_sources` (urutan run tanpa shard);
    `inconclusive` ikut urutan itu; `errors` digabung tanpa duplikat; `pass` = semua shard;
    `conclusive` = ada shard yang konklusif; `install` = milik shard pertama yang install-nya
    gagal (bila ada), selain itu shard 0; field lain dari shard pertama yang punya. Versi
    diambil hanya bila SEMUA shard memuatnya — shard tanpa entri versi itu = bukti tak lengkap,
    dan versi tersebut tak boleh tampil seolah semua skenarionya dinilai (pemanggil
    menyebutnya missing)."""
    if not payloads:
        raise ValueError("merge_shards: tak ada payload")
    base = payloads[0]
    out = {k: v for k, v in base.items() if k != "versions"}
    out["docker_available"] = any(p.get("docker_available") for p in payloads)
    if any(p.get("status") == "ran" for p in payloads):
        out["status"] = "ran"
    order = _scenario_order(base.get("scenario_sources"))
    versions = {}
    for ver in base.get("versions") or {}:
        if not all(ver in (p.get("versions") or {}) for p in payloads):
            continue
        parts = [p["versions"][ver] for p in payloads]
        merged = {}
        for part in parts:
            for key, val in part.items():
                merged.setdefault(key, val)
        scenarios = sorted((s for part in parts for s in part.get("scenarios") or []), key=order)
        merged["scenarios"] = scenarios
        names = {s.get("name"): i for i, s in enumerate(scenarios)}
        merged["inconclusive"] = sorted(
            (x for part in parts for x in part.get("inconclusive") or []),
            key=lambda x: names.get((x or {}).get("scenario"), len(names)))
        errors = []
        for part in parts:
            for e in part.get("errors") or []:
                if e not in errors:
                    errors.append(e)
        merged["errors"] = errors
        merged["pass"] = all(part.get("pass") is True for part in parts)
        merged["conclusive"] = any(part.get("conclusive") for part in parts)
        failed = [part.get("install") for part in parts
                  if not ((part.get("install") or {}).get("ok"))]
        merged["install"] = failed[0] if failed else parts[0].get("install")
        versions[ver] = merged
    out["versions"] = versions
    out["pass"] = (all(p.get("pass", True) is not False for p in payloads)
                   and all(v["pass"] for v in versions.values()))
    return out


# --- Run sebagian: hanya skenario tertentu (ps-run-layer --scenario-reuse) -----------------
# ps-plan-layers.scenario_subset memutuskan source mana yang dijalankan; sisanya = hasil lama
# yang digabung lagi (merge_reused) sesudah run, jadi file bukti tetap berbentuk run penuh.
def _only_name(entry):
    """Satu entri --only-file -> nama source `<nama>.json` (path dipotong ke basename)."""
    name = Path(entry.strip()).name
    return name if name.endswith(".json") else f"{name}.json"


def read_only_file(value):
    """Daftar source (`<nama>.json`) dari --only-file. Bentuk lain -> ValueError.

    Diterima (pengiriman 2026-12-15: agen butuh 4 percobaan karena dulu HANYA JSON list):
    - path file JSON list nama (bentuk yang ditulis ps-run-layer --scenario-reuse);
    - path satu file spec skenario (`tests/scenarios/x.json`) -> skenario itu saja;
    - path file teks: satu nama per baris atau dipisah koma (`#` = komentar);
    - bukan path file: nama dipisah koma (`a.json,b` — `.json` boleh tak ditulis).
    Entri ber-path dipotong ke basename. Nama yang tak ada di tests/scenarios/ ditolak
    pemanggil lewat unknown_only (bukan diam-diam menjalankan nol skenario).
    """
    p = Path(value)
    try:
        is_file = p.is_file()
    except OSError:      # a comma list longer than a file name may be (ENAMETOOLONG) is a list
        is_file = False  # prestawp 2026-12-31: crashed at 255 characters
    if is_file:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as e:
            raise ValueError(f"--only-file {value}: tak terbaca ({e})") from None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            entries = [p.name]
        elif isinstance(data, list):
            if not (data and all(isinstance(x, str) and x.strip() for x in data)):
                raise ValueError(f"--only-file {value}: JSON list harus berisi nama file spec "
                                 "(string tak kosong)")
            entries = data
        elif data is None:
            entries = [e for ln in text.splitlines() if not ln.strip().startswith("#")
                       for e in ln.split(",")]
        else:
            raise ValueError(f"--only-file {value}: JSON {type(data).__name__} bukan list nama "
                             "atau spec skenario")
    else:
        entries = str(value).split(",")
    names = list(dict.fromkeys(_only_name(e) for e in entries if e.strip()))
    if not names:
        raise ValueError(f"--only-file {value}: tak ada nama spec")
    return names


def read_only_files(values):
    """Sources of every --only-file given, in order and without doubles. The flag may repeat:
    argparse used to keep the last one only, so a run over six specs tested one and reported
    pass (carousel 2027-01-01)."""
    return list(dict.fromkeys(n for v in values for n in read_only_file(v)))


def unknown_only(module_dir, only):
    """Nama di `only` yang tak ada sebagai file di tests/scenarios/ (salah ketik / module lain).

    Spec yang ADA tapi cacat bentuk bukan 'tak dikenal' — ia cukup tak terpilih, catatannya
    sudah di scenario_notes."""
    present = {f.name for f in (Path(module_dir) / SCENARIO_DIR).glob("*.json")}
    return [n for n in only if n not in present]


def unknown_only_error(module_dir, only):
    """Pesan error (str) bila ada nama tak dikenal di `only`, else None."""
    bad = unknown_only(module_dir, only)
    if not bad:
        return None
    present = sorted(f.name for f in (Path(module_dir) / SCENARIO_DIR).glob("*.json"))
    hint = ", ".join(present[:8]) + (" ..." if len(present) > 8 else "")
    return (f"--only-file: spec tak ada di {SCENARIO_DIR}/: {', '.join(bad)} "
            f"(tersedia: {hint or 'tak ada'})")


def select_only(scenarios, only):
    """Skenario yang `source`-nya ada di `only` (urutan discover_scenarios dipertahankan, jadi
    shard tetap deterministik). Source di `only` yang tak lolos discover (spec cacat) cukup tak
    terpilih — catatannya sudah ada di scenario_notes."""
    want = set(only)
    return [s for s in scenarios if s.get("source", "") in want]


def merge_reused(payload, ver, subset):
    """Gabungkan hasil skenario lama (`subset["reuse"]`, ps-plan-layers.scenario_subset) ke entri
    versi `ver` payload run sebagian (in place). Return None bila tergabung, else alasan.

    Hanya bila run sebagian versi itu bersih (install ok, tanpa error) dan memakai image yang sama
    dgn bukti lama (`tag`): selain itu entri dibiarkan apa adanya dan pemanggil membuangnya —
    bukti separuh tak boleh tampil seolah semua skenario dinilai. Tiap hasil lama ditandai
    `reused_from` {source_fingerprint, session} (yang sudah ada dipertahankan — rantai reuse tetap
    menunjuk run aslinya); entri versi dapat `scenario_reuse` {ran, reused, from_fingerprint,
    sessions}. Hasil lama selalu konklusif & lulus, jadi `pass`/`inconclusive` tak berubah."""
    entry = (payload.get("versions") or {}).get(ver)
    if not isinstance(entry, dict):
        return "run sebagian tak menghasilkan entri versi ini"
    if not (entry.get("install") or {}).get("ok") or entry.get("errors"):
        return "run sebagian tak bersih (install gagal / error) — hasil lama tak digabung"
    old_tag = subset.get("tag")
    if old_tag and entry.get("tag") != old_tag:
        return f"image berbeda dari bukti lama ({entry.get('tag')} vs {old_tag})"
    stamp = {"source_fingerprint": subset.get("from_fingerprint"),
             "session": subset.get("from_session")}
    reused = [dict(s, reused_from=s.get("reused_from") or stamp) for s in subset["reuse"]]
    ran = list(entry.get("scenarios") or [])
    entry["scenarios"] = sorted(ran + reused, key=_scenario_order(payload.get("scenario_sources")))
    entry["conclusive"] = any(s.get("conclusive") for s in entry["scenarios"])
    entry["scenario_reuse"] = {
        "ran": len(ran), "reused": len(reused), "from_fingerprint": stamp["source_fingerprint"],
        "sessions": sorted({str(s["reused_from"].get("session")) for s in reused})}
    return None


def result_shell(module_dir, scenarios, notes, docker_available):
    """Payload top-level Lapis 5 (bentuk file lapis) sebelum versi mana pun diisi."""
    result = {"module": Path(module_dir).name, "layer": "scenario",
              "docker_available": docker_available, "status": "skipped",
              "scenario_sources": [s.get("source", "") for s in scenarios],
              "scenario_notes": notes, "pass": True, "versions": {}}
    if not docker_available:
        # Runner tanpa Docker bukan module yang gagal — degrade jujur, exit 0.
        result["reason"] = "Docker tidak tersedia"
    else:
        result["status"] = "ran"
    return result


def run_one_version(module_dir, mod_name, full_ver, tag, scenarios, *, orchestrator, db_image,
                    ps_domain, startup_timeout, op_timeout, allow_pull):
    """Boot flashlight, install module, snapshot DB, jalankan tiap skenario terisolasi."""
    image_ref = f"{fl.IMAGE}:{tag}"
    fl.progress_version(full_ver)
    res = new_version_res(full_ver, tag)

    if not scenarios:
        return no_scenarios(res)

    mode = orchestrator
    if mode == "auto":
        mode = "compose" if fl.compose_available() else "manual"
    elif mode == "compose" and not fl.compose_available():
        res["errors"].append("orchestrator=compose diminta tapi 'docker compose' tak tersedia")
        return res
    res["orchestrator"] = mode

    missing = [i for i in (image_ref, db_image) if not fl.image_present(i)]
    if missing:
        if not allow_pull:
            res["skipped_image"] = True
            res["errors"].append(
                f"image belum ada lokal & pull tak diizinkan: {', '.join(missing)} — lewati versi ini")
            return res
        for i in missing:
            perr = fl.pull_image(i, op_timeout)
            if perr:
                res["errors"].append(perr[:300])
                return res

    if mode == "compose":
        session, err = fl._bring_up_compose(module_dir, full_ver, image_ref, db_image,
                                            ps_domain, op_timeout)
    else:
        session, err = fl._bring_up_manual(module_dir, image_ref, db_image, ps_domain,
                                           startup_timeout)
    if err:
        res["errors"].append(err)
        fl._teardown(session)
        return res

    try:
        ok, status = fl.wait_healthy(session["ps_container"], startup_timeout)
        if not ok:
            res["errors"].append(f"flashlight tak jadi 'healthy' ({status}) — degrade jujur")
            return res

        install, ierr = install_module(session, mod_name, op_timeout)
        res["install"] = install
        if ierr or not install["ok"]:
            res["errors"].append(ierr or "install module gagal — skenario tak bisa dinilai")
            return res

        ctx = prepare_version(res, session, module_dir, op_timeout)
        if ctx is None:
            return res
        drive_scenarios(res, session, scenarios, mod_name, ctx, op_timeout)
    finally:
        fl._teardown(session)

    return res


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description="Lapis 5 — jalankan skenario kondisi-rusak module di flashlight.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", help="Path folder module PrestaShop")
    ap.add_argument("--versions", default="1.7.8,8.1,9.1", help="Versi target dipisah koma")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py — setelan keluarga diisi "
                                     "dari sini untuk argumen yang tak diberikan eksplisit.")
    ap.add_argument("--tag-map", default="", help="Peta LENGKAP versi=tag dipisah koma (MENGGANTI default)")
    ap.add_argument("--extra-tag-map", default="", help="Peta TAMBAHAN versi=tag (menambal default)")
    ap.add_argument("--orchestrator", choices=["auto", "compose", "manual"],
                    default=fl.DEFAULT_ORCHESTRATOR)
    ap.add_argument("--db-image", default=fl.DEFAULT_DB_IMAGE)
    ap.add_argument("--ps-domain", default=fl.DEFAULT_PS_DOMAIN)
    ap.add_argument("--startup-timeout", type=int, default=fl.DEFAULT_STARTUP_TIMEOUT)
    ap.add_argument("--timeout", type=int, default=600,
                    help="Batas detik tiap operasi docker/console (default 600)")
    ap.add_argument("--allow-image-pull", action="store_true",
                    help="Izinkan tarik image (multi-GB). Tanpa ini, image absen = degrade jujur.")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    ap.add_argument("--shard", metavar="K/N[/H]",
                    help="Jalankan HANYA skenario shard K dari N (round-robin urutan nama file; K/N/H: "
                         "shard 0 melewati H putaran pertama; "
                         "diset ps-run-layer.py --scenario-shards). scenario_sources tetap daftar "
                         "lengkap; ps-run-layer menyatukan payload shard jadi satu file bukti")
    ap.add_argument("--only-file", metavar="NAMA|PATH", action="append",
                    help="Jalankan HANYA skenario ini (sebelum --shard): nama spec dipisah koma "
                         "(`a.json,b`), path satu spec, atau file daftar (JSON list / satu nama per "
                         "baris). Boleh diulang: semuanya dijalankan. Nama yang tak ada di tests/scenarios/ = exit 2. "
                         "scenario_sources tetap daftar lengkap. Diset juga oleh "
                         "ps-run-layer.py --scenario-reuse, yang lalu menggabung hasil lama. "
                         "Dalam validasi, perbaikan spec cukup `next_commands` plan (membawa "
                         "--scenario-reuse: hasil dicap & dihitung ready) — run langsung ini "
                         "tak dicap (run-phases.md > Pakai ulang per skenario)")
    fl.add_progress_args(ap, append=True)
    args = ap.parse_args()
    try:
        shard = parse_shard(args.shard) if args.shard is not None else None
        only = read_only_files(args.only_file) if args.only_file else None
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    fl.apply_target_config(args, ap, args.module_path)

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    if only is not None:
        err = unknown_only_error(module_dir, only)
        if err:
            print(f"error: {err}", file=sys.stderr)
            return 2
    fl.progress_init(args.progress_file, args.slow_after, truncate=not args.progress_append)
    if not fl.job_start(args, module_dir.name, "scenario"):
        return 2

    scenarios, notes = discover_scenarios(module_dir)

    result = result_shell(module_dir, scenarios, notes, fl.docker_available())
    if only is not None:
        scenarios = select_only(scenarios, only)
    if shard is not None:
        scenarios = select_shard(scenarios, *shard)

    if not result["docker_available"]:
        _emit(result, args.output)
        return 0

    tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)

    for full_ver in [v.strip() for v in args.versions.split(",") if v.strip()]:
        tag = fl.resolve_tag(tag_map, full_ver)
        if not tag:
            print(f"error: versi tak dikenal di tag map: {full_ver}", file=sys.stderr)
            return 2
        res = run_one_version(module_dir, module_dir.name, full_ver, tag, scenarios,
                              orchestrator=args.orchestrator, db_image=args.db_image,
                              ps_domain=args.ps_domain, startup_timeout=args.startup_timeout,
                              op_timeout=args.timeout, allow_pull=args.allow_image_pull)
        result["versions"][full_ver] = res
        if not res["pass"]:
            result["pass"] = False

    _emit(result, args.output)
    return 0 if result["pass"] else 1


def _emit(result, output):
    out = json.dumps(result, indent=2, ensure_ascii=False)
    if output:
        Path(output).write_text(out, encoding="utf-8")
        print(fl.written_line(output), file=sys.stderr)
    else:
        print(out)


if __name__ == "__main__":
    sys.exit(fl.run_main_with_progress(main))
