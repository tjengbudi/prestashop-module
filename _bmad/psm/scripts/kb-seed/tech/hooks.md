# Hooks lintas versi

Diseed 2026-06-29 dari katalog cross-version + function-catalog.

## Dasar (sama lintas versi)
- Registrasi: `$this->registerHook('displayHeader')` di `install()`.
- Implementasi: `hookDisplayHeader(array $params)`.
- Do not register a hook without implementing its method: on 8.1 / 9.1 in dev mode `Hook::registerHook()` throws (modules implementing `WidgetInterface` are exempt); in production it is a logged warning and the registration succeeds; 1.7.8 is silent.
- Jangan pakai hook alias (deprecated PS8).

## Cabang versi untuk hook yang dihapus
```php
public function install() {
    $hooks = ['displayHeader', 'actionFrontControllerSetMedia'];
    if (version_compare(_PS_VERSION_, '9.0.0', '<')) {
        $hooks[] = 'actionAdminLoginControllerLoginAfter'; // fired on 1.7.8 / 8.1 only
    }
    foreach ($hooks as $h) { $this->registerHook($h); }
}
```
Register a removed hook only where it still fires and keep its handler method in the class. Before pairing it with a 9 hook, check that the two are equivalent: `actionBackOfficeLoginForm` / `actionEmployeeRequestPasswordResetForm` (9) are form-builder hooks (param `form_builder`), not login events — no core hook on 9.1 equals `actionAdminLoginControllerLoginAfter`, and hooking the authentication itself needs Symfony security events (9 only). The static scan recognises the guard: a registration inside `if (version_compare(_PS_VERSION_, '9.0.0', '<'))` is reported for a 9 target as a `guarded` warning, not an error, and so is the handler method when every registration of that hook is guarded. An unguarded registration stays an error. Hooks removed in 9 → [[breaking-changes-9]].

## Hook baru PS9.1.x (diaudit 2026-07-08)
Present at 9.1, absent at 1.7.8 and 8.1. Registering one on an older version is harmless — the `ps_hook` row is created and never executed — as long as the handler method exists; a version branch is tidiness, not a requirement.
- `actionModuleEnable` / `actionModuleDisable` / `actionModuleUpgradeAfter` — lifecycle: setelah module di-enable/disable/upgrade.
- `actionConfigurationUpdateValueBefore` — sebelum `Configuration::updateValue()` dipanggil.
- `displayModalContent` (theme Hummingbird) — inject konten ke container modal.

**Hummingbird note (default theme of new 9.1 installs):** `displaySearch` is never rendered by Hummingbird (it is not deprecated in core; only Classic's 404 page calls it) — do not rely on it for 9.1+. `displayOrderDetail` is the hook name on every version; on Hummingbird it runs twice per page (controller call with `order`, template call without), so a handler must tolerate a missing `$params['order']` and must not double-render or repeat side effects. Detail → [[breaking-changes-9]].

## Hook umum per fungsi e-commerce
- Upsell/cross-sell: `displayProductAdditionalInfo`, `displayShoppingCartFooter`, `displayFooterProduct`.
- Abandoned cart: `actionCartSave`.
- Loyalty/points: `actionValidateOrder`, `actionOrderStatusUpdate` (its `oldOrderStatus` parameter exists on 8.1 / 9.1 only; 1.7.8 passes `newOrderStatus` + `id_order`).
- Banner/marketing: `displayHome`, `displayHeader`.
- JS/CSS front: `actionFrontControllerSetMedia`.
- GDPR (hooks of the `psgdpr` module, identical on 1.7.8 / 8.1 / 9.1): `registerGDPRConsent`, `actionDeleteGDPRCustomer`, `actionExportGDPRData`.
- Pembayaran: `paymentOptions` (1.7+).
- Carrier: `actionCarrierProcess`, `displayCarrierExtraContent`. The latter and `actionValidateStepComplete` run only for carriers with `is_module = 1` and only for the module named in `external_module_name`; a carrier with `is_module = 1` and `need_range = 0` never reaches checkout (`Carrier::getCarriersForOrder()` filter). → [[carrier-modules]]

Katalog penuh fungsi→hook → [[function-catalog]]. Pola → [[cross-version-patterns]]. Deep reference (dispatch mechanics, parameters, per-version catalogue) → [[hooks-reference]].

Sumber: devdocs.prestashop-project.org concepts/hooks. Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees, the bundled themes and the `psgdpr` module.

## Verified additions 2026-11-18 `[core]`

Everything below verified against real core inside the pinned flashlight images (1.7.8.11 / 8.1.6-nginx / 9.1.4-nginx), not documentation.
- `Module::isRegisteredInHook()` exists on all three targets — usable without a version branch.
- The hook alias API is **removed** in 8, not just deprecated: `Hook::getHookAliasList` / `Hook::getRetroHookName` present at 1.7.8.11, zero matches at 8.1.6 and 9.1.4. Line 9 of this file and the `mth-hook-alias` rule were both softened wording; the rule is now `error`. A *registration* on an alias name is a different matter: it keeps working on 8.1 / 9.1 and raises `E_USER_DEPRECATED` at every execution. → [[validator-rules]]
- `PrestaShop\PrestaShop\Core\Hook\HookDispatcherAwareTrait` is present at 1.7.8.11 and 8.1.6 and **gone at 9.1.4** — a module using it fatals on 9 and no rule caught it before 2026-11-18. `src/Core/Hook/` at 9.1.4 = `Hook.php`, `HookDescription.php`, `HookDispatcher(Interface).php`, `HookInterface.php`, `HookModuleFilter(Interface).php`, `RenderedHook(Interface).php`, `Extractor/`, `Generator/`, `Provider/`.
- `Translate::getAdminTranslation` present 1.7.8 & 8.1, gone in 9 → `$this->trans('Text', [], 'Modules.Mymodule.Admin')` (2nd argument is the placeholder array, 3rd the domain). There is no plural helper on `Module`; build plurals with two keys. `trans()` output is HTML-escaped on 8.1, only partly on 1.7.8 (the translated text, not the placeholder values) and **raw on 9** — escape placeholder values yourself (`htmlspecialchars`) and escape in the template; never rely on `trans()` for escaping. → [[translations]]
- `Controller::ajaxDie()` (protected method, 1.7.8 & 8.1) is gone in 9 → use `$this->ajaxRender(json_encode($data)); exit;` — `ajaxRender()` exists on all three. `JsonResponse` is only for Symfony controllers. → [[front-office]]
- The version-branch registration snippet above is the shape for hooks that were *removed*. For the 9.1-only hooks a branch is optional: registering an unknown hook name on an older version only creates a `ps_hook` row that is never executed.
