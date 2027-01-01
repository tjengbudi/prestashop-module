# PrestaShop Module Builder (`psm`)

Module BMad untuk membuat, mengembangkan, meng-cross-version-kan, memvalidasi, dan mengoptimasi module PrestaShop — dengan satu prinsip inti: **satu codebase yang jalan di PrestaShop 1.7.x, 8.x, dan 9.x sekaligus**, tanpa perubahan, siap dipakai siapa pun.

> Bukan upgrade satu arah. Bukan dua codebase. Satu module yang kompatibel ke atas **dan** tetap jalan di versi lawas.

---

## Apa isinya

Satu agent konsultan + sepuluh workflow, berbagi knowledge base PrestaShop yang hidup.

| Skill | Peran | Panggil | Menghasilkan |
|---|---|---|---|
| 🛒 **psm-agent-expert** | Agent hub: konsultan PrestaShop & e-commerce, pintu masuk + router | `/psm-agent-expert` | jawaban & arahan (+ KB tumbuh) |
| **psm-scaffold** | Bikin module PrestaShop baru cross-version dari nol | `/psm-scaffold <nama>` | folder module baru |
| **psm-ideate** | Gali & rawat backlog ide untuk memperdalam module dalam domainnya sendiri | `/psm-ideate <module>` | `.psm-ideas.md` |
| **psm-plan** | Rencanakan fungsi e-commerce tanpa menerapkan; dilanjutkan psm-develop | `/psm-plan <module>` | `.psm-develop-plan.md` + `.json`, dan `.psm-roadmap.md` untuk module berfase |
| **psm-develop** | Tambah fungsi e-commerce ke module existing tanpa regresi | `/psm-develop <module>` | module + fungsi baru |
| **psm-fix** | Fix one small fault: one approval, no plan files, checks only what changed | `/psm-fix <module> <what is wrong, what it should be>` | the repaired module |
| **psm-cross-version** | Buat module existing kompatibel 1.7/8/9 sekaligus | `/psm-cross-version <module>` | module cross-version + `.psm-cross-plan.md` |
| **psm-optimize** | Percepat module via cache/service tanpa memecah kompatibilitas, plus ramping code mati & usang | `/psm-optimize <module>` | module teroptimasi + metrik sebelum/sesudah |
| **psm-validate** | Validasi module di 1.7/8/9 (5 lapis bukti) | `/psm-validate <module>` | laporan JSON per versi |
| **psm-module-context** | Rawat konteks per-module lintas sesi (konvensi, keputusan, fakta, jurnal) | `/psm-module-context <module>` | `memory/projects/<module>.md` |
| **psm-review-loop** | Review dokumen (rencana/spec) berulang sampai tak ada temuan berat; dipanggil plan/develop/cross-version/optimize untuk rencana berisiko | `/psm-review-loop <dokumen>` | dokumen yang sama, diperbaiki + jejak ronde di memlog |

