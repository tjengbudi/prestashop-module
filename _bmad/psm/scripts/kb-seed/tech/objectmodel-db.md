# ObjectModel and the database layer (1.7.8 / 8.1 / 9.1)

Deep reference for a module's own data: what `ObjectModel` really does on `add()`/`update()`/`delete()`, the
complete `$definition` vocabulary, the `Db` API with return values and failure modes per version, transactions,
table design and schema upgrades. The decision "ObjectModel or Doctrine" and the basics are in [[persistence]];
generic core API pitfalls (`getRow()` + `LIMIT`, `FOR UPDATE`, read cache) are in [[cross-version-patterns]];
SQL injection rules are in [[security]]; settings storage is in [[configuration-context]]; Doctrine entities
and repositories are in [[symfony-modern]].

`[core]` = read in `classes/`, `src/` and `config/` of 1.7.8.11, 8.1.6 and 9.1.4. `[schema]` =
`install-dev/data/db_structure.sql` and `app/config/doctrine.yml` of the same three tags. `[docs]` = vendor
documentation listed under Sources.

---

## 1. `ObjectModel::$definition` — complete reference

```php
class MyThing extends ObjectModel
{
    public $id_customer;
    public $status = 'pending';
    public $amount;
    public $payload;
    public $active = 1;
    public $date_add;
    public $date_upd;
    public $title; // lang field

    public static $definition = [
        'table' => 'mymodule_thing',
        'primary' => 'id_mymodule_thing',
        'multilang' => true,
        'fields' => [
            'id_customer' => ['type' => self::TYPE_INT, 'validate' => 'isUnsignedId', 'required' => true],
            'status' => ['type' => self::TYPE_STRING, 'validate' => 'isGenericName', 'size' => 32,
                'values' => ['pending', 'done', 'failed'], 'default' => 'pending'],
            'amount' => ['type' => self::TYPE_FLOAT, 'validate' => 'isPrice'],
            'payload' => ['type' => self::TYPE_HTML, 'validate' => 'isJson', 'allow_null' => true],
            'active' => ['type' => self::TYPE_BOOL, 'validate' => 'isBool'],
            'date_add' => ['type' => self::TYPE_DATE, 'validate' => 'isDate'],
            'date_upd' => ['type' => self::TYPE_DATE, 'validate' => 'isDate'],
            'title' => ['type' => self::TYPE_STRING, 'lang' => true, 'validate' => 'isGenericName',
                'required' => true, 'size' => 255],
        ],
    ];
}
```

### Top-level keys `[core]` (`classes/ObjectModel.php`)

| Key | Meaning |
|---|---|
| `table` | table name without prefix; lang table is `<table>_lang`, shop table `<table>_shop` |
| `primary` | primary key column; **must be an auto-increment single column** (`$this->id` is read from `Insert_ID()`) |
| `multilang` | `true` → fields flagged `lang` are stored in `<table>_lang` keyed by (`primary`, `id_lang`) |
| `multilang_shop` | `true` → the lang table also has `id_shop` (multistore only) |
| `fields` | field map, below |
| `associations` | optional; `['name' => ['type' => self::HAS_ONE or self::HAS_MANY, 'object' => 'Class', 'field' => 'col', 'association' => 'join_table']]`, used by `PrestaShopCollection::join()` and the webservice |
| `classname` | added by `ObjectModel::getDefinition()`, never write it |

There is no `multishop` key in core on any of the three versions (the vendor documentation page mentions one
`[docs]`); shop association is declared with `Shop::addTableAssociation()` (last section).

### Field options `[core]`

| Option | 1.7.8 | 8.1 | 9.1 | Effect |
|---|---|---|---|---|
| `type` | yes | yes | yes | one of the `TYPE_*` constants — decides escaping, see next table |
| `validate` | yes | yes | yes | name of a static `Validate::` method; **only called when the value is not `empty()`** |
| `required` | yes | yes | yes | value must not be `''` or `null` (`0` and `'0'` pass); for lang fields only the default language is checked |
| `size` | yes | yes | yes | max length (int) or `['min' => n, 'max' => m]`; measured with `Tools::strlen()` on the raw value |
| `values` | yes | yes | yes | whitelist, checked with `in_array()` |
| `default` | yes | yes | yes | used **during validation only** when the value is falsy; it is not written to the object or the row |
| `lang` | yes | yes | yes | field lives in the lang table; the property holds `[id_lang => value]` (or a scalar when the object was loaded with a language) |
| `shop` | yes | yes | yes | `true` → column belongs to `<table>_shop`; `'both'` → main and shop table. **Only for tables registered with `Shop::addTableAssociation()`**: on a table that is not, a field flagged `'shop' => true` is skipped when the main row is written and is silently never saved |
| `allow_null` | yes | yes | yes | a PHP `null` is written as SQL `NULL` (otherwise it becomes `0`, `''` or a zero date) |
| `copy_post` | yes | yes | yes | `false` → `validateController()` does not copy the field from the request |
| `ws_modifier` | yes | yes | yes | webservice setter hook → [[webservice-api]] |
| `range` | no | yes | yes | `['min' => a, 'max' => b]` numeric bounds; silently ignored on 1.7.8 |
| `trans` | no | no | yes | `['key' => …, 'domain' => …]` translatable field label for error messages |

### What each type does on write `[core]` (`ObjectModel::formatValue()`)

| Constant | Value | Written as | Watch out |
|---|---|---|---|
| `TYPE_INT` | 1 | `(int) $value` | `null` → `0` unless `allow_null` |
| `TYPE_BOOL` | 2 | `(int) $value` | loaded back as the string `'0'`/`'1'` on 8.1+ (see §7) |
| `TYPE_STRING` | 3 | `pSQL($value)` | **strips HTML tags** and converts newlines through `nl2br` before stripping; a `<` followed by text is eaten (`a <b` loses its tail) |
| `TYPE_FLOAT` | 4 | `(float) str_replace(',', '.', $value)` | `'1.234,50'` becomes `1.234` |
| `TYPE_DATE` | 5 | `pSQL($value)`; empty → `'0000-00-00'` | set `allow_null` and a nullable column if "no date" is a real state |
| `TYPE_HTML` | 6 | `pSQL($value, true)`; purified by HTMLPurifier **only when `validate` is `isCleanHtml`** | with any other validator the HTML is stored as given |
| `TYPE_NOTHING` | 7 | **no escaping at all** | never use for request data |
| `TYPE_SQL` | 8 | `pSQL($value, true)` | keeps tags, still escaped |

Storing JSON, serialized data, signatures or anything that may contain `<`: use `TYPE_HTML` with a validator
other than `isCleanHtml` (`isJson`, `isString`), or `TYPE_SQL`. `TYPE_STRING` corrupts it.

---

## 2. What the CRUD methods really do `[core]`

### Constructor and loading

