# PrestaShop Module Builder (`psm`)

Module BMad untuk membuat, mengembangkan, meng-cross-version-kan, memvalidasi, dan mengoptimasi module PrestaShop — satu codebase yang jalan di PrestaShop 1.7.x, 8.x, dan 9.x sekaligus.

📖 **Dokumentasi lengkap (sumber tunggal):** [`docs/psm/README.md`](docs/psm/README.md)
— konfigurasi, [cara pakai + alur kerja](docs/psm/README.md#cara-pakai), [referensi per skill](docs/psm/README.md#referensi-per-skill), [knowledge base](docs/psm/install.md#knowledge-base), dan troubleshooting. Panduan pasang dari nol: [`docs/psm/install.md`](docs/psm/install.md).

Mulai cepat:
0. Salin skill ke project — `install-psm.py`; BMad v7 ikut dipasang bila project belum punya BMad (perintah yang sama untuk update; **jangan** `cp -r`, lihat [Memperbarui skill](#memperbarui-skill))
1. Sambungkan harness ke pohon skill — **Claude Code** & **opencode** nol konfigurasi; **pi** butuh satu baris di `.pi/settings.json` ([langkah 4](docs/psm/install.md#4-sambungkan-harness-ke-pohon-skill))
2. `/bmad setup psm` — tanya bahasa percakapan & dokumen, pasang skrip bersama dan nilai default
3. `/psm-agent-expert` — mulai berkonsultasi; knowledge base (9 file `tech/` + 3 `ecommerce/`) diisi dari bibit module, tanpa riset: oleh installer pada update, dan pada pasang pertama oleh skill psm mana pun yang pertama dijalankan
4. Pastikan Docker terpasang untuk uji di `prestashop-flashlight`

> Sintaks perintah mengikuti harness: `/psm-develop` di Claude Code, `/skill:psm-develop` di pi.

## Sebelas skill

| Skill | Fungsi | Panggil |
|---|---|---|
| 🛒 **psm-agent-expert** | Konsultan PrestaShop & e-commerce; pintu masuk + router ke workflow | `/psm-agent-expert` |
| **psm-scaffold** | Bikin module baru cross-version dari nol, lolos standar sejak awal | `/psm-scaffold <nama>` |
| **psm-ideate** | Gali & rawat backlog ide untuk memperdalam module dalam domainnya sendiri | `/psm-ideate <module>` |
| **psm-plan** | Rencanakan fungsi tanpa menyentuh file; rencananya dilanjutkan psm-develop | `/psm-plan <module>` |
| **psm-develop** | Tambah fungsi e-commerce ke module existing tanpa regresi | `/psm-develop <module>` |
| **psm-fix** | Fix one small fault: one approval, no plan files, checks only what changed | `/psm-fix <module> <what is wrong, what it should be>` |
| **psm-cross-version** | Ubah module lama jadi satu codebase yang jalan di 1.7/8/9 | `/psm-cross-version <module>` |
| **psm-optimize** | Percepat module via cache/service tanpa memecah kompatibilitas | `/psm-optimize <module>` |
| **psm-validate** | Vonis berbasis bukti lewat 4 lapis (statis, flashlight, adversarial, E2E) | `/psm-validate <module>` |
| **psm-module-context** | Rawat konteks per-module lintas sesi + rekonsiliasi terhadap kode | `/psm-module-context <module>` |
| **psm-review-loop** | Review rencana/spec berulang sampai tak ada temuan berat (dipanggil otomatis untuk rencana berisiko) | `/psm-review-loop <dokumen>` |

Apa yang dihasilkan tiap skill, contoh pemakaian, dan kapan memanggilnya: [Referensi per skill](docs/psm/README.md#referensi-per-skill). Skill mana memanggil skill mana, skrip milik siapa dipakai siapa, dan artefak apa yang menjembatani keduanya: [Bagaimana skill saling memanggil](docs/psm/README.md#bagaimana-skill-saling-memanggil).

## Alur khas

```
Module baru       psm-scaffold → psm-develop → psm-validate
Module lama       psm-cross-version → psm-validate
Memperdalam       psm-ideate → psm-plan → psm-develop → psm-validate
Module lambat     psm-optimize (profil → terapkan → validate + metrik)
Small fix         psm-fix → (before the next release) psm-validate
```

Tiap panah boleh jadi sesi terpisah — backlog dan artefak rencana bertahan lintas sesi. Semua workflow yang mengubah source bekerja **rencana → konfirmasi → terapkan → verifikasi**; tak ada yang disebut selesai sebelum `psm-validate` hijau di ketiga versi — dan vonis itu bukan penilaian mereka sendiri, melainkan JSON dari `psm-validate` yang dibaca apa adanya. The one exception is `psm-fix`: it checks only what the fix touches and leaves the full `psm-validate` to the release.

Rencana yang **berisiko** (menyentuh data yang sudah ada — tabel/kolom/index/`$definition`, upgrade/uninstall yang menulis ulang data — atau multistore) direview dulu oleh `psm-review-loop` sebelum diterapkan. Jumlah ronde dikunci skrip (default 3, `max_rounds` di `psm-review-loop/customize.toml`); rencana berisiko rendah melewatinya dan mencatat alasannya. Siklus rencana yang sudah tertutup dipindah ke `<rencana>.archive.md` (`ps-plan-archive.py`), jadi rencana aktif tetap kecil.

Skill-nya mengikuti Agent Skills open standard, jadi bukan cuma Claude Code: **opencode** membacanya tanpa konfigurasi apa pun dan **pi** lewat `.pi/settings.json` — detail & status **droid** di [Harness lain](docs/psm/README.md#harness-lain-opencode-pi-droid).

## Memperbarui skill

```bash
git clone https://github.com/tjengbudi/prestashop-module /tmp/psm-installer
python3 /tmp/psm-installer/install-psm.py --project /path/ke/project --dry-run   # lihat dulu
python3 /tmp/psm-installer/install-psm.py --project /path/ke/project
rm -rf /tmp/psm-installer
```

Lalu buka session agen baru di project itu. Installer sendiri menjalankan setup BMad untuk psm, yang menyalin skrip bersama ke `_bmad/psm/scripts/`, menyegarkan aturan agen di `AGENTS.md`, `CLAUDE.md`, dan `.omp/RULES.md` bila project memakainya, dan mengisi knowledge base `_bmad/psm/memory/` dari bibit module (file yang sudah diubah di project dibiarkan dan dilaporkan; lihat [knowledge base](docs/psm/install.md#knowledge-base)). Pada pasang pertama knowledge base diisi sesudah `/bmad setup psm`, karena installer tak membuat `_bmad/` sendiri. Hanya bila masih ada pertanyaan setup yang belum dijawab (pasang pertama), installer memintamu menjalankan `/bmad setup psm`.

**Dari psm 1.x ke 2.x.** psm 2.x wajib **BMad v7**, dan installer memeriksanya lebih dulu. Project tanpa BMad: modul core-tools BMad v7 dipasang otomatis (`npx skills add`, butuh Node.js dan internet; `--no-install-bmad` untuk menolak). Project yang masih BMad v6: installer berhenti sebelum menulis apa pun, karena memasang v7 di sana berarti meng-upgrade BMad project itu. Ulangi dengan `--upgrade-bmad` bila setuju, atau tetap di psm 1.x (`git checkout psm-v1` di clone installer). Jawaban config lama dipindahkan otomatis ke `[modules.psm]`, jadi `/bmad setup psm` tak menanyakannya lagi; `psm-setup` dibuang karena tugasnya diambil `/bmad setup psm`. File config lama dicadangkan ke `_bmad/.psm-config-backup-<waktu>/`.

> **Jangan mencopot modul psm lewat `/bmad` tanpa menyalin `_bmad/psm/memory/` dulu.** Pencopotan menghapus seluruh `_bmad/psm/`, termasuk knowledge base, dan pratinjaunya tak menyebut itu. Upgrade dan setup biasa tak menyentuhnya.


- File project yang berbeda dari install terakhir **dicadangkan dulu** ke `_bmad-output/psm-skill-backup/<waktu>/` (plus `local-changes.patch`), baru ditimpa.
- `.memlog.md` di folder skill (catatan agen di project) tak pernah ditimpa.
- File project yang isinya persis versi lama di riwayat repo dikenali sebagai versi lama, bukan editan: diperbarui tanpa cadangan dan tak masuk patch — jadi clone **penuh** (riwayat inilah yang dipakai; clone dangkal tetap jalan tapi tiap file berbeda dianggap mungkin-editan).
- File sisa yang terbukti milik psm (sama dengan manifest atau versi di riwayat repo, termasuk `.analysis/` dari install lama) dihapus; sisa lain hanya dilaporkan, `--prune` mencadangkan lalu menghapusnya.
- Artefak pengembangan skill (`.analysis/`) tidak dipasang.
- Agen tak boleh diam-diam mengedit `.claude/skills/psm-*`: editan disimpan dulu sebagai patch di `_bmad-output/psm-skill-patches/` untuk dibawa ke repo ini.

Detail: [panduan instal, langkah 3](docs/psm/install.md#3-tambahkan-module-psm).
