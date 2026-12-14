# phpstan/phpstan-deprecation-rules 2.0.1 (vendored)

Sumber: https://github.com/phpstan/phpstan-deprecation-rules tag `2.0.1`, lisensi MIT (`LICENSE`).
Hanya `src/`, `rules.neon`, `composer.json`, dan `LICENSE` yang disalin, tanpa perubahan.

Kenapa 2.0.1: image flashlight membawa phpstan phar yang berbeda per versi (1.7.8: 2.1.x,
8.1/9.1: 2.3.x). Rilis 2.0.2+ menuntut phpstan yang lebih baru (2.0.7: ^2.3.8, gagal di 1.7.8
karena `RestrictedClassConstantUsageExtension` belum ada). 2.0.1 (^2.0) terbukti jalan di
ketiga image (live autoai 2026-12-14). Dipakai `scripts/ps-deprecated-scan.py`, dimuat lewat
autoloader `-a` sehingga tak butuh composer atau jaringan di container.
