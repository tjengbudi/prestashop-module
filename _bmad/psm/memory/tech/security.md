# Security — writing modules that are not vulnerable (1.7.8 / 8.1 / 9.1)

Answers: which coding patterns get PrestaShop modules compromised, what the core helpers really do
(and do not do) on each version, and how to review a module before release. Neighbouring topics:
controller plumbing in [[front-office]] and [[back-office]], SQL/ObjectModel mechanics in
[[objectmodel-db]], cron and webhook entry points in [[cron-cli-integrations]], payment-specific
checks in [[payment-modules]], speed in [[performance]].

Evidence tags: `[core]` verified in the 1.7.8.11 / 8.1.6 / 9.1.4 source, `[native]` seen in a native
module, `[docs]` documentation only, `[advisory]` Friends-of-Presta security advisory.

---

## 1. What actually gets exploited

Root-cause classes extracted from the public module advisories (about 90 titles sampled across
2020–2026, 24 read in full). SQL injection is by far the largest group (roughly two advisories out
of three); almost every critical one is reachable **without any login**.

| # | Class (CWE) | How it typically appears in a module | Section |
|---|---|---|---|
| 1 | SQL injection (89) | `Tools::getValue()` concatenated into SQL in a front controller or a standalone `ajax.php`; value quoted but not escaped, or escaped but not quoted | §3 |
| 2 | Missing authentication (306) | admin work done in `init()` / constructor (runs before the access check), or in a standalone PHP file that only bootstraps `config.inc.php` | §2 |
| 3 | Unrestricted upload → RCE (434/94) | front controller moves `$_FILES` into the module folder keeping the client file name | §7 |
| 4 | Path traversal (22/36/73) | `readfile($dir . Tools::getValue('name'))`, a path taken from a (base64/JSON) request parameter | §7 |
| 5 | XSS (79) | guest input stored raw, printed raw in a back-office list/template; `nofilter` on database content | §4 |
| 6 | IDOR / broken access (639/284) | front controller changes or shows an order/cart/customer by id without ownership check | §6 |
| 7 | Guessable or leaked token (305/330) | token derived from public data, printed in front-office HTML, empty when the config key is missing | §5 |
| 8 | Exposed files (200/359/552/532) | logs, CSV/XML exports, API dumps with credentials in a web-readable module folder with predictable names | §7 |
| 9 | SSRF (918) | endpoint fetches a URL from a request parameter | §8 |
| 10 | Code/command injection (94/78) | writing request data into a `.php` file (translations, config), `exec()` with request data | §8 |
| 11 | Business-logic bypass (358) | order marked paid from a customer-controlled return URL instead of a verified server-to-server confirmation; silent login without verifying the e-mail owner | [[payment-modules]] |
| 12 | Vulnerable bundled dev dependency | `vendor/phpunit/.../eval-stdin.php` shipped in the release zip (CVE-2017-9841) | §2 |

Two facts from the advisories worth remembering: (a) "the admin folder name is secret" and "the file
sits in a CSS folder" protected nobody; (b) an old vulnerable file **survives a module upgrade**
because the zip is extracted over the existing folder — delete removed entry points in an upgrade
script ([[module-lifecycle]]).

---

## 2. Entry points — who can reach your code

| Entry point | Reachable by | Gate you get for free | Gate you must add |
|---|---|---|---|
| `ModuleFrontController` | anyone | module must be active (constructor redirects otherwise) `[core]`; `$auth = true` → login required | CSRF token on writes, ownership checks, secret token for cron/webhook |
| `ModuleAdminController` | logged-in employee with a valid token | login + token + tab *view* right for page rendering | `access('edit'/'delete')` inside every `postProcess`/`ajaxProcess*`/`process*` |
| `getContent()` | employee | login + token | `$this->getPermission('configure')` before saving (see below) |
| Hook methods | whoever triggers the page | nothing — hooks run for guests too | treat `$params` and request data as untrusted |
| Standalone `*.php` in the module folder | anyone, even when the module is disabled | **nothing** | do not ship them |
| Files under `modules/<name>/` (logs, exports, uploads, `vendor/`) | anyone who guesses the URL | nothing on nginx; `.htaccess` only on Apache | keep data out of the web root |

### `Controller::run()` order — the rule behind the worst advisories

`init()` → `checkAccess()` → `setMedia()` → `postProcess()` → `initHeader()` → `viewAccess()` →
`initContent()` → `displayAjax*()`/`display()` — identical on all three versions
`[core] classes/controller/Controller.php`.

- `init()` (and the constructor) run **before** `checkAccess()`. A controller that dispatches its
  action from `init()` and ends with `die()` never reaches the token check. This is the pattern of
  the 2026 critical "missing authentication → RCE" advisory `[advisory]`. Put every action in
  `postProcess()` or later, and always call `parent::init()`.
- On 1.7.8 / 8.1 the employee login redirect lives in `AdminController::init()`
  (`!$this->context->employee->isLoggedBack()` → redirect to `AdminLogin`); on 9.1 that block is gone
  and authentication is done by the Symfony firewall before the legacy controller is built `[core]`.
  A subclass that overrides `init()` without calling the parent loses the gate on 1.7.8 / 8.1.
- `viewAccess()` only guards `initContent()`. `postProcess()` — and therefore every `ajaxProcess*` /
  `process*` method — runs **before** it, for any logged-in employee with a valid token, including
  read-only profiles `[core] AdminController::postProcess()`.
- In `FrontController::init()` the `$auth` redirect is likewise inside `init()`; an override that
  skips `parent::init()` makes `$auth = true` meaningless.

```php
// ModuleAdminController: every state-changing handler checks the profile itself.
public function ajaxProcessSaveItem()
{
    if (!$this->access('edit')) {            // 'view' | 'add' | 'edit' | 'delete'
        header('HTTP/1.1 403 Forbidden');
        die(json_encode(array('error' => 'forbidden')));
    }
    $id = (int) Tools::getValue('id_item');
    // ...
}
```

`AdminController::access($action)` exists on all three and resolves to the tab roles
(`ROLE_MOD_TAB_<CLASS>_READ|CREATE|UPDATE|DELETE`) `[core]`. `$this->context->employee->isSuperAdmin()`
and `Module::getPermissionStatic($id_module, 'view'|'configure'|'uninstall')` also exist on all three.

### `getContent()` is gated differently per version

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Who serves the configure page | legacy `AdminModulesController` | legacy `AdminModulesController` | Symfony `ModuleController::configureModuleAction` |
| Declared gate | `access('edit')` **and** `$module->getPermission('configure')` | same | `#[AdminSecurity]` = *any* of read/create/update/delete on `ADMINMODULESSF_` |
| Module-class `ajaxProcess<Action>()` via `controller=AdminModules&configure=<name>&ajax=1&action=<Action>` | yes (`AdminController::postProcess`) | yes | no legacy `AdminModulesController` shipped — do not rely on it |

`[core] controllers/admin/AdminModulesController.php` (1.7.8, 8.1),
`src/PrestaShopBundle/Controller/Admin/Improve/ModuleController.php` (9.1). Portable rule: in
`getContent()`, before writing anything, `if (!$this->getPermission('configure')) { return $this->displayError(...); }`;
put AJAX in a `ModuleAdminController`, not in the module class.

