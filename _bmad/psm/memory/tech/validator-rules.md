# Aturan Validator PrestaShop

Ringkasan. Ruleset lengkap (regex per rule) ada di `assets/ps-rules.json` milik skill `psm-validate` — rujuk ke sana untuk deteksi, file ini untuk gambaran. Diseed 2026-06-29.

`affects` tiap rule menerima **major** (`1.7`/`8`/`9`) maupun **minor** (`9.1`, `8.2`) sejak 2026-07-30, jadi aturan khas-minor tak memblok minor tetangganya. Konsekuensi untuk pemanggil: sebut minor di `--versions` (`9.1`, bukan `9`) — target telanjang melewati aturan khas-minor dan Lapis 1 jadi tak konklusif (`minor_rules_skipped`).

## Wajib struktur
- `ps_versions_compliancy` ada di main file (error bila tidak). → [[composer-structure]].
- `index.php` tiap folder (warning).
- `Readme.md` ada, nama module huruf kecil, UTF-8 tanpa BOM.

## Dependency terlarang PS9 (error) — kind: dependency
guzzle, swiftmailer, league/tactician-bundle, sensio/framework-extra-bundle, anotasi PrestaShopBundle\Security (warning). → [[breaking-changes-9]].

## Kelas/method dihapus (error PS8/9)
`Attribute`, `HookDispatcher`, `Tools::jsonEncode/jsonDecode`, `Tools::addonsRequest`, `Validate::isPasswd`, `PrestaShopAutoload` (PS9), `FrameworkBundleAdminController` (warning PS9). → [[breaking-changes-8]], [[breaking-changes-9]].

## Hook dihapus (error PS9)
Legacy admin login hooks; legacy product hooks `actionAdminProductsController*` (the generic `actionAdmin<Action>Before/After` hooks still fire at 9.1 for every remaining legacy controller — they are dead only for the product page). 9.1-specific (warning): `displaySearch` (not deprecated in core; never rendered by Hummingbird; flagged by the Validator for 9.1+) and `$HOOK_DISPLAYORDERDETAIL` (printed by Classic only; Hummingbird calls `{hook h='displayOrderDetail'}` without `order`). → [[hooks]], [[breaking-changes-9]].

## Konstanta dihapus
`_PS_SMARTY_DIR_`/`_PS_TCPDF_PATH_`/`_PS_SWIFT_DIR_` (PS8; `_PS_TCPDF_DIR_` never existed on any version), `PS_LEGACY_IMAGES`/`PS_HIGHT_DPI` (PS9).

## Fungsi terlarang (error semua versi)
`eval`, `passthru`, `shell_exec`, `system`, `proc_open`, `popen`.

## Smarty
Variabel tak di-escape → error sejak v5.14.1. Pakai `{$var|escape:'html':'UTF-8'}` atau `{$var nofilter}`.
Nama theme di-hardcode (`/themes/classic/…`, `/themes/hummingbird/…`) → **error khas 9.1**: theme default instalasi baru 9.1 bukan lagi Classic, jadi path tetap itu putus. Resolve lewat `Context::getContext()->shop->theme_name` / `_THEME_DIR_`. → [[cross-version-patterns]].

## Cek lokal vs web
- Web Validator butuh login akun seller (PrestaShop Account) → tak bisa otomatis tanpa kredensial.
- Alternatif lokal di flashlight: **PHPStan level 5** (jalan terhadap 1.7.8.7, 8.0.0, 9) + **PrestaShop coding standard** (php-dev-tools). → [[flashlight]].

## Status changelog (audited 2026-07-08, updated 2026-12-23)
Latest **v5.14.13 (2026-12-22)**. Releases 5.14.2–5.14.13 are fixes and platform changes with no new compatibility rule; the ones that change a verdict: v5.14.8 (a main class behind an intermediate parent class is recognised, `vendor/` and non-PHP files are skipped when looking for it), v5.14.10 (invalid min/max compliancy values are rejected; the Validator runs on PHP 8.4 while PHPStan and the deprecated-functions check still apply PHP 8.2 rules), v5.14.12 (the false "Mandatory use of PaymentOption not found" error is fixed). The last rule-adding releases remain v5.14.0 / v5.14.1 (hard-coded theme name, `displaySearch`, `displayOrderDetail`, unescaped Smarty → error), all recorded above and in [[breaking-changes-9]]. Earlier milestones not listed above: v5.13.0 old-jQuery detection, v5.12.0 deleted Smarty variables in templates for 9, v5.5.0 wrong service in a controller / Symfony context refactoring, v5.2.0 HTML in PHP, `serialize`, `.htaccess`, `PS_VERSION` condition, English comments. → [[distribution-quality]]

Sumber: validator.prestashop.com/changelog (v5.x up to v5.14.13, read 2026-12-23), ps-rules.json. Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees.

## Verified additions 2026-11-18 `[core]`

