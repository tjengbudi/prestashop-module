# composer.json & struktur module

Diseed 2026-06-29 dari katalog cross-version + riset devdocs composer.

## composer.json
- WAJIB `"config": {"prepend-autoloader": false}` — kalau true, dependency module override core dan merusak PrestaShop.
- `require.php`: as low as the lowest supported target — 1.7.8 runs on PHP 7.1.3–7.4 (core `composer.json` `^7.1.3`), PS9 needs PHP 8.1 (split through compliancy). A module whose Composer platform requires `>=7.2` dies in Composer's `platform_check.php` on a PHP 7.1 shop as soon as its autoloader is included → set `config.platform.php` to the lowest supported PHP; use `platform-check: false` only knowingly. → [[distribution-quality]]
- PSR-4 map ke `src/`.
- Build rilis: `composer dump-autoload -o --no-dev`, sertakan `vendor/`, jangan sertakan dev-deps.

## ps_versions_compliancy (WAJIB, divalidasi Validator sejak v5.2.0)
```php
$this->ps_versions_compliancy = ['min' => '1.7.0.0', 'max' => _PS_VERSION_];
```
Di constructor main file. Range hingga 9.0.x didukung generator (v5.13.3). → [[validator-rules]].

## Struktur folder
- `src/` (PSR-4), `controllers/front/`, `controllers/admin/`, `views/templates/hook/`, `config/` (services.yml), `translations/`, `upgrade/`.
- A standard `index.php` (redirect to the front office) is required in every sub-folder, with one caveat for 9.1: core deletes `<module>/src/Entity/index.php` and API Platform requires every `.php` under `src/Entity` and `src/ApiPlatform/Resources`, and sub-folders of `src/Entity` are not shielded from the Doctrine driver → keep `src/Entity/` flat and free of anything that is not an entity. → [[symfony-modern]], [[distribution-quality]]
- `Readme.md` ada; nama module huruf kecil; encoding UTF-8 tanpa BOM; tak ada `Thumbs.db`/`__MACOSX`.

## Dependency terlarang PS9
Lihat [[breaking-changes-9]] — guzzle, swiftmailer, tactician, framework-extra-bundle. Bundle sendiri atau ganti.

Pola → [[cross-version-patterns]].

Sumber: devdocs.prestashop-project.org/9/modules/concepts/composer. Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees.

## Verified additions 2026-11-18 `[core]`

- `main_class` is a **1.7-era Addons concept**: the string appears at 1.7.8.11 only, in `src/Core/Addon/Module/ModuleRepository.php`, and nowhere under `classes/`, `src/` or `config/` at 8.1.6-nginx or 9.1.4-nginx. Module discovery on 8/9 relies on the folder name and the main file name (`<name>/<name>.php` — `ModuleRepository`, `ZipSourceHandler::MODULE_REGEX`), not on it; `ps_versions_compliancy` is read later, by `Module::__construct()` / `checkCompliancy()` at install and by the 9.1 `ModuleParser`. → [[module-lifecycle]]
- Upgrade scripts are dispatched by `Module` itself on all three versions: `Module::initUpgradeModule()` → `runUpgradeModule()` loads every `upgrade/<anything>-<version>.php` with `registered version < version <= $this->version` and calls `upgrade_module_<x_y_z>($module)`; a `false` return stops the chain and leaves the DB version at the last success. The file name must contain exactly one dash. → [[module-lifecycle]], [[persistence]]
- Dependency rules now also cover `pear/archive_tar` (gone in 9) and six Symfony components: `notifier`, `rate-limiter`, `semaphore`, `uid` were never available on any target, while `Inflector` and `Workflow` ship inside the `symfony/symfony` monolith on 1.7.8 / 8.1 and are gone only in 9. `soundasleep/html2text` is still in core vendor at 9.1.4 despite the upgrade notes. → [[validator-rules]], [[breaking-changes-9]]
