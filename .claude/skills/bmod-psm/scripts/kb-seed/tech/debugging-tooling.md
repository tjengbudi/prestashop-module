# Debugging and tooling (1.7.8 / 8.1 / 9.1)

Answers "why does my module misbehave and how do I prove it": debug switches, where errors land, profilers,
template/SQL debugging, which cache to clear after which change, console commands, a symptom → cause table, and
test tooling. Neighbours: [[flashlight]] (Docker harness details), [[performance]] (caching design),
[[services-di]] / [[symfony-modern]] (containers), [[translations]], [[mail]], [[tips-tricks]] (short tips).

Evidence tags: `[core]` = read in the three source trees (path given), `[core-gh]` = read in the same three git
tags of `PrestaShop/PrestaShop` for files outside `classes/ config/ controllers/ src/` (`bin/console`, `app/`,
`index.php`, `admin-dev/index.php`, `tools/profiling/`), `[docs]` = documentation only, `[native]` = native module.

## 1. Two debug systems that are easy to confuse

| Layer | Switch | What it controls |
|---|---|---|
| Legacy dev mode | constant `_PS_MODE_DEV_` | `display_errors`, `error_reporting`, `_PS_DEBUG_SQL_`, `_PS_ENV_`, Smarty dev class, legacy exception page, strict checks in `Hook`/widgets |
| Symfony kernel | kernel environment + debug flag | which container/cache dir is used, Debug/WebProfiler bundles, monolog handlers |

On a web request both are driven by the same constant: `new AppKernel(_PS_ENV_, _PS_MODE_DEV_)` (1.7.8, 8.1) /
`new AdminKernel(_PS_ENV_, _PS_MODE_DEV_)` (9.1) in `admin-dev/index.php` `[core-gh]`, and `_PS_ENV_` is
`_PS_MODE_DEV_ ? 'dev' : 'prod'` (`test` when `_PS_IN_TEST_` or `--env test`) `[core] config/defines.inc.php`.
There is no `APP_ENV` / `APP_DEBUG` handling on any of the three versions.

On the **command line they diverge**: `bin/console` takes `--env`/`-e`, else `SYMFONY_ENV`, else **`dev`**, and
debug is on unless `--no-debug`, `SYMFONY_DEBUG=0` or env `prod` `[core-gh] bin/console` — regardless of
`_PS_MODE_DEV_`. The legacy constants (`_PS_ENV_`, `_PS_CACHE_DIR_`) still follow `_PS_MODE_DEV_` (only
`--env test` is sniffed from `$argv`). What a bare `bin/console cache:clear` does on a shop in production mode:

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Kernel cache dir | `AppKernel::getCacheDir()` returns `_PS_CACHE_DIR_` → follows `_PS_MODE_DEV_`, **not** `--env` | Symfony default `var/cache/<kernel env>` | `var/cache/<kernel env>/<app-id>` |
| Bare `cache:clear` (env `dev`) | empties `var/cache/prod` and warms a *dev* container inside it; the site rebuilds its prod container on the next hit | clears `var/cache/dev`; the site keeps its stale `var/cache/prod` | clears `var/cache/dev/admin`; the site keeps its stale `var/cache/prod/*` |

`[core-gh] app/AppKernel.php`. Always pass `-e prod --no-debug` when the shop is not in dev mode; on 8.1/9.1 it is
the difference between clearing the right cache and clearing nothing useful.

### Where the constants are set

| Constant | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `_PS_MODE_DEV_` | `config/defines.inc.php`, guarded by `if (!defined(...))` | same | same |
| pre-define file | `config/defines_custom.inc.php` is included **before** `defines.inc.php` when it exists | same | same |
| `_PS_DEBUG_SQL_` | derived: `true` iff `_PS_MODE_DEV_ === true`; not independently settable | same | same |
| `_PS_DEBUG_PROFILING_` | guarded define, default `false` | same | same |
| `_PS_DISPLAY_COMPATIBILITY_WARNING_` | **unguarded** `define(..., false)` — edit the file; pre-defining it raises "already defined" | guarded — settable in `defines_custom.inc.php` | guarded |
| `_PS_DISPLAY_ONLY_ERRORS_` | absent | absent | guarded, default `false`; when not `false` removes `E_WARNING`/`E_NOTICE` from dev-mode reporting |
| `error_reporting` in dev mode | `E_ALL \| E_STRICT` minus deprecations unless compat warning is on | same | `E_ALL` minus deprecations unless compat warning is on |

`[core] config/defines.inc.php`, `config/config.inc.php` (first lines).

`_PS_MODE_DEV_ === true` is compared strictly in `defines.inc.php`: a truthy non-boolean (`1`, `'true'`) leaves
`display_errors` off and `_PS_DEBUG_SQL_` false while `_PS_ENV_` becomes `dev`. Define it as a real boolean.

### What the BO toggle rewrites

*Advanced Parameters > Performance > Debug mode* calls `PrestaShop\PrestaShop\Adapter\Debug\DebugMode`, which
regex-replaces the literal `define('_PS_MODE_DEV_', <value>);` — first in `config/defines_custom.inc.php` if that
file is readable **and contains the define**, else in `config/defines.inc.php` — then `opcache_invalidate()`s the
file `[core] src/Adapter/Debug/DebugMode.php`. Consequences:
- the web user needs write access to the file, otherwise the page reports "Could not write to file";
- a define written in another shape (double quotes, `const`, computed elsewhere) is "not found";
- with `opcache.validate_timestamps=0` a manual edit is invisible until opcache is reset — the BO toggle is not.

| BO field (Performance > Debug mode) | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Disable non PrestaShop modules (`PS_DISABLE_NON_NATIVE_MODULE`) | yes | field removed, **flag still honoured by `Hook::exec`** | same as 8.1 |
| Disable all overrides (`PS_DISABLE_OVERRIDES`) | yes — class index rebuilt without `override/` | field present; see trap T3 | same as 8.1 |
| Debug mode | yes | yes | yes |
| Debug cookie name / value | no | no | yes — writes `define('_PS_MODE_DEV_', isset($_COOKIE['n']) && $_COOKIE['n'] === 'v');` so only your browser is in dev mode |
| Debug profiler (`_PS_DEBUG_PROFILING_`) | no (edit the file) | yes (`Adapter\Debug\DebugProfiling`) | yes |

`[core] src/PrestaShopBundle/Form/Admin/**/Performance/DebugModeType.php`, `src/Adapter/Debug/*`.

CLI equivalent: `bin/console prestashop:debug [on|off]` exists on 8.1 and 9.1, not on 1.7.8 `[core]
src/PrestaShopBundle/Command/DebugCommand.php`. On 1.7.8 edit the file (flashlight: `DEBUG_MODE=true`, which does
the same `sed` once at first init `[docs]` → [[flashlight]]).

### `.env` (9.1 only)

