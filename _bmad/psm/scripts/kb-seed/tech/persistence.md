# Persistence (data) lintas versi

Diseed 2026-06-29 dari katalog cross-version + riset devdocs doctrine.

## Pilihan
- **ObjectModel** — aman SEMUA versi (1.7/8/9), default untuk maksimal kompatibilitas. Definisikan `$definition`, buat tabel via SQL di `install()`.
- **Doctrine** — ORM 2.7 / 2.12 / 2.20 and DBAL 2.9 / 2.13 / 3.9 on 1.7.8 / 8.1 / 9.1. DBAL has no common fetch API across the three (`fetchAll()` is gone at 9.1, `fetchAllAssociative()` is missing at 1.7.8 → [[breaking-changes-9]]). Only for targets ≥1.7.6 in a modern context: entities in `src/Entity/`, auto-scanned for installed modules, namespace through composer. → [[symfony-modern]]
- **Db::getInstance() + DbQuery** — aman lintas versi untuk query langsung.

## Aturan Doctrine
- **JANGAN pakai doctrine schema tool untuk bikin tabel** — bikin FK tak kompatibel struktur PrestaShop. Bikin tabel via SQL install. Boleh `doctrine:schema:update --dump-sql` untuk generate SQL saja.
- Module entities in `src/Entity/` must use docblock annotations (`@ORM\Entity`, `@ORM\Table`, `@ORM\Column`) on 1.7.8, 8.1 **and** 9.1: the core maps module entities with Doctrine's `AnnotationDriver` only (`ModulesDoctrineCompilerPass`). Do not convert them to PHP 8 attributes while 9.1 is a target.
- Table naming: when `@ORM\Table` carries no explicit `name`, the core naming strategy maps the CamelCase class to snake_case and prepends the shop's `%database_prefix%` (ProductComment → `<prefix>product_comment`, `ps_product_comment` with the default prefix). An explicit `name` bypasses the strategy and gets no prefix — leave it out.
- Akses: `container->get('doctrine.orm.entity_manager')` → `persist()` + `flush()`; repository `getRepository()` (magic `findByX`).

## Aturan aman cross-version
- Module sederhana → ObjectModel. Butuh ORM & target tanpa 1.7 lawas → Doctrine, tapi satu jalur, jangan campur untuk entity yang sama.
- Tambah kolom ke tabel existing → SQL `upgrade/upgrade-x.y.z.php`, jangan ubah `$definition` tanpa migrasi.
- Multistore mengikuti nilai multistore efektif module (keputusan module, else default project): `ya` → simpan `id_shop`, baca `Shop::getContextShopID()`; `tidak` → tanpa dimensi toko di data baru.

Pola → [[cross-version-patterns]], [[services-di]]. Fungsi → [[function-catalog]]. Deep reference (`ObjectModel`, `Db` return values and failure modes per version, schema upgrades) → [[objectmodel-db]].

Sumber: devdocs.prestashop-project.org/9/modules/concepts/doctrine. Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees and the tag `composer.lock` files.

## Verified additions 2026-11-18 `[core]`

Verified inside the pinned flashlight images (1.7.8.11 / 8.1.6-nginx / 9.1.4-nginx).
- `Db::getInstance()->createQueryBuilder()` **does not exist** on any target — zero matches in `classes/db/Db.php` at all three tags. `DbQuery` (line 8) is the real builder; the Doctrine path is a container service (`doctrine.dbal.default_connection`, `doctrine.orm.entity_manager`), never a `Db` method.
- `Tools::b2h()` / `Tools::h2b()` and `Tools::isValidateOfShop()` are absent from `classes/Tools.php` on all three tags — hex transport stays an informal convention, not a helper.
- `Validate::isAnything` is gone in 9.1.4 (present 1.7.8 & 8.1). Of the `Validate` password helpers, `isPasswd` (gone in 8), `isPasswdAdmin` and `isPlaintextPassword` (gone in 9) are absent at 9.1.4; `isHashedPassword` (all three) and `isAcceptablePasswordLength` / `isAcceptablePasswordScore` (8.1+) remain → [[breaking-changes-9]].
- Adding a column to an existing table still means `upgrade/upgrade-x.y.z.php` plus a matching `$definition`; `Configuration::updateValue/get` remains the version-stable key/value store; pass an explicit shop only when the module's effective multistore value is `ya`.
