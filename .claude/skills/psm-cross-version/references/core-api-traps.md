# Core API traps (version-independent)

Traps in PrestaShop core that hold on **1.7.8, 8.1 and 9.1 alike**, so no version branch fixes
them — and every one fails silently: no exception, no red layer, a wrong result. They came out of
validating `mycarrier_rj` (pengiriman project, Nov 2026) and were re-checked against the
`prestashop/prestashop-flashlight` images on 2026-12-11. The sibling
`version-safe-patterns.md` covers what *differs* between versions; this file covers what is
broken *everywhere*.

Each entry: **trap → verified fact → how it hides → safe pattern → how to prove it**.

---

## 1. Calling a core method that never existed

**Trap.** `Configuration::getGlobal($key)` reads naturally next to `Configuration::get()` and
`Configuration::updateGlobalValue()` — and it does not exist. The method is `getGlobalValue()`.

**Verified.** `classes/Configuration.php` defines `getGlobalValue()` and nothing named
`getGlobal` on 1.7.8.11 (line 252), 8.1.6 (265) and 9.1.4 (246).

**How it hides.** Lapis 1 rules list symbols that were *removed*; a symbol that never existed has
no rule. Lapis 2 drives install/upgrade through the console and never renders a controller;
Lapis 5 asserts database state. Only a page render reaches the call — in `mycarrier_rj` it sat in
`hookActionAdminControllerSetMedia`, so **every** back-office page died with HTTP 500 on all
three versions and the E2E failures looked like an environment problem.

**Safe pattern.** Never write a core method call from memory. Grep the target image:

```
docker run --rm --entrypoint grep prestashop/prestashop-flashlight:<tag> \
  -n "function <method>\b" /var/www/html/classes/<Class>.php
```

No hit = the method does not exist there. Do this for each target tag.

**How to prove it.** Lapis 1 rule `api-configuration-getglobal` catches this one name. The general
class is only caught by rendering: a hook that runs on a controller render
(`actionAdminControllerSetMedia`, `displayBackOfficeHeader`, front/back controller hooks) needs a
Lapis 4 spec that reaches a page firing it, with `expect_no_fatal`.

---

## 2. `ps_configuration` has no unique index on `name`: an upsert just inserts

**Trap.** `INSERT … ON DUPLICATE KEY UPDATE` into `ps_configuration` — hand-written or built by
`Db::insert(..., Db::ON_DUPLICATE_KEY)` — used as an atomic "claim or refresh" of a key.

**Verified.** On a live 9.1 shop `SHOW INDEX FROM ps_configuration` lists `PRIMARY` on
`id_configuration` (unique) and ordinary, non-unique indexes on `name`, `id_shop`,
`id_shop_group`. `ON DUPLICATE KEY` fires only on a primary/unique violation, so it degrades into a
plain `INSERT`: two upserts of one name left two rows; four parallel upserts on MariaDB 12.3.2
(the harness' `mariadb:lts`) left four rows, each caller seeing `ROW_COUNT() = 1`. `INSERT IGNORE`
is the same trap. (Measured on 9.1; check 1.7/8 with the query below before relying on a
difference — none is expected.)

**How it hides.** `Configuration::loadConfiguration()` keys rows by name and `Configuration::get()`
/ `getGlobalValue()` answer from that array, so duplicates collapse into one value — which one
changes with every insert. No error, no failed read.

**Safe pattern.**
- Plain settings: `Configuration::updateValue()` / `updateGlobalValue()`; not a lock.
- Anything that must be exclusive (claims, retry windows, run-once flags): use **the module's own
  table with a `UNIQUE` key** you created, so the database enforces it. Do not add indexes to core
  tables.
- If it must live in `ps_configuration`: lock a row that **already exists** with
  `SELECT … FOR UPDATE` inside a transaction, re-read inside it, write by its `id_configuration`
  — and accept a loser (see trap 3 for why the row must exist first).

**How to prove it.**

```
SELECT INDEX_NAME, COLUMN_NAME, NON_UNIQUE FROM information_schema.STATISTICS
WHERE TABLE_NAME = '<prefix>configuration' ORDER BY INDEX_NAME;
```

`NON_UNIQUE = 1` next to `name` is the answer. As a Lapis 5 scenario: `given` performs the claim
twice, `then` asserts `SELECT COUNT(*) FROM {prefix}configuration WHERE name = '<KEY>'` is `1`.

---

## 3. `Db::getRow()` / `getValue()` add their own `LIMIT 1`; `FOR UPDATE` on a missing row locks nobody

### 3a. Double `LIMIT` → silent `false`

**Verified.** `Db::getRow()` builds a `DbQuery` if given one, then **unconditionally** does
`$sql = rtrim($sql, …) . ' LIMIT 1'` — same code on 1.7.8.11, 8.1.6 and 9.1.4. `Db::getValue()`
calls `getRow()`. `DbQuery::build()` appends `LIMIT n` when `->limit()` was set.

So all of these send `… LIMIT 1 LIMIT 1`, a syntax error:

```php
Db::getInstance()->getRow('SELECT … ORDER BY id_x LIMIT 1');
Db::getInstance()->getValue('SELECT id_x FROM … LIMIT 1');
$q = (new DbQuery())->select('id_x')->from('x')->limit(1);
Db::getInstance()->getRow($q);
```

**How it hides.** Unless `_PS_DEBUG_SQL_` is on, the failed query returns `false` and nothing is
thrown — the same `false` as "no row". Measured on 9.1: `getRow()` → `false`; the identical SQL via
`executeS($sql, true, false)` returned the row. A "does the row exist?" check answers *no* forever.

**Safe pattern.** Never put `LIMIT` in SQL (or `->limit()` on a `DbQuery`) passed to `getRow()` /
`getValue()`. If you need `ORDER BY … LIMIT`, use `executeS($sql, true, false)` and take `[0]`.

**How to prove it.** Lapis 1 rule `db-getrow-with-limit` catches the call when the `LIMIT` is on
the same line. SQL assembled in a variable or a `DbQuery` built over several lines is not caught —
review those by hand (Lapis 3).

### 3b. The read cache

`getRow()`, `getValue()` and `executeS()` default to `$use_cache = true`. On a shop with
`_PS_CACHE_ENABLED_` an earlier answer is served again. Flashlight images ship with the cache
**off**, so a green run proves nothing about the cached path. Any read that a decision depends on
(claim, lock, idempotency check) must pass `$use_cache = false`.

### 3c. `SELECT … FOR UPDATE` on a row that does not exist yet

**Verified** (MariaDB 12.3.2, `REPEATABLE-READ`, the harness' `mariadb:lts`): when the predicate
matches no row, `FOR UPDATE` takes a **gap lock**, and gap locks are compatible with each other.
Caller A holding `FOR UPDATE` on a missing key for 3 s did not block caller B (197 ms, empty
result); on an existing row B waited 2026 ms for A's commit. Both "empty" callers then insert: you
get two rows, or one of them dies with `ERROR 1213` deadlock — never "exactly one creator".

**Safe pattern.** Serialise on a row that is guaranteed to exist before the race (create it at
install/upgrade, or use a UNIQUE key in the module's own table and let the second `INSERT` fail).
An empty locked read means "nothing to lock", not "I won".

**How to prove it.** Two clients: A runs `START TRANSACTION; SELECT … FOR UPDATE; SELECT SLEEP(3);
COMMIT`, B runs the same `SELECT … FOR UPDATE` and is timed — milliseconds means it was not
blocked. In a scenario, the row-count assertion of trap 2.
