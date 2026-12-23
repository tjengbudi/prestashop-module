# Cron, CLI and background integrations

Everything a module does outside a normal page view: scheduled jobs, console commands, long back-office
tasks, feeds and file exchange, queues. Written for one code base on 1.7.8, 8.1 and 9.1. Neighbours:
[[webservice-api]] (outbound HTTP clients, inbound webhooks, core webservice), [[configuration-context]]
(what `Context` holds per entry point), [[mail]] (queued email), [[security]] (tokens, file uploads),
[[performance]] (query and memory cost), [[objectmodel-db]] (bulk SQL), [[symfony-modern]] (services).

Evidence: `[core]` = read in the 1.7.8.11, 8.1.6 and 9.1.4 trees (file named); `[source: …]` = file read from
the PrestaShop GitHub repository at the same three tags (`bin/console`, `app/AppKernel.php`, `composer.lock`)
or from another named repository, because it is not part of the extracted trees;
`[native]` = behaviour of a module shipped with the release.

---

## Choosing the entry point

| Entry point | Triggered by | Context you get | Works on shared hosting | Main limits |
|---|---|---|---|---|
| **Module front controller** + secret token | URL (`wget`/`curl` from crontab, external cron service, the cronjobs module) | full front-office context (shop, language, currency, empty cart, guest) | yes | web timeouts; front-office gates (maintenance, SSL redirect, geolocation, shop-URL redirect) |
| **`actionCronJob` hook** | the merchant's cron manager module | whatever that module's runner has (an admin or front request) | yes | hourly granularity at best; not installed everywhere; not in core |
| **Symfony console command** | `php bin/console mymod:task` from system cron / SSH | Symfony container, *no* legacy employee/controller until you load them | only with SSH/CLI PHP | needs CLI PHP of the right version; `--env` pitfalls |
| **Standalone PHP file in the module folder** | URL or `php modules/x/cron.php` | `config.inc.php` bootstrap only: shop, language, no controller, no container | partly | blocked by `modules/.htaccess` in 9; rejected by review; deprecated by native modules |
| **Back-office AJAX step runner** | the merchant clicking a button | full admin context | yes | needs the browser tab open |

Default for a distributable module: **a module front controller protected by a token**, written so the same
work class can also be called from a console command and from `actionCronJob`. Keep the work in a plain
class (`MyMod\Job\SyncRunner::run($limit)`); entry points only authenticate, lock, call, report.

## Module front controller as cron endpoint

```php
class MymodCronModuleFrontController extends ModuleFrontController
{
    public $ssl = true;          // see "SSL redirect" below
    public $auth = false;

    public function __construct()
    {
        parent::__construct();
        $this->ajax = true;      // no theme, no header/footer; run() ends in displayAjax()
    }

    protected function displayMaintenancePage()
    {
        // keep working while the shop is in maintenance mode
    }

    protected function displayRestrictedCountryPage()
    {
        // do not answer 403 to a caller in a geo-blocked country
    }

    public function displayAjax()
    {
        if (!Tools::isPHPCLI() && !hash_equals($this->module->getCronToken(), (string) Tools::getValue('token'))) {
            header('HTTP/1.1 403 Forbidden');
            $this->ajaxRender('Forbidden');

            return;
        }
        @set_time_limit(0);
        ignore_user_abort(true);
        $report = $this->module->getRunner()->run((int) Tools::getValue('limit', 50));
        header('Content-Type: application/json');
        $this->ajaxRender(json_encode($report));
    }
}
```

File `controllers/front/cron.php`; URL `index.php?fc=module&module=mymod&controller=cron&token=…` (or the
friendly form `module/mymod/cron?token=…`). Verified building blocks, all three versions `[core]`:

- `ModuleFrontController::__construct()` redirects to the home page when the module is **not active** — a
  disabled module's cron URL answers 302, not an error.
- `Controller::__construct()` sets `$this->ajax` from the request (`ajax` parameter); setting it to `true`
  after `parent::__construct()` forces the AJAX path: `run()` calls `init()`, `postProcess()`, then
  `displayAjax()` (or `displayAjax<Action>()` when an `action` parameter is present).
- `ajaxRender($value)` is protected, echoes and does not exit; `ajaxDie()` exists on 1.7.8/8.1 only
  (removed in 9) — use `ajaxRender()` + `return`.
- `displayMaintenancePage()` and `displayRestrictedCountryPage()` are protected hooks of
  `FrontController::init()`; overriding them with empty bodies is the pattern `[native]` ps_checkout uses in
  its webhook controllers.
- `[native]` ps_facetedsearch (`controllers/front/cron.php`) and gsitemap (`controllers/front/cron.php`) are
  the reference implementations: token check first, `header('HTTP/1.1 403 Forbidden')` on mismatch,
  `ajaxRender()` for output. ps_facetedsearch marks its older standalone `ps_facetedsearch-*.php` endpoints
  as deprecated in favour of the front controller.

### Front-office gates a cron request passes through `[core: classes/controller/FrontController.php]`

