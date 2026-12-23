# Performance — modules that do not slow the shop down (1.7.8 / 8.1 / 9.1)

Answers: what a module costs on every request, which core caches exist and how they really behave,
how to query, render, batch and call third parties without hurting page time, and how to measure.
Neighbouring topics: SQL/ObjectModel API in [[objectmodel-db]], hook list in [[hooks-reference]],
asset registration details in [[front-office]] and [[theme-integration]], cron entry points in
[[cron-cli-integrations]], profiler set-up in [[debugging-tooling]], safe coding in [[security]].

Rule zero: measure first (§12), optimise the measured hot spot, measure again with the same method.
A module that is 0.5 % of page time has nothing to optimise.

Evidence tags: `[core]` verified in the 1.7.8.11 / 8.1.6 / 9.1.4 source, `[native]` seen in a native
module, `[docs]` documentation only.

---

## 1. Cost model — what a module pays for on a request

1. **Hook lookup is cheap.** All hook registrations are loaded once per request and kept in memory;
   `Hook::exec()` on a hook nobody listens to returns almost immediately
   `[core] classes/Hook.php::getHookModuleExecList`.
2. **The module is instantiated the first time one of its hooks fires** on that request:
   `Module::getInstanceByName()` does `include_once modules/<name>/<name>.php` (plus the override
   file check) and runs the constructor; the instance is then reused for the whole request
   (`Module::$_INSTANCE`) `[core] classes/module/Module.php`. So the constructor runs **once per
   request**, but on **every** request where any of the module's hooks is executed — for a module on
   `displayHeader`, `actionFrontControllerSetMedia`, `actionDispatcher` or `displayBackOfficeHeader`
   that means every page, AJAX calls included.
3. **Everything at file scope of the main file runs then too**: `require_once
   __DIR__ . '/vendor/autoload.php'` registers the module's Composer autoloader and loads every
   `autoload.files` entry of every dependency, on every page.
4. **Each hooked method call** adds: the exception check against the current controller, your
   method, and for display hooks the Smarty fetch.
5. **Per-row hooks multiply**: `actionGetProductPropertiesBefore` / `After` /
   `AfterUnitPrice` fire once per product row of every listing on the page (all three versions,
   `[core] classes/Product.php::getProductProperties`); `overrideImageLink` / `adaptImageLink`
   (9.1 only) fire once per image URL built `[core] classes/Link.php::getImageLink`. A query inside
   such a handler is an N+1 by construction.

### What the constructor must not do

The constructor is for metadata: `name`, `tab`, `version`, `author`, `need_instance`,
`ps_versions_compliancy`, `bootstrap`, `parent::__construct()`, then `displayName`, `description`,
`confirmUninstall` (translated).

- No SQL (`Db::…`, `new ObjectModel($id)`, `Module::isInstalled()` of other modules in a loop).
- No `Configuration::updateValue()` — it is a write (and fires a hook on 9.1) on every page.
- No HTTP call, no file scan (`glob`, `scandir`), no `file_exists` loops, no session start.
- No building of option lists, form definitions or large translated arrays — move them to lazy
  getters used by `getContent()` only.
- No service-container access (`$this->get(...)`): the constructor also runs in contexts where the
  container you expect is not the one built (install, CLI, module list) ([[services-di]]).
- `Configuration::get()` is fine (array lookup, §2), but do not *decide* things with it here; decide
  in the hook.

### `need_instance`

`$this->need_instance = 0` tells the back-office module list it may use the cached `config.xml`
metadata instead of instantiating the module `[core] Module::getModulesOnDisk`. It does **not**
affect hook execution or the front office. Set `0` unless the module needs to show a warning in the
module list (then `1`, and keep the constructor cheap).

### Hook choice and early returns

| Need | Use | Avoid |
|---|---|---|
| Add CSS/JS on some front pages | `actionFrontControllerSetMedia` + page check | `displayHeader` printing `<script>`/`<link>` tags |
| Add CSS/JS on some admin pages | `actionAdminControllerSetMedia` + controller check | `displayBackOfficeHeader` on every admin page |
| React to data changes | specific `actionObject<Class>AddAfter` / `UpdateAfter` / `DeleteAfter`, `actionProductUpdate`, `actionValidateOrder` | `actionDispatcher` + own change detection |
| Output on one page type | the page's own display hook (`displayProductAdditionalInfo`, `displayShoppingCartFooter`, …) | `displayFooter` + `if (page == …)` |
| Per-product data in listings | preload once per page, read from a static map in the per-row hook | query inside `actionGetProductProperties*`, `displayProductListReviews`, `displayProductPriceBlock` |

Cheapest checks first, before any query or object load:

```php
public function hookActionFrontControllerSetMedia($params)
{
    $controller = $this->context->controller;
    if (!Configuration::get('MYMOD_ENABLED')                  // array lookup
        || !isset($controller->php_self)
        || !in_array($controller->php_self, array('product', 'cart'), true)) {
        return;
    }
    $controller->registerJavascript(
        'modules-mymodule-front',
        'modules/' . $this->name . '/views/js/front.js',
        array('position' => 'bottom', 'priority' => 200)
    );
}
```

`php_self` is the page identifier of core front controllers (`index`, `category`, `product`,
`cart`, `order`, …); module front controllers have no `php_self` — test
`$controller instanceof ModuleFrontController` and `$controller->page_name`
(`module-<module>-<controller>`). In the back office test `$controller->controller_name` or
`Tools::getValue('configure') === $this->name` `[docs]`. A merchant can also exclude a hook from
controllers in the Positions page; the core applies that list before instantiating your module
`[core] Hook::exec`.

`displayHeader` runs inside `FrontController::initContent()`, which is also executed for **AJAX
requests of every front controller** (cart refresh, faceted search, module endpoints) on all three
versions `[core]`. A `displayHeader` handler should return immediately when
`$this->context->controller->ajax` is true.

---

## 2. `Configuration` — free to read, not free to store

- First `Configuration::get()` of the request runs **one** query that loads the whole
  `configuration` table joined with `configuration_lang` into static arrays; every later `get()`,
  `getMultiple()`, `hasKey()` is an array lookup — same on all three `[core]
  classes/Configuration.php::loadConfiguration`. There is no need to "cache" configuration values
  in your own static.
- Consequence: **every row is loaded on every request of the shop**. Do not store blobs there
  (JSON catalogues, HTML fragments, logs, cached API responses, per-customer or per-product keys).
  Hundreds of `MYMOD_PRODUCT_<id>` keys slow every page of the shop, including pages where the
  module is not involved. Use a module table.