`new MyThing($id = null, $id_lang = null, $id_shop = null, $translator = null)`. With an id it loads through
`PrestaShop\PrestaShop\Adapter\EntityMapper::load()`; a missing row leaves `$obj->id` empty — always test
`Validate::isLoadedObject($obj)`. Without `$id_lang`, lang properties are arrays keyed by language id; with it
they are scalars (and `save()` then touches only that language).

### `add($auto_date = true, $null_values = false)`

1. `$this->id` is cleared unless `$this->force_id` is true.
2. Hooks `actionObjectAddBefore` and `actionObject<Class>AddBefore`, payload `['object' => $this]`.
3. `date_add` and `date_upd` are set to PHP `date('Y-m-d H:i:s')` when the properties exist and `$auto_date`.
4. `getFields()` → `validateFields()` → **throws `PrestaShopException`** on the first invalid field.
5. `Db::insert()` into the main table; `$this->id = Insert_ID()`.
6. Shop rows when the table is shop-associated.
7. Lang rows for **every installed language** (`Language::getIDs(false)`), unless the object carries a positive
   `$this->id_lang` (then that language only). A language missing from the property gets `''`, or the
   default-language value when the field is `required`.
8. Hooks `actionObjectAddAfter`, `actionObject<Class>AddAfter`.

Returns `bool`. `<Class>` is the class name; for a namespaced class it is the fully-qualified name with the
backslashes removed.

### `update($null_values = false)`

Hooks `…UpdateBefore`, `clearCache()`, `date_upd` refreshed (and `date_add` filled when null), main row
`UPDATE … WHERE primary = id`, lang rows upserted one language at a time (a `COUNT` then `UPDATE` or `INSERT`),
hooks `…UpdateAfter`. Throws `PrestaShopException` on invalid fields. Returns `bool`.

### `save($null_values = false, $auto_date = true)`

`(int) $this->id > 0 ? update($null_values) : add($auto_date, $null_values)`. With `force_id` and a preset id,
`save()` therefore calls `update()` on a row that does not exist and "succeeds" writing nothing — call `add()`.

### `delete()`

Hooks `…DeleteBefore`, `clearCache()`, deletes the `_shop` rows, the `_lang` rows, then the main row, hooks
`…DeleteAfter`. It knows nothing about your other tables: delete children in an override of `delete()` or in the
`DeleteAfter` hook. `deleteSelection(array $ids)` reuses the current instance, setting `$this->id` to each id
and calling `delete()`.

### Differences that bite

| Behaviour | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Lang fields validated in `add()` | **after** the main row is inserted — an invalid lang value throws and leaves an orphan main row | same as 1.7.8 | before the insert |
| `setFieldsToUpdate([...])` / `$update_fields` | restricts **lang and shop** fields only; every common field is still written | restricts all fields | restricts all fields |
| `$this->id` after `add()` | always overwritten by `Insert_ID()` | kept when already set (`force_id`) | as 8.1 |
| `existsInDatabase($id, $table)` | `$table` required | `$table` optional, deprecated | as 8.1 |
| `getValidationRules()`, `$fieldsRequired`, `$fieldsSize`, `$fieldsValidate*`, `getTranslationsFields*()` | present | present, deprecated | **removed** |
| `deleteSelection()` argument | untyped | untyped | `array` |
| Missing `_lang` rows when loading without language | property lacks that language key | same | filled with `''` for every language |

---

## 3. Validation

- `validateFields($die = true, $error_return = false)` and `validateFieldsLang(...)`: with `$die` they throw
  `PrestaShopException`; with `$die = false` they return `false`, or the message when `$error_return` is true.
  `add()`/`update()` always use the throwing form.
- `validateField($field, $value, $id_lang = null, $skip = [], $human_errors = false)` returns `true` or a message
  string. Order: required → default → `values` → `size` → (`range` on 8.1+) → `validate`.
- `validateController($htmlentities = true)` reads `$_POST`/`$_GET` with `Tools::getValue()`, copies valid values
  into the object and returns an array of error messages — the legacy way to bind a form.
- **`validate` is skipped for empty values.** `0`, `'0'`, `''`, `[]` never reach the validator, so
  `'validate' => 'isUnsignedId'` does not reject `0` and a non-`required` field accepts emptiness silently.
- **Merchant-configurable required fields.** `ObjectModel::validateField()` also consults the `required_field`
  table (`object_name` = class name) through `getFieldsRequiredDatabase()`; the BO exposes it for customers and
  addresses. That is why `(new Address())->add()` can fail on a shop and pass on another.
- Dates: `Validate::isDate()` uses `checkdate()` and **rejects `0000-00-00 00:00:00`**; use `isDateFormat`
  (pattern only) or `isDateOrNull` for nullable/zero dates.
- Validator availability:

| `Validate::` method | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `isAnything`, `isPasswd`, `isPasswdAdmin`, `isPlaintextPassword` | yes | yes | **removed** |
| `isAcceptablePasswordLength`, `isAcceptablePasswordScore`, `isPositiveInt`, `isValidObjectClassName` | no | yes | yes |
| `isGtin`, `isRequiredWhenActive`, `defaultLanguageRequiredWhenActive` | no | no | yes |

A `validate` name that does not exist as a method throws `PrestaShopException('Validation function not found…')`
at save time on the version that lacks it, not at install time. Stay with the long-lived ones (`isUnsignedId`,
`isUnsignedInt`, `isInt`, `isBool`, `isFloat`, `isPrice`, `isGenericName`, `isCleanHtml`, `isString`, `isJson`,
`isDate`, `isDateFormat`, `isEmail`, `isUrl`, `isAbsoluteUrl`, `isLinkRewrite`, `isReference`, `isSha1`, `isMd5`).

---

## 4. Cache traps

Two unrelated caches sit between you and the table.

**A. Per-request object cache** `[core]`. `EntityMapper::load()` stores the loaded row in the in-memory
`Cache::$local` under `objectmodel_<class>_<id>_<id_shop>_<id_lang>`; a later `new MyThing($id)` in the same
request is served from it without a query.

- `update()` and `delete()` call `clearCache()` for that object; `add()` has nothing to clear.
- **Raw SQL bypasses it.** `Db::update('mymodule_thing', …)` followed by `new MyThing($id)` returns the old
  values. Either write through the object or call `$obj->clearCache()` / `Cache::clean('objectmodel_MyThing_*')`.
- Long-running loops: the local cache is emptied wholesale when it exceeds 1000 entries, so it does not grow
  forever, but for imports call `ObjectModel::disableCache()` first (static, exists on the three versions;
  `enableCache()` restores it).
- Two workers do not share it: a webhook and a cron touching the same row each see their own snapshot. Decide
  with SQL (`UPDATE … WHERE status = 'pending'`), not with a loaded object.