| Gate | Behaviour | 1.7.8 | 8.1 | 9.1 | What to do |
|---|---|---|---|---|---|
| Shop URL check (`Shop::initialize()`) | host not matching a row of `ps_shop_url` → 301/302 to the main domain | yes | yes | yes | call the canonical domain; never `localhost`/an internal hostname |
| SSL redirect (`sslRedirection()`) | `PS_SSL_ENABLED` and request is not POST and `$this->ssl != Tools::usingSecureMode()` → 301 + exit | always | skipped in CLI | skipped in CLI | `public $ssl = true;` and use the `https://` URL; or call with POST |
| Maintenance (`displayMaintenancePage()`) | 503 + `Retry-After: 3600` unless caller IP is in `PS_MAINTENANCE_IP` | always | skipped in CLI; also passes logged-in employees when `PS_MAINTENANCE_ALLOW_ADMINS` | skipped in CLI; `Tools::isAllowedToBypassMaintenance()` | override the method (above) if the job must run during maintenance — decide per job |
| Geolocation (`PS_GEOLOCATION_ENABLED`) | caller country not allowed → 403 restricted-country page | always | skipped in CLI | skipped in CLI | override `displayRestrictedCountryPage()` |
| Canonical redirect | only for controllers with `php_self`; module controllers have none | — | — | — | nothing |

"Always" on 1.7.8 includes CLI: the `!Tools::isPHPCLI()` guards were added in 8. In `sslRedirection()` a
controller with `$ssl = false` called over **https** is redirected to **http** — the reason for declaring
`$ssl = true` on endpoint controllers.

### The token

- Derive it from the shop's secret, do not store a hand-typed one:
  `substr(Tools::hash($this->name . '/cron'), 0, 16)` — `Tools::hash()` is `md5(_COOKIE_KEY_ . $value)` on all
  three `[core: classes/Tools.php]`. `[native]` gsitemap uses `Tools::substr(Tools::hash('gsitemap/cron'), 0, 10)`,
  ps_facetedsearch `substr(Tools::hash('ps_facetedsearch/index'), 0, 10)`.
- `Tools::encrypt()` (same function under its old name) was **removed in 9**; the cronjobs module's own
  install code still calls it `[source: PrestaShop/cronjobs, cronjobs.php]`.
- A derived token cannot be rotated without changing `_COOKIE_KEY_`. If the merchant must be able to
  regenerate it, store a random value instead: `Configuration::updateValue('MYMOD_CRON_TOKEN',
  Tools::passwdGen(32))` at install, and compare with `hash_equals()`.
- Compare with `hash_equals()`, not `==`/`!=` (the native modules use `!=`; do better).
- The token travels in the URL, so it ends up in access logs and in any cron service's dashboard. Scope it
  to this one controller; never reuse an admin token or an API key.
- Show the complete URL in the module configuration page, built with
  `$this->context->link->getModuleLink($this->name, 'cron', array('token' => $token), true)` so it carries the
  right domain, shop and friendly-URL form.
- Do **not** authenticate by caller IP: `Tools::getRemoteAddr()` returns the first `X-Forwarded-For` entry
  whenever `REMOTE_ADDR` is a private or loopback address `[core]` — behind a local reverse proxy the header
  is attacker-controlled.

### Output and HTTP status

- Answer something short and machine-readable (JSON with counts and `done: true|false`); cron services and
  `curl -f` only see the status code. 200 = ran (even if "nothing to do"), 403 = bad token, 409 or 423 =
  already running, 500 = failed.
- Set the status with `header('HTTP/1.1 …')` before any output; `ajaxRender()` does not set one.
- Nothing may be printed before your JSON: PHP notices in debug mode and stray whitespace from other
  modules' files corrupt the body. Build the report as data, output once, at the end.
- Never echo secrets, customer data or stack traces to an endpoint whose URL lives in logs.

### Calling the same controller from the command line

`config/config.inc.php` turns the first CLI argument into `$_GET` (`Tools::argvToGET()`), all three `[core]`:

```
php index.php "fc=module&module=mymod&controller=cron"
```

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| SSL redirect / maintenance / geolocation skipped in CLI | no | yes | yes |
| Shop used | default shop (`Shop::initialize()` in CLI) | same | same |
| `$_SERVER['HTTP_HOST']`, `SERVER_NAME`, `REMOTE_ADDR` | filled by `Shop::initialize()` (`127.0.0.1`) | same | same |

Derived from reading the code, not from a run. On 1.7.8 with SSL enabled the CLI call ends in the 301
branch and exits silently, so for a three-version module treat the CLI form as an optimisation, and the
URL form as the supported one. `Tools::isPHPCLI()` is `defined('STDIN') || (php_sapi_name() == 'cli' &&
empty($_SERVER['REMOTE_ADDR']))`. Skipping the token check in CLI (as in the skeleton and in `[native]`
gsitemap) is safe only because a web request can never satisfy that test.

## Standalone PHP file in the module folder

`modules/mymod/cron.php` starting with `require dirname(__FILE__) . '/../../config/config.inc.php';`.

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `modules/.htaccess` shipped by core denies | `*.tpl` | `*.tpl`, `*.twig`, `config.xml`, `config_*.xml` | **`*.php`**, `.log`, `.txt`, `.lock`, `.json`, `.yml`, `.yaml`, `.tpl`, `.twig`, `config*.xml` |