- `Configuration::updateValue()` skips the write when the value is unchanged; otherwise it is
  1–3 queries per key (and per language for multilang values). There is no batch write API —
  saving 30 settings is 30+ queries, acceptable in `getContent()`, not in a front hook.
- Never write configuration from a front-office request path (counters, "last seen", rate limits):
  concurrent requests race, and with a query cache enabled each write invalidates cached queries on
  that table.
- A value written during a request is visible to later `get()` calls of the same request
  (`Configuration::set()` updates the static arrays), but other PHP workers keep their copy until
  their next request.

---

## 3. The cache layers and what each one really does

| Layer | Lifetime / scope | API | Use for |
|---|---|---|---|
| Per-request static cache | one PHP request, one process | `Cache::store($key, $value)`, `Cache::retrieve($key)`, `Cache::isStored($key)`, `Cache::clean($pattern)` | memoising a query or computation called several times in one page |
| Object cache of `ObjectModel` | one request (built on the layer above) | automatic in `new Foo($id, $id_lang)` | avoid re-loading the same entity |
| Query result cache | shared, until a write through `Db` touches the table | automatic in `executeS/getRow/getValue` when `_PS_CACHE_ENABLED_` | nothing you opt into — you must survive it (see dangers) |
| Smarty template cache | shared, until cleared | `isCached()` / `fetch(…, $cacheId)` / `_clearCache()` | rendered HTML of hooks whose output depends only on catalogue/config state (§4) |
| Symfony cache component | what you configure (filesystem, array) | PSR-6 `getItem/save` | persisted computed data, third-party API responses (§3.3) |
| Module table | permanent | SQL | precomputed/aggregated data that must survive cache clears |

### 3.1 `Cache::store` / `retrieve` — exact semantics

Identical on all three `[core] classes/cache/Cache.php`:

- A plain static array. Nothing is shared between requests or workers.
- **Hard cap**: when the array holds more than 1000 entries the *whole* array is emptied before the
  next store. The core itself fills it (object cache, hook lists, product covers…), so on a heavy
  page your entry can vanish at any time. Always code `isStored()` → compute → `store()`; never
  assume a previous `store()` is still there.
- `isStored()` is `isset()`: a stored `null` reads as "not stored" and is recomputed forever. Store
  `false` or an empty array for negative results.
- `Cache::clean('mymod_*')` supports `*` wildcards (regex scan over all keys); `Cache::clean($key)`
  removes one key; `Cache::clear()` empties everything.
- Namespace keys with the module name and every input that changes the result:
  `'mymod_stock_' . (int) $id_product . '_' . (int) $id_shop`.

```php
$key = 'mymod_badges_' . (int) $idProduct . '_' . (int) $this->context->language->id;
if (!Cache::isStored($key)) {
    Cache::store($key, (array) Db::getInstance(_PS_USE_SQL_SLAVE_)->executeS($sql));
}
$badges = Cache::retrieve($key);
```

A private `static $cache = array();` in your own class has the same lifetime without the 1000-entry
wipe — prefer it for data that must stay for the request; use `Cache::store` when other code needs
to invalidate it by pattern.

### 3.2 The query cache (`_PS_CACHE_ENABLED_`)

`Cache::getInstance()` returns the engine named by `_PS_CACHING_SYSTEM_`; `CacheMemcached`,
`CacheMemcache`, `CacheApc` (APCu), `CacheXcache` are present on all three `[core]
classes/cache/`. It is **off by default** (`_PS_CACHE_ENABLED_` = 0) and on such shops
`executeS/getRow/getValue` always hit MySQL — there is no per-request result cache inside `Db`.

When a merchant enables it, `Db::executeS()` (array mode), `getRow()` and `getValue()` store each
result under a hash of the SQL text and serve it until a write **through `Db`** (`insert`, `update`,
`delete`, `execute`) names one of the tables of the query `[core] Db.php, Cache.php::setQuery /
deleteQuery`. Dangers for module code:

- **Time- and randomness-dependent SQL is frozen**: `WHERE date_to > NOW()`, `ORDER BY RAND()`,
  `CURDATE()` — the cached rows are served until someone writes to the table. Pass
  `$use_cache = false` (`executeS($sql, true, false)`, `getRow($sql, false)`,
  `getValue($sql, false)`) or compute the date in PHP so the SQL text changes.
- **Decisions need fresh reads**: locks, idempotency checks, stock, "already processed?" — always
  `$use_cache = false`.
- **Writes that bypass `Db`** (another application, a DBA, a second shop instance with a local APCu
  cache) are never seen.
- Queries naming a table whose prefixed name *starts with* a blacklisted name are never cached:
  `cart`, `cart_cart_rule`, `cart_product`, `connections`, `connections_source`,
  `connections_page`, `customer`, `customer_group`, `customized_data`, `guest`, `pagenotfound`,
  `page_viewed`, `employee`, `log` — the test is a substring match on `_DB_PREFIX_ . name`, so
  `ps_customer_thread` or a module table called `ps_cart_extra` are excluded too.
- Every cached result also maintains a per-table key index; write-heavy module tables thrash it.
  For tables you write on most requests (statistics, queues) read with `$use_cache = false`.
- `Db::getInstance()->disableCache()` / `enableCache()` switch the behaviour for the connection —
  use around batch jobs.
- Calling `Cache::getInstance()` yourself needs care (may be `null`, key length limits) — prefer
  §3.3 for module-owned shared caching ([[cross-version-patterns]]).

### 3.3 A shared cache a module can rely on on all three versions

The Symfony Cache component ships with the core on all three (core code references
`Symfony\Component\Cache\Adapter\*`). Using it directly — not through a container service — works in
front office, back office and CLI alike:

```php
use Symfony\Component\Cache\Adapter\FilesystemAdapter;

$pool = new FilesystemAdapter('mymodule', 3600, _PS_CACHE_DIR_ . 'mymodule'); // namespace, ttl, dir
$item = $pool->getItem('rates_' . md5($zone . '|' . $currencyIso));
if (!$item->isHit()) {
    $item->set($this->computeRates($zone, $currencyIso));   // must be serialisable
    $pool->save($item);
}
$rates = $item->get();
```

- Use the PSR-6 calls shown (`getItem`, `isHit`, `set`, `save`, `deleteItem`, `clear`); they are
  stable across the Symfony versions bundled with the three targets.
- `_PS_CACHE_DIR_` is `var/cache/<env>/` on all three `[core] config/defines.inc.php`; "Clear
  cache" in the back office deletes it, which is the behaviour you want for a cache. Data that must
  survive belongs in a module table or `var/modules/<name>/` `[docs]`.