Ruleset changes, every claim verified against core in the pinned flashlight images (1.7.8.11 / 8.1.6-nginx / 9.1.4-nginx) — not against devdocs. On 2026-11-18 `ps-rules.json` went **28 → 36 rules (29 error / 7 warning)** and all seven `psm-validate` suites passed. On 2026-12-23 it was audited rule by rule against the three source trees and went to **62 rules (54 error / 8 warning)**: wrong boundaries, messages and fixes corrected (a fix must never break another target version), one false positive removed (`hook-admin-product-legacy` now matches only `actionAdminProductsController*`; the generic `actionAdmin<Action>Before/After` hooks still fire at 9.1), and rules added for the 9-removed `Tools`/`Order`/`Cart`/`Currency`/`Controller`/`Module` methods and constants, the 8-removed `Configuration::getInt`, `Media::getJqueryPath`, `ImageType::getFormatedName` and friends, and `Theme::getDefaultTheme()` used where it does not exist (1.7.8 / 8.1). Count the rules in the file rather than trusting a figure here. Guard handling: see the 2026-12-24 section below.
- **Corrections:** `cls-attribute` narrowed + `negate_pattern` (`#[\Attribute]`, `new \Attribute`, `->getAttributes()` are PHP 8 attributes, and the false positive was really `new \Attribute` / `\Attribute::class` — `#[\Attribute]` itself never matched the old pattern); `cls-hookdispatcher` narrowed to `PrestaShopBundle\Service\Hook\HookDispatcher` (the `Core\Hook\` class and interface still exist at 9.1.4); `mth-hook-alias` raised `warning → error`; `mth-validate-ispasswd` no longer recommends the 9-removed `isPlaintextPassword`.
- **New rules:** `cls-hookdispatcher-aware-trait`, `mth-validate-isplaintextpassword`, `mth-validate-isanything`, `mth-validate-ispasswdadmin`, `mth-translate-getadmintranslation`, `fn-ajaxdie`, `dep-archive-tar` (all present 1.7.8 & 8.1, absent 9.1.4, archive_tar by vendor), plus `dep-symfony-components` for `symfony/{inflector,notifier,rate-limiter,semaphore,uid,workflow}`. Corrected 2026-12-23: only `notifier`, `rate-limiter`, `semaphore`, `uid` are unavailable on every target; `Symfony\Component\Inflector\` and `Symfony\Component\Workflow\` ship inside the `symfony/symfony` monolith on 1.7.8 (3.4) and 8.1 (4.4) and are gone in 9 — a 9-only break. → [[breaking-changes-9]]
- **Deliberately not a rule:** `soundasleep/html2text` — the 9.0 upgrade notes list it as removed but `vendor/soundasleep/html2text` is present at 9.1.4; a rule would have been a false positive.
- **Coverage of the documented 9 removal list is now 11 of 12 packages.** Line 16's bare `HookDispatcher` and line 19's hook list are otherwise still accurate; the 9.1 minor-key notes at line 5 are unchanged.
- Regression evidence: a fixture scan shows the narrowed rules firing only on legacy shapes and the `[9]`-only rules silent at target `8.1`; scanning a real module gives 0 errors on 1.7.8 / 8.1 / 9.1.

## Guarded occurrences and `mth-admincontroller-l` (2026-12-24)

- **A guarded call is a warning, not an error.** Until 2026-12-24 the scan matched line by line, so the version-safe pattern this knowledge base recommends (`if (method_exists($c, 'addJquery')) { $c->addJquery(); }`) was still an error for a 9 target and blocked the verdict. The scan now reads the PHP block structure: an occurrence that a guard proves is not executed on the scanned version is reported as a separate finding with the same rule id, `severity: warning`, `guarded: true`, `rule_severity` (the rule's own severity) and, per occurrence, `guard: {line, snippet}`. It is never dropped — read the guard once, the scan does not execute it.
- **Guards recognised:** `version_compare(_PS_VERSION_, 'x', '<op>')` in either argument order, also the two-argument form compared with `-1/0/1`; `method_exists`, `is_callable`, `class_exists`, `interface_exists`, `trait_exists`, `function_exists`, `property_exists`, `defined` naming the flagged symbol. Positions: the body of `if` / `elseif`, the `else` branch of the opposite test, a braceless `if (G) call();`, `G && call()`, and both branches of `G ? a : b`. A version guard counts only when it is false for the whole range of the target (`9.1` = 9.1.0 … 9.1.x), so `'9.1.3', '<'` does not protect a `9.1` target.
- **Still an error (not proven):** a guard followed by an early `return`, `!( … )` groups, a condition with `||` (or `&&` in an `else` branch), a guard compared with `=== false`, a guard for a different symbol, a guard held in a variable or another function, and anything in `.tpl` / `.js`.
- **Symbol guards do not apply** to `kind: smarty` rules and to rules carrying `"symbol_guard": false` — rules whose symbol exists on every version and is still a problem (`db-getrow-with-limit`: `method_exists('Db', 'getRow')` proves nothing). Version guards apply to every pattern rule.
- **Hook rules:** the `hookXxx()` method of a removed hook is a guarded warning when the module has at least one registration of that hook name and all of them are guarded.
- **New rule `mth-admincontroller-l`** (error, `9`): `$this->l()` inside a class that extends `AdminController` / `ModuleAdminController` and does not define its own `l()`. `[core]`: `AdminController::l()` exists in 1.7.8.11 and 8.1.6 and not in 9.1.4; `ModuleAdminController::l()` exists only in 8.1.6. Fix: `$this->module->l('Text', 'AdminNameController')`, an own `l()` wrapper in the controller, or `$this->trans()`. The rule uses the two new optional rule fields `file_must_match` / `file_must_not_match` (a regex on the comment-free file text that decides whether the rule judges the file at all). → [[translations]], [[back-office]]
- `ps-rules.json` now holds **63 rules (55 error / 8 warning)**.