9.1 loads `<root>/.env` with Symfony Dotenv in `index.php`, `admin-dev/index.php`, `bin/console` `[core-gh]`. The
shipped file holds only `PS_FF_FRONT_CONTAINER_V2=false`, `PS_TRUSTED_PROXIES=` and `PS_FF_DEFAULT_THEME=…`;
`PS_FF_<FLAG>=true` forces a feature flag `[core] src/Core/FeatureFlag/FeatureFlagSettings.php`. There is no
`.env` on 1.7.8 / 8.1. Environment variables read on all three: `PS_LOG_OUTPUT` (log path), `DISABLE_DEBUG_TOOLBAR`
(any non-empty value hides the web debug toolbar), `SYMFONY_ENV` / `SYMFONY_DEBUG` (console only), `_TOKEN_=disabled`
(turns off BO URL tokens, dev only) `[core-gh] app/config/config.yml`, `app/config/set_parameters.php`; `[core]
src/Core/Feature/TokenInUrls.php`. 8.1 and 9.1 add `PS_LOG_MAX_FILES` (default 30).

## 2. Where errors go

| Source | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Symfony/monolog file | `var/logs/<env>.log` (single stream) | `var/logs/<env>-YYYY-MM-DD.log` (rotating, 30 files) | same as 8.1; one file per env shared by the admin, admin-api and front kernels |
| monolog level, prod | `fingers_crossed`: nothing is written until a record ≥ `error` arrives, then the buffered records are flushed | same | same |
| monolog level, dev | `debug`, all channels except `event` | same | same |
| Legacy `PrestaShopException::displayMessage()` | `var/logs/YYYYMMDD_exception.log` | same | same |
| Channel `app` ≥ warning | also copied to the DB log (`prestashop.handler.log` → `LegacyLogger` → `PrestaShopLogger::addLog`) | same | same |
| PHP fatal / uncaught `Error` outside those paths | PHP `error_log` (web server / FPM log); white page when `display_errors` is off | same | same |

`[core-gh] app/config/config*.yml`; `[core] classes/exception/PrestaShopException.php`,
`src/PrestaShopBundle/Service/Log/LogHandler.php`.

Only `PrestaShopException` (and children) thrown through `Dispatcher::dispatch()` or `Shop::initialize()` get the
legacy treatment: HTTP 500, the trace page in dev mode, the static `error500.html` in prod, and the
`_exception.log` line `[core] classes/Dispatcher.php`. A PHP `Error` (`TypeError`, undefined method, …) is not
caught there.

In **legacy back-office controllers with dev mode on**, warnings and notices are not echoed: `Controller::init()`
installs `Controller::myErrorHandler`, which collects them into `Controller::$php_errors` (rendered as a block at
the bottom of the page) and returns `true`, so they do **not** reach the PHP error log `[core]
classes/controller/Controller.php`. Look at the page footer, not at the log.

### `PrestaShopLogger::addLog()` (BO: Advanced Parameters > Logs, table `ps_log`)

```php
PrestaShopLogger::addLog($message, $severity = 1, $errorCode = null,
    $objectType = null, $objectId = null, $allowDuplicate = false, $idEmployee = null);
```

| Point | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Severities | 1 informative, 2 warning, 3 error, 4 major | same | adds `LOG_SEVERITY_LEVEL_DEBUG = 0` |
| Minimum level stored | none | none | `PS_MIN_LOGGER_LEVEL_IN_DB` (default 1): lower severities return `false` silently |
| `$message` | passed through `pSQL()` **and** escaped again on insert → visible backslashes before quotes | stored as is | stored as is, size-limited |
| `$objectType` validator | `isName` — **digits, `_`, `:` and similar are rejected**, the insert throws `PrestaShopException` | `isValidObjectClassName` (PHP class-name shape) | same as 8.1 |
| `$objectType` stored when `$objectId` empty | no (both required) | yes | yes |

`[core] classes/PrestaShopLogger.php`, `classes/Validate.php`. Identical on all three:
- **De-duplication.** Unless `$allowDuplicate` is `true`, a row with the same message + severity + error code +
  object + shop + language that already exists **anywhere in the table** makes `addLog()` return `false`. The
  second identical message is never stored — not today, not next month.
- **Mail alerts.** `sendByMail()` runs *before* the duplicate check for every call whose severity ≥
  `PS_LOGS_BY_EMAIL`: a logged loop mails the merchant once per iteration.
- It needs a loaded context (`$context->language`, shop); on 1.7.8 a missing language raises a notice in CLI.

Safe call on all three (class-name-shaped object type, duplicate allowed, variable data in the message):

```php
PrestaShopLogger::addLog('[mymodule] sync failed: ' . $reason, 3, null, 'Mymodule', (int) $this->id, true);
```

### File logging from a module

- Any container: service `logger` (monolog) — public alias on 8.1/9.1 `[core-gh] app/config/config.yml`; on 1.7.8
  it is the Symfony 3.4 default `[docs]`. Not present in the light front container → [[services-di]].
- Legacy, works everywhere: `FileLogger` `[core] classes/log/FileLogger.php`:

```php
$logger = new FileLogger(0);                 // 0 = DEBUG; the default level 1 drops logDebug()
$logger->setFilename(_PS_ROOT_DIR_ . '/var/logs/mymodule-' . date('Ymd') . '.log');
$logger->logError('message');
```

`setFilename()` calls `die()` when the directory is not writable — guard with `is_writable()` first.

## 3. White page / HTTP 500 playbook

1. **Reproduce with dev mode on** (BO toggle, `prestashop:debug on`, or the file). If the BO itself is dead, edit
   `config/defines.inc.php` by hand `[docs]`. On 9.1 prefer the debug cookie so customers keep the prod page.
2. Still white? It is a compile-time fatal or `display_errors` is forced off by the host: read the PHP error log,
   then `var/logs/<env>*.log`, then `var/logs/YYYYMMDD_exception.log`.
3. Lint: `php -l modules/<m>/<m>.php` with the **oldest** PHP you support — a syntax the old parser rejects kills
   every page that executes one of the module's hooks, because the main file is included to build the instance.
4. Suspect a stale container or autoloader: delete `var/cache/<env>` (section 6). "Class … does not exist",
   "Cannot autowire", "You have requested a non-existent service" right after a deploy are cache symptoms first.
5. Bisect: BO *Module Manager* > disable, or without BO `bin/console prestashop:module disable <m> -e prod`, or as a
   last resort delete the module's row in `ps_module_shop` (it is then skipped by `Hook::exec`, table row 2).
6. On 1.7.8, *Disable non PrestaShop modules* + *Disable all overrides* isolate third-party code in two clicks.
   On 8.1/9.1 the first switch has no UI but the configuration key still works:
   `bin/console prestashop:config set PS_DISABLE_NON_NATIVE_MODULE --value 1` (remember to set it back to 0).
