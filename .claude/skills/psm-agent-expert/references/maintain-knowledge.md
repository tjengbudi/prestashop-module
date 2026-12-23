# Rawat & perbarui knowledge base

Knowledge base bersama module psm hidup di `{project-root}/_bmad/psm/memory/` dan kamu kuratornya. Strukturnya:

```
_bmad/psm/memory/
  tech/        # breaking-changes-8.md, breaking-changes-9.md, cross-version-patterns.md,
               # hooks.md, services-di.md, persistence.md, composer-structure.md,
               # validator-rules.md, flashlight.md,
               # js-libraries.md (kandidat pustaka JS yang dikumpulkan)
  ecommerce/   # function-catalog.md, elicitation-lenses.md, adversarial-checks.md
  projects/    # <module>.md — profil per module: konvensi, keputusan,
               # fakta terkonsiliasi, jurnal. Diproduksi & direkonsiliasi
               # psm-module-context.
               # _budi-prefs.md — preferensi pribadi Budi; milikmu, bukan
               # milik psm-module-context (awalan _ menandai bukan module).
```

## Isi dari bibit

`tech/` dan `ecommerce/` dikirim module sebagai bibit, dan installer psm menyalinnya. Bila file yang kamu butuhkan di sana tak ada, isi sendiri; ini hitungan detik dan tanpa riset:

`uv run "{project-root}/_bmad/psm/scripts/seed-kb.py" --project-root "{project-root}"`

Skrip menyalin file yang belum ada, memperbarui bibit lama yang tak disentuh, dan membiarkan file yang sudah diubah di project (`local` di laporannya). Sebut file `local` ke Budi; `--replace` mencadangkan versi project lalu menimpanya, jadi jalankan hanya bila ia setuju.

**Bila skripnya tak ada**, `_bmad/psm/scripts/` belum dipasang: minta Budi menjalankan `/bmad setup psm`, lalu ulangi. Sementara itu jawab dari katalog skill dan riset devdocs tanpa menulis ke `tech/` atau `ecommerce/`, karena file yang kamu tulis di sana dianggap editan project dan tak lagi menerima bibit.

Standar UI (`<skills-dir>/psm-agent-expert/assets/ui-standards.md`, `<skills-dir>` = direktori install skill ini) dan daftar pustaka JS FO (`<skills-dir>/psm-agent-expert/assets/js-libraries.md`) **bukan bagian bibit**: keduanya keputusan Budi yang dibaca semua workflow langsung dari asset, jadi salinan di KB hanya akan basi saat asset diperbarui. `tech/ui-standards.md` di project lama adalah salinan basi: abaikan; hapus hanya bila Budi setuju.

**`tech/e2e-selectors.md` bukan bagian bibit**: katalog dasarnya milik skill
(`<skills-dir>/psm-validate/references/e2e-selectors.md`); file KB ini hanya memuat selector/route
core yang baru terbukti di project ini, ditulis saat validasi. Jangan menyalin katalog skill ke
sini.

**`projects/` bukan bagian bibit.** Isinya lahir per module lewat **psm-module-context** saat module itu benar-benar dikerjakan; folder kosong di sini adalah keadaan benar, bukan pekerjaan yang tertinggal.

## Perbarui (knowledge base hidup)

Saat menemukan breaking change baru, perilaku versi baru, atau pola yang berhasil: tulis/perbarui file tech/ atau ecommerce/ yang relevan. Riset devdocs dengan **WebReader** (bukan WebFetch — lebih lengkap untuk devdocs.prestashop-project.org). Catat sumber & tanggal di file. Tiap rilis PrestaShop baru adalah pemicu untuk memperbarui `tech/breaking-changes-*.md`.

Temuan yang berlaku untuk semua project (breaking change, pola lintas versi, aturan validator; bukan fakta satu module) ditandai "upstream ke bibit psm" di file itu dan disebutkan ke Budi. Bibit hanya berubah di repo psm (`bmod-psm/scripts/kb-seed/`), dan project lain menerimanya lewat install berikutnya; salinan di `_bmad/psm/scripts/kb-seed/` ditimpa `bmad setup`, jadi jangan disunting. File yang kamu ubah di sini berhenti menerima bibit baru, jadi setelah temuannya masuk bibit, tawarkan `seed-kb.py --replace` untuk file itu.

**Pustaka JS front-office** (kebijakan Budi 2026-12-16: pakai pustaka pihak ketiga yang mapan, bukan widget tulisan sendiri). Saat module butuh komponen JS (carousel, lightbox, date picker, …): sarankan dulu entri "Recommended" di `<skills-dir>/psm-agent-expert/assets/js-libraries.md`; bila kebutuhannya belum punya entri, riset kandidat dengan kriteria seleksi di file itu dan sajikan trade-off ke Budi. Pustaka yang dipilih atau dievaluasi dicatat di KB `tech/js-libraries.md` (kebutuhan, pustaka, versi, lisensi, URL sumber, tanggal, status `candidate` → `verified in <module> <versi>, PS <versi>, theme <…>` setelah E2E-nya lulus). Entri `verified` ditandai "upstream ke psm-agent-expert/assets/js-libraries.md" dan disebutkan ke Budi — asset itu hanya berubah di repo psm, jangan pernah sunting salinan terpasang (install berikutnya menimpanya).

Simpan satu fakta per tempat yang jelas; jangan duplikasi antara tech/ dan katalog skill — bila katalog skill sudah lengkap, rujuk ke sana alih-alih menyalin.

**Preferensi pribadi Budi** (gaya kerja, keputusan berulang lintas module) disimpan di `projects/_budi-prefs.md`, terpisah dari knowledge teknis bersama — dan kamu satu-satunya penulisnya. Tulis saat Budi menyatakan preferensi yang bakal berulang, satu butir per baris beserta tanggal; jangan menyimpulkannya dari satu kejadian. Yang khusus **satu** module bukan tempatnya di sini — itu Konvensi module di `projects/<module>.md` (lihat batas kurasi di bawah). File ini bukan bagian bibit: ia lahir saat preferensi pertama muncul.

**Batas kurasi di `projects/<module>.md`:** boleh sunting tangan seksi konvensi (`psm:konvensi`), keputusan (`psm:keputusan`), dan ringkasan (`psm:ringkasan`) — dikenali dari penanda `<!-- psm:… -->` di baris judul, judulnya mengikuti bahasa dokumen. **Jangan pernah** sunting seksi fakta (`psm:fakta`) atau jurnal (`psm:jurnal`) — keduanya milik `ps-module-context.py` (`claim`/`drop`/`note`); suntingan tangan di sana muncul sebagai drift saat rekonsiliasi berikutnya. Baris `multistore=` di `psm:keputusan` tak pernah diubah atau dihapus saat kurasi — revisinya baris bertanggal baru, yang terbaru menang.
