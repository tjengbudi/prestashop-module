# Pola Cross-Version (1.7.x / 8.x / 9.x)

Sumber lengkap: katalog `references/version-safe-patterns.md` milik skill `psm-cross-version`.
File ini = ringkasan + pointer. Untuk *perbaikan* detail, rujuk katalog itu.

Prinsip inti: **deteksi versi saat runtime via `_PS_VERSION_` + `version_compare`, pilih jalur aman.** Jangan pakai API yang hilang di versi target tanpa cabang. Aturan pelanggaran konkret ada di [[validator-rules]].

## Fondasi
```php
if (version_compare(_PS_VERSION_, '8.0.0', '>=')) { /* PS8/9 modern */ }
else { /* 1.7.x legacy */ }
```
Bungkus jadi helper privat (`isPs8Plus()`), jangan sebar cek versi.

## Pilihan default paling portable
- **Persistence:** ObjectModel (aman semua versi). Doctrine hanya bila butuh ORM & target ≥1.7.6. Tabel SELALU via SQL di `install()`, jangan doctrine schema tool. Detail → [[persistence]].
- **Front logic:** `ModuleFrontController` (aman lintas versi).
- **Admin:** `ModuleAdminController` legacy + `getContent()` (paling portable). Symfony controller berubah besar di PS9. Detail → [[breaking-changes-9]].
- **Template:** Smarty `.tpl` via `$this->display(__FILE__, ...)`. Escape variabel.
- **Service akses:** `prestashop/module-lib-service-container`. Detail → [[services-di]].
- **Email:** core `Mail::send()` — the call is portable, the behaviour is not: it returns an int on 1.7.8 / 8.1 and `true` on 9.1 (test truthiness only), `actionMailAlterMessageBeforeSend` passes a `Swift_Message` vs a `Symfony\Component\Mime\Email`, and only 9.1 looks in `modules/*/mails/` for a template requested with the core path (order-state templates owned by a module are not found on 1.7.8 / 8.1). → [[mail]]

## Batas versi minor: 9.0 vs 9.1 (target default kini 9.1)

9.1 janji BC dengan 9.0, jadi jarang perlu cabang `version_compare` baru. Yang menggigit adalah **theme**: instalasi baru 9.1 default ke Hummingbird (Bootstrap 5), upgrade dari 9.0 tetap Classic (Bootstrap 4). Satu module bisa ketemu keduanya di major yang sama — jangan asumsikan theme dari nomor versi. Daftar penuh → [[breaking-changes-9]].