7. A blank **module configuration page** with HTTP 200 is usually `getContent()` returning nothing (see table).

## 4. Profilers

### Legacy profiler (`_PS_DEBUG_PROFILING_`)

Enable: 8.1/9.1 BO *Debug profiler* switch; 1.7.8 set the define to `true` in `config/defines.inc.php` (or
pre-define it in `defines_custom.inc.php`). `config.inc.php` then includes `tools/profiling/{Profiler,Controller,
ObjectModel,Db,Hook,Module,Tools}.php`, which **declare the final class names** (`class Controller extends
ControllerCore`, …) `[core] config/config.inc.php`, `[core-gh] tools/profiling/`.

It appends a report to every legacy page (FO and legacy BO); on 9.1 the same data is also a "Legacy" panel of the
Symfony profiler `[core] src/PrestaShopBundle/DataCollector/LegacyCollector.php`. Content `[core-gh]
tools/profiling/Profiler.php`:
- summary: load time, SQL time, number of queries, peak memory, included files and their size, global vars size;
- run timeline stamped per controller phase: `config`, `__construct`, `init`, `checkAccess`, `setMedia`,
  `postProcess`, `initHeader`, `initContent`, `initFooter`, `display`;
- **hooks**: time and memory per hook, and per module inside each hook; **modules**: totals per module;
- **SQL**: every query with duration, `EXPLAIN` row estimate, *filesort* and suspicious *GROUP BY* flags, and the
  caller `file:line` with its stack — this is how you attribute a query to a module file;
- **doubles**: identical queries executed more than once; table stress; `ObjectModel` instances; included files.

Trap: because those six class names are taken by the profiler, a shop-level `override/classes/{Controller,
ObjectModel,Db,Hook,Module,Tools}.php` is never loaded while profiling is on — behaviour can differ from normal
mode. Redirects are intercepted and shown as a link page. Never leave it on: it runs `EXPLAIN` for every SELECT.

### Symfony web debug toolbar / profiler

Registered when the kernel env is `dev` or `test` (`DebugBundle`, `WebProfilerBundle`) — i.e. on the web, when
`_PS_MODE_DEV_` is true `[core-gh] app/AppKernel.php`. Hide with parameter `use_debug_toolbar: false` or env
`DISABLE_DEBUG_TOOLBAR=1`.

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Pages with toolbar | Symfony BO pages only; legacy BO pages are served by `Dispatcher` after a `NotFoundHttpException` | same | every BO page — `admin-dev/index.php` has no legacy fallback, legacy controllers run inside the kernel |
| PrestaShop panels | Hooks, CQRS commands/queries | same (+ unregistered hooks `[docs]`) | Hooks, CQRS, Config, Legacy profiler |
| Front office | none | none | none unless `PS_FF_FRONT_CONTAINER_V2` |

`[core] src/PrestaShopBundle/DataCollector/`. The Hooks panel is the fastest way to learn which hooks a Symfony
page dispatches and with which parameters; for legacy pages use the legacy profiler's hook list. `dump()` output
is collected by the toolbar on Symfony pages instead of breaking the layout.

## 5. Inspecting values

| Helper | 1.7.8 | 8.1 | 9.1 | Notes |
|---|---|---|---|---|
| `dump($v)` (Symfony VarDumper) | yes | yes | yes | `Tools::dieObject()` calls it unconditionally `[core]`; devdocs say it is only available in debug mode `[docs]` — never ship a call |
| `dd($v)` | no (Symfony 3.4) | yes | yes | `[docs]` Symfony ≥ 4.1 |
| `Tools::dieObject($v, $kill = true)` | yes | yes | yes | `dump()` then `die('END')` |
| `Tools::error_log($v)` | yes | yes | yes | `error_log(print_r($v, true))` — safe in AJAX/JSON endpoints |
| `Tools::debug_backtrace($start, $limit)` | yes | yes | yes | echoes an HTML call stack |
| `Tools::d()`, `Tools::p()`, `d()`, `p()`, `ppp()`, `fd()` | no | no | no | 1.5/1.6 helpers; `config/alias.php` only defines `pSQL`, `bqSQL`, `displayFatalError` |
| Smarty `{$v\|@print_r}`, `{$v\|@var_dump}` | yes | yes | yes | registered explicitly as modifiers on 8.1/9.1 |
| Smarty `{$v\|dump}` | — | — | yes | modifier registered in 9.1 `config/smarty.config.inc.php` |
| Smarty `{dump($v)}` | `[docs]` | `[docs]` | `[docs]` | documented form; function-call syntax |
| Smarty `{debug}` | yes | yes | yes | popup listing all assigned variables; template `themes/debug.tpl` |
| Twig `{{ dump(v) }}` | dev env only | dev env only | dev env only | see trap T6 |

`[core] classes/Tools.php`, `config/alias.php`, `config/smarty.config.inc.php`.

### Smarty: which template, which settings

- **Template path hints.** In front office with dev mode on, Smarty is `SmartyDev`, and every `fetch()` is wrapped
  in `<!-- begin <path> -->` … `<!-- end <path> -->` `[core] classes/Smarty/SmartyDev.php`,
  `SmartyDevTemplate.php`. View source to see whether the module file or a theme override
  (`themes/<theme>/modules/<module>/…`) was rendered. Not active in BO, nor when `PS_SMARTY_LOCAL` is set.
- **Lookup order** of `$this->display(__FILE__, 'x.tpl')` `[core] Module::_isTemplateOverloadedStatic`: theme
  `modules/<m>/x.tpl` → theme `modules/<m>/views/templates/hook/x.tpl` → theme `…/front/x.tpl` → the same three in
  the parent theme → module `views/templates/hook/`, `views/templates/front/`, module root. Same on all three.
- `PS_SMARTY_FORCE_COMPILE`: `0` never recompile (`compile_check` off), `1` recompile when the file changed
  (default), `2` force compile each request `[core] config/smarty.config.inc.php`, constants
  `_PS_SMARTY_NO_COMPILE_/CHECK_COMPILE_/FORCE_COMPILE_`. `PS_SMARTY_CACHE` enables the Smarty *output* cache used
  by `Module::isCached()` / `getCacheId()`; `PS_SMARTY_CLEAR_CACHE` (`never`/`everytime`) decides whether
  `_clearCache()` does anything.
- Compiled files: `var/cache/<env>/smarty/compile`, output cache: `var/cache/<env>/smarty/cache` (all three).
- Smarty versions differ: 3.1 (1.7.8), 4.3 (8.1), 4.5 (9.1) `[core-gh] composer.lock`. On 4.x, PHP functions used
  as modifiers must be registered; core registers a fixed list (`json_encode`, `print_r`, `intval`, `implode`, …)
  and anything else raises a Smarty deprecation `[docs]` — write the logic in PHP and assign the result.

