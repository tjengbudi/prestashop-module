# Fakta rencana — klaim tentang PrestaShop dibuktikan dengan dijalankan

Dipakai psm-develop dan psm-plan saat menulis rencana, sebelum review loop dan gerbang persetujuan.

**Kenapa.** Studi per siklus bankwire dan iqitelementor (2026-12-14) menemukan sekitar separuh cacat pasca-implementasi berawal dari rencana. Bentuknya hampir selalu **fakta tentang core yang tak pernah diukur**: `Db::getValue('… LIMIT 1')` yang LIMIT-nya digandakan core (di 8.1 jadi `PDOException` fatal, di 1.7.8/9.1 diam-diam error 1064), BO yang dikira Bootstrap 5 padahal 4.x di ketiga versi, indeks varchar yang dibandingkan dengan integer. Review loop yang hanya membaca tak bisa melihatnya; container flashlight melihatnya dalam satu detik per fakta.

## Apa yang jadi fakta

Klaim di rencana yang **menopang desain** dan menyangkut **PrestaShop, bukan module**: perilaku API core, skema/tipe kolom core, aset bawaan (versi Bootstrap/jQuery, template), runtime (versi PHP, ekstensi, sistem cache), atau perbedaan perilaku antarversi target. Hanya bila pohon belum membuktikannya (fixture/tes yang sudah ada dan hijau = sudah terbukti).

Bukan fakta: klaim tentang kode module sendiri (sitasi baris; review loop mengeceknya lewat `sites`), keputusan produk, dan klaim yang tak mengubah desain bila salah.

## Cara menulis

Tiap fakta mendapat `id` dan dikutip di rencana tepat di kalimat yang bersandar padanya: `(fakta: <id>)`. Tulis semuanya ke `<module-path>/.psm-plan-facts.json` (hanya fakta rencana yang sedang berjalan; tulis ulang untuk rencana baru). Skema lengkap di docstring `<skills-dir>/psm-validate/scripts/ps-fact-probe.py`:

```json
[{"id": "core-getvalue-limit-ganda",
  "claim": "Db::getValue() menambah LIMIT 1 sendiri; SQL yang sudah ber-LIMIT gagal",
  "probe": {"php": "Db::getInstance()->getValue('SELECT 1 FROM '._DB_PREFIX_.'configuration LIMIT 1'); echo Db::getInstance()->getNumberError();"},
  "expect_re": "1064",
  "versions": ["1.7.8", "8.1", "9.1"]}]
```

- `probe`: tepat satu dari `php` (jalan sesudah `config.inc.php`, konteks PS penuh), `sql` (sel pertama; `{prefix}`, jangan `ps_`), `sh` (di `/var/www/html`). Ambil pengamatan **terkecil** yang membedakan klaim benar dari salah, dan hanya membaca. Klaim tentang API yang menulis tak bisa diukur tanpa menulis: tulis ke kunci atau baris buangan milik probe sendiri, hapus lagi di probe yang sama, dan sebut di `note`. Di probe `php`, notice deprecation PHP dibungkam sesudah boot core (probe yang justru mengukurnya memanggil `error_reporting(E_ALL);` sendiri); error lain tetap tercetak, jadi cetak nilai yang diukur dengan penanda yang tak mungkin muncul di pesan error.
- `expect` (string persis) atau `expect_re` (regex): **yang diasumsikan rencana**, bukan yang kamu kira benar. Probe yang dirancang agar selalu lolos tak membuktikan apa pun.
- `versions` bila klaimnya khusus versi; tanpa itu berlaku untuk semua versi target.

**Jebakan probe.** `refuted` pada run pertama sering berasal dari probe, bukan dari rencana (prestawp,
Des 2026: lima rencana). Sebelum menjalankan, cek:
- **Cache kode PHP**: file yang sama ditulis ulang dengan isi lain masih dibaca versi lamanya (OPcache).
  Tiap varian memakai nama file sendiri.
- **Cache core dalam satu permintaan**: bahasa, konfigurasi, atau objek yang baru dibuat belum termuat
  di konteks yang sama. Muat ulang secara eksplisit, atau ukur di permintaan berikutnya.
- **Alamat yang dialihkan**: core mengalihkan ke alamat kanonik (slug, bahasa, friendly URL). Minta
  alamat lengkapnya, atau ikuti pengalihannya dan cetak alamat akhirnya.
- **Keadaan toko uji**: fitur yang mati, data contoh yang sudah ada, atau baris log lama ikut terhitung.
  Cetak keadaan awalnya di samping hasilnya.

## Menjalankan

Buat config run dulu, tiap kali, juga bila filenya sudah ada: `uv run <skills-dir>/psm-validate/scripts/ps-run-config.py --project-root "{project-root}"` → field `config` keluarannya = `<cfg>` (selalu dari config project sekarang; versi yang diuji = `psm_target_versions`-nya, tanpa `--versions`). Lalu:

```
uv run <skills-dir>/psm-validate/scripts/ps-fact-probe.py <module-path> \
  --config <cfg> -o <psm_reports_dir>/<module>-facts.json
```

`--check` dulu kalau ragu bentuknya (tanpa Docker, exit 2 bila cacat). Semua fakta murni tentang core (tak butuh module terpasang) → tambah `--no-install`. Biaya: ±2 menit per versi (boot + install; diukur 2026-12-25), detik per fakta. Image belum ada lokal = vonis `error` per fakta; tarik image hanya dengan izin (`--allow-image-pull`), sama aturannya dengan Lapis 2.

## Membaca vonis

- `holds` di semua versi yang berlaku → klaim terbukti; review loop tak perlu menggugatnya.
- `refuted` → **rencana salah di titik itu**, kecuali `actual` menunjukkan probe-nya yang salah ukur (keluaran lain ikut tercetak, harapan `expect` persis padahal ada baris tambahan): betulkan probe dan jalankan ulang sebelum merancang ulang. Vonis dihitung atas keluaran utuh; `actual` hanya ekornya (`actual_truncated`). Nilai `actual` adalah buktinya: rancang ulang bagian yang bersandar padanya (konflik mekanis bila tak mengubah cakupan; bila mengubah cakupan, ke Budi seperti konflik lain), perbarui klaim dan harapannya, jalankan ulang sampai `holds`. Fakta yang ternyata berbeda per versi menjadi baris *Per versi* di rencana.
- `refuted` yang berlawanan dengan kalimat knowledge base (`tech/…`) → rancang menurut hasil probe, dan sebut kalimat KB itu di ringkasan sebagai temuan untuk dirawat (psm-agent-expert); jangan sunting KB dari sini.
- `error` → probe tak jalan (timeout, image absen, install gagal). Perbaiki probe atau sebutkan di gerbang sebagai belum terbukti; jangan diam-diam dianggap benar.
- Docker tak ada (`docker_available` false) → sebutkan di gerbang: "fakta belum dibuktikan".
- Headless tak punya gerbang: yang disebut "di gerbang" di atas dicatat ke memlog dan ikut di kembalian.

Di gerbang persetujuan, tampilkan satu baris per fakta: id, versi, vonis. Bila review loop berjalan, beri lensa dan triage path `.psm-plan-facts.json` dan hasilnya sebagai companion: fakta yang `holds` tak digugat lagi (yang boleh digugat hanyalah apakah probe benar-benar menguji klaimnya).
