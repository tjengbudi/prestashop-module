# PrestaShop Module Builder — Panduan Instalasi & Penggunaan

Module BMad untuk membuat, mengembangkan, meng-cross-version-kan, memvalidasi, dan mengoptimasi module PrestaShop — satu codebase yang jalan di 1.7.x, 8.x, dan 9.x sekaligus.

> Sudah terpasang? Konfigurasi, alur kerja, dan detail skill ada di [README module](README.md).

---

## Prasyarat

Sebelum install, pastikan:

- **Satu harness yang membaca Agent Skills** — pilih salah satu (bisa berdampingan, satu pohon skill dipakai bersama):
  - **Claude Code** terpasang dan sudah login ([claude.ai/code](https://claude.ai/code)) — jalur kanonik
  - **pi** — `pi --help`; butuh satu baris konfigurasi (langkah 4)
  - **opencode** — `opencode --version`; nol konfigurasi, discovery `.claude/skills/` native
- **Node.js** (`npx`) — hanya bila project belum punya BMad v7; installer memakainya untuk memasang BMad
- **Python 3** tersedia — `python3 --version`
- **uv** tersedia — `uv --version` (dipakai oleh skill workflow; install: `pip install uv`)
- **Docker** — opsional, tapi diperlukan untuk uji flashlight & E2E browser (`psm-validate`, `psm-optimize`). Bisa dipasang belakangan, tidak memblok instalasi

---

## Instalasi

### 1. Buka project PrestaShop kamu di harness pilihanmu

```bash
cd /path/ke/project-kamu
claude .      # Claude Code
# atau: pi    # pi
# atau: opencode
```

> Project ini adalah folder tempat kamu mengembangkan module PrestaShop — bukan folder instalasi PrestaShop-nya.

### 2. BMad v7

psm 2.x membaca config dan skrip yang dipasang BMad v7. Tak ada yang perlu dikerjakan di langkah ini: `install-psm.py` (langkah 3) memeriksanya sendiri.

| Keadaan project | Yang dilakukan installer |
|---|---|
| Sudah BMad v7 | Langsung memasang psm |
| Belum ada BMad | Memasang modul core-tools BMad v7 dulu, lalu psm. `--no-install-bmad` menolak pemasangan ini |
| Masih BMad v6 | Berhenti sebelum menulis apa pun. `--upgrade-bmad` menyetujui upgrade ke v7; tanpa itu pakai psm 1.x (`git checkout psm-v1` di clone installer) |

Perintah yang dijalankan installer, bila mau memasangnya sendiri:

```bash
npx skills add bmad-code-org/BMAD-METHOD/skills/core-tools --skill '*' -y
```

### 3. Tambahkan module PSM

```bash
git clone https://github.com/<owner>/prestashop-module /tmp/psm-installer
python3 /tmp/psm-installer/install-psm.py --project /path/ke/project-kamu   # --dry-run dulu bila ragu
rm -rf /tmp/psm-installer
```

Jangan pakai `cp -r .../psm-* .claude/skills/`: ia menimpa tanpa bertanya, jadi perbaikan yang dibuat agen langsung di project hilang diam-diam (2026-12-08 di bankwire: harness Lapis 4/5 rusak berjam-jam). `install-psm.py` menyalin dan memperbarui seperti biasa, tapi file project yang berbeda dari install terakhir dicadangkan dulu ke `_bmad-output/psm-skill-backup/<waktu>/` beserta `local-changes.patch` (untuk dibawa ke repo psm), file yang isinya persis versi lama di riwayat repo cukup diperbarui tanpa cadangan (karena itu clone penuh, bukan `--depth 1`), file sisa milik psm dihapus sementara sisa lain dilaporkan (`--prune` mencadangkan lalu menghapusnya), `.analysis/` (laporan QA skill) tidak dipasang, dan manifest `.claude/skills/.psm-install-manifest.json` dicatat supaya install berikutnya bisa membedakan versi lama yang tak disentuh dari editan lokal. Agen sendiri diminta menyimpan patch di `_bmad-output/psm-skill-patches/` sebelum mengubah file skill (aturan di blok `AGENTS.md` yang ditulis `write-agent-rules.py`).

> Bila `.claude/skills/` belum ada: `mkdir -p /path/ke/project-kamu/.claude/skills/`

**Memperbarui** memakai perintah yang sama, lalu buka session agen baru. Installer menjalankan sendiri setup BMad untuk psm (langkah 5) selama tak ada pertanyaan setup yang belum dijawab; bila ada, ia memintamu menjalankan `/bmad setup psm`. Dari psm 1.x, installer sekaligus memindahkan jawaban config lama ke config BMad v7 (cadangannya di `_bmad/.psm-config-backup-<waktu>/`), membuang `psm-setup`, dan menyegarkan aturan agen, jadi tak ada yang ditanyakan ulang. Installer juga mengisi [knowledge base](#knowledge-base) dari bibit module; pada pasang pertama itu terjadi sesudah `/bmad setup psm`.

`/bmad` memberi tahu bila versi baru tersedia. Pasang lewat `install-psm.py`, bukan `npx skills update`: hanya installer ini yang melindungi editan lokal dan `.memlog.md`.

**Agent reviewer.** Installer juga memasang `.claude/agents/psm-*.md` (Claude Code) dan `.omp/agents/psm-*.md` (OMP): satu file per langkah review di `psm-validate` Lapis 3 dan `psm-review-loop`, berisi model, effort, dan alat langkah itu. Blok `psm:reviewer-agents` di `AGENTS.md` dan `CLAUDE.md` memetakan langkah ke agent-nya. Mau effort lain di satu project: ubah file agent-nya; installer membiarkan file yang diubah dan melaporkannya. Project yang sudah memakai psm (juga 1.x) bisa dilengkapi tanpa memperbarui yang lain:

```bash
python3 /tmp/psm-installer/install-psm.py --project /path/ke/project-kamu --agents-only
```

Di Claude Code, variabel `CLAUDE_CODE_EFFORT_LEVEL` mengalahkan effort di file agent; kosongkan supaya pembagian ini berlaku.

### 4. Sambungkan harness ke pohon skill

Skill `psm-*` hidup di **satu** pohon: `.claude/skills/`. Tak ada yang perlu disalin per harness — yang berbeda cuma cara tiap harness menemukannya.

| Harness | Yang perlu dikerjakan |
|---|---|
| **Claude Code** | Tak ada. `.claude/skills/` memang pohon nativenya. |
| **opencode** | Tak ada. Membaca `.claude/skills/*/SKILL.md` secara native (project + `~/.claude/skills/`). |
| **pi** | Satu baris di `.pi/settings.json` (di bawah) + konfirmasi trust. |

**pi** tidak memindai `.claude/skills/` sendiri; ia harus ditunjuk:

```json
// .pi/settings.json  — dibuat di root project, di samping .claude/
{
  "skills": ["../.claude/skills"]
}
```

Path **relatif**, bukan absolut: pi me-resolve path di `.pi/settings.json` relatif terhadap folder `.pi` itu sendiri, jadi `../.claude/skills` benar di mesin mana pun dan file ini aman di-commit. (Path absolut juga didukung, tapi membuatnya machine-specific: repo pindah folder atau di-clone orang lain → path mati.)

Lalu jalankan `pi` di root project. pi akan **menanyakan trust** untuk project yang punya settings project-level; setujui, atau simpan keputusannya dengan `/trust` supaya tak ditanya lagi. Tanpa trust, `.pi/settings.json` diabaikan dan skill `psm-*` tak akan muncul. Mode non-interaktif (`-p`, `--mode json/rpc`) tak pernah menampilkan prompt trust — pakai `--approve` atau simpan keputusan trust lebih dulu.

> Menunjuk seluruh folder berarti pi juga melihat skill BMad lain di pohon itu, bukan cuma sepuluh `psm-*`.

### 5. Jalankan setup

Panggil skill setup — sintaksnya berbeda per harness:

```
/bmad setup psm         # Claude Code
/skill:bmad setup psm   # pi (skill terdaftar sebagai command /skill:<nama>)
```

Di harness yang tak punya command eksplisit, sebut saja maksudnya (mis. "bmad, setup psm") — skill dipilih model dari `description`-nya. Contoh perintah di sisa dokumen ini memakai sintaks Claude Code; padankan dengan harness-mu.

Setup akan:
- Menampilkan delapan setelan beserta default-nya, lalu bertanya sekali mana yang mau diubah: bahasa percakapan (setelan pribadi), bahasa dokumen, versi PrestaShop target, folder module, default multistore, uji browser E2E (nyala/mati dan browsernya), dan folder laporan (setelan tim). Yang sudah tersimpan di project tak ditanyakan lagi
- Mengisi setelan lain (teknis: image, timeout, slot) dengan default di `[modules.psm]` pada `_bmad/config.toml`
- Memasang skrip bersama ke `_bmad/psm/scripts/`

Sesudahnya, tulis aturan agen (bahasa, larangan mengedit skill psm diam-diam, pilihan skill) ke `AGENTS.md`, `CLAUDE.md`, dan `.omp/RULES.md`:

```bash
uv run _bmad/psm/scripts/write-agent-rules.py --project-root .
```

Daftar key config & default-nya ada di [README module](README.md#konfigurasi-modulespsm).

---

## Mulai pakai

Setelah setup selesai:

```
/psm-agent-expert
```

Ini pintu masuk konsultasi. Knowledge base bersama (`_bmad/psm/memory/`) diisi dari bibit module, tanpa riset: pada pasang pertama skill psm mana pun yang pertama dijalankan mengisinya, jadi workflow lain pun langsung bisa dipakai.

---

## Cara pakai

### Skenario 1 — Bikin module baru dari nol

```
/psm-scaffold
```

Interaktif: tanya nama module, author, & maksud module, bangkitkan kerangka cross-version, tawarkan fungsi pemantik, lalu validasi otomatis.

### Skenario 2 — Module sudah ada, mau cross-version ke 1.7/8/9

Letakkan module di folder yang dikonfigurasi saat setup (default: `modules/<nama-module>/`), lalu:

```
/psm-cross-version
```

Alur: analisis risiko per versi → rencana perubahan → konfirmasi → terapkan → validasi.

### Skenario 3 — Tambah fitur ke module existing

```
/psm-develop
```

Alur: pahami existing → rancang → konfirmasi → terapkan → verifikasi.

### Skenario 4 — Audit kompatibilitas

```
/psm-validate
```

Lima lapis: pindai statis (selalu), uji flashlight Docker (bila Docker ada), review adversarial e-commerce (selalu), uji perilaku browser E2E Chromium+Firefox (bila Docker + image browser Playwright ada; browser jalan di container), dan skenario kondisi-rusak (bila module mengapalkan `tests/scenarios/` dan Docker ada). Output: laporan JSON per versi di `_bmad-output/psm-validate/`.

### Skenario 5 — Optimasi performa

```
/psm-optimize
```

Tambahkan cache/service tanpa memecah kompatibilitas lintas versi.

### Konsultasi umum

```
/psm-agent-expert
```

Tanya apa saja soal PrestaShop cross-version, brainstorm fungsi e-commerce, atau minta arahan ke workflow yang tepat. Contoh alur kerja lengkap: lihat [Alur kerja umum](README.md#alur-kerja-umum).

---

## Sebelas skill

| Skill | Perintah | Fungsi |
|---|---|---|
| psm-agent-expert | `/psm-agent-expert` | Konsultasi + kurator KB + routing workflow |
| psm-scaffold | `/psm-scaffold` | Buat module baru dari nol |
| psm-ideate | `/psm-ideate` | Gali & rawat backlog ide untuk memperdalam module (dilanjutkan psm-plan) |
| psm-plan | `/psm-plan` | Rencanakan fitur tanpa menerapkan (dilanjutkan psm-develop) |
| psm-develop | `/psm-develop` | Tambah fitur ke module existing |
| psm-fix | `/psm-fix` | Fix one small fault in an existing module, by a short path |
| psm-cross-version | `/psm-cross-version` | Jadikan satu codebase kompatibel 1.7/8/9 |
| psm-validate | `/psm-validate` | Validasi & audit kompatibilitas (5 lapis) |
| psm-optimize | `/psm-optimize` | Optimasi performa module |
| psm-module-context | `/psm-module-context` | Rawat konteks per-module lintas sesi + rekonsiliasi |
| psm-review-loop | `/psm-review-loop` | Review rencana/spec berulang sampai bersih (otomatis untuk rencana berisiko) |

Tabel ini sengaja ringkas. Deskripsi lengkap, kapan memanggil, contoh invokasi, dan artefak yang dihasilkan tiap skill ada di [Referensi per skill](README.md#referensi-per-skill).

---

## Knowledge base

KB bersama hidup di `_bmad/psm/memory/`. `tech/` dan `ecommerce/` diisi dari bibit yang dikirim module (`bmod-psm/scripts/kb-seed/`), jadi tak ada project yang membangunnya ulang lewat riset:

```
_bmad/psm/memory/
  tech/           # breaking-changes-8.md, breaking-changes-9.md, cross-version-patterns.md,
                  # hooks.md, services-di.md, persistence.md, composer-structure.md,
                  # validator-rules.md, flashlight.md,
                  # js-libraries.md (kandidat pustaka JS, dikumpulkan expert)
  ecommerce/      # function-catalog.md, elicitation-lenses.md, adversarial-checks.md
  projects/       # <module>.md (profil per module)
```

Yang mengisi adalah `seed-kb.py`. `install-psm.py` menjalankannya sesudah setup BMad, selama project sudah punya `_bmad/`; pada pasang pertama installer tak membuat `_bmad/` sendiri (BMad mengenali pasang pertama dari ketiadaannya), jadi knowledge base diisi sesudah `/bmad setup psm`: `resolve-psm-config.py`, yang dijalankan setiap skill psm saat aktivasi, memanggil `seed-kb.py` sekali untuk project yang belum punya catatan bibit (`_bmad/psm/memory/.seed-manifest.json`) dan melaporkannya di field `kb_seed`. Per file bibit:

| File di project | Yang terjadi |
|---|---|
| Belum ada | Disalin |
| Tak diubah sejak bibit terakhir | Diperbarui ke bibit baru |
| Diubah di project (atau KB lama buatan agen) | Dibiarkan dan dilaporkan |
| Bibit yang dipakai lebih lama dari yang sudah diterima project | Dibiarkan dan dilaporkan `stale`; pembaruan hanya maju |

Supaya file yang dibiarkan ikut bibit lagi: `uv run _bmad/psm/scripts/seed-kb.py --project-root . --replace --only tech/<file>.md` (tanpa `--only`: semua file yang diubah). Versi project dicadangkan dulu ke `_bmad/.psm-kb-backup-<waktu>/`. Tanpa `--replace` perintah yang sama mengisi KB yang kosong; `--dry-run` hanya melapor. File bibit yang dihapus di project disalin lagi.

Tiap project boleh menambah pengetahuannya sendiri di samping bibit, misalnya riset WordPress untuk module penghubung PrestaShop–WordPress. psm-agent-expert menulisnya di file baru (bukan di file bibit, supaya file bibit tetap menerima pembaruan) dan mendaftarkannya di `_bmad/psm/memory/project-index.md`. `psm-develop`, `psm-plan`, `psm-ideate`, dan `psm-cross-version` membaca indeks itu dan membuka file yang relevan. Installer dan `seed-kb.py` tak pernah menyentuh file tambahan maupun indeksnya.

Pengetahuan baru tidak mengalir otomatis antar project. Temuan yang berlaku umum ditandai expert "upstream ke bibit psm"; masukkan ke `bmod-psm/scripts/kb-seed/` di repo psm, lalu project lain menerimanya saat installer dijalankan lagi.

Standar UI default (`.claude/skills/psm-agent-expert/assets/ui-standards.md`: HTML5, mengikuti theme aktif di FO, UI admin PrestaShop di BO, plus aturan komponen JS FO) dan daftar pustaka JS FO yang disarankan (`.claude/skills/psm-agent-expert/assets/js-libraries.md`) **bukan** bagian bibit: semua skill psm membacanya langsung dari asset, jadi pembaruan lewat install langsung berlaku. `tech/ui-standards.md` di project lama adalah salinan basi dan diabaikan; boleh dihapus. Pustaka JS baru yang dievaluasi untuk sebuah module dicatat expert di `tech/js-libraries.md` sebagai kandidat, lalu yang sudah terverifikasi dinaikkan ke asset di repo psm.

KB project diperbarui psm-agent-expert saat ia menemukan info baru. `projects/` bukan bagian bibit: tiap `<module>.md` lahir lewat `psm-module-context` saat module itu dikerjakan, dan direkonsiliasi terhadap kode oleh workflow yang menyentuhnya.

---

## Troubleshooting

**`/psm-setup` tidak ada lagi**
→ Sejak psm 2.0 tugasnya diambil `/bmad setup psm`. Bila `/bmad` tak dikenali, pasang BMad v7 (langkah 2) lalu mulai ulang harness-mu.

**`resolve-psm-config.py` tak ditemukan di `_bmad/psm/scripts/`**
→ Setup belum dijalankan sesudah pasang atau update: `/bmad setup psm`.

**Skill `psm-*` tak muncul di pi**
→ Tersangka pertama bukan path, tapi **trust**: pi mengabaikan `.pi/settings.json` untuk project yang belum dipercaya. Jalankan `pi` interaktif dan setujui promptnya, atau `/trust` untuk menyimpannya. Sesudah itu baru cek `skills` di `.pi/settings.json` benar-benar menunjuk pohonnya (`../.claude/skills` dari `.pi/`). Ingat commandnya `/skill:psm-develop`, bukan `/psm-develop`.

**Skill `psm-*` tak muncul di opencode**
→ Discovery-nya native, jadi biasanya soal izin: cek `permission.skill` di `opencode.json` (default bisa `ask`/`deny`) dan pastikan `tools.skill` tak dimatikan untuk agent yang kamu pakai.

**`npx` tidak ditemukan**
→ Pastikan Node.js dan npm terpasang: `node --version`. Install Node.js dari [nodejs.org](https://nodejs.org) jika belum ada.

**`python3` not found**
→ Install Python 3: `brew install python3` (Mac) atau `apt install python3` (Linux).

**`uv` not found**
→ `pip install uv` atau `curl -LsSf https://astral.sh/uv/install.sh | sh`

**Setup gagal di tengah jalan**
→ Aman untuk dijalankan ulang dari awal — script merge bersifat idempoten dan tidak membuat entri duplikat.

**Docker tidak ada — psm-validate/psm-optimize tidak bisa uji flashlight**
→ Install Docker Desktop, lalu jalankan ulang skill. Image flashlight diunduh otomatis saat pertama kali dipakai (ukuran besar — tunggu sebentar).

**Folder `modules/` belum ada**
→ `mkdir -p modules` di root project, lalu letakkan atau clone module kamu di sana.

Troubleshooting pemakaian sehari-hari (Docker/image/E2E/versi target): lihat [README module](README.md#troubleshooting).