## 6. Cache-clearing matrix

Everything legacy lives under `_PS_CACHE_DIR_` = `var/cache/<env>/` on all three. The Symfony container moved:

| Cache | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Symfony container, routes, Twig | `var/cache/<env>/` | `var/cache/<env>/` | `var/cache/<env>/<app-id>/` with app-id `admin`, `admin-api`, `front` |
| Class index (`class_index.php`) | `var/cache/<env>/` | `var/cache/<env>/` | `var/cache/<env>/` (root of the env dir, not per kernel) |
| Smarty compile / cache | `var/cache/<env>/smarty/{compile,cache}` | same | same |
| Legacy translator catalogues | `var/cache/<env>/translations` | same | same |
| CCC bundles | `themes/<theme>/assets/cache/` | same | same |
| Module `config.xml` | `modules/<m>/config.xml` + `config_<iso>.xml`, regenerated on demand | same | same |

`[core] config/defines.inc.php`, `classes/Context.php` (`getTranslatorFromLocale`), `classes/Media.php`,
`[core-gh] app/AppKernel.php`.

| You changed | Clear | How |
|---|---|---|
| `config/services.yml`, `config/admin/…`, `config/front/…`, `config/routes.yml`, Twig templates, a Symfony form type, Doctrine mapping | Symfony cache of the web env | `bin/console cache:clear -e prod --no-debug` (9.1: once per `--app-id` you use; default `admin`) or delete `var/cache/<env>` |
| Added/removed a file under `override/` | class index | BO *Clear cache*, or delete `var/cache/<env>/class_index.php` |
| Added a class inside the module | **composer autoload**, not the class index | `composer dump-autoload` in the module (section 8, row "Class not found") |
| `.tpl` file | nothing if `PS_SMARTY_FORCE_COMPILE` ≥ 1; else Smarty compile | BO *Clear cache* or `Tools::clearSmartyCache()` |
| Data behind a cached widget | that template's Smarty cache | `$this->_clearCache('x.tpl')` in the action hooks that change the data |
| Translation XLF/dictionary files, or domain of a string | `var/cache/<env>/translations` + Symfony cache | delete the directories; the legacy translator is built with `debug = false` and does not notice file changes even in dev mode |
| Main-file metadata (`displayName`, `version`, `description`) | module `config.xml` | delete `modules/<m>/config*.xml` (regenerated) |
| JS/CSS with CCC on | CCC bundles | BO *Clear cache* (`Media::clearCache()` also bumps `PS_CCCJS_VERSION`/`PS_CCCCSS_VERSION`) |
| Any PHP file, with `opcache.validate_timestamps=0` | opcache | reload PHP-FPM / `opcache_reset()` from a web request (CLI has its own opcache) |
| `_PS_MODE_DEV_` by hand | the *other* env's cache is used next — nothing to clear, but expect a cold start | — |

What the tools do:

| Tool | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| BO *Advanced Parameters > Performance > Clear cache* | Symfony + Smarty + XML + CCC + class index | same + Doctrine | same as 8.1 |
| `Tools::clearSf2Cache($env)` | at shutdown: removes `var/cache/<env>` | delegates to the Symfony cache clearer service when a container exists, else removes the dir at shutdown; marked "should not be used anymore" | same as 8.1 |
| `Tools::clearSmartyCache()` / `clearAllCache()` | yes | yes | yes |
| Core Symfony clearer | `cache:clear --no-optional-warmers` for `_PS_ENV_` at shutdown | `cache:clear --no-warmup` for prod **and** dev, then `cache:warmup` prod, under a lock file | per kernel × env, with lock files `var/cache/<app>_<env>_cache_clear.lock`; requests wait for the lock |
| Module install/uninstall/enable/disable/upgrade through the module manager (BO or `prestashop:module`) | clears the Symfony cache | clears it on every action | same as 8.1 |
| Calling `$module->install()` yourself | no cache clear, no tab registration | same | same |

`[core] classes/Tools.php`, `src/Adapter/Cache/Clearer/*`, `src/Core/Module/EventSubscriber.php`,
`src/Core/Cache/Clearer/` + `services/core/cache.yml`.

Deleting by hand is safe and usually faster than `cache:clear`, which boots the kernel and warms the cache first
(core itself passes `--no-warmup` / `--no-optional-warmers` for that reason). Rules: delete the whole
`var/cache/<env>` directory rather than selected sub-folders; do it as the web-server user (a root-owned cache dir
gives a 500 about an unwritable cache directory); on a live shop rename first
(`mv var/cache/prod var/cache/prod.old && rm -rf var/cache/prod.old`) so no request sees a half-deleted container.

## 7. SQL debugging

- `_PS_DEBUG_SQL_` (= dev mode) makes `Db::query()` call `displayError()`, which throws
  `PrestaShopDatabaseException` with the MySQL message **and the SQL**. In prod the same failure is a silent
  `false` `[core] classes/db/Db.php`. This is the main reason "it works in prod" hides real bugs.
- After a `false`: `Db::getInstance()->getMsgError()` and `->getNumberError()`. There is no public "last query"
  getter (`$last_query` is protected); to see generated SQL, echo the `DbQuery` (`$q->build()` / `(string) $q`) or
  read the profiler's SQL list.
- `executeS()` throws "must be used only with select, show, explain or describe queries" for anything else on all
  three — use `execute()` for writes.
- `Db::insert()` / `update()` do **not** escape values (`'{$value}'` is concatenated) — `pSQL()` every string
  yourself; pass `['type' => 'sql', 'value' => 'NOW()']` for raw expressions.
- Reads are cached per request when `_PS_CACHE_ENABLED_`; pass `$use_cache = false` when debugging "stale" rows.
- The `LIMIT`-in-`getRow()` trap and the `ps_configuration` upsert trap are covered in [[objectmodel-db]].

## 8. Symptom → cause → confirm → fix

"All" = identical on 1.7.8, 8.1, 9.1. Every cause below was read in core.

