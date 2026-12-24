# Knowledge base index

Map of the shared PrestaShop knowledge base: which file answers what. Open this first, then read only the files whose topic the task touches — the deep dives are long on purpose and are not meant to be loaded together. Every file states per-version availability for PrestaShop 1.7.8, 8.1 and 9.1 (verified against 1.7.8.11, 8.1.6 and 9.1.4 unless a claim is tagged otherwise).

## How to read the files

- Read this index whole when you use it: it is short, and a cut-off read loses the last table (`ecommerce/`). A question that names an API, hook, class or symptom is answered just as well by a keyword search across the knowledge base followed by reading the section it hits; the index is for broad tasks and for searches that find nothing. The deep dives run from a few hundred to about 1,200 lines: find the section you need by its heading or a keyword, then read that section. A deep dive printed whole in one go is usually truncated by the tool, and the part you needed is lost.
- Evidence tags: `[core]` = verified in the core source of the three versions; `[native]` = pattern seen in a native module; `[docs]` = official or vendor documentation only, not confirmed in source; `[core-gh]`, `[source: …]`, `[schema]` = core files read from the release tags because they are not part of a shop's runtime tree (`composer.lock`, `app/`, installer data); `[measured]` = executed on the three pinned images, with the date; `[derived]` = reasoned from source, not executed; `[community]`, `[demo]`, `[heuristic]` = weaker evidence, treat as a lead to confirm. When a tagged claim decides a design, re-check it on the versions the project targets.
- A claim limited to some versions says so. Code that is not labelled is meant to run on all three versions and to parse on the oldest PHP a 1.7.8 shop may run (7.1).
- Shop-dimension material sits in subsections marked "Only for multistore-aware modules"; skip them when the module is not multistore-aware.
- Where an overview file and a deep dive disagree, the deep dive is newer; report the disagreement so the overview gets fixed.

## Start here by task

| Task | Read |
|---|---|
| New module, or first look at an existing one | [[module-lifecycle]], [[composer-structure]], [[tips-tricks]] |
| Make a module run on 1.7.8 + 8.1 + 9.1 | [[cross-version-patterns]], [[breaking-changes-8]], [[breaking-changes-9]], then the deep dive of each area the module touches |
| Choose or debug a hook | [[hooks]] (overview), [[hooks-reference]] (catalogue, parameters, per-version availability) |
| Shop front: pages, assets, AJAX, templates | [[front-office]], [[theme-integration]]; third-party theme: [[theme-warehouse]] |
| Admin: configuration page, forms, lists, tabs | [[back-office]], [[translations]]; Symfony controllers, grids, forms: [[symfony-modern]] |
| Store or query data | [[persistence]] (overview), [[objectmodel-db]], [[configuration-context]] |
| Prices, carts, orders, stock | [[orders-cart-pricing]] |
| Payment module | [[payment-modules]], [[orders-cart-pricing]], [[mail]], [[security]] |
| Shipping / carrier module | [[carrier-modules]], [[orders-cart-pricing]] |
| E-mail | [[mail]] |
| Cron, CLI, imports/exports, queues, calling other systems | [[cron-cli-integrations]], [[webservice-api]] |
| Expose or consume an API, receive webhooks | [[webservice-api]], [[security]] |
| Security review | [[security]], [[adversarial-checks]] |
| Performance work | [[performance]] |
| Something is broken | [[debugging-tooling]] (symptom → cause table), [[tips-tricks]] ("Common advice that is wrong or outdated") |
| Release, zip, marketplace review | [[distribution-quality]], [[validator-rules]] |
| Decide what to build | [[module-archetypes]], [[function-catalog]], [[merchant-expectations]], [[elicitation-lenses]]; Indonesian market: [[indonesia-market]] |
| Test stack images | [[flashlight]] |

## tech/