- Keys: `[A-Za-z0-9_.]` only (PSR-6 reserves `{}()/\@:`) — hash composite keys.
- Container services: `prestashop.static_cache.adapter` (an `ArrayAdapter`, per request, public) is
  defined on all three but only in the Symfony container `[core]
  src/PrestaShopBundle/Resources/config/services/core/cache.yml`; framework pools such as
  `cache.app` are private and need injection in a module service `[docs]`. Neither is part of the
  reduced front-office container (built from `config/services/front/` + `common.yml`), so the
  direct adapter above is the portable choice.
- Filesystem caches are per server. On multi-server hosting each node warms its own copy —
  acceptable for derived data, wrong for anything that must be consistent (use the database).

---

## 4. Smarty template cache for hook output

Worth it when the output is the same for many visitors and computing it costs queries (menus,
featured lists, banners, static blocks). Pattern of the native modules
(`[native] ps_banner, ps_customtext, ps_linklist`):

```php
public function hookDisplayHome($params)
{
    $tpl = 'module:mymodule/views/templates/hook/home.tpl';
    $cacheId = $this->getCacheId('mymodule|home');       // first segment = module name
    if (!$this->isCached($tpl, $cacheId)) {
        $this->smarty->assign(array('items' => $this->loadItems()));   // queries only on a miss
    }
    return $this->fetch($tpl, $cacheId);
}

public function hookActionProductUpdate($params) { $this->_clearCache('*'); }
```

Facts `[core] classes/module/Module.php, classes/Tools.php` (same on all three unless noted):

- `isCached()` is always `false` and nothing is stored when the merchant's `PS_SMARTY_CACHE` is
  off (`Tools::enableCache()` returns early). The pattern still works, just uncached — never put
  logic that must run *only on a miss* (counters, writes) inside the `if`.
- `getCacheId($name)` builds `name|ssl|shop|group|groups|lang|currency|country`, each part only
  when the corresponding feature is active (multishop, groups, multilanguage, multicurrency). It
  does **not** include customer id, cart, device, page, product id, or any module setting. Append
  what your output depends on: `$this->getCacheId('mymodule|product|' . (int) $idProduct)`.
- `_clearCache($template, $cache_id = null)` with no cache id clears the Smarty cache *group*
  named `$this->name`. Groups are `|`-separated prefixes, so every cache id of the module must
  **start with the module name**; `getCacheId('home')` would create entries `_clearCache()` never
  removes. The `$template` argument is resolved with `getTemplatePath()`; for a `module:` resource
  string it resolves to nothing and the whole group is cleared — which is what the native modules
  rely on.
- `_clearCache()` does nothing when the merchant set `PS_SMARTY_CLEAR_CACHE` to `never`.
- Cache storage: files under `var/cache/<env>/smarty/cache`; on 1.7.8 / 8.1 optionally MySQL
  (`_PS_SMARTY_CACHING_TYPE_ == 'mysql'`); 9.1 has files only `[core] config/smarty.config.inc.php`.
- Entries live one year (`cache_lifetime = 31536000`) — invalidation is your job.

Invalidation hooks that exist on all three (verify the exact list in [[hooks-reference]]):
`actionProductAdd`, `actionProductUpdate`, `actionProductDelete`, `actionProductSave`,
`actionUpdateQuantity`, `actionCategoryAdd`, `actionCategoryUpdate`, `actionCategoryDelete`,
generic `actionObject<Class>AddAfter` / `UpdateAfter` / `DeleteAfter` (e.g.
`actionObjectSpecificPriceAddAfter`, `actionObjectCmsUpdateAfter`), `actionClearCache`,
`actionClearCompileCache`, `actionClearSf2Cache`, and the module's own configuration save.

What must never be cached this way: anything with a customer name, cart content, a price that
depends on a customer-specific rule not covered by the group, a CSRF token, stock shown per
visitor, or "recently viewed". Either add the discriminator to the cache id (cardinality explodes
quickly) or render that part separately (§11).

---

## 5. Database

### 5.1 Reading

| Call | Returns | Notes `[core] classes/db/Db.php` (all three) |
|---|---|---|
| `executeS($sql, $array = true, $use_cache = true)` | array of rows, `[]`, or `false` on SQL error | builds the full PHP array; SELECT/SHOW/EXPLAIN/DESCRIBE only (throws otherwise) |
| `executeS($sql, false)` | PDO statement | iterate with `nextRow($stmt)`; never cached |
| `query($sql)` | PDO statement or `false` | any statement; no cache handling |
| `getRow($sql, $use_cache = true)` | first row or `false` | appends ` LIMIT 1` itself — never add your own |
| `getValue($sql, $use_cache = true)` | first column of first row or `false` | built on `getRow()` |
| `numRows()` | rows of the last result | — |

- None of these memoise within a request unless the query cache (§3.2) is enabled. Calling the
  same `getValue()` in a loop is N round-trips: memoise yourself (§3.1).
- `Db::getInstance(_PS_USE_SQL_SLAVE_)` routes to a read replica when the merchant listed one in
  `config/db_slave_server.inc.php`, and to the master otherwise `[core] Db::getInstance`. Use it
  for pure reads of catalogue-like data; use `Db::getInstance()` (master) for writes **and for any
  read that must see a write of the same request** (replication lag).
- `executeS()` returns `false` on an SQL error (unless `_PS_DEBUG_SQL_` throws). `foreach` over it
  warns; cast `(array)` or test.
- Select the columns you need. `SELECT *` on `product`/`product_lang` drags descriptions
  (kilobytes per row) through PHP.

### 5.2 Large result sets

`executeS()` on 200 000 rows builds 200 000 PHP arrays. Options, best first:

```php
// Keyset chunks — constant memory, index-friendly, resumable
$last = 0;
do {
    $rows = (array) Db::getInstance()->executeS(
        'SELECT id_item, payload FROM `' . _DB_PREFIX_ . 'mymod_item`
         WHERE id_item > ' . (int) $last . ' ORDER BY id_item ASC LIMIT 500', true, false);
    foreach ($rows as $row) { $last = (int) $row['id_item']; /* work */ }
} while (count($rows) === 500);

// Streaming one statement — no PHP array of rows
$db = Db::getInstance(_PS_USE_SQL_SLAVE_);
$stmt = $db->query($sql);
while ($stmt && ($row = $db->nextRow($stmt))) { /* work */ }
```

- Avoid `LIMIT offset, n` paging on big tables: MySQL reads and discards `offset` rows each time.
- The connection uses buffered queries (`MYSQL_ATTR_USE_BUFFERED_QUERY => true`) on all three
  `[core] classes/db/DbPDO.php`: the driver still holds the whole result, but that is far smaller
  than PHP arrays, and you may run other queries inside the loop. Switching the shared connection
  to unbuffered mode (`$db->getLink()->setAttribute(...)`) forbids any other query until the
  result is fully read — every core call inside the loop would fail; do it only on a private
  connection, if ever.