`[core: modules/.htaccess]` (Apache rules; an nginx installation needs equivalent rules in the server
configuration and may or may not have them). `[native]` ps_facetedsearch has to ship its own `.htaccess`
re-allowing its legacy `ps_facetedsearch-*.php` files. Conclusions:

- A web-called standalone file is a dead end for a module that must run on 9. Use a front controller.
- As a **CLI-only** script it still works, but it gets only what `config.inc.php` builds: shop, language,
  cookie object, `Link`; **no** controller, **no** Symfony container (`$this->get()` in a module returns
  `false` on 1.7.8/8.1 and `null` on 9.1), no employee, `Link::getAdminLink()` returns `''`
  → [[configuration-context]] has the per-entry-point matrix.
- If you ship one anyway, its first executable lines must refuse web access
  (`if (!Tools::isPHPCLI()) { header('HTTP/1.1 403 Forbidden'); exit; }` after the bootstrap).

## The cron manager contract: `actionCronJob` + `getCronFrequency()`

The hook is **not in core**; it is the contract of the PrestaShop "cronjobs" module
`[source: PrestaShop/cronjobs, cronjobs.php and controllers/admin/AdminCronJobsController.php, v1.4.0]`.
No module shipped in the three release trees uses it.

```php
public function hookActionCronJob($params)
{
    $this->getRunner()->run(50);
}

public function getCronFrequency()
{
    return array('hour' => -1, 'day' => -1, 'month' => -1, 'day_of_week' => -1);   // -1 = every
}
```

- Register the hook in `install()`; the manager adds a task row for every module hooked on `actionCronJob`
  and calls `getCronFrequency()` if the method exists.
- The runner executes `Hook::exec('actionCronJob', array(), $idModule)` — no useful parameters, no return
  value contract.
- Resolution is **one hour**: the runner compares `date('D Y-m-d H')`. A job that needs minutes cannot rely
  on it.
- Registering an unknown hook name is harmless on a shop without the manager (the hook row is simply
  created), so supporting the contract costs nothing — but it must be an *addition* to your own endpoint,
  never the only trigger.
- The contract gives no locking, no time budget and no result reporting: the handler must be the same
  idempotent, self-limiting runner as every other entry point.

## Locking: one run at a time

Two triggers overlap sooner or later (a slow run plus the next tick, a cron service retry, a merchant
clicking "run now"). Options, most portable first:

| Mechanism | Works on | Notes |
|---|---|---|
| MySQL named lock: `SELECT GET_LOCK('mymod_sync_<shop>', 0)` … `SELECT RELEASE_LOCK(…)` | all three, any host | released automatically when the connection closes (crash-safe); per database server; non-blocking with timeout `0` |
| Atomic claim in a module table: `UPDATE … SET locked_until = …, locked_by = … WHERE name = 'sync' AND (locked_until IS NULL OR locked_until < NOW())` then check `Db::getInstance()->Affected_Rows() === 1` | all three | survives across servers; needs an expiry so a crashed run frees itself; use DB time on both sides |
| `flock()` on a file under `_PS_CACHE_DIR_` | single web server only | released on process end; useless on multi-node or some network filesystems; the cache directory is wiped on cache clear |
| Symfony Lock component | package present on all three `[source: composer.lock]` — bundled inside `symfony/symfony` on 1.7.8 (3.4) and 8.1 (4.4), `symfony/lock` 6.4 on 9.1 | the factory/store API changed between those majors (not verified here: no `vendor/` in the evidence trees). Not worth a three-way branch when `GET_LOCK` exists |

```php
$db = Db::getInstance();
$lock = 'mymod_sync_' . (int) $this->context->shop->id;
if (!(int) $db->getValue('SELECT GET_LOCK(\'' . pSQL($lock) . '\', 0)', false)) {
    return array('done' => false, 'reason' => 'locked');
}
try {
    return $this->process($limit);
} finally {
    $db->getValue('SELECT RELEASE_LOCK(\'' . pSQL($lock) . '\')', false);
}
```

(`false` as second argument disables the query cache for that call.) Do **not** build a lock from a
`Configuration` flag: reads are served from the in-request cache, there is no unique key on the name, and a
crash leaves the flag set forever → [[configuration-context]] and the core API traps catalogue cover why.

## Chunked, resumable processing

A web-triggered run has the web server's limits, not the CLI's: PHP `max_execution_time`, FastCGI/proxy read
timeouts (often 30–60 s) and `memory_limit`. Design every job as "do a bounded slice, remember where you
stopped".

- **Cursor, not offset**: store the last processed primary key (`WHERE id > :cursor ORDER BY id LIMIT :n`) in
  a module table or a `Configuration` key. `LIMIT offset, n` skips or repeats rows when data changes between
  runs.
- **Time budget**: stop when `microtime(true) - $start` exceeds a budget well under the smallest timeout
  (20 s is a safe default for web triggers) and report `done: false`; the next tick continues.
- **Memory**: `Tools::getMemoryLimit()` (bytes, all three `[core]`) versus `memory_get_usage()`; stop the slice
  at ~80 %. Load ids first and hydrate objects one at a time; `ObjectModel` instances and the `Db` query
  cache accumulate → [[performance]].
