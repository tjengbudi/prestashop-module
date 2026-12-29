# Distribution quality: zip, vendor, tooling, CI, marketplace review

How to ship one module zip that installs cleanly on PrestaShop 1.7.8, 8.1 and 9.1 and passes technical
review: archive layout, files that must / must not be inside, `vendor/` and autoload collisions with
the core, PHP floor, coding-standard and static-analysis tooling, the CI used by official modules, and
what the marketplace validator and reviewers reject.
Neighbours: [[module-lifecycle]] (what install / upgrade / `config.xml` do at runtime),
[[composer-structure]] and [[validator-rules]] (short baselines this file extends), [[security]],
[[translations]], [[debugging-tooling]], [[flashlight]].

---

## 1. How core reads an uploaded zip

The uploader is different code on 1.7.8 than on 8.1 / 9.1, and the difference decides which sloppy
archives still "work".

| Behaviour | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Code `[core]` | `src/Adapter/Module/ModuleZipManager.php` | `src/Core/Module/SourceHandler/ZipSourceHandler.php` | same as 8.1 |
| Where it is extracted first | sandbox under the cache dir, then mirrored | **directly into `modules/`** | **directly into `modules/`** |
| How the module name is found | exactly **one** top-level directory (`__MACOSX` and VCS dirs ignored) that contains `<dir>.php` | first archive entry matching `/^(.*)\/\1\.php$/i` | same as 8.1 |
| Two top-level folders | rejected ("This file does not seem to be a valid module zip") | accepted; **both** land in `modules/`, the first match is the module | same as 8.1 |
| Loose files at archive root | ignored (only the module folder is mirrored) | **written into `modules/` itself** | same as 8.1 |
| Wrapper folder (`repo-main/…`, main file not named after it) | rejected | rejected (no entry matches) | rejected |
| Files of the previous version that the new zip no longer has | kept (`mirror()` with `override`, no delete) | kept (`extractTo()` overwrites only) | kept |
| Accepted mime types | zip only (`ZipArchive`) | mime list also names gzip / tar, but only `ZipArchive` is used | same as 8.1 |
| Size limit | `upload_max_filesize` (Symfony `File` constraint) and `post_max_size` | same | same |

Rules that follow:

- The archive contains **one folder, named exactly like the module**, with `<name>/<name>.php` inside.
  Build it as `zip -r <name>.zip <name>/` from the parent directory (that is what the official
  release workflow does, see §11).
- All lowercase. The 8.1 / 9.1 regex is case-insensitive, so `MyMod/mymod.php` is accepted by the
  uploader and then never found on a case-sensitive filesystem. Core accepts `[a-zA-Z0-9_-]+`
  (`Validate::isModuleName()`, all three); `[docs]` asks for lowercase letters and digits and warns
  that underscores do not work with translation domains. `ps_module.name` is `VARCHAR(64)`.
- **Deleted files are never deleted on the shop.** A class, template, override or upgrade script you
  removed from the code base still exists on every shop that had the older version. Remove such files
  in an upgrade script, and never rely on "the file is gone" for behaviour (an old
  `override/…` file, an old `controllers/admin/*Controller.php` or a stale `config.xml` keeps acting).
- One module per archive (`[docs]` checklist; the validator has enforced "exactly one subfolder" since
  v2.17.2).
- Keep the zip well under common `upload_max_filesize` values (2M is PHP's default): ship no
  `node_modules`, no source maps, no unminified duplicates, no dev `vendor/`.

---

## 2. What goes in the zip

| Path | Status | Why / evidence |
|---|---|---|
| `<name>.php` | required | The only file core needs. Must be parseable statically on 9.1 ([[module-lifecycle]] §8, T9). |
| `logo.png` | required in practice | `Adapter\Module\Module::fillLogo()` looks for `logo.png`, then `logo.gif`, in the module root; fallback `img/module/default.png` `[core]` all three. `[docs]` says 32×32 PNG; 61 of the 74 native modules bundled with 9.1.4 ship **140×140** `[native]`. Ship a square 140×140 PNG like the core does. |
| `index.php` in the root and every sub-folder | required by review | §3. |
| `config.xml` | optional | Core regenerates it; if shipped it must be regenerated from the final main file (the validator compares the two since v2.8.0, and 9.1 reads it as a version fallback). Never ship `config_<iso>.xml`. → [[module-lifecycle]] §13 |
| `vendor/` (no-dev, optimised) | required when the module has Composer autoload or dependencies | §5. Core never runs Composer for a module. |
| `upgrade/upgrade-x.y.z.php` | required as soon as a release changes schema, hooks, tabs or configuration | [[module-lifecycle]] §8. |
| `translations/`, `views/`, `controllers/`, `src/`, `config/`, `sql/`, `mails/` | as needed | Layout in [[composer-structure]]. |
| `Readme.md` / `README.md` | expected | Validator checks for a readme since v2.5.3 `[docs]`. Publicly readable on the shop (§4) — no secrets, no internal notes. |
| `LICENSE` / `LICENSE.md` | recommended | Dependencies must be licence-compatible (§12). |
| `docs/` (PDF recommended) | expected by marketplace review | `[docs]` checklist: "Documentation is found in the `docs/` folder". |
| `CHANGELOG.md` or `CHANGELOG.txt` | recommended | Core never reads it (the changelog shown on module cards is the `changeLog` attribute fed by the marketplace API — `…/Admin/Module/Includes/card_notification_update.html.twig`). Ten legacy native modules ship `CHANGELOG.txt`; current ones use GitHub release notes `[native]`. |
| `.htaccess` in the module root | optional, deliberate | §4. Remember it is a dot-file: many zip / artifact steps drop it (T6). |
| `composer.json`, `composer.lock` | optional | No core code reads a module's `composer.json` at runtime (no reference under `classes/` or `src/` outside the core's own licence command) `[core]`. The official clean step deletes `composer.*` before zipping (§11). |

Must **not** be in the zip:

- VCS and CI: `.git/`, `.github/`, `.gitignore`, `.gitattributes`, `.editorconfig`, `.travis.yml`.
- Tooling: `tests/`, `_dev/`, `node_modules/`, `Makefile`, `docker-compose.yml`, `phpunit.xml`,
  `.php-cs-fixer.dist.php`, `.php-cs-fixer.cache`, `.php_cs.*`, `phpstan*.neon`, `scoper.inc.php`.
- Dev dependencies inside `vendor/` (`phpunit`, `phpstan`, `php-cs-fixer`, `php-dev-tools`).
- OS and editor litter: `__MACOSX/`, `.DS_Store`, `Thumbs.db` (validator since v2.7.5), `*.swp`, `.idea/`.
- Generated or runtime files: logs, exports, generated PDFs, caches, `config_*.xml`, empty files
  (`[docs]` checklist "Empty & generated files are removed").
- A second module, or another module's / the core's patched files.
- Text files that are not UTF-8, or that start with a BOM (validator v2.6.0 / v2.7.5).

---

## 3. `index.php` in every folder

The validator has checked for it since v5.2.0 and the manual checklist requires it `[docs]`. Its
purpose is to stop directory listing on servers that have it enabled. Content used by every native
module `[native]` (after the licence header):