| # | Symptom | Likely cause | Confirm | Fix |
|---|---|---|---|---|
| 1 | Module installed, hook method never called | No row in `ps_hook_module` for this shop: `registerHook()` only runs in `install()`, the hook was added in a later version | `SELECT h.name FROM ps_hook_module hm JOIN ps_hook h USING(id_hook) WHERE id_module=…` | register it in an upgrade script; `Module::isRegisteredInHook()` to self-heal |
| 2 | Same, row exists | Module not enabled for the shop: `getHookModuleExecList` joins `module_shop` | row missing in `ps_module_shop` | enable the module |
| 3 | Same, FO only, some visitors | Customer-group restriction: when the group feature is on, FO hook lists join `ps_module_group` for the visitor's groups | rows missing in `ps_module_group` for that group/shop (module rows inserted by SQL, restored dump) | authorise the module for the group on the group's edit page |
| 4 | **No third-party hook runs at all** (8.1/9.1 after migration from 1.7) | `PS_DISABLE_NON_NATIVE_MODULE = 1` left in `ps_configuration`; the BO switch no longer exists | `bin/console prestashop:config get PS_DISABLE_NON_NATIVE_MODULE` | set it to 0 |
| 5 | Hook runs on some pages only, or not for some employees | Exception list (`ps_hook_module_exceptions`, BO Design > Positions > "Exceptions"). In BO, an employee without *view* permission on the module: on 1.7.8/8.1 **no hook of that module runs at all** (action hooks included), on 9.1 only display hooks are skipped | table rows; Team > Permissions > Modules | remove the exception / grant permission; never put business logic that must run for every employee behind a BO action hook without checking this |
| 6 | Hook output present in dev mode, **empty in prod** (8.1/9.1) | `Hook::callHookOn()` catches `Exception`; it rethrows only when debug is on, otherwise returns `''` with no log | run the page in dev mode — you get the real exception | fix the bug; catch and log inside the hook yourself. 1.7.8 lets the exception propagate |
| 7 | `registerHook()` "works" but nothing fires | Typo in the hook name: unknown names are created as new hooks | `SELECT * FROM ps_hook ORDER BY id_hook DESC` | fix the name → [[hooks-reference]] |
| 8 | Display hook prints nothing (9.1) or the word "Array" (1.7.8/8.1) although the method runs | Method returned an **array**: 9.1 discards it (dev mode: `E_USER_NOTICE`), 1.7.8/8.1 concatenate it ("Array to string conversion") | `dump()` the return | return a string; arrays only for hooks the core executes with `$array_return` |
| 9 | Exception "Hook … has been registered by …, but the corresponding method … has not been defined" on install, dev mode only (8.1/9.1) | `registerHook()` checks `is_callable` and throws in dev mode, logs a warning in prod | message names the method | implement the method (or `WidgetInterface`); 1.7.8 has no check |
| 10 | Hooks gone after a theme switch / theme reset | `theme.yml` `global_settings.hooks.modules_to_hook` **replaces** the module list of every display hook it names; only a `~` entry keeps existing modules. Classic 1.7.8/8.1 has a single `~`, Classic/Hummingbird 9.1 add one per hook | diff `ps_hook_module` before/after `bin/console prestashop:theme:enable <theme>` | self-heal: compare expected hooks with `isRegisteredInHook()` when the configuration page opens and re-register the missing ones; tell merchants about Design > Positions |
| 11 | Payment option missing at checkout | `paymentOptions` list is filtered by `ps_module_country`, `ps_module_currency`, `ps_module_group`, `ps_module_carrier` for the cart | rows for the customer's country/currency/group/carrier | BO Payment > Preferences; set `$this->currencies`/`limited_countries` before install → [[payment-modules]] |
| 12 | "Class '…' not found" after adding a class to the module | One of: (a) `vendor/` is not shipped at all, so the module has no autoloader and none of its classes load; (b) the autoloader answers from an **authoritative** classmap (`"classmap-authoritative": true` or `-a`) built before the class existed; (c) the class sits under a `classmap` autoload entry; (d) the class uses a namespace prefix that was added to `composer.json` after the last dump (the autoload files are only regenerated by `dump-autoload` `[docs]` getcomposer.org basic-usage). For (b)–(d) the regenerated `vendor/composer/` files must reach the server too — uploading only the new class file is not enough. A new class under an existing PSR-4 prefix needs no re-dump when the loader is not authoritative: an optimized loader (`-o`) still falls back to the PSR-4 rules for a class missing from the classmap `[docs]` getcomposer.org autoloader-optimization. The core class index only covers core `classes/`, `controllers/` and `override/` | `classmap-authoritative` in `composer.json` (or the build command); then grep the class in `vendor/composer/autoload_classmap.php` — with a plain PSR-4 loader its absence there means nothing | `composer dump-autoload` (release: `-o --no-dev`), ship `vendor/` |
| 13 | Same, only during install / CLI / webservice | Core includes `modules/<m>/vendor/autoload.php` only for **active** modules (9.1 kernel: installed ones) and only when a kernel or legacy container is built | — | `require_once __DIR__ . '/vendor/autoload.php';` at the top of the main file `[native]` |
| 14 | "The controller AdminX is missing or invalid" | Legacy admin controllers of modules are resolved **through `ps_tab`** (`Tab::getInstanceFromClassName` → `$tab->module`); no tab row ⇒ core lookup ⇒ not found | `SELECT * FROM ps_tab WHERE class_name='AdminX'` | declare the controller in `$this->tabs` (or let auto-registration create a hidden tab) and reinstall/reset; file `controllers/admin/AdminX.php`, class `AdminXController` |
| 15 | Module front controller gives 404 | Module inactive, or file name ≠ `controller` parameter (`controllers/front/<name>.php`), or class not named `<Module><Name>ModuleFrontController` | `Dispatcher` falls back to `PageNotFoundController` silently | fix names (class names are case-insensitive, file names are not) |
| 16 | AJAX call returns the whole HTML page | `ajax=1` missing: `Controller::run()` only takes the AJAX branch when `Tools::getValue('ajax')` is truthy, then calls `displayAjax<Action>()` (FO) / `ajaxProcess<Action>()` (BO) | check the request URL | add `ajax=1&action=foo`; implement `displayAjaxFoo()` |
| 17 | BO AJAX returns an "Invalid token" HTML page with HTTP 200 | Token belongs to another controller, or POST without `token` | response body, not status | build URLs with `$this->context->link->getAdminLink('AdminX')`; never hand-craft tokens |
| 18 | JSON endpoint returns JSON wrapped in `<!-- begin … -->` comments, FO dev mode only | `SmartyDev` wraps every fetched template | view raw response | do not render JSON/XML/CSV through `.tpl`; build it in PHP |
| 19 | Module configuration page is blank | `getContent()` returned `null`/echoed instead of returning a string; or a fatal with `display_errors` off | dev mode | `return $output;` |
| 20 | "Property Foo->bar is not valid" | `Validate::<rule>($value)` returned false for the rule in `$definition` (often `isCleanHtml` with `<script>`/`<iframe>`, `isGenericName` with `<>{}`, `isName` with digits) | call the validator on the value | fix the rule or the value → [[objectmodel-db]] |
| 21 | "Property Foo->bar is empty" | `required => true` and empty value; for `lang` fields the **default language** value is missing | dump the field for `PS_LANG_DEFAULT` | fill all languages from the default one |
| 22 | Translation not applied | wrong domain (`Modules.<Name>.<File>` casing), dynamic string (not a literal), stale `var/cache/<env>/translations`, or a DB-customised translation overriding the file | see [[translations]] | fix domain/literal, clear cache |
| 23 | `.tpl` change not visible | *Template compilation* = "Never recompile", or a theme override shadows the module file, or the widget is Smarty-cached | path hints (section 5); `PS_SMARTY_FORCE_COMPILE` | recompile / edit the right file / `_clearCache()` |
| 24 | JS/CSS change not visible | CCC bundle in `themes/<t>/assets/cache`, browser cache, or the asset `id` collides with another registration | network tab | clear CCC; give `registerStylesheet/Javascript` a unique id and a `version` |
| 25 | Works in dev mode, breaks in prod | row 6; `{{ dump() }}` left in Twig (T6); a SQL error that only dev mode reports; CCC changing script order; Smarty "never recompile" | switch one setting at a time | — |
| 26 | Works in prod, "breaks" in dev mode | Dev mode surfaces real defects: SQL errors become exceptions `[core]`, warnings/notices become `ErrorException` on Symfony pages because the entry scripts call `Debug::enable()` in dev mode `[core-gh]` `[docs]`, row 9, row 18 | read the exception | fix the defect; do not ship with it hidden |
| 27 | BO Symfony page 500 "Warning: Undefined array key …" on 8/9, silent on 1.7.8 | PHP 8 raises a *warning* where PHP 7.4 raised a *notice* `[docs]`; in dev mode the Symfony error handler turns it into an exception (`Debug::enable()` in the entry scripts `[core-gh]`); your hook runs on that page | trace points into the module | `isset()` / `??`; test with dev mode on under PHP 8 |
| 28 | Deprecations suddenly shown / logged | `_PS_DISPLAY_COMPATIBILITY_WARNING_` true: deprecations are added to `error_reporting`, and `Tools::displayAsDeprecated()` also writes a severity-3 DB log | constant value | keep it on while developing, off for demos |
| 29 | Tab missing from the menu | `visible` false; `parent_class_name` not found; tab definition invalid (no matching file in `controllers/admin/` and no `route_name`) — registration errors are only **logged**; tabs are registered on *install* only | `ps_tab` rows; `var/logs` | fix `$this->tabs`, then reset the module or create the `Tab` in an upgrade script |
| 30 | Tab present, page says access denied | New tab has no `ps_access` rights for that profile, or Symfony route lacks `_legacy_controller` | BO Team > Permissions | grant; add `_legacy_controller` → [[back-office]] |
| 31 | "You have requested a non-existent service" inside `install()` | Module services are loaded for **active** modules only; during install the module is not active yet | — | do not use your own services in `install()`/`uninstall()`; instantiate the class directly |
| 32 | Same in a front-office hook | FO uses the light front container: only `config/front/services.yml` of modules is loaded there | works in BO, fails in FO | declare it in `config/front/services.yml` → [[services-di]] |
| 33 | `$this->get('x')` returns `false`/`null` | No container in this context (`ContainerNotFoundException` is swallowed): returns `false` on 1.7.8/8.1, `null` on 9.1 | — | check with `!$service` not `=== false` |
| 34 | Symfony error "Expected to find class … in file …/index.php" | wildcard `resource:` picked up the security `index.php` stubs | message | `exclude: '../src/{index.php,*/index.php}'` → [[services-di]] |
| 35 | Route 404 / "No route found" for a module Symfony page | `config/routes.yml` is read for active modules and cached | `bin/console debug:router -e prod \| grep <name>` | clear Symfony cache; check the file name is `routes.yml` |
| 36 | Upgrade script did not run | file not named `<prefix>-<version>.php` with exactly one dash; version > `$this->version` or ≤ DB version; function not named `upgrade_module_1_2_3`; upgrade never triggered (it runs only through the module manager "Upgrade"); opcache serving the old main file | `SELECT version FROM ps_module WHERE name=…` | → [[module-lifecycle]] |
| 37 | Module disabled itself after an upgrade | upgrade function returned a falsy value → `runUpgradeModule()` disables the module and stops | BO log "Starting module upgrade…" without "upgraded successfully" | always `return true;` / return the boolean result |
| 38 | CLI install "fails" but CI is green | `prestashop:module <action>` prints an error block and still **returns exit code 0** | read stdout | grep the output for `succeeded` |
| 39 | Install returns false with no message | `install()` returned false without pushing to `$this->_errors` | — | `$this->_errors[] = '…'; return false;` at every failure point |
| 40 | "The method X in the class Y is already overridden" on install | another module (or an old copy of yours) already overrides that method | `override/classes/…` and the `module:` comment above the method | avoid overrides; uninstall the other module's override → [[module-lifecycle]] |
| 41 | Override ignored | stale class index; profiler on (section 4); 1.7.8 "Disable all overrides" on | `var/cache/<env>/class_index.php` entry | BO *Clear cache* |
| 42 | `addLog()` writes nothing | duplicate message (see section 2); 9.1 severity below `PS_MIN_LOGGER_LEVEL_IN_DB`; 1.7.8 object type failing `isName` (throws) | call with `$allowDuplicate = true` | section 2 safe call |
| 43 | Fatal "Call to undefined method" only on 9.1 | API removed in 9: e.g. `$this->l()` in `ModuleAdminController`/`AdminController`, `Tools::displayPrice`, `Tools::encrypt`, `Order::getOrderByCartId`, `Cart::containsProduct`, `Controller::ajaxDie`, `Controller::addJquery` | message | replacements in [[tips-tricks]] § cross-version, [[breaking-changes-9]] |
| 44 | `TypeError` in `Tools::displayDate()` on 9.1 | called 1.7-style with `null` as second argument (`displayDate($date, null, true)`); 8+ is `($date, $full)` and 9.1 types `bool $full`, which rejects `null` (an int language id is coerced to `true` instead) | — | branch on version `[native: ps_facetedsearch]` |
| 45 | HTML disappears from a configuration value | `Configuration::updateValue($key, $value)` strips tags unless the third argument `$html` is `true` | DB value | pass `true` |
| 46 | Twig "Unable to find template @Modules/…" | path is `@Modules/<module>/views/templates/admin/x.html.twig` relative to `modules/`; cached Twig paths | file path | fix path; clear Symfony cache |
| 47 | `cache:clear` ran, site unchanged (8.1/9.1) | cleared `dev` while the site runs `prod` (section 1), or on 9.1 another `--app-id` | which `var/cache/*` dirs changed | add `-e prod --no-debug` |
| 48 | 500 right after running console as root | cache files owned by root | `ls -l var/cache` | run console as the web user; `chown -R` |
| 49 | Deprecated-hook notice naming your module (8.1/9.1) | registered on an alias (`Header`, `top`, `displayProductButtons`, `backOfficeHeader`, …); `Hook::exec` triggers `E_USER_DEPRECATED` | message | move to the canonical hook — carefully, see [[hooks-reference]] |
| 50 | Mail not sent, `Mail::send()` false | → [[mail]] (mail method disabled, template file missing for the language, invalid recipient) | BO Advanced Parameters > E-mail log | [[mail]] |