- **`@set_time_limit(0)` and `ignore_user_abort(true)`** are worth calling but neither is a guarantee:
  `set_time_limit` may be disabled, and it does not extend the FastCGI/proxy timeout that kills the
  connection. `ignore_user_abort(true)` lets PHP finish the slice when the caller (a cron service with a
  10 s client timeout) hangs up.
- **Idempotent steps**: a slice interrupted after the external call but before the cursor update will be
  repeated. Record a per-item status/hash, or make the external operation an upsert.
- **Commit the cursor after each item or small batch**, not at the end of the slice.
- **Report progress** (`processed`, `remaining`, `cursor`, `done`) so the same runner can drive a
  back-office progress bar.

## Logging and observability

- `PrestaShopLogger::addLog($message, $severity = 1, $errorCode = null, $objectType = null, $objectId = null,
  $allowDuplicate = false, $idEmployee = null)` — identical on all three `[core: classes/PrestaShopLogger.php]`.
  Shown in Advanced parameters → Logs.
  - **Duplicates are dropped by default**: a message with the same text, severity, code and object is
    stored once. A recurring cron line ("Sync finished: 0 items") appears a single time unless you pass
    `$allowDuplicate = true` or put a timestamp/counter in the message.
  - `$objectType` must look like a class name (validated; max 32 chars on 9.1) — use the module's class name.
  - Severity ≥ `PS_LOGS_BY_EMAIL` triggers a `log_alert` email to the shop — do not log routine failures at
    severity 3/4 from a job that runs every five minutes.
  - 9.1 drops entries below `PS_MIN_LOGGER_LEVEL_IN_DB` (and knows severity 0 = debug).
- File log for verbose traces: `$logger = new FileLogger(0); $logger->setFilename(_PS_ROOT_DIR_ .
  '/var/logs/mymod-' . date('Ymd') . '.log'); $logger->logInfo('…');` — `FileLogger` with `logDebug/logInfo/
  logWarning/logError` exists on all three; `var/logs/` is where core writes its own exception log
  `[core: classes/exception/PrestaShopException.php]`. Rotate by date in the filename and delete old files
  yourself; nothing prunes them.
- Keep a **last-run record** (start, end, result, counts, last error) in a module table and show it on the
  configuration page — it answers "is my cron running?" without log access, and lets the module warn when
  the last successful run is older than expected.

## Symfony console commands from a module

Available since 1.7.5 `[docs]`. Portable form for the three versions:

```php
namespace MyVendor\MyMod\Command;

use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;

class SyncCommand extends Command
{
    private $runner;

    public function __construct($runner)
    {
        parent::__construct();
        $this->runner = $runner;
    }

    protected function configure()
    {
        $this->setName('mymod:sync')->setDescription('Process the next slice of the sync queue');
    }

    protected function execute(InputInterface $input, OutputInterface $output)
    {
        $report = $this->runner->run(200);
        $output->writeln(json_encode($report));

        return empty($report['error']) ? 0 : 1;
    }
}
```

```yaml
# modules/mymod/config/services.yml
services:
  myvendor.mymod.command.sync:
    class: MyVendor\MyMod\Command\SyncCommand
    arguments: ['@myvendor.mymod.runner']
    tags:
      - { name: console.command }
```

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Symfony | 3.4 | 4.4 | 6.4 |
| Module `config/services.yml` loaded into the console kernel | yes, **active** modules `[core: LoadServicesFromModulesPass]` | yes, active modules | yes, **installed** modules (a disabled module's command still exists) |
| Also loaded: `config/admin/services.yml` | yes | yes | yes, for the `admin` application (`[native]` ps_apiresources declares its command there) |
| Module `vendor/autoload.php` included by the kernel | yes, active modules `[source: app/AppKernel.php]` | yes | yes |
| Core commands extend | `ContainerAwareCommand` | `Command` + constructor injection | `Command` + constructor injection |
| `bin/console` default environment | `dev` | `dev` | `dev` |
| Extra options | `--id_shop`, `--id_shop_group` (`MultishopCommandListener`) | same | same, plus `--app-id` (`admin`, `admin-api`, `front`) |

Rules that keep one command class valid everywhere:

- Extend `Symfony\Component\Console\Command\Command` and inject dependencies through the constructor
  (call `parent::__construct()`); `ContainerAwareCommand` does not exist in the Symfony version of 9.
- Name the command with `setName()` in `configure()`; do not rely on PHP attributes (9 only) or on the
  static `$defaultName` property.
- **Always `return` an int from `execute()`** (0 = success). Returning nothing is tolerated by the old
  Symfony and a `TypeError` on the new one (Symfony behaviour; not verifiable in the evidence trees).
- No return-type declarations copied from one Symfony major (`: int`, `: void`) unless they are valid
  against all three parents; plain untyped methods as above are.
- The class must be autoloadable through the module's Composer autoloader (PSR-4 under `src/`), because the
  container is compiled without loading the module's main file → [[composer-structure]].
- A service definition that cannot be compiled (wrong class name, missing argument) breaks the **whole**
  container — back office included — not just the command. Clear the cache and open the back office after
  every change to `services.yml` → [[services-di]].

### Environment: `--env=prod` `[source: bin/console]`

`bin/console` requires `config/config.inc.php` (without `_PS_ADMIN_DIR_`) and defaults to environment `dev`
unless `--env` / `-e` or the `SYMFONY_ENV` variable says otherwise — **independent of the shop's debug
setting**. Consequences of forgetting `--env=prod` in a crontab line:

- a separate `var/cache/dev/` container is built and kept (disk, first-run time, and file ownership if cron
  runs as another user);
- services and configuration can differ from what the web site (prod) runs;
- the debug toolchain is active: slower, more memory, deprecations escalate in logs.

Crontab line: `*/10 * * * * cd /path/to/shop && php bin/console mymod:sync --env=prod --no-debug >> var/logs/mymod-cron.log 2>&1`
— run it **as the web server user**; a cache or log file created by root makes the shop itself fail later.

### Legacy context inside a command `[core: src/Adapter/LegacyContextLoader.php, src/PrestaShopBundle/Command/*]`

In a command `Context::getContext()` has the shop and language from `config.inc.php` but no employee, no
controller, and possibly no currency. Hooks dispatched through the Symfony event dispatcher are **not
delivered at all** while `Context->shop` or `Context->employee` is empty
(`LegacyHookSubscriber::getSubscribedEvents()`), which is why every core command does this first:

```php
// service 'prestashop.adapter.legacy_context_loader' (public on all three), class PrestaShop\PrestaShop\Adapter\LegacyContextLoader
$this->contextLoader->loadGenericContext(null, null, null, $shopId);   // controller, currency, employee, shop, shop group
```

- Signature on all three: `loadGenericContext($controllerClassName = null, $currencyId = null,
  $employeeId = null, $shopId = null, $shopGroupId = null)`; it installs a dummy admin controller, a
  currency, an employee object and the shop into the legacy context.
- Core's own commands simply set `$context->employee = new Employee(42)` (`prestashop:module`,
  `prestashop:mail:generate`, all three) — an unsaved placeholder, enough to satisfy code that only checks
  for presence. Pass a real employee id when the code under test reads permissions or the employee language.