- **Never hard-code a theme name**, and never use `Theme::getDefaultTheme()` / `_PS_DEFAULT_THEME_NAME_` to find the current theme: the method exists only in 9.1 (namespaced core class) and returns the installation default (`hummingbird`), not the active theme. Read the active theme with `Context::getContext()->shop->theme_name` (public property on 1.7.8 / 8.1 / 9.1), `$context->shop->theme->getName()`, or the constants `_THEME_NAME_` / `_PS_THEME_DIR_` / `_THEME_DIR_`. A hard-coded theme name is a Validator error for 9.1+. → [[theme-integration]]
- **Template yang menargetkan Hummingbird wajib direview**: Bootstrap 4.0.0-alpha.5 → 5.3.3. Kelas berubah masif (`.no-gutters`→`.g-0`, `.ml-*/.mr-*`→`.ms-*/.me-*`, `.custom-control`→`.form-check`, `.btn-block`→`.d-grid`, `.badge-*`→`.bg-*`, `.sr-only`→`.visually-hidden`, `data-toggle`→`data-bs-toggle`). Markup yang jalan di Classic bisa ambruk diam-diam di Hummingbird — cacat layout, bukan error PHP; ketahuannya di Lapis 4 E2E, bukan di static scan.
- **`displaySearch` is never rendered by Hummingbird** — it is not deprecated in core (only Classic's 404 page calls it); the Validator flags it for 9.1+. Do not rely on it for 9.1+; provide another path when a feature depends on it.
- **`displayOrderDetail`** is the hook name on every version. Classic prints the controller-assigned `$HOOK_DISPLAYORDERDETAIL`; Hummingbird calls the hook from the template without `order`, so there the handler runs twice per page — tolerate a missing `$params['order']` and keep it free of side effects. Only template overrides are affected by the variable. → [[breaking-changes-9]]
- **jQuery deprecated** di Hummingbird (dihapus PS10). Untuk kode baru dorong Vanilla JS + Bootstrap 5 native, jangan tambah ketergantungan jQuery baru.
- **9.1-only hooks** (`actionModuleEnable/Disable/UpgradeAfter`, `actionConfigurationUpdateValueBefore`, `displayModalContent`): registering one on an older version is harmless (the `ps_hook` row is created and never executed) as long as the handler method exists; a version branch is tidiness, not a requirement. Detail → [[hooks]].
- **Diskon baru & multi-shipment** di balik feature flag (default OFF, masih WIP) + skema DB berubah (`9.1.0.sql`). Module yang menyentuh promo/carrier: jangan bangun di atasnya sekarang, tapi hindari asumsi "satu order = satu shipment".
- PHP 8.5 didukung (8.1–8.4 tetap jalan) — `require.php` module tak wajib naik.

**Catatan gerbang:** sejak 2026-07-30 static scan psm-validate mengenal **minor key** (`9.1`, `8.2`) di samping major (`1.7`/`8`/`9`), jadi aturan khas-9.1 bisa menyala di 9.1 tanpa memblok 9.0 — `hook-displaysearch`, `hook-orderdetail-var`, dan `smarty-hardcoded-theme` sudah berbentuk aturan, bukan cuma prosa di sini. Konsekuensinya: **sebut minor-nya di `--versions`** (`9.1`, bukan `9`); target telanjang tak menilai aturan khas-minor, dan itu dilaporkan sebagai `minor_rules_skipped` yang membuat Lapis 1 tak konklusif. Yang masih di luar jangkauan Lapis 1 — perilaku runtime Hummingbird, layout Bootstrap 5 — tetap dibuktikan di Lapis 2/4 (image flashlight 9.1) atau review manual.

## Checklist cross-version-safe
- [ ] `ps_versions_compliancy` range benar
- [ ] Tak ada dependency terlarang PS9 (atau dibundel)
- [ ] Tak ada kelas/method/konstanta/hook dihapus tanpa cabang versi
- [ ] Semua cabang pakai `_PS_VERSION_`/`version_compare`
- [ ] composer `prepend-autoloader: false`, autoload benar
- [ ] index.php tiap folder, Smarty di-escape
- [ ] Nama theme tak di-hardcode; template diuji di Classic **dan** Hummingbird bila target 9.1
- [ ] Lolos psm-validate di tiap versi target project (`psm_target_versions`)

Sumber: devdocs.prestashop-project.org (core-updates 8.0/9.0/9.1). Diseed 2026-06-29 dari katalog skill; bagian 9.0↔9.1 ditambah 2026-07-30 dari [[breaking-changes-9]] (audit 2026-07-08). Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees and their bundled themes.

## Verified additions 2026-11-18 `[core]`

- Measured runtimes of the pinned images: `1.7.8.11` → PHP 7.4, `8.1.6-nginx` → PHP 8.1, `9.1.4-nginx` → PHP 8.5. 1.7.8 itself supports PHP 7.1.3–7.4 (core `composer.json` `^7.1.3`), so shared module code must parse on PHP 7.1 (the "PHP 5.6" figure floating around the family is for early 1.7.0–1.7.6, not 1.7.8).
- The minor-key gate described in "Catatan gerbang" is still live and now carries more rules: `hook-displaysearch`, `hook-orderdetail-var`, `smarty-hardcoded-theme` (9.1) plus the additions recorded in [[validator-rules]]. A bare `9` target silently skips all of them.
- Cross-version-safe persistence wording at line 16 stands: `Db::getInstance()` + `DbQuery` is the portable builder — `Db::getInstance()->createQueryBuilder()` does not exist on any target (zero matches in `classes/db/Db.php` at 1.7.8.11, 8.1.6, 9.1.4). → [[persistence]]
- Cross-version-safe DI wording at line 20 stands and is now explained by core: there is no `Module::getServices()` / `presetStaticServices()` on any target, and core's own `ServiceLocator` (`src/Adapter/ServiceLocator.php`) is fed FQCN strings rather than a `'service.container'` id. → [[services-di]]
- New 9-side traps to add to the checklist above: `HookDispatcherAwareTrait`, `Validate::isPlaintextPassword|isAnything|isPasswdAdmin`, `Translate::getAdminTranslation`, `Controller::ajaxDie()`, `pear/archive_tar`. Each is a rule as of 2026-11-18. → [[validator-rules]]

## Corrections and additions 2026-12-23 `[core]`

Theme switches and theme JS, verified in the three source trees and their bundled themes — detail → [[theme-integration]].
- Enabling a theme on 1.7.8 / 8.1 unhooks third-party modules from every hook listed in the theme's `theme.yml` (Classic there has no `~` entries); Classic 3.1.2 (shipped with 9.1.4) and Hummingbird carry `~` and keep them → never assume a hook registration survives a theme change on the older targets.
- Enabling a theme removes all image types on all three (`ImageTypeRepository::setTypes()` starts with `removeAllTypes()`) → do not count on a custom image type surviving a theme switch.
- `{widget name='…'}` throws on 1.7.8 / 8.1 when the module is missing or is not a `WidgetInterface` (9.1 returns silently) → a template shipped by a module must not call another module's widget unguarded.
- On 9.1.4 Hummingbird still loads jQuery 3.7.1 through `themes/core.js` but exposes no `window.bootstrap` → module JS must not call the theme's Bootstrap object.
- More removals and their portable replacements (8 and 9), including `Tools::displayPrice`, `$this->l()` in admin controllers and direct `.php` access under `modules/` → [[breaking-changes-8]], [[breaking-changes-9]].
