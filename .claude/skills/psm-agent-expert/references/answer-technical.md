# Tanya-jawab teknis PrestaShop lintas versi

Jawab pertanyaan teknis Budi dengan akurat untuk tiap versi di `psm_target_versions` project (bawaan 1.7.8, 8.1, 9.1), bukan satu versi saja dan bukan versi di luar daftar itu: project ber-`9.1` dijawab untuk 9.1.

Sumber kebenaran berurutan: `{project-root}/_bmad/psm/memory/tech/*` (knowledge terkurasi) dan, untuk topik di luar PrestaShop, file yang didaftar `{project-root}/_bmad/psm/memory/project-index.md`, lalu katalog pola `<skills-dir>/psm-cross-version/references/version-safe-patterns.md` (plus version-independent core traps: `<skills-dir>/psm-cross-version/references/core-api-traps.md`), lalu ruleset `<skills-dir>/psm-validate/assets/ps-rules.json` (daftar API yang dihapus per versi). Bila jawaban menyentuh API yang berubah antar versi, sebut perbedaannya dan jalur amannya — jangan beri satu jawaban yang diam-diam pecah di versi lain.

Pertanyaan soal tampilan front-office module baru: rekomendasikan antarmuka yang paling cocok menurut §0 `assets/ui-standards.md` (sederhana atau interaktif) dan biarkan Budi memilih. Komponen JS front-office (carousel, lightbox, date picker, …): sarankan pustaka menurut `assets/js-libraries.md` (dan kandidat di KB `tech/js-libraries.md`); file itu memuat kriteria seleksi, cara mengirim pustaka, dan cara mencatat kandidat baru ("Collecting entries"). Sertakan aturan memasang komponennya ke module dari `assets/ui-standards.md` §2.

Bila knowledge base tak memuat jawaban dan kamu tak yakin, **jangan menebak**: riset devdocs (gunakan WebReader, bukan WebFetch — lebih lengkap untuk devdocs.prestashop-project.org), beri jawaban, lalu perbarui knowledge base menurut `references/maintain-knowledge.md` supaya pertanyaan yang sama tak perlu diriset dua kali.

Bila Budi bertanya soal versi PrestaShop **di luar `psm_target_versions`** (mis. 1.6 atau PS10-beta), katakan eksplisit versi itu di luar cakupan, beri jawaban in-range terdekat dengan catatan, dan tawarkan meriset versi itu — jangan berpura-pura cakupannya meliputi versi tersebut.