- Inject the loader (`'@prestashop.adapter.legacy_context_loader'`) as a constructor argument.
- `Link::getAdminLink()` still returns `''` (no `_PS_ADMIN_DIR_`), and front URLs are built for the default
  shop over plain http unless you construct the `Link` yourself → [[configuration-context]].
- `$this->context->cart` is not a usable cart; price calculations that depend on customer group, address or
  cart rules need those set explicitly → [[orders-cart-pricing]].

### Console on shared hosting

Do not make the console the only way to run a job. Typical obstacles: no shell at all; the CLI `php` binary
is a different (often older) version than the web one, or a CGI build that ignores `argv`; `memory_limit` and
extensions differ from the web SAPI; cron runs as a different user than the web server. Core's own
maintenance commands show the range of what merchants may run (`prestashop:module`, `prestashop:mail:generate`,
`prestashop:theme:enable` on all three; `prestashop:config`, `prestashop:debug` from 8.1;
`prestashop:search:index`, `prestashop:feature-flag` on 9.1) — useful in documentation, not something a
module should shell out to.

## Long back-office tasks: AJAX step runner

For imports, exports, reindexing and "fix my data" tools started by an employee. Pattern: the page starts
the job, then JavaScript calls one endpoint repeatedly; each call processes one slice and returns progress.

Server side on the module configuration page — all three `[core: AdminController::postProcess()]`: a request
to `index.php?controller=AdminModules&configure=mymod&ajax=1&action=RunSlice&token=…` is routed to the
module's `ajaxProcessRunSlice()`:

```php
public function ajaxProcessRunSlice()
{
    $report = $this->getRunner()->run(25, (int) Tools::getValue('cursor'));
    header('Content-Type: application/json');
    die(json_encode($report));
}
```

- The URL comes from `$this->context->link->getAdminLink('AdminModules', true, array(), array('configure' =>
  $this->name))` plus `&ajax=1&action=RunSlice`; the admin token is part of it, so the endpoint is employee-only
  without extra work. In a module admin controller (`ModuleAdminController`) the same naming applies:
  `ajaxProcess<Action>()` and `displayAjax<Action>()`.
- Keep state **server-side** (job row with cursor and counters); the browser only says "continue". A reload
  or a second tab must resume, not restart.
- Take the same lock as the cron entry point; answer "busy" instead of running in parallel.
- Slice small enough that one call returns in a few seconds; show `processed / total`, a cancel button, and
  the last error.
- Make the job resumable from cron too: if the tab is closed, the next cron tick finishes it.
- Client-side conventions (which JS helpers, progress UI) → [[back-office]].

### Import and export files

- **Never build a large file in memory.** Write with `fopen()`/`fputcsv()` row by row from an unbuffered or
  paged query; for XML use `XMLWriter` with periodic `flush()`.
- **Generate to a temporary name, then `rename()`** onto the final name — readers (a marketplace fetching
  the feed) never see a half-written file.
- **Serve big generated files statically or stream them** (`readfile()` after closing the session and
  flushing output buffers); do not load them into a Smarty variable or a JSON response.
- **Uploads** for import: validate extension *and* content, store under a module-owned directory with a
  random name, parse in slices by remembering the byte offset (`ftell()`/`fseek()`) → [[security]].
