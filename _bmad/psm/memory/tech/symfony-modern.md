# Symfony ("modern") architecture in a module that runs on 1.7.8, 8.1 and 9.1

Answers: which Symfony pieces (containers, routes, admin controllers, Grid, forms, CQRS, Doctrine, Twig,
console, kernel events) a single module code base can use on all three versions, what differs per version,
and when the legacy stack is the safer choice. Builds on [[services-di]] (service-container library, basic
rules) and [[cross-version-patterns]]; legacy admin pages are in [[back-office]], hooks in
[[hooks-reference]], Db/ObjectModel in [[objectmodel-db]] and [[persistence]], REST surfaces in
[[webservice-api]], CLI/cron in [[cron-cli-integrations]].

Evidence tags: `[core]` = read in the three source trees, `[lock]` = `composer.lock` of the release tag,
`[docs]` = documentation only, `[native]` = native module, `[derived]` = follows from upstream Symfony /
Doctrine source, not executed.

## Stack per version

| Component `[lock]` | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| PHP constraint of the core | `^7.1.3` | `>=7.2.5` | `>=8.1` |
| Symfony | 3.4.49 (`symfony/symfony`) | 4.4.50 (`symfony/symfony`) | 6.4.x (split packages) |
| Twig | 1.43.1 | 3.4.3 | 3.27.1 |
| doctrine/orm | 2.7.5 | 2.12.1 | 2.20.0 |
| doctrine/dbal | 2.9.3 | 2.13.8 | 3.9.3 |
| doctrine/annotations | 1.13.3 | 1.14.1 | 1.14.4 (still shipped) |
| Command bus backend | league/tactician-bundle 1.2.0 | tactician-bundle 1.4.0 | symfony/messenger 6.4 (no Tactician) |
| sensio/framework-extra-bundle | 5.4.1 | 5.6.1 | absent |
| Mail transport | swiftmailer 6.3.0 | swiftmailer 6.3.0 | symfony/mailer |
| api-platform/core | absent | 2.7.11 (experimental) | 3.4.17 |
| Smarty | 3.1.48 | 4.3.4 | 4.5.5 |

Consequence: anything a module writes in YAML, Twig or PHP for the Symfony layer must be valid for
Symfony 3.4 *and* 6.4, Twig 1 *and* 3, DBAL 2.9 *and* 3.9. The intersection is small but usable; the rest
of this file is that intersection.

## Decision table: legacy or Symfony, per kind of feature