**B. SQL query cache** `[core]` (`classes/cache/Cache.php`). Active only when a cache server is configured
(`_PS_CACHE_ENABLED_`). Read methods cache results keyed by the SQL text; any write issued **through `Db`**
invalidates the entries of the tables named in the statement.

- Never cached (blacklist identical on the three versions): `cart`, `cart_cart_rule`, `cart_product`,
  `connections`, `connections_source`, `connections_page`, `customer`, `customer_group`, `customized_data`,
  `guest`, `pagenotfound`, `page_viewed`, `employee`, `log`. Module tables are cached like any other.
- Writes that do not go through `Db` (Doctrine, another application, a manual fix) invalidate nothing.
- Empty results are cached as an empty array: with the cache on, `getRow()` can return `[]` and `getValue()`
  `null` where the uncached path returns `false`. Test with `!$row` / `empty()`, never `=== false`.
- For state checks (locks, idempotency keys, "already processed") pass `$use_cache = false`.

---

## 5. Lang fields and languages

- Name the table `<prefix><something>_lang` with an `id_lang` column. `Language::add()` copies the
  default-language rows of **every table whose name ends in `_lang`** to the new language, and
  `Language::delete()` deletes the rows of that language from every `*_lang` table that has an `id_lang` column
  `[core]` (`classes/Language.php`). A lang table named differently is skipped by both, and new languages
  then show empty labels.
- Fill every language before `add()`:

```php
foreach (Language::getIDs(false) as $idLang) {
    $thing->title[(int) $idLang] = $titleByLang[$idLang] ?? $defaultTitle; // PHP 7.0+ syntax
}
```

- Reading one language cheaply: `new MyThing($id, $idLang)`; for lists, join the lang table in SQL instead of
  instantiating objects.
- `required` on a lang field is enforced only for the shop default language (`PS_LANG_DEFAULT`).

---

## 6. Built-in helpers and conventions

| Helper | Contract `[core]` |
|---|---|
| `toggleStatus()` | needs an `active` **property** (else `PrestaShopException`); flips it and calls `update(false)` restricted to `active` — on 1.7.8 the restriction does not apply to common fields, so the whole row is rewritten |
| `softDelete()` | needs a `deleted` field in the definition (else `PrestaShopException`); sets it and calls `update()` — fires **Update** hooks, not Delete |
| `duplicateObject()` | copies the main row with raw SQL (no validation, no Add hooks), lang rows and shop rows; returns the new object or `false`. 9.1 only: fires `actionObjectDuplicateAfter` / `actionObject<Class>DuplicateAfter` with `oldObject`, `newObject` |
| `ObjectModel::existsInDatabase($id, $table)` | `true` when a row with that id exists; pass both arguments for 1.7.8 compatibility; it assumes the key column is `id_<table>` |
| `hydrate(array $row, $id_lang = null)` | fills the object from a row you already fetched; `ObjectModel::hydrateCollection($class, $rows, $id_lang = null)` builds a list from one query |
| `ObjectModel::getDefinition($class, $field = null)` | read a definition (or one field) without instantiating |
| `getFieldsRequiredDatabase()` / `addFieldsRequiredDatabase($fields)` | the merchant-defined required fields of §3 |

Positions are **not** a base feature. Core classes implement the convention themselves (`Carrier`, `Category`,
`CMS`, `Feature`…): a `position` int column, `updatePosition($way, $position)`, a static `cleanPositions(...)`
that renumbers after a delete, and `getHigherPosition()` used in `add()`. The legacy BO list calls
`$object->updatePosition((int) Tools::getValue('way'), (int) Tools::getValue('position'))` when the controller
sets `$this->position_identifier` → [[back-office]]. Renumber inside one statement or one transaction; two
concurrent drags otherwise produce duplicate positions.

---

## 7. PHP-version effects on ObjectModel code

PHP ranges per branch `[docs]`: 1.7.8 → PHP 7.1–7.4; 8.0–8.2 → 7.2.5–8.1; 9.0 → 8.1–8.4; 9.1 → 8.1–8.5.