- Product feeds: iterate product ids, load per language/shop with explicit ids, and build URLs with a `Link`
  you configured for https → [[configuration-context]] ("image links are http outside a controller").

### CSV conventions

What core itself writes `[core: AdminController::processExport(), src/Core/Export, CsvResponse]`: separator
`;`, enclosure `"`, UTF-8, **no BOM**. Follow it for anything merchants may re-import, and make separator and
encoding options when the consumer is a spreadsheet:

- Excel opens a UTF-8 CSV correctly only with a BOM (`"\xEF\xBB\xBF"` as the first bytes) or when imported
  through its data wizard. Offer "Excel-compatible" as an option that adds the BOM; strip a BOM on import
  (`ltrim($firstCell, "\xEF\xBB\xBF")`), otherwise the first header never matches.
- Detect or ask for the separator on import (`;` vs `,` vs tab); never assume the server locale.
- `fputcsv()`'s escape-character parameter: pass it explicitly as `''` only on PHP ≥ 7.4; 9.1 core does
  (`fputcsv($fd, $row, ';', '"', '')`), and PHP 7.1–7.3 reject an empty escape. For one code base, branch on
  `PHP_VERSION_ID >= 70400` or leave the default and accept the backslash quirk.
- **Formula injection**: a cell starting with `=`, `+`, `-`, `@` (or tab/CR) is executed by spreadsheets.
  Prefix such customer-supplied values with `'` in exports meant for humans → [[security]].
- Numbers: write `.` decimals without thousands separators; dates as `Y-m-d H:i:s`. Localised formatting
  belongs to display, not to exchange files.
- Line endings: `fputcsv` writes `\n`; some Windows consumers want `\r\n` — make it an option, not a guess.

## Queues in a module table

The portable "message queue" is a table. Shape that covers retries and concurrency:

| Column | Purpose |
|---|---|
| `id_job` (PK, auto-increment) | cursor and ordering |
| `type`, `payload` (JSON text) | what to do; keep the payload small, reference ids rather than copying data |
| `id_shop`, `id_lang` | context to restore when processing |
| `status` (`pending`/`running`/`done`/`failed`) | |
| `attempts`, `available_at` | retry with back-off: `available_at = NOW() + INTERVAL (attempts * attempts) MINUTE` |
| `locked_until`, `locked_by` | claim marker with expiry |
| `last_error`, `date_add`, `date_upd` | diagnosis |
| unique key on a business key (e.g. `type` + `id_order`) | makes enqueueing idempotent (`INSERT IGNORE`) |

- **Enqueue in the hook, work in the job.** A hook such as `actionValidateOrder` must only insert a row; the
  HTTP call to the external system happens in the runner. The customer's checkout never waits for, or fails
  because of, a third party.
- **Claim atomically**: one `UPDATE … SET status='running', locked_by=:token, locked_until=… WHERE
  status='pending' AND available_at <= NOW() ORDER BY id_job LIMIT :n`, then `SELECT … WHERE locked_by=:token`.
  Select-then-update lets two workers take the same rows.
- **Give up visibly**: after N attempts mark `failed`, surface the count in the back office, offer "retry".
- **Prune**: delete `done` rows older than a retention period in the same runner; queues that only grow are
  the usual cause of slow module tables.
- Create the table with an index on (`status`, `available_at`) → [[objectmodel-db]] for DDL and upgrade scripts.

## Outbound HTTP from a job (short)

- Client libraries differ per version: guzzle 5.3 in 1.7.8, 7.5 in 8.1, **not shipped** in 9.1; Symfony
  HttpClient only reliably on 8.1+ `[source: composer.lock]`. A module either bundles its own client
  (scoped) or uses curl → [[webservice-api]] for the full comparison and wrappers.
- `Tools::file_get_contents($url, $use_include_path = false, $stream_context = null, $curl_timeout = 5,
  $fallback = false)` is identical on all three `[core]`; fine for simple GETs, with a 5 s default timeout.
- Always set connect and total timeouts; one hanging partner API must not consume the whole slice budget.
- Treat every call as "may have succeeded even though I saw an error" → idempotency keys / upserts.
- Inbound webhooks (signature checks, replay protection, answering fast and queueing) → [[webservice-api]].

## Filesystem rules

Constants verified in `config/defines.inc.php`:

| Constant | Path | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `_PS_ROOT_DIR_`, `_PS_MODULE_DIR_` | shop root, `modules/` | yes | yes | yes |
| `_PS_CACHE_DIR_` | `var/cache/<env>/` | yes | yes | yes |
| `_PS_UPLOAD_DIR_` | `upload/` | yes | yes | yes |
| `_PS_DOWNLOAD_DIR_` | `download/` | yes | yes | yes |
| `_PS_IMG_DIR_`, `_PS_TMP_IMG_DIR_` | `img/` and its `tmp` subfolder | yes | yes | yes |
| `_PS_PROD_IMG_DIR_` | `img/p/` | yes | yes (alias) | **no** |
| `_PS_PRODUCT_IMG_DIR_` | `img/p/` | **no** | yes | yes |
| `_PS_MAIL_DIR_`, `_PS_PDF_DIR_`, `_PS_TRANSLATIONS_DIR_`, `_PS_CONFIG_DIR_`, `_PS_OVERRIDE_DIR_` | core folders | yes | yes | yes |
| (no constant) logs | `_PS_ROOT_DIR_ . '/var/logs/'` | yes | yes | yes |