### 5.3 Writing

- **Multi-row insert**: `Db::insert($table, $rows)` accepts a list of rows with identical keys and
  sends one `INSERT … VALUES (…),(…)` `[core]`. Chunk at 200–1000 rows (packet size). Values are
  not escaped by `insert()` ([[security]]).
- **Types**: `Db::INSERT`, `Db::INSERT_IGNORE`, `Db::REPLACE`, `Db::ON_DUPLICATE_KEY` (all three).
  `Db::ON_DUPLICATE_KEY` through `insert()` works for **one row only** (exception "cannot be used
  on insert with more than 1 VALUE group") and updates every column you passed, key columns
  included.
- **Multi-row upsert** needs raw SQL and a `PRIMARY`/`UNIQUE` key that defines "duplicate":

  ```php
  Db::getInstance()->execute(
      'INSERT INTO `' . _DB_PREFIX_ . 'mymod_stat` (`id_product`, `day`, `views`) VALUES '
      . implode(',', $tuples)   // each: '(12,\'2026-12-23\',1)' built with casts/pSQL
      . ' ON DUPLICATE KEY UPDATE `views` = `views` + VALUES(`views`)'
  );
  ```

  `REPLACE` deletes and re-inserts (new auto-increment id, triggers delete cascades) — rarely what
  you want. Without a unique key an upsert silently becomes an insert ([[objectmodel-db]]).
- **Counters**: `UPDATE … SET n = n + 1` (atomic), never read-modify-write in PHP.
- **Transactions** for batches of related writes: `execute('START TRANSACTION')` … `COMMIT`
  cuts fsync cost dramatically on InnoDB; keep them short and never across an HTTP call.
- One statement per `execute()` — multi-statement strings are rejected on 1.7.8 and 8.1 (9.1.0+
  accepts them by accident, see [[objectmodel-db]]; do not rely on it).

### 5.4 Indexes for module tables

- Index every column used in `WHERE`, `JOIN … ON`, `ORDER BY` of a hot query; composite indexes in
  the order *equality columns → range/sort column* (`(id_customer, date_add)`).
- Foreign ids (`id_product`, `id_order`, `id_customer`, `id_shop`, `id_lang`) are not indexed
  automatically — MySQL only indexes keys you declare.
- `_lang` tables: primary key `(id_item, id_lang)`; association tables: primary key on the pair,
  plus a second index on the reverse column if you query from that side.
- Keep `VARCHAR(255)`/`TEXT` out of composite indexes; index a hash or a prefix.
- Check with `EXPLAIN` on realistic volume: `type = ALL` or `Using filesort` on a list that grows
  with orders/customers is a future incident. The legacy profiler (§12) flags filesort and
  examined rows per query.
- Add indexes in `install()` SQL and, for existing shops, in an upgrade script guarded by an
  existence check.

### 5.5 N+1 and object costs

What a "simple" line really costs `[core]`:

| Line | Queries (first time in a request) |
|---|---|
| `new Foo($id, $id_lang)` (ObjectModel) | 1 (`SELECT *` + lang/shop join); cached per request by id/shop/lang |
| `new Foo($id)` on a multilang entity (no `$id_lang`) | 2 (entity + all language rows) |
| `new Product($id, false, $id_lang)` | 1 + category link-rewrite lookup |
| `new Product($id, true, $id_lang)` ("full") | adds manufacturer name, supplier name, address, tax rate, `isNew()`, a full `getPriceStatic()`, tags, stock — typically 8–12 queries |
| `Product::getPriceStatic(…)` | base price query (once per product), specific-price lookup, tax rules, default combination when `$id_product_attribute` is `null`; + one `cart_product` query per product when `$id_cart` is given |
| `Product::getProductProperties($id_lang, $row)` | prices (several variants), images, features, attachments, stock, pack… per row; cached per product/attribute/lang in a static |
| `PrestaShopCollection` iteration / `count()` | 1 query, then hydrates **every** matching row into objects — `count($collection)` loads them all |
| `Product::getCover($id)` | 1, cached per request |
| `$link->getProductLink($id)` with an id instead of an object/row | loads the product to get rewrite/category/ean — pass what you have |

Rules:

- No `new ObjectModel($id)` and no `Db::` call inside `foreach` over products/orders/customers.
  Collect ids, run one `WHERE id IN (…)` query, index the result by id, then loop.
- Need two columns? Query two columns. `new Product($id, true)` to read `reference` is the classic
  waste.
- Need objects for many rows? One query + `ObjectModel::hydrateCollection('Foo', $rows, $id_lang)`
  (all three) builds them without further queries. `PrestaShopCollection` does exactly that
  internally and its `where()` escapes values, but it selects all columns and has no streaming —
  fine for tens of rows, not for thousands; `setPageSize()`/`setPageNumber()` exist.
- Need product display data? Do not call presenters or `getProductProperties()` for rows you will
  not render; limit the SQL first, present after.
- Count with `SELECT COUNT(*)`, not `count(executeS(...))`.

### 5.6 Price computation cache

`Product::getPriceStatic()` → `priceCalculation()` memoises per request in a static array keyed by
**all** of: product, shop, currency, country, state, zipcode, group, quantity, combination,
customization, ecotax flag, customer, group-reduction flag, cart, real cart quantity, `only_reduc`,
`usereduc`, `usetax`, decimals `[core] classes/Product.php`. Therefore:

- Asking for the same product with a different `$decimals`, `$quantity` or tax flag is a new
  computation; decide one parameter set per page and reuse it.
- Pass `$id_product_attribute` when you know it (`null` triggers a default-attribute lookup).
- Do not pass `$id_cart` unless the price really depends on cart quantity (it adds a query per
  product and splits the cache).
- For listings prefer the values already present in presented products (`$product.price_amount`,
  `regular_price_amount`) over recomputing.
- In long-running CLI/cron loops these statics grow without bound: call
  `Product::flushPriceCache()`, `SpecificPrice::flushCache()` and `Cache::clear()` every few
  hundred iterations (all three).

### 5.7 Images

- Building a URL (`$link->getImageLink($rewrite, $idImage, $type)`) is string work on 1.7.8 / 8.1;
  on 9.1 it also executes two hooks per call. Build once per image, not once per use.
- Resizing is the expensive part. `ImageManager::thumbnail()` writes its result to the image temp folder (`_PS_TMP_IMG_DIR_`) and
  reuses it; `ImageManager::resize()` always works. Never resize in a front hook: generate at
  upload/save time or in a cron, serve static files.
- Declare `width`/`height` and `loading="lazy"` on module images below the fold; use the theme's
  registered image types (`ImageType::getFormattedName('home')`, all three — names differ per
  theme, see [[theme-integration]]) instead of shipping originals.
- `getimagesize()` / `file_exists()` per product in a listing is disk I/O × N — store dimensions
  with the record.

---

## 6. Front-office assets

- Register, never print: `$controller->registerJavascript($id, $path, $params)` /
  `registerStylesheet()` in `actionFrontControllerSetMedia`. Defaults on all three: JS
  `position => 'bottom'`, `priority => 50`, CSS `media => 'all'` `[core]
  classes/controller/FrontController.php`.
- JS `attributes`: `'async'` or `'defer'` (only these two are accepted). **A script with an
  attribute, an `inline` one, or a `server => 'remote'` one is left out of the CCC bundle** — the
  merchant's "Smart cache for JavaScript" only combines local scripts without attribute; CSS is
  combined only for local files with `media => 'all'` `[core] classes/assets/CccReducer.php`.
  So: local + no attribute → bundled (one request, cached with the theme); `defer` → separate
  request but non-blocking. For a small always-needed script choose bundling; for a heavy optional
  widget choose `defer` or load on interaction.
- `'version'` (cache-busting query string) is honoured on 8.1 / 9.1 and silently ignored on 1.7.8.
  Portable cache busting: put the module version in the file name or path.
- Load per page (§1 early returns). A 40 KB library on every page for a product-page feature costs
  every visitor.
- No inline blocking `<script>` in hook templates. Pass data with
  `Media::addJsDef(array('mymod' => $data))` (all three) and keep behaviour in the registered file;
  remember scripts are at the bottom, so inline code in the middle of the page cannot use them
  anyway.
- Third-party tags (chat, analytics, maps): load after consent/interaction, `async`, never
  document.write; they are usually the largest cost a module adds.
- Ship minified production builds; no source maps or unminified vendor copies in the zip.
- Back office: `actionAdminControllerSetMedia` with a controller check; `$this->context->
  controller->addJS()/addCSS()` there. Do not load your admin bundle on every admin page.

---

## 7. AJAX endpoints

A `ModuleFrontController` request boots the full front office: dispatcher, context, cookie, cart,
customer, currency, language, theme, Smarty. On top of that `Controller::run()` calls
`initContent()` even for AJAX, and `FrontController::initContent()` runs
`assignGeneralPurposeVariables()` (cart presenter, customer, urls, …) and executes `displayHeader`
for all modules `[core]` — all three versions. What AJAX mode *does* skip: `setMedia()`,
`initHeader()`, `initFooter()` (because `display_header`/`display_footer` are forced off).

Lean JSON endpoint:

```php
class MymodApiModuleFrontController extends ModuleFrontController
{
    public function postProcess()                 // after init() + checkAccess(), before initContent()
    {
        // token / ownership checks first — see [[security]]
        $data = $this->module->buildAnswer((int) Tools::getValue('id_product'));
        header('Content-Type: application/json');
        $this->ajaxRender(json_encode($data));
        exit;                                     // skip initContent(): no cart presenter, no displayHeader
    }
}
```

- `ajaxRender()` exists on all three; `ajaxDie()` is gone in 9.1 `[core]
  classes/controller/Controller.php`. `ajaxRender()` does not exit.
- AJAX mode is detected from an `ajax` parameter or an `Accept: application/json` header (all
  three). `$link->getModuleLink($module, $controller, array('ajax' => 1))`.
- One round-trip: return everything the widget needs in one response; debounce client side.
- Read-only public data (stock badge, delivery estimate): make it a `GET`, send
  `Cache-Control` yourself when the answer is not visitor-specific (`ajaxRender()` sends
  `no-store`, so `echo` the body directly in that case), and cache the computed payload (§3.3).
- Polling is a load multiplier: N open tabs × interval. Prefer events, long intervals with backoff,
  and stop when the tab is hidden.
- Standalone PHP files that bootstrap less of the core are not the answer — they are the largest
  source of security advisories ([[security]]). If the full boot is too slow for the call volume,
  move the feature to static/CDN data or precompute.
- Back-office AJAX: `ModuleAdminController::ajaxProcess<Action>()`; same advice — do the work in
  the handler and `die(json_encode(...))`.

---

## 8. Back-office lists on big tables

`AdminController::getList()` (`HelperList`, legacy grids) `[core]
classes/controller/AdminController.php`, all three:

- Default select is `a.*` (+ `b.*` for lang tables) + `$this->_select`. Set
  `$this->explicitSelect = true` to select only the columns in `fields_list`.
- Default counting uses `SELECT SQL_CALC_FOUND_ROWS … LIMIT` + `FOUND_ROWS()`
  (`$_use_found_rows = true`), which forces MySQL to materialise the full filtered, joined result
  on every page view and is deprecated in MySQL 8. Set `$this->_use_found_rows = false` in the
  constructor to get a separate `COUNT(*)` with the same FROM/JOIN/WHERE (ignored when `_having` /
  `_filterHaving` is used — avoid `HAVING` filters on big lists; use `filter_key` on real columns).
- `$this->_join` is repeated in the count query: join only what filtering needs; fetch decorative
  data for the 50 visible rows afterwards (one `IN (…)` query in `getList()` override) instead of
  joining it for 500 000.
- Subqueries in `$this->_select` run per row of the page — acceptable for 50 rows, but they also
  run for the whole set when the column is sortable/filterable through `HAVING`.
- `'callback'` columns execute PHP per row: no query inside; preload in `getList()`.
- Default page size is 50; available sizes include 300 and 1000 — your row rendering must stay
  cheap at 1000.
- Index the default `ORDER BY` (`$this->_defaultOrderBy`) and every `filter_key` column.
- Exports: stream (`fputcsv` to `php://output` with keyset chunks), never build the file in memory.

Symfony grids ([[symfony-modern]]) have the same economics: the count query builder must not carry
joins it does not filter on.

---

## 9. Cron and batch jobs

- **Chunk and resume.** Process a bounded slice per run (rows or seconds), persist a cursor (last
  processed id) in a module table, exit cleanly. A run that dies loses one chunk, not the job. The
  native sitemap generator resumes across requests with a `continue` parameter
  (`[native] gsitemap`).
- **Time**: web-triggered cron is subject to `max_execution_time` and proxy timeouts (often 30–60 s
  regardless of PHP). Budget explicitly: `$deadline = time() + 20; … if (time() > $deadline) break;`.
  `@set_time_limit()` may be disabled by the host; do not depend on it.
- **Memory**: keyset chunks (§5.2); unset large arrays; flush static caches every few hundred
  iterations (§5.6); avoid `new Product($id, true)`; `Tools::getMemoryLimit()` (all three) tells you
  the budget.
- **Query cache**: `Db::getInstance()->disableCache()` at the start of a batch — it stops both the
  pointless caching of thousands of one-off queries and the per-write invalidation bookkeeping.
- **Idempotency**: every unit of work must be safe to repeat (unique keys, status columns,
  "processed_at"), because overlapping runs and retries will happen. Guard with a lock row or
  `GET_LOCK('mymod_job', 0)`; read locks/status with `$use_cache = false`.
- **Bulk over loop**: one `UPDATE … WHERE id IN (…)`, multi-row inserts, transactions per chunk.
- **Side effects**: `ObjectModel::save()` fires hooks (`actionObject…`, search indexation, cache
  clears) for every row. For module-owned tables prefer direct SQL in batches; for core entities
  accept the cost or batch at night — do not bypass core save logic for products/orders.
- **E-mails and webhooks out**: queue rows, send N per run. `Mail::send()` in a loop inside a hook
  blocks the customer's request for every SMTP round-trip ([[mail]]).
- **CLI vs web**: prefer a real CLI entry for heavy jobs (no proxy timeout, higher limits); keep the
  tokened front controller as the fallback for shared hosting ([[cron-cli-integrations]]).

---

## 10. HTTP calls to third parties

- **Never during page render.** No API call in `displayHeader`, `displayFooter`, product/listing
  hooks, the constructor, or `hookPaymentOptions`-style hooks without a cache: the page is then as
  slow — and as available — as the third party. Fetch asynchronously (cron → table/cache) or lazily
  from the browser (§11).
- **Always set both timeouts.** cURL defaults to *no* total timeout. `CURLOPT_CONNECTTIMEOUT => 2`
  to `3`, `CURLOPT_TIMEOUT => 5` to `10` for server-to-server calls made on a user action;
  shorter where a fallback exists. `Tools::file_get_contents($url, false, null, $curl_timeout)`
  uses 5 s connect / `$curl_timeout` (default 5 s) total and follows up to 5 redirects — worst case
  is several multiples of the timeout `[core] classes/Tools.php`.
- **Unavoidable synchronous calls** (payment creation, live shipping rates at checkout): one call
  per user action, cache by input hash for the session/cart (rates for the same address + cart
  weight do not change between two renders of the same step), and render a usable fallback on
  failure (flat rate, "calculated later", hide the option).
- **Circuit breaker + cached fallback**: after a failure, stop calling for a while.

  ```php
  $downUntil = (int) Configuration::get('MYMOD_API_DOWN_UNTIL');      // free lookup
  if ($downUntil > time()) {
      return $this->lastKnownGood($key);                               // cache or module table
  }
  $result = $this->callApi($request);                                  // with timeouts
  if ($result === false) {
      Configuration::updateValue('MYMOD_API_DOWN_UNTIL', time() + 300); // one write per outage window
      return $this->lastKnownGood($key);
  }
  ```

  The core bundles a circuit-breaker library (services `prestashop.core.circuit_breaker.*` in the
  Symfony container on all three), but its wiring differs per version (Guzzle-based in 1.7.8) and
  it is not part of the reduced front-office container — a few lines of your own are more
  portable.
- **Retries** only for idempotent requests, with backoff, and never inside a customer request.
- **Batch APIs**: one request for 100 items beats 100 requests; parallelise with
  `curl_multi_*` when the API has no batch endpoint.
- **HTTP client choice** differs per version (Guzzle is not shipped with 9) — plain cURL or one
  bundled client used consistently ([[cross-version-patterns]]).
- Log duration and status of every outbound call (no secrets, [[security]]); most "PrestaShop is
  slow" tickets on shops with integrations are a third party timing out.

---

## 11. Full-page cache and CDN compatibility

Many shops sit behind a page cache (module-based, Varnish, or a CDN caching HTML). The page HTML is
then generated once and served to many visitors; hooks do not run on cache hits.

- **No per-visitor HTML in cacheable pages**: no customer name, cart count, wishlist state,
  "recently viewed", geolocated price, CSRF token rendered by your hook into home/category/product/
  CMS pages. The same applies to the Smarty template cache (§4).
- **Fill dynamic parts client-side**: render a neutral placeholder, then fetch the personalised
  fragment from a module front controller (§7) and inject it — the "hole punching" most page-cache
  modules expect. Keep that endpoint tiny; it is now the uncached request every visitor makes.
- **Do not set cookies for anonymous visitors** from a hook unless necessary — most page caches
  bypass or fragment on `Set-Cookie`/unknown cookies. Never start a PHP session.
- **Do not vary output on request headers** (`User-Agent`, `Accept-Language`, IP) server-side; do
  it in CSS/JS, or the cache serves one visitor's variant to everyone.
- **Tokens**: a `static_token` printed into cached HTML by your hook belongs to the visitor who
  warmed the cache. Do not render tokens into cacheable markup; return them from the dynamic
  endpoint.
- **Invalidation**: when your module changes what a product/category page shows (badge, countdown,
  stock message), the merchant's page cache does not know. Touching the product (so
  `actionProductUpdate`/`actionObjectProductUpdateAfter` fire) is the portable signal; document
  the behaviour for the merchant. Time-based content (countdowns, "ends today") must be computed
  in the browser from a timestamp.
