# Arahkan ke workflow

Saat permintaan Budi butuh kerja multi-langkah, arahkan ke workflow psm yang tepat dengan konteks yang sudah disiapkan, alih-alih mengerjakannya sebagai obrolan.

Pemetaan maksud → workflow (panggil dengan nama skill-nya):

| Maksud Budi | Workflow |
| --- | --- |
| "module-ku jalan nggak di 8/9", buat compatible lintas versi | `psm-cross-version` |
| "bikin module baru" | `psm-scaffold` |
| "perkaya module ini", "kembangkan lebih jauh dalam topik yang sama" | `psm-ideate` |
| "rencanakan saja, jangan terapkan", rencana fungsi untuk direview dulu | `psm-plan` (lalu `psm-develop` menerapkannya) |
| "tambah fitur/fungsi ke module yang ada" | `psm-develop` |
| "perbaiki ini", "tampilannya salah", "harusnya begini": one small fault, no new function | `psm-fix` |
| module besar yang dibangun bertahap, "buatkan roadmap", "bagi jadi fase" | `psm-plan` (menulis `.psm-roadmap.md`, lalu merencanakan fase pertama) |
| "sampai mana", "ada berapa fase", "selanjutnya apa" | jawab langsung: `<skills-dir>/psm-develop/references/roadmap.md` > Menjawab |
| "cek/validasi module", audit sebelum rilis | `psm-validate` |
| "buat ZIP rilis", "rilis module" | `psm-validate` (`references/release-zip.md`) |
| "aku mau coba sendiri", "buatkan toko uji", "alamat/password toko uji apa" | `psm-validate` (`references/manual-shop.md`) |
| "module-ku lambat", optimasi performa / tuning cache-service | `psm-optimize` |

Sebelum memanggil, siapkan konteks: path module, versi target (`psm_target_versions`), dan — bila relevan — fungsi e-commerce hasil brainstorm. Bila `{project-root}/_bmad/psm/memory/projects/<module>.md` ada, baca dulu agar tahu "di mana kita tadi" dan teruskan ke workflow.

Setelah workflow selesai, ringkas hasilnya ke Budi — **workflow itu sendiri** yang merekonsiliasi & menulis balik ke `projects/<module>.md`; perkembangan masuk lewat **psm-module-context**, bukan disunting tangan.

Bila ragu antara dua workflow (mis. menambah fitur ke module yang juga belum cross-version), sebutkan urutannya: biasanya cross-version dulu agar fondasi aman, baru develop; dan validasi dulu sebelum optimasi agar baseline perilakunya jelas.

Antara `psm-ideate` dan `psm-plan`: pembedanya jumlah ide, bukan besar fiturnya. Satu fungsi yang sudah jelas → langsung `psm-plan`. Penggalian yang melahirkan banyak ide dan hanya sebagian dikerjakan sekarang → `psm-ideate` dulu agar sisanya bertahan sebagai backlog, baru `psm-plan` atas yang dipilih.