## 9. Console commands useful to module developers

`bin/console` exists on all three. Global options: `-e/--env`, `--no-debug`, and on 9.1 `--app-id=admin|admin-api|front`
(default `admin`) `[core] src/PrestaShopBundle/Console/PrestaShopApplication.php`.

| Command | 1.7.8 | 8.1 | 9.1 | Purpose |
|---|---|---|---|---|
| `prestashop:module <action> <name> [file]` | yes | yes | yes | actions 1.7.8: `install uninstall enable disable enable_mobile disable_mobile reset upgrade configure`; 8.1: mobile ones renamed `enableMobile`/`disableMobile`, adds `delete`; 9.1: mobile ones removed, adds `--skip-overrides` |
| `prestashop:debug [on\|off]` | — | yes | yes | get/set `_PS_MODE_DEV_` |
| `prestashop:config get\|set\|remove <KEY> [--value]` | — | yes | yes | read/write `ps_configuration` (`--lang`, `--shopId`, `--shopGroupId`) |
| `prestashop:feature-flag list\|enable\|disable` | — | — | yes | feature flags |
| `prestashop:translation:export-module <module> [locale]` | — | — | yes | export module XLF catalogues |
| `prestashop:translation:find-duplicates` | yes | yes | yes | duplicate wordings |
| `prestashop:mail:generate <theme> <locale>` | yes | yes | yes | regenerate mail templates from the mail theme, incl. module layouts → [[mail]] |
| `prestashop:list:commands-and-queries` | yes | yes | yes | all CQRS commands/queries |
| `prestashop:linter:legacy-link`, `:naming-convention` | yes | yes | yes | BO route linters (your module routes are included) |
| `prestashop:linter:security-annotation` / `:security-attribute` | annotation | annotation | attribute | routes lacking `AdminSecurity` |
| `prestashop:schema:update-without-foreign` | yes | yes | yes (9: needs `--dump-sql` or `--force`) | Doctrine schema diff without FKs |
| `prestashop:update:sql-upgrade-file-hooks-listing`, `prestashop:update:configuration-file-hooks-listing` | yes | yes | yes | core maintenance (hook lists), rarely useful in modules |
| `prestashop:theme:enable`, `prestashop:theme:export` | yes | yes | yes | switch/export themes (use to test row 10) |
| `prestashop:taxes:update-eu-tax-rule-groups` | yes | yes | yes | core data |
| `prestashop:licenses:update` | yes | yes | — | core headers |
| `prestashop:generate:apidoc`, `prestashop:api-client`, `prestashop:update:hooks-documentation`, `prestashop:translation:check-fixtures`, `prestashop:thumbnails:regenerate`, `prestashop:search:index`, `about` | — | — | yes | Admin API doc/clients, hook docs, thumbnails, search index, environment summary |
| `debug:container`, `debug:router`, `debug:event-dispatcher`, `debug:autowiring`, `debug:twig`, `lint:yaml`, `lint:twig` | yes | yes | yes | Symfony built-ins `[docs]` |