- **Assets**: stable URLs with versioned file names; everything under `modules/<name>/views/` may
  be served by a CDN/media server (`Tools::getMediaServer`) — never put dynamic PHP-generated
  content at a `.js`/`.css` URL.
- **POST/GET discipline**: state changes are `POST` (never cached); cacheable reads are `GET`
  without visitor-specific output.

---

## 12. Measuring

### Legacy profiler (`_PS_DEBUG_PROFILING_`)

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Enable | edit `config/defines.inc.php`: `define('_PS_DEBUG_PROFILING_', true);` | same, or back office *Advanced Parameters → Performance → Debug mode* (`debug_profiling` switch rewrites the file) | same as 8.1 |
| Where it shows | appended to the HTML of legacy-rendered pages (front office, legacy admin controllers) | same | same; additionally exposed in the Symfony profiler through a "legacy" data collector |
| Mechanism | `config/config.inc.php` includes `tools/profiling/*.php`, which subclass `Controller`, `Hook`, `Module`, `Db`, `ObjectModel`, `Tools` | same | same |

`[core] config/config.inc.php, config/defines.inc.php,
src/PrestaShopBundle/Form/Admin/AdvancedParameters/Performance/DebugModeType.php (8.1, 9.1),
src/PrestaShopBundle/DataCollector/LegacyCollector.php (9.1)`; profiler classes read from
`tools/profiling/` of the three release tags.