- **Dynamic properties.** `ObjectModel` carries no `#[AllowDynamicProperties]` on any of the three versions
  `[core]`. A field listed in `$definition` without a declared `public $x` works through dynamic property
  creation, which PHP 8.2 deprecates `[docs]`. Only 9.x can run on 8.2+, so the symptom ("Creation of dynamic
  property MyThing::$x is deprecated" in dev mode, logs filling up) appears on 9 only. Declare every field, plus
  `$id`-adjacent helpers you assign (`$this->something_cached`).
- **Types coming back from the database.** With PHP 8.1+ the MySQL PDO driver returns integers and floats as
  native types instead of strings `[docs]`, and core does not enable `PDO::ATTR_STRINGIFY_FETCHES` `[core]`.
  `$row['id_order'] === '12'` is true on 1.7.8 (PHP 7) and false on 9.1. `DECIMAL` columns stay strings on both.
  Cast before comparing: `(int) $row['id_order'] === 12`.
- **Loaded booleans.** On 8.1/9.1 `EntityMapper` casts `TYPE_BOOL` fields with `strval()`, giving `'0'`/`'1'`;
  1.7.8 gives whatever the driver returned. `'0'` is falsy, but `=== false`/`=== 0` checks fail everywhere.
  Use `(bool) $obj->active`.
- Typed core signatures on 9.1 (`deleteSelection(array $ids)`, `getShopId(): int`) turn sloppy overrides into
  fatal signature mismatches; do not redeclare core methods with different parameter lists.

---

## 8. `Db` API reference

`Db::getInstance()` returns the shared connection (class `DbPDO` when PDO is available, else `DbMySQLi`
`[core]` `classes/db/Db.php`). Table arguments of `insert`/`update`/`delete` are **without** prefix; raw SQL
needs `_DB_PREFIX_`.

| Method | Returns on success | No rows | Notes |
|---|---|---|---|
| `executeS($sql, $array = true, $use_cache = true)` | array of assoc rows | `[]` | only for statements starting with `SELECT`, `SHOW`, `EXPLAIN`, `DESCRIBE`, `DESC`, `CHECKSUM` (optionally after `(`); anything else throws `PrestaShopDatabaseException` — including a `WITH …` CTE; also refuses any SQL containing the substrings `outfile` or `dumpfile` |
| `getRow($sql, $use_cache = true)` | assoc array | `false` (or `[]` from the query cache) | appends ` LIMIT 1` |
| `getValue($sql, $use_cache = true)` | first column | `false`; SQL `NULL` gives `null` | built on `getRow()` |
| `execute($sql, $use_cache = true)` | `true` | — | one statement per call |
| `insert($table, $data, $null_values = false, $use_cache = true, $type = Db::INSERT, $add_prefix = true)` | `true` | `true` for empty `$data` | below |
| `update($table, $data, $where = '', $limit = 0, $null_values = false, $use_cache = true, $add_prefix = true)` | `true` even when no row matched | — | `$where` is raw SQL |
| `delete($table, $where = '', $limit = 0, $use_cache = true, $add_prefix = true)` | `true` | — | empty `$where` deletes everything |
| `query($sql)` | driver result (`PDOStatement`) | — | no cache handling; reconnects once on error 2006 |
| `Insert_ID()` | last auto-increment id (string from PDO — cast) | `0`/`'0'` | call right after the insert on the same connection |
| `Affected_Rows()` | rows changed by the last statement | `0` | calls `rowCount()` on the last result — fatal `Error` if that statement failed and returned `false` |
| `numRows()` | rows of the last `SELECT` | | |
| `getMsgError()`, `getNumberError()` | driver message / code of the last error | | meaningful on 1.7.8; on 8.1+ you get an exception first |
| `escape($string, $html_ok = false, $bq_sql = false)` | escaped string | | what `pSQL()` / `bqSQL()` call |
| `getVersion()` | server version string | | `SELECT VERSION()` |
| `getLink()` | the `PDO` (or `mysqli`) handle | | §9 |
| `disableCache()` / `enableCache()` | — | | switch the query cache for this connection |

### `insert()` / `update()` data rules `[core]`

- Values are wrapped in single quotes **without escaping**. You escape: `pSQL()` for strings, casts for
  numbers. Column names are backtick-escaped for you.
- A value may be `['type' => 'sql', 'value' => 'NOW()']` to inject an expression unquoted.
- PHP `null`/`''` → the literal `''` unless `$null_values` is `true`, in which case both become `NULL` — for
  **every** column of the call. `false` is written as `''`, not `0`.
- Multi-row insert: pass a list of rows with identical keys in identical order (mismatch →
  `PrestaShopDatabaseException`).
- Types: `Db::INSERT` 1, `Db::INSERT_IGNORE` 2, `Db::REPLACE` 3, `Db::ON_DUPLICATE_KEY` 4 (same values on the
  three versions). `ON_DUPLICATE_KEY` is single-row only and generates `ON DUPLICATE KEY UPDATE` for **all**
  supplied columns with the supplied values — including `date_add` and counters you meant to keep. For a real
  upsert with different insert/update parts write the SQL yourself. `REPLACE` deletes then inserts: the
  auto-increment id changes and omitted columns fall back to defaults.

### Failure behaviour — the part that differs

`DbPDO::_query()` `[core]` (`classes/db/DbPDO.php`):

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Body | `return $this->link->query($sql);` | `try { … } catch (PDOException $e) { throw new PrestaShopException(…); }` | as 8.1 |
| `PDO::ATTR_ERRMODE` set by core | no | no | not on purpose — but effectively **silent** from 9.1.0, see below |
| PHP running it | 7.1–7.4 (PDO default: silent) | 7.2.5–8.1 | 8.1–8.5 |
| PDO error mode on the legacy link `[measured]` | `0` silent (PHP 7.4) | `2` exception (PHP 8.1) | `0` silent (PHP 8.5) |
| A failing statement in production mode `[measured]` | returns `false` | **throws `PrestaShopException`** | returns `false` |
| The same with dev mode on (`_PS_DEBUG_SQL_` follows `_PS_MODE_DEV_`) `[measured]` | throws `PrestaShopDatabaseException` | throws `PrestaShopException` | throws `PrestaShopDatabaseException` |

`[measured]` = executed on the pinned images 1.7.8.11 (PHP 7.4.33), 8.1.6 (PHP 8.1.33) and 9.1.4 (PHP 8.5.0)
on 2026-12-23, with `Db::getRow('SELECT 1 AS a LIMIT 1')` (core appends a second `LIMIT 1`) and
`Db::execute('SELEC 1')`.

Why 9.1 is silent although its `_query()` has the same `try/catch` as 8.1: since 9.1.0
`DbPDO::getPDO()` builds the connection options with `array_merge($options, [...])`
(`classes/db/DbPDO.php`). `array_merge()` renumbers integer keys, so the option values land on attributes
0–3 instead of the intended ones: the `false` meant for `MYSQL_ATTR_MULTI_STATEMENTS` becomes
`PDO::ATTR_ERRMODE` (attribute 3) = silent. The same code is in every release from 9.1.0 to 9.2.2 and in the development branch (release tags read on
2026-12-24; the 9.1.5 file is byte-identical to 9.1.4); 9.0.x builds the options without `array_merge`
`[core-gh]`. Only 9.1.4 was executed — the other releases were read, not run. A later release may fix this,
and then 9.x will behave like 8.1 — do not depend on either behaviour.

A second measured consequence: on 9.1.4 the legacy connection **accepts stacked statements**
(`Db::execute('DO 1; DO 2')` returns `true` with `_PS_ALLOW_MULTI_STATEMENTS_QUERIES_` = `false`), because the
option that should disable them never reaches PDO. On 8.1.6 the same call fails with a syntax error.
See [[security]].

So the same duplicate-key insert is a quiet `false` on 1.7.8 and 9.1 and an uncaught exception on 8.1. Code
shared across versions must handle both:

```php
try {
    $ok = Db::getInstance()->insert('mymodule_event', [
        'event_id' => pSQL($eventId),
        'date_add' => date('Y-m-d H:i:s'),
    ]);
} catch (Exception $e) { // PrestaShopException and PrestaShopDatabaseException both extend Exception
    $ok = false;
}
if (!$ok) {
    // handle
}
```

When "already there" is an expected outcome, do not rely on the error at all:

```php
$db = Db::getInstance();
$db->insert('mymodule_event', ['event_id' => pSQL($eventId)], false, false, Db::INSERT_IGNORE);
$claimed = ((int) $db->Affected_Rows() === 1); // 0 = another request got there first
```

The same idea for state transitions — the database, not PHP, arbitrates:

```php
$db->update('mymodule_thing', ['status' => 'processing'],
    'id_mymodule_thing = ' . (int) $id . ' AND status = \'pending\'', 0, false, false);
$won = ((int) $db->Affected_Rows() === 1);
```

MySQL reports rows actually changed, not rows matched `[docs]`, and core does not set the "found rows" client
flag `[core]`, so a second identical update returns `0`.

Other constraints of the connection `[core]`:

- **`sql_mode` is emptied**: `connect()` runs `SET SESSION sql_mode = ''` on the three versions. Through `Db`,
  MySQL is permissive: over-long strings are truncated, `''` in an int column becomes `0`, invalid and zero
  dates are accepted, missing values for `NOT NULL` columns without default get the implicit default — all
  silently. Validate in PHP; the database will not.
- **One statement per call**: multi-statement queries are meant to be disabled
  (`_PS_ALLOW_MULTI_STATEMENTS_QUERIES_` is `false`) and are rejected on 1.7.8 and 8.1; 9.1.0+ accepts them by
  accident (see "Failure behaviour") — never rely on that. An install file with several statements must be split and executed one by one — the pattern used by
  native modules `[native]` (psgdpr `sql/install.php`, blockwishlist, ps_googleanalytics: an array of statements
  run in a `foreach`, stopping at the first `false`).
- Charset is `utf8mb4` on the connection (`SET NAMES utf8mb4`).

---

## 9. Transactions

There is no transaction API in `classes/db/` on any of the three versions `[core]`. Options:

```php
$db = Db::getInstance();
$db->execute('START TRANSACTION');
try {
    // … several $db->insert()/update() calls, each checked …
    if (!$ok) {
        throw new Exception('step failed'); // needed for 1.7.8, where failures only return false
    }
    $db->execute('COMMIT');
} catch (Exception $e) {
    $db->execute('ROLLBACK');
    throw $e;
}
```

Rules that keep this correct:

- **Same connection.** `Db::getInstance()` (master) for everything inside; a replica connection
  (`Db::getInstance(false)` / `_PS_USE_SQL_SLAVE_`) or the Doctrine connection is a different session and sees
  nothing uncommitted. ObjectModel writes use the master connection, so they are inside your transaction.
- **DDL ends it.** `CREATE TABLE`, `ALTER TABLE`, `DROP TABLE`, `TRUNCATE`, `RENAME TABLE`, `CREATE INDEX`
  commit implicitly `[docs]`. Upgrade scripts that mix schema and data changes cannot be made atomic; make each
  step idempotent instead (§12).
- **InnoDB only.** `_MYSQL_ENGINE_` is the configured engine (`config/bootstrap.php`); on a MyISAM table
  `ROLLBACK` does nothing.
- **Hooks run inside.** `actionObject*` handlers of other modules execute within your transaction; one of them
  running DDL or sending mail makes rollback partial or misleading. Keep transactions around your own tables.
- **Core nests nothing.** If core code you call issues its own `START TRANSACTION`, your transaction is
  committed implicitly `[docs]`. Do not wrap `validateOrder()` or other large core operations.
- **Query cache.** Invalidation happens at statement time, not at commit; a rolled-back write has already
  cleared cache entries (harmless), but another request may re-cache pre-commit data. Read state with
  `$use_cache = false`.
- `getLink()->beginTransaction()` works when the handle is a `PDO`, but the handle is a `mysqli` object on a
  server without PDO, and on PHP 8+ PDO tracks the real transaction state (`inTransaction()` is `false` after an
  implicit commit `[docs]`), so a later `commit()` has nothing to commit. The plain SQL statements above behave
  the same on every driver and PHP version.

`SELECT … FOR UPDATE` pitfalls are covered in [[cross-version-patterns]].

---

## 10. `DbQuery`

Builder for `SELECT` (and `DELETE`); it concatenates strings and **escapes nothing**.

| Method | Notes `[core]` (`classes/db/DbQuery.php`) |
|---|---|
| `select($fields)` | repeated calls are joined with commas; default `*` |
| `from($table, $alias = null)` | table without prefix (prefix added); 8.1/9.1 also accept a `DbQuery` as sub-query, 1.7.8 does not |
| `leftJoin`, `innerJoin`, `leftOuterJoin`, `rightJoin($table, $alias = null, $on = null)` | prefix added |
| `naturalJoin($table, $alias = null)`, `join($rawSql)` | `join()` takes the whole clause, **you** add the prefix |
| `where($restriction)` | repeated calls are ANDed, each wrapped in parentheses; write `OR` inside one call |
| `having`, `groupBy`, `orderBy` | raw fragments |
| `limit($limit, $offset = 0)` | ints |
| `type('SELECT' or 'DELETE')` | default `SELECT` |
| `build()` / `__toString()` | throws `PrestaShopException` when no `from()` was given |
| `getQuery()` | internal parts as array — 8.1/9.1 only |

Use it for filters assembled conditionally; write plain SQL for `UNION`, sub-queries on 1.7.8, window functions
and `INSERT … SELECT`. With `getRow()`/`getValue()` do not call `limit()` — they append their own `LIMIT 1`.

```php
$q = new DbQuery();
$q->select('t.id_mymodule_thing, t.status, tl.title')
  ->from('mymodule_thing', 't')
  ->leftJoin('mymodule_thing_lang', 'tl',
      'tl.id_mymodule_thing = t.id_mymodule_thing AND tl.id_lang = ' . (int) $idLang)
  ->where('t.id_customer = ' . (int) $idCustomer)
  ->orderBy('t.date_add DESC')
  ->limit(20);
$rows = Db::getInstance()->executeS($q);
```

---

## 11. `PrestaShopCollection`

`new PrestaShopCollection('MyThing', $id_lang = null)` — lazy list of hydrated objects.

- Filters: `where($field, $operator, $value)` with operators `=`, `!=`, `<>`, `>`, `>=`, `<`, `<=`, `like`,
  `notlike`, `regexp`, `notregexp`; an array value with `=`/`in` or `!=`/`<>`/`notin` builds `IN`/`NOT IN`;
  values are escaped for you. Raw variants `sqlWhere('{field} …')`, `having`, `sqlHaving`.
- `orderBy($field, 'asc'|'desc')`, `sqlOrderBy`, `groupBy`, `sqlGroupBy`, `setPageSize($n)`,
  `setPageNumber($n)`, `join($association, $on = '', $type = null)` (needs `associations` in the definition).
- `getFirst()` (`false` when empty), `getLast()`, `getAll()`, `getResults()`, `count()`, `foreach`,
  array access.
- Costs `[core]`: always `SELECT *` on the main table (plus lang), every row becomes a full object, and
  `count()` loads the whole result set. Multilang without `$id_lang` joins all languages, so page size applies
  to joined rows, not objects.

Good for "a handful of objects in the BO"; wrong for front-office lists, exports and counts — use
`Db::executeS()` with explicit columns and `hydrateCollection()` only when you really need objects.

---

## 12. Table design for a module

Core conventions `[schema]`: every core table is created with `ENGINE=<configured engine>` and
`DEFAULT CHARSET=utf8mb4`; there is **not a single `FOREIGN KEY`** in the core schema of the three versions;
money is `DECIMAL(20,6)`, currency rates `DECIMAL(13,6)`; booleans `TINYINT(1) UNSIGNED`; ids `INT(10/11)
UNSIGNED`.

```php
$sql = 'CREATE TABLE IF NOT EXISTS `' . _DB_PREFIX_ . 'mymodule_thing` (
    `id_mymodule_thing` INT(10) UNSIGNED NOT NULL AUTO_INCREMENT,
    `id_customer` INT(10) UNSIGNED NOT NULL DEFAULT 0,
    `event_id` VARCHAR(64) NOT NULL,
    `status` VARCHAR(32) NOT NULL DEFAULT \'pending\',
    `amount` DECIMAL(20,6) NOT NULL DEFAULT 0,
    `payload` TEXT NULL,
    `active` TINYINT(1) UNSIGNED NOT NULL DEFAULT 1,
    `date_add` DATETIME NOT NULL,
    `date_upd` DATETIME NOT NULL,
    PRIMARY KEY (`id_mymodule_thing`),
    UNIQUE KEY `event_id` (`event_id`),
    KEY `id_customer` (`id_customer`),
    KEY `status_date` (`status`, `date_add`)
) ENGINE=' . _MYSQL_ENGINE_ . ' DEFAULT CHARSET=utf8mb4';
```

- **Prefix and name**: `_DB_PREFIX_` + module name + entity. Never a bare generic name (`log`, `queue`) — the
  prefix is shared by every module of the shop.
- **Engine**: `_MYSQL_ENGINE_`, as native modules do `[native]` (ps_emailsubscription, psgdpr, blockwishlist).
  Do not hard-code an engine.
- **Charset**: `utf8mb4`, matching the core tables and the connection. Many native modules still write
  `DEFAULT CHARSET=utf8` `[native]` (ps_emailsubscription, psgdpr, ps_imageslider); that 3-byte charset drops emoji and some CJK characters and gives mixed
  collations in joins with core `utf8mb4` columns. Do not name a collation: versions newer than your minimum
  have collations older servers do not know.
- **Index length**: with `utf8mb4` an indexed `VARCHAR` can need 4 bytes per character; InnoDB's index prefix
  limit is 767 bytes for `COMPACT`/`REDUNDANT` row formats (191 characters) and 3072 bytes for `DYNAMIC`
  `[docs]`. Keep indexed strings at `VARCHAR(191)` or shorter, or index a prefix, and never put a `UNIQUE` on a
  `TEXT`.
- **Unique keys are your idempotency tool** (§8). Core itself is loose here — `cart_rule.code`,
  `customer.email`, `orders.reference`, `orders.id_cart` and `configuration.name` are all non-unique `[schema]` —
  so do not assume uniqueness when joining core tables.
- **Foreign keys**: follow core and do not declare them. Core deletes its rows without knowing your table; a
  module FK to the orders or customer table turns a merchant's delete into an SQL error — an exception on
  8.1/9.1 (§8). Clean up in hooks (`actionObjectCustomerDeleteAfter`, `actionObjectOrderDeleteAfter`…)
  and tolerate orphans in reads (`LEFT JOIN`).
- **Lang table**: `<table>_lang` with (`id_<table>`, `id_lang`) primary key (§5). **Shop table**: only for
  multistore-aware modules.
- **Nullable vs zero**: prefer `NULL` for "unknown" dates/ids on your own tables, with `allow_null` in the
  definition; the zero-date habit of core only works because `Db` disables strict mode.
- **Money**: `DECIMAL(20,6)` and round in PHP at the currency precision → [[orders-cart-pricing]].
- **Big or append-only tables** (logs, queue): add the index you will purge by (`date_add`), and purge.

Uninstall: `DROP TABLE IF EXISTS` each table (ask the merchant before destroying business data →
[[module-lifecycle]]).

---

## 13. Schema changes in upgrade scripts

Upgrade files and their trigger are covered in [[module-lifecycle]]. The data-layer rules:

- **A script can run twice** (a failed upgrade is retried from the same version; a reset re-runs install SQL).
  `ALTER TABLE … ADD COLUMN` on an existing column fails — as `false` on 1.7.8, as an exception on 8.1/9.1.
  Guard every change:

```php
function mymodule_column_exists($table, $column)
{
    $rows = Db::getInstance()->executeS(
        'SHOW COLUMNS FROM `' . _DB_PREFIX_ . bqSQL($table) . '` LIKE \'' . pSQL($column) . '\'',
        true,
        false
    );

    return !empty($rows);
}

function upgrade_module_1_2_0($module)
{
    if (!mymodule_column_exists('mymodule_thing', 'retry_count')) {
        if (!Db::getInstance()->execute(
            'ALTER TABLE `' . _DB_PREFIX_ . 'mymodule_thing`
             ADD COLUMN `retry_count` INT(10) UNSIGNED NOT NULL DEFAULT 0'
        )) {
            return false;
        }
    }

    return true;
}
```

  The same check is what native modules use `[native]` (ps_checkout, ps_eventbus: `SHOW COLUMNS FROM … LIKE`
  before `ALTER TABLE`). Indexes: `SHOW INDEX FROM … WHERE Key_name = '…'`. Tables: `CREATE TABLE IF NOT EXISTS`.
- `ADD COLUMN IF NOT EXISTS` / `DROP COLUMN IF EXISTS` are MariaDB syntax `[docs]`; MySQL rejects them. Do not
  use them in a module that must run on both.
- Wrap the guard and the `ALTER` in `try/catch (Exception $e)` and return `false` from the upgrade function so
  the module manager reports the failure instead of a white page on 8.1/9.1.
- New `NOT NULL` column: give a `DEFAULT`, or existing rows depend on permissive mode.
- Changing a column that is also in `$definition`: ship the definition change and the upgrade script in the same
  version; between file replacement and the upgrade run, the new class already reads the old table — keep new
  fields optional in code until the script has run.
- Data migrations on large tables: batch by primary key ranges; a single `UPDATE` over a million rows holds
  locks and can exceed the web request time limit.
- Never run schema changes from a constructor or a hook "if the column is missing"; that hides failures and
  costs a query per request.

---

## 14. MySQL and MariaDB: what you may use

Minimums `[docs]`: PrestaShop 1.7 documents MySQL 5.7; 8 and 9 document MySQL 5.7 or MariaDB 10.2 as the
minimum. Shops in the wild also run MySQL 8.x and recent MariaDB.

| Feature | Why to avoid in a distributable module |
|---|---|
| `WITH …` common table expressions, window functions | not in MySQL 5.7 `[docs]`; and `Db::executeS()` refuses a statement that starts with `WITH` on the three versions `[core]` |
| Native `JSON` column type | in MariaDB it is an alias for `LONGTEXT` with a validity check `[docs]`, so type-specific behaviour differs; core 1.7.8/8.1 use none. Store JSON in `TEXT` and decode in PHP |
| `ADD COLUMN IF NOT EXISTS` and other `IF [NOT] EXISTS` on columns/indexes | MariaDB only `[docs]` |
| Expression defaults, e.g. `DEFAULT (UUID())` | MySQL 8.0 feature `[docs]`, absent from 5.7 |
| Explicit collations of one vendor/version | unknown on the others; let the table default apply |
| `SELECT … INTO OUTFILE`, `LOAD DATA` | blocked by `executeS()` substring check `[core]` and by hosting privileges |
| Stored procedures, triggers, events, views | need privileges shared hosting accounts usually lack, and are invisible to merchants' backups and migrations |
| Relying on strict-mode errors | `Db` runs with `sql_mode = ''` `[core]` |
| Relying on `ONLY_FULL_GROUP_BY` being off | true through `Db`, but the Doctrine connection only removes that one flag and keeps the server's other strict flags `[schema]` — SQL moved from `Db` to Doctrine can start failing on zero dates or truncated strings |

What core itself relies on, and is therefore safe on every supported server: `INSERT … ON DUPLICATE KEY
UPDATE`, `INSERT IGNORE`, `REPLACE`, multi-row inserts (all generated by `Db::insert()`), derived tables,
`GROUP_CONCAT`, `CASE`, `IFNULL`, `SHOW COLUMNS`.

---

## 15. Dates and time

- PHP side: `config/config.inc.php` calls `date_default_timezone_set()` with the shop setting `PS_TIMEZONE`
  `[core]`. `ObjectModel` stamps `date_add`/`date_upd` with PHP `date('Y-m-d H:i:s')`, i.e. **shop-local time**.
- SQL side: `NOW()`/`CURRENT_TIMESTAMP` use the database session time zone, which nobody aligns with
  `PS_TIMEZONE`. Core mixes both (`CartRule::checkValidity()` compares with PHP `time()`,
  `CartRule::autoAddToCart()` with SQL `NOW()`), which is the origin of "voucher valid in the cart but not
  auto-applied" reports on servers with a different DB time zone.
- Rule for module tables: generate every timestamp in PHP and pass it as a literal, and compare against a PHP
  literal too (`'date_add < \'' . pSQL(date('Y-m-d H:i:s', $ts)) . '\''`). Then the values are consistent with
  core columns and independent of the DB server.
- `DATETIME` stores what you give it (no zone). `TIMESTAMP` is converted from the connection's time zone to
  UTC and back, and ends at 2038-01-19 `[docs]` — avoid it.
- Durations and schedules across DST changes: store a Unix timestamp (`INT UNSIGNED`) next to or instead of
  the `DATETIME`.
- Display: `Tools::displayDate()` changed signature — 1.7.8 `($date, $id_lang = null, $full = false,
  $separator = null)`, 8.1 `($date, $full = false)`, 9.1 `($date, bool $full = false)`. The 1.7 call
  `Tools::displayDate($date, null, true)` shows a date **without time** on 8.1 (the `null` lands in `$full`) and
  is a `TypeError` on 9.1 (`null` for a `bool` parameter). Format with
  `date($context->language->date_format_full, strtotime($date))`, which is what the method does on the three
  versions, or branch on the version.

---

## 16. Neighbouring topics in one paragraph each

**Doctrine.** The Symfony side has its own DBAL connection configured in `app/config/doctrine.yml` (charset
`utf8mb4`; an init command that only strips `ONLY_FULL_GROUP_BY`) `[schema]`. It is a second database session:
no shared transaction with `Db`, no `Db` query-cache invalidation, stricter SQL mode. Use it where a container
exists and you need repositories, grids or query builders → [[symfony-modern]], [[persistence]].

**Raw SQL safety.** Everything in this file that takes a string (`$where`, `DbQuery` fragments, `sqlWhere()`,
`updateMultishopTable()` values) is concatenated as is. Cast ints, `pSQL()` strings, `bqSQL()` identifiers,
whitelist `ORDER BY` columns and directions → [[security]].

**Configuration or a table?** A handful of scalar settings → `Configuration`. Anything with rows, history,
per-entity state, concurrency or more than a few kilobytes → a table. `ps_configuration` has no unique key on
`name` and is loaded whole into memory on every request → [[configuration-context]], [[performance]].

---

## Only for multistore-aware modules

- Declare the association once per request before using the class (module constructor):
  `Shop::addTableAssociation('mymodule_thing', ['type' => 'shop']);` and create `<table>_shop` with
  (`id_mymodule_thing`, `id_shop`) primary key. `ObjectModel` then writes one `_shop` row per shop of
  `$this->id_shop_list` (default: the shops of the current context) and deletes them in `delete()`.
- Fields flagged `'shop' => true` are stored in both tables; the main table keeps the value of the default shop.
- `'multilang_shop' => true` adds `id_shop` to the lang table key; 8.1/9.1 `PrestaShopCollection` filters on it,
  1.7.8 does not.
- `ObjectModel::updateMultishopTable($classname, $data, $where = '')` is a static bulk `UPDATE` across the main
  and `_shop` tables for the shops of the current context. It is meaningful **only** for shop-associated
  tables, fires no hooks, clears no object cache, and interpolates `$data` values into the SQL unescaped — cast
  and `pSQL()` them yourself.
- `PrestaShopCollection` does not join `_shop` tables; shop-specific values need SQL with
  `Shop::addSqlAssociation()`.

---

## Traps

1. **Failing SQL: `false` on 1.7.8, exception on 8.1/9.1** (§8). Check return values *and* catch.
2. **`TYPE_STRING` strips tags and mangles `<`** — JSON, HTML, signatures and templates need `TYPE_HTML`
   (non-`isCleanHtml` validator) or `TYPE_SQL`.
3. **`TYPE_HTML` is purified only with `validate => 'isCleanHtml'`**; otherwise it is stored raw and you own the
   XSS risk on output.
4. **`validate` is skipped on empty values; `required` accepts `0`.**
5. **`default` in the definition is not a default value** — it only feeds validation. Set property defaults
   (`public $status = 'pending';`) and column defaults.
6. **Orphan main row on 1.7.8/8.1** when a lang field fails validation inside `add()`. Call
   `validateFields(false)` and `validateFieldsLang(false)` yourself before `add()`.
7. **`setFieldsToUpdate()` does not protect common columns on 1.7.8**: a "partial" update still writes every
   field of a stale object and overwrites concurrent changes. For a single-column change use `Db::update()` and
   `clearCache()`.
8. **Stale object after raw SQL** (§4A) and **cached state checks** (§4B).
9. **`Db::insert()`/`update()` do not escape values**, and `ON_DUPLICATE_KEY` overwrites every supplied column.
10. **`null` becomes `''`** in `insert()`/`update()` unless `$null_values`, and then `''` becomes `NULL` too.
11. **`Affected_Rows()` after a failed statement is a fatal error** on 1.7.8 (result is `false`).
12. **`executeS()` rejects `WITH`, and any query mentioning `outfile`/`dumpfile`** — including as data inside a
    string literal.
13. **No strict mode through `Db`, strict mode through Doctrine.**
14. **DDL commits your transaction; other modules' hooks run inside it.**
15. **Lang tables not named `*_lang`** are ignored when languages are added or removed.
16. **Undeclared properties** for definition fields → deprecations on PHP 8.2+ (9.x).
17. **Native numeric types from PDO on PHP 8.1+** break `===` comparisons with strings.
18. **Validators removed in 9.1** (`isAnything`, password ones) fail at save time, not at install.
19. **`softDelete()`/`toggleStatus()` fire Update hooks**; `duplicateObject()` fires no Add hooks.
20. **`save()` with `force_id`** updates a non-existent row. Use `add()`.
21. **`Tools::displayDate($d, null, true)`** silently loses the time on 8.1 and throws `TypeError` on 9.1.
22. **`deleteSelection()` mutates the instance** it is called on (`$this->id` ends as the last id).
23. **`'shop' => true` copied from a core definition** into a module class whose table is not shop-associated:
    the field is dropped from every insert and update, with no error.

## Tips and tricks

- Put all SQL of the module in one repository-style class per table. Version differences (§8) and cache flags
  then have exactly one home, and review for injection becomes a single file → [[security]].
- Add `private static function db()` returning `Db::getInstance()` and never use the replica instance for
  module tables; replication lag turns "insert then read" into intermittent bugs.
- Use ObjectModel for entities the BO edits (forms, lists, lang fields, hooks for other modules) and plain
  tables + SQL for logs, queues, counters and idempotency keys. Not every table needs a class.
- Other modules can observe your entities for free: `actionObject<YourClass>AddAfter`/`UpdateAfter`/
  `DeleteAfter` are fired by the base class. Document the class name as part of your module's API, and keep it
  stable.
- Listening to core entities works the same way (`actionObjectOrderUpdateAfter`,
  `actionObjectProductDeleteAfter`…), but these fire on *every* save, including the several `update()` calls
  core makes per order status change. Make handlers cheap and idempotent, and never call `$object->save()` on
  the same object from its own Update hook without a re-entrancy guard.
- `ObjectModel::hydrateCollection()` over one joined query replaces N `new MyThing($id)` calls in lists.
- For counters use `Db::execute('UPDATE … SET n = n + 1 WHERE …')`; load-modify-save loses increments under
  concurrency.
- A cheap named lock without a table: `SELECT GET_LOCK('<dbprefix>mymodule_job', 0)` through `getValue()` with
  `$use_cache = false` (returns `1` when obtained, `0` when someone else holds it) and `RELEASE_LOCK()` at the
  end. The lock is released when the session ends, even abnormally, and is not tied to transactions `[docs]`, so
  a crashed cron cannot block the next run. Lock names are server-wide and limited to 64 characters: include
  the table prefix.
- In dev mode (`_PS_MODE_DEV_`) `_PS_DEBUG_SQL_` is on and failures throw on every version; run the test suite
  once with dev mode **off** on 1.7.8 to find the places that ignore a `false`.
- Before release, install the module on a server with a different vendor than your development one (MySQL ↔
  MariaDB); schema syntax differences surface at `CREATE TABLE`, not later → [[flashlight]].
- Keep one `sql/install.php` that returns an array of statements and reuse it from `install()` and from the
  tests; keep upgrade scripts as the only place that alters existing tables.

## Sources

- PrestaShop core source, tags 1.7.8.11, 8.1.6, 9.1.4: `classes/ObjectModel.php`,
  `src/Adapter/EntityMapper.php`, `classes/Validate.php`, `classes/Language.php`, `classes/db/Db.php`,
  `classes/db/DbPDO.php`, `classes/db/DbMySQLi.php`, `classes/db/DbQuery.php`,
  `classes/PrestaShopCollection.php`, `classes/cache/Cache.php`, `classes/shop/Shop.php`, `classes/Tools.php`,
  `classes/CartRule.php`, `config/alias.php`, `config/defines.inc.php`, `config/bootstrap.php`,
  `config/config.inc.php` — every `[core]` statement — accessed 2026-12-23.
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/1.7.8.11/install-dev/data/db_structure.sql (and tags
  `8.1.6`, `9.1.4`) — engine/charset conventions, absence of foreign keys, non-unique core columns, column
  types — accessed 2026-12-23.
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/9.1.4/app/config/doctrine.yml (and tags `1.7.8.11`,
  `8.1.6`) — Doctrine connection charset and SQL-mode init command — accessed 2026-12-23.
- https://devdocs.prestashop-project.org/9/basics/installation/system-requirements/ (and the `/8/` and `/1.7/`
  editions) — supported PHP ranges, MySQL 5.7 / MariaDB 10.2 minimums — accessed 2026-12-23.