Product image directory on all three: `_PS_IMG_DIR_ . 'p/'`.

- **Never write runtime data into the module's own folder.** A module update replaces the folder; and in 9
  the core `modules/.htaccess` blocks web access to `.json`, `.txt`, `.log`, `.yml` there anyway. Exception:
  files that *must* be web-readable under the module URL (a public feed) — put them in a dedicated
  subfolder, recreate on demand, and expect them to vanish on update.
- **Cache-like data** (rebuildable) → `_PS_CACHE_DIR_ . 'mymod/'`; it disappears on cache clear and is
  per-environment (`prod`/`dev` differ).
- **Durable private data** (import files, exports with customer data) → a directory the module creates
  outside any web-served, wiped or replaced location, e.g. `_PS_ROOT_DIR_ . '/var/mymod/'`; create it with
  `mkdir($dir, 0755, true)` at first use (not only at install — restores and migrations lose directories),
  and remove it at uninstall.
- **Public downloads** → never by guessable static URL when the content is private; stream through a
  controller that checks rights.
- Check `is_writable()` and report a readable error in the back office; hosts differ on ownership.
- Use `Tools::deleteDirectory()`, `Tools::copy()` (both on all three) rather than shelling out; `exec()` and
  friends are commonly disabled.
- Temporary files: `tempnam(_PS_CACHE_DIR_, 'mymod')` rather than `sys_get_temp_dir()` (open_basedir
  restrictions), and delete them in a `finally`.

## Dates and time zones

- `config/config.inc.php` calls `date_default_timezone_set(Configuration::get('PS_TIMEZONE'))` — PHP
  `date()`/`time()` formatting follows the **shop** time zone in every entry point that loads it (web, CLI
  scripts, `bin/console`).
- SQL `NOW()` follows the **database server/session** time zone, which core does not align. Core itself
  mixes both (PHP-side `date('Y-m-d H:i:s')` in `ObjectModel`, `NOW()` in raw queries). Inside one feature
  pick one clock: compare `NOW()` with columns written by `NOW()`, or PHP dates with PHP-written columns —
  lock expiry and `available_at` logic breaks by exactly the offset otherwise.
- Store timestamps for external systems in UTC (`gmdate('c')`) and convert at the edges; `date_add`-style
  columns are local shop time with no zone information.
- "Daily at midnight" jobs: decide on shop time, and make the job idempotent per business day (store the
  last processed date) rather than trusting the scheduler to fire exactly once — DST changes and missed
  ticks both happen.
- Schedules driven by the cronjobs module are evaluated with PHP `date()` → shop time zone.

## Feature switches and kill switch

- Every background feature gets a `Configuration` toggle that the runner checks **first**, plus a visible
  "last run / next expected" line. Merchants must be able to stop a misbehaving sync without uninstalling.
- Check `Module::isEnabled($this->name)` in standalone/CLI paths; a disabled module's front controller
  already redirects, but its console command still exists on 9.1 and its cron file still runs.
- A dry-run option (`--dry-run` / `&dry=1`) that reports what would change is the cheapest safety net for
  data-modifying jobs.
- 9.1 has core feature flags (`prestashop:feature-flag` command, feature-flag services); they are a core
  mechanism for core features — module toggles stay in `Configuration` → [[breaking-changes-9]].

## Things between the scheduler and the endpoint

- **HTTP basic auth on staging**: the cron URL needs credentials too (`curl -u`), and so does every
  loopback call the shop makes to itself.
- **CDN / WAF / bot protection**: challenge pages return 200/403 HTML to non-browser callers; allow-list
  the path, or call the origin. A cached 200 from a CDN means the job did not run — send
  `Cache-Control: no-store` and include a changing parameter.
- **Redirect chains**: http→https, non-www→www, shop-URL canonicalisation. `wget` follows redirects, plain
  `curl` does not (`-L`), and a redirected POST becomes a GET. Use the exact canonical URL the module shows.
- **Loopback calls** (the shop requesting its own URL to "start a background task") fail on many hosts: DNS
  resolves to a public IP the server cannot reach from inside, the firewall blocks it, basic auth or the
  maintenance page answers, or the host name does not match `ps_shop_url` and is redirected. Do not build
  features on self-requests; use the queue + cron.
- **Front-office side effects**: a front-controller request initialises cookies/guest tracking like any
  visit. Requests without cookies create no login state, but statistics modules may count them — cron
  callers should send no cookies and a recognisable `User-Agent`.

---

## Traps

- **9.1 blocks `.php` under `modules/` for web access** (Apache `modules/.htaccess`). Standalone cron or
  callback files that worked on 1.7/8 answer 403 → use module front controllers.
- **Cron front controller + maintenance mode = 503** unless `displayMaintenancePage()` is overridden — and
  the cron service usually retries, then alerts, at the worst moment (during an upgrade). Decide per job
  whether running in maintenance is right; for data syncs during an upgrade it usually is *not*.