What it reports (same sections on all three):

- **Summary**: load time, total SQL time, number of queries, peak memory, included files.
- **Run stamps**: time/memory at `config`, `__construct`, `init`, `checkAccess`, `setMedia`,
  `postProcess`, `initHeader`, `initContent`, `initFooter`, `display` — shows which phase is slow.
- **Hooks**: per hook, each module's time and memory.
- **Modules**: per module, each method called — including a `__construct` line that is the cost of
  loading and instantiating the module (§1) — with totals.
- **Queries (stopwatch)**: every query sorted by time, with the PHP `file:line` that issued it,
  the row estimate from an automatic `EXPLAIN`, and filesort / group-by flags.
- **Doubles**: identical query shapes (numbers and md5 literals normalised) executed more than
  once — the N+1 detector.
- **Tables stress**: number of queries per table.
- **ObjectModel instances**: how many objects of each class were built and where.
- **Included files**.

Reading it for a module: (1) *Modules* → your `__construct` time (should be ≈ 0–1 ms) and each hook
method; (2) *Queries* filtered by your module path in the location column; (3) *Doubles* for your
tables; (4) *ObjectModel instances* for classes you instantiate in loops.

Limits: no output for AJAX responses (the profiler returns before printing); only queries that
reach MySQL are listed (results served by the PrestaShop query cache do not appear, and every
`SELECT` gets a `SQL_NO_CACHE` hint); it adds its own overhead, including one `EXPLAIN` per query
(compare runs with it on, not on vs off); Symfony-rendered back-office pages show the Symfony
toolbar instead. Never enable on production — it prints SQL to
every visitor.