- https://devdocs.prestashop-project.org/9/development/components/database/objectmodel/ — definition
  vocabulary as documented (the `multishop` key it mentions is not in core) — accessed 2026-12-23.
- https://devdocs.prestashop-project.org/9/development/components/database/db/ — documented `Db` usage, compared
  with source — accessed 2026-12-23.
- https://www.php.net/manual/en/migration80.incompatible.php — PDO default error mode changed to exceptions;
  `PDO::inTransaction()` reflects implicit commits — accessed 2026-12-23.
- https://www.php.net/manual/en/migration81.incompatible.php — MySQL PDO returns native integers and floats —
  accessed 2026-12-23.
- https://www.php.net/manual/en/migration82.deprecated.php — dynamic properties deprecation and
  `#[AllowDynamicProperties]` — accessed 2026-12-23.
- https://dev.mysql.com/doc/refman/8.0/en/implicit-commit.html — statements that commit implicitly (DDL,
  `START TRANSACTION`) — accessed 2026-12-23.
- https://dev.mysql.com/doc/c-api/8.0/en/mysql-affected-rows.html — affected rows = rows actually changed —
  accessed 2026-12-23.
- https://dev.mysql.com/doc/refman/5.7/en/innodb-limits.html — index prefix limits 767 / 3072 bytes —
  accessed 2026-12-23.
- https://dev.mysql.com/doc/refman/8.0/en/mysql-nutshell.html — CTE, window functions, expression defaults are
  8.0 additions — accessed 2026-12-23.
- https://mariadb.com/kb/en/json-data-type/ and https://mariadb.com/kb/en/alter-table/ — JSON as `LONGTEXT`
  alias; `IF [NOT] EXISTS` clauses in `ALTER TABLE` — accessed 2026-12-23.
- Native modules ps_emailsubscription, psgdpr, blockwishlist, ps_googleanalytics, ps_imageslider (install SQL
  conventions), ps_checkout and ps_eventbus (guarded `ALTER TABLE` in upgrade scripts) — `[native]` statements —
  accessed 2026-12-23.
- https://dev.mysql.com/doc/refman/5.7/en/locking-functions.html — `GET_LOCK()` return values, release at
  session end, 64-character names — accessed 2026-12-23.
- https://dev.mysql.com/doc/refman/8.0/en/datetime.html — `TIMESTAMP` range and time-zone conversion —
  accessed 2026-12-23.

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
