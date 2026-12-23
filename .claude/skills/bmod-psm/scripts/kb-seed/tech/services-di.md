# Services / Dependency Injection lintas versi

Diseed 2026-06-29 dari katalog cross-version + riset devdocs.

- Akses service core berbeda antar versi & konteks. Untuk portabilitas pakai `prestashop/module-lib-service-container` (library resmi) — akses service seragam lintas versi.
- Definisi service module:
  - Back office (Symfony kernel container): `config/services.yml` **and** `config/admin/services.yml`, on all three.
  - Front office (light legacy container, `src/Adapter/ContainerBuilder.php`): **only** `config/front/services.yml` — `config/services.yml` is not loaded there on any version, and `ContainerBuilder::getContainer('admin')` throws on all three (the admin file is merged into the Symfony kernel container). On 9 the experimental front kernel loads `config/services.yml` + `config/front/services.yml`. → [[symfony-modern]]
  - A wildcard `resource` must exclude `index.php`; Symfony 3.4's `YamlFileLoader` (1.7.8) accepts `exclude` only as a single glob string — the list form fails there. Explicit service definitions are the safest.
- Override service core berisiko lintas versi (nama service berubah). Prefer **decorate** daripada override; pakai sehemat mungkin.
- `Context` singleton dipecah jadi service di PS9 (`EmployeeContext`, `ShopContext`, dll). Baca masih aman via `Context::getContext()` lintas versi; tulis auth pakai jalur modern PS9 (cabang versi). → [[breaking-changes-9]].
- Doctrine entity manager: `$this->container->get('doctrine.orm.entity_manager')`. → [[persistence]].

Pola → [[cross-version-patterns]].

Sumber: devdocs.prestashop-project.org concepts/services, core-updates/9.0. Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees.

## Verified additions 2026-11-18 `[core]`

Verified inside the pinned flashlight images (1.7.8.11 / 8.1.6-nginx / 9.1.4-nginx).
- `Module::getServices()` and `presetStaticServices()` are **not core** — zero matches in `classes/module/Module.php` on all three tags. What exists everywhere is `Module::getContainer()` and `Module::get()`; when no container exists (standalone / CLI scripts) `Module::get()` returns `false` on 1.7.8 / 8.1 and `null` on 9.1 — test with `!$service`.
- Core's own `ServiceLocator` lives at `src/Adapter/ServiceLocator.php`; core callers pass a **FQCN string** (`ServiceLocator::get('\PrestaShop\PrestaShop\Core\ConfigurationInterface')`), not a `'service.container'` id. That is exactly why the portable route above is the PrestaShopCorp `prestashop/module-lib-service-container` rather than a core locator.
- `PrestaShop\PrestaShop\Core\Hook\HookDispatcherAwareTrait` is gone in 9.1.4 (present 1.7.8 & 8.1) — inject `HookDispatcherInterface` yourself instead of relying on the trait. → [[hooks]]
- In 9, modern Symfony controllers must be services and `$this->get('svc')` only works through a deprecated `FrameworkBundleAdminController` hack (removed in 10); the module main file keeps `get()`/`getContainer()`, so a legacy single-file module is unaffected as long as it does not extend a Symfony controller. At 9.1.4 `FrameworkBundleAdminController` has no constructor, so `parent::__construct()` in a module controller is fatal there. 9.1 also loads the services of every installed module, disabled ones included → [[breaking-changes-9]].
