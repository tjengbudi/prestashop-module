# Cek Adversarial Fungsi E-commerce

Pertanyaan tajam untuk mengkritik module sebelum dianggap matang (teknik dari review-adversarial, dikhususkan e-commerce). Diseed 2026-06-29; tambah saat menemukan kelemahan baru.

## Keamanan & integritas
- Harga/diskon dihitung server-side? CartRule API, bukan JS klien (risiko manipulasi)?
- Input front controller divalidasi & di-escape? CSRF token pada aksi tulis?
- Smarty variabel di-escape? → [[validator-rules]].

## Cross-version
- Tiap area legacy/modern punya cabang `_PS_VERSION_`? Tak ada API dihapus tanpa cabang? → [[breaking-changes-8]], [[breaking-changes-9]].
- Hook yang dipakai masih ada di semua versi target?
- Lolos psm-validate di tiap versi target project (`psm_target_versions`)?

## Data & skala
- Tabel pakai ObjectModel + SQL install (bukan doctrine schema)? Migrasi via upgrade script? → [[persistence]].
- Field lang (multilang)?
- (cart) `id_shop` disimpan (multistore)? Hanya bila nilai multistore efektif `ya` (adversarial-lens.md > Multistore).
- Query efisien? Index di kolom yang difilter? N+1 di loop hook display?

## E-commerce / UX
- Fungsi menangani edge: cart kosong, stok 0, produk dihapus, customer tamu vs login?
- Multicurrency: is every amount formatted through the context locale — PHP `Tools::getContextLocale($this->context)->formatPrice($amount, $currency->iso_code)`, assigned to the template as a ready string — and never through `Tools::displayPrice()` (removed in 9, fatal "undefined method") or, in a front template, `{displayPrice}` (that Smarty function is registered for back-office templates only, `config/smartyadmin.config.inc.php`, all three)? → [[orders-cart-pricing]]
- Gagal anggun bila dependency/config belum diset?

## Kepatuhan & operasional
- Simpan data pelanggan → support GDPR export/hapus/anonimisasi?
- Merchant bisa kelola dari BO? Aksi berat pakai cron/CLI, bukan request front?
- Uninstall bersih (hapus tabel/config/hook)?

Pakai sebelum module dianggap selesai; temuan jadi backlog perbaikan.

## Verified additions 2026-11-18 `[core]`

Extra domain checks earned on a real module; they add to the four lens groups above and never replace the `psm-validate` Lapis 3 contract. Finding ids keep the prefixes the aggregator enforces (`adv-sec-`, `adv-cart-`, `adv-xver-`, `adv-perf-`) and every finding needs a `file:line` the reviewer actually read.
- **Anonymous AJAX / front controllers (sec):** `Controller::run()` calls `init()` **before** `checkAccess()`, so a legacy controller that bootstraps core itself answers anonymous callers even when its version branch is dead. BO AJAX endpoints need an explicit back-office login gate: `Context::getContext()->employee->isLoggedBack()` (`classes/Employee.php`, all three) plus an `employee->id` check, or `$this->access('edit')` inside an `AdminController` (core has no symbol named `isBoLogged` on any version → [[security]]). A token-compared cron endpoint must not echo configuration or personal rows.
- **PII into client state (sec):** phone/e-mail serialized into JS for an anonymous widget — check whether the JSON endpoint requires a session and whether the page is cacheable; anything stored per customer must answer `actionExportGDPRData` / `actionDeleteGDPRCustomer`.
- **State changes (cart):** notifications firing on cancelled/refunded/retour states or re-sending on a status regression; verify which `id_order_status` the handler acts on. Schedule windows must be checked against app timezone vs server clock, DST and overnight windows.
- **Cross-shop data (cart):** amounts persisted without `id_currency`, or Configuration accessed without a shop context (only under an effective multistore value of `ya`, adversarial-lens.md > Multistore), leak across shops; render prices only through the context currency.
- **Cross-version (xver):** a hook registered but never dispatched on modern pages of a target — verify dispatch on BOTH the legacy and the Symfony layout, and never treat markup ids (`table#order_grid_table`, theme classes) as a core contract. A BO probe without a valid token returns an "Invalid token" interstitial at HTTP 200: false negative, not a defect.
- **Performance (perf):** cheap eligibility checks must run before any query inside `displayHeader` / `displayFooter` / `displayBackOfficeHeader`; per-block context re-resolution and per-row queries in BO grids are the usual N+1; per-request external fetches need a cache; `Mail::send` loops inside a hook need batching/queue.

## UI standards 2026-11-30 `[core]`

Checks for the default interface standard, `psm-agent-expert/assets/ui-standards.md` (HTML5, follow the active theme in FO, PrestaShop admin UI in BO; a module decision in `psm:keputusan` or an explicit request overrides it). Same id prefixes and `file:line` rule as above; a UI finding is a `warning` unless it breaks the page or a flow on a target version/theme, then `error`.
- **Markup (cart):** actions built as `a href="#"`/clickable `div` instead of `button`; inputs without a tied `label`; wrong `input type`; `<html>/<head>/<body>` or `<!DOCTYPE>` inside a hook template; inline `style=""` or `on*=""`; presentational tags (`center`, `font`, `align`).
- **Theme (xver):** hard-coded theme name/path; Bootstrap 4-only classes in a template that must render on Hummingbird (9.1 default), or Bootstrap 5-only on Classic; module CSS that re-styles theme components or hard-codes colors/fonts instead of inheriting them; template not overridable from `themes/<theme>/modules/<module>/`.
- **Back office (xver):** hand-written admin HTML/CSS where `HelperForm`/`HelperList` or Symfony forms/grid exist on the target; admin URLs built by hand instead of `getAdminLink` with a token.
- **Front-office JS (sec/xver/perf), added 2026-12-16:** a hand-written widget where an established library fits (carousel, lightbox, …) or a jQuery-only plugin; options in a `data-*` attribute not whitelisted/cast or not `htmlspecialchars(json_encode(...), ENT_QUOTES)` (sec); re-init without destroying the previous instance, or no re-init after PrestaShop AJAX updates; a call into the theme's Bootstrap/jQuery API (xver); assets registered on every page with no "can render" gate, a version literal in an asset URL instead of `$this->version` or a library version in PHP/template/module JS or in a library file name, a third-party library shipped without its CSS or without a `THIRD-PARTY.md` entry (perf).
- **Front controllers (cart):** a page that renders outside the theme layout (standalone HTML) instead of through the theme's `page` template.

Sources: corrections of 2026-12-23 checked against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees.