| File | Answers |
|---|---|
| [[module-lifecycle]] | Main class anatomy; what install, uninstall, enable, disable and reset really do per version; upgrade scripts (naming, when they run, when they silently do not); tabs; install SQL; console commands for modules; uninstall hygiene |
| [[distribution-quality]] | Zip layout, required and forbidden files, `vendor/` and autoload conflicts with core, PHP support per PrestaShop version, php-dev-tools / PHPStan / header-stamp, CI of official modules, marketplace validator expectations and rejection reasons |
| [[composer-structure]] | Overview: folder structure and `composer.json` of a cross-version module |
| [[hooks]] | Overview: hook basics and the hooks most functions use |
| [[hooks-reference]] | `Hook::exec` mechanics, aliases, widgets, dynamic hook families (object, admin controller, grid, form), hook catalogue by area with fired-from file, parameters and 1.7.8 / 8.1 / 9.1 availability, hooks present in only some versions |
| [[front-office]] | `ModuleFrontController`, URLs and routes, asset registration, front AJAX, rendering and Smarty cache, presenters and lazy arrays, customer state, front container access per version |
| [[theme-integration]] | Template overrides by themes, `theme.yml` effects on module hooks, Classic vs Hummingbird markup and JS, Smarty variables and helpers, `prestashop` JS events with payloads, display hooks called by one theme but not the other |
| [[theme-warehouse]] | The commercial Warehouse theme (IQIT-COMMERCE): version map, companion modules, hooks, markup, cart/checkout, floating layers, test checklist. Documentation-derived; confirm on the real theme copy |
| [[back-office]] | `getContent()` configuration pages, `HelperForm` / `HelperList` / `HelperOptions` in depth, `ModuleAdminController` and tabs, admin links and tokens, admin assets, which admin pages are legacy or Symfony per version, permissions |
| [[translations]] | Classic `l()` vs domain `trans()` systems, which works where, templates, JS, e-mails, install-time data, traps |
| [[symfony-modern]] | Symfony / PHP / Twig / Doctrine versions per PrestaShop version, module service and route files per container, admin Symfony controllers per version, grids, forms, CQRS, Doctrine entities, console commands, legacy-vs-Symfony decision table |
| [[services-di]] | Overview: services and dependency injection across versions |
| [[webservice-api]] | Legacy Webservice resources from a module, the 9.x Admin API (API Platform, OAuth2) and how to gate it for older versions, JSON endpoints, HTTP clients per version, webhook receivers |
| [[security]] | Recurring vulnerability classes in modules with vulnerable and safe patterns, core escaping and validation tools per version, tokens, authorisation, uploads, secrets, GDPR hooks, review checklist, grep patterns |
| [[performance]] | Cost of a hook call, constructor rules, caches (request, Smarty, cache layer), SQL patterns, N+1, assets, AJAX bootstrap cost, batch work, third-party HTTP, profiler, review checklist |
| [[payment-modules]] | `PaymentModule` anatomy, `paymentOptions` and `PaymentOption`, why an option does not show, `validateOrder` step by step, order states, asynchronous gateways and webhooks, idempotency, refunds, skeleton and test checklist |
| [[carrier-modules]] | `CarrierModule`, shipping cost methods and when each is called, creating carriers, `id_reference` and `actionCarrierUpdate`, checkout extra content, live rates, tracking, 9.x carrier changes, skeleton and test checklist |
| [[orders-cart-pricing]] | Cart and cart rules, price computation and its caches, specific prices, taxes, rounding, price formatting on all versions, stock, products and combinations, order structure and status changes, lifecycle hooks in firing order, recipes |
| [[objectmodel-db]] | `ObjectModel::$definition` reference, add/update/delete behaviour, validation, `Db` API with return types and failure modes per version, `DbQuery`, collections, table design, schema changes in upgrades, MySQL/MariaDB limits |
| [[persistence]] | Overview: ObjectModel vs Doctrine vs raw SQL |
| [[configuration-context]] | `Configuration` API and its caches, every `Context` property and when it is empty (front, admin, CLI, webhook), `Link`, `Tools` helpers with present / deprecated / removed per version, lookup helpers |
| [[mail]] | `Mail::Send` signature and behaviour per version, template resolution, transport library per version, mail hooks, mail themes, order-state e-mails owned by a module, testing |
| [[cron-cli-integrations]] | Cron entry points and tokens, locking, chunked jobs, console commands, CLI context, long back-office tasks, imports/exports, DB queues, filesystem rules, maintenance mode |
| [[debugging-tooling]] | Debug mode and environments per version, where errors go, profilers, cache-clearing matrix, console commands, symptom → cause → fix table, testing and static analysis setup |
| [[tips-tricks]] | Short verified tips by area, and a list of common advice that is wrong or outdated |
| [[cross-version-patterns]] | Overview: version-safe patterns for one code base |
| [[breaking-changes-8]] | What breaks from 1.7.8 to 8.0 / 8.1 |
| [[breaking-changes-9]] | What breaks from 8.1 to 9.0 and from 9.0 to 9.1 |
| [[validator-rules]] | Marketplace Validator rules that modules trip over |
| [[flashlight]] | The test images used for multi-version checks |

## ecommerce/

| File | Answers |
|---|---|
| [[function-catalog]] | Overview: e-commerce functions a module can offer |
| [[module-archetypes]] | Per kind of module (payment, shipping, checkout, marketing, social proof, communication, catalogue, SEO, tracking, legal, back-office productivity, B2B, …): job to be done, must-haves vs differentiators, PrestaShop touchpoints, production failure modes, how to validate, native reference module |
| [[merchant-expectations]] | Quality bar that makes a module feel professional: installation, configuration UX, front and back office behaviour, data lifecycle, internationalisation, compliance by region, supportability; checklists and elicitation questions |
| [[indonesia-market]] | Payments, rupiah handling, addresses down to district level, couriers, chat-first selling, tax, regulation, seasonality for Indonesian merchants; dated and sourced — re-check rates and rules before relying on them |
| [[adversarial-checks]] | What a reviewer should try to break in a module |
| [[elicitation-lenses]] | Lenses for digging out what a function really needs |