- **`$ssl = false` controller called over https is redirected to http** (and the reverse) for non-POST
  requests when SSL is enabled.
- **1.7.8 applies all front-office gates in CLI too**; the CLI form of a front controller is reliable only
  from 8.
- **`bin/console` defaults to `dev`**, whatever the back-office debug switch says.
- **Console run as root** leaves root-owned files in `var/cache` and `var/logs`; the next web request fails
  to write them.
- **Hooks silently not delivered in a command** until the legacy context has shop and employee.
- **`PrestaShopLogger::addLog()` drops repeats** — "the cron stopped logging" is often this.
- **A disabled module**: front controller → 302 to home (looks like success to `curl` without `-f`/status
  check); `actionCronJob` → not called; console command → gone on 1.7.8/8.1, still present on 9.1.
- **`Tools::encrypt()` removed in 9** — token code copied from old modules (including the cronjobs module
  itself) fatals.
- **`ajaxDie()` removed in 9** — endpoint code must use `ajaxRender()` and return.
- **Offsets instead of cursors** process some rows twice and skip others as soon as the data set changes
  during the job.
- **Lock without expiry** (flag row, `Configuration` value): one fatal error blocks the job forever.
- **PHP time vs `NOW()`**: lock expiry or retry scheduling compared across the two clocks is off by the
  time-zone difference.
- **`_PS_PROD_IMG_DIR_` is gone in 9, `_PS_PRODUCT_IMG_DIR_` missing in 1.7.8** — build the path from
  `_PS_IMG_DIR_ . 'p/'`.
- **Module services on 9.1 are loaded for installed modules, active or not** — a broken `services.yml` in a
  disabled module still breaks the container.
- **Files written into the module folder** disappear on module update and, on 9, are not web-readable when
  they end in `.json`/`.txt`/`.log`.
- **IP allow-lists** based on `Tools::getRemoteAddr()` can be bypassed with `X-Forwarded-For` behind a
  local proxy.

## Tips and tricks

- One runner class, three thin entry points (front controller, console command, `actionCronJob`). Test the
  runner directly; the entry points have almost nothing to break.
- Print the ready-to-copy crontab line and URL on the configuration page, with the token and `--env=prod`
  already in it, and a "Run now" button that calls the AJAX step runner.
- Show "last successful run: 3 h ago" and warn when it exceeds twice the expected interval — most "the
  module does not sync" tickets are "cron was never configured".
- Return `done: false` when the time budget ran out; external schedulers can then call again immediately
  instead of waiting for the next tick.
- `GET_LOCK` names are per database server: include the table prefix or shop id when several shops share
  one server.
- For jobs that must not run during maintenance, do not override `displayMaintenancePage()` and treat 503
  as "skipped" in monitoring.
- In the token check accept the token from a header as well (`$_SERVER['HTTP_X_MYMOD_TOKEN']`) so merchants
  who care can keep it out of access logs.
- When a job changes catalogue data in bulk, disable per-item cache clearing/indexing where core allows it
  and run one reindex/cache clear at the end → [[performance]].
- Use `php bin/console list --env=prod` after installing the module on each version to confirm the command
  is registered — it is the fastest check that `services.yml` compiles there.
- Keep CLI output plain and line-oriented; one JSON line per run is greppable and parseable.

## Sources

- https://devdocs.prestashop-project.org/9/modules/concepts/commands/ — module console commands: since 1.7.5, `Command` class, `console.command` tag in the module's `config/services.yml` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/development/components/console/ — list of core console commands — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/1.7.8.11/bin/console, …/8.1.6/bin/console, …/9.1.4/bin/console — default `dev` environment, `--env`, `--app-id` (9.1), bootstrap through `config/config.inc.php` — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/1.7.8.11/app/AppKernel.php (and 8.1.6, 9.1.4) — kernel includes active modules' `vendor/autoload.php`; container parameters for active/installed modules — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/1.7.8.11/composer.lock (and 8.1.6, 9.1.4) — Symfony 3.4 / 4.4 / 6.4, guzzle 5.3.4 / 7.5.0 / absent, lock and http-client availability — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/cronjobs/dev/cronjobs.php and …/controllers/admin/AdminCronJobsController.php — `actionCronJob` contract, `getCronFrequency()`, hourly comparison, `Tools::encrypt` usage — accessed 2026-12-23
- Core files read: `classes/controller/FrontController.php`, `ModuleFrontController.php`, `Controller.php`, `AdminController.php`, `classes/Tools.php`, `classes/shop/Shop.php`, `classes/PrestaShopLogger.php`, `classes/log/FileLogger.php`, `classes/exception/PrestaShopException.php`, `config/config.inc.php`, `config/defines.inc.php`, `modules/.htaccess`, `src/Adapter/LegacyContextLoader.php`, `src/PrestaShopBundle/Command/*`, `src/PrestaShopBundle/DependencyInjection/Compiler/LoadServicesFromModulesPass.php`, `src/PrestaShopBundle/EventListener/**/MultishopCommandListener.php`, `src/PrestaShopBundle/Resources/config/services/adapter/context.yml`; native modules read: ps_facetedsearch, gsitemap, ps_checkout (1.7.8 tree), ps_apiresources (9.1 tree)

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