### Direct access guard and `index.php` stubs

```php
if (!defined('_PS_VERSION_')) {
    exit;
}
```

First statement of **every** PHP file (main class, controllers, classes, upgrade scripts). It stops
a file from being executed outside PrestaShop (path disclosure, half-initialised code). It is **not**
authentication: a file that includes `config/config.inc.php` itself has `_PS_VERSION_` defined
`[advisory]`. An `index.php` in every folder only prevents directory listing; it does not protect the
other files in that folder.

No standalone entry files. `ajax.php`, `cron.php`, `download.php` in the module root are the single
most frequent location of advisories: they run even when the module is disabled or uninstalled-but-
not-deleted, bypass maintenance mode, shop context and the token machinery, and they stay on disk
after upgrades. Use a `ModuleFrontController` (`$link->getModuleLink($module, $controller, $params)`)
or a `ModuleAdminController`. Native modules still ship a few legacy cron files
(`[native] ps_facetedsearch/ps_facetedsearch-price-indexer.php`) — not a pattern to copy.

Release zip: `composer install --no-dev`; no `tests/`, no `vendor/phpunit`, no `.git`, no `.env`,
no dumps ([[distribution-quality]]).

---

## 3. SQL — the tools, precisely

| Tool | What it does `[core]` | What it does **not** do |
|---|---|---|
| `(int) $v`, `(float) $v` | the only safe way to put a number in SQL | — |
| `pSQL($s, $htmlOK = false)` = `Db::getInstance()->escape()` | escapes `\ NUL \n \r \x1a ' "`; then **`strip_tags()`** unless `$htmlOK` | does not add quotes; returns numeric input (`is_numeric`) untouched; does not escape `%` `_` (LIKE) or backticks |
| `bqSQL($s)` | `pSQL()` + escapes backticks — for identifiers inside `` ` `` | does not validate that the identifier exists; whitelist instead |
| `Db::escape($s, $html_ok, $bq_sql)` | the implementation of both | — |
| `Db::insert($table, $data)` / `Db::update()` | escapes **table and column names only**; wraps each value in `'…'` verbatim | **does not escape values** — every value must already be `pSQL()`/cast. `$where` is raw SQL |
| `Db::delete($table, $where, $limit)` | `$limit` cast to int | `$where` raw |
| `DbQuery` | prefixes + backticks table names in `from()`/`*Join()`, casts `limit()` | `select()`, `where()`, `having()`, `orderBy()`, `groupBy()`, join `ON` are raw strings |
| `ObjectModel::add()/update()` | formats every field by `$definition` type (`TYPE_INT` → int, `TYPE_STRING` → `pSQL`, `TYPE_HTML` → `purifyHTML` + `pSQL(…, true)`) and runs `validateFields()` | `TYPE_NOTHING` passes the value through raw; `TYPE_HTML`/`TYPE_SQL` keep tags |
| `PrestaShopCollection::where($field, $op, $value)` | formats `$value` by the field type | `sqlWhere()`, `sqlOrderBy()`… are raw |

All of the above are identical on 1.7.8, 8.1 and 9.1 (`config/alias.php`, `classes/db/Db.php`,
`classes/db/DbQuery.php`, `classes/ObjectModel.php`).

Vulnerable → safe:

```php
// 1. Quoted but not escaped  (the classic advisory diff: add pSQL)
$sql = "... WHERE reference = '" . Tools::getValue('ref') . "'";          // injectable
$sql = "... WHERE reference = '" . pSQL(Tools::getValue('ref')) . "'";    // ok

// 2. Escaped but not quoted — pSQL() cannot help: "1 OR 1=1" contains nothing to escape
$sql = '... WHERE id_order = ' . pSQL(Tools::getValue('id_order'));       // injectable
$sql = '... WHERE id_order = ' . (int) Tools::getValue('id_order');       // ok

// 3. IN (...) lists
$ids = array_filter(array_map('intval', (array) Tools::getValue('ids')));
if ($ids) { $sql = '... WHERE id_product IN (' . implode(',', $ids) . ')'; }

// 4. ORDER BY / column / direction — never escape, always whitelist
$allowed = array('date_add', 'total', 'reference');
$by  = in_array(Tools::getValue('orderby'), $allowed, true) ? Tools::getValue('orderby') : 'date_add';
$way = strtolower((string) Tools::getValue('orderway')) === 'asc' ? 'ASC' : 'DESC';
$sql .= ' ORDER BY `' . bqSQL($by) . '` ' . $way;

// 5. LIKE — escape wildcards after pSQL
$q = addcslashes(pSQL((string) Tools::getValue('q')), '%_');
$sql = "... WHERE name LIKE '%" . $q . "%'";