| Feature in a 1.7.8–9.1 module | Use | Why |
|---|---|---|
| Settings page with a few fields | Legacy `getContent()` + `HelperForm` | Identical on all three; no container, route or cache dependency. |
| Admin CRUD on the module's own table | Legacy `ModuleAdminController`, or Symfony controller extending `FrameworkBundleAdminController` (strategy A below) | Legacy = no deprecation anywhere. Symfony = Grid/Form components, but the base class is deprecated in 9 and announced for removal in 10. |
| Add a column / filter / action to a core Symfony grid | Grid modifier hooks | Only way; hook names identical on all three (the set of migrated pages differs, see [[back-office]]). |
| Add a field to a core Symfony form and save it | `action<Form>FormBuilderModifier` + `actionAfterCreate/Update<Form>FormHandler` hooks | Same names on all three. |
| Front office page, AJAX or JSON endpoint | Legacy `ModuleFrontController` | No Symfony front routing on any of the three (9's front kernel is experimental and its routing file is empty). |
| Business logic reused by hooks, admin, front, CLI | Plain PHP classes that can be built with `new` **and** are declared as services | The Symfony container is not available in every context (front, install, webservice). |
| Storage | `Db` / `ObjectModel` by default; Doctrine only for admin-only features | Doctrine entity manager exists in admin and in the light front container, but the mapping rules and DBAL API differ per version. |
| CLI task | Symfony console command tagged `console.command` | Works on all three when written as shown below; a front controller + token is the fallback for hosts without shell. |
| React to something the core does | Hooks | Kernel event subscribers only run inside the Symfony kernel (admin pages), never on the legacy front office. |
| Call core business operations | Legacy classes; CQRS bus only for commands that exist with the same signature on all three | Command sets differ per version (examples below). |
| REST resources | Legacy Webservice for all three; Admin API only as a 9-only extra | See [[webservice-api]]. |
| Change a core admin Twig template | `views/PrestaShop/...` override in the module | Mechanism identical on all three; the core template paths are not. |

## How module services reach a container

There are two kinds of container [core: `src/PrestaShopBundle/PrestaShopBundle.php`,
`src/PrestaShopBundle/DependencyInjection/Compiler/LoadServicesFromModulesPass.php`,
`src/Adapter/ContainerBuilder.php`, `app/AppKernel.php`]:

- the **Symfony kernel container** (back office Symfony pages, legacy back office pages, `bin/console`);
- a **light legacy container** built by `PrestaShop\PrestaShop\Adapter\ContainerBuilder` for the front
  office (`FrontController::buildContainer()`) and for the legacy webservice (`webservice/dispatcher.php`).
  `ContainerBuilder::getContainer('admin', ...)` throws on all three — there is no "admin legacy
  container"; `config/admin/services.yml` goes into the Symfony kernel container.

| Module file | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `config/services.yml` | kernel container (admin, console) | kernel container (admin, console) | all three kernels (admin, admin-api, front) |
| `config/admin/services.yml` | kernel container | kernel container | admin and admin-api kernels (and, for active modules, the experimental front kernel) |
| `config/front/services.yml` | light front container only | light front container only | light front container; also the experimental front kernel |
| `config/webservice/services.yml` | light webservice container | light webservice container | light webservice container |
| Loaded for | active modules | active modules | **installed** modules (disabled ones too); `app/AppKernel.php` additionally loads the first two files for active modules |
| Loader for `imports:` | YAML only | YAML, PHP, XML | YAML, PHP, XML |

Facts that follow from that table:

- `config/services.yml` is **not** loaded in the front office on any version. A service needed in front
  hooks must be declared (or imported) in `config/front/services.yml`. `[native: productcomments]` keeps
  shared definitions in `config/common.yml` and imports it from both `config/admin/services.yml` and
  `config/front/services.yml` (`imports: - { resource: ../common.yml }`).
- The light front container contains only a handful of core services [core:
  `config/services/common.yml`, `config/services/front/services_*.yml`]: `configuration`, `context`, `db`,
  `hashing`, `prestashop.adapter.legacy.configuration`, `prestashop.adapter.legacy.context`,
  `prestashop.adapter.tools`, `prestashop.adapter.validate`, `prestashop.adapter.environment`,
  `prestashop.adapter.data_provider.country`, `prestashop.adapter.data_provider.currency`, locale/CLDR
  services, `doctrine.orm.entity_manager`, `doctrine.dbal.default_connection`, `annotation_reader`. It has
  **no** `translator`, `router`, `twig`, `logger`, command/query bus or `prestashop.core.hook.dispatcher`.
  A front service definition that references one of those fails the whole front container build.
- On 9 the front office still uses the light container unless the environment variable
  `PS_FF_FRONT_CONTAINER_V2` switches to the experimental `FrontKernel` [core:
  `classes/controller/FrontController.php`]. Do not design for it.
- On 9 the files of a module that is installed but **disabled** are still loaded (services, routes,
  Doctrine mapping). A broken service file therefore breaks the shop even after the merchant disables
  the module; only uninstalling (or fixing the file and clearing the cache) helps.

### How to write a service file that parses on Symfony 3.4, 4.4 and 6.4

```yaml
# config/admin/services.yml — safe on 1.7.8, 8.1, 9.1
services:
  _defaults:
    public: true

  acme.mymodule.repository.item:
    class: Acme\MyModule\Repository\ItemRepository
    arguments:
      - '@doctrine.dbal.default_connection'
      - '%database_prefix%'
```

Rules, each traced to a version difference:

| Rule | Reason |
|---|---|
| Set `_defaults: public: true` (or `public: true` per service) for everything fetched with `get()` | `_defaults` are per file. Core's `app/config/services.yml` sets `public: true` only for itself. Without it a module service is private on Symfony 4.4/6.4 (not gettable) while 3.4 still returns it with a deprecation — the classic "works on 1.7.8, fails on 8". |
| Declare services one by one; avoid `resource:` globs | Symfony 3.4 accepts `exclude` only as a single glob string; the list form shown in current docs fails on 1.7.8 `[derived]`. A glob also registers every `index.php` stub and every version-specific class file. |
| Positional `arguments:` in `config/front/services.yml` | `[docs]` named arguments (`$name:`) in front definitions fail with `Invalid service "...": class "..." does not exist`. Named arguments are fine in admin files (`[native: ps_linklist]` uses them on 1.7.8). |
| No `autowire` / `autoconfigure` reliance in shared files | Core sets both `false` in `app/config/services.yml` on all three. On 1.7.8 module files are loaded by a compiler pass at priority 1, after Symfony resolved `_instanceof`/autoconfigure (priority 100) `[derived]`; on 8.1/9 the pass runs at priority 200, so autoconfigure works there. Write tags explicitly. |
| Decorate with `decorates: core.id` and reference `'@<your id>.inner'` | `'@.inner'` exists only from Symfony 5.1. |
| Iterate tagged services with `!tagged name` | `!tagged_iterator` / `!tagged_locator` need 4.4+. |
| Constants as `!php/const Fully\Qualified::NAME` | Same syntax on all three. |
| Factories as `factory: ['@service', 'method']` | Works on all three (1.7.8 core also uses the old `'service:method'` string, removed later). |

Extra file names read only by newer cores: `[docs]` describes `services.php`,
`services-{major}.yml` and `services-{major}.{minor}.yml` for 9.2+; none of them is read by 9.1.4, 8.1.6 or
1.7.8.11 [core: the pass loads the literal `services.yml`].

### How to get a service

| From | Call | Notes |
|---|---|---|
| Module class (hook, `getContent`) | `$this->get('id')` | [core: `classes/module/Module.php`] exists on all three. 1.7.8/8.1: untyped, returns `false` when no container is reachable. 9.1: `get(string $serviceName): ?object`, returns `null`. Throws `ServiceNotFoundException` when the container exists but the id does not. |
| Module class, container itself | `$this->getContainer()` | Resolution order: context container, controller container, `SymfonyContainer::getInstance()`; throws `ContainerNotFoundException` otherwise. |
| Is this a Symfony admin page? | `$this->isSymfonyContext()` | All three. |
| Symfony controller (≤ 9.1) | `$this->get('id')` | See controller matrix; public services only. |
| Anywhere in back office | `PrestaShop\PrestaShop\Adapter\SymfonyContainer::getInstance()` | Returns `null` on the front office and in early bootstrap. |

Which container `Module::get()` talks to depends on where the hook runs: admin page → kernel container
(module `config/services.yml` + `config/admin/services.yml`); front page → light container
(`config/front/services.yml` only). The same hook method can therefore find a service in the back office
and miss it on the front office. Guard and fall back:

```php
// PHP 7.1-safe. Works in admin, front, install and CLI.
private function itemRepository()
{
    try {
        $service = $this->get('acme.mymodule.repository.item');
        if (is_object($service)) {
            return $service;
        }
    } catch (\Exception $e) {
        // no container, or service not compiled yet (install/upgrade request)
    }

    return new \Acme\MyModule\Repository\ItemRepository(\Db::getInstance(), _DB_PREFIX_);
}
```

A service class that takes only scalars and legacy singletons is constructible by hand; design module
services that way when the same logic is needed during `install()` or on the front office.

### Stable core service ids and parameters

Present under the same id on all three [core: grep of `src/PrestaShopBundle/Resources/config/services` and
`app/config`]:

`prestashop.core.command_bus`, `prestashop.core.query_bus`, `prestashop.core.hook.dispatcher`,
`prestashop.adapter.legacy.context`, `prestashop.adapter.legacy.configuration`,
`prestashop.adapter.shop.context`, `prestashop.adapter.legacy.logger`, `prestashop.router`,
`prestashop.module.manager`, `prestashop.core.admin.lang.repository`,
`prestashop.core.localization.locale.context_locale`, `doctrine.dbal.default_connection`,
`doctrine.orm.default_entity_manager`, `prestashop.core.cache.clearer.cache_clearer_chain`,
`prestashop.adapter.cache.clearer.symfony_cache_clearer`, and the Grid/Form ids listed in their sections.
Parameter `%database_prefix%` on all three. `prestashop.adapter.cache_clearer` exists only on 1.7.8.

9-only parameters set by `app/AppKernel.php`: `prestashop.module_dir`, `prestashop.active_modules`,
`prestashop.installed_modules`, `prestashop.admin_dir`, `prestashop.admin_folder_name`, `kernel.app_id`
(`kernel.active_modules` survives but is deprecated there).

`translator`, `session`, `security.csrf.token_manager` and `session.flash_bag` are no longer public in 9
`[docs]`; 9 exposes the public alias `PrestaShopBundle\Translation\TranslatorInterface` [core:
`src/PrestaShopBundle/Resources/config/services/bundle/alias.yml`]. In module code use the module's own
`$this->trans()` / controller `trans()` instead of fetching the translator.

### How to override or decorate a core service

Prefer decoration (see [[services-di]]). Version-safe shape:

```yaml
services:
  acme.mymodule.decorated_thing:
    class: Acme\MyModule\Decorator\Thing
    decorates: 'prestashop.core.some.service'
    public: true
    arguments: ['@acme.mymodule.decorated_thing.inner']
```

Re-declaring the same id replaces the definition outright; it works because module files are merged after
the core files, but the constructor arguments of core services change between versions, so a replacement
written against one version usually breaks the others. A decorator must implement the same interface and
must not declare parameter or return types stricter than the oldest interface (many core interfaces are
untyped on 1.7.8 and typed on 9 — omit parameter types, and add return types only when all three declare
the same one).

## How to declare admin routes

`config/routes.yml` in the module is loaded by `PrestaShopBundle\Routing\YamlModuleLoader` (route type
`module`) on all three; every path is prefixed with `/modules` unless the route sets
`_disable_module_prefix: true` [core: `src/PrestaShopBundle/Routing/YamlModuleLoader.php`]. Loaded for
active modules on 1.7.8/8.1 and for installed modules on 9.1. Only the admin kernel imports module routes;
9's admin-api and front kernels do not.

```yaml
# config/routes.yml — safe on 1.7.8, 8.1, 9.1
acme_mymodule_item_index:
  path: /mymodule/items
  methods: [GET]
  defaults:
    _controller: 'Acme\MyModule\Controller\Admin\ItemController::indexAction'
    _legacy_controller: AdminAcmeMymoduleItem
    _legacy_link: AdminAcmeMymoduleItem
```

| Key | Meaning | Availability |
|---|---|---|
| `_controller` | Use `FQCN::method`. 1.7.8 core still writes `Bundle:Dir/Name:action`, which later Symfony removed; `service.id:method` (single colon) is also gone in 6. `FQCN::method` works on all three. | all |
| `_legacy_controller` | Name used for the permission check (`is_granted('read', request.get('_legacy_controller'))` → role `ROLE_MOD_TAB_<NAME>_<ACTION>`) and for help links. Must equal the `class_name` of a Tab the module installs, otherwise no profile except SuperAdmin has the right. | all |
| `_legacy_link` | Makes `Link::getAdminLink('<value>')` return this Symfony URL; `Controller:action` form maps a legacy action (`AdminX:submitFilterx`). | all |
| `_legacy_parameters` | Map legacy query parameter names to route parameters. | all |
| `_disable_module_prefix` | Drop the `/modules` prefix; required when a module re-declares a core route name to take the route over `[docs]`. | all |
| `_legacy_feature_flag` | Route active only when a feature flag is on. | 8.1, 9.1 |
| `_anonymous_controller` | Route reachable without an employee session. | 9.1 |

Tab registration: `ModuleTabRegister` reads `route_name` from the module's `$tabs` entries on all three; a
tab with a `route_name` does not need a legacy controller file, but still needs `class_name` (it is the
`_legacy_controller` key for permissions) [core: `src/Adapter/Module/Tab/ModuleTabRegister.php`].

Generating the URL from legacy code (module class, hook): 
`$this->context->link->getAdminLink('AdminAcmeMymoduleItem', true, ['route' => 'acme_mymodule_item_index'])`
— the third argument with a `route` key generates the Symfony route on all three [core: `classes/Link.php`].

Route definition as attributes/annotations inside the controller is not a cross-version option: the module
route loader reads only `config/routes.yml`, annotation routes need sensio/framework-extra-bundle (absent
in 9) and attribute routes need PHP 8 + Symfony ≥ 5.2. Keep YAML.

## How to write an admin Symfony controller for three versions

### Base class matrix

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `PrestaShopBundle\Controller\Admin\FrameworkBundleAdminController` | extends Symfony `Controller`; has a constructor | extends `AbstractController`; constructor present (deprecated) | **still present**, `@deprecated since 9.0`, extends `AbstractController`, **no constructor** |
| `$this->get('id')` in such a controller | full container | full container (Symfony 4.4 injects it into non-service controllers) | kept as a deprecated shim: controller locator, then global container — public services only |
| `PrestaShopBundle\Controller\Admin\PrestaShopAdminController` | absent | absent | present; must be registered as a service by the module |
| How the controller becomes callable | plain class instantiated by the resolver | same | `ModuleControllerRegisterPass` scans every `.php` of installed modules for the literal text `class X extends FrameworkBundleAdminController` in a namespaced file and registers it as an autowired controller service |
| `trans()` signature | `trans($key, $domain, array $parameters = [])` | same | same on `FrameworkBundleAdminController`; **`trans(string $id, array $parameters = [], ?string $domain = null, ?string $locale = null)` on `PrestaShopAdminController`** |
| Security declaration | `@AdminSecurity`, `@DemoRestricted`, `@ModuleActivated` annotations | same | `#[AdminSecurity]`, `#[DemoRestricted]` attributes; `Annotation\AdminSecurity` kept (deprecated, method level only); `Annotation\DemoRestricted` and `ModuleActivated` **do not exist** |

[core: `src/PrestaShopBundle/Controller/Admin/FrameworkBundleAdminController.php`,
`src/PrestaShopBundle/Controller/Admin/PrestaShopAdminController.php`,
`src/PrestaShopBundle/DependencyInjection/Compiler/ModuleControllerRegisterPass.php`,
`src/PrestaShopBundle/Security/`, `src/PrestaShopBundle/EventListener/Admin/AdminSecurityListener.php`]

Helper methods of `FrameworkBundleAdminController` present on all three: `trans`, `presentGrid`,
`getCommandBus`, `getQueryBus`, `dispatchHook`, `renderHook`, `generateSidebarLink`, `getContext`,
`getContextLocale`, `getContextLangId`, `getContextShopId`, `getAdminLink`, `isDemoModeEnabled`,
`authorizationLevel`, `actionIsAllowed`, `flashErrors`, `addFlashFormErrors`, `redirectToDefaultPage`,
`returnErrorJsonResponse`, `getErrorMessageForException`. `getConfiguration()` and
`getContextCurrencyIso()` are 8.1+. From Symfony on all three: `render`, `renderView`, `redirectToRoute`,
`redirect`, `generateUrl`, `addFlash`, `createForm`, `json`.

### Strategy A — one controller class on all three (deprecated on 9, gone in 10)

```php
<?php
// PHP 7.1-safe; runs on 1.7.8, 8.1, 9.1
namespace Acme\MyModule\Controller\Admin;

use PrestaShopBundle\Controller\Admin\FrameworkBundleAdminController;
use PrestaShopBundle\Security\Annotation\AdminSecurity;
use Symfony\Component\HttpFoundation\Request;

class ItemController extends FrameworkBundleAdminController
{
    /**
     * @AdminSecurity("is_granted('read', request.get('_legacy_controller'))", message="Access denied.")
     */
    public function indexAction(Request $request)
    {
        $repository = $this->get('acme.mymodule.repository.item');

        return $this->render('@Modules/mymodule/views/templates/admin/items.html.twig', [
            'items' => $repository->findAll(),
            'layoutTitle' => $this->trans('Items', 'Modules.Mymodule.Admin'),
            'enableSidebar' => true,
            'help_link' => $this->generateSidebarLink($request->attributes->get('_legacy_controller')),
        ]);
    }
}
```

Conditions that make this class valid everywhere:

1. Never call `parent::__construct()` — the parent constructor does not exist in 9 (fatal "Cannot call
   constructor"). If the controller needs dependencies, fetch them with `$this->get()`.
2. Keep the literal `extends FrameworkBundleAdminController` (imported short name) and a `namespace`
   line; 9 finds the controller with a regular expression on the file text, an aliased import
   (`use ... as BaseController`) is not detected.
3. `$this->get()` only for services declared `public: true`.
4. `@AdminSecurity` on **methods**, never only on the class: 9 reads the annotation at method level only,
   a class-level annotation silently stops protecting the actions there.
5. No `@DemoRestricted`, `@ModuleActivated`, `@Template` or other annotations whose class is missing in
   9: doctrine/annotations raises "was never imported" for an unresolvable annotation name when the
   docblock is parsed `[derived: doctrine/annotations 1.14 DocParser]`. Replace them with code:
   `if ($this->isDemoModeEnabled()) { ...flash + redirect... }`.
6. `$this->trans($key, $domain, $parameters)` — this order.
7. Routes in YAML with `FQCN::method`.
8. Action signatures without PHP 8-only syntax if the same file must lint on PHP 7.1.

This is what the core still supports in 9.1.4; `[docs]` states the base class "will be removed in
PrestaShop 10.0". Record that debt in the module notes.

### Strategy B — separate controller per platform generation

`[native: ps_linklist]` does not share a controller: it ships major 5 for 1.7.8
(`FrameworkBundleAdminController`, `$this->get()`, annotations incl. `@ModuleActivated`), major 6 for 8.1
and major 7 for 9 (`PrestaShopAdminController`, method injection, `#[AdminSecurity(..., redirectRoute:
'admin_homepage')]`, controller declared in `config/admin/services.yml` under `_defaults: public: false,
autowire: true, autoconfigure: true`). Separate release lines are the clean form of this strategy.

Inside one zip it is only workable if the 9-only class never gets parsed or reflected on older versions:
PHP 8 syntax must stay out of every file the 7.x linter, the 9 controller scan (it only matches
`FrameworkBundleAdminController`) and any `resource:` glob can touch, and the 9-only service definition
must not be present in a file 1.7.8/8.1 load. A YAML `imports:` entry pointing at a `.php` service file with
`ignore_errors: true` is skipped by 1.7.8 (YAML-only loader) and executed by 8.1/9, where it can test
`class_exists(PrestaShopAdminController::class)` before registering `[derived: Symfony FileLoader source,
not run]`. Treat it as an experiment, not a default.

### Strategy C — legacy `ModuleAdminController`

The common denominator with no deprecation on any version; see [[back-office]]. Choose it when the page is
a plain list/form and the module must survive PrestaShop 10 without a controller rewrite. On 9 the legacy
page is rendered through the Symfony layout and `run()`, `initHeader()`, `initContent()`, `initFooter()`,
`display()` are no longer called in the classic order `[docs]` — do not put logic in those overrides.

### Security, demo mode, CSRF

- Expression `is_granted('<action>', request.get('_legacy_controller'))` with actions `create`, `read`,
  `update`, `delete` is understood by `PageVoter` on all three [core:
  `src/PrestaShopBundle/Security/Voter/PageVoter.php`].
- Annotation parameters valid on all three: the expression, `message`, `redirectRoute`, `domain`, `url`,
  `redirectQueryParamsToKeep`. 9's attribute adds `statusCode`, `exceptionCode`, `jsonResponse`.
- PHP 7 treats a single-line `#[...]` as a comment, so a 9 attribute may sit above the docblock annotation
  in a shared file; it only matters on 9 and is ignored elsewhere (language fact; the attribute class is
  never loaded unless reflected).
- Admin Symfony URLs carry `_token`; generate links with `generateUrl()` / `path()` / `getAdminLink()`,
  never by string concatenation. Details in [[security]].

### Rendering: template path and layout variables

- Template reference: `@Modules/<module>/views/templates/admin/<file>.html.twig` — the `@Modules`
  namespace points at the `modules/` directory on all three [core: `app/config/config.yml`].
- Extend `@PrestaShop/Admin/layout.html.twig` and fill `{% block content %}`; identical in the 1.7.8 and 9
  versions of `[native: ps_linklist]`.
- Variables read by the layout on all three [core:
  `src/PrestaShopBundle/Resources/views/Admin/layout.html.twig`]: `layoutTitle`,
  `layoutHeaderToolbarBtn`, `enableSidebar`, `help_link`, `showContentHeader`, `meta_title`.
  `layoutDisplayType` / `headerTabContent` are consumed only by the legacy-rendered layout of 1.7.8/8.1;
  `layoutSubTitle`, `breadcrumbLinks`, `lightDisplay` only by 9's pure-Twig layout.
- Toolbar button shape (same on all three):
  `['add' => ['href' => $url, 'desc' => $label, 'icon' => 'add_circle_outline']]`.
- Blocks available on all three: `content`, `stylesheets`, `extra_stylesheets`, `javascripts`,
  `extra_javascripts`. 9 adds `content_header`, `content_footer`, `sidebar_right`, `pageTitle`,
  `session_alert` and others.
- Flash messages: `$this->addFlash('success'|'error'|'warning', $text)` render on all three; `info` renders
  on 8.1+ only. 9 prints flashes through the `raw_purified` filter (HTML is sanitised), 1.7.8/8.1 print
  them `raw` — never put unescaped user input into a flash message.
- `trans()` output is no longer escaped by the core in 9 `[docs]`; escape in the template.

## How to build a Grid (admin list) that works on all three

Pieces and the ids to wire them with (all present on all three) [core: `src/Core/Grid`,
`src/PrestaShopBundle/Resources/config/services/core/grid/*.yml`]:

| Piece | Extend / use | Notes |
|---|---|---|
| Definition factory | `PrestaShop\PrestaShop\Core\Grid\Definition\Factory\AbstractGridDefinitionFactory`; `parent: 'prestashop.core.grid.definition.factory.abstract_grid_definition'` | Implement `getId()`, `getName()`, `getColumns()`; optional `getGridActions()`, `getBulkActions()`, `getFilters()`, `getViewOptions()`. Constructor takes the hook dispatcher: optional on 1.7.8/8.1, **required** on 9 — always go through the parent service or pass it. |
| Query builder | `PrestaShop\PrestaShop\Core\Grid\Query\AbstractDoctrineQueryBuilder`; `parent: 'prestashop.core.grid.abstract_query_builder'` | Implement `getSearchQueryBuilder(SearchCriteriaInterface $c)` and `getCountQueryBuilder(SearchCriteriaInterface $c)`; `$this->connection`, `$this->dbPrefix`. |
| Data factory | class `'%prestashop.core.grid.data.factory.doctrine_grid_data_factory%'` | Arguments: query builder, `@prestashop.core.hook.dispatcher`, `@prestashop.core.grid.query.doctrine_query_parser`, grid id string. |
| Grid factory | `PrestaShop\PrestaShop\Core\Grid\GridFactory` | Arguments: definition factory, data factory, `@prestashop.core.grid.filter.form_factory`, `@prestashop.core.hook.dispatcher` (4th optional ≤ 8.1, required on 9). |
| Filters | subclass of `PrestaShop\PrestaShop\Core\Search\Filters` with `protected $filterId` and `public static function getDefaults()` | Type-hint it as an action argument: `FiltersBuilderResolver` injects it on all three. |
| Presenting | `$this->presentGrid($grid)` in the controller, then `{{ include('@PrestaShop/Admin/Common/Grid/grid_panel.html.twig', {'grid': grid}) }}` | Template path identical on all three. |

Column classes safe on all three (namespace `PrestaShop\PrestaShop\Core\Grid\Column\Type`):
`DataColumn`, `Common\ActionColumn`, `Common\BulkActionColumn`, `Common\BadgeColumn`,
`Common\ChoiceColumn`, `Common\DateTimeColumn`, `Common\IdentifierColumn`, `Common\ImageColumn`,
`Common\LinkColumn`, `Common\PositionColumn`, `Common\StatusColumn`, `Common\ToggleColumn`,
`Common\DraggableColumn`, `BooleanColumn`, `ColorColumn`. 8.1+ adds `Common\DataColumn`,
`Common\HtmlColumn`, `Common\EmptyColumn`, `Common\BooleanColumn`, `Common\ColorColumn` and marks the
root `DataColumn` deprecated — but the root class still exists in 9.1.4 and is the only `DataColumn` path
valid on 1.7.8. Actions on all three (namespace `PrestaShop\PrestaShop\Core\Grid\Action`):
`Row\Type\LinkRowAction`, `Row\Type\SubmitRowAction`, `Bulk\Type\SubmitBulkAction`,
`Bulk\Type\ButtonBulkAction`, `Bulk\Type\ModalFormSubmitBulkAction`, `Type\LinkGridAction`,
`Type\SimpleGridAction`, `Type\SubmitGridAction`; `Bulk\Type\AjaxBulkAction` is 8.1+. Options seen in
`[native: ps_linklist]` on 1.7.8 and 9: `LinkRowAction` → `route`, `route_param_name`,
`route_param_field`; `SubmitRowAction` → the same plus `method`, `confirm_message`; `PositionColumn` →
`id_field`, `position_field`, `update_route`, `update_method`, `record_route_params`.

DBAL result fetching inside a custom data factory or repository is the main portability problem:

| Call | 1.7.8 (DBAL 2.9) | 8.1 (DBAL 2.13) | 9.1 (DBAL 3.9) |
|---|---|---|---|
| `$qb->execute()->fetchAll()` / `fetchColumn()` | yes | yes (deprecated) | **no** (`fetchAll`/`fetchColumn` removed from the result) |
| `$qb->execute()->fetchAllAssociative()` / `fetchOne()` | **no** | yes | yes (`execute()` deprecated) |
| `$qb->executeQuery()->fetchAllAssociative()` | **no** | yes | yes |

```php
// PHP 7.1-safe, all three versions
$statement = $queryBuilder->execute();
$rows = method_exists($statement, 'fetchAllAssociative')
    ? $statement->fetchAllAssociative()
    : $statement->fetchAll();
```

Using the core `doctrine_grid_data_factory` avoids the problem for the grid itself, because each core
version fetches with its own API.

### How to extend a core grid from a module

Hook names (grid id camelised with `Container::camelize`, e.g. `customer` → `Customer`) on all three
[core: `src/Core/Grid`]:

| Hook | Parameters | Use |
|---|---|---|
| `action<GridId>GridDefinitionModifier` | `definition` | add/remove columns, filters, actions |
| `action<GridId>GridQueryBuilderModifier` | `search_query_builder`, `count_query_builder`, `search_criteria` | join/select extra data, apply the extra filter |
| `action<GridId>GridDataModifier` | `data` (by reference) | post-process rows |
| `action<GridId>GridFilterFormModifier` | `filter_form_builder` | change the filter form |
| `action<GridId>GridPresenterModifier` | `presented_grid` (by reference) | last-minute presentation changes |

Add the column with `$definition->getColumns()->addAfter('existing_id', $column)` (also `addBefore`,
`add`, `remove`, `move`) and the matching `Filter` with `$definition->getFilters()->add(...)` — same
collection methods on all three; then make the query builder hook select the field
under the same alias as the column's `field` option. A column whose field is missing from the query
result renders empty without error.

## How to build forms

### Form types shipped in `src/PrestaShopBundle/Form/Admin/Type`

| Availability | Types |
|---|---|
| all three | `SwitchType`, `TranslatableType`, `TranslateType`, `TranslatableChoiceType`, `TranslatorAwareType`, `CommonAbstractType`, `FormattedTextareaType`, `TextWithLengthCounterType`, `TextWithRecommendedLengthType`, `GeneratableTextType`, `ResizableTextType`, `ColorPickerType`, `DatePickerType`, `DateRangeType`, `MoneyWithSuffixType`, `CustomMoneyType`, `IntegerMinMaxFilterType`, `NumberMinMaxFilterType`, `YesAndNoChoiceType`, `CountryChoiceType`, `CategoryChoiceTreeType`, `ChoiceCategoriesTreeType`, `ShopChoiceTreeType`, `ShopRestrictionCheckboxType`, `MultistoreConfigurationType`, `RadioWithChoiceChildrenType`, `SearchAndResetType`, `SubmittableInputType`, `IconButtonType`, `CustomContentType`, `EmailType`, `IpAddressType`, `ChangePasswordType`, `LogSeverityChoiceType`, `TypeaheadCustomerCollectionType`, `UnavailableType` |
| 1.7.8 only | `AddonsConnectType`, `ReductionType`, `TextWithUnitType` |
| 1.7.8 and 8.1 only | `TextEmptyType`, `TextareaEmptyType`, `TranslateTextType`, `TypeaheadProductCollectionType`, `TypeaheadProductPackCollectionType` |
| 8.1 and 9.1 | `AccordionType`, `AmountCurrencyType`, `ApeType`, `ButtonCollectionType`, `ConfigurableCountryChoiceType`, `DeltaQuantityType`, `DisablingSwitchType`, `EntityItemType`, `EntitySearchInputType`, `ImagePreviewType`, `LinkPreviewType`, `NavigationTabType`, `PriceReductionType`, `ReorderPositionsButtonType`, `ShopSelectorType`, `SubmittableDeltaQuantityType`, `TextPreviewType`, `ZoneChoiceType` |
| 9.1 only | `CardType`, `CarrierChoiceType`, `CurrencyChoiceType`, `CustomerSearchType`, `EnrichedChoiceType`, `FeatureChoiceType`, `GeoCoordinatesType`, `ImageWithPreviewType`, `LocaleChoiceType`, `MultipleZoneChoiceType`, `ProductSearchType`, `TaxGroupChoiceType`, `ToggleChildrenChoiceType`, and others |

A cross-version form uses only the first row plus plain Symfony types (`TextType`, `ChoiceType`,
`NumberType`, `HiddenType`, ...). Reference types by `::class`, never by a service id or a string alias:
9 moved form type service ids to FQCN `[docs]`. Form theme
`@PrestaShop/Admin/TwigTemplateForm/prestashop_ui_kit.html.twig` exists on all three.

### Module's own entity form (identifiable object pattern)

Services identical on all three: `prestashop.core.form.builder.form_builder_factory` (method `create(
$formTypeClass, $dataProvider)`) and
`prestashop.core.form.identifiable_object.handler.form_handler_factory` (method `create($dataHandler)`).
The module supplies:

- a form type class (`AbstractType`);
- a data provider implementing
  `PrestaShop\PrestaShop\Core\Form\IdentifiableObject\DataProvider\FormDataProviderInterface`:
  `getData($id)`, `getDefaultData()`;
- a data handler implementing `...\IdentifiableObject\DataHandler\FormDataHandlerInterface`:
  `create(array $data)` (returns the new id), `update($id, array $data)`.

Controller flow: `$form = $builder->getForm()` / `getFormFor($id)`, `$form->handleRequest($request)`,
`$result = $handler->handle($form)` / `handleFor($id, $form)`, then `$result->isSubmitted()`,
`$result->isValid()`, `$result->getIdentifiableObjectId()`. These interfaces are untyped on 1.7.8; keep
the implementing methods free of parameter types and they satisfy all three.

For a settings form (no id) the pair is `PrestaShop\PrestaShop\Core\Form\FormDataProviderInterface`
(`getData()`, `setData(array $data)` returning an array of errors) with `Core\Form\FormHandler`; it
dispatches `action<HookName>Form` (`form_builder`) and `action<HookName>Save` (`errors`, `form_data`) on
all three.

### How to add a field to a core form and persist it

| Hook | Parameters | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `action<FormName>FormBuilderModifier` | `form_builder`, `data` (ref), `options` (ref), `id` | yes | yes | yes |
| `actionBeforeUpdate<FormName>FormHandler` / `actionAfterUpdate<FormName>FormHandler` | `form_data` (ref), `id` | yes | yes | yes |
| `actionBeforeCreate<FormName>FormHandler` | `form_data` (ref) | yes | yes | yes |
| `actionAfterCreate<FormName>FormHandler` | `id`, `form_data` | yes | yes | yes |
| `action<FormName>FormDataProviderData` / `...DefaultData` | `data`, `id`, `options` | no | yes | yes |

Version-safe recipe: in the builder-modifier hook add the field **and** set its value
(`$params['data']['my_field'] = $stored; $params['form_builder']->setData($params['data']);`), because the
data-provider hooks do not exist on 1.7.8. Persist in the two `After...FormHandler` hooks, reading
`$params['form_data']['my_field']` and `$params['id']`. Position the field with
`PrestaShopBundle\Form\FormBuilderModifier::addAfter($builder, 'target_field', 'my_field', Type::class,
$options)` / `addBefore(...)` — service `form.form_builder_modifier` on all three (a deprecated alias in
9). `<FormName>` is the camelised block prefix of the form type, and the form layout of large pages
(product, order) differs per version: verify the target field name in each core tree before relying on
it.

## How to use CQRS

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `prestashop.core.command_bus` / `prestashop.core.query_bus` | Tactician adapter | Tactician (alias of `Core\CommandBus\CommandBusInterface`) | `PrestaShopBundle\CommandBus\MessengerCommandBus` |
| Call | `->handle($command)` | same | same |
| Handler registration | tag `{ name: tactician.handler, command: 'FQCN\Command' }` | same | tag `{ name: messenger.message_handler, handles: 'FQCN\Command', method: handle }`, or `autoconfigure: true` + `#[AsCommandHandler]` / `#[AsQueryHandler]` (`PrestaShop\PrestaShop\Core\CommandBus\Attributes`) |
| Exception from a handler | thrown as is | thrown as is | Messenger wraps it; the bus rethrows the original (`getPrevious()`) |

[core: `src/PrestaShopBundle/Resources/config/services/core/command_bus.yml`,
`src/PrestaShopBundle/CommandBus/MessengerCommandBus.php`,
`src/PrestaShopBundle/DependencyInjection/Compiler/CommandAndQueryRegisterPass.php`]. The word "tactician"
does not occur anywhere in 9.1.4 `src/` or `app/config/`: a handler carrying only the Tactician tag is
never called there, and the bus fails with a "no handler" error at dispatch time, not at install time.

One service definition for all three — both tags on the same handler:

```yaml
  acme.mymodule.handler.do_thing:
    class: Acme\MyModule\Domain\CommandHandler\DoThingHandler
    public: true
    tags:
      - { name: tactician.handler, command: 'Acme\MyModule\Domain\Command\DoThingCommand' }
      - { name: messenger.message_handler, handles: 'Acme\MyModule\Domain\Command\DoThingCommand', method: handle }
```

An unknown tag is ignored by the container on the other version `[derived]`. The handler class itself is
plain PHP (`public function handle(DoThingCommand $command)`), so it is also callable directly from front
office code where no bus exists.

Using core commands/queries from a module: the bus is available in admin and console only. The command
catalogue is not stable: 1.7.8 has 261 command classes in 46 domains, 8.1 298 in 54, 9.1 358 in 63.
Examples: `Product\Command\UpdateProductCommand` exists on 8.1/9.1 only (1.7.8 has
`UpdateProductBasicInformationCommand`, `UpdateProductPricesCommand`, ...);
`Product\Command\UpdateProductStatusCommand` exists on 1.7.8/8.1 only;
`Order\Command\UpdateOrderStatusCommand($orderId, $newOrderStatusId)` is identical on all three. Grep the
command and its constructor in each tree before depending on it; otherwise use the legacy class
(`OrderHistory`, `Product`, ...) which is the same everywhere — see [[orders-cart-pricing]].

## How to use Doctrine in a module

Rules enforced by `ModulesDoctrineCompilerPass` on all three [core:
`src/PrestaShopBundle/DependencyInjection/Compiler/ModulesDoctrineCompilerPass.php`]:

- Entities are discovered only in `<module>/src/Entity`. The namespace is taken from the first PHP file in
  that folder that declares one. On 1.7.8/8.1 keep entities flat in that folder; only 9 trims the detected
  namespace at `\Entity`, so sub-folders are safe there only.
- Mapping driver is the **annotation** driver on all three, including 9.1.4. `#[ORM\Entity]` attributes
  in a module entity are not read by any of the three; write `@ORM\...` docblock annotations (core 9.1.4
  entities and `[native: productcomments]` do the same).
- Table prefix: the naming strategy prefixes the table only when the name is generated. `@ORM\Table()`
  with no name → `<prefix><snake_case_class>`; `@ORM\Table(name="x")` → exactly `x`, no prefix [core:
  `src/PrestaShopBundle/Service/Database/DoctrineNamingStrategy.php`]. Name the entity class after the
  table (class `AcmeItem` → `ps_acme_item`) and leave the name out.
- Registered for active modules on 1.7.8/8.1 and for installed modules on 9.
- Doctrine does not create the table: the module still runs its own `CREATE TABLE` in `install()`
  ([[module-lifecycle]], [[objectmodel-db]]).
- Repositories: inject `@doctrine.orm.default_entity_manager` or, for SQL, `@doctrine.dbal.default_connection`
  + `%database_prefix%`. Do not type-hint `Doctrine\Common\Persistence\ObjectManager`: 1.7.8 ships
  doctrine/persistence 1.3 (old and new namespace), 8.1/9.1 ship 3.x (`Doctrine\Persistence` only)
  `[lock]`. Leave the parameter untyped or use `Doctrine\ORM\EntityManagerInterface`.
- `src/Entity/index.php` (the usual security stub) is special: the pass excludes it from mapping on all
  three, but on 9 the core **deletes** `<module>/src/Entity/index.php` at container build and API Platform
  `require_once`s every remaining `.php` in `src/Entity` and `src/ApiPlatform/Resources` [core:
  `src/PrestaShopBundle/DependencyInjection/PrestaShopExtension.php`]. Keep `src/Entity` free of anything
  but entity classes, and expect that stub to vanish on 9 (relevant for file-integrity checks).

Prefer `Db` / `ObjectModel` when the data is read on the front office, during install/upgrade, in the
webservice or in a cron front controller: those contexts have no (or only a light) container, and DBAL's
API differs between 1.7.8 and 9 (table above). Doctrine pays off for admin-only CRUD behind a Grid.

## Twig in modules

| Topic | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Namespaces usable by modules | `@Modules`, `@PrestaShop`, `@Common`, `@Twig`, `@AdvancedParameters`, `@ShopParameters`, `@MailThemes`, `@Product` | same + `@PrestaShopCore` | `@Product` gone; `@PrestaShopCore`, `@AdminNewTheme` |
| `{% spaceless %}`, `{% filter x %}`, `{% for a in b if c %}` | valid | **removed** (Twig 3 syntax error) | removed |
| `{% apply spaceless %}`, `\|filter(v => ...)`, `\|map(...)` | valid (`apply` since Twig 1.40, arrow functions since 1.41 — Twig changelog) | valid | valid |
| Template name `'PrestaShopBundle:Admin/x.html.twig'` | valid | invalid | invalid |
| `raw_purified` filter | no | no | yes |
| `price_format`, `entity_field` | no | yes | yes |
| `hookcount`, `getLegacyLayout` | yes | `getLegacyLayout` only | no |

Functions/filters defined by the core on all three: `renderhook`, `renderhooksarray`,
`hooksarraycontent`, `configuration`, `getAdminLink`, `number`, `date_format_full`, `date_format_lite`,
`arrayCast`, `intCast`, `array_pluck`, `unsetElement`, `column_content`, `column_header`,
`is_ordering_column`, `js_router_metadata`, `multistore_url`, `get_context_iso_code`, plus Symfony's
`path`, `url`, `trans`, `form_*`. Write templates in the common subset: `{% apply spaceless %}` instead of
`{% spaceless %}`, `{% apply filtername %}` instead of `{% filter %}`, an `{% if %}` inside the loop (or
`|filter(...)`) instead of `for ... if`, and `@Namespace/path` template names only. 1.7.8 core templates
themselves still use the old forms (22 `{% spaceless %}`), so copying markup from the 1.7.8 tree imports
the incompatibility.

Overriding a core admin template: put a file at `modules/<module>/views/PrestaShop/<same path>`; it
replaces `@PrestaShop/<same path>` while the module is active (`ModuleTemplateLoader`, all three) [core:
`src/PrestaShopBundle/Twig/Locator/ModuleTemplateLoader.php`]. The override is whole-file; when two
modules override the same file one of them wins by internal module order (not controllable); and core
template paths and block names move between versions — a path that exists on 1.7.8 is often
absent or restructured on 9. Prefer `renderhook` insertion points and form/grid hooks; when an override is
unavoidable, check the path in each tree and ship one file per differing path.

`Module::getTwig()` exists on 9 only; `$this->get('twig')` works in admin context on all three (with a
deprecation on 9).

## How to add a console command

```yaml
# config/services.yml
services:
  acme.mymodule.command.sync:
    class: Acme\MyModule\Command\SyncCommand
    public: true
    tags:
      - { name: console.command }
```

```php
// PHP 7.1-safe; 1.7.8, 8.1, 9.1
namespace Acme\MyModule\Command;

use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;

class SyncCommand extends Command
{
    protected function configure()
    {
        $this->setName('acme:mymodule:sync')->setDescription('Synchronise items');
    }

    protected function execute(InputInterface $input, OutputInterface $output)
    {
        $output->writeln('done');

        return 0;
    }
}
```

- Extend `Command`, not `ContainerAwareCommand` (1.7.8 core commands still use it; it was removed in
  Symfony 5). Inject dependencies through the constructor (call `parent::__construct()` after assigning).
- `return 0;` is mandatory: Symfony ≥ 5 throws a `TypeError` when `execute()` returns `null`; the example
  in `[docs]` returns nothing.
- Set the name in `configure()`; `#[AsCommand]` needs PHP 8 and `protected static $defaultName` is
  deprecated in 6.
- Command services are only visible while the module is active (1.7.8/8.1) or installed (9), and after
  the container cache was rebuilt.
- The console boots the admin kernel; legacy `Context` is only partly initialised and `[docs]` warns
  that legacy classes may misbehave in a command. Build what the command needs explicitly; see
  [[cron-cli-integrations]].
- 9's `bin/console` accepts `--app-id` to pick a kernel; `--id_shop` / `--id_shop_group` are added by a
  core listener.

## Event subscribers and kernel events

A service tagged `kernel.event_subscriber` (or `kernel.event_listener`) in `config/admin/services.yml` is
registered on all three, for Symfony-handled back office requests. It never fires on the legacy front
office. The event classes differ, so type-hinting breaks:

| | 1.7.8 / 8.1 (Symfony 3.4 / 4.4) | 9.1 (Symfony 6.4) |
|---|---|---|
| `kernel.request` argument | `GetResponseEvent` (4.4 dispatches `RequestEvent`, which still extends it) | `RequestEvent` only (`GetResponseEvent` removed) |
| Main-request test | `isMasterRequest()` | `isMainRequest()` (old name removed) |

```php
// PHP 7.1-safe
public function onKernelRequest($event)
{
    $isMain = method_exists($event, 'isMainRequest') ? $event->isMainRequest() : $event->isMasterRequest();
    if (!$isMain) {
        return;
    }
    // ...
}
```

Use the string event names (`'kernel.request'`, `'kernel.response'`) in `getSubscribedEvents()`; they are
stable. For business events prefer PrestaShop hooks — they fire in every context.

## The three kernels of 9 (and what 1.7.8 / 8.1 have instead)

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Kernel classes | `AppKernel` | `AppKernel` | `AdminKernel` (`admin`), `AdminAPIKernel` (`admin-api`), `FrontKernel` (`front`, experimental) — all extend `AppKernel` |
| Container cache directory | `var/cache/<env>/` | `var/cache/<env>/` | `var/cache/<env>/<app id>/` |
| Module routes | admin | admin | admin kernel only |
| Module services | see table above | see table above | `config/services.yml` and `config/admin/services.yml` are compiled into the admin **and** admin-api kernels |

On 9 every module service file is therefore compiled at least twice (admin and admin-api), each kernel
with its own cache directory. A definition that references a service missing from the admin-api kernel
breaks only the API (`/admin-api/...` answers 500) while the back office keeps working — test both entry
points after changing service files. `[native: ps_apiresources]` declares all its services in
`config/admin/services.yml`.

## Cache, install time and deployment

- Module install / uninstall / enable / disable / upgrade through the module manager clears the Symfony
  cache on all three (1.7.8: inside `ModuleManager`; 8.1/9: `Core\Module\EventSubscriber`; 9 clears every
  kernel's cache). The container that serves the **current** request was built before, so the module's own
  services, routes and entity mappings do not exist inside `install()`, `enable()` and upgrade scripts.
  `[example-modules: api_module]` states it: "During install process the modules's service is not
  available yet, so we build it manually". Use the fallback pattern from "How to get a service".
- Changing `services.yml` / `routes.yml` / entity annotations without a module action (git pull, FTP,
  rsync) leaves a stale container in production mode. Clear it: `Tools::clearSf2Cache()` (all three; on
  1.7.8 it removes the directory at shutdown, on 8.1/9 it delegates to the Symfony cache clearer), or
  delete `var/cache/prod` and `var/cache/dev`. In debug mode (`_PS_MODE_DEV_`) Symfony re-checks the
  tracked files itself.
- An upgrade script (`upgrade/upgrade-x.y.z.php`) that changes services cannot use the new definitions in
  the same request either.

### Container errors: message → cause → fix

| Message (abridged) | Usual cause | Fix |
|---|---|---|
| `You have requested a non-existent service "acme..."` | Called during install/enable/upgrade; or from a front hook while declared only in `config/services.yml`; or stale cache after deploy | Manual construction fallback; declare in `config/front/services.yml`; clear cache |
| `The "acme..." service or alias has been removed or inlined when the container was compiled. You should either make it public...` | Private service fetched with `get()` on 8.1/9 (1.7.8 only logged a deprecation) | `public: true` |
| `The service "acme.x" has a dependency on a non-existent service "translator"` (or `router`, `twig`, hook dispatcher) | Front service file referencing a service that only exists in the kernel container; or a core id that differs per version | Inject only ids from the light container list; pass the rest at call time |
| `Circular reference detected for service "..."` | Decorator injecting the decorated id instead of `<id>.inner`; two module services needing each other in constructors | Use `.inner`; break the cycle with a setter or lazy lookup |
| `Invalid service "...": class "..." does not exist` | Named arguments in a front file `[docs]`; class not autoloadable (module `vendor/autoload.php` missing from the zip or not required in the main file); glob registered `index.php` | Positional arguments; ship the autoloader ([[composer-structure]]); explicit definitions |
| `Cannot autowire service "...": argument "$x" ... has no type-hint` | `autowire: true` copied from a 9 example with scalar arguments | Explicit `arguments:` |
| YAML/loader error only on 1.7.8 (`unsupported`, `tag ... is not supported`) | `!tagged_iterator`, `exclude:` as a list, `'@.inner'`, other post-3.4 syntax | Rules table above |
| `Cannot call constructor` on 9 | `parent::__construct()` in a `FrameworkBundleAdminController` subclass | Remove the call |
| `Controller "..." has required constructor arguments and does not exist in the container` (8.1), or `... cannot be fetched from the container because it is private` | Controller with constructor injection not declared as a public/tagged service | Strategy A (no constructor), or register the controller service |
| `[Semantical Error] The annotation "@X" in method ... was never imported` on 9 `[derived]` | Leftover `@DemoRestricted` / `@ModuleActivated` / Sensio annotation whose class is gone | Remove the annotation, enforce in code |
| Whole back office down after copying a module folder on 9 | Service/route files of an installed-but-disabled module are still loaded | Fix the file or uninstall; clear `var/cache` |

## Traps

- **"Admin legacy container" does not exist.** `config/admin/services.yml` is merged into the Symfony
  kernel container on all three; only `front` and `webservice` are light containers. Code that expects a
  service from `config/services.yml` in a front hook fails on every version.
- **Private by default from Symfony 4.** A module service without `public: true` works on 1.7.8 and throws
  on 8.1/9.1 when fetched with `get()`.
- **9 loads disabled modules.** Services, routes and Doctrine mappings of installed-but-disabled modules
  are compiled in 9.1.4; on 1.7.8/8.1 disabling removes them. "Disable the module" is not a safe rollback
  for a container error on 9.
- **`parent::__construct()` in admin controllers** is harmless on 1.7.8, a deprecation on 8.1 and a fatal
  error on 9.1.
- **`trans()` argument order** flips between `FrameworkBundleAdminController` (`$key, $domain, $params`)
  and `PrestaShopAdminController` (`$id, $params, $domain`). Copying a 9 snippet into a shared controller
  silently produces untranslated strings (the domain is taken as parameters).
- **Class-level `@AdminSecurity`** protects on 1.7.8/8.1 and is ignored on 9 (annotation read at method
  level only). An unprotected admin action is a security defect, not a cosmetic one.
- **Tactician tag only** → handler never runs on 9; **Messenger tag only** → never runs on 1.7.8/8.1.
- **DBAL result API**: `fetchAll()` on a statement is the 1.7.8 way and is gone in 9; `fetchAllAssociative()`
  is unknown to 1.7.8. Branch with `method_exists`.
- **Doctrine attributes are ignored** in module entities on all three, including 9.1.4 — the mapping pass
  builds an annotation driver. An attribute-only entity is reported by Doctrine as not being a valid entity
  `[derived]`.
- **Explicit `@ORM\Table(name=...)` skips the prefix**; shops with a non-`ps_` prefix then query a
  non-existent table.
- **`src/Entity/index.php` is deleted by 9** and every other PHP file under `src/Entity` /
  `src/ApiPlatform/Resources` is `require_once`d on 9 for API Platform discovery: a helper file with side
  effects, or a class using syntax/parents unavailable there, breaks the container build.
- **Twig 1 vs 3**: `{% spaceless %}`, `{% filter %}` and `for ... if` compile on 1.7.8 and are syntax errors
  on 8.1/9.1; the replacements (`{% apply %}`, `|filter`) work on all three. Twig errors surface only when
  the template is rendered, so open every module template once on a Twig 3 shop.
- **Flash `info`** is not rendered on 1.7.8.
- **Kernel listeners never run on the front office**; a module that enforces something in a
  `kernel.request` subscriber enforces it for admin pages only.
- **Console `execute()` without `return 0`** passes on 1.7.8/8.1 and throws on 9.
- **Docs describe 9.2+ file names** (`services.php`, `services-9.yml`): not read by 9.1.4.
- **Route-controller notation**: `Bundle:Controller:action` and `service:method` from 1.7-era tutorials
  fail on 9; `FQCN::method` is the portable form.
- **A front `services.yml` error takes the whole front office down** (the light container is built for
  every front request), and in production mode the broken container may already be cached — after fixing,
  clear `var/cache`.

## Tips and tricks

- Keep module services "container-optional": constructor takes scalars / legacy singletons, no Symfony
  types. Then the same class is used through `get()` in admin, built with `new` on the front office and
  during install, and unit-tested without a kernel.
- Share definitions between admin and front with a `config/common.yml` imported from both files
  (`[native: productcomments]`); keep that file limited to ids present in the light container.
- Give every service an explicit, namespaced string id (`vendor.module.kind.name`). FQCN ids invite
  autowiring assumptions that 1.7.8 does not honour, and string ids keep `get()` calls greppable.
- To see what a version really exposes, read `src/PrestaShopBundle/Resources/config/services/` in that
  tree (or run `bin/console debug:container <fragment>` on a running shop) — ids were renamed to FQCNs
  with deprecated aliases in 9, and aliases are the first thing 10 will drop.
- A Symfony admin page reached from the module's "Configure" button: in `getContent()` call
  `Tools::redirectAdmin($this->context->link->getAdminLink('AdminAcmeMymoduleItem', true, ['route' =>
  'acme_mymodule_item_index']))`. The Tab with that `class_name` and `'visible' => false` provides the
  permission rows without adding a menu entry.
- When only a list is needed, a Grid fed by the core Doctrine data factory plus a module query builder is
  the least version-sensitive Symfony feature: the fetching, pagination, filter persistence and hooks are
  executed by each core's own implementation.
- For forms on core pages, set the field value in the builder-modifier hook; it is the only place that
  exists on all three.
- Dual-tag CQRS handlers and keep them invokable by hand; the bus is then an admin convenience, not a
  dependency.
- Lint service YAML against the oldest syntax: if a file avoids `!tagged_iterator`, `'@.inner'`, list
  `exclude`, `autoconfigure` reliance and named arguments in front files, it loads on all three.
- When a feature is 9-only by nature (API resources, attributes), isolate it in directories the older
  versions never scan (`src/ApiPlatform/Resources`, `config/api_platform`) and keep PHP 8 syntax out of
  everything else; see [[webservice-api]].
- After any manual change to module config files on a production shop, clearing `var/cache/*` is part of
  the deployment, not a debugging step.

## Sources

- https://devdocs.prestashop-project.org/9/modules/concepts/services/ — per-environment service files, front named-argument warning, `common.yml` import, 9.2+ file names — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/controllers/admin-controllers/ — module Symfony controllers, `PrestaShopAdminController`, security attributes — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.0/ — deprecation of `FrameworkBundleAdminController`, services made private, legacy controller lifecycle, `trans()` escaping — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/controllers/admin-controllers/override-decorate-controller/ — route re-declaration, `_disable_module_prefix`, controller decoration — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/commands/ — console command registration, legacy context warning — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/development/components/grid/ and https://devdocs.prestashop-project.org/9/development/architecture/modern/form-types/ — grid and form component overview compared with source — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4: `composer.lock`, `app/AppKernel.php`, `app/config/*`) — dependency versions, kernels, container defaults — accessed 2026-12-23
- https://github.com/PrestaShop/ps_linklist (majors 5, 6, 7 as bundled with each release) — controller, grid and service style per platform generation — accessed 2026-12-23
- https://github.com/PrestaShop/example-modules (`api_module`) — install-time manual service construction — accessed 2026-12-23
- https://github.com/symfony/symfony (tags v3.4.49, v4.4.50, v6.4.x: `YamlFileLoader`, `FileLoader`) — YAML service syntax supported per Symfony version — accessed 2026-12-23
- https://github.com/doctrine/annotations (1.14) — behaviour for unresolvable annotation names — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