```php
<?php
header('Expires: Mon, 26 Jul 1997 05:00:00 GMT');
header('Last-Modified: ' . gmdate('D, d M Y H:i:s') . ' GMT');
header('Cache-Control: no-store, no-cache, must-revalidate');
header('Cache-Control: post-check=0, pre-check=0', false);
header('Pragma: no-cache');
header('Location: ../');
exit;
```

Generate them, do not hand-write them: `vendor/bin/autoindex prestashop:add:index <module-path>`
(`prestashop/autoindex`). Run it **after** `composer install --no-dev`, as the last step before
zipping, so freshly created folders are covered.

Where an `index.php` that ends in `exit` is harmless, and where it is not:

| Location | Effect | Evidence |
|---|---|---|
| `upgrade/` | ignored by the upgrade file scan | [[module-lifecycle]] §8 |
| `controllers/admin/`, `controllers/front/` | skipped by name: `Dispatcher::getControllersInDirectory()` ignores `index.php`; `ModuleTabRegister` takes `*Controller.php` and excludes `index.php` | `classes/Dispatcher.php`, `src/Adapter/Module/Tab/ModuleTabRegister.php` `[core]` all three |
| `override/**` | harmless (no class inside) | [[module-lifecycle]] §12 |
| `src/Entity/index.php` | excluded on purpose: core calls `addExcludePaths()` on the Doctrine driver for exactly this file, because the driver loads every file of the folder and the `exit` "stopped the whole process" | `src/PrestaShopBundle/DependencyInjection/Compiler/ModulesDoctrineCompilerPass.php` `[core]` all three |
| `src/Entity/<Sub>/index.php` | **not** excluded by core (only the top-level file is). Whether the driver then executes it was not verified here — keep `src/Entity/` flat, or pass `--exclude` to autoindex for entity sub-folders | same file |
| any folder covered by a Symfony `resource: '../src/*'` service wildcard | must be excluded in `services.yml` (`exclude: '../src/{…,index.php}'`) | [[services-di]] |
| `vendor/**` | not needed for review (vendor has been out of validator checks since v5.1.3 / v5.2.2); native modules differ — some index the whole `vendor/`, some none of it `[native]` | autoindex `--exclude` input of the official build action |

On 9.1 with Apache the core's `modules/.htaccess` denies every `*.php` under `modules/` anyway (§4),
so these files answer 403 instead of redirecting. They are still required by review and still useful
on 1.7.8 / 8.1.

---

## 4. What the web server exposes inside `modules/`

Core ships `modules/.htaccess`, and it changed a lot `[core]` (`modules/.htaccess` of each release):

| Directly requested file under `modules/` (Apache) | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `*.tpl` | denied | denied | denied |
| `*.twig`, `config.xml`, `config_<iso>.xml` | **served** | denied | denied |
| `*.php` (stand-alone scripts such as `ajax.php`, `cron.php`) | **served / executed** | **served / executed** | **denied** |
| `*.json`, `*.yml`, `*.yaml`, `*.txt`, `*.log`, `*.lock` | served (except `composer.lock`, below) | served (except `composer.lock`) | **denied** |
| `*.md`, `*.sql`, `*.csv`, `*.xml` other than config, `*.map` | served | served | served |

The generated root `.htaccess` adds: `composer.lock` denied on 1.7.8 / 8.1; `composer.lock`, `.git*`
and `.env*` denied on 9.1 (`Tools::generateHtaccess()` `[core]`). nginx reads no `.htaccess` at all —
there the exposure depends entirely on the host's server block, so assume "everything is served".

Consequences for a cross-version module:

- **No stand-alone PHP entry points.** They are forbidden by review ("AJAX and CRON scripts must be
  placed in a controller" `[docs]`) and return 403 on 9.1 / Apache. Use a `ModuleFrontController`
  with a token → [[front-office]], [[cron-cli-integrations]]. `ps_facetedsearch` `[native]` keeps
  legacy cron files and therefore ships its own `.htaccess` re-allowing `ps_facetedsearch-*.php`,
  with the comment "In PrestaShop 9.0 php files are now protected".
- **Static JSON / TXT fetched by the browser from the module folder breaks on 9.1 / Apache**
  (`views/js/data.json`, lottie files, `manifest.json`, `robots.txt`-like files). Serve such data
  through a controller, inline it with `Media::addJsDef()`, or give it a `.js` extension.
- **Never write logs, exports or keys into the module folder.** On 1.7.8 / 8.1 a `*.log`, `*.txt`,
  `*.json`, `*.csv` or `*.sql` there is downloadable by URL. Put runtime files under
  `var/logs/`, `var/cache/<env>/modules/<name>/` or `var/modules/<name>/` (`[docs]` good practices;
  also keeps the module folder read-only-deployable).
- A module that wants defence in depth ships its own root `.htaccess` denying `*.php`
  (`ps_eventbus`, `ps_mbo`, `psshipping` `[native]`) or everything except asset extensions
  (`ps_checkout` `[native]`). The validator has had an htaccess check since v5.2.0; its changelog does
  not say what it flags, so be ready to justify the file.

---

## 5. Shipping `vendor/`

### How module autoloaders get loaded `[core]`

- `src/Adapter/ContainerBuilder.php::loadModulesAutoloader()` does `include_once
  modules/<name>/vendor/autoload.php` for every **active** module (1.7.8, 8.1: `kernel.active_modules`)
  or every **installed** module (9.1: `prestashop.installed_modules`) each time the legacy container
  is built (its docblock: "this needs to be done at each container instanciation").
- During install, in the module catalogue, and in CLI before the module is active, nothing has loaded
  it. The main file must do it itself, before the class declaration:

```php
$autoload = __DIR__ . '/vendor/autoload.php';
if (file_exists($autoload)) {
    require_once $autoload;
}
```

- Native modules without a `vendor/` folder are **not** a template. They are Composer packages of
  the core (`"prestashop/ps_linklist": "^5" | "^6" | "^7"` in the core `composer.json`, type
  `prestashop-module`), so their PSR-4 map lives in the core's own autoloader. A third-party module
  with a `src/` namespace and no shipped `vendor/` fails with "class not found".

### `composer.json` that works for 1.7.8 → 9.1

```json
{
    "name": "vendorname/mymodule",
    "type": "prestashop-module",
    "require": { "php": ">=7.1.3" },
    "autoload": {
        "psr-4": { "VendorName\\MyModule\\": "src/" },
        "classmap": ["mymodule.php", "controllers/"]
    },
    "config": {
        "preferred-install": "dist",
        "prepend-autoloader": false,
        "optimize-autoloader": true,
        "classmap-authoritative": true,
        "platform": { "php": "7.1.3" }
    }
}
```

| Key | What it does here | Evidence |
|---|---|---|
| `prepend-autoloader: false` | Composer registers the module loader **after** the already registered ones, so core classes are resolved by the core loader first. With the default (`true`) the module's copy of a shared library is loaded instead of the core's and core code breaks. Required by `[docs]` and checked by the validator since v4.2.0. | Composer docs; `[native]` every official module |
| `optimize-autoloader` / `-o` | PSR-4 converted to a classmap at dump time. | `[docs]` `composer dump-autoload -o --no-dev` |
| `classmap-authoritative` | The loader answers only from the classmap and never touches the filesystem for unknown classes. Because core chains one loader per module, a non-authoritative loader does a failed file lookup for every class it does not own. | `[native]` ps_wirepayment, ps_linklist |
| `classmap` with the main file and `controllers/` | Not needed by core (it includes those files itself); it lets PHPStan and tests autoload them. | `[native]` ps_accounts, ps_linklist |
| `platform.php` | Pins dependency resolution to the PHP floor, whatever PHP runs Composer. | §6 |
| `type: prestashop-module` | Composer installers place it in `modules/` when a shop is built with Composer. | `[docs]` |

Build with `composer install --no-dev --optimize-autoloader --classmap-authoritative` (the official
action runs `composer install --no-dev -o`).

Authoritative classmaps have one cost: **a class file added without re-dumping the autoloader does
not exist**. In development use `composer dump-autoload` without `-a`, or re-dump on every new class.

### The core wins every shared class

With `prepend-autoloader: false` the first loader that knows a class name wins, and that is the
core's. A library you bundle is therefore **replaced by the core's copy whenever the core has the
same class**, and the core's copy differs per version. Versions locked by each release
(`composer.lock` at the release tag, non-dev packages):

| Library | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `guzzlehttp/guzzle` | 5.3.4 | 7.5.0 | **absent** |
| `guzzlehttp/psr7`, `guzzlehttp/promises` | absent | 2.4.5, 1.5.2 | absent |
| `psr/log` | 1.1.4 | 1.1.4 | 3.0.2 |
| `psr/container` | 1.0.0 | 1.1.1 | 1.1.2 |
| `psr/cache` | 1.0.1 | 1.0.1 | 3.0.0 |
| `psr/simple-cache` | 1.0.1 | 1.0.1 | 1.0.1 |
| `psr/http-message` | absent | 1.0.1 | 1.1 |
| `psr/http-client` | absent | 1.0.1 | absent |
| `psr/http-factory` | absent | 1.0.1 | 1.1.0 |
| `monolog/monolog` | 1.27.1 | 1.27.1 | 2.10.0 |
| Symfony | `symfony/symfony` 3.4.49 (monolith) | `symfony/symfony` 4.4.50 (monolith) | individual `symfony/*` 6.4.x |
| `symfony/http-client` | 4.4.26 (separate package) | inside the 4.4 monolith | 6.4.x |
| `symfony/mailer` | absent | inside the 4.4 monolith | 6.4.x |
| `symfony/string`, `symfony/uid` | absent, absent | absent, absent | 6.4.x, absent |
| `swiftmailer/swiftmailer` | 6.3.0 | 6.3.0 | absent |
| `twig/twig` | 1.43.1 | 3.4.3 | 3.27.1 |
| `doctrine/orm` / `doctrine/dbal` | 2.7.5 / 2.9.3 | 2.12.1 / 2.13.8 | 2.20.0 / 3.9.3 |
| `doctrine/inflector` / `doctrine/lexer` | 1.4.4 / 1.2.3 | 2.0.5 / 1.2.3 | 2.0.10 / 2.1.1 |
| `nikic/php-parser` | 4.15.2 | 4.15.2 | 4.19.5 |
| `league/tactician` (+ bundle) | 1.1.0 | 1.1.0 | absent |
| `sensio/framework-extra-bundle` | 5.4.1 | 5.6.1 | absent |
| `egulias/email-validator` | 2.1.25 | 3.1.2 | 4.0.2 |
| `lcobucci/jwt` | absent | 3.4.6 (patched) | 5.3.0 |
| `nyholm/psr7` | absent | 1.6.1 | 1.8.2 |
| `mobiledetect/mobiledetectlib` | 2.8.41 | 2.8.41 | 3.74.3 |
| `phpoffice/phpspreadsheet` | 1.12.0 | 1.19.0 | 1.30.4 |
| `tecnickcom/tcpdf` | 6.4.4 (patched) | 6.4.4 | 6.8.2 |
| `soundasleep/html2text` | 0.5.0 | 0.5.0 | 2.1.0 |
| `pelago/emogrifier` | 2.2.0 | 5.0.1 | 7.2.0 |
| `curl/curl` | 1.9.3 | 2.3.3 | 2.3.3 |
| `defuse/php-encryption` | 2.0.3 | 2.3.1 | 2.4.0 |
| `pear/archive_tar` | 1.4.14 | 1.4.14 | absent |
| `paragonie/random_compat` | 2.0.21 | 9.99.100 | 9.99.100 |
| `symfony/polyfill-php80` / `-php81` | absent / absent | 1.27.0 / 1.27.0 | 1.37.0 / absent |
| `ramsey/uuid`, `firebase/php-jwt`, `league/oauth2-client`, `sentry/sentry`, `phpseclib/phpseclib`, `dompdf/dompdf`, `mpdf/mpdf`, `nesbot/carbon`, `league/flysystem` | absent | absent | absent |

How to use the table:

- **Absent on all three** → bundle freely; the only collision risk is another module shipping a
  different major of the same library (first registered loader wins, order = the shop's module list).
- **Present on some** → your bundled copy is used only where the core has none. Code written
  against your copy must also run against the core's copy on the other versions, or the library
  must be scoped (below). Guzzle is the classic: 5.x API on 1.7.8, 7.x on 8.1, yours on 9.1.
  `ps_checkout` `[native]` bundles Guzzle 7 unscoped and calls it only through
  `prestashop/module-lib-guzzle-adapter`, which carries a `Guzzle5/` and a `Guzzle7/` client plus a
  `VersionDetection` class to pick the one matching whatever Guzzle got loaded.
- **Present on all three with different majors** (`psr/log`, `monolog`, `twig`, `doctrine/*`,
  Symfony components) → never bundle unscoped, and write against the intersection of the APIs.
- A class that is merely *shipped* by core is not a supported API — the validator flags use of
  Guzzle, SwiftMailer, tactician and FrameworkExtraBundle (v5.11.0) → [[validator-rules]],
  [[breaking-changes-9]].

Implementing a PSR interface that changed signature (psr/log 1 on 1.7.8 / 8.1, psr/log 3 on 9.1):
declare the return type and leave the parameter untyped — valid against both parents, PHP ≥ 7.1.

```php
class MyModuleLogger extends \Psr\Log\AbstractLogger
{
    public function log($level, $message, array $context = []): void
    {
        \PrestaShopLogger::addLog((string) $message, 1, null, 'Module', null, true);
    }
}
```

### Scoping dependencies (php-scoper) `[native]` ps_accounts

The only complete answer to "the same library in three core versions and in other modules" is to move
your copies into a private namespace at build time.

- `ps_accounts` ships its libraries as `PrestaShop\Module\PsAccounts\Vendor\{Monolog, Psr\Log,
  Ramsey\Uuid, Lcobucci\JWT, Firebase\JWT, …}`; its `composer.json` maps those prefixed namespaces
  with PSR-4 entries pointing into `vendor/<package>/src`.
- Build order in its Makefile: `composer install --no-dev` → `php-scoper.phar add-prefix
  --output-dir … --force` with a `scoper.inc.php` (prefix, one Finder per scoped package, patchers
  for class names built from strings) → **`composer dump-autoload --classmap-authoritative`**
  (php-scoper README: "you must dump the autoloader again after prefixing the files").
- Its config excludes `Composer\` and several `Symfony\Polyfill\*` namespaces from prefixing, exposes
  global classes / functions / constants, and carries a `patchers` entry fixing a library that builds
  a class name by string concatenation — the standard failure mode of scoping. php-scoper lists
  PSR-0 packages, string values and callables as limitations.
- `ps_accounts` downloads a pinned `php-scoper.phar` in the build instead of requiring php-scoper
  through Composer — the tool's own dependencies stay out of the module's `vendor/`.
- Scope only third-party libraries. Never scope `PrestaShop\…`, `Symfony\…` types you receive from
  or pass to the core, or PSR interfaces that core services type-hint against.

---

## 6. PHP floor and `config.platform.php`

PHP versions each target accepts (`[docs]` system-requirements compatibility charts; the core's own
`composer.json` at each tag agrees on the floor):

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Supported PHP | 7.1 – 7.4 (7.4 recommended) | 7.2 – 8.1 (8.1 recommended; text says 7.2.5 minimum) | 8.1 – 8.5 (8.5 recommended) |
| Core `require.php` | `^7.1.3` | `>=7.2.5` | `>=8.1` |
| Core `config.platform.php` | 7.1.3 | 7.2.5 | 8.1.0 |
| `memory_limit` advised | 256M | 256M | 512M |

There is **no PHP version on which all three targets run** (9.0 is 8.1 – 8.4, for reference). One
code base therefore has to parse on 7.1 and run without fatal errors on 8.5.

Choosing the module's floor:

| Module declares | `require.php` / `platform.php` | Consequence |
|---|---|---|
| Full 1.7.8 range | `>=7.1.3` / `7.1.3` | Matches the core. Dependencies resolve to releases that still allow PHP 7.1 — often old majors; check that they run on 8.x without fatal errors. `prestashop/php-dev-tools` ≥ 4 (`php >=7.2.5`) cannot be a dev dependency of this `composer.json`. |
| Pragmatic | `>=7.2.5` / `7.2.5` | What `ps_wirepayment` declares for a 7.2 – 8.5 range `[native]`; tooling installs normally. A 1.7.8 shop still on PHP 7.1 is then cut off **by the platform check, fatally** (T3). |
| 9-only module | `>=8.1.0` / `8.1.0` | `ps_linklist` 7.x `[native]`. Must also set `ps_versions_compliancy.min` to 9.0.0. |

Rules:

- `platform.php` must equal the lowest PHP the zip will ever run on. Without it Composer resolves for
  the PHP of the build machine and installs packages using syntax the shop's PHP cannot parse.
- The floor applies to **every file PHP may parse**, including `vendor/` — lint the built tree, not
  just your sources (§10).
- Composer 2 writes `vendor/composer/platform_check.php` and requires it from `autoload.php`. If the
  running PHP is lower than what the locked packages need it "prints a warning … and exits with code
  104" (Composer docs). Because core includes each module's autoloader whenever it builds the
  legacy container (§5), one
  module built for a higher PHP **stops the whole shop**, front and back. Keep `require.php` honest;
  optionally set `"platform-check": false` and guard in `install()` with a clear error instead.
- `ext-*` requirements are not checked at runtime by default (`platform-check` is `php-only`). If
  the module needs a non-default extension, test `extension_loaded()` in `install()` and fail with a
  message (`[docs]` good practices).
- Syntax limits for shared code are listed in [[cross-version-patterns]]. Runtime differences that
  bite between 7.1 and 8.5 → [[debugging-tooling]].

---

## 7. Versions, upgrade scripts, changelog

Runtime rules (script naming, selection, the failed-script version bump, stored vs file version) are
in [[module-lifecycle]] §8. Release discipline on top of that:

- `MAJOR.MINOR.PATCH`, digits only, **at most 8 characters in total** (`ps_module.version` is
  `VARCHAR(8)` and is silently truncated — [[module-lifecycle]] T8). `1.10.12` fits, `1.0.0-rc1` and
  `10.10.100` do not. No `v` prefix, no pre-release suffix in the main file; put those in the git tag.
- The version is a **string literal** assigned to `$this->version` in the main-file constructor.
  The 9.1 static parser also resolves a class constant, but `ps_accounts` `[native]` keeps the
  literal with the comment that the marketplace does not compute the constant when the zip is
  uploaded.
- One release = one place of truth, propagated by the build: main file literal, shipped `config.xml`
  (if any), `package.json` of the front build, changelog heading, git tag. `ps_accounts` `[native]`
  rewrites the first three with `sed` from the tag in its Makefile; hand-editing three files is how
  `config.xml` drifts.
- Every release that changes anything persistent gets `upgrade/upgrade-<version>.php`, where
  `<version>` equals the new main-file version. A release with only code changes needs no script —
  core bumps the stored version by itself.
- Never edit or renumber an upgrade script that has been released: shops that already ran it will
  not run it again, shops that did not will run the edited one — two populations, two schemas.
- Changelog: keep `CHANGELOG.md` in the repository (and in the zip if you want merchants to read it);
  official modules generate GitHub release notes with release-drafter from PR labels
  (`enhancement` → Improvements, `bug` → Bug Fixes, name / tag `v$NEXT_PATCH_VERSION`) `[native]`.

---

## 8. `ps_versions_compliancy` bounds

Normalisation and the "`'max' => '8.1'` refuses 8.1.6" trap are in [[module-lifecycle]] §2.
Distribution view:

| Choice | Result |
|---|---|
| `'min' => '1.7.8.0', 'max' => _PS_VERSION_` | Installs on anything ≥ 1.7.8.0 forever. Convention of nearly every native module. You promise nothing, the merchant finds out. |
| `'min' => '1.7.8.0', 'max' => '9.99.99'` | Same today, and stops at the next major — the honest bound for a module tested on 1.7.8 / 8.1 / 9.1. |
| `'max' => '9.1'` or `'9.1.4'` | Refuses every later patch (`9.1.5` > `9.1.4`, and on 8+ `9.1.0` > `9.1`). Only use a real ceiling with all segments high: `'9.1.999'`. |
| Key missing or malformed | Validator: the array is mandatory since v5.2.0; "invalid minimum or maximum PrestaShop versions" are rejected since v5.14.10. |

`min` must not be lower than what the code needs: `1.7.8.0` if it uses anything introduced in 1.7.8,
and the PHP floor must be consistent with it (a `min` of `1.7.0.0` with `require.php >=7.2.5` claims
shops the platform check will kill).

---

## 9. Licence headers

- Official modules are AFL-3.0 (core is OSL-3.0). Every source file carries a header containing the
  marker line `NOTICE OF LICENSE` `[native]`.
- Comment syntax per file type `[native]`: PHP / JS / CSS `/** … */`, Smarty `{** … *}`, Twig
  `{#** … *#}`.
- `prestashop/header-stamp` writes them:
  `vendor/bin/header-stamp --license=vendor/prestashop/header-stamp/assets/afl.txt --exclude=vendor,node_modules,tests,_dev`
  - default licence is **OSL** (`assets/osl3.txt`) — pass `--license` for a module, or your own
    licence text file for a commercial module;
  - without `--exclude` it rewrites `vendor/` and `node_modules/` too;
  - an existing header is recognised by `--header-discrimination-string` (default
    `NOTICE OF LICENSE`); a custom header without that string is not seen as a licence header —
    keep the marker line in your own licence text, or change the option;
  - default `--extensions` is `php,js,ts,css,scss,tpl,html.twig,json,vue`. The core command it was
    extracted from only touches `composer.json` / `package.json` among JSON files and overwrites
    their `author` and `license` fields (`src/PrestaShopBundle/Command/UpdateLicensesCommand.php`,
    1.7.8 / 8.1) — review a `--dry-run --display-report` first, or drop `json` from the list;
  - options can live in `.header-stamp-config.yml`.
- Third-party code keeps its own licence. Dependencies must be compatible with OSL / AFL: Apache,
  AFL, MIT, BSD, ISC, EUPL; CC-0 / CC-BY-SA for artwork (`[docs]` checklist). GPL-only libraries and
  unlicensed snippets are a rejection reason.

---

## 10. Tooling

### Coding standard: `prestashop/php-dev-tools` + PHP-CS-Fixer

| php-dev-tools | Status | PHP | Config file | Fixer |
|---|---|---|---|---|
| 3.x | security fixes only | ≥ 5.6 | `.php_cs.dist` | php-cs-fixer 2.x |
| 4.x | end of life | ≥ 7.2.5 | `.php-cs-fixer.dist.php` (after 4.1.0) | php-cs-fixer 3 config format |
| 5.x | latest | ≥ 7.2.5 | `.php-cs-fixer.dist.php` | php-cs-fixer ^3.2, to be required by the module itself |

`vendor/bin/prestashop-coding-standards cs-fixer:init` writes the config; official modules use
`[native]` ps_linklist:

```php
<?php
$config = new PrestaShop\CodingStandards\CsFixer\Config();
$config->setUsingCache(true)->getFinder()->in(__DIR__)->exclude('vendor');

return $config;
```

The rule set is `@Symfony` plus: `concat_space` one space, `cast_spaces` single, `yoda_style` off,
`phpdoc_align` left, `phpdoc_summary` off, `no_superfluous_phpdoc_tags` off, `protected_to_private`
off, `self_accessor` off, `visibility_required` for properties and methods only (class constants may
stay without a visibility keyword), `non_printable_character` on; risky rules allowed.

Two things the config does not tell you:

- `Config::getRules()` is overridden to return that literal array, so **`$config->setRules([...])`
  has no effect**. To change a rule, subclass and override `getRules()`:

```php
<?php
class MyModuleCsConfig extends PrestaShop\CodingStandards\CsFixer\Config
{
    public function getRules(): array
    {
        return array_merge(parent::getRules(), [
            // php-cs-fixer 3: keep trailing commas out of parameter lists (PHP 8.0-only syntax)
            'trailing_comma_in_multiline' => ['elements' => ['arrays']],
        ]);
    }
}
```

- `@Symfony` in current PHP-CS-Fixer lists `parameters` (and `match`) under
  `trailing_comma_in_multiline`. A trailing comma in a parameter list is a parse error before PHP
  8.0. Run the fixer on the lowest PHP you can (the official workflow runs it on **7.4** for a module
  whose floor is 7.2.5), pin the rule as above, and always lint on the floor PHP after fixing.

CI command: `vendor/bin/php-cs-fixer fix --dry-run --diff --using-cache=no`.

### Syntax lint on every supported PHP

```bash
find . -type f -name '*.php' ! -path './node_modules/*' -exec php -l -n {} \; \
  | (! grep -v "No syntax errors detected")
```

`[docs]` excludes `vendor/` and `tests/`; for the **built** tree keep `vendor/` in (minus dev
packages) on the floor PHP — a dependency with newer syntax is a fatal error on the shop, not in CI.
Official modules lint with `prestashop/github-action-php-lint/<version>` once per PHP version.

### PHPStan against each core version

- Module code only makes sense to PHPStan with the core loaded. `php-dev-tools` provides
  `phpstan/ps-module-extension.neon`: a bootstrap file (it needs the environment variable
  `_PS_ROOT_DIR_` pointing at a PrestaShop root), stubs for `Module` and `Tab`, and
  `dynamicConstantNames` `_PS_VERSION_`, `_PS_MODE_DEV_`, `_PS_MODE_DEMO_` (so
  `version_compare(_PS_VERSION_, …)` branches are not reported as always-true / dead code).
- `vendor/bin/prestashop-coding-standards phpstan:init` creates `tests/phpstan/phpstan.neon`; run
  `_PS_ROOT_DIR_=<prestashop-root> vendor/bin/phpstan analyse --configuration=tests/phpstan/phpstan.neon`.
- Analyse once per target core. Version-specific findings are the point (a method missing on one
  version). Keep one shared neon plus one small file per version that includes it
  (`phpstan-8.2.x.neon`, `phpstan-9.1.5.neon` in `ps_wirepayment` `[native]`), and set
  `reportUnmatchedIgnoredErrors: false` when the same ignore list serves several versions (`[docs]`).
- PHPStan takes the language level from the analysed project's Composer platform, not from the PHP
  binary. With `platform.php` at 7.x, analysis against a 9.x core "fails to parse the core classes
  the module inherits from" — set `parameters.phpVersion: 80100` in the 9.x neon (`ps_wirepayment`
  `[native]`).
- The official action runs the **core's** `vendor/bin/phpstan`. Dev versions locked by each core:

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `phpstan/phpstan` | 0.12.80 | 1.9.14 | 1.12.12 |
| `friendsofphp/php-cs-fixer` | 2.17.2 | 3.4.0 | 3.54.0 |
| `phpunit/phpunit` | 7.5.20 | 8.5.26 | 10.5.63 |

  One neon file must therefore stay valid for PHPStan 0.12 through 1.12 if you follow that route, and
  unit tests written for PHPUnit 10 do not run inside a 1.7.8 core checkout.
- Level 5 is what official modules and the validator use (validator v5.12.0 "Raises the PHPStan
  level to 5").
- Constants defined only by an installed shop (`_THEME_NAME_`, `__PS_BASE_URI__`) are supplied in CI
  through a tiny `auto_prepend_file` (`tests/php/phpstan/prepend-constants.php` `[native]`).
- `prestashop/phpstan-prestashop` is a different package: four core-contribution rules
  (constant visibility, strict types, type hints and return types on new code). It is not what
  official module CI loads; do not confuse it with `ps-module-extension.neon`.

---

## 11. CI and release build used by official modules

`[native]` `PrestaShop/ps_wirepayment`, `PrestaShop/ps_linklist` (`.github/workflows/`), shared
actions in the `PrestaShop/.github` repository.

`php.yml` — on push and pull request:

| Job | What runs |
|---|---|
| Syntax | `prestashop/github-action-php-lint/<v>@master`, one step per PHP version of the supported range (7.2 … 8.5 for ps_wirepayment) |
| Coding standard | `PrestaShop/.github/.github/actions/php-ci/php-cs@master` with `php-version` = a low supported PHP: `composer install`, then `php-cs-fixer fix --dry-run --diff --using-cache=no` |
| PHPStan matrix | `PrestaShop/.github/.github/actions/php-ci/phpstan@master`, matrix `presta_version` × `php_version` (8.2.x × 7.2 / 8.1; 9.0.3 × 8.1 / 8.4; 9.1.5, 9.2.x, develop × 8.1 / 8.5), `phpstan-level: '5'`, `phpstan-config: tests/php/phpstan/phpstan-<presta_version>.neon` |

What the PHPStan action does: checks out `PrestaShop/PrestaShop` at the given ref, `composer install`
in it, copies the module into `modules/<name>`, installs the module's dev dependencies, writes a
neon that includes `ps-module-extension.neon`, an injected `phpVersion` derived from the matrix PHP
(clamped to what that PHPStan supports) and finally the module's own neon, sets `_PS_ROOT_DIR_`, and
analyses `<name>.php`, `controllers/`, `src/`, `upgrade/`, `classes/` (those that exist) with
`--error-format=github`.

`build-release.yml` — reusable workflow `PrestaShop/.github/.github/workflows/build-release.yml@master`:

1. `composer install --no-dev -o`
2. optional `make <rule>` (front build, scoping)
3. `PrestaShopCorp/github-action-clean-before-deploy`: removes `.php_cs.*`, `composer.*`,
   `.gitignore`, `deploy.sh`, `.editorconfig`, `.git`, `_dev`, `tests`, `docker-compose.yml`,
   `Makefile`, `.github`, `cloudbuild.yaml`, `.travis.yml`
4. `composer global require prestashop/autoindex`, then `autoindex [--exclude=<folders>]`
5. upload as artifact (hidden files only with `include_hidden_files: true`)
6. on push to `main` / `master`: release-drafter draft, then `zip -r <name>.zip <name>` attached to
   the draft release

Note what that clean list does **not** remove: `.php-cs-fixer.dist.php` (several native modules
bundled with 8.1.6 and 9.1.4 still carry it), `phpstan*.neon`, `node_modules`, `README` files.
Copy the idea, extend the list.

A local equivalent (no CI needed), run from the module's parent directory:

```bash
NAME=mymodule
rm -rf build && mkdir -p build
rsync -a "$NAME/" "build/$NAME/" \
  --exclude .git --exclude .github --exclude node_modules --exclude _dev --exclude tests \
  --exclude vendor --exclude 'config_*.xml' --exclude '.php-cs-fixer*' --exclude 'phpstan*' \
  --exclude Makefile --exclude docker-compose.yml --exclude '.DS_Store' --exclude '*.log'
( cd "build/$NAME" \
  && composer install --no-dev --optimize-autoloader --classmap-authoritative --no-interaction \
  && composer check-platform-reqs --no-dev )
autoindex prestashop:add:index "build/$NAME"        # prestashop/autoindex, installed as a dev tool
( cd build && rm -f "$NAME.zip" && zip -rq "$NAME.zip" "$NAME" -x '*/.DS_Store' '*/__MACOSX/*' )
unzip -Z1 "build/$NAME.zip" | grep -cx "$NAME/$NAME.php"   # must print 1
```

psm does this with `ps-release-zip.py` (psm-validate, `references/release-zip.md`): it builds from the
last commit, checks the content and installs the ZIP in every target version.

Then verify the artifact, not the working copy: unzip it into a clean shop of each target version and
install from there → [[flashlight]].

---

## 12. Marketplace technical review

### Automated: validator.prestashop.com

Rule groups are listed in [[validator-rules]]. Changelog entries that matter for packaging, beyond
that list (`[docs]` validator changelog; newest entry at the time of writing is v5.14.13, 2026-12-22):

| Since | Check |
|---|---|
| v2.5.3 | a readme file exists |
| v2.6.0 | text files are UTF-8; forbidden files / folders; translations use single quotes; `copy()` usage |
| v2.7.5 | BOM markers; `Thumbs.db`; `passthru`, `shell_exec` and similar |
| v2.8.0 / v2.9.0 | `config.xml` attributes compared with the main class; `config.xml` parse errors |
| v2.10.0 | `install()` and `uninstall()` must return a value; `CREATE TABLE` / `DROP TABLE` need `IF NOT EXISTS` / `IF EXISTS` |
| v2.17.2 | module sits in exactly one sub-folder of the archive |
| v4.2.0 | Composer users must set `prepend-autoloader: false` |
| v5.0.0 | login through a PrestaShop account (v5.14.8 also mentions API-key authentication) |
| v5.1.3, v5.2.2 | `vendor/` excluded from the checks |
| v5.2.0 | `ps_versions_compliancy` mandatory; `index.php` presence; HTML inside PHP; `serialize`; Smarty escaping; htaccess; `_PS_VERSION_` conditions; English comments |
| v5.3.0 | `upgrade/` folder skipped by the `serialize` check |
| v5.8.0 | `eval` |
| v5.11.0 – v5.13.0 | PrestaShop 9 dependency removals; removed hooks; PHPStan level 5; deleted Smarty variables and configuration keys; outdated jQuery |
| v5.13.1 | PrestaShopBundle Security annotation downgraded to a warning |
| v5.14.0 / v5.14.1 | 9.1 checks (hard-coded theme names, `displaySearch`, `displayOrderDetail`); unescaped Smarty variables become **errors** |
| v5.14.8 | a main class that extends an intermediate parent class is recognised, including its mandatory properties; non-PHP and vendor files no longer analysed when looking for the main class |
| v5.14.10 | invalid `min` / `max` PrestaShop versions are rejected; blank values no longer erase the range |
| v5.14.12 | no more false "Mandatory use of PaymentOption not found" for payment modules targeting newer versions |

The validator recognising an intermediate parent class does not make that layout safe at runtime:
the 9.1 static parser needs the constructor in the main file ([[module-lifecycle]] T9).

### Manual: the validation checklist

`[docs]` — the checklist page exists only in the 1.7 documentation tree
(`/1.7/modules/sell/techvalidation-checklist/`); the good-practices page (DOs and DON'Ts) exists for 9.
The items of both, grouped by where they bite. Checklist items are "manually checked by the modules
team"; the last two bullets under *Code* and the last under *Behaviour* come from the good-practices
page.

**Structure and packaging**
- one module per archive; expected file structure; `index.php` in each folder;
- no empty files, no generated files (logs, PDFs, exports);
- documentation in `docs/`;
- zip "totally self-sufficient": nothing downloaded after installation, no external assets (CDN
  scripts, remote fonts, remote images).

**Code**
- every SQL variable cast or escaped (`(int)`, `pSQL()`); → [[security]]
- no `serialize()` / `unserialize()` (use JSON);
- no HTML in PHP — templates only; → [[front-office]], [[back-office]]
- code and source strings in English;
- configuration keys, tables, non-namespaced classes, Smarty variables and CSS classes prefixed with
  the module name;
- AJAX and cron in controllers, protected by a token created at install;
- hook code runs only where needed (filter by controller in hooks called on every page);
- no debug statements (`var_dump`, `dump`, `console.log`), no commented-out code;
- no obfuscated code, no global variables;
- overrides "permitted", but "2 / 3 max" and nothing dangerous.

**Behaviour**
- no PHP error, warning **or notice** with debug mode on ("Validation teams always have this mode
  enabled and if an alert is raised then the module will be rejected");
- core tables are not altered — add your own table with a foreign key instead;
- core files and other modules' files are not modified;
- files written under `var/`, not in the module folder;
- iframes only towards highly secured sites, justified to the reviewer;
- no links to external support platforms or personal contact details — support goes through the
  marketplace;
- uninstall removes what the module created (configuration, tables, tabs).

**Payment modules, in addition** → [[payment-modules]]
- the `id_cart` is re-checked before an order is created;
- when the order is created after the gateway answers, the amount passed to `validateOrder()` comes
  from the gateway, not from `Cart::getOrderTotal()`;
- gateway callbacks are authenticated by a signature or token.

---

## Traps

- **T1 — Zip built from inside the module folder, or downloaded from a git host.** Files at archive
  root or a `repo-branch/` wrapper. 1.7.8 rejects it; 8.1 / 9.1 reject the wrapper, but a zip with
  the module folder *plus* loose root files is accepted and the loose files are written into
  `modules/`. Always zip the parent-level folder (§1).
- **T2 — "It works on my shop" because old files are still there.** Uploading never deletes. A fresh
  install of the zip fails on a class or template that only exists in your working copy or from a
  previous version. Test the artifact on an empty `modules/<name>` (§11).
- **T3 — `require.php` or a dependency above the shop's PHP.** Composer's `platform_check.php` exits
  the process with code 104 the moment `vendor/autoload.php` is included — and core includes it on
  every legacy container build once the module is active (1.7.8, 8.1) or installed (9.1). The whole shop goes blank,
  including the back office needed to uninstall. Keep the floor honest, run
  `composer check-platform-reqs` in the build, or disable the check and refuse in `install()` (§6).
- **T4 — Build machine PHP leaks into `vendor/`.** No `config.platform.php` → Composer on PHP 8.3
  installs releases that need 8.x; they parse-error on a 7.4 shop. All three; worst on 1.7.8.
- **T5 — Bundling a library the core also has.** With `prepend-autoloader: false` your copy is dead
  code wherever the core ships the same class; with `true` you break the core. Guzzle (5 / 7 / none),
  `psr/log` (1 / 1 / 3), `monolog` (1 / 1 / 2), Twig (1 / 3 / 3) are the usual victims (§5 table).
  Scope, adapt, or write to the common API.
- **T6 — Dot-files vanish in CI.** The official build action only keeps hidden files when
  `include_hidden_files` is set; a module-level `.htaccess` (or `.env.dist`) silently disappears from
  the release zip otherwise. Check the artifact listing for every dot-file you rely on.
- **T7 — Stand-alone PHP endpoints.** Executed on 1.7.8 / 8.1, 403 on 9.1 / Apache
  (`modules/.htaccess`), rejected by review on every version. Same for browser-fetched `.json` /
  `.txt` inside the module on 9.1 (§4).
- **T8 — Logs and exports in the module folder.** Publicly downloadable on 1.7.8 / 8.1 (only `.tpl`,
  plus `.twig` / `config*.xml` on 8.1, are denied), and they end up in the next zip built from that
  folder. Write under `var/`.
- **T9 — `classmap-authoritative` in development.** A new class is "not found" until the autoloader
  is dumped again; easy to misread as a namespace bug. And a class file deleted from the sources but
  still on the shop (T2) keeps working there while failing on fresh installs.
- **T10 — Copying a native module's layout.** No `vendor/`, yet namespaced classes work — because
  the core's Composer autoloader carries them. Not true for any module installed from a zip (§5).
- **T11 — `setRules()` on the PrestaShop CS config.** Ignored (`getRules()` is hard-coded). People
  "disable" a rule, see no change, and conclude the tool is broken (§10).
- **T12 — Fixer output that only parses on PHP 8.** Trailing commas in parameter lists are part of
  the current `@Symfony` set; whether a given fixer release applies them depends on its version and
  on the PHP it runs on (not verified here). The CS job can be green while the 7.x lint job — or the
  shop — is not. Pin the rule and lint on the floor PHP (§10).
- **T13 — header-stamp with defaults.** Stamps OSL instead of AFL, walks `vendor/` and
  `node_modules/`, and may rewrite `author` / `license` in `composer.json` / `package.json` (§9).
- **T14 — Shipped `config.xml` out of date.** Validator mismatch error, wrong version in legacy
  listings, and on 9.1 a wrong upgrade decision when the static parser falls back to it. Regenerate
  or leave it out ([[module-lifecycle]] §13).
- **T15 — Version string with a suffix or more than 8 characters.** Truncated in `ps_module`, the
  shop then offers the same upgrade forever ([[module-lifecycle]] T8).
- **T16 — `index.php` inside `src/Entity` sub-folders, or inside a Symfony service wildcard.** Core
  only shields `src/Entity/index.php` itself (§3).
- **T17 — PHPStan green on one core only.** Run against 9.x, a call to a method that does not exist
  on 1.7.8 passes; run against 1.7.8, a call to something removed in 9 passes. One run per target, and
  remember each core brings its own PHPStan major (§10).
- **T18 — Notices are rejections.** Reviewers run debug mode; an undefined index in a hook that only
  fires with an empty cart is enough. Test every target with `_PS_MODE_DEV_` on, including PHP 8.x
  where many notices became warnings → [[debugging-tooling]].
- **T19 — README / CHANGELOG as a public page.** `.md` files in `modules/` are served on all three
  versions. No credentials, no internal URLs, no customer names.
- **T20 — Inferring packaging rules from a shop's `modules/` folder.** Seven native modules bundled
  with 1.7.8.11 carry a `README.md` / `Readme.md`, none of those bundled with 8.1.6 or 9.1.4 do, and
  none there has a `composer.json` — they arrive as Composer packages of the core, not as marketplace
  zips. The validator still expects a readme in yours.

---

## Tips and tricks

- **Diff the zip listing between releases.** `unzip -Z1 new.zip | sort > new.txt` and compare with
  the previous release: every line that disappeared is a file that stays on shops forever and may
  need deleting in the upgrade script; every unexpected new line is a leak (dot-file, log, test).
- **Clean leftovers in the upgrade script with a fixed list**, never a recursive delete of a folder
  (the shop owner may have put files there):

```php
function upgrade_module_1_4_0($module)
{
    $obsolete = ['classes/OldHelper.php', 'views/templates/hook/old.tpl'];
    foreach ($obsolete as $relative) {
        $file = _PS_MODULE_DIR_ . $module->name . '/' . $relative;
        if (is_file($file)) {
            @unlink($file);
        }
    }

    return true;
}
```

- **Keep dev tools out of the module's `composer.json` when the floor is PHP 7.1.** Put
  `php-dev-tools`, `php-cs-fixer`, `phpstan`, `autoindex`, `header-stamp` in a second manifest
  (`tools/composer.json`) or install them globally in CI, so the runtime `platform.php` can stay at
  7.1.3 without blocking tool upgrades. `[docs]` suggests the same global-install workaround for
  PHPStan.
- **Let the build prove the floor.** In the build container run `php -l` over the final tree
  (including `vendor/`) with the floor PHP *and* with the newest supported PHP — 8.x deprecations
  that became fatal (removed functions, signature mismatches) only show there.
- **`composer check-platform-reqs --no-dev`** in the build catches a dependency that raised its PHP
  requirement in a minor release.
- **Prefer no dependency to a scoped dependency.** For an HTTP call, a UUID or a JWT check, forty
  lines of own code avoid the whole §5 table. When the core offers a stable helper on all three
  versions, use it → [[cross-version-patterns]].
- **Authoritative classmap also hides dev files.** Tests or fixtures accidentally left in `src/` do
  not get autoloaded on the shop if they were excluded before the dump — but they are still in the
  zip. Exclude by path in the build, not by autoload.
- **Name the artifact `<name>.zip`, put the version in the release, not in the file's top folder.**
  `mymodule-1.4.0/` as top folder is an invalid module archive on every version.
- **Regenerate `config.xml` by loading the module list once on a dev shop after the version bump**,
  then copy it into the release, or delete it from the build and let each shop generate its own.
- **Run the official clean list plus your own**: add `.php-cs-fixer.dist.php`, `phpstan*.neon`,
  `scoper.inc.php`, `package.json`, `package-lock.json`, `webpack.config.js`, source `scss` / `ts`
  folders if the compiled assets are committed elsewhere.
- **Reproduce the reviewer's PHPStan locally** by pointing `_PS_ROOT_DIR_` at a full checkout of each
  target (with its `vendor/`), using that core's `vendor/bin/phpstan`.
- **A version-specific finding you must keep** (a call guarded by `method_exists` or a
  `version_compare`) belongs in the per-version neon `ignoreErrors`, with the guard visible in code —
  not in a blanket `@phpstan-ignore` that hides it on the other versions too.
- **Order of the build steps:** header-stamp on the sources (it is a dev tool and needs the dev
  `vendor/`) → clean copy → `composer install --no-dev` → scoping, if any → autoloader dump →
  autoindex → zip. autoindex last, because every earlier step can create folders.

---

## Pre-release checklist

- [ ] Version bumped: main-file literal (≤ 8 chars, digits and dots), `config.xml` regenerated or
      absent, changelog entry, upgrade script named for the same version if anything persistent
      changed.
- [ ] `ps_versions_compliancy` set before `parent::__construct()`, `min` consistent with the PHP
      floor, `max` not a short literal.
- [ ] `composer.json`: `prepend-autoloader: false`, `platform.php` = floor, no dev package in
      `require`.
- [ ] Build from a clean copy: `composer install --no-dev -o -a`, platform requirements checked.
- [ ] No library from the §5 table bundled unscoped unless its API use is valid on all three cores.
- [ ] `php -l` clean on the built tree with the floor PHP and the newest supported PHP.
- [ ] php-cs-fixer dry run clean; PHPStan level 5 clean against each target core.
- [ ] Licence headers stamped (correct licence, `vendor/` excluded); third-party licences compatible.
- [ ] `index.php` generated last; none inside `src/Entity/` sub-folders or unexcluded service
      wildcards.
- [ ] Zip listing reviewed: one top folder = module name, `<name>/<name>.php` present, `logo.png`
      present, no dot-file missing that is needed, nothing from the "must not" list.
- [ ] No stand-alone PHP endpoint, no browser-fetched `.json` / `.txt` in the module folder, no
      runtime file written into it.
- [ ] Artifact installed from the back-office uploader on clean 1.7.8, 8.1 and 9.1 shops with debug
      mode on: install, configure, front-office pass, disable / enable, reset, uninstall — zero
      notices → [[flashlight]], [[module-lifecycle]] checklist.
- [ ] Upgrade path tested from the previous public release, not only fresh install.
- [ ] Validator run on the exact zip that will be submitted.

---

## Sources

- https://devdocs.prestashop-project.org/9/modules/creation/module-file-structure/ — module naming, zip sub-folder, logo size, generated `config.xml` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/composer/ — `prestashop-module` type, `prepend-autoloader`, `dump-autoload -o --no-dev` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/good-practices/ — prefixes, `IF (NOT) EXISTS`, overrides limit, `var/` storage, `extension_loaded` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/1.7/modules/sell/techvalidation-checklist/ — manual review checklist, licence list, payment rules (page absent from the 8 and 9 trees) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/testing/basic-checks/ and `/advanced-checks/` — lint command, PHPStan setup, `_PS_ROOT_DIR_` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/basics/installation/system-requirements/ (and the `/8/`, `/1.7/` pages) — PHP compatibility charts, memory limit — accessed 2026-12-23
- https://validator.prestashop.com/changelog — validator checks by version, v2.5.3 to v5.14.13 — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (`composer.json`, `composer.lock` at tags 1.7.8.11, 8.1.6, 9.1.4) — core PHP floor, platform, locked library and dev-tool versions, native modules as core packages — accessed 2026-12-23
- https://github.com/PrestaShop/ps_wirepayment and https://github.com/PrestaShop/ps_linklist — `composer.json`, `.php-cs-fixer.dist.php`, `.github/workflows/php.yml`, `build-release.yml`, release-drafter config, per-version PHPStan neon — accessed 2026-12-23
- https://github.com/PrestaShop/.github — shared `php-cs`, `phpstan`, `build-module-artifact` actions and `build-release.yml` workflow — accessed 2026-12-23
- https://github.com/PrestaShopCorp/github-action-clean-before-deploy — list of files removed before packaging — accessed 2026-12-23
- https://github.com/PrestaShop/php-dev-tools — version table, `Config` rule set, `ps-module-extension.neon`, init commands — accessed 2026-12-23
- https://github.com/PrestaShopCorp/header-stamp and https://github.com/PrestaShopCorp/autoindex — options and defaults — accessed 2026-12-23
- https://github.com/PrestaShop/phpstan-prestashop — rule list (core-oriented extension) — accessed 2026-12-23
- https://github.com/PrestaShopCorp/ps_accounts — `scoper.inc.php`, Makefile scoping and version targets, prefixed PSR-4 map — accessed 2026-12-23
- https://github.com/PHP-CS-Fixer/PHP-CS-Fixer (`src/RuleSet/Sets/SymfonySet.php`) — `trailing_comma_in_multiline` elements in `@Symfony` — accessed 2026-12-23
- https://getcomposer.org/doc/06-config.md and https://getcomposer.org/doc/07-runtime.md — `prepend-autoloader`, `classmap-authoritative`, `platform`, platform check (exit code 104) — accessed 2026-12-23
- https://github.com/humbug/php-scoper — re-dump autoloader after prefixing, listed limitations — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