Deskripsi lengkap tiap skill + contoh pemakaian: [Referensi per skill](#referensi-per-skill).

---

## Instalasi & setup

0. **Salin skill ke project** — pakai `install-psm.py` dari repo ini, untuk pasang pertama maupun update ([langkah 3 panduan instal](install.md#3-tambahkan-module-psm)). Jangan `cp -r`: editan lokal hilang tanpa jejak. Installer mencadangkan file yang berbeda dari install terakhir ke `_bmad-output/psm-skill-backup/<waktu>/` dan tak pernah menimpa `.memlog.md` skill.

1. **Pasang module** — jalankan setup BMad:
   ```
   /bmad setup psm
   ```
   Setup menampilkan delapan setelan beserta default-nya dan bertanya sekali mana yang mau diubah: bahasa percakapan, bahasa dokumen, versi target, folder module, default multistore, uji E2E (nyala/mati dan browsernya), dan folder laporan. Setelan lain diisi dengan default. Lalu skrip bersama dipasang ke `_bmad/psm/scripts/`. Butuh BMad v7.

2. **Knowledge base** — diisi dari bibit module (`_bmad/psm/memory/tech/` dan `ecommerce/`), jadi tak ada yang perlu dibangun lewat riset. Tak ada yang perlu kamu jalankan: pada update `install-psm.py` mengisinya, dan pada pasang pertama skill psm mana pun yang pertama dijalankan sesudah setup mengisinya (lewat `resolve-psm-config.py`, yang melaporkannya di field `kb_seed`). Mengisi dengan tangan tetap bisa:
   ```
   uv run _bmad/psm/scripts/seed-kb.py --project-root .
   ```

3. **Pastikan Docker ada** — uji `psm-validate` & `psm-optimize` berjalan di dalam container `prestashop/prestashop-flashlight`. Cek `docker --version`; image flashlight ditarik otomatis saat workflow uji pertama dijalankan.

### Konfigurasi (`[modules.psm]`)

| Key | Arti | Default |
|---|---|---|
| `psm_target_versions` | Versi PrestaShop target project, dan **satu-satunya sumber versi** untuk semua skill: validate, develop, plan, optimize, scaffold (rentang `ps_versions_compliancy`) dan agent-expert hanya bekerja untuk versi di sini. Project yang menulis `9.1` divalidasi di 9.1 saja; skrip menolak versi di luar daftar ini (exit 2), juga bila diketik langsung. Pengecualian tunggal: psm-cross-version butuh minimal dua versi, jadi bila hanya satu yang tertulis ia menanyakan versinya saat dipanggil (berlaku untuk run itu, setelan tak diubah). Tambah `9.2` untuk ikut menguji 9.2: aturan statis khas-9.1 ikut berlaku di 9.2 (minor key = sejak minor itu); project yang menulis `psm_flashlight_tag_map` sendiri butuh entri `9.2=` juga, karena peta project mengganti peta default | `1.7.8,8.1,9.1` |
| `psm_multistore_default` | Nilai multistore (`ya`/`tidak`) untuk module yang belum punya keputusan. Dipakai diam-diam oleh semua skill, termasuk psm-validate: tak ada yang bertanya. Keputusan module (baris `multistore=` di `psm:keputusan`, ditulis hanya bila kamu menyebut nilainya) menang atas default ini — module lama yang sudah ber-`multistore=ya` tetap `ya` sampai kamu menambah baris `multistore=tidak`. Di bawah `tidak`: kode baru tanpa dimensi toko; data yang sudah per toko tetap per toko | `tidak` |
| `psm_flashlight_tag_map` | Pemetaan versi → tag image flashlight | `1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.5-nginx,9.2=9.2.1-nginx` |
| `psm_flashlight_orchestrator` | Cara flashlight menghidupkan DB+web: `auto`/`compose`/`manual` | `auto` |
| `psm_flashlight_db_image` | Image server DB (flashlight = web-tier saja, DB terpisah) | `mariadb:lts` |
| `psm_flashlight_ps_domain` | `PS_DOMAIN` container flashlight; Lapis 4 pakai host-nya; port host = port ini + offset versi (`major*10+minor`: 1.7.8→8017, 8.1→8081, 9.1→8091) supaya boot paralel tak berebut port, lalu port bebas acak bila terpakai | `localhost:8000` |
| `psm_flashlight_startup_timeout` | Maks detik menunggu container `healthy` | `180` |
| `psm_flashlight_ps_memory` | Batas memori container flashlight (web). Ukuran berunit (`2g`, `512m`); swap dikunci ke nilai yang sama. Kosong atau `0` = tanpa batas | `2g` |
| `psm_flashlight_ps_cpus` | Batas CPU container flashlight (`2`, `1.5`). Kosong atau `0` = tanpa batas | `2` |
| `psm_flashlight_db_memory` | Batas memori container DB, aturan sama | `1g` |
| `psm_flashlight_db_cpus` | Batas CPU container DB | `1` |
| `psm_e2e_enabled` | Gerbang uji browser E2E psm-validate (Lapis 4): `true`/`false` | `true` |
| `psm_e2e_browsers` | Engine Playwright untuk uji E2E, dipisah koma | `chromium,firefox` |
| `psm_e2e_canary` | Canary tier 0 Lapis 4, `<versi>:<browser>` di dalam `psm_target_versions` × `psm_e2e_browsers`: versinya = **grup canary** (tier 0 menguji versi itu × semua browser terkonfigurasi, serentak; tier 1 = versi lain saja), browsernya = sel fokus default; kosong = versi target terbaru × `chromium` (browser terkonfigurasi pertama bila tanpa chromium). Salah bentuk / di luar sel = exit 2, **walau** `psm_e2e_enabled` false | `""` |
| `psm_e2e_slots` | Cap slot uji E2E **sedaemon** Docker (`ps-run-layer.py --slots`): jumlah label `psm.slots` semua container E2E yang jalan, lintas run & sesi. Mode `isolated` (default): 1 slot per sel (satu container per browser); mode `shared`: versi yang men-drive n browser secara paralel dalam satu boot memakan n slot (tak muat → 1 slot, browser berurutan); bilangan bulat ≥ 1 | `6` |
| `psm_e2e_slot_wait` | Menit sebuah uji E2E menunggu giliran selagi sesi lain memakai semua slot, sebelum tercatat `no-slots`; bilangan bulat ≥ 1. Penunggu terlama dilayani dulu. Tak ditanyakan saat install | `60` |
| `psm_e2e_browser_mode` | Mode browser Lapis 4 (`ps-run-layer.py --layer e2e`): `isolated` = satu container per sel (versi, browser), sel-sel serentak di bawah `psm_e2e_slots` (1 slot per sel) — tanpa toko bersama, jadi tanpa kunci/barrier/rerun konfirmasi; `shared` = browser satu versi berbagi satu toko (mode lama, opt-in untuk perbandingan). Kosong = `isolated`; nilai lain = exit 2. Tak ditanyakan saat install | `isolated` |
| `psm_e2e_shards` | Jumlah container per sel Lapis 4 (mode `isolated`): `auto` = sel yang lama dibagi ke beberapa container memakai jatah `psm_e2e_slots` (tiap container ± 5 menit kerja atau lebih; hasilnya tetap satu rekaman per sel), atau bilangan bulat ≥ 1. `1` = tak pernah dibagi, untuk module yang spec-nya saling bergantung tanpa menulis `requires`. Nilai lain = exit 2. Tak ditanyakan saat install | `auto` |
| `psm_e2e_browser_memory` | Batas memori satu container browser Lapis 4, aturan sama dengan `psm_flashlight_ps_memory`. Naikkan bila sel berhenti dengan pesan `batas memori container` (module yang memuat hal berat di halaman, mis. model AI) | `4g` |
| `psm_e2e_warm_ttl` | Menit menganggur sebelum keeper container warm Lapis 4 (loop perbaikan sel fokus, `ps-run-layer.py --warm`, interaktif saja) membongkar dirinya sendiri; bilangan bulat ≥ 1, lain itu = exit 2 di tiap run E2E non-`--merge-only` (warm atau tidak). Tak ditanyakan saat install | `60` |
| `psm_e2e_extra_modules` | Module **pendamping** Lapis 4: folder module lain yang dibutuhkan module yang diuji saat runtime (mis. `../bankwire/modules/bankwire` untuk module konfirmasi pembayaran), dipisah koma, relatif terhadap root project. Di-mount & di-install sebelum module yang diuji, diverifikasi ke `ps_module`; spec `requires_modules`/`absent_modules` disaring terhadap yang benar-benar terpasang, dan perubahan source pendamping membasikan bukti E2E. Kosong = tanpa pendamping. Tak ditanyakan saat install | `""` |
| `psm_incremental_classes` | Kelas perubahan (`css-js`, `tpl`) yang boleh melewati ulang Lapis 2/5 di mode harian bila hanya file kelas itu yang berubah. Kosong = mode bayangan saja: psm-validate mencatat apa yang *akan* dipakai ulang dan membandingkannya dengan run penuh (`shadow_summary`); nyalakan sebuah kelas setelah ia `ready_to_enable`. Tak ditanyakan saat install | `""` |
| `psm_language_guard_words` | Penjaga bahasa untuk omp. Isinya kata penanda bahasa/dialek yang **tidak** kamu mau, dipisah koma. Bila diisi, `write-agent-rules.py` menulis aturan TTSR `.omp/rules/psm-language-guard.md`: begitu dua kata itu muncul berdekatan di keluaran agen (teks ke user atau argumen tool apa pun, termasuk pesan ke subagent, todo, dan pesan commit), omp memotongnya dan agen menulis ulang dalam bahasa yang dikonfigurasi. Tulis di `[modules.psm]` pada **`_bmad/custom/config.user.toml`** (pribadi, menang atas file lain). Kosongkan untuk mematikan (file penjaganya dihapus). Tak ditanyakan saat install | `""` |
| `communication_language` | Bahasa percakapan agen psm; ditanyakan saat setup, disimpan sebagai setelan pribadi | `Indonesia` |
| `document_output_language` | Bahasa dokumen, catatan, dan pesan commit; ditanyakan saat setup | `English` |
| `psm_modules_dir` | Folder tempat module PrestaShop kamu | `{project-root}/modules` |
| `psm_reports_dir` | Output laporan validasi/optimasi | `{project-root}/_bmad-output/psm-validate` |

> **Sumber kebenaran** daftar key & default di atas: `PSM_DEFAULTS` di `.claude/skills/bmod-psm/scripts/resolve-psm-config.py` — resolver yang dibaca semua workflow psm saat runtime. `bmod-psm/bmod.toml` dijaga identik oleh test anti-drift: setelan yang biasanya beda per project ada di `[[bmod.config_questions]]` (ditanyakan setup, default-nya tertera), sisanya di `[bmod.config_defaults]` (diisi diam-diam). Key baru harus mendarat di resolver, `bmod.toml`, **dan** tabel ini.

Ubah kapan saja: minta ke `/bmad`, atau tulis key-nya di `[modules.psm]` pada `_bmad/custom/config.toml` (tim) atau `_bmad/custom/config.user.toml` (pribadi). Keduanya menang atas `_bmad/config.toml`, tempat `/bmad setup psm` menyimpan jawaban dan default. Contoh:

```toml
[modules.psm]
psm_target_versions = "1.7.8,8.1,9.1,9.2"
```

---

## Harness lain (opencode, pi, droid)

Skill `psm-*` mengikuti **Agent Skills open standard** — frontmatter hanya `name` + `description`, tanpa dialek khusus satu harness. Jadi harness lain bisa memakainya dari pohon yang sama (`.claude/skills/`), tanpa menyalin.

| Harness | Status | Yang perlu dikerjakan |
|---|---|---|
| **Claude Code** | Kanonik | — pohon `.claude/skills/` adalah sumber kebenaran |
| **opencode** | Terpasang | **Nol konfigurasi.** opencode membaca `.claude/skills/*/SKILL.md` secara native (project + `~/.claude/skills/` global) |
| **pi** | Terpasang | Satu baris di `.pi/settings.json` + konfirmasi trust — [langkah 4 panduan instal](install.md#4-sambungkan-harness-ke-pohon-skill) |
| **droid** | Belum | Butuh symlink per-skill ke `.factory/skills/`; ada hambatan yang belum diuji (lihat di bawah) |

**pi** tidak memindai `.claude/skills/` sendiri — dia harus ditunjuk lewat array `skills` di `.pi/settings.json`, dan project-nya harus dipercaya (`/trust`) sebelum settings itu dibaca sama sekali. Perintahnya terdaftar sebagai `/skill:<nama>` (mis. `/skill:psm-validate`), bukan `/psm-validate`. Mekanik lengkapnya ada di [panduan instal](install.md#4-sambungkan-harness-ke-pohon-skill) — sengaja satu salinan supaya tak mendrift.

Menunjuk seluruh folder berarti pi juga melihat semua skill bmad di pohon itu, bukan cuma sepuluh `psm-*`.

**droid** belum disiapkan. Dia hanya memindai `<repo>/.factory/skills/`, `~/.factory/skills/`, dan folder kompat `.agent/skills/` — `.claude/skills/` tidak termasuk, jadi butuh symlink per-skill. Dua hambatan harus diuji lebih dulu:

- **Routing subagent BYOK** ([Factory-AI/factory#1061](https://github.com/Factory-AI/factory/issues/1061)) — subagent droid dilaporkan lari ke Anthropic alih-alih model BYOK. `psm-validate` memakai subagent di **satu** tempat: empat reviewer lensa Lapis 3 (review adversarial). Paralelisme per-versi tak memakai subagent — itu milik `ps-run-layer.py` (`--jobs` untuk Lapis 2/5, `--slots` untuk E2E).
- **`droid exec --model` menolak model ID custom** ([#787](https://github.com/Factory-AI/factory/issues/787)) — `droid exec` adalah mode non-interaktif untuk run panjang.

Keduanya bisa saja sudah diperbaiki di versi yang kamu pasang; keduanya belum diverifikasi di repo ini.

> **Catatan subagent umum.** `psm-validate` memakai subagent untuk **satu** hal: Lapis 3, dipecah jadi **empat reviewer paralel, satu per lensa** (keamanan transaksi, cart/order/stock, lintas versi, performa). Yang dibeli bukan kecepatan, melainkan **konteks bersih**: peninjau yang sudah melihat hasil Lapis 1/2/4 cenderung membaca pindai bersih sebagai bukti sehat. Para reviewer hanya mengembalikan JSON, lalu orkestrator menggabungkannya sekali ke file lapis adversarial. Bila harness tak bisa men-spawn subagent, skill meninjau sendiri lewat fallback inline (empat lensa berurutan, ditulis per lensa) dan menyebutkan itu di ringkasan, jadi ia tetap jalan utuh, hanya dengan konteks yang diakui tak bersih. Kecepatan lintas-versi tak pernah lewat subagent: itu `ps-run-layer.py` (`--jobs` untuk Lapis 2/5; untuk E2E slot sedaemon `--slots` / `psm_e2e_slots`).

---

## Cara pakai

### Lewat agent (disarankan)

Cara paling natural: ngobrol dengan **psm-agent-expert**. Dia menjawab pertanyaan teknis lintas versi, membantu brainstorm fungsi e-commerce, dan mengarahkan ke workflow yang tepat.

```
/psm-agent-expert
> "Module ps_banner-ku ditulis untuk 1.7, mau jalan juga di 8 dan 9. Bisa bantu?"
   → agent mengarahkan ke psm-cross-version

> "Hook displaySearch masih ada nggak di PrestaShop 9?"
   → agent menjawab dari knowledge base (dan riset bila perlu)

> "Aku mau bikin module loyalty point baru."
   → agent brainstorm fungsi, lalu mengarahkan ke psm-scaffold
```

### Langsung ke workflow

Bila sudah tahu mau apa, panggil workflow langsung dengan path module:

```
/psm-validate /home/budi/modules/ps_banner
/psm-cross-version /home/budi/modules/ps_banner
/psm-scaffold ps_newmodule
/psm-develop /home/budi/modules/ps_banner
/psm-optimize /home/budi/modules/ps_banner
```

**Nama telanjang boleh di sebagian skill.** `psm-validate`, `psm-ideate`, dan `psm-module-context` me-resolve nama pendek terhadap `psm_modules_dir` — `/psm-validate ps_banner` sama dengan `/psm-validate {project-root}/modules/ps_banner`. Sisanya (`psm-plan`, `psm-develop`, `psm-cross-version`, `psm-optimize`) minta path folder; bila ambigu mereka bertanya satu pertanyaan alih-alih menebak.

**Argumen `-H` (headless).** Semua workflow menerima `-H` / `--headless` — agent hub tak, karena ia memang percakapan. Efeknya: argumen diambil apa adanya alih-alih ditanyakan, gerbang konfirmasi interaktif dilewati (pemanggil yang bertanggung jawab atas persetujuan), tiap asumsi dicatat ke memlog module, dan yang dikembalikan objek JSON kecil ber-`status` alih-alih prosa — `selesai` (= `complete` bagi pemanggil BMad), `gagal`, atau `butuh intervensi` (keduanya = `blocked`). Kamu jarang mengetiknya sendiri; ini jalur yang dipakai skill saat saling memanggil.

---

## Referensi per skill

Tiap skill di bawah: apa yang dikerjakan, kapan dipanggil, apa yang dihasilkan, dan contoh pemakaian. Sintaks perintah mengikuti harness (`/psm-x` di Claude Code & opencode, `/skill:psm-x` di pi).

### 🛒 psm-agent-expert — konsultan & pintu masuk

Agent percakapan, bukan workflow satu tembakan. Menjawab pertanyaan PrestaShop lintas versi dari knowledge base (dan riset bila KB belum tahu), membantu memikirkan fungsi e-commerce, lalu mengarahkan ke workflow yang tepat. Dia juga **kurator KB**: pengetahuan baru yang ditemukan saat menjawab diendapkan ke `_bmad/psm/memory/` supaya sesi berikutnya tak mengulang riset yang sama.

Panggil saat: bingung mulai dari mana, punya pertanyaan teknis, atau ingin brainstorm sebelum memutuskan.

```
/psm-agent-expert
> "Kelas Attribute masih ada di PS9?"
> "Module bankwire-ku mau kuperluas — kira-kira arah mana yang masuk akal?"
```

**Hasil:** jawaban + arahan; KB bertambah sebagai efek samping. Tak menyentuh source module.

**Standar tampilan & library JS.** Agent ini juga memegang dua acuan yang dibaca workflow lain (bukan salinan di KB):
- `assets/ui-standards.md` — standar UI back-office dan front-office. Untuk tampilan front-office, agen **bertanya dulu**: *sederhana* (HTML5 + CSS mengikuti theme) atau *interaktif* (library JS pihak ketiga), dengan satu rekomendasi yang paling cocok. Jawabannya dicatat sebagai keputusan module (`- <tanggal> — UI FO <fungsi>: sederhana|interaktif (<library>): <alasan>`), jadi tak ditanya ulang. Mode headless tak bertanya; back-office tak pernah ditanya. Aturan ini dipakai psm-scaffold, psm-plan, dan psm-develop.
- `assets/js-libraries.md` — daftar library JS yang direkomendasikan (mis. Swiper untuk carousel) beserta cara mengapalkannya tanpa npm dan tanpa build: versi **tak di-hardcode** (dicari versi stabil terbaru saat dipasang), file dikapalkan di dalam module, tanpa CDN saat runtime. Library yang lolos di project dikumpulkan dulu sebagai kandidat, lalu dinaikkan ke daftar ini.

---

### Setup — `/bmad setup psm`

Setup psm ditangani skill `bmad` (BMad v7) memakai record `bmod-psm`. Jalankan sekali di awal project; pada update, `install-psm.py` menjalankannya sendiri. `/bmad status` hanya memeriksa. Ia menampilkan delapan setelan dengan default-nya (dua bahasa, `psm_target_versions`, `psm_modules_dir`, `psm_multistore_default`, `psm_e2e_enabled`, `psm_e2e_browsers`, `psm_reports_dir`) dan bertanya sekali mana yang mau diubah, mengisi setelan lain dengan default ke `_bmad/config.toml`, memasang skrip bersama ke `_bmad/psm/scripts/`, dan menawarkan membuang skill yang sudah dipensiunkan. Jawaban yang sudah ada tak ditimpa dan tak ditanyakan lagi. Config psm 1.x dipindahkan `migrate-config.py`, yang dijalankan `install-psm.py`.

> **Mencopot modul psm lewat `/bmad` menghapus seluruh `_bmad/psm/`, termasuk knowledge base**, dan pratinjaunya tak menyebut itu. Bibit bisa diisi ulang, tetapi `projects/` dan temuan project tidak: salin `_bmad/psm/memory/` dulu bila masih perlu.

**Aturan agen.** Sesudah setup, jalankan `uv run _bmad/psm/scripts/write-agent-rules.py --project-root .`. Skrip ini menulis aturan ke `AGENTS.md`, `CLAUDE.md`, dan `.omp/RULES.md` (satu blok bertanda, isi lain tak disentuh; `.omp/RULES.md` dapat bentuk ringkas), plus file penjaga bahasa `.omp/rules/psm-language-guard.md` bila `psm_language_guard_words` diisi:
- **bahasa** — bahasa percakapan & dokumen dari config, supaya tak bergeser ke bahasa/dialek lain setelah context dipadatkan (compaction);
- **bahasa juga di teks tak terlihat** — pesan ke subagent, todo, dan pesan commit ikut bahasa dokumen; teks berbahasa lain yang dibaca agen bukan alasan pindah bahasa;
- **file skill** — `.claude/skills/psm-*`, `.claude/skills/bmod-psm`, dan `_bmad/psm/scripts/` milik repo psm; sebelum mengubahnya agen menyimpan patch di `_bmad-output/psm-skill-patches/`, mencatatnya di memlog, dan memberi tahu kamu. Agen **tak pernah** meng-commit, merge, atau push perubahan psm sendiri — tidak di repo psm, tidak juga di clone installer (mis. `/tmp/psm-installer`). Patch itulah serah-terimanya; kamu yang membawanya ke repo psm.
- **pilihan skill** — bila skill BMad generik tumpang tindih dengan skill psm, untuk kerja module agen memakai yang psm, kecuali kamu menyebut skill lainnya: ide module → `psm-ideate` (bukan `bmad-brainstorming`/`bmad-forge-idea`), review spec/rencana → `psm-review-loop` (bukan `bmad-review`, lensanya sudah di dalam), uji browser/E2E → `psm-validate` (bukan `bmad-qa-generate-e2e-tests`).

Jalankan ulang skrip itu setelah mengubah bahasa; `install-psm.py` menjalankannya sendiri saat update. Session agen yang sedang jalan tak membaca ulang aturannya — mulai session baru.

```
/bmad setup psm
```

**Hasil:** `[modules.psm]` di `_bmad/config.toml` + `_bmad/psm/scripts/`. Knowledge base terisi sendiri dari bibit module saat skill psm pertama dijalankan; `/psm-agent-expert` sesudahnya untuk mulai berkonsultasi.

---

### psm-scaffold — module baru dari nol

Membangkitkan kerangka module PrestaShop lewat generator deterministik (`ps-scaffold.py`), bukan mengarang file satu per satu — jadi struktur, `ps_versions_compliancy`, `index.php` per folder, dan composer sudah benar sejak baris pertama. Sesudah kerangka jadi, ia menawarkan fungsi e-commerce awal (bila ada tampilan front-office, ia bertanya dulu sederhana atau interaktif). Module-nya **tak dinyatakan siap sebelum lolos psm-validate**, yang dijalankan **sekali** di akhir — atas hasil akhir, bukan atas kerangka telanjang lalu lagi sesudah fungsi.

Panggil saat: belum ada module sama sekali. Bila module sudah ada, ini bukan skillnya — pakai psm-develop atau psm-cross-version.

```
/psm-scaffold ps_loyaltypoint
   → tanya nama, author, maksud module satu kalimat
   → bangkitkan kerangka → tawarkan fungsi e-commerce awal → psm-validate (sekali)
```

**Hasil:** folder module baru di `psm_modules_dir` + vonis validate per versi. Menolak menimpa folder yang sudah ada (tak akan `--force` atas inisiatif sendiri).

---

### psm-ideate — gali & rawat backlog ide

Yang digali di sini **bukan** fungsi lintas domain (itu milik psm-plan dengan katalog penuh), melainkan pendalaman satu module **di dalam topiknya sendiri**: bankwire tumbuh jadi QR payment, bukti bayar, konfirmasi manual, rekonsiliasi. Digali lewat lima arah — varian, kelengkapan, otomasi, visibilitas, ketahanan.

Karena satu sesi penggalian selalu melahirkan lebih banyak ide daripada yang muat di satu siklus, hasilnya **backlog yang hidup lintas sesi**, bukan daftar sekali pakai. Ide ditandai `baru` / `dipilih` / `terwujud` / `ditolak`; yang `ditolak` tak ditawarkan ulang tanpa alasan baru.

```
/psm-ideate psbankwire
   → kenali domain dari bukti (hook terdaftar, tabel, controller)
   → gali lima arah → Budi memilih → tulis backlog
```

**Hasil:** `<module-path>/.psm-ideas.md`. Ide berstatus `dipilih` dibaca psm-plan sebagai masukan — itu jembatannya.

---

### psm-plan — rencanakan tanpa menerapkan

Tiga fase awal psm-develop (**pahami existing → rancang → konfirmasi**) lalu **berhenti**. Gunanya: perencanaan bisa jadi sesi terpisah dari eksekusi — kamu bisa mereview rencana dengan tenang, bahkan besok, tanpa satu file module pun tersentuh.

Rencananya divalidasi terhadap inventaris nyata sebelum ditampilkan: hook yang sudah terdaftar, titik sisip yang tak ada, `$definition` yang diubah tanpa folder `upgrade/` — semua ketahuan di sini, bukan saat apply.

**Fakta rencana.** Klaim tentang PrestaShop yang menopang desain tapi belum terbukti di pohon module (perilaku API core, skema core, beda antarversi) ditulis sebagai fakta berprobe di `<module-path>/.psm-plan-facts.json` dan diuji `ps-fact-probe.py` (milik psm-validate) di core asli sebelum review. Fakta yang `refuted` berarti rencananya salah di titik itu, jadi dirancang ulang dulu. Aturannya: `psm-develop/references/plan-facts.md`; psm-develop memakai aturan yang sama.

```
/psm-plan modules/ps_banner
   → inventaris + baseline static scan → tawarkan fungsi → rancang → validasi → konfirmasi → STOP
     dan memberi perintah siap salin: /psm-develop modules/ps_banner
```

**Roadmap untuk module besar.** Pekerjaan yang lebih dari satu siklus dibagi jadi fase di `<module-path>/.psm-roadmap.md`, sesudah kamu setujui pembagiannya. Tiap fase = satu rencana, satu validate, satu commit, dan module tetap jalan di akhirnya. Sejak itu psm-plan dan psm-develop menutup run dengan posisi dan perintah siap salin:

```
3 dari 10 fase selesai. Berikutnya: rencanakan Fase 4, Diskon.
/psm-plan modules/ps_banner — phase 4: Discounts
```

`/psm-develop <module>` tanpa menyebut fungsi langsung mengambil fase berikutnya. "Sampai mana?" dan "selanjutnya apa?" dijawab dari file itu di sesi mana pun, juga lewat psm-agent-expert. Fase hanya bisa ditandai selesai bila fungsinya memang `diterapkan` di rencana. Melihatnya sendiri: `uv run .claude/skills/psm-develop/scripts/ps-roadmap.py status modules/ps_banner`. Punya dokumen fase buatan sendiri? psm-plan membuat roadmap yang menunjuk ke sana, isinya tak disalin. Aturannya: `psm-develop/references/roadmap.md`.

**Hasil:** pasangan artefak `<module-path>/.psm-develop-plan.md` (naratif untuk kamu) + `.psm-develop-plan.json` (terstruktur untuk skrip). psm-develop melanjutkan dari keduanya lewat mekanisme resume-nya, tanpa modifikasi.

---

### psm-develop — tambah fungsi ke module existing

Menanam fungsi e-commerce baru ke module yang **sudah ada dan berjalan**, tanpa memecah fungsi lama dan dengan kompatibilitas tetap di 1.7/8/9. Kerjanya **pahami existing → rancang → konfirmasi → terapkan → verifikasi**.

Bisa mulai dari nol (merancang sendiri) atau melanjutkan rencana psm-plan — bila artefak rencana ada, dia resume dari situ, merekonsiliasi status dulu terhadap kode (kalau kamu git-revert sesuatu, statusnya dikoreksi, bukan dipercaya buta).

```
/psm-develop modules/ps_banner      # rancang + terapkan dalam satu sesi
/psm-develop modules/ps_banner      # bila .psm-develop-plan.md ada → resume dari rencana
```

**Hasil:** module bertambah fungsi + artefak rencana ter-update (item jadi `diterapkan`) + vonis psm-validate. Tak ada yang disebut selesai sebelum validate hijau di tiap versi target.

**Penutup: satu pertanyaan.** Sesudah lolos, psm-develop (juga psm-optimize) bertanya sekali untuk commit dan merge sekaligus: commit lalu merge ke garis utama, commit saja, atau belum. Merge hanya ditawarkan bila isinya pasti sama dengan yang divonis (garis utama tak punya commit baru); push tak pernah ikut.

**Warning tidak dikejar satu per satu.** Sesudah tiap validate, warning dipilah: **sekarang** (uang, keamanan, data toko) ditawarkan sekali sebagai satu paket perbaikan; **nanti** dikumpulkan di seksi `Warning validate` rencana dan ditawarkan di akhir fase, sebelum validate rilis. Warning baru dari paket perbaikan tak memicu ronde perbaikan berikutnya. Kamu tetap boleh meminta mana pun dikerjakan lebih awal.

**Review dan arsip rencana.** Rencana berisiko (data yang sudah ada atau multistore, atau kamu memintanya) direview `psm-review-loop` (satu ronde secara default) sebelum diterapkan; rencana berisiko rendah melewatinya dan mencatat `review-loop skipped: low risk — <alasan>`. Saat resume, siklus yang sudah tertutup (semua item `diterapkan`/`batal`) dipindah dulu ke `.psm-develop-plan.archive.md` + `.archive.json` lewat `ps-plan-archive.py`, jadi rencana aktif tak terus membengkak. psm-plan, psm-cross-version, dan psm-optimize memakai aturan yang sama.

**Kerja paralel: satu module, beberapa sesi.** Dua sesi di satu folder saling menimpa (source, rencana, memlog, konteks, bukti validate), jadi tiap fungsi dikerjakan di worktree git dan branch sendiri, satu sesi per worktree. Kamu tak perlu membuat worktree dengan tangan:

```
/psm-develop modules/ps_banner  →  "kerjakan fungsi wishlist secara paralel"
# psm membuat worktree ../<repo>-ps_banner-wishlist, branch psm/ps_banner/wishlist,
# mencatat bahwa worktree itu memegang fungsi "wishlist", dan menyalin setelan pribadimu;
# buka sesi baru di folder itu, panggil /psm-develop di sana
```

- **Satu worktree, satu fungsi** (atau fungsi-fungsi satu fase roadmap). Sesi di worktree hanya mengerjakan fungsi yang dicatat untuknya; item rencana lain yang masih terbuka dianggap milik sesi lain. Paling banyak tiga worktree per module — yang keempat ditolak kecuali kamu izinkan.
- **Sebelum membuat worktree, commit dulu** rencana atau perubahan module yang belum di-commit: worktree baru lahir dari isi ter-commit. psm berhenti dan memberitahumu bila ada yang tertinggal. Isi ter-gitignore seperti `vendor/` tak ikut dan perlu dipasang ulang di worktree. Harness yang meminta trust per folder (pi) akan menanyakannya lagi untuk folder baru.
- **Sebelum kamu menyetujui rencana**, psm-develop dan psm-plan membandingkan fungsi ini dengan fungsi yang dipegang worktree lain. Tabel, class, hook, atau file yang sama → ditampilkan sebagai peringatan; kamu yang memutuskan lanjut, mengubah rencana, atau menunggu, dan keputusanmu dicatat di memlog. File utama module, `config.xml`, file terjemahan, dan skrip upgrade hampir selalu disentuh semua fungsi, jadi hanya disebut sekilas. Cek ini diulang sebelum branch di-commit, karena sesi yang merencanakan lebih dulu belum bisa melihat rencana sesi yang menyusul.
- **Menggabung** tetap kamu yang memulai, dengan `git merge`, satu branch per kali. (`git rebase` hanya untuk branch satu commit; lebih dari itu psm menolak dan meminta `git merge`.) Saat git berhenti dengan konflik, minta psm-develop membereskannya: file rencana dan arsipnya, memlog, konteks module, dan bentrok nomor versi diselesaikan skrip — skrip `upgrade/` branch yang masuk belakangan dinomori ulang berurutan, versi module ikut naik, dan rencana serta konteks fungsi itu ikut ke nomor baru (spec yang masih menyebut nomor lama ditunjukkan untuk kamu periksa). Yang tak punya satu jawaban benar ditunjukkan ke kamu: seksi rencana yang diubah dua sisi, dua keputusan multistore berlawanan, konflik kode (termasuk file terjemahan), dan versi module yang tak ditulis sebagai nilai literal. Versi module yang tertinggal di bawah skrip upgrade tertinggi — mudah terjadi saat file utama diselesaikan dengan tangan — tetap tertangkap sampai dibetulkan.
- **Sesudah merge** psm-validate dijalankan atas hasil gabungan sebelum merge-nya di-commit. Merge yang bersih langsung di-commit git; sesi psm-develop berikutnya atas module itu akan menyebutnya belum divonis dan menjalankan validate. Vonis tiap branch hanya berlaku untuk branch itu; yang boleh disebut lolos adalah vonis sesudah merge. Biayanya: satu validate per branch ditambah satu per merge.
- **Selesai:** hapus worktree dan branch yang sudah masuk (`git worktree remove <folder>`, `git branch -d <branch>`). Selama belum dihapus, worktree yang branch-nya sudah masuk tak lagi dihitung sebagai sesi yang bertumpang-tindih.

Skrip di baliknya `psm-develop/scripts/ps-parallel.py` (`start`, `check`, `merge`); aturannya di `psm-develop/references/parallel.md`.

**Beberapa fase sekaligus dari satu sesi (hanya bila kamu minta).** Bilang "kerjakan fase 16 sampai 20 secara paralel". Sesi itu menjadi koordinator: satu agen per fase di worktree masing-masing (rencana, review, kode, validate), lalu koordinator menggabungkannya satu per satu ke branch integrasi dan menjalankan **satu** validate penuh atas hasil gabungannya. Di awal kamu ditanya sekali apakah tiap rencana mau kamu setujui dulu. Branch utama, push, dan tag tetap menunggu katamu. Yang lebih cepat adalah perencanaan dan kode; uji browser tetap bergantian karena semua sesi berbagi `psm_e2e_slots`. Butuh harness yang agennya bisa memanggil agen lagi (Claude Code bisa). Aturannya di `psm-develop/references/phase-agents.md`, dari pengalaman carousel (lima fase) dan prestawp (tujuh fase).

**Validate di latar (hanya bila kamu minta).** Lapis Docker psm-validate lama dan hampir seluruhnya waktu tunggu. Bila kamu bilang "lanjut fungsi berikutnya selagi validate jalan", psm-develop meng-commit fungsi yang baru diterapkan sebagai titik-cek (`wip(unverified): …`), membuat **snapshot** (worktree beku pada commit itu), dan menjalankan lapis Docker di sana tanpa agen (`ps-validate-docker.py`: Lapis 1, 2, 5, 4; tanpa Lapis 3) — satu pemberitahuan di akhir, tanpa token selama menunggu. Folder kerja langsung meneruskan plan dan penerapan fungsi berikutnya.

- Temuan snapshot dilipat ke folder kerja: kelas `spec`/`kode` diperbaiki lewat jalur cepat dan fungsi yang lebih baru ikut diperiksa; kelas `desain` menghentikan kereta dan kamu yang memutuskan.
- Paling banyak dua fungsi belum tervalidasi sekaligus, dan satu validasi Docker sekali waktu.
- Vonis snapshot **bukan** status module: lolos tetap hanya dari satu validate penuh (Lapis 3 dan semua browser) atas folder kerja di akhir.
- Mode ini tak pernah dipilih sendiri, juga tidak di headless (kecuali pemanggil memberi `--verify-background`). Uji bankwire 2026-12-24: 83 menit berurutan menjadi 50 menit, tanpa gangguan antar-run.

Skripnya `psm-develop/scripts/ps-snapshot.py` (`start`, `status`, `drop`) dan `psm-validate/scripts/ps-validate-docker.py`; aturannya di `psm-develop/references/background-verify.md`.

---

### psm-fix — one small fault, a short path

For something that shows or behaves wrong while you know what it should be. psm-plan and psm-develop are built for new functions; this one goes **finish line → proven cause → one approval → smallest change → check**, with no plan files, no psm-review-loop and no psm-validate run.

```
/psm-fix modules/ps_banner on a phone the product choices drop below each other, they should stay in one row
```

Name what happens now and what should happen instead: that sentence is what the result is held against. When it can be read in two ways, psm-fix asks before it looks for the cause.

**Checks.** PHP syntax, the static scan (Layer 1) before and after, and for anything visible the page itself in a test shop, whose address you get. What could not be proven is named.

**Hands over to psm-develop** when the fix needs a new function, table, column, hook or setting, or changes data the shop already holds. After two failed fixes it stops and reports instead of patching on.

**Result:** the repaired module and one line in the module's context. Run `psm-validate` before the next release, or at once when the fix touches prices, stock, orders, payment or access.

---

### psm-cross-version — satu codebase, tiga versi

Mengubah module existing — sering ditulis untuk versi lawas — jadi **satu codebase yang jalan di semua versi target sekaligus** (bawaan 1.7.x, 8.x, dan 9.x). Bukan upgrade satu arah, bukan dua codebase. Butuh minimal dua versi: bila `psm_target_versions` hanya berisi satu, skill menanyakan versi run saat dipanggil. Memetakan API berisiko per versi, merancang cabang `version_compare`/shim yang aman, lalu membuktikannya.

Selain API yang sudah dihapus (Lapis 1), ia memakai `ps-deprecated-scan.py` (milik psm-validate) untuk peringatan dini API ber-`@deprecated` yang akan hilang di versi berikutnya. Acuannya:
- `references/version-safe-patterns.md` — cara aman menjembatani legacy/modern per area (hook, controller, template, persistence, service);
- `references/core-api-traps.md` — jebakan core yang **diam** dan tak bergantung versi: hook terdaftar di nama alias tetap hidup, `Cache::getInstance()` bisa melempar `Error`, key Memcache(d) di atas 250 byte gagal tanpa pesan, dan lainnya;
- `references/upgrade-cleanup.md` — pembersihan file sisa rilis lama (lihat di bawah).

Widget jQuery tulisan tangan diganti library dari `psm-agent-expert/assets/js-libraries.md`, bukan ditulis ulang dari nol.

Panggil saat: module lama mau jalan di versi baru, atau psm-validate menemukan API yang dihapus.

```
/psm-cross-version /home/budi/modules/ps_banner
   → peta risiko per versi → rencana → konfirmasi → terapkan → psm-validate
```

**Hasil:** module cross-version + `<module-path>/.psm-cross-plan.md`. Bila pindai sudah bersih **dan** tak ada file sisa yang belum dibersihkan, dia berhenti dengan status `sudah-aman` alih-alih mengarang perubahan.

**File sisa rilis lama.** Deploy versi baru di atas instalasi lama (upload zip, salin folder, rsync tanpa `--delete`) tak pernah menghapus file yang dibuang saat porting. Repo jadi bersih, tapi toko tetap menjalankan front controller dan override lama. Contohnya `mycarrier_rj`: server masih memanggil `Tools::jsonEncode` lewat `controllers/front/AddressController.php` 1.x. Karena itu `scripts/ps-removed-files.py` menginventaris file yang pernah dibuang (dari sejarah git, tag rilis, atau folder rilis lama) beserta md5 tiap versinya. Skill lalu menulis skrip upgrade yang menghapus file itu hanya bila isinya persis rilis lama, dan mencabut override lewat `Module::removeOverride`. Skenario Lapis 5 membuktikan pembersihannya. Template dan aturannya ada di `references/upgrade-cleanup.md`.

---

### psm-optimize — percepat tanpa memecah

Mempercepat module lewat cache & service container PrestaShop, **tanpa** mengubah perilaku fungsional dan tanpa memecah kompatibilitas. Disiplinnya ukur-dulu:
- **Triase porsi dulu.** Sebelum katalog, rencana, atau profiler: alur-alur module diukur di core asli lewat `ps-perf-probe.py` (milik psm-validate; spesifikasinya di `<module-path>/.psm-perf-probes.json`) — berapa milidetik dan berapa query porsi module di tiap alur. `ps-hotspot-scan.py` menunjuk kandidat statis (mis. N+1); profiler (Blackfire/Xdebug) hanya dipakai untuk atribusi yang tak bisa dipisah probe.
- **Verifikasi ganda di akhir** — tetap lolos validate di tiap versi target **dan** angka probe benar-benar membaik terhadap baseline yang ditulis ke `.psm-optimize-plan.md` sebelum apa pun diubah.

**Ramping code mati & usang.** Jalur terpisah dari performa — dijalankan bila kamu menanyakannya atau memberi `--ramping`, dan ditawarkan sekali saat module sudah ramping. `ps-dead-code.py` mencari kandidat code mati secara statis, `ps-deprecated-scan.py` menandai API usang. Tiap kandidat dibuktikan dulu sebelum dihapus; aturannya di `references/lean-code.md`.

```
/psm-optimize /home/budi/modules/ps_banner
   → triase probe → rencana → konfirmasi → terapkan → validate + banding angka probe
/psm-optimize /home/budi/modules/ps_banner --ramping
   → kandidat code mati & usang → bukti → konfirmasi → hapus → validate
```

**Hasil:** module teroptimasi + `.psm-optimize-plan.md` + metrik sebelum/sesudah. Bila probe menunjukkan module sudah ramping (`summary.lean`) dan tak ada kandidat yang biayanya berarti, statusnya `sudah-ramping` — no-op sukses, bukan run rusak.

---

### psm-validate — vonis berbasis bukti

Menilai apakah module sehat di 1.7/8/9 lewat **lima lapis**, dari yang murah dan deterministik sampai yang mahal dan nyata:

| Lapis | Apa | Butuh |
|---|---|---|
| 1 | Pindai statis terhadap `ps-rules.json` (API/hook/kelas/dependency yang dihapus per versi); panggilan yang dijaga cek versi/fitur jadi warning, bukan error | — |
| 2 | Uji install di PrestaShop core asli via `prestashop-flashlight` + PHPStan | Docker |
| 3 | Review adversarial e-commerce (uang, stok, pajak, multi-shop) — empat reviewer paralel, satu per lensa, dengan sumber core dari image lokal | subagent (atau fallback inline) |
| 4 | Uji perilaku browser E2E (Playwright), spec di `tests/e2e/*.json` | Docker + image browser Playwright (`docker pull mcr.microsoft.com/playwright:v1.66.0-noble`, sekali per mesin) |
| 5 | Skenario kondisi-rusak: `given` (SQL/shell) membentuk keadaan rusak, `when` menjalankan install/upgrade/uninstall/reset, `then` memeriksa DB. Spec di `tests/scenarios/*.json` | Docker |

Bacalah **`ready`**, bukan cuma `pass`. `pass` sengaja buta terhadap tuntas-tidaknya bukti; `ready` baru `true` bila tiap lapis yang diwajibkan benar-benar terevaluasi. Runner tanpa Docker menghasilkan `ready: false` — itu jujur, bukan cacat module.

**Lapis 5 menggerbang hanya module yang mengapalkan skenario.** Module tanpa `tests/scenarios/` tak dihukum; module yang punya, wajib lolos. Nol skenario tak pernah dihitung lolos, dan file skenario yang **dilewati** karena bentuknya salah ikut menjatuhkan `ready` — satu file rusak tak menggagalkan lapis, tapi skenario itu juga tak boleh diklaim teruji. Cek spec Lapis 4/5 tanpa Docker dengan `scripts/ps-spec-lint.py`: ia menolak bentuk salah dan SQL yang pasti salah — nama tabel `ps_` diketik langsung (pakai `{prefix}`), `TABLE_NAME` information_schema tanpa `{prefix}` (selalu 0, hijau palsu), atau `INSERT` ke `{prefix}configuration` tanpa `date_add`/`date_upd` (ERROR 1364).

**Urutan di versi utama.** Lapis 2 (install + PHPStan, satu-dua menit) jalan sendiri lebih dulu, bersamaan dengan review Lapis 3; Lapis 5 dan browser baru jalan sesudah keduanya bersih. Salah ketik di file uji jadi ketahuan sebelum ratusan skenario dibayar.

**Vonis basi.** Sebelum skill pemanggil menyatakan lolos atau meng-commit, `ps-verdict-fresh.py` memastikan vonis itu masih atas isi module yang sekarang. Aturan lengkap untuk skill yang memakai psm-validate sebagai gerbang: `references/caller-contract.md`.

```
/psm-validate ps_banner                  # semua versi di psm_target_versions
/psm-validate ps_banner --versions 9.1   # mempersempit; versi di luar config ditolak
```

**Dua mode.** *Harian* (default) memakai ulang bukti yang dibuat atas **isi** module yang sama — menyentuh file tanpa mengubahnya tak membuang apa pun, menyunting dokumentasi (`.md`/`.rst`) tak membasikan lapis mana pun, dan menyunting spec `tests/e2e/` hanya mengulang uji browser. Jadi perbaikan kecil tak mengulang semuanya dari nol. Perubahan yang hanya menyentuh tampilan (`views/css|js|img`, template `.tpl`) diuji dulu lewat *mode bayangan*: run tetap penuh, tapi tiap kali dicatat apakah memakai ulang Lapis 2/5 akan aman; setelah terbukti, kelas itu bisa dinyalakan lewat `psm_incremental_classes`. *Rilis* (dipilih saat skill menawarkan cakupan uji) memvalidasi **dari nol**: hanya bukti sesi itu yang dihitung, dan hanya mode ini yang menghasilkan `release_grade: true` — pakai sebelum module dikapalkan.

> **Sebut versi minor.** Sejak 2026-07-30 aturan bisa khas-minor (mis. theme di-hardcode = error di 9.1 karena instalasi baru 9.1 default ke Hummingbird). Aturan itu hanya menyala bila target menyebut minornya: pakai `9.1`, bukan `9`. Target telanjang melewatinya dan melaporkannya sebagai `minor_rules_skipped` → Lapis 1 tak konklusif → `ready` jatuh.

**ZIP rilis.** psm-validate menilai folder module, sedangkan toko menerima ZIP. Minta "buat ZIP rilis" (atau terima tawarannya sesudah validate mode rilis lolos), maka `ps-release-zip.py`:

1. merakit ZIP dari commit terakhir, dengan aturan `export-ignore` yang sama seperti CI yang memakai `git archive`, ditambah `.zipignore` dan daftar tetap (`tests/`, `.psm-*`, `.memlog.md`, file alat);
2. menolak bila ada file yang diuji tetapi belum di-commit, versi yang tak sama di `config.xml`/`upgrade/`, versi yang sudah pernah dirilis dengan isi lain, kunci rahasia, atau paket pengembangan di `vendor/`;
3. memasang module **dari ZIP itu** di toko bersih tiap versi target.

Nama `<module>-<versi>.zip` (+ `.sha256`) hanya diberikan bila semuanya terbukti dan vonis rilisnya masih segar; selain itu `-draft`. Hasilnya di `_bmad-output/psm-release/`. Tag, push, dan unggah tetap menunggu perintahmu. Aturannya: `references/release-zip.md`.

**Toko uji manual.** Minta "buat toko uji manual", dan `ps-manual-shop.py` menyalakan satu PrestaShop yang menetap di alamat LAN komputer ini, dengan kode terbaru module dan data contoh. Kamu mencobanya dari komputer atau HP mana pun di jaringan yang sama:

```
uv run .claude/skills/psm-validate/scripts/ps-manual-shop.py up modules/ps_banner       # buat atau hidupkan, beri alamat + password
uv run .claude/skills/psm-validate/scripts/ps-manual-shop.py sync modules/ps_banner     # masukkan kode terbaru, data tetap
uv run .claude/skills/psm-validate/scripts/ps-manual-shop.py status                     # semua toko, alamat, password, kode siapa
uv run .claude/skills/psm-validate/scripts/ps-manual-shop.py destroy modules/ps_banner  # hapus toko dan datanya
```

- Satu toko per module di versi target tertinggi; versi lain dengan `--version`. `stop` mematikan tanpa membuang data; sesudah komputer dinyalakan ulang, `up` menghidupkannya lagi.
- psm-develop menjalankan `sync` di akhir tiap fungsi lalu memberi alamatnya, jadi kamu bisa mencoba sebelum menjawab pertanyaan commit. Versi module yang naik dijalankan `upgrade/`-nya atas data yang sudah ada di toko itu.
- **Prototipe:** bila rencana mengubah tampilan, psm-plan menawarkan sketsa di toko itu sebelum rencana ditulis. Kode module tak berubah, dan `sync` menghapus sketsanya.
- Data contoh dan prototipe tinggal di `manual-shop/<module>/` di akar project: ikut git, tak ikut ZIP, dan tak membasikan vonis.
- Toko ini terbuka untuk semua orang di jaringan LAN dan bukan bukti validate. Di mesin yang bisa dijangkau dari internet pakai `--host localhost`.

Aturannya: `references/manual-shop.md`.

**Hasil:** JSON per versi di `psm_reports_dir` + ringkasan yang bisa ditindaklanjuti. Dipanggil otomatis sebagai gerbang mutu oleh scaffold, develop, cross-version, dan optimize.

---

### psm-module-context — memori per-module lintas sesi

Merawat lapis yang **tak bisa diturunkan dari kode**: kenapa sebuah keputusan diambil, tabel mana yang benar-benar hidup di produksi, konvensi khusus module ini, riwayat validasi. Fakta terderivasi (hook, ObjectModel, daftar file) tetap milik `ps-module-inventory.py` yang segar tiap run — skill ini tak pernah menyalinnya.

Yang membuatnya bukan sekadar catatan: **rekonsiliasi deterministik**. Fakta yang diklaim dicocokkan terhadap inventaris nyata, dan klaim yang buktinya hilang ditandai drift, bukan dibiarkan membusuk jadi dokumentasi yang berbohong.

```
/psm-module-context ps_banner
   → inventaris → rekonsiliasi klaim vs bukti → tulis/perbarui profil
```

**Hasil:** `_bmad/psm/memory/projects/<module>.md`. Dibaca psm-plan, psm-develop, psm-optimize, psm-cross-version, dan psm-agent-expert sebelum merancang apa pun — jadi tak ada workflow yang menurunkan ulang pemahaman module dari nol.

---

### psm-review-loop — review rencana sampai bersih

QA dokumen sebelum implementasi. Reviewer independen — tiga lensa: adversarial, edge-case, dan *implementer* (developer yang harus menerapkan dokumen besok tanpa bisa bertanya ke penulisnya) — mencari celah, editor triase memperbaiki yang nyata. Hasilnya dokumen yang sama, diperbaiki di tempat, plus jejak tiap ronde di memlog. Lensa tambahan bisa dipasang lewat `review_lenses` di `customize.toml`.

```
/psm-review-loop <module-path>/.psm-develop-plan.md
```

- **Batas ronde dikunci skrip** (`review-round.py`): default **1** (`max_rounds` di `customize.toml`) — satu review, satu triase, lalu berhenti dengan `selesai (single pass)` setelah jawaban yang kamu setujui diterapkan. Satu ronde mahal (~1M token), jadi menambah ronde hanya atas permintaanmu, dicatat di memlog — tak pernah di run headless.
- **Berhenti** saat satu ronde tuntas, bersih, menunggu keputusanmu, berputar-putar (oscillation), tak ada kemajuan, lensa gagal, atau batas tercapai.
- **Tak mengulang review atas isi yang sama.** `review-round.py reviewed` dijalankan skill pemanggil lebih dulu: rencana yang sudah bersih atau sudah kamu setujui (`approve`, dicatat dengan sha256 isinya) tak direview lagi selama isinya tak berubah.
- Dipanggil otomatis oleh psm-plan, psm-develop, psm-cross-version, dan psm-optimize **hanya untuk rencana berisiko**.
- **Lensa bawaan.** Lensa adversarial dan edge-case adalah salinan utuh skill BMAD `bmad-review-adversarial-general` dan `bmad-review-edge-case-hunter` (lisensi MIT), dibundel di `psm-review-loop/references/lenses/`, jadi review berjalan sama apa pun versi BMad yang terpasang. Asal-usul, versi, dan cara memperbarui: `references/lenses/NOTICE.md`.

**Hasil:** dokumen yang diperbaiki + status penutupan (`single_pass`, `clean`, `awaiting_decision`, `cap`, …).

---

## Alur kerja umum

**Module lama → cross-version → rilis**
```
psm-cross-version <module>   # analisis API berisiko → rencana → konfirmasi → terapkan
        ↓ (memanggil otomatis)
psm-validate <module>        # bukti lolos di 1.7.x + 8.x + 9.x
```

**Module baru dari ide**
```
psm-agent-expert             # brainstorm fungsi e-commerce
        ↓
psm-scaffold <nama>          # kerangka cross-version, lolos standar sejak awal
        ↓
psm-develop <module>         # tambah fungsi terpilih
        ↓
psm-validate <module>        # verifikasi
```

**Module lambat → cepat**
```
psm-optimize <module>        # triase probe → rencana → terapkan
                             # verifikasi GANDA: kompatibilitas + angka probe membaik
```

**Small fix**
```
psm-fix <module> <what is wrong, what it should be>   # one approval → fixed and checked
        ↓ (before the next release)
psm-validate <module>
```

**Memperdalam module yang sudah jalan** — rantai penuh, tiap panah boleh jadi sesi terpisah
```
psm-module-context <module>  # (sekali) endapkan konvensi & keputusan module
        ↓
psm-ideate <module>          # gali lima arah → backlog .psm-ideas.md
        ↓ (ide berstatus `dipilih`)
psm-plan <module>            # (module besar: bagi jadi fase → .psm-roadmap.md)
                             # rancang + validasi rencana → BERHENTI
        ↓ (pasangan artefak rencana)
psm-develop <module>         # resume dari rencana → terapkan
        ↓
psm-validate <module>        # vonis 5 lapis
```

> Rantai ini sengaja bisa dipotong di mana saja. Backlog dan artefak rencana bertahan lintas sesi, jadi menggali hari ini dan menerapkan minggu depan adalah alur yang didukung, bukan penyimpangan. Kalau maksudmu sudah jelas, lompat langsung ke `psm-develop` — psm-ideate dan psm-plan opsional.

> **Titik aman untuk ganti sesi.** Alur panjang (develop, cross-version, optimize, validate) menyebut sendiri tiap kali mencapai titik aman: rencana disetujui, semua item diterapkan, Fase 0 tergabung, satu versi bersih, vonis keluar. Di titik itu agen menampilkan satu baris berisi apa yang tersimpan dan perintah untuk melanjutkan. Mau berhenti? Ketik "simpan dan berhenti": agen menyelesaikan langkah yang sedang jalan, mencatat status, lalu berhenti. Setelah itu buka sesi baru (`omp`, bukan `omp -c`) dan jalankan perintah tadi. Jangan memutus agen di tengah edit file atau uji Docker. Aturannya: `bmod-psm/scripts/safe-stop.md`.

> **Pola keamanan:** semua workflow yang mengubah source (cross-version, develop, optimize) bekerja **rencana → konfirmasi → terapkan → verifikasi**. Perubahan tak diterapkan tanpa persetujuanmu, dan tak ada yang dinyatakan "selesai" sebelum lolos `psm-validate` di ketiga versi. Gunakan git untuk pembatalan. `psm-fix` also waits for your approval, but checks only what the fix touches; it says so and leaves `psm-validate` to the release.

---

## Bagaimana skill saling memanggil

Sebelas skill ini bukan sebelas alat terpisah yang kebetulan senama. Sebagian besar pekerjaan tiap workflow justru dikerjakan **milik skill lain** — dan itu disengaja: satu kemampuan punya satu pemilik, sisanya memakai, supaya tak ada dua implementasi yang boleh berbeda jawaban.

Ada **tiga bentuk keterkaitan** yang berbeda, dan membedakannya penting saat kamu memodifikasi skill:

### 1. Delegasi skill → skill (satu skill memanggil skill lain)

Ada tiga arah, semuanya searah:

| Pemanggil | Yang dipanggil | Kapan & kenapa |
|---|---|---|
| `psm-scaffold`, `psm-develop`, `psm-cross-version`, `psm-optimize` | **`psm-validate`** | Di fase verifikasi, otomatis. Vonis lolos/gagal **bukan** penilaian mereka sendiri — mereka membaca JSON psm-validate apa adanya. Tak satu pun boleh menyatakan "selesai" tanpa vonis itu. |
| `psm-plan`, `psm-develop`, `psm-cross-version`, `psm-optimize` | **`psm-review-loop`** | Untuk rencana berisiko (data existing atau multistore, atau atas permintaanmu). Rencana berisiko rendah melewatinya dan mencatat alasannya. |
| `psm-agent-expert` | delapan workflow (scaffold, ideate, plan, develop, fix, cross-version, optimize, validate) | Sebagai router. Memetakan maksud → workflow (`references/route-workflow.md`), menyiapkan konteks (path module, versi target, hasil brainstorm) lebih dulu, lalu meringkas hasilnya kembali. |

Tiga workflow juga **mengarahkan ke `psm-scaffold` lalu berhenti** bila targetnya ternyata bukan module (`looks_like_module: false`): `psm-develop`, `psm-plan`, `psm-ideate`. Itu gerbang target — mereka menolak merancang di atas ketiadaan, alih-alih menghasilkan scan kosong yang menyerupai sukses.

Di dalam dirinya sendiri, `psm-validate` mendelegasikan ke **empat** subagent (bukan skill): reviewer Lapis 3, satu per lensa, supaya lensa adversarialnya bekerja di konteks bersih. Konkurensi lintas-versi juga bukan urusan subagent — `ps-run-layer.py` mem-boot beberapa versi serentak sebagai subproses — lewat `--jobs` untuk Lapis 2/5, dan untuk E2E lewat slot sedaemon (`--slots`, default `psm_e2e_slots`) — dan vonis tetap milik skrip.

### 2. Skrip milik bersama (skill X menjalankan skrip milik skill Y)

Ini keterkaitan yang paling padat, dan yang paling sering luput saat menyunting. Tiap skrip punya **satu skill pemilik**; yang lain memanggilnya lewat path `<skills-dir>/<pemilik>/scripts/…`. Kekecualiannya milik `bmod-psm`: `/bmad setup psm` memasangnya ke `_bmad/psm/scripts/`, dan di situlah semua skill memanggilnya:

| Skrip | Pemilik | Dipakai juga oleh | Untuk apa |
|---|---|---|---|
| `resolve-psm-config.py` | `bmod-psm` | **kesebelas skill** | Satu-satunya cara membaca config. Tak ada skill yang boleh mem-parse file config sendiri. |
| `memlog.py` | `bmod-psm` | workflow yang mencatat memlog | Menambah catatan ke `.memlog.md`. |
| `ps-module-inventory.py` | `psm-develop` | `psm-plan`, `psm-ideate`, `psm-optimize`, `psm-module-context`, `psm-review-loop` | Fakta module yang terderivasi dari kode: hook terdaftar, ObjectModel + tabel, controller, daftar file. Juga sumber gerbang `looks_like_module`. |
| `ps-module-context.py` | `psm-module-context` | `psm-scaffold`, `psm-ideate`, `psm-plan`, `psm-develop`, `psm-fix`, `psm-cross-version`, `psm-optimize`, `psm-validate` | `init`/`note`/`reconcile` atas profil per-module. Tiap workflow mencatat **satu baris** per run. |
| `ps-static-scan.py` | `psm-validate` | `psm-plan`, `psm-develop`, `psm-fix`, `psm-cross-version` | Lapis 1. Dipakai sebagai **baseline** sebelum menyentuh file — supaya error pra-eksisting tak salah dituduhkan ke perubahan run ini. |
| `ps-idea-backlog.py` | `psm-ideate` | `psm-plan` | Membaca ide berstatus `dipilih` sebagai masukan rencana. |
| `ps-roadmap.py` | `psm-develop` | `psm-plan`, `psm-agent-expert` | Posisi di roadmap ("3 dari 10"), fase berikutnya dan perintahnya; menandai fase. |
| `ps-plan-archive.py` | `psm-develop` | `psm-plan`, `psm-cross-version`, `psm-optimize` | Memindah siklus rencana yang sudah tertutup ke `.archive.md`/`.json` supaya rencana aktif tak membengkak. |
| `review-round.py` | `psm-review-loop` | `psm-plan`, `psm-develop`, `psm-cross-version`, `psm-optimize` | `reviewed` (perlu review lagi?) dan `approve` (catat persetujuanmu atas isi persis rencana). |
| `ps-fact-probe.py` | `psm-validate` | `psm-plan`, `psm-develop` | Menguji fakta rencana di core asli sebelum review. |
| `ps-manual-shop.py` | `psm-validate` | `psm-plan` (prototipe), `psm-develop` (`sync` di akhir fungsi), `psm-fix` (melihat halamannya) | Toko uji manual yang menetap di LAN. |
| `ps-deprecated-scan.py` | `psm-validate` | `psm-cross-version`, `psm-optimize` | Peringatan dini API ber-`@deprecated`. |
| `ps-perf-probe.py`, `ps-plan-layers.py` | `psm-validate` | `psm-optimize` | Triase porsi per alur di core asli; rencana lapis untuk verifikasi. |
| `ps-spec-lint.py` | `psm-validate` | `psm-develop` | Cek spec E2E/skenario tanpa Docker sebelum boot. |
| `ps-removed-files.py` | `psm-cross-version` | `psm-review-loop` | Inventaris file sisa rilis lama (dipakai saat triase rencana pembersihan). |

Sisanya milik satu skill saja: `ps-scaffold.py` (scaffold), `ps-hotspot-scan.py` + `ps-profile-summary.py` + `ps-dead-code.py` (optimize), dan skrip lapis lain di psm-validate (`ps-run-layer`, `ps-flashlight-run`, `ps-e2e-run`, `ps-scenario-run`, `ps-aggregate`, `ps-core-src`, `ps-lens-index`, `ps-lens-save`, `ps-visual-save`, `ps-verdict-fresh`, plus `ps-watch`, `ps-wrap-up`, dan `ps-validate-docker` — penggerak lapis Docker tanpa agen untuk mode *validate di latar*). Plan `--per-version` memancarkan `adversarial` (reuse Lapis 3, dengan `--multistore`) dan `next_commands` (baris perintah persis langkah berikutnya: Lapis 1 satu pass, Lapis 2/5 versi tuan rumah serentak lalu versi lain di latar bersama langkah E2E, watch, gabung lensa, wrap-up); `ps-watch.py` memblokir atas log kemajuan dan hanya mencetak START/END gagal/SLOW/STALL/DONE (pengganti polling); `ps-wrap-up.py` menjalankan aturan Gabung Lapis 3, visual-pending, `--merge-only`, Lapis 1 kanonik, dan agregat. Kontrak bersama untuk skill yang memanggil psm-validate sebagai gerbang: `psm-validate/references/caller-contract.md`.

> Konsekuensi praktis: **mengubah output sebuah skrip berarti mengubah kontrak untuk setiap pemakainya.** `ps-module-inventory.py` punya lima pemakai di luar pemiliknya; `resolve-psm-config.py` punya sebelas.

### 3. Artefak sebagai jembatan (satu menulis, lain membaca)

Yang membuat rantai bisa dipotong jadi sesi terpisah. Artefak ini file biasa di disk, jadi ia bertahan setelah sesi ditutup:

| Artefak | Ditulis | Dibaca | Perannya |
|---|---|---|---|
| `<module>/.psm-ideas.md` | `psm-ideate` | `psm-plan` | Backlog ide. Hanya yang berstatus `dipilih` yang menyeberang. |
| `<module>/.psm-develop-plan.md` + `.json` | `psm-plan` *dan* `psm-develop` | keduanya + `psm-module-context` | Kontrak bersama — namanya sengaja berprefix `psm-develop` meski psm-plan yang biasanya melahirkannya. psm-plan menulis status `direncanakan`; psm-develop yang mengubahnya jadi `diterapkan`. |
| `<module>/.psm-roadmap.md` | `psm-plan` (isi), `psm-develop` (status fase) | keduanya + `psm-agent-expert` | Fase module besar dan posisinya. `ps-roadmap.py` menghitung "3 dari 10" dan memberi perintah berikutnya; `done` ditolak tanpa bukti di rencana. |
| `_bmad/psm/memory/projects/<module>.md` | `psm-module-context` (+ satu baris dari tiap workflow) | **semua** workflow & agent-expert | Memori lintas sesi: konvensi, keputusan, jurnal. |
| `_bmad/psm/memory/tech/` + `ecommerce/` | `psm-agent-expert` | semua workflow | Knowledge base bersama. |
| `_bmad/psm/memory/project-index.md` + file yang didaftarnya | `psm-agent-expert` | semua workflow kecuali `psm-module-context` (di `psm-validate` juga peninjau Lapis 3; di `psm-review-loop` lensa implementer) | Pengetahuan khusus project di luar bibit (mis. sistem luar yang dihubungkan module, fakta toko live). |
| `psm-agent-expert/assets/ui-standards.md`, `js-libraries.md` | repo psm (dirawat lewat agent-expert) | scaffold, ideate, plan, develop, fix, cross-version, optimize | Standar UI dan daftar library JS. Satu sumber; salinan lama `tech/ui-standards.md` di KB diabaikan. |
| `manual-shop/<module>/` (akar project) | `psm-plan`, `psm-develop`, kamu | `ps-manual-shop.py` | Data contoh (`seed/*.php`) dan prototipe tampilan (`prototypes/<nama>/`) toko uji manual. |
| `<module>/.psm-plan-facts.json` | `psm-plan` / `psm-develop` | `ps-fact-probe.py`, `psm-review-loop` | Fakta rencana berprobe; yang `holds` tak digugat lagi di review. |
| `<module>/.psm-perf-probes.json` | `psm-optimize` | `ps-perf-probe.py` | Alur yang diukur untuk triase porsi dan baseline. |
| `<module>/.memlog.md` | skill pemanggil + `psm-review-loop` | keduanya | Jejak ronde review, persetujuan rencana (`plan approved … sha256=`), dan asumsi run headless. |
| `<module>/.psm-cross-plan.md`, `.psm-optimize-plan.md` | cross-version / optimize | pemiliknya sendiri (resume) + `psm-review-loop` | Status lintas sesi bagi skill itu sendiri; direview psm-review-loop bila berisiko. |
| `<module>/.psm-*-plan.archive.md` + `.json` | `ps-plan-archive.py` | — (tak dibaca saat resume) | Siklus rencana yang sudah tertutup. |

**Aturan yang berlaku di semua jembatan:** artefak dibaca untuk **rekonsiliasi**, bukan dipercaya buta. Setiap skill yang resume menjalankan ulang inventaris/scan lebih dulu dan mengoreksi status yang tak lagi didukung bukti — kalau kamu `git revert` sesuatu, status `diterapkan`-nya dikoreksi, bukan diteruskan sebagai kebohongan.

### Membacanya sebagai satu gambar

```
                     bmod-psm ──resolve-psm-config.py──> (semua skill)
                         │
                psm-agent-expert ──routing──> (semua workflow)
                         │
   psm-ideate ──.psm-ideas.md──> psm-plan ──.psm-develop-plan.*──> psm-develop
        │                            │                                 │
        └────────ps-module-inventory.py (milik psm-develop)────────────┘
                                     │
        psm-scaffold / psm-develop / psm-cross-version / psm-optimize
                                     │
                              memanggil psm-validate  ──> vonis (ready/pass)
                                     │
                    ps-module-context.py (milik psm-module-context)
                                     │
                        projects/<module>.md  ──> dibaca semua
```

---

## Apa yang membuat hasilnya akurat

- **Aturan kompatibilitas di-embed** — daftar API/hook/kelas/dependency yang dihapus per versi (PS8 & PS9) ada di `psm-validate/assets/ps-rules.json`, dari riset devdocs resmi. Validasi tak menebak.
- **Uji di PrestaShop core asli** — `psm-validate` & `psm-optimize` menjalankan tool terhadap PrestaShop sungguhan di flashlight per versi, bukan stub.
- **Pola version-safe** — katalog cara aman menjembatani legacy/modern (hook, controller, template, persistence, service) di `psm-cross-version/references/version-safe-patterns.md`, plus jebakan core yang diam di `core-api-traps.md`.
- **Pelajaran dari project nyata** — perbaikan yang ditemukan agen di project (patch di `_bmad-output/psm-skill-patches/`, catatan memlog) dibawa kembali ke repo psm, diuji, lalu dipasang ulang ke semua project.
- **Knowledge base hidup** — agent memperbarui pengetahuan saat menemukan breaking change/versi baru, jadi module makin pintar seiring waktu.

---

## Struktur

```
.claude/skills/          # pohon skill terpasang (live)
  psm-agent-expert/      # agent hub + 4 capability (references/)
                         #   + assets/ui-standards.md, assets/js-libraries.md
  psm-validate/          # 5 lapis: ps-static-scan.py + assets/ps-rules.json, ps-flashlight-run.py,
                         #   ps-e2e-run.py, ps-scenario-run.py; orkestrasi ps-plan-layers.py,
                         #   ps-run-layer.py, ps-watch.py, ps-wrap-up.py, ps-aggregate.py;
                         #   ps-spec-lint.py, ps-fact-probe.py, ps-perf-probe.py, ps-verdict-fresh.py,
                         #   ps-release-zip.py (ZIP rilis), ps-manual-shop.py (toko uji manual);
                         #   references/caller-contract.md (kontrak skill pemanggil)
  psm-cross-version/     # + references/version-safe-patterns.md, core-api-traps.md,
                         #   upgrade-cleanup.md; scripts/ps-removed-files.py
  psm-scaffold/          # + ps-scaffold.py (generator kerangka)
  psm-ideate/            # + ps-idea-backlog.py (backlog ide per-module + sync ke rencana)
  psm-plan/              # perencanaan tanpa apply; artefak dilanjutkan psm-develop
  psm-develop/           # + ps-module-inventory.py, ps-plan-archive.py, ps-roadmap.py (fase & posisi),
                         #   ps-parallel.py (worktree per fungsi), ps-snapshot.py (snapshot validate di latar),
                         #   references/ecommerce-function-catalog.md, plan-facts.md, roadmap.md
  psm-fix/               # SKILL.md only: it runs the scripts of psm-validate and psm-module-context
  psm-optimize/          # + ps-hotspot-scan.py, ps-dead-code.py, references/optimization-catalog.md,
                         #   perf-probes.md, lean-code.md
  psm-module-context/    # + ps-module-context.py (konteks per-module + rekonsiliasi)
  psm-review-loop/       # + review-round.py (ronde review, batas dikunci, penutupan)
  bmod-psm/              # record module untuk BMad v7: bmod.toml (versi, default, pertanyaan setup),
                         #   roster.toml, help/routing.toml, retired.toml; scripts/ dipasang ke
                         #   _bmad/psm/scripts/: resolve-psm-config.py, memlog.py, migrate-config.py,
                         #   write-agent-rules.py -> AGENTS.md / CLAUDE.md / .omp/RULES.md,
                         #   safe-stop.md: titik aman untuk ganti sesi,
                         #   kb-seed/ + seed-kb.py: bibit knowledge base -> _bmad/psm/memory/

install-psm.py           # pasang/update skill ke project dengan cadangan editan lokal
                         # (jejak install: .claude/skills/.psm-install-manifest.json di project)

docs/psm/                # README ini + install.md (panduan instal)

.pi/settings.json        # menunjuk pi ke pohon .claude/skills/ lewat path relatif
                         # (portabel & aman di-commit; opencode tak perlu apa pun)

skills/reports/
  prestashop-module-builder-plan.md   # rencana & riset lengkap (asal-usul bibit knowledge base)
  psm-module-validation.md            # laporan validasi module psm

_bmad/psm/memory/        # knowledge base bersama (diisi dari bibit module)
  tech/                  # kb-index.md (peta: buka dulu), ringkasan breaking changes/hooks/persistence,
                         # dan file pendalaman per topik (hook, FO/BO, pembayaran, pengiriman, keamanan, ...)
  ecommerce/             # katalog fungsi, arketipe module, ekspektasi merchant, pasar Indonesia,
                         # lensa elicitation, checklist adversarial
  project-index.md       # daftar file pengetahuan khusus project ini (bukan bibit)
  projects/              # profil per module — diproduksi psm-module-context,
                         # bukan bagian bibit
```

---

## Troubleshooting

- **"Docker tidak tersedia"** saat validasi/optimasi → uji flashlight dilewati; validasi tetap jalan dengan aturan statis saja, tapi uji perilaku di core asli butuh Docker. Pasang Docker lalu ulangi.
- **Knowledge base kosong** → `uv run _bmad/psm/scripts/seed-kb.py --project-root .` (atau jalankan ulang `install-psm.py`). Pengisian otomatis hanya sekali per project, jadi file bibit yang dihapus sesudahnya diisi lewat perintah ini.
- **Skill psm berhenti dengan "config BMad tak terbaca"** → `_bmad/config.toml` atau lapis `custom/`-nya rusak; perbaiki file yang disebut pesannya. Skill sengaja tak memakai default sebagai gantinya.
- **JSON resolver memuat `legacy_config_pending`** → config psm 1.x belum dipindah dan belum berlaku; jalankan perintah `migrate-config.py` di `warnings`, atau ulangi `install-psm.py`.
- **Image flashlight lama diunduh** → image besar (GB); unduhan pertama per tag versi makan waktu, setelahnya di-cache lokal.
- **Mau ubah versi target** → tulis `psm_target_versions` di `[modules.psm]` pada `_bmad/custom/config.toml`. Semua skill mengikutinya di run berikutnya; psm-validate menolak config run lama (`error: config project berubah`) dan menyebut perintah `ps-run-config.py` untuk membuatnya ulang.
- **`error: --versions … di luar versi target`** atau **`--config … menargetkan … di luar psm_target_versions project`** → agen meminta versi yang tak ada di setelan project. Bukan bug: ubah `psm_target_versions` bila versi itu memang ditarget.
- **Validate masih meninjau scope toko padahal default `tidak`** → ada module yang masih memegang keputusan `multistore=ya` lama; keputusan module menang atas default. Lihat semuanya sekaligus: `uv run .claude/skills/psm-module-context/scripts/ps-module-context.py multistore --memory-dir _bmad/psm/memory --all` (daftar `differs_from_default`). Membalik satu module: `uv run .claude/skills/psm-module-context/scripts/ps-module-context.py multistore-set --memory-dir _bmad/psm/memory --module <module> --value tidak --reason "<alasan>"` — baris baru ditambahkan, baris lama tetap. Sesudah nilainya berubah, review Lapis 3 berikutnya penuh (temuan scope toko lama tak dibawa).
- **Dua sesi mengerjakan module yang sama dan hasilnya saling menimpa** → satu folder hanya untuk satu sesi penulis. Pakai worktree per fungsi (lihat *Kerja paralel* di bagian psm-develop); cek siapa memegang apa: `uv run .claude/skills/psm-develop/scripts/ps-parallel.py check <module-path>` (`sessions`, `others[].functions`).
- **`status: rebase_multi_commit` saat menggabung** → branch yang di-rebase punya lebih dari satu commit; sesudah penomoran ulang skrip upgrade, commit berikutnya akan menempel ke skrip milik fungsi lain. `git rebase --abort`, lalu `git merge`.
- **psm bilang ada snapshot yang menunggu** → validate di latar pernah dimulai dan worktree bekunya masih ada. `uv run .claude/skills/psm-develop/scripts/ps-snapshot.py status <module>` menunjukkan apakah penggeraknya masih jalan dan vonisnya; psm-develop melipat temuannya lalu membuang snapshot itu (`drop --keep-verdict`). Vonis snapshot tak pernah menjadi status module.
- **psm bilang ada branch yang "belum divonis sesudah merge"** → branch paralel sudah masuk, tetapi validate atas hasil gabungan belum `ready`. Biarkan psm-develop menjalankannya; daftar branch-nya di `merged_unvalidated` keluaran `ps-parallel.py check`.
- **Uji browser lama di `wait-slots`** → sesi atau project lain sedang memakai semua slot; giliran datang sendiri, yang menunggu paling lama dilayani dulu. Batasnya `psm_e2e_slot_wait` (default 60 menit), sesudah itu tercatat `no-slots`. Menaikkan `psm_e2e_slots` hanya bila memori longgar: satu slot memakai sekitar 1,5 GB.
- **Mau melewati uji browser E2E** → tulis `psm_e2e_enabled = "false"` di `[modules.psm]` pada `_bmad/custom/config.toml` (atau batasi engine via `psm_e2e_browsers`).
- **Skill `psm-*` tak muncul di pi** → tersangka pertama bukan path, tapi trust: pi mengabaikan `.pi/settings.json` untuk project yang belum dipercaya (`/trust`). Sesudah itu cek `skills` menunjuk `../.claude/skills`, dan ingat commandnya `/skill:<nama>`. Detail: [panduan instal](install.md#4-sambungkan-harness-ke-pohon-skill).
- **Agen bergeser ke bahasa/dialek lain** (mis. setelah compaction) → jalankan ulang `write-agent-rules.py`, lalu mulai **session baru**. Session lama tak membaca ulang aturan, dan melanjutkan riwayat yang sudah bergeser (`omp -c`) cenderung tetap bergeser. Teks lama berbahasa lain di project (komentar fixture, pesan commit, rencana, memlog) ikut memancing; aturannya menyebut itu bukan alasan pindah bahasa, tapi model lokal tetap terpengaruh. Arsipkan rencana yang tertutup (`ps-plan-archive.py`) dan terjemahkan teks itu ke bahasa dokumen saat sempat. Pergeseran juga bisa mulai di teks yang tak dilihat user — pesan agen ke subagent, todo, pesan commit — lalu menular bolak-balik; aturannya mewajibkan semua teks itu memakai bahasa dokumen. Untuk model lokal, pakai session pendek: `omp` baru per tahap (rencana, terapkan, validasi/rilis), bukan satu session belasan jam. Pindahlah di titik aman yang disebut agen (lihat *Alur kerja umum*). Masih bergeser juga? Pasang penjaga bahasa: isi `psm_language_guard_words` di `[modules.psm]` pada `_bmad/custom/config.user.toml`, misalnya untuk bahasa Jawa `psm_language_guard_words = "ora, wis, iki, kuwi, isih, durung, saiki, nanging, banjur, mung, kabeh, saka, sing, ing, lan, uga, kudu, amarga, telung, rong, mlaku, rampung, ijo, abang"`, jalankan ulang `write-agent-rules.py`, lalu buka session baru. Satu kata saja tidak memicu; dua kata berdekatan di satu baris memicu. Slug berstrip dan nama identifier tidak dihitung. Cek dengan `omp ttsr test --rule .omp/rules/psm-language-guard.md --source text '<kalimat>'`.
- **`ready: false` padahal `pass: true`** → baca `inconclusive_note` tiap lapis di `versions.<v>.layers`: ada bukti yang tak tuntas (Docker absen, phpstan tak menganalisis, spec E2E atau file skenario Lapis 5 dilewati, skenario yang `given`-nya gagal sehingga tak dinilai, browser tak jalan). Tambahkan bukti yang kurang — jangan menyempitkan `--require` demi hijau. File skenario dilewati? Jalankan `ps-spec-lint.py` untuk alasannya.
- **Perbaikan di skill hilang setelah update** → cari salinannya di `_bmad-output/psm-skill-backup/<waktu>/` (lengkap dengan `local-changes.patch`) atau `_bmad-output/psm-skill-patches/`, lalu bawa ke repo psm.
- **Skill `psm-*` tak muncul di opencode** → discovery-nya native, jadi biasanya soal izin: cek `permission.skill` di `opencode.json` (default bisa `ask`/`deny`) dan pastikan `tools.skill` tidak dimatikan untuk agent yang kamu pakai.