`[core] src/PrestaShopBundle/Command/*.php` (grep of command names per tree). There is no `prestashop:debug:*`
family and no `prestashop:update:sql-upgrade` command on any of the three.

Notes:
- `prestashop:module configure <name> [file.yml]` applies a YAML of configuration keys/SQL/files (default
  `self_config.yml`); it does not open the configuration page `[docs]`.
- From CLI, legacy code has no employee/controller context. Core commands load one through
  `prestashop.adapter.legacy_context_loader` `[docs]`; a module command must do the same or avoid `Context`.
- `debug:container <id>` answers "does my service exist in *this* env/app": run it with the same `-e` (and
  `--app-id` on 9.1) as the failing page.

## 10. Xdebug and Docker images

- [[flashlight]]: `XDEBUG_ENABLED=true` un-comments `xdebug.mode=debug`, `xdebug.start_with_request=yes`,
  `xdebug.discover_client_host=1`; no port or IDE key is set, so Xdebug 3 defaults apply `[docs]`. Bind-mount the
  sources and map `/var/www/html` in the IDE. Running Xdebug and Blackfire together can 502 — disable one `[docs]`.
- Official `prestashop/prestashop` image: `PS_DEV_MODE=1` sets `_PS_MODE_DEV_` `[docs]`; Xdebug is not preinstalled
  (`pecl install xdebug && docker-php-ext-enable xdebug`) `[docs]`.
- With `start_with_request=yes` every request (including the many AJAX calls of BO pages) connects to the IDE —
  expect slow pages when no IDE listens.
- Step-debugging a hook: break in `Hook::coreCallHook()` and condition on `$method`; for "which code prints this"
  break in `Module::fetch()`.

## 11. Testing and static analysis

**Unit tests (no core boot).** Keep business rules in plain classes under `src/` that take scalars/arrays and
receive `Configuration`, `Db`, `Context` values through constructor arguments; those are testable with bare
PHPUnit. Anything extending `Module`, `ObjectModel`, `ModuleFrontController` needs the core `[docs]`. The core's
own PHPUnit is a dev dependency (7.5 / 8.5 / 10.5 on 1.7.8 / 8.1 / 9.1 `[core-gh] composer.lock`) and is **not**
in release packages — a module needs its own `require-dev`, with a PHPUnit version per PHP version in CI.

**Integration tests (core booted).** Run inside a shop (flashlight container): a bootstrap that
`require`s `<shop>/config/config.inc.php` gives legacy classes, DB and `Context`; then install the module through
the module manager so tabs and caches are handled (section 6). Prefer black-box checks (CLI install on each
version + HTTP probes) for anything involving hooks and controllers → [[flashlight]].

**PHPStan with core stubs for three versions.** Official modules do not vendor the core; they point PHPStan at a
real PrestaShop tree `[docs]` `[native: ps_linklist repository]`:

```neon
# tests/phpstan/phpstan-8.1.neon — one file per target version, differing only in ignoreErrors
includes:
  - %currentWorkingDirectory%/vendor/prestashop/php-dev-tools/phpstan/ps-module-extension.neon
parameters:
  paths: [../../mymodule.php, ../../src, ../../controllers, ../../upgrade]
  level: 5
  reportUnmatchedIgnoredErrors: false
```

```sh
# the extension's bootstrap reads the core from the _PS_ROOT_DIR_ environment variable
_PS_ROOT_DIR_=/var/www/html vendor/bin/phpstan analyse --configuration=tests/phpstan/phpstan-8.1.neon
```

- `ps-module-extension.neon` adds a bootstrap file, `Module`/`Tab` stubs, and declares `_PS_VERSION_`,
  `_PS_MODE_DEV_`, `_PS_MODE_DEMO_` as dynamic constants so version branches are not reported as dead code.