// 6. Db::insert — values are NOT escaped for you
Db::getInstance()->insert('mymod_item', array(
    'id_customer' => (int) $customer->id,
    'label'       => pSQL($label),
    'body'        => pSQL($html, true),      // keeps tags: purify/validate before, escape on output
));
```

### `Tools::getValue()` — what it does and does not sanitise

Identical body on all three versions `[core] classes/Tools.php`:

- reads `$_POST[$key]` first, then `$_GET[$key]` (POST wins), else the default;
- for strings: strips NUL bytes (`%00`, `\0`) — nothing else. No trimming, no escaping, no type check;
- **returns arrays as they are** (`?id[]=1` or `?id[x]=…`). Anything that expects a string must
  check `is_string()` first: `Validate::is*()` regex helpers, `strcmp`, `hash_equals`,
  `Tools::hash()` raise `TypeError` on PHP 8 with an array (HTTP 500), and on PHP 7 they return
  `NULL`/`false` with a warning — which loose comparisons then accept;
- returns `false` (not `null`) when the key is absent and no default is given.

`Tools::getIsset()`, `Tools::isSubmit()` and `Tools::getAllValues()` (= `$_POST + $_GET`, raw) also
exist on all three. `Tools::safePostVars()` exists on 1.7.8 / 8.1 only (removed in 9.1).

### `Validate::is*` — useful members and surprises

Present on all three unless noted `[core] classes/Validate.php`:

| Member | Accepts | Surprise |
|---|---|---|
| `isInt` | `(string)(int)$v === (string)$v` | negative numbers pass; **`false` passes** (so a missing `Tools::getValue` passes); `''` and `'05'` fail |
| `isUnsignedInt` / `isUnsignedId` | 0 … 4294967295 | `0` is a valid "id" |
| `isArrayWithIds` | non-empty array of ids > 0 | — |
| `isBool` | `null`, bool, `'0'`, `'1'` | `null` passes |
| `isFloat` | `(string)(float)$v == (string)$v` | loose numeric-string comparison: `'1e3'` and `' 1'` pass — cast with `(float)` before use |
| `isGenericName`, `isMessage`, `isReference` | anything without `<>{}` (and `;=` for reference) | quotes pass → not safe for SQL or for an HTML attribute |
| `isCleanHtml($html, $allow_iframe)` | blacklist: `<script`, `on*=` handlers, `script:`, and (unless allowed) `iframe/form/input/embed/object` | a blacklist, not a sanitiser — still escape or purify |
| `isUrl` | chars `[~:#,$%&_=().? +-@/a-zA-Z0-9\pL\pS]` | **no scheme check**: `javascript:alert(1)` and relative paths pass |
| `isAbsoluteUrl` | `http(s)://…` or `//…` | **empty string passes**; protocol-relative `//evil.tld` passes |
| `isFileName` / `isDirName` | `[a-zA-Z0-9_.-]` | `..`, `.htaccess`, `x.php` pass; `isDirName('')` passes |
| `isOrderBy` | `` `?word`?(.`?word`?) `` | proves shape, not that the column is yours |
| `isOrderWay` | `asc`, `desc`, **`random`** | never concatenate it; map to `ASC`/`DESC` yourself |
| `isTableOrIdentifier`, `isModuleName`, `isControllerName`, `isHookName`, `isConfigName` | `[a-zA-Z0-9_-]` | good as identifier shape checks |
| `isMd5`, `isSha1` | 32 / 40 hex chars | — |
| `isJson` | anything `json_decode` accepts | `'123'`, `'"x"'`, `'null'` are valid JSON |
| `isSerializedArray` | `a:N:{…}` shape only | not a safety check for `unserialize` |
| `isLoadedObject($o)` | object with a truthy `id` | says nothing about class or ownership |
| `isEmail`, `isPhoneNumber`, `isPostCode`, `isDate`, `isColor` | as named | `isDate` accepts `Y-m-d` and `Y-m-d H:i:s` only |

All regex members use `$` without the `D` modifier, so a value ending in a newline (`"abc\n"`)
still validates. Cast or `trim()` before use.

Per-version removals: `isPasswd` (gone in 8.1), `isPasswdAdmin`, `isPlaintextPassword`, `isAnything`
(gone in 9.1). Added in 8.1: `isPositiveInt`, `isValidObjectClassName`, `isAcceptablePasswordLength`,
`isAcceptablePasswordScore`. Added in 9.1: `isGtin`, `isRequiredWhenActive`.

### Multi-statements and upgrade scripts

`PDO::MYSQL_ATTR_MULTI_STATEMENTS` is meant to be set from `_PS_ALLOW_MULTI_STATEMENTS_QUERIES_`,
default `false` on all three `[core] classes/db/DbPDO.php, config/defines.inc.php`. Where that works,
stacked queries (`; DROP …`) fail, which is why advisories say upgrading PrestaShop limits — but does
not stop — SQL injection: `UNION SELECT` and blind extraction still work.

**It does not work on 9.1.** Measured on the pinned images on 2026-12-23: `Db::execute('DO 1; DO 2')`
fails with a syntax error on 8.1.6 and **returns `true` on 9.1.4** with the constant still `false`.
Cause: since 9.1.0 `DbPDO` merges the connection options with `array_merge()`, which renumbers the
integer attribute keys, so the multi-statement switch never reaches PDO (details and the second effect —
silent error mode — in [[objectmodel-db]], "Failure behaviour"). The code is the same in every release from 9.1.0 to 9.2.2 (tags read on 2026-12-24; only 9.1.4 was
executed), so upgrading within 9.1 or to 9.2 does not restore the protection.
Consequence: on 9.1 an SQL injection in a module can stack `UPDATE`/`DELETE`/`INSERT` statements, so
the "limited to reading" assumption does not hold there. Treat every injection finding as full
read-write compromise on 9.1 and never weigh a fix as less urgent because "stacked queries are off".

Consequence for module install/upgrade SQL: **one statement per `Db::execute()` call** — a `.sql`
file must be split. In `upgrade/upgrade-x.y.z.php`: no request data in SQL at all; identifiers built
from `_DB_PREFIX_` constants only; make each statement idempotent (check `SHOW COLUMNS … LIKE` or
`information_schema` before `ALTER TABLE`); return `false` on failure so the upgrade is retried
([[module-lifecycle]], [[objectmodel-db]]).

---

## 4. Output and XSS

### Is auto-escaping on?

| Rendering context | 1.7.8 | 8.1 | 9.1 | Source |
|---|---|---|---|---|
| Front-office Smarty (theme + module templates rendered on the front) | **on** | **on** | **on** | `config/smartyfront.config.inc.php`: `$smarty->escape_html = true` |
| Back-office legacy Smarty (`getContent()` templates, `ModuleAdminController`, admin hooks, helpers) | **off** | **off** | **off** | `config/smartyadmin.config.inc.php` never sets it |
| PDF templates | off | off | off | `classes/pdf/PDF.php`: `escape_html = false` |
| Twig (Symfony back office, module Twig templates) | on | on | on | Twig HTML auto-escape default `[docs]`; the `raw` filter disables it |

The same `.tpl` behaves differently depending on where it is rendered: `{$name}` is escaped in a
front hook and **raw in a back-office hook**. Write the explicit modifier everywhere:

- `{$v|escape:'html':'UTF-8'}` (or `'htmlall'`) — on the front the registered `escape` modifier
  detects `escape_html` and returns the string untouched, so there is no double encoding; in the
  back office it really escapes `[core] smartyEscape() in config/smarty.config.inc.php`.
- `{$v nofilter}` switches auto-escape off. Legitimate only for HTML your own PHP built from escaped
  parts, or rich text that was purified. A `nofilter` on address data was enough for a core-module
  advisory (stored XSS chained from another module's SQL injection) `[advisory]`.
- `{$html|cleanHtml nofilter}` prints the value only if `Validate::isCleanHtml()` accepts it,
  otherwise prints nothing (registered modifier on all three).

Per output context (forms marked *portable* are correct in both regimes):

- **HTML text** — `{$v|escape:'html':'UTF-8'}` (*portable*); bare `{$v}` is safe on the front only.
- **HTML attribute** — `title="{$v|escape:'html':'UTF-8'}"` (*portable*); always quote the attribute.
- **URL attribute** (`href`, `src`, `action`) — build the URL in PHP with `$link->…`, validate the
  scheme there, then escape as an attribute.
- **JS value inside `<script>`** — `var x = {$v|json_encode nofilter};` (*portable*; the classic
  theme prints its own variables this way).
- **JSON in a `data-*` attribute** — `data-x="{$arr|json_encode|escape:'html':'UTF-8'}"`
  (*portable*). On the front `data-x="{$arr|json_encode}"` is enough because auto-escape encodes
  the quotes (`[core] themes/classic/templates/catalog/_partials/product-details.tpl`).
- **Instead of an inline script** — `Media::addJsDef(array('mymod' => $data))` in PHP (all three);
  the theme prints it with `json_encode nofilter`
  (`[core] themes/classic/templates/_partials/javascript.tpl`).

`{$v|escape:'javascript'}` on the front is HTML-escaped again by the auto-filter, so quotes arrive
as entities inside `<script>` — use `json_encode` instead. `json_encode` with default flags escapes
`/`, so `</script>` cannot terminate the block.

In PHP: `Tools::safeOutput($s)` = `strip_tags` + `htmlentities(ENT_QUOTES, UTF-8)`;
`Tools::htmlentitiesUTF8($s)` = `htmlentities` (recurses into arrays); both on all three. Do not pass
their result to a front template variable (double encoding).

### Back-office helpers print some fields raw

`[core] admin-themes/default/template/helpers/list/list_content.tpl` (same on all three):

- `HelperList` / `$fields_list` columns are escaped by default, **except** columns declared with
  `'callback'`, `'float'` or `'active'` — these print `{$tr.$key}` raw. A callback must return
  already-escaped HTML: `return '<span>' . Tools::safeOutput($value) . '</span>';`
- `HelperForm` prints `label`, `desc`, `hint` raw (`helpers/form/form.tpl`). Never build them from
  database or request data without escaping.

This is the "guest writes, employee reads" stored XSS: a front form field (review author, contact
name, order note, chat nickname) stored raw and shown in a back-office grid. In the back office a
script runs with the employee's session and token and can install a module or create an admin
`[advisory]`. Rate it as critical, not as "just XSS".

### Rich text

- `Tools::purifyHTML($html)` exists on all three, but: it returns the input unchanged when
  `PS_USE_HTMLPURIFIER` is off, and it configures HTMLPurifier with `HTML.Trusted = true` (the
  permissive profile meant for trusted authors) `[core] classes/Tools.php`. It tidies merchant
  content; it is not a sanitiser for visitor input.
- For visitor-supplied text: store plain text (`strip_tags`, or `pSQL()` without the HTML flag, or
  an ObjectModel `TYPE_STRING` field) and escape on output. Do not accept HTML from guests.
- For merchant-supplied HTML (employee with rights): ObjectModel `TYPE_HTML` + `validate =>
  'isCleanHtml'`, print with `nofilter`.

---

## 5. Tokens and CSRF

### Back office

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Tools::getAdminToken($string)` | `md5(_COOKIE_KEY_ . $string)` | same | **returns the Symfony CSRF token** of the logged-in employee whenever the Symfony container exists (argument ignored); legacy hash only as fallback |
| `Tools::getAdminTokenLite('AdminMyTab')` | hash of tab name + tab id + employee id | same | same call, Symfony token as above |
| Legacy controller check (`AdminController::checkToken`) | `Tools::getValue('token') === $this->token` | same | that, **or** `UserTokenManager::isTokenValid()` (accepts `_token` or `token`) |
| Symfony routes | `_token` query parameter, checked by `TokenizedUrlsListener` | same | same (`EventListener/Admin/`) |
| Symfony access rules | `@AdminSecurity` annotation | annotation | `#[AdminSecurity]` attribute (annotation classes still present) |

`[core] classes/Tools.php, classes/controller/AdminController.php,
src/PrestaShopBundle/Security/Admin/UserTokenManager.php`.

- Never compute an admin token yourself and never compare it yourself. Build URLs with
  `$this->context->link->getAdminLink('AdminMyTab', true, array(), array('action' => 'x'))` and let
  the controller check. A hand-made `md5(_COOKIE_KEY_ . …)` token breaks on 9.1.
- Tokens are CSRF protection, not authentication. `checkToken()` returns `true` for everyone when
  `PS_SECURITY_TOKEN` is off or the environment variable `_TOKEN_=disabled` is set `[core]
  src/Core/Feature/TokenInUrls.php` — the login session is the authentication.
- The admin token must never appear in front-office HTML, e-mails or logs.

### Front office

`Tools::getToken(false)` = `md5(_COOKIE_KEY_ . $customer->id . $customer->passwd)`; exposed to
templates as `{$static_token}` and to JS as `prestashop.static_token`; `Tools::getToken()` (no
argument) adds `$_SERVER['SCRIPT_NAME']` → `{$token}`. Identical on all three `[core]`.

Properties and limits:

- For a visitor who is **not logged in** the customer id and password are empty, so the token is the
  same constant for every anonymous visitor of the shop. It only protects logged-in customers.
- It changes when the customer changes password, not per session and not per form.
- `FrontController::isTokenValid()` returns `true` when the merchant switched `PS_TOKEN_ENABLE` off,
  and compares with `strcasecmp(...) == 0`. On PHP 7 (1.7.8 shops) a non-string `token[]=`
  makes `strcasecmp` return `NULL`, and `NULL == 0` is true.

So for a state-changing front action (POST only):

```php
public function postProcess()
{
    if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
        return;
    }
    $sent = Tools::getValue('token');
    if (!is_string($sent) || !hash_equals(Tools::getToken(false), $sent)) {
        $this->errors[] = $this->trans('Invalid token', array(), 'Shop.Notifications.Error');
        return;
    }
    // ... ownership checks (§6), then the write
}
```

### Secret token for a cron or webhook URL

Availability `[core]`:

| Helper | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Tools::hash($s)` = `md5(_COOKIE_KEY_ . $s)` | yes | yes (typed `string`: an array/`null` argument is a `TypeError`) | yes (same) |
| `Tools::encrypt($s)` (alias of `hash`) | yes, deprecated | yes, deprecated | **removed** |
| `Tools::hashIV()` / `encryptIV()` | both | both | `hashIV` only |
| `Tools::getBytes($n)` | yes | deprecated | **removed** → `random_bytes($n)` |
| `Tools::passwdGen($len, $flag)` | yes (flags as strings `'ALPHANUMERIC'`, `'NUMERIC'`, `'NO_NUMERIC'`, `'RANDOM'`) | yes (+ `Tools::PASSWORDGEN_FLAG_*` constants, same string values) | yes |
| `random_bytes()`, `hash_equals()`, `hash_hmac()` | PHP ≥ 7.0 — available everywhere | | |

`passwdGen` draws from `openssl_random_pseudo_bytes` on all three (returns `false` for length ≤ 0);
it is acceptable for tokens, but note the alphabet mapping is not uniform. Pass the flag as the
string literal to stay 1.7.8-compatible.

The native idiom `substr(Tools::hash('mymodule/cron'), 0, 10)` compared with `!=`
(`[native] gsitemap, ps_facetedsearch`) gives a 40-bit token that is identical for the life of the
shop, cannot be rotated and is compared loosely. Prefer a random secret you can rotate:

```php
// install() — and a "regenerate" button in the configuration page
Configuration::updateGlobalValue('MYMOD_CRON_TOKEN', bin2hex(random_bytes(24)));

// controllers/front/cron.php
class MymodCronModuleFrontController extends ModuleFrontController
{
    public function postProcess()
    {
        $expected = (string) Configuration::getGlobalValue('MYMOD_CRON_TOKEN');
        $sent = Tools::getValue('token');
        if (!Tools::isPHPCLI()
            && ($expected === '' || !is_string($sent) || !hash_equals($expected, $sent))) {
            header('HTTP/1.1 403 Forbidden');
            exit;
        }
        // ... work; print nothing that reveals configuration
        exit;
    }
}
```

The `$expected === ''` test matters: an advisory describes an endpoint that was open on every shop
where the token key was missing or empty `[advisory]`. For webhooks prefer a signature over the raw
body: `hash_equals(hash_hmac('sha256', file_get_contents('php://input'), $secret), $header)`
— and still treat the payload as untrusted (re-fetch the payment/shipment status from the provider's
API before changing an order) ([[payment-modules]], [[cron-cli-integrations]]).

---

## 6. Authorisation — does this visitor own that object?

Front controllers receive ids from the URL. Loading the object proves nothing.

```php
// Order: owner is the logged-in customer, or the caller knows the order's secure_key (guest link)
$order = new Order((int) Tools::getValue('id_order'));
$customer = $this->context->customer;
$key = Tools::getValue('secure_key');

$owns = Validate::isLoadedObject($order) && (
    ($customer->isLogged() && (int) $order->id_customer === (int) $customer->id)
    || (is_string($key) && $key !== '' && hash_equals((string) $order->secure_key, $key))
);
if (!$owns) {
    header('HTTP/1.1 404 Not Found');   // same answer as "does not exist"
    exit;
}
```

- This mirrors `[core] controllers/front/PdfInvoiceController.php` (customer id match **or**
  matching `secure_key`) and `OrderConfirmationController` (`key` must equal `$order->secure_key`).
  The core compares with `!=`; use `hash_equals`.
- `Customer::isLogged($withGuest = false)` is `false` for guest accounts unless you pass `true`
  (all three). `$auth = true` on a front controller rejects guests on 8.1 / 9.1; `$guestAllowed` is
  honoured only by 1.7.8's `FrontController::init()` and no longer declared in 9.1 `[core]`.
- Guest order lookup without login: `Order::getByReferenceAndEmail($reference, $email)` (all
  three) — the pattern of the core guest-tracking page. Rate-limit it; a reference alone is not a
  secret.
- Cart: `(int) $cart->id_customer === (int) $customer->id`, and for anonymous carts only
  `$this->context->cart` — never a cart id from the request. `Cart`, `Order` and `Customer` all
  carry `secure_key`.
- Address: `Customer::customerHasAddress($id_customer, $id_address)` (all three; checks
  `deleted = 0`).
- Module-owned rows (wishlists, tickets, uploads): put `id_customer` in the `WHERE` clause of every
  read, update and delete — not only in the list query.
- Never accept `id_customer`, `id_employee`, a price, a discount or an order state from the request
  for the current actor; derive them from the context/cart. "Change order status" or "log in as
  customer" endpoints on the front office were two of the sampled advisories.
- Enumeration: sequential ids in URLs (`?id_ticket=41`) invite scraping even with checks; expose a
  random public key column for guest-reachable resources.

---

## 7. Files — uploads, downloads, deletes, logs

### Uploads

`ImageManager::validateUpload($file, $maxFileSize = 0, $types = null, $mimeTypeList = null)` (all
three) — returns **`false` when the file is valid** and an error string otherwise. It checks size,
the last extension against a whitelist (default `gif jpg jpeg jpe png`, + `webp` on 8.1 / 9.1) and
the detected MIME type. Two weak spots `[core] classes/ImageManager.php`:

- when server-side detection yields nothing, `regular file` or `text/plain`, `isRealImage()` falls
  back to the **client-supplied** `$file['type']`;
- on 8.1 / 9.1 the default MIME list contains `image/svg+xml` (SVG = script container) while the
  extension list does not — pass your own lists.

`Uploader` (all three) checks the extension list only (`// TODO check mime type` in the source) and
`upload()` saves under the **original file name** unless you pass a destination.

Safe pattern:

```php
$file = isset($_FILES['attachment']) ? $_FILES['attachment'] : null;
if (!$file || !is_uploaded_file($file['tmp_name'])) { /* reject */ }
$error = ImageManager::validateUpload($file, 2 * 1024 * 1024, array('jpg', 'jpeg', 'png'),
    array('image/jpeg', 'image/png'));
if ($error) { /* reject, $error is a translated message */ }
$ext  = strtolower(pathinfo($file['name'], PATHINFO_EXTENSION));
$name = bin2hex(random_bytes(16)) . '.' . $ext;          // never the client name
$dir  = _PS_ROOT_DIR_ . '/var/modules/mymodule/uploads/';  // not under /modules/
if (!is_dir($dir)) { mkdir($dir, 0755, true); }
move_uploaded_file($file['tmp_name'], $dir . $name);
// store $name + original label (escaped on output) + owner id in the module table
```

- Whitelist extensions; never blacklist `php`. For non-image documents check
  `finfo_file()`/`mime_content_type()` against a whitelist as well.
- Storage: the official guidance is not to write into `/modules` at all — `var/modules/<name>/` for
  persistent files, `var/cache/<env>/modules/<name>/` for disposable ones `[docs]`. Files that must
  be public (product-related images) go under `img/` or `upload/` with a random name.
- `.htaccess` (`Deny from all`, or `php_flag engine off`) only helps on Apache; **nginx ignores it**.
  Assume the folder is world-readable and non-PHP-executing only if you have verified the server —
  otherwise serve private files through a controller.
- Uploaded images shown in the back office: re-encode with `ImageManager::resize()` to strip
  payloads when feasible.

### Downloads and any path built from input

```php
$name = basename((string) Tools::getValue('file'));               // strips directories
if (!preg_match('/^[a-f0-9]{32}\.(pdf|jpg|png)$/', $name)) { /* 404 */ }
$path = realpath($dir . $name);
if ($path === false || strpos($path, realpath($dir) . DIRECTORY_SEPARATOR) !== 0) { /* 404 */ }
// + ownership check from §6, then readfile()
```

Better: never take a file name from the request — take an id, load the row (with the owner in the
`WHERE`), and use the stored name. `Validate::isFileName()` is not enough (`..` passes). Advisories
in this class used a plain `name` parameter, and a base64-encoded JSON blob whose inner path was
never checked — decoding does not make a value trusted.

### Deleting

`Tools::deleteDirectory($dirname, $delete_self = true)` is recursive with no base-directory check
`[core]`. An empty or attacker-influenced suffix (`_PS_MODULE_DIR_ . $this->name . '/' . $sub`)
deletes far more than intended. Resolve with `realpath()` and assert the prefix before calling it;
never pass request data.

### Logs and exports

- Do not write logs, CSV/XML exports, API request dumps or backups under `modules/<name>/`.
  Predictable names (`export.csv`, `log-<timestamp>.xml`) are found by scanners; the sampled
  advisories leaked carrier API credentials and customer tables this way.
- Use `PrestaShopLogger::addLog($message, $severity, $errorCode, $objectType, $objectId)` (all
  three; lands in the back-office Logs page) or a file under `var/logs/`. Mask tokens, passwords,
  card data and full API payloads **before** logging; log ids, not personal data.
- Debug logging must be off by default and must not be the code path for errors (one advisory: the
  exception handler dumped the full request, credentials included, regardless of the debug flag).
- Exports for the merchant: generate on demand and stream from a `ModuleAdminController`
  (`header('Content-Disposition: attachment')`), nothing left on disk.

---

## 8. Redirects, outbound requests, deserialisation, code execution

### Open redirect

`Tools::redirect($url)` sends any absolute `http(s)://` URL as is (all three). Non-absolute input is
treated as a controller name and rebuilt with `Link::getPageLink()`. 1.7.8 decides "absolute" with
`strpos($url, 'http://') === false` anywhere in the string; 8.1 / 9.1 anchor it with
`^https?://` `[core]`. `Tools::redirectAdmin($url)` sends the string raw on 1.7.8 / 8.1 and
normalises it against the admin base on 9.1. `Tools::redirectLink()` is deprecated in 8.1 and
removed in 9.1.

For a `back`/`return_url` parameter the core uses `Tools::urlBelongsToShop($url)` (all three; see
`AuthController`). It returns `true` when the URL has **no scheme or no host**, so
protocol-relative `//evil.tld/x` and `javascript:…` are accepted — safe only if the value then goes
through `Tools::redirect()` (which rebuilds non-absolute input), not through `header('Location: …')`
or an `href`. Simplest robust rule: accept only a controller name or a path you whitelist, or
require `strpos($url, $this->context->link->getBaseLink()) === 0`.

### SSRF and merchant-configured URLs

`Tools::file_get_contents($url, $use_include_path, $stream_context, $curl_timeout = 5, $fallback)`
(all three) treats everything that does not match `/^https?:\/\//` (case-sensitive) as a **local
file** and hands it to PHP's `file_get_contents()` — so a request-controlled argument reads
`/etc/passwd`, `php://…`, `phar://…`. HTTP(S) goes through cURL with peer verification, 5 s connect
timeout, `$curl_timeout` total, and follows up to 5 redirects `[core]`.

- Never fetch a URL that comes from the request. If the feature needs it (import by URL, avatar,
  oEmbed), fetch only from a whitelist of hosts.
- For merchant-configured endpoints (API base URL, webhook target): validate at save time —
  `parse_url()`, scheme `https` only, host not an IP literal in private/loopback/link-local ranges
  (`filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_NO_PRIV_RANGE | FILTER_FLAG_NO_RES_RANGE)` on the
  resolved address), no credentials in the URL, fixed path appended by code. Disable redirect
  following or re-validate each hop. Never echo the raw response to the browser.
- Keep TLS verification on (`CURLOPT_SSL_VERIFYPEER`, `CURLOPT_SSL_VERIFYHOST = 2`); "verify off"
  was a contributing weakness in a 2026 advisory.

### Deserialisation

`unserialize()` on request, cookie or third-party data is object injection. `Tools::unSerialize()`
exists on all three but on 1.7.8 and 8.1 it is only a regex guard in front of plain
`unserialize()`; only 9.1 adds `['allowed_classes' => false]` `[core]`. Portable rule: store and exchange `json_encode` /
`json_decode($s, true)`; when legacy data must be read, `unserialize($s, array('allowed_classes'
=> false))`. `phar://` paths reaching file functions are the same bug on PHP 7.

### Code and command execution

No `eval`, `assert($string)`, `create_function`, `preg_replace` with `/e`, no `include` of a path
built from input, no writing request data into a `.php` file (translation/config "generators" —
write JSON or use `Configuration`). No `exec`/`system`/`passthru`/`shell_exec`/backticks with
request-derived arguments; if a binary is unavoidable, fixed command + `escapeshellarg()` on every
argument and no user-controlled file names.

---

## 9. Secrets, personal data, passwords, cookies, headers

- **Secrets** (API keys, webhook secrets, tokens): `Configuration` (server-side only). Never assign
  them to Smarty, `Media::addJsDef`, `data-*` attributes or HTML comments; never return them from a
  front AJAX endpoint; show them masked in the configuration form (`type => 'password'`, keep the
  old value when the field is submitted empty); never log them. Publishable/public keys are the only
  keys allowed in JS.
- **`_COOKIE_KEY_`** is the shop-wide secret behind every legacy token and password pepper. Never
  expose `md5(_COOKIE_KEY_ . <public value>)` for values an attacker can choose — MD5 with a secret
  prefix is extendable; use `hash_hmac('sha256', $data, _COOKIE_KEY_)` when you need a keyed hash.
- **Passwords**: never store or compare them yourself. Hash/verify through
  `PrestaShop\PrestaShop\Core\Crypto\Hashing` (`hash()`, `checkHash()`, `isFirstHash()` — all three;
  bcrypt first, legacy MD5 accepted on verify) obtained with
  `ServiceLocator::get('\\PrestaShop\\PrestaShop\\Core\\Crypto\\Hashing')` `[core]`
  `[native] psgdpr`. `Customer::getByEmail($email, $plaintextPassword)` is the supported login
  check. `Validate` password helpers differ per version (see §3 and [[breaking-changes-9]]).
- **Silent login / account linking** (social login, express checkout): a flow that logged the
  visitor in from provider-supplied data without sufficient validation was a critical 2025
  account-takeover advisory `[advisory]`. Rule: log a customer in only for an e-mail address the
  identity provider asserts as verified, verify the provider response server-side, and never
  create-or-login from data the browser relays.
- **Cookies**: `$this->context->cookie->mymod_x = $value;` stores into PrestaShop's encrypted,
  checksummed, `HttpOnly` cookie with `SameSite` from `PS_COOKIE_SAMESITE` `[core]
  classes/Cookie.php`; values must be scalars without `|` or `¤` (exception otherwise), and the whole
  cookie is limited to ~4 KB and sent on every request — store an id, not data. A cookie you set
  with `setcookie()` gets none of this: set `secure`, `httponly`, `samesite` yourself and never
  trust its content.
- **Headers / CSP**: no `Content-Security-Policy`, `X-Frame-Options` or HSTS header is emitted by
  the core code of any of the three versions (searched in `classes/`, `controllers/`, `config/`,
  `src/`); these are server or merchant decisions. Write CSP-friendly output anyway: no inline event
  handlers, data through `Media::addJsDef`/`data-*`, scripts as files. Do not send your own
  security headers globally from a module.
- **Client IP**: `Tools::getRemoteAddr()` returns the first `X-Forwarded-For` entry when
  `REMOTE_ADDR` is private or loopback `[core]` — behind a proxy the value is client-controlled.
  Fine for statistics; not for allow-lists or rate-limit keys.

### GDPR — the psgdpr contract

Verified in the native `psgdpr` module (1.4.3, shipped with all three) `[native] psgdpr/psgdpr.php`:

| Hook | When | Payload | Expected return |
|---|---|---|---|
| `registerGDPRConsent` | registration only — psgdpr lists the modules hooked on it to offer a consent checkbox | — (empty method is enough) | — |
| `displayGDPRConsent` | you call it in your form: `{hook h='displayGDPRConsent' id_module=$id_module}` | `id_module` | checkbox HTML (psgdpr renders it) |
| `actionExportGDPRData` | data export (BO, or customer's PDF/CSV) | `(array) $customer` **or** `array('email' => …)` **or** `array('phone' => …)` | `json_encode($rows)` — list of associative rows |
| `actionDeleteGDPRCustomer` | erasure request | `(array) $customer` **or** `array('email' => …)` | `json_encode(true)` or a JSON string message |

```php
public function hookActionDeleteGDPRCustomer($customer)
{
    if (!empty($customer['id'])) {
        Db::getInstance()->delete('mymod_item', 'id_customer = ' . (int) $customer['id']);
    }
    if (!empty($customer['email']) && Validate::isEmail($customer['email'])) {
        Db::getInstance()->delete('mymod_lead', "email = '" . pSQL($customer['email']) . "'");
    }
    return json_encode(true);
}
```

The payload is the customer object cast to array (public properties as keys: `id`, `email`, …; the
core adds `cookie` and `cart`), so handle all three shapes. psgdpr calls each module individually
with `Hook::exec($hook, $customer, $id_module)`. Any module table holding a customer id, e-mail,
phone, address or IP must answer both hooks ([[hooks-reference]]).

---

## Traps

- **`pSQL()` without quotes is not protection** (all versions). `'… = ' . pSQL($v)` is injectable;
  numbers need a cast, strings need `'…'` around the `pSQL`.
- **`Db::insert()` / `Db::update()` do not escape values** (all versions). An array built straight
  from `Tools::getValue()` is an injection even though no SQL string is visible in the module.
- **`pSQL()` silently alters data**: `strip_tags` removes everything from a `<` that starts a tag
  (`"a <b"` → `"a "`). JSON, HTML, templates and regexes stored through `pSQL()` /
  `Configuration::updateValue()` without the `$html = true` flag come back damaged — and with the
  flag they come back as raw HTML you must escape on output.
- **`ImageManager::validateUpload()` returns `false` for a valid file.** `if (validateUpload(...))`
  means "there is an error".
- **Same template, two escaping regimes**: a hook template rendered on the front is auto-escaped;
  the same file rendered from a back-office hook is not (all versions).
- **`HelperList` `callback` columns are raw** (all versions) — the usual place of back-office
  stored XSS.
- **`Tools::getAdminToken()` on 9.1 ignores its argument** and returns the Symfony token; code that
  recomputes `md5(_COOKIE_KEY_ . …)` to validate a back-office request fails there.
- **`ajaxProcess*` runs for read-only employees** (all versions): the tab's *view* right is checked
  after `postProcess()`.
- **`getContent()` on 9.1 is reachable with any permission level on the module manager**; on
  1.7.8 / 8.1 the legacy controller required edit + configure. Check `getPermission('configure')`.
- **Work in `init()` or the constructor is unauthenticated** (all versions), and `die()` there hides
  it from every later check.
- **`Tools::getToken(false)` is a shop-wide constant for anonymous visitors** (all versions);
  `isTokenValid()` is switchable off by the merchant and type-unsafe on PHP 7.
- **`Tools::encrypt()`, `Tools::getBytes()`, `Tools::redirectLink()`, `Tools::safePostVars()` do not
  exist on 9.1** — fatal error only on that version. Use `Tools::hash()`, `random_bytes()`,
  `Tools::redirect()`.
- **`Tools::hash()` with a non-string** (array from `Tools::getValue`, `null`) is a `TypeError` on
  8.1 / 9.1 and a silent `md5(key . 'Array')` on 1.7.8.
- **Two classes are called `Hashing`.** `PrestaShop\PrestaShop\Core\Crypto\Hashing` (all versions)
  is the password API (bcrypt + legacy verify). `PrestaShop\PrestaShop\Core\Security\Hashing`
  (8.1 / 9.1 only) is a bare `md5($salt . $value)` used by `Tools::hash()` — importing the wrong one
  stores passwords as salted MD5.
- **`Tools::file_get_contents()` is also a local file reader** (all versions).
- **`Tools::urlBelongsToShop('//evil.tld')` is `true`** (all versions).
- **`Validate::isUrl('javascript:alert(1)')` is truthy**; `Validate::isInt(false)` is `true`;
  `Validate::isFileName('..')` is truthy (all versions).
- **`.htaccess` protection disappears on nginx**, and `index.php` stubs never protected sibling
  files.
- **An "empty expected token" compares equal to an empty sent token.** Always reject when the stored
  secret is empty.
- **Old entry files survive upgrades.** Removing `ajax.php` from the new zip does not remove it from
  shops; delete it in an upgrade script.
- **Dev-mode-only behaviour**: `Tools::file_get_contents()` throws on failure only when
  `_PS_MODE_DEV_` is on; `Module::getInstanceByName()` throws on an invalid name only in dev mode.
  Security checks must not depend on an exception that production does not raise.

## Tips and tricks

- Cast at the door: read every request value once at the top of the handler into a typed local
  (`$id = (int) Tools::getValue('id');`, `$q = trim((string) Tools::getValue('q'));` after an
  `is_string` check) and never touch `Tools::getValue` again below. Reviews become a top-of-function
  read.
- For JSON bodies: `json_decode(file_get_contents('php://input'), true)`, check
  `is_array()`, then pick fields by name with casts. Never `extract()` or loop keys into SQL
  columns/Configuration names.
- Answer forbidden and not-found identically (same status, same body) so ids cannot be probed.
- Give every guest-reachable row a random public key (`bin2hex(random_bytes(16))`, unique index)
  and put *that* in URLs and e-mails.
- One private method `denyUnlessOwner($object)` / `denyUnlessCan($action)` per controller, called
  first in each handler, beats scattered inline checks.
- Front AJAX that only reads public catalogue data needs no token; front AJAX that writes needs the
  static token **and** a logged-in/ownership check — the token alone identifies nobody.
- Keep `nofilter` greppable and rare: each occurrence should have a PHP-side comment naming where
  the HTML was built or purified.
- Use `Media::addJsDef` for data and attach behaviour in a JS file: no inline `<script>` blocks to
  escape, and the module stays compatible with a merchant's CSP.
- Field lengths are a mitigation: a `VARCHAR(32)` author name leaves little room for a payload.
- To test an endpoint, replay it (a) logged out, (b) logged in as another customer, (c) as a
  read-only employee, (d) with `param[]=x` instead of `param=x`, (e) with the module disabled.
  Five requests find most of §1.
- Advisories recommend merchants add WAF rules (OWASP CRS 942 SQLi, 941 XSS, 933 PHP, 931 RFI) and
  warn they break back offices. A module that sends raw SQL fragments, base64 blobs or HTML in
  request parameters will be the one that gets blocked — send ids and plain values.

---

## Security review checklist

Run per module, top to bottom; each "no" is a finding with `file:line`.

1. **Inventory entry points**: front controllers, admin controllers, `getContent()`, every hook
   method that reads request data, and any other `.php` reachable by URL. Standalone entry files → finding.
2. Every PHP file starts with the `_PS_VERSION_` guard; every folder has `index.php`; release zip
   has no dev dependencies, tests, VCS data, logs or exports.
3. No action is dispatched from a constructor or `init()`; every overridden `init()` calls the parent.
4. Each admin `postProcess` / `process*` / `ajaxProcess*` checks `access('edit'|'delete'|'add')`;
   `getContent()` checks `getPermission('configure')` before saving.
5. Each front write: POST only, static token verified with `hash_equals`, actor derived from context.
6. Each object loaded from a request id is checked for ownership (customer id or `secure_key`);
   module tables are filtered by `id_customer` in read, update and delete.
7. Each SQL statement: numbers cast, strings `'` + `pSQL` + `'`, identifiers whitelisted,
   `Db::insert/update` values escaped, no request data in `ORDER BY`/`LIMIT` without cast/whitelist.
8. Each request value used as a string passed an `is_string` check (or a cast) first.
9. Back-office templates escape every variable; `HelperList` callbacks and `HelperForm` labels
   return escaped HTML; every `nofilter` / `|raw` is justified.
10. Guest-writable fields are stored as plain text and escaped where employees read them.
11. Uploads: extension + MIME whitelist, random name, outside `/modules`, size limit, owner recorded.
12. Downloads/deletes: no path from the request; `basename` + pattern + `realpath` prefix check.
13. Cron/webhook: random stored secret, constant-time compare, rejects empty secret, prints nothing
    sensitive; webhook payload verified by signature or re-fetched from the provider.
14. Redirect targets are whitelisted; outbound URLs are fixed or validated; TLS verification on;
    timeouts set ([[performance]]).
15. No `unserialize` on external data, no `eval`/`exec` family, no PHP file written at runtime.
16. Secrets never reach templates, JS, logs or front AJAX responses; logs carry no personal data.
17. Tables with personal data answer `actionExportGDPRData` and `actionDeleteGDPRCustomer`.
18. No API that is missing on one target version (§5 table, Traps).
19. Removed/renamed entry files are deleted by an upgrade script.

## `grep` patterns that find the usual holes

Run from the module root. Hits are candidates to read, not verdicts. Patterns are single-quoted
for the shell; a `.` stands for "either quote character".

```sh
G() { grep -rnE --include='*.php' "$@"; }
T() { grep -rnE --include='*.tpl' "$@"; }

# --- SQL ---------------------------------------------------------------------------------
G '(SELECT|INSERT|UPDATE|DELETE|WHERE|ORDER BY|LIMIT)[^;]*Tools::getValue' .   # request data concatenated into SQL
G '(=|IN \(|LIMIT|ORDER BY) *. *\. *pSQL\(' .                                  # pSQL where a cast or quotes are needed
G -e '->(insert|update)\(' .                                                   # helper writes: is every value escaped?
G '(executeS?|getRow|getValue|query)\([^)]*\$' .                               # variables inside SQL calls
G '\$_(GET|POST|REQUEST|COOKIE|FILES|SERVER)\[' .                              # raw superglobals

# --- entry points and access -------------------------------------------------------------
G 'config/config\.inc\.php|/init\.php' .                                       # standalone entry files
grep -rL '_PS_VERSION_' --include='*.php' .                                    # files without the guard
G 'function (init|__construct)\(' controllers/                                 # then look for die|exit|Tools::getValue inside
G 'function ajaxProcess' .                                                     # each body must call access(
G '(==|!=) *Tools::getValue\(.(token|key|secure_key|hash)' .                   # loose token comparison
G 'md5\(|sha1\(|uniqid\(|mt_rand\(|[^_]rand\(|time\(\)' .                      # near token|key|secret = home-made token
G 'Tools::(encrypt|encryptIV|getBytes|redirectLink|safePostVars|jsonEncode|jsonDecode)\(' .   # missing on 9.1

# --- files -------------------------------------------------------------------------------
G '\$_FILES|move_uploaded_file|->upload\(' .                                   # uploads
G '(readfile|fopen|file_get_contents|file_put_contents|unlink|copy|rename|include|require)[^;]*(Tools::getValue|\$_)' .
G 'deleteDirectory\(|rmdir\(' .                                                # recursive delete
G '(file_put_contents|fopen|fwrite)[^;]*(_PS_MODULE_DIR_|dirname\(__FILE__\)|__DIR__)' .       # writes inside the module folder
find . -name '*.log' -o -name '*.csv' -o -name '*.sql' -o -name '*.bak' -o -name '.env' -o -name 'eval-stdin.php'

# --- execution, deserialisation, outbound ------------------------------------------------
G 'unserialize\(|unSerialize\(|phar://' .
G '\b(eval|assert|create_function|exec|shell_exec|system|passthru|popen|proc_open)\(' .
G '(CURLOPT_URL|file_get_contents\(|->request\()[^;]*\$' .                     # outbound request with a variable URL
G 'VERIFYPEER[^;]*(false|0)|VERIFYHOST[^;]*(false|0)|verify_peer.? *=> *false' .
G '(Tools::redirect|header\(.Location)[^;]*(Tools::getValue|\$_)' .            # open redirect

# --- output ------------------------------------------------------------------------------
T 'nofilter' .                                                                 # every hit needs a justification
T '\{\$[^}|]+\}' views/templates/admin                                         # unescaped variables in admin templates
grep -rn --include='*.twig' '|raw' .
G -e '.callback. *=>' -e '.float. *=> *true' .                                 # raw HelperList columns
G '(addJsDef|assign)\([^;]*(KEY|SECRET|TOKEN|PASSWORD)' .                      # secrets sent to the browser

# --- personal data -----------------------------------------------------------------------
grep -rnE 'id_customer|email|phone' --include='*.sql' --include='*.php' sql/ upgrade/ 2>/dev/null   # tables with personal data …
G 'hookAction(Delete|Export)GDPR' .                                            # … versus GDPR hooks implemented
```

---

## Sources

- https://security.friendsofpresta.org/ (listing pages 1, 3, 5, 8, 11, 14, 17, 20, 22, 24) — distribution of root-cause classes — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2026/11/14/revsliderprestashop-cve-2026-117360.html — dispatch in `init()` before `checkAccess()`, standalone entry files, old files surviving upgrades — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2026/05/21/upsshipping-cve-2026-39079.html — exposed logs with credentials, unconditional logging, TLS verification off — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2026/02/16/advancedpopupcreator-cve-2025-69633.html and https://security.friendsofpresta.org/modules/2023/03/09/dpdfrance.html — SQL injection diffs (missing `pSQL`), token printed on the front office, multi-query note — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2024/06/20/productsalert.html — front controller SQL injection, `pSQL`/`strip_tags` remark — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2025/10/23/ps_checkout.html and https://security.friendsofpresta.org/modules/2024/07/26/paypal.html — business-logic classes (silent login, payment status) — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2025/05/22/appagebuilder.html, https://security.friendsofpresta.org/modules/2024/02/06/lgsitemaps.html — path traversal through request parameters — accessed 2026-12-23
- https://security.friendsofpresta.org/core/2025/01/22/ps_contactinfo.html and https://security.friendsofpresta.org/modules/2023/02/07/stored-xss.html — `nofilter` on stored data, front-to-back stored XSS impact — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2024/06/18/jamarketplace.html — unauthenticated upload in a front controller `init()` — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2024/01/09/totloyaltyadvanced.html, https://security.friendsofpresta.org/modules/2023/10/26/superuser.html, https://security.friendsofpresta.org/modules/2024/06/18/loginascustomerpro.html — IDOR, missing back-office check, empty-token exposure — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2024/06/18/livechatpro.html, https://security.friendsofpresta.org/modules/2024/03/12/ultimateimagetool.html — predictable tokens, PHP written from request data — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2024/03/14/ordersexport.html, https://security.friendsofpresta.org/modules/2023/10/31/facebookconversiontrackingplus.html — exposed exports/download scripts — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2023/11/02/boninstagramcarousel.html, https://security.friendsofpresta.org/modules/2023/10/25/franfinance.html — SSRF, OS command injection — accessed 2026-12-23
- https://security.friendsofpresta.org/dependancies/2020/01/07/phpunit-CVE-2017-9841.html (title via listing) — dev dependency shipped in modules — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/good-practices/ — cast + `pSQL`/`bqSQL`, tokens on cron files, no external AJAX files, storage under `var/` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/controllers/front-controllers/ — `$auth`, `$ssl`, `ajax` parameter, `getModuleLink` — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
