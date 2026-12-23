# prestashop-flashlight (lingkungan uji Docker)

Diseed 2026-06-29. Image: `prestashop/prestashop-flashlight` (Docker Hub).

## Tag
Tag tiap versi target diambil dari config `psm_flashlight_tag_map`; file ini tak menyalinnya supaya tak basi. Tag di-**pin** per patch, bukan `nightly`: reproducible, tak bergerak. Breaking 9.1 (Hummingbird/Bootstrap 5) → [[breaking-changes-9]].

**CATATAN tag scheme (diverifikasi 2026-07-08 via Docker Hub API):** skema tag per-patch + varian. Tag polos `9.1`/`9.1.4`/`9.0` **404** — wajib pakai bentuk `<patch>-nginx`. Terverifikasi HTTP 200: `1.7.8.11`, `8.1.6-nginx`, `8.2.7-nginx`, `9.1.4-nginx`, `nightly`. Selalu cek tag sebelum pull: `curl -s -o /dev/null -w "%{http_code}" https://hub.docker.com/v2/repositories/prestashop/prestashop-flashlight/tags/<tag>` → 200.

## ENV kunci
`INSTALL_MODULES_DIR`, `PS_DOMAIN`, `XDEBUG_ENABLED`, `BLACKFIRE_ENABLED`, `ON_INSTALL_MODULES_FAILURE=continue`, `DEBUG_MODE`.

## Use case
- Install module per tag target & cek instalasi sukses.
- "Validate a module with the PrestaShop coding standard" — jalankan PHPStan lvl5 + coding standard di dalam container. → [[validator-rules]].
- Compose: flashlight + MySQL.

Detail operasional: skill `psm-validate`.

Sumber: flashlight README (Docker Hub). Tag scheme diverifikasi 2026-07-08.

## Verified additions 2026-11-18 `[core]`

- The 2026-07-08 tag-scheme note still holds (plain `9.1` / `9.1.4` are not pullable; use the `-nginx` patch tag).
- Runtime measured inside the images: 1.7.8.11 → PHP 7.4, 8.1.6-nginx → PHP 8.1, 9.1.4-nginx → PHP 8.5.
- Harness defaults of the `psm-validate` skill's `ps-flashlight-run.py`, each overridable in config: db image `mariadb:lts`, orchestrator `auto`, `PS_DOMAIN=localhost:8000`, startup timeout 180s; Lapis 4 publishes the host port (8000) and the other layers do not.
- Verification trap worth repeating: a BO HTTP probe without a valid security token gets an "Invalid token" interstitial at HTTP 200 — a hook looks dead when it is not.
