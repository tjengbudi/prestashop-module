# prestashop-flashlight (lingkungan uji Docker)

Diseed 2026-06-29. Image: `prestashop/prestashop-flashlight` (Docker Hub).

## Tag
Tag tiap versi target diambil dari config `psm_flashlight_tag_map`; file ini tak menyalinnya supaya tak basi. Tag di-**pin** per patch, bukan `nightly`: reproducible, tak bergerak. Breaking 9.1 (Hummingbird/Bootstrap 5) → [[breaking-changes-9]].

**Tag scheme (verified 2026-07-08 and again 2026-12-23 through the Docker Hub API):** tags are per patch plus a variant. Plain `9.1` / `9.1.4` / `9.0` return **404**. Plain patch tags exist only for old builds (`1.7.8.11`, `8.1.6`, last pushed 2024); current builds use `<patch>-nginx`, including `1.7.8.11-nginx`. Verified HTTP 200: `1.7.8.11`, `1.7.8.11-nginx`, `8.1.6-nginx`, `8.2.7-nginx`, `9.1.4-nginx`, `9.1.5-nginx`, `nightly`, `latest`. Always check a tag before pulling: `curl -s -o /dev/null -w "%{http_code}" https://hub.docker.com/v2/repositories/prestashop/prestashop-flashlight/tags/<tag>` → 200.

## ENV kunci
`INSTALL_MODULES_DIR`, `PS_DOMAIN`, `XDEBUG_ENABLED`, `BLACKFIRE_ENABLED`, `ON_INSTALL_MODULES_FAILURE=continue`, `DEBUG_MODE`.

## Use case
- Install module per tag target & cek instalasi sukses.
- "Validate a module with the PrestaShop coding standard" — jalankan PHPStan lvl5 + coding standard di dalam container. → [[validator-rules]].
- Compose: flashlight + MySQL.

Detail operasional: skill `psm-validate`.

Sumber: flashlight README and `prestashop-versions.json` (PHP matrix), Docker Hub tag API. Tag scheme diverifikasi 2026-07-08; re-checked 2026-12-23.

## Verified additions 2026-11-18 `[core]`

- The 2026-07-08 tag-scheme note still holds (plain `9.1` / `9.1.4` are not pullable; use the `-nginx` patch tag).
- Runtime measured inside the images: 1.7.8.11 → PHP 7.4, 8.1.6-nginx → PHP 8.1, 9.1.4-nginx → PHP 8.5. PrestaShop 1.7.8 itself supports PHP 7.1.3–7.4, so a green run on the 7.4 image does not prove that shared module code parses on PHP 7.1.
- Harness defaults of the `psm-validate` skill's `ps-flashlight-run.py`, each overridable in config: db image `mariadb:lts`, orchestrator `auto`, `PS_DOMAIN=localhost:8000`, startup timeout 180s; Lapis 4 publishes the host port (8000) and the other layers do not.
- Every test container the harness boots is resource-limited, on both the compose and the `docker run` path: flashlight 2g memory / 2 CPUs, database 1g / 1 CPU, E2E browser 4g / 2 CPUs, swap pinned to the memory value (config keys `psm_flashlight_ps_memory`, `psm_flashlight_ps_cpus`, `psm_flashlight_db_memory`, `psm_flashlight_db_cpus`, `psm_e2e_browser_memory`; empty or 0 = no limit). A process that outgrows the limit is OOM-killed (exit 137) while the container keeps running; the run then ends with `END teardown oom(...)` and its result may be incomplete.
- Front-office theme of the test shops (measured 2026-12-24): the `1.7.8.11` and `8.1.6-nginx` images ship Classic only; the `9.1.4-nginx` image ships Classic and Hummingbird and its shop runs **Hummingbird**. A front-office selector or template fact proven on Classic is not proven for the 9.1 image until it is checked against `themes/hummingbird/templates/`; an E2E run on 9.1 drives Hummingbird markup.
- Verification trap worth repeating: a BO HTTP probe without a valid security token gets an "Invalid token" interstitial at HTTP 200 — a hook looks dead when it is not.

## Corrections and additions 2026-12-23 `[core]`

- `modules/.htaccess` is an Apache file and nginx does not read it. From 9 that file denies direct access to `.php`, `.json`, `.txt`, `.log`, `.lock`, `.yml` files under `modules/` (→ [[breaking-changes-9]]); whether the `-nginx` images carry equivalent deny rules was not verified, so a run on them is no proof either way for a standalone `modules/<name>/*.php` entry point. Use a `ModuleFrontController` instead. → [[cron-cli-integrations]]