### Other tools

- **Symfony profiler** (debug mode, back-office Symfony pages): timeline, Doctrine queries, and a
  hooks panel listing executed hooks and the modules called (`HookDataCollector`, all three).
- **`_PS_DEBUG_SQL_`** (`true` when `_PS_MODE_DEV_` is on): SQL errors throw instead of returning
  `false` — run the module's flows once in dev mode to catch silently failing queries.
- **MySQL slow query log**: `slow_query_log = 1`, `long_query_time = 0.2`,
  `log_queries_not_using_indexes = 1` on a staging database with production-like volume; then
  `EXPLAIN` each entry that names a module table.
- **Query count as a regression metric**: record queries and milliseconds for the module's hot
  flows before a change and compare after, on the same data set. A page going from 180 to 230
  queries after "a small feature" is the signal.
- **Realistic data**: N+1 and missing indexes are invisible with 20 demo products. Seed thousands
  of rows before judging.
- **Xdebug/SPX/Blackfire** for CPU-bound work (serialisation, loops, template rendering) that the
  SQL view does not explain.

---

## Traps

- **`Cache::store()` entries can disappear mid-request** (all versions): the store is wiped when it
  exceeds 1000 entries. Code that stores then blindly retrieves gets `null`.
- **`Cache::isStored()` is `false` for a stored `null`** (all versions): negative results stored as
  `null` are recomputed on every call.
- **Query cache freezes `NOW()`/`RAND()` queries** and serves stale reads to lock/idempotency code
  — invisible on development shops where the cache is off.
- **`getCacheId()` without the module name as first segment** creates Smarty cache entries that
  `_clearCache()` never clears (all versions).
- **`isCached()` is always `false` when `PS_SMARTY_CACHE` is off**: "run only on miss" logic runs on
  every request there.
- **`Db::ON_DUPLICATE_KEY` with several rows throws**; with one row it also overwrites the key
  columns you passed (all versions).
- **`count()` on a `PrestaShopCollection` loads and hydrates every row** (all versions).
- **`new Product($id, true)`** costs an order of magnitude more than the light form; `true` is
  often copied from examples.
- **`displayHeader` runs on AJAX requests of other controllers** (all versions) — heavy header
  hooks slow down every cart update.
- **`FrontController::initContent()` runs before `displayAjax*()`**: an endpoint implemented in
  `displayAjax` has already paid for the cart presenter and all `displayHeader` hooks.
- **`ajaxDie()` does not exist on 9.1** — use `ajaxRender()` + `exit`.
- **`defer`/`async` scripts are excluded from CCC** (all versions): adding `defer` "for speed" turns
  one bundled request into an extra one.
- **`'version'` asset parameter is ignored on 1.7.8** — stale JS after a module update unless the
  file name changes.
- **`SQL_CALC_FOUND_ROWS` is the default of legacy admin lists** (all versions): a list that was
  instant with 1 000 rows takes seconds with 1 000 000.
- **Per-row hooks** (`actionGetProductProperties*` on all versions; `overrideImageLink` /
  `adaptImageLink` on 9.1) turn any query in the handler into an N+1 on every listing.
- **Configuration as a data store**: every key is loaded on every request of the whole shop.
- **`Configuration::updateValue()` in the constructor or a front hook**: a write per page view;
  on 9.1 it also dispatches a hook each time.
- **Composer `autoload.files` of dependencies** execute on every page the module loads on; a
  dependency tree with many "functions.php" files costs more than the module's own code.
- **Unbuffered mode on the shared connection** breaks the next core query (all versions).
- **The legacy profiler prints nothing on AJAX** — an endpoint looks "unprofiled", not fast.
- **cURL without `CURLOPT_TIMEOUT`** waits forever; `Tools::file_get_contents()` follows redirects,
  so its worst case is a multiple of the timeout.
- **Filesystem caches are per node**: on multi-server hosting a value cached on one node is absent
  on the other; never use them for state.
- **`executeS()` returns `false`, not `[]`, on SQL error** in production — a loop over it silently
  does nothing and looks fast.

## Tips and tricks

- Put a private `isEnabledHere()` at the top of every display hook: configuration flag → page
  check → cheap context checks → only then queries. Order the checks by cost.
- Preload per page, read per row: in `actionFrontControllerSetMedia` or the first per-row call,
  collect the ids the page shows (from `$params` or the listing), run one `IN (…)` query, keep the
  map in a private static; the per-row hook becomes an array lookup.
- Memoise at the lowest level: a private static in the repository-like method (`getRulesFor($id)`)
  protects every caller, including ones added later.
- Cache *computed results*, not raw rows: store the final small array/HTML your hook needs, keyed
  by everything it depends on.
- Precompute on write, not on read: update an aggregate row in `actionValidateOrder` /
  `actionObject…After` instead of running `GROUP BY` on every page view.
- Negative caching matters most: "this product has no badge" is the common case — cache the empty
  answer (as `false`/`array()`), or the miss path runs for 95 % of rows.
- Ask for less: `LIMIT`, column lists, `id_lang`/`id_shop` conditions, and `active = 1` early in
  the `WHERE`.
