# Kontrak pemanggil psm-validate (gerbang Verifikasi)

Berlaku untuk tiap skill yang memanggil psm-validate sebagai gerbang mutu (psm-develop,
psm-cross-version, psm-optimize, psm-scaffold). Aturan khas skill — rencana mana, berapa cap,
apa yang dibandingkan — tetap di bagian Verifikasi skill itu; yang di sini sama untuk semuanya.

1. **Panggil, jangan tiru.** Panggil psm-validate atas module hasil. Versi yang divalidasi = `psm_target_versions`
   project, ditetapkan psm-validate sendiri: jangan menyebut daftar versi saat memanggil, kecuali
   untuk mempersempitnya (satu-satunya pemanggil yang boleh melebarkannya: psm-cross-version,
   sesudah konfirmasi Budi)
   (`<skills-dir>/psm-validate/SKILL.md`). Uji Docker di dalamnya berjalan sebagai **job ber-ID**
   yang dipantau lewat log kemajuan; jangan menjalankan uji atau perintah `docker` sendiri di luar
   psm-validate. Bila harus menghentikan, hanya `ps-flashlight-run.py --stop-job <id>` atas job
   yang dimulai run ini — tak pernah pkill/`docker rm` berdasarkan nama
   (`references/run-phases.md` > Job ID). "Panggil" = jalankan alur SKILL.md psm-validate apa
   adanya: plan selalu `--per-version` dan perintahnya dari `next_commands` (gabung lensa,
   Lapis 2/5, E2E, wrap-up) — bukan merakit langkah sendiri dari `--help`. Bankwire 2026-12-15:
   plan kanonik tanpa `next_commands`, kembalian lensa tak digabung sebelum menambal, run
   Lapis 2+5 jalan selagi source diedit → Lapis 3 penuh dan Lapis 5 diulang.
2. **Vonis dibaca apa adanya.** Status lolos per versi adalah vonis JSON psm-validate — jangan
   menilai sendiri. Siap **hanya bila `ready` true di tiap versi `psm_target_versions`** — `ready`, bukan
   `pass`: `pass` sengaja tak diblok oleh lapis yang tak pernah jalan, jadi ia hijau juga di runner
   tanpa Docker yang cuma menguji 2 dari 4 lapis.
3. **`not reached` = tak terbukti.** Versi ber-`reason` `not reached: …` di `versions` vonis
   (langkah E2E headless berhenti sebelum mencapainya) bukan lolos dan bukan temuan per versi —
   jangan pernah ditulis balik ke rencana sebagai salah satunya.
4. **Validate yang gagal = BUKAN lolos.** psm-validate sendiri gagal berjalan atau vonisnya tak
   terbaca (skill absen, crash, non-JSON) → jangan tafsir "tak ada error" sebagai hijau. Tulis
   kondisinya ke rencana dan serahkan (headless: `gagal`).
5. **Rute per kelas kegagalan.** Sebelum menyentuh rencana, klasifikasikan tiap kegagalan baru
   (yang menjatuhkan `pass`/`ready`; `warning` bukan kegagalan — dicatat, dipilah **sekarang** /
   **nanti**, dan ditawarkan paling banyak sekali, `failure-routing.md` > Warning) sebagai `infra`, `spec`, `kode`, atau `desain` dan ikuti jalurnya persis menurut
   `references/failure-routing.md` (dengan `<plan>`/`<by>` skill pemanggil). Hanya `desain` yang
   kembali ke jalur rancang-ulang skill pemanggil dan dihitung `verify_attempts`; jalur cepat
   (`infra`, `spec`, `kode`) jalan tanpa review loop dan tanpa gerbang persetujuan selama perilaku
   dan alur program dalam rencana yang disetujui tak berubah. Berlaku sama di headless.
6. **Cap loop rancang-ulang.** Simpan `verify_attempts: N` di file rencana skill pemanggil agar cap
   bertahan lintas sesi (batasnya disebut skill pemanggil). Batas tercapai: berhenti, tulis
   diagnosis yang bertahan ke rencana, dan serahkan ke Budi (headless: `butuh intervensi`) — jangan
   berputar tanpa henti.
7. **Vonis segar sebelum lolos atau commit.** Vonis berlaku hanya untuk isi yang divonis. Tepat
   sebelum menyatakan lolos ke Budi, menulis status lolos ke rencana, atau menawarkan commit,
   jalankan `next_commands.verdict_fresh` (`ps-verdict-fresh.py <module-path> --reports-dir
   <dir> --config <cfg>`): exit 0 = vonis terbaru masih atas isi sekarang; exit 1 = basi (source
   atau spec E2E berubah sesudahnya — `stale_scopes`, `changed_since_verdict`) → validasi ulang
   lewat alur biasa (plan → lapis basi → wrap-up), baru nyatakan lolos. Paymentconfirmation
   2026-12-15: marker controller admin dan enam spec E2E ditambah sesudah vonis `ready: true`,
   lalu di-commit dengan vonis itu.
8. **Vonis snapshot = daftar kegagalan, bukan status.** Vonis ber-`skipped_by_design` ditulis
   `scripts/ps-validate-docker.py` atas snapshot beku module (psm-develop
   `references/background-verify.md`): lapis Docker saja, tanpa Lapis 3, atas isi commit snapshot
   itu. Kegagalannya diklasifikasikan lewat butir 5 seperti vonis biasa; selebihnya ia tak
   membuktikan apa pun tentang folder kerja — `pass`-nya bukan lolos, `ready`-nya selalu false,
   buktinya tak dipakai ulang, dan ia tak pernah ditulis ke rencana atau konteks module sebagai
   status. Status module tetap hanya dari vonis penuh atas isi sekarang (butir 2 dan 7).
9. **Satu pertanyaan penutup untuk commit dan merge** (keputusan Budi 2026-12-29). Sesudah lolos dan
   vonisnya segar (butir 7), tanyakan sekali, dengan pilihan: **commit lalu merge ke `<garis utama>`**,
   **commit saja**, atau **belum**. Satu jawaban berlaku untuk keduanya; jangan bertanya lagi di
   antaranya. Pilihan merge ditawarkan hanya bila semua ini benar, selain itu tawarkan commit saja dan
   sebut sebabnya dalam satu kalimat:
   - `ready` true di tiap versi target, dan sesi ini bukan sesi paralel (`own` null di
     `ps-parallel.py check`; branch paralel digabung menurut psm-develop `references/parallel.md`);
   - branch sekarang bukan garis utama. Garis utama = `git symbolic-ref --short
     refs/remotes/origin/HEAD` tanpa `origin/`; tak ada remote → `main`, lalu `master`; tetap tak jelas
     → jangan menebak, tawarkan commit saja;
   - garis utama tak punya commit yang belum ada di branch ini (`git merge-base --is-ancestor
     <garis utama> HEAD`). Kalau punya, hasil gabungannya isi baru yang belum divonis.

   Commit dulu (pesan menyebut apa yang ditambah; warning **nanti** tak menahannya), lalu
   `git fetch . HEAD:<garis utama>`: memajukan garis utama tanpa berpindah branch, dan git sendiri
   menolaknya bila bukan fast-forward atau garis utama sedang dibuka di worktree lain — sampaikan
   penolakan itu apa adanya, jangan memaksanya. Isinya sama persis dengan yang divonis, jadi tak
   perlu validate ulang. Push tak pernah ikut: hanya atas permintaan Budi. Jawaban itu berlaku untuk
   run ini saja. Headless: jangan commit dan jangan merge.