- The tree can come from an **uninstalled** `prestashop/prestashop:<tag>` container volume or from a flashlight
  image (which bundles PHPStan and the extension) `[docs]` → [[flashlight]].
- Run it once per target version; an undefined-method report on only one version is exactly the cross-version
  signal you want. Level 5 is what official modules use.
- When PHPStan loads core config files outside a request, define `_THEME_NAME_` and `__PS_BASE_URI__` in a
  prepend file `[native: ps_linklist repository, tests/php/phpstan/prepend-constants.php]`.

**Cheap checks first.** `php -l` on every file with the minimum and maximum PHP `[docs]`; `php-cs-fixer` with the
PrestaShop config and `header-stamp` from `prestashop/php-dev-tools` → [[distribution-quality]].

**Browser tests.** Core's own UI suite is Playwright (`tests/UI` in the core repository) `[docs]`; selectors and
harness choices are out of scope here → [[flashlight]].

## Traps

- **T1 — CLI env is not the web env.** `bin/console` defaults to `dev`; a shop in prod mode reads
  `var/cache/prod`. On 8.1/9.1 a bare `cache:clear` therefore clears the wrong directory; on 1.7.8 the kernel cache
  dir follows `_PS_MODE_DEV_`, so it clears the right directory but warms a dev container into it. Pass
  `-e prod --no-debug` everywhere.
- **T2 — Swallowed hook exceptions (8.1, 9.1).** `catch (Exception $e)` in `Hook::callHookOn()` and
  `coreRenderWidget()` rethrows only in debug. A broken hook is an empty string in production, with no log line.
  Wrap risky hook bodies in your own `try/catch (\Throwable $e)` that logs, then return `''`.
- **T3 — "Disable all overrides" on 8.1/9.1.** The switch stores `PS_DISABLE_OVERRIDES` and regenerates the class
  index, but nothing in `classes/`, `config/` or `src/` of 8.1.6 / 9.1.4 calls the autoloader's
  `disableOverrides()`; the flag is only consulted for admin *template* overrides. Do not trust it to neutralise
  class overrides there — move `override/` aside and delete `class_index.php` instead. On 1.7.8 it works.
- **T4 — `addLog()` de-duplicates forever** and mails before de-duplicating (section 2).
- **T5 — Dev-mode HTML comments.** `SmartyDev` output wrapping changes every FO `fetch()` result: string
  comparisons, JSON, XML feeds, inline `<script>` templates. Never test output equality in dev mode only.
- **T6 — `{{ dump() }}` in a shipped Twig template.** The function is registered by the Debug bundle, which the
  kernel loads only in `dev`/`test`; in prod Twig fails to compile the template ("Unknown dump function") `[docs]`.
  Same family: `dd()` does not exist on 1.7.8.
- **T7 — Legacy translator cache ignores file changes** even in dev mode (built with `debug = false`); delete
  `var/cache/<env>/translations`.
- **T8 — `prestashop:module` exit code is 0 on failure** (all three).
- **T9 — Profiler changes behaviour**: it replaces six core classes and intercepts redirects (section 4).
- **T10 — `myErrorHandler` hides notices from the log** on legacy BO pages in dev mode (section 2).
- **T11 — `_PS_MODE_DEV_` must be boolean `true`**; `1` gives a half-dev state (section 1).
- **T12 — Hand-installing** (`$module->install()` from a script or test) skips tab registration and cache
  clearing; hooks and tables exist but the BO menu entry and Symfony services do not.

## Tips and tricks

- Put `var_dump`-style tracing into `Tools::error_log()` rather than output: it survives redirects, AJAX and
  payment callbacks, and never corrupts JSON.
- Tag every log line with the module name and a correlation value (cart id, order reference); the BO Logs grid
  filters on message text.
- To learn the parameters of a hook, register it and `dump(array_keys($params))` once — parameter sets differ
  across versions more often than hook names do → [[hooks-reference]].
- Reproduce customer-reported FO bugs with CCC on, Smarty "never recompile", and dev mode off: that is the
  merchant's reality. Reproduce BO bugs with dev mode on under the newest PHP of each target.
- `bin/console debug:container <id>` on each target settles "does this core service id exist on this version"
  faster than documentation → [[services-di]].
- Before blaming your code for a missing hook position, check the theme: view source for the `<!-- begin … -->`
  hint of the template that should contain `{hook h='…'}`.
- After changing anything Symfony-side during development, delete `var/cache/dev` instead of running
  `cache:clear`; the next request rebuilds it.
- Keep one throw-away shop per target version with dev mode on, `_PS_DISPLAY_COMPATIBILITY_WARNING_` on (8.1/9.1
  via `defines_custom.inc.php`) and the newest PHP: deprecations you fix there are next major's fatals.
- A module can expose its own "self-check" in `getContent()`: registered hooks vs expected
  (`isRegisteredInHook`), tables present, config keys present, writable dirs — turns rows 1–3, 29 and 36 of the
  table into a one-glance diagnosis for the merchant's support request.

## Sources

- https://devdocs.prestashop-project.org/9/development/configuration/configuring-prestashop/ — debug mode, `defines_custom.inc.php`, Smarty settings, `_TOKEN_` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/development/components/console/ (and `/8/`, `/1.7/`) — command lists, `prestashop:debug`, `prestashop:config`, `prestashop:module`, context helper — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.0/ — three kernels, `--app-id`, cache dirs, removed APIs — accessed 2026-12-23
- https://devdocs.prestashop-project.org/8/modules/core-updates/8.0/ — hook-without-method exception in dev mode, alias deprecation — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/testing/ (basic-checks, advanced-checks, ci-cd, resources) — lint, PHPStan with `_PS_ROOT_DIR_`, PHPUnit, Docker one-liners — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/services/ — front container limits, `index.php` exclusion — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/displaying-content-in-front-office/ and https://devdocs.prestashop-project.org/9/themes/concepts/overrides/ — `{debug}`, `{dump()}`, template path comments — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/development/architecture/migration-guide/hooks/ — hook profiler in the debug toolbar — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4) — `bin/console`, `index.php`, `admin-dev/index.php`, `app/AppKernel.php`, `app/config/*.yml`, `tools/profiling/*`, `.env`, `composer.lock`, `install-dev/data/xml/hook_alias.xml` — accessed 2026-12-23
- https://github.com/PrestaShop/autoload (v1.0.1, v1.0.2) — class index location and override switch — accessed 2026-12-23
- https://github.com/PrestaShop/php-dev-tools — `ps-module-extension.neon`, init commands — accessed 2026-12-23
- https://github.com/PrestaShop/ps_linklist — PHPStan per-version configs, CI matrix, composer `classmap-authoritative` — accessed 2026-12-23
- https://github.com/PrestaShop/prestashop-flashlight and https://github.com/PrestaShop/docker — `DEBUG_MODE`, `XDEBUG_ENABLED`, `PS_DEV_MODE` — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