- Split hot and cold columns: keep a narrow table (ids, flags, numbers) for per-request lookups and
  move large text/JSON to a side table loaded only on the detail screen.
- For "top N"/statistics widgets in the back office, compute in a cron into a small table and show
  the timestamp; merchants accept "updated 10 min ago", not a 6-second dashboard.
- When you must render a list of products, pass ids to the core listing machinery once
  (assembler + presenter) instead of presenting each product in separate hook calls
  ([[front-office]]).
- Two cheap smoke tests before release: load the home page with the profiler and check your
  module's `__construct` and hook lines; then seed 5 000 rows in each module table and reload the
  module's admin list and the front page it affects.
- A hook that returns an empty string still costs the instantiation. If a feature is disabled by
  configuration for a long time, unregistering the hook (and re-registering on enable) removes the
  module from that page entirely.

---

## Performance review checklist

1. Constructor: metadata and three translated strings only — no SQL, writes, HTTP, file scans.
2. Main file scope: nothing but the guard, `use` statements and (if needed) one autoload include;
   dependency tree kept small.
3. Every hook registered is needed; per-page hooks (`displayHeader`, `actionFrontControllerSetMedia`,
   `actionDispatcher`, `displayBackOfficeHeader`, `actionAdminControllerSetMedia`) return early by
   configuration and page; `displayHeader` returns early on AJAX.
4. No query or object load inside per-row hooks or inside `foreach` over entities.
5. No `new Product($id, true)` / full object where a column query suffices; no `count()` on
   collections; counts use `COUNT(*)`.
6. Repeated lookups are memoised (private static or `Cache::store` with miss handling); negative
   results cached as non-`null`.
7. Reads that drive decisions, or contain `NOW()`/`RAND()`, pass `$use_cache = false`.
8. Module tables: primary/unique keys defined; indexes on filter/join/sort columns; hot queries
   checked with `EXPLAIN` on realistic volume.
9. Writes are batched (multi-row insert, chunked, transaction per chunk); upserts have a unique key.
10. Nothing but small scalar settings in `Configuration`; no configuration writes on front requests.
11. Hook output that is identical across visitors uses the Smarty cache with a module-prefixed
    cache id and is invalidated by the right action hooks; nothing visitor-specific inside.
12. Assets registered through the asset manager, only on pages that need them, minified, at the
    bottom; no inline blocking scripts; third-party tags lazy.
13. AJAX endpoints answer from `postProcess()` and exit; one round-trip per interaction; no polling
    loops without backoff.
14. Admin lists: `_use_found_rows = false`, `explicitSelect`, minimal joins, no query in callbacks.
15. Cron/batch: chunked, resumable, time- and memory-bounded, idempotent, query cache disabled,
    static caches flushed.
16. Third-party calls: never in render path; both timeouts set; cached; breaker + fallback; outbound
    durations logged.
17. Page-cache safe: no per-visitor HTML or cookies from hooks on cacheable pages; dynamic parts
    loaded client-side.
18. Measured: profiler lines for the module before/after, query count per hot flow recorded, tested
    with thousands of rows.

## Typical costs and anti-patterns

Costs are orders of magnitude on a typical shop; measure your own (§12).

| Anti-pattern | Typical cost | Fix |
|---|---|---|
| Query in the constructor | 1 query on every page, admin and AJAX included | move to the hook that needs it, memoise |
| `Configuration::updateValue()` per page view | 1–3 writes per request + cache invalidation | write only on change, from admin/cron |
| Blobs / per-entity keys in `Configuration` | memory + load time on every request shop-wide | module table |
| `new Product($id, true)` in a loop of 20 | 150–250 queries | one `SELECT` with the needed columns, or `hydrateCollection` |
| `getPriceStatic()` with varying decimals/quantity per call | recomputation instead of a static hit | one parameter set per page |
| Query inside `actionGetProductProperties*` / list hooks | 1 query × products × listings on the page | preload map once per request |
| `count($collection)` / `count(executeS(...))` to count | loads every row | `SELECT COUNT(*)` |
| `executeS()` of a whole large table | memory exhaustion, seconds | keyset chunks or statement iteration |
| `LIMIT 100000, 500` paging | scans and discards the offset each page | `WHERE id > :last ORDER BY id LIMIT 500` |
| Row-by-row `insert()` of 10 000 rows | 10 000 round-trips | multi-row insert in chunks, in a transaction |
| Missing index on a module table filter | full scan growing with data | composite index matching the query |
| Admin list with default `SQL_CALC_FOUND_ROWS` and many joins | seconds per page on large tables | `_use_found_rows = false`, trim `_join`, `explicitSelect` |
| API call in `displayHeader`/listing hook | third-party latency added to every page; outage = shop outage | cron/cache + breaker + client-side fill |
| cURL without timeouts | request hangs up to proxy timeout, workers exhausted | connect + total timeout, fallback |
| Heavy JS/CSS registered on all pages | transfer + parse for every visitor | per-page registration, lazy load |
| `defer` on a tiny always-needed script | extra HTTP request outside the bundle | let CCC bundle it |
| Inline `<script>` blocks in hook templates | render-blocking, uncacheable, CSP-hostile | `Media::addJsDef` + registered file |
| JSON endpoint implemented in `displayAjax`/`initContent` | cart presenter + all `displayHeader` hooks per call | answer in `postProcess()` and exit |
| Polling every few seconds | full front-office boot × tabs × visitors | events, backoff, visibility check |
| Image resize in a front hook | hundreds of ms CPU per image | resize at save/cron, serve static |
| `Mail::send()` loop in a hook | seconds of SMTP inside the customer's request | queue + cron |
| Per-visitor HTML in a cached block | wrong data shown to other visitors, or cache disabled | placeholder + AJAX fill |
| `Cache::store(null)` for "nothing found" | recomputed on every call | store `false`/`array()` |
| Long CLI loop without flushing statics | memory grows until fatal | `Product::flushPriceCache()`, `SpecificPrice::flushCache()`, `Cache::clear()` periodically |

---

## Sources

- https://devdocs.prestashop-project.org/9/modules/creation/good-practices/ — load back-office assets only on the module's pages, storage under `var/cache/<env>/modules/` and `var/modules/` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/controllers/front-controllers/ — `ajax` parameter, `ajaxRender`, `getModuleLink` — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/9.1.4/tools/profiling/Profiler.php (and `Controller.php`, `Hook.php`, `Module.php`, `Db.php` in the same folder; same files at tags `8.1.6` and `1.7.8.11`) — legacy profiler: sections reported, `__construct` timing, automatic `EXPLAIN`, no output on AJAX — accessed 2026-12-23
- https://security.friendsofpresta.org/ — why lighter standalone entry files are not an acceptable optimisation — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
