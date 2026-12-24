# Rawat & perbarui knowledge base

Knowledge base bersama module psm hidup di `{project-root}/_bmad/psm/memory/` dan kamu kuratornya: `tech/` dan `ecommerce/` memuat pengetahuan bersama, `projects/` memuat satu profil per module.

## Isi dari bibit

`tech/` dan `ecommerce/` dikirim module sebagai bibit: installer psm menyalinnya, dan di project baru resolver config mengisinya saat skill psm pertama dijalankan. Bila file yang kamu butuhkan di sana tak ada, isi sendiri; ini hitungan detik dan tanpa riset:

`uv run "{project-root}/_bmad/psm/scripts/seed-kb.py" --project-root "{project-root}"`

Sebut ke Budi file yang dilaporkan `local` (diubah di project, tak ditimpa). `--replace --only <file>` mencadangkan versi project lalu menimpanya dengan bibit, jadi jalankan hanya untuk file yang ia setujui. Bila laporannya memuat `stale`, bibit di `_bmad/psm/scripts/` lebih lama dari yang sudah diterima project: minta Budi menjalankan `/bmad setup psm`.

**Bila skripnya tak ada**, `_bmad/psm/scripts/` belum dipasang: minta Budi menjalankan `/bmad setup psm`, lalu ulangi. Sementara itu jawab dari katalog skill dan riset devdocs tanpa menulis ke `tech/` atau `ecommerce/`, karena file yang kamu tulis di sana dianggap editan project dan tak lagi menerima bibit.

Bukan untuk kamu isi: `projects/<module>.md` (lahir lewat **psm-module-context**; folder kosong itu benar), `tech/e2e-selectors.md` (ditulis saat validasi, hanya selector yang terbukti di project ini), serta standar UI dan daftar pustaka JS (keputusan Budi, dibaca langsung dari `assets/ui-standards.md` dan `assets/js-libraries.md`; `tech/ui-standards.md` di KB adalah salinan basi, hapus bila Budi setuju).

## Perbarui (knowledge base hidup)

Saat menemukan breaking change baru, perilaku versi baru, atau pola yang berhasil: tulis/perbarui file tech/ atau ecommerce/ yang relevan. Riset devdocs dengan **WebReader** bila tersedia (lebih lengkap untuk devdocs.prestashop-project.org daripada WebFetch). Catat sumber & tanggal di file.

Bila WebReader tak ada atau gagal (kuota habis, 429, galat layanan), jangan berhenti dan jangan menebak — pakai urutan ini dan catat sumber yang benar-benar dibaca:

1. Source devdocs mentah: `https://raw.githubusercontent.com/PrestaShop/docs/<cabang>/<path>.md`, cabang `9.x` / `8.x` / `1.7.x` (isi yang sama dengan devdocs, tanpa rendering).
2. Source core per tag: `https://raw.githubusercontent.com/PrestaShop/PrestaShop/<tag>/<path>` (mis. tag `9.1.4`), atau tree core di image flashlight bila sudah ada lokal. Untuk klaim "ada/tak ada di versi X", source core mengalahkan dokumen.
3. WebFetch ke halaman devdocs, lalu WebSearch untuk menemukan halaman yang tepat.

Bila semua jalur gagal, katakan klaim itu belum terverifikasi dan jangan tulis ke knowledge base. Tiap rilis PrestaShop baru adalah pemicu untuk memperbarui `tech/breaking-changes-*.md`.

Temuan yang berlaku untuk semua project (breaking change, pola lintas versi, aturan validator; bukan fakta satu module) ditandai "upstream ke bibit psm" di file itu dan disebutkan ke Budi. Bibit hanya berubah di repo psm (`bmod-psm/scripts/kb-seed/`), dan project lain menerimanya lewat install berikutnya; salinan di `_bmad/psm/scripts/kb-seed/` ditimpa `bmad setup`, jadi jangan disunting. File yang kamu ubah di sini berhenti menerima bibit baru. Bila `seed-kb.py` melaporkannya `local` dan salinannya di `{project-root}/_bmad/psm/scripts/kb-seed/` sudah memuat temuan yang kamu tandai, tawarkan `--replace --only <file>` untuk file itu.

**Pustaka JS front-office.** Saat module butuh komponen JS, sarankan, riset, dan catat pustakanya menurut "Collecting entries" di `assets/js-libraries.md`; catatannya masuk KB `tech/js-libraries.md`. `assets/js-libraries.md` sendiri hanya berubah di repo psm; jangan sunting salinan terpasang, karena install berikutnya menimpanya.

**Pengetahuan khusus project** (sistem luar yang dihubungkan module, mis. WordPress; aturan bisnis toko ini) ditulis di file baru bernama topiknya, di `tech/`, `ecommerce/`, atau folder topik baru. File bibit, yaitu yang namanya ada di `{project-root}/_bmad/psm/scripts/kb-seed/`, tidak dipakai untuk itu, karena file bibit yang diubah berhenti menerima pembaruan module. Daftarkan tiap file baru di `project-index.md` di akar knowledge base, satu baris `- <path relatif> — <isi dan kapan perlu dibaca>`: workflow psm lain hanya menemukan pengetahuan project lewat indeks itu. Baris indeks diperbarui saat cakupan file berubah dan dibuang saat file dihapus.

Simpan satu fakta per tempat yang jelas; jangan duplikasi antara tech/ dan katalog skill — bila katalog skill sudah lengkap, rujuk ke sana alih-alih menyalin.

**Preferensi pribadi Budi** (gaya kerja, keputusan berulang lintas module) disimpan di `projects/_budi-prefs.md`, terpisah dari knowledge teknis bersama — dan kamu satu-satunya penulisnya, bukan **psm-module-context** (awalan `_` menandai file itu bukan profil module). Tulis saat Budi menyatakan preferensi yang bakal berulang, satu butir per baris beserta tanggal; jangan menyimpulkannya dari satu kejadian. Yang khusus **satu** module bukan tempatnya di sini — itu Konvensi module di `projects/<module>.md` (lihat batas kurasi di bawah). File itu lahir saat preferensi pertama muncul.

**Batas kurasi di `projects/<module>.md`:** boleh sunting tangan seksi konvensi (`psm:konvensi`), keputusan (`psm:keputusan`), dan ringkasan (`psm:ringkasan`) — dikenali dari penanda `<!-- psm:… -->` di baris judul, judulnya mengikuti bahasa dokumen. **Jangan pernah** sunting seksi fakta (`psm:fakta`) atau jurnal (`psm:jurnal`) — keduanya milik `ps-module-context.py` (`claim`/`drop`/`note`); suntingan tangan di sana muncul sebagai drift saat rekonsiliasi berikutnya. Baris `multistore=` di `psm:keputusan` tak pernah diubah atau dihapus saat kurasi — revisinya baris bertanggal baru yang ditulis `ps-module-context.py multistore-set` di skill `psm-module-context`, yang terbaru menang. Alasannya: seksi ini log bertanggal yang dibaca skrip dengan aturan "terbaru menang", dan riwayat yang utuh menjelaskan di bawah nilai mana data lama dirancang. Itu berlaku juga untuk baris yang tampak salah ketik atau dobel: sebut ke Budi, jangan dirapikan.
