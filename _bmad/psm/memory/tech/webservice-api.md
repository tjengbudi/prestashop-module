# Exposing and consuming data: Webservice, Admin API, JSON endpoints, HTTP clients, webhooks

Answers: which API surfaces exist on 1.7.8, 8.1 and 9.1, how a module adds a resource to each, how a module
front controller serves JSON safely, which HTTP client a module can call on all three versions, and how to
build a webhook receiver. Neighbouring files: [[symfony-modern]] (containers, CQRS, kernels),
[[front-office]] (front controllers in general), [[security]] (tokens, input validation),
[[objectmodel-db]] (ObjectModel definitions), [[payment-modules]] (payment callbacks),
[[cron-cli-integrations]] (scheduled pulls), [[breaking-changes-9]].

Evidence tags: `[core]` = read in the three source trees, `[lock]` = `composer.lock` of the release tag,
`[docs]` = documentation only, `[native]` = native module, `[derived]` = follows from upstream library
source, not executed.

## Which surface exists where

| Surface | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Legacy Webservice (`/api/...`, `webservice/dispatcher.php`, `classes/webservice/*`) | yes | yes | yes — same class set, not deprecated in source |
| Webservice HTTP methods | GET, POST, PUT, DELETE, HEAD | + **PATCH** | + PATCH |
| Module resources through hook `addWebserviceResources` | yes | yes | yes |
| Admin API (`/admin-api/...`, API Platform, OAuth2 client credentials) | no | no (an experimental API Platform 2.7 skeleton at `/new-api` behind a feature flag; module resources are not scanned) | yes (API Platform 3.4, `AdminAPIKernel`) |
| Module API resources (`src/ApiPlatform/Resources`, `config/api_platform`) | ignored | ignored | loaded for active modules |
| Module front controller returning JSON | yes | yes | yes |
| Guzzle shipped by the core `[lock]` | 5.3.4 | 7.5.0 | **none** |
| Symfony HttpClient classes `[lock]` | 4.4.26 (class only, no service) | 4.4.50 (service `http_client`) | 6.4 (service `http_client`) |
| `Tools::file_get_contents()` / `ext-curl` | yes / required | yes / required | yes / required |
| symfony/rate-limiter `[lock]` | no | no | no |

## Decision table: how should the module expose data?

| Need | Choose | Notes |
|---|---|---|
| External system reads/writes a module table, must work on all three | Legacy Webservice resource | One hook + one ObjectModel; XML in, XML/JSON out; key-based auth. |
| Custom payload, custom auth, called by a browser or a third-party callback | Module front controller as JSON endpoint | Full control; the module owns auth, CORS, throttling. |
| Modern REST/JSON with OAuth scopes, shop is 9-only or the feature is optional | Admin API resource | Zero effect on 1.7.8/8.1 if isolated correctly (see gating). |
| Back-office AJAX for the module's own admin page | Admin controller action (legacy `ajaxProcess*` or Symfony route) | Employee session + token; see [[back-office]] / [[symfony-modern]]. Not an integration surface. |

## Legacy Webservice

### How a request is handled (same on all three unless noted)

1. `Configuration PS_WEBSERVICE` must be on, otherwise 503 (error code 22).
2. Authentication: the 32-character key is the HTTP Basic **user name** with an empty password, or the
   `ws_key` query parameter. Failures are 401 with codes 16 (no key), 17 (empty), 18 (bad format), 20
   (inactive), 21 (no permission at all), 26 (resource not allowed for this key).
3. The first URL segment is looked up in the resource list (`WebserviceRequest::getResources()`).
4. Method check: 405 with code 23 (unknown method), 101 (`forbidden_method` of the resource), 25 (method
   not granted to this key).
5. Either the generic entity engine runs (ObjectModel + `$webserviceParameters`) or a "specific
   management" class.

Formats [core: `classes/webservice/WebserviceRequest.php`, `classes/webservice/WebserviceOutputBuilder.php`]:

- Output is XML unless the request asks for JSON with header `Output-Format: JSON` or `Io-Format: JSON`,
  or query `output_format=JSON` / `io_format=JSON`. The value is compared case-sensitively: `json` gives
  XML.
- **Input (POST/PUT/PATCH body) is always XML** — the engine parses it with `SimpleXMLElement`; `Io-Format:
  JSON` does not make it accept JSON bodies.
- Response headers: `X-Powered-By: PrestaShop Webservice`, `PSWS-Version`, `Execution-Time`,
  `Content-Sha1`.
- CORS: no `Access-Control-Allow-Origin` is sent on any version. Only 9.1's dispatcher answers `OPTIONS`
  (without a key) and announces `Access-Control-Allow-Headers: Authorization, Content-Type`. Browser-side
  calls to the webservice are not a supported use; they would also expose the key.

Query options of the generic engine: `display=full` or `display=[f1,f2]`, `filter[field]=...`,
`sort=[field_ASC]`, `limit=offset,count`, `schema=blank|synopsis`, `language=<id>`, `date=1`, `id_shop`,
`id_group_shop`. Malformed options answer 400 with a "did you mean" text listing the valid fields.

### How to expose a module ObjectModel as a resource

```php
// Main module file. PHP 7.1-safe; 1.7.8, 8.1, 9.1.
require_once __DIR__ . '/classes/AcmeItem.php'; // or composer autoload — the class must be loadable

// ...inside the module class:
public function install()
{
    return parent::install() && $this->registerHook('addWebserviceResources');
}

public function hookAddWebserviceResources($params)
{
    return [
        'acme_items' => [
            'description' => 'Acme items',
            'class' => 'AcmeItem',
            'forbidden_method' => ['DELETE'],
        ],
    ];
}
```

Exact contract [core: `WebserviceRequest::getResources()`]:
`Hook::exec('addWebserviceResources', ['resources' => $resources], null, true, false)` — every module's
returned array is `array_merge`d into the core list, then `ksort`ed.

| Key of each entry | Meaning |
|---|---|
| (array key) | **The URL segment** (`/api/acme_items`). `[docs]` says the endpoint is `objectsNodeName`; the source matches the array key. Keep the two identical to avoid confusion. |
| `description` | Text shown in the key permission form. |
| `class` | ObjectModel class instantiated with `new $class()`; must already be loaded when the hook returns. |
| `forbidden_method` | Methods refused for everybody (405/101). Add `'PATCH'` explicitly if PATCH must be refused on 8.1/9.1. |
| `specific_management` | `true` → bypass the entity engine and call `WebserviceSpecificManagement<CamelCaseKey>`. |
| `parameters_attribute` | Name of an alternative property to use instead of `$webserviceParameters` (passed to `getWebserviceParameters()`). |

Because the merge is `array_merge`, a module entry whose key equals a core resource (`products`,
`orders`, ...) **replaces** the core resource for the whole shop, and between modules the last one wins.
Always prefix the key with the module/vendor name.

### `$webserviceParameters` on the ObjectModel

`ObjectModel::getWebserviceParameters()` builds the resource description from `$definition` plus the
protected `$webserviceParameters` array. Defaults when a key is missing [core: `classes/ObjectModel.php`]:
`objectNodeName` = table name, `objectsNodeName` = table name + `s`, `objectSqlId` = primary key,
`retrieveData` = `['className' => class, 'retrieveMethod' => 'getWebserviceObjectList', 'table' =>
table]`; every `$definition` field becomes a webservice field with `sqlId`, `required`, `maxSize`,
`validateMethod`, `i18n` taken from the definition; `date_add` / `date_upd` are read-only (`setter =>
false`).

```php
protected $webserviceParameters = [
    'objectNodeName' => 'acme_item',
    'objectsNodeName' => 'acme_items',
    'fields' => [
        'id_customer' => ['xlink_resource' => 'customers'],
        'secret' => ['setter' => false],          // readable, never writable
        'total' => ['getter' => 'getWsTotal', 'setter' => false], // computed field
    ],
    'associations' => [
        'lines' => ['resource' => 'line', 'fields' => ['id' => [], 'quantity' => []]],
    ],
];
```

| Key | Effect |
|---|---|
| `fields.<name>.xlink_resource` | Renders an `xlink:href` to another resource. |
| `fields.<name>.getter` / `setter` | Method names on the object; `setter => false` makes the field read-only. A field not present in `$definition` needs a `getter`. |
| `fields.<name>.modifier` | Derived from a `ws_modifier` entry in `$definition` (transform on write). |
| `associations.<name>` | Needs `getWs<Name>()` and `setWs<Name>($values)` on the object (default getter/setter names are generated that way). |
| `objectMethods` | Remap engine calls: `['add' => 'addWs', 'update' => 'updateWs', 'delete' => 'deleteWs']` (`[core: classes/Customer.php]` uses `addWs`/`updateWs`). |
| `hidden_fields` | Field names never output. |
| `linked_tables` | Allows `filter[...]` on joined tables. |
| `retrieveData.retrieveMethod` | Method returning the id list; signature of the default: `getWebserviceObjectList($sql_join, $sql_filter, $sql_sort, $sql_limit)`. |

The entity engine validates writes with the `$definition` rules (same as back office saves) and calls
`add()` / `update()` / `delete()` — hooks such as `actionObject<Class>AddAfter` fire as usual.

### Specific management (non-CRUD resource)

For key `acme_stats` with `'specific_management' => true` the engine needs a class named
`WebserviceSpecificManagement` + `ucfirst(Tools::toCamelCase($key))` → `WebserviceSpecificManagementAcmeStats`,
loadable at hook time, implementing `WebserviceSpecificManagementInterface`: `setObjectOutput`,
`getObjectOutput`, `setWsObject`, `getWsObject`, `manage`, `getContent`. A missing class answers 501 (code
124).

The interface's parameter types differ: 1.7.8 declares `WebserviceOutputBuilderCore` /
`WebserviceRequestCore`, 8.1 and 9.1 declare `WebserviceOutputBuilder` / `WebserviceRequest`. A class
that repeats either type hint is fatal ("declaration must be compatible") on the other generation.
**Omit the parameter types** — dropping a parameter type in an implementation is allowed from PHP 7.2;
on a 1.7.8 shop still running PHP 7.1 this cannot be made compatible, so state PHP ≥ 7.2 as a
requirement of the feature:

```php
// PHP >= 7.2; 1.7.8, 8.1, 9.1
class WebserviceSpecificManagementAcmeStats implements WebserviceSpecificManagementInterface
{
    protected $objOutput;
    protected $output;
    protected $wsObject;

    public function setObjectOutput($obj) { $this->objOutput = $obj; return $this; }
    public function getObjectOutput() { return $this->objOutput; }
    public function setWsObject($obj) { $this->wsObject = $obj; return $this; }
    public function getWsObject() { return $this->wsObject; }

    public function manage()
    {
        // read $this->wsObject->urlSegment, $this->wsObject->urlFragments, $this->wsObject->method
        $this->output = json_encode(['total' => 42]);
    }

    public function getContent() { return $this->output; }
}
```

Throw `new WebserviceException($message, [$code, $httpStatus])` from `manage()` or `getContent()` to
produce a regular webservice error document (core example: `[100, 400]` in
`classes/webservice/WebserviceSpecificManagementSearch.php`). The response `Content-Type` follows the
format the client requested (XML unless `Output-Format: JSON`), not what `getContent()` returns: a
resource that only produces JSON must document that clients send the JSON output header, or render
through the output builder like the core `search` resource does
(`$this->objOutput->getContent($objects, null, $this->wsObject->fieldsToDisplay, $this->wsObject->depth,
WebserviceOutputBuilder::VIEW_LIST, false)` then `getObjectRender()->overrideContent(...)`).

### Keys and permissions from code

`WebserviceKey` (ObjectModel on table `webservice_account`) fields in `$definition`: `key` (required, 32
chars), `description`, `active`. Static helpers on all three: `keyExists`, `isKeyActive`,
`getPermissionForAccount`, `getClassFromKey`, `setPermissionForAccount($id_account, $permissions)`;
`getIdFromKey` is 8.1+.

```php
$key = new WebserviceKey();
$key->key = Tools::passwdGen(32);          // store nothing else; show it once to the merchant
$key->description = 'Acme connector';
$key->active = 1;
if ($key->add()) {
    WebserviceKey::setPermissionForAccount($key->id, [
        'acme_items' => ['GET' => 1, 'POST' => 1, 'PUT' => 1, 'HEAD' => 1],
    ]);
}
```

`setPermissionForAccount` first deletes every permission of that key, then inserts only the pairs whose
resource name is present in `WebserviceRequest::getResources()` and whose method is one of GET, PUT, POST,
DELETE, HEAD (+ PATCH on 8.1/9.1). Consequences:

- Call it only **after** the module's `addWebserviceResources` hook is registered and the module is
  active — inside `install()` after `registerHook()`, the hook may still not be executed for a module that
  is not yet marked installed; verify the rows in `webservice_permission`, and offer a "create API key"
  button on the configuration page as the reliable path.
- It replaces, it does not add: read the existing permissions with `getPermissionForAccount($key)` and
  merge when extending a merchant's key.
- A `PATCH` entry is silently dropped on 1.7.8.

Creating a key does not enable the webservice; `PS_WEBSERVICE` stays the merchant's decision. Never
create or widen keys silently — see [[security]].

### Webservice traps

- The resource class must be loaded by the time the hook returns: the engine does `new $class()` right
  after. A class that is only in a lazily-required file gives "Class not found" → 500.
- The webservice builds its own light container (`webservice`), not the back-office one: only
  `config/webservice/services.yml` of the module is loaded there (see [[symfony-modern]]). `$this->get()`
  for an admin service inside `hookAddWebserviceResources` or inside the ObjectModel throws.
- JSON output changes shape with the number of shop languages: a translatable field is a plain string
  when one language is installed and an array of `{id, value}` objects when there are several [core:
  `classes/webservice/WebserviceOutputJSON.php`]. Consumers must handle both.
- Any stray output before the response (an `echo`, a BOM, a PHP notice printed by a module file) makes the
  dispatcher send `Content-Type: application/javascript` for the whole response — XML/JSON clients then
  fail to parse a body that looks correct. Module files loaded in webservice context must print nothing.
- The HTTP method can be overridden with a `ps_method` request parameter (meant for image uploads); do
  not assume `$_SERVER['REQUEST_METHOD']` equals the method the engine executes.
- Detecting webservice context from module code: the constant `_PS_API_IN_USE_` is defined by the
  dispatcher on 8.1/9.1 only (`defined('_PS_API_IN_USE_')`); 1.7.8 has no equivalent flag, so shared code
  should not branch on it.
- `display` defaults to ids only for list requests; clients need `display=full` (or a field list) to get
  data, and `limit` to page.
- With `display_errors` off (production), PHP warnings/notices raised during the request are converted
  into webservice errors (500, codes 2–15) by the engine's own error handler — a notice in a module hook
  that is invisible in the front office can break every `/api` call. Keep module code notice-free on
  PHP 8.
- On Apache CGI/FastCGI setups the `Authorization` header may not reach PHP (the dispatcher already
  looks at `HTTP_AUTHORIZATION` and `REDIRECT_HTTP_AUTHORIZATION` as work-arounds); `ws_key` in the query
  string is the fallback — it ends up in access logs, so rotate keys used that way.
- Multistore (only for multistore-aware modules): requests are scoped with `id_shop` / `id_group_shop`
  query parameters and a key is limited to its associated shops (403, code 132).

## Admin API (9.1 only)

### How it is wired

[core: `admin-api/index.php`, `app/AdminAPIKernel.php`, `app/config/admin-api/*.yml`,
`src/PrestaShopBundle/ApiPlatform/`, `src/PrestaShopBundle/EventListener/API/`,
`src/Core/Security/OAuth2/`]

- Entry point `/admin-api/`, served by its own kernel (`AdminAPIKernel`, app id `admin-api`, own container
  cache directory).
- Enable state: `Configuration PS_ENABLE_ADMIN_API`. When it is off, or when multistore is active and the
  feature flag `admin_api_multistore` is off, every request gets 404 (`AdminAPIFeatureListener`). `[docs]`
  the API is enabled by default on a fresh 9 install.
- HTTPS is mandatory in production mode (`SSLMiddlewareListener`: plain HTTP → 401 "Use HTTPS protocol",
  TLS < 1.2 → 426). In debug mode it is only enforced when `PS_ADMIN_API_FORCE_DEBUG_SECURED` is on.
- Auth: OAuth2 **client credentials** only. `POST /admin-api/access_token` with form fields
  `grant_type=client_credentials`, `client_id`, `client_secret`, `scope[]=...`; the response carries a JWT
  used as `Authorization: Bearer <token>` `[docs]`. API clients are created in Advanced Parameters → Admin
  API, each with its allowed scopes and token lifetime.
- The firewall is stateless and its authenticator handles every request: there are no anonymous
  endpoints.
- Scopes: an operation's `scopes` become Symfony roles `ROLE_<UPPERCASE_SCOPE>`; the listener grants
  access when the token holds **any** of the operation's scopes, otherwise 403 "Invalid scope.". An
  operation that declares **no** scopes is callable with any valid token.
- Formats: `application/json` (also `application/merge-patch+json` for PATCH), `application/ld+json`,
  multipart for uploads; errors as JSON.
- Docs UI and schema: `/admin-api/docs.html`, `/admin-api/docs.json` `[docs]`.
- Operations flagged experimental are hidden in production unless the feature flag
  `admin_api_experimental_endpoints` is on.
- The core itself defines only two resources (`ApiClient`, `Language` in
  `src/PrestaShopBundle/ApiPlatform/Resources`); the domain endpoints (98 resource classes in the copy
  bundled with 9.1.4) live in the module `[native: ps_apiresources]` (0.5.0 there, requires PrestaShop
  ≥ 9.0.3). If that module is disabled, those endpoints do not exist.

### How a module declares API resources

Discovery [core: `src/PrestaShopBundle/DependencyInjection/PrestaShopExtension.php`]: for every **active**
module the directories `src/ApiPlatform/Resources` (PHP attribute classes), `config/api_platform` (YAML/XML
resource files) and `src/Entity` are added to API Platform's mapping paths. Scopes are collected from
installed modules for the API client form. Module `config/routes.yml` is not involved — routes come from
the `uriTemplate`s.

Two styles exist.

**CQRS-mapped operations** (what `ps_apiresources` uses): the resource class is a DTO whose operations
point at a command or query; the core provider/processor denormalises the request into the command,
dispatches it on the bus and normalises the result.

```php
<?php
// 9.1 only — PHP 8 syntax. File must live under src/ApiPlatform/Resources.
namespace Acme\MyModule\ApiPlatform\Resources;

use ApiPlatform\Metadata\ApiProperty;
use ApiPlatform\Metadata\ApiResource;
use Acme\MyModule\Domain\Query\GetItemForEditing;
use Acme\MyModule\Domain\Command\AddItemCommand;
use PrestaShopBundle\ApiPlatform\Metadata\CQRSCreate;
use PrestaShopBundle\ApiPlatform\Metadata\CQRSGet;

#[ApiResource(
    operations: [
        new CQRSGet(
            uriTemplate: '/acme/items/{itemId}',
            requirements: ['itemId' => '\d+'],
            CQRSQuery: GetItemForEditing::class,
            scopes: ['acme_item_read'],
            CQRSQueryMapping: ['[id]' => '[itemId]'],
        ),
        new CQRSCreate(
            uriTemplate: '/acme/items',
            CQRSCommand: AddItemCommand::class,
            scopes: ['acme_item_write'],
        ),
    ],
)]
class Item
{
    #[ApiProperty(identifier: true)]
    public int $itemId;
    public string $name;
}
```

Operation classes in `PrestaShopBundle\ApiPlatform\Metadata` (9.1.4; none exist in 8.1.6 or 1.7.8.11):

| Class | HTTP method | Purpose |
|---|---|---|
| `CQRSGet` | GET | one item through a query (`CQRSQuery`) |
| `CQRSGetCollection` | GET | collection through a query |
| `CQRSPaginate` | GET | paginated list through a query |
| `PaginatedList` | GET | paginated list backed by a **Grid data factory** (`gridDataFactory: '<service id>'`, `filtersClass`, `ApiResourceMapping`) |
| `CQRSCreate` | POST | command, returns the created resource |
| `CQRSUpdate` | PUT | command (`read` disabled by default) |
| `CQRSPartialUpdate` | PATCH | command |
| `CQRSDelete` | DELETE | command |
| `CQRSCommand` | POST by default | arbitrary command |
| `UpdatePosition` | PATCH | position updates |

Extra constructor arguments on top of API Platform's own: `CQRSQuery`, `CQRSCommand`, `scopes`,
`CQRSQueryMapping`, `CQRSCommandMapping`, `ApiResourceMapping`, `experimentalOperation`,
`allowEmptyBody`. The mappings are property-path maps and their direction differs: a command mapping goes
from API property to command argument (`'[shopIds]' => '[shopAssociation]'`), a query mapping from query
result to API property (`'[associatedShops]' => '[shopIds]'`). An update operation may carry both
`CQRSCommand` (the write) and `CQRSQuery` (to read the resource back for the response). Real definitions to copy
from: `[native: ps_apiresources]` `src/ApiPlatform/Resources/Zone/Zone.php` (create/get/update/delete with
`exceptionToStatus: [ZoneNotFoundException::class => Response::HTTP_NOT_FOUND]` and
`validationContext` groups) and `ZoneList.php` (`PaginatedList` with
`gridDataFactory: 'prestashop.core.grid.data.factory.zone_decorator'`).

The commands/queries are handled through the 9 Messenger bus, so the module's handlers need the
`messenger.message_handler` tag or `#[AsCommandHandler]` / `#[AsQueryHandler]` — see [[symfony-modern]].

**Plain API Platform state provider/processor** (`[example-modules: api_module]`):
`#[ApiResource(provider: HorseProvider::class, processor: HorseProcessor::class)]` with the provider and
processor declared as services tagged `api_platform.state_provider` / `api_platform.state_processor` in
the module's `config/services.yml`. Simpler, no CQRS — but no `scopes` unless the operation sets
`extraProperties: ['scopes' => [...]]`, which is where the scope listener reads them.

### How a cross-version module gates the Admin API

The Admin API part must be inert on 1.7.8 and 8.1. What actually keeps it inert:

| Risk on 1.7.8 / 8.1 | Why it is (not) a problem | Rule |
|---|---|---|
| PHP 8 syntax in `src/ApiPlatform/Resources/*.php` | Those cores never scan the folder; the files are only parsed if something autoloads or lints them | Never reference these classes from shared code; exclude the folder from PHP 7 lint and from any service `resource:` glob. |
| Service definitions for providers/processors/handlers in `config/services.yml` | Loaded on all three. A definition is harmless while nothing instantiates or reflects the class; `autowire`/`autoconfigure` or an interface-typed tag pass reflects it at compile time | Declare them explicitly without `autowire`/`autoconfigure` and with explicit `arguments`, or load them only on 9 (see strategy B in [[symfony-modern]]). On 1.7.8/8.1 the `api_platform.*` and `messenger.*` tags are unknown and ignored `[derived]`. |
| `config/api_platform/*.yml` | Not read by 1.7.8/8.1 | Safe. |
| `index.php` security stubs | On 9 API Platform `require_once`s **every** `.php` under `src/ApiPlatform/Resources` and `src/Entity` during discovery; a stub that redirects and `exit`s would abort the container build. The core deletes `src/Entity/index.php` itself but not stubs elsewhere | Put no `index.php` under `src/ApiPlatform/Resources` (ps_apiresources ships none). See [[distribution-quality]] for how that interacts with validator rules. |
| Composer autoload | Classmap/PSR-4 entries for PHP 8 files are fine as long as nothing loads them | Do not `files`-autoload them. |

On 9, guard runtime references the same way: `class_exists('PrestaShopBundle\ApiPlatform\Metadata\CQRSGet')`
is the feature test (present only in 9).

### Admin API traps

- Resources of a module that is installed but disabled disappear from routing (active modules only) while
  its scopes remain selectable in the client form (installed modules).
- New or changed resource classes need the `admin-api` container cache rebuilt; a module install/enable
  does that, a file copy does not ([[symfony-modern]], cache section).
- Tokens are issued for the scopes requested at `/access_token`, not for everything the client may use:
  integrations must list every scope they need in the token request `[docs]`.
- Multistore shops answer 404 on the whole API unless the `admin_api_multistore` flag is on; with it,
  requests need a shop context parameter (`shopId`, `shopGroupId`, `shopIds` or `allShops`) or get 400
  `[docs]`.
- `scopes` is a "one of" list. Declaring `['acme_item_read', 'acme_item_write']` on a write operation lets
  a read-only client write.
- A resource without scopes is open to every API client of the shop, including ones created for unrelated
  integrations.
- Do not model the Admin API as the module's only integration path if 1.7.8/8.1 must be supported; offer
  the legacy webservice resource or a JSON front controller as the common denominator.

## Module front controller as a JSON endpoint

URL: `index.php?fc=module&module=<name>&controller=<file>` or, with friendly URLs,
`/module/<name>/<file>`; build it with `Link::getModuleLink($module, $controller = 'default', array
$params = [], $ssl = null, $idLang = null, $idShop = null, $relativeProtocol = false)` (same signature on
all three).

What the base classes do before module code runs [core: `classes/controller/ModuleFrontController.php`,
`classes/controller/FrontController.php`, `classes/controller/Controller.php`]:

- Module disabled → redirect to the home page (HTML 302, not a JSON error).
- `init()`: SSL redirect (301) for non-POST requests when the scheme does not match `$this->ssl`;
  maintenance mode → 503 HTML page and exit; geolocation restriction page; customer/cart/currency/language
  context from the cookie; `$this->auth = true` → redirect to login.
- `$this->ajax` is true only when the request carries an `ajax` parameter; then `run()` calls
  `displayAjax<Action>()` (from the `action` parameter) or `displayAjax()` instead of rendering a page.
- `ajaxRender($value, $controller = null, $method = null)` exists on all three: it echoes and sends
  no-cache headers but does **not** stop execution and sets no content type. `ajaxDie()` exists on
  1.7.8/8.1 only (removed in 9).
- `$guestAllowed` is declared on 1.7.8/8.1 only; reading it on 9 is an undefined property.

Version-safe skeleton for a machine-to-machine endpoint:

```php
// controllers/front/api.php — PHP 7.1-safe; 1.7.8, 8.1, 9.1
class AcmemoduleApiModuleFrontController extends ModuleFrontController
{
    public $auth = false;
    public $ssl = true;

    protected function displayMaintenancePage() {}          // keep answering in maintenance mode
    protected function displayRestrictedCountryPage() {}    // callers are servers, not visitors
    protected function geolocationManagement($defaultCountry) { return false; }

    public function postProcess()
    {
        $raw = Tools::file_get_contents('php://input');
        $data = json_decode($raw, true);
        if (!is_array($data)) {
            $this->respond(400, ['error' => 'invalid_json']);
        }
        if (!$this->isAuthorised()) {
            $this->respond(401, ['error' => 'unauthorized']);
        }
        $this->respond(200, ['ok' => true]);
    }

    private function isAuthorised()
    {
        $given = isset($_SERVER['HTTP_X_ACME_TOKEN']) ? (string) $_SERVER['HTTP_X_ACME_TOKEN'] : '';
        $expected = (string) Configuration::get('ACME_API_TOKEN');

        return $expected !== '' && hash_equals($expected, $given);
    }

    private function respond($status, array $body)
    {
        http_response_code($status);
        header('Content-Type: application/json; charset=utf-8');
        $this->ajaxRender(json_encode($body));
        exit;
    }
}
```

`[native: ps_checkout]` (`controllers/front/DispatchWebHook.php`) uses the same shape: `$auth = false`,
empty overrides of `displayMaintenancePage`, `displayRestrictedCountryPage`, `geolocationManagement`
(plus `sslRedirection` and `canonicalRedirection`), raw body from `php://input`, explicit
`http_response_code()`.

Points that are easy to get wrong:

| Topic | Fact | Practice |
|---|---|---|
| Reading input | `Tools::getValue()` only sees `$_GET`/`$_POST`; a JSON body is in `php://input` | Decode it yourself; validate every field ([[security]]). |
| Customer-bound AJAX (browser) | `FrontController::isTokenValid()` compares the `token` parameter with `Tools::getToken(false)` and only when `PS_TOKEN_ENABLE` is on; it is not called automatically. `Tools::getToken(false)` = `Tools::hash(customer id . customer passwd)` — for a visitor who is **not logged in** both parts are empty, so the "static token" is the same value for every anonymous visitor of the shop | For state-changing browser calls send the `static_token` template/JS value and compare with `Tools::getToken(false)` yourself; treat it as CSRF protection for logged-in customers only, require `$this->context->customer->isLogged()` for customer data, and never trust an `id_customer` parameter. |
| Machine auth | The front office has no API-key facility | Shared secret in `Configuration` (generated at install, shown once), sent in a header, compared with `hash_equals`; or an HMAC signature (webhook section). Never accept the secret in the query string for write calls. |
| CORS | The core sends no CORS headers for front controllers | Send `Access-Control-Allow-Origin` for an explicit allow-list only, answer `OPTIONS` before any auth/redirect logic, and never combine `*` with credentials. Same-origin shop AJAX needs none of this. |
| Rate limiting | No rate limiter component on any version `[lock]` | Module-level counter per key/IP in a table or cache with a time window; answer 429 with `Retry-After`. Behind a CDN/reverse proxy the client IP is in a forwarded header only if the shop is configured for it — do not key security decisions on a spoofable header. |
| Status codes | A redirect or the 503 maintenance page is HTML | Override the three protected methods above so callers always get JSON from the module's code path. |
| Sessions/cart | `init()` may create or restore cart context from the cookie | Server-to-server callers send no cookie, so `context->customer` / `context->cart` are empty objects: load the entities by id from the payload after authenticating it. |
| Output hooks | `ajaxRender()` fires `actionAjaxDie<Controller><Method>Before` | Harmless; do not rely on it as an API. |

## Consuming external APIs

| Client | 1.7.8 | 8.1 | 9.1 | Verdict for shared module code |
|---|---|---|---|---|
| `GuzzleHttp\Client` from the core | v5 API | v7 API | **absent** | Never rely on the core's copy: three different situations. |
| Guzzle bundled in the module's `vendor/` | same class names as the core's v5 | same class names as the core's v7 | no core copy | Two copies of `GuzzleHttp\Client` cannot coexist; whichever autoloader answers first wins. Only with a prefixed/scoped namespace ([[composer-structure]]); the core team "strongly discourage[s]" bundling it `[docs]`. |
| `Symfony\Component\HttpClient\HttpClient::create()` | class present (4.4, transitive dependency) | present (4.4) | present (6.4) | Usable on all three per `[lock]`; `[docs]` (core blog) names it as the replacement "integrated since 1.7.7". No `http_client` service on 1.7.8 — instantiate statically. |
| `Tools::file_get_contents($url, $use_include_path = false, $stream_context = null, $curl_timeout = 5, $fallback = false)` | yes | yes | yes | Simple GETs only (see limits below). |
| Raw `curl_*` | `ext-curl` required by the core | required | required | The dependable common denominator; wrap it once. |

Limits of `Tools::file_get_contents()` for HTTP [core: `classes/Tools.php`]: it returns only the body
(no status code, no headers), `false` on failure; connect timeout 5 s and total timeout
`$curl_timeout`; follows up to 5 redirects; verifies TLS against the shop's CA bundle. With a stream
context that only sets `method` and `content` it stays on cURL but passes the body through `parse_str()`
— a JSON body is mangled into a form array. Any other context option (for example `header`) switches to
the `fopen` path, which depends on `allow_url_fopen`. It is not a general HTTP client.

Portable wrapper (no dependency, all three versions):

```php
// PHP 7.1-safe
function acme_http_json($method, $url, array $headers, $body = null, $timeout = 10)
{
    $ch = curl_init($url);
    $headers[] = 'Accept: application/json';
    if ($body !== null) {
        $headers[] = 'Content-Type: application/json';
        curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($body));
    }
    curl_setopt_array($ch, [
        CURLOPT_CUSTOMREQUEST => $method,
        CURLOPT_HTTPHEADER => $headers,
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => $timeout,
        CURLOPT_FOLLOWLOCATION => false,
        CURLOPT_SSL_VERIFYPEER => true,
        CURLOPT_SSL_VERIFYHOST => 2,
    ]);
    $raw = curl_exec($ch);
    $status = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $error = $raw === false ? curl_error($ch) : null;
    curl_close($ch);

    return ['status' => $status, 'body' => $raw === false ? null : json_decode($raw, true), 'error' => $error];
}
```

Symfony HttpClient equivalent (same calls on 4.4 and 6.4): `$client = HttpClient::create(['timeout' =>
10]); $response = $client->request('POST', $url, ['headers' => [...], 'json' => $payload]);
$status = $response->getStatusCode(); $data = $response->toArray(false);` — `toArray(false)` /
`getContent(false)` avoid exceptions on 4xx/5xx; transport failures still throw
`Symfony\Contracts\HttpClient\Exception\TransportExceptionInterface`.

Rules that hold for any client:

- Always set both a connect and a total timeout; a hook that calls a slow API blocks page rendering or
  checkout. Outbound calls belong in cron/CLI or an explicit admin action, not in `displayHeader`-type
  hooks ([[performance]]).
- Never disable TLS verification, including "temporarily" for sandbox hosts.
- Treat non-2xx and non-JSON bodies as normal outcomes; log with `PrestaShopLogger::addLog()` without
  secrets or full payloads ([[debugging-tooling]]).
- Retries only for idempotent requests, or with an idempotency key the remote API supports; back off
  between attempts.
- Keep credentials in `Configuration`, never in files under the module directory or in JS variables.

## Webhook receiver design

A webhook is a JSON front controller (previous section) with four extra obligations.

1. **Verify the sender before parsing.** Compute an HMAC over the **raw** body bytes
   (`hash_hmac('sha256', $raw, $secret)`) and compare with `hash_equals()` against the provider's signature
   header. Re-encoding the decoded JSON changes whitespace and key order and breaks the signature. When the
   provider offers no signature, call its API back to confirm the event by id instead of trusting the
   payload. `[native: ps_checkout]` rejects requests whose signature headers are missing or invalid with
   an explicit 4xx JSON body.
2. **Reject replays.** If the provider signs a timestamp, refuse events outside a small window (for
   example 5 minutes) and include the timestamp in the signed string as the provider specifies.
3. **Be idempotent.** Providers redeliver on timeout and on any non-2xx. Store the provider's event id in
   a module table with a UNIQUE index and insert first:

   ```php
   // PHP 7.1-safe; INSERT IGNORE relies on the UNIQUE index on event_id
   $inserted = Db::getInstance()->execute(
       'INSERT IGNORE INTO `' . _DB_PREFIX_ . 'acme_webhook_event` (`event_id`, `date_add`)
        VALUES (\'' . pSQL($eventId) . '\', NOW())'
   ) && Db::getInstance()->Affected_Rows() > 0;
   if (!$inserted) {
       $this->respond(200, ['status' => 'duplicate']); // already handled: acknowledge, do nothing
   }
   ```

   For order-state changes also check the current state before acting — two different events can ask for
   the same transition ([[orders-cart-pricing]], [[payment-modules]]).
4. **Answer fast.** Acknowledge with 2xx as soon as the event is authenticated and recorded; do slow work
   (order creation, mails, outbound calls) afterwards. Without a queue, the portable options are: process
   inline but keep it short; or record the event and process it from a cron/CLI task
   ([[cron-cli-integrations]]); or, on PHP-FPM, call `fastcgi_finish_request()` when
   `function_exists('fastcgi_finish_request')` and continue after the response is flushed. Return 5xx only
   when a retry by the provider is actually wanted.

Additional rules:

- The endpoint must work while the shop is in maintenance mode and regardless of visitor geolocation
  rules (override the three protected methods shown above); otherwise payment notifications are lost
  exactly when the merchant is doing maintenance.
- Do not put the shared secret in the webhook URL registered at the provider if a header or signature
  scheme is available; URLs end up in logs.
- A webhook for a disabled module is redirected to the home page (HTML 302) by
  `ModuleFrontController::__construct()`; providers will count that as a failure or, worse, as success
  after following the redirect. Document that disabling the module stops event processing.
- With SSL enabled, POST requests are not redirected by `sslRedirection()` (it skips POST), but GET
  verification pings are (301). Register the HTTPS URL built by `getModuleLink()`.
- Language prefix: `getModuleLink()` returns a URL containing the language code on multi-language shops;
  register exactly that URL rather than hand-building one.
- Log every rejected delivery with reason and event id (not the full body) so that support can match the
  provider's delivery log.

## Traps

- **"The Admin API replaces the webservice"** — not for a three-version module: it exists only on 9, is
  404 when disabled or on multistore shops without a flag, and its resources come from a separate module
  (`ps_apiresources`) that may be absent.
- **Webservice URL segment = hook array key**, not `objectsNodeName`; a mismatch between them produces
  XML whose root node name differs from the URL and confuses generated clients.
- **Colliding resource keys replace core resources** (`array_merge`). An unprefixed key like `stores` or
  `products` silently takes over the core endpoint.
- **Webservice input is XML even when output is JSON.**
- **`Output-Format: json`** (lower case) returns XML.
- **PATCH exists on 8.1/9.1 only**; clients written against 9 fail with 405 (code 23) on 1.7.8, and
  `forbidden_method` lists written for 1.7.8 leave PATCH open on newer versions.
- **`WebserviceSpecificManagementInterface` type hints differ** between 1.7.8 and 8.1/9.1 — copy-pasting a
  core implementation from one version is fatal on the other.
- **`setPermissionForAccount()` wipes existing permissions** and ignores resources it does not know at
  that moment.
- **`ajaxDie()` is gone in 9**; `ajaxRender()` does not terminate — forgetting `exit`/`return` lets the
  controller continue into page rendering and appends HTML to the JSON.
- **Maintenance mode turns a JSON endpoint into a 503 HTML page** unless `displayMaintenancePage()` is
  overridden.
- **Guzzle**: v5 on 1.7.8, v7 on 8.1, nothing on 9. Code that type-hints `GuzzleHttp\ClientInterface` or
  calls `$client->get()->json()` (v5) works on exactly one version.
- **`Tools::file_get_contents()` with a POST context mangles JSON bodies** and never reports the HTTP
  status.
- **`index.php` stubs inside `src/ApiPlatform/Resources`** are executed by API Platform's class discovery
  on 9.
- **Unscoped Admin API operations** are reachable with any client's token.
- **Service-container lookups in API code paths**: the webservice and the front office each use a light
  container; a service that resolves in the back office may not exist there ([[symfony-modern]]).

## Tips and tricks

- One module can serve all three versions with a single integration contract by putting the logic in a
  plain service class and exposing it three ways: ObjectModel resource for the legacy webservice, a JSON
  front controller, and (9 only) an API Platform resource whose provider/handler calls the same class.
- Use `schema=synopsis` on a webservice resource to see exactly which fields, formats and required flags
  the engine derived from `$definition` — the quickest way to debug a `$webserviceParameters` array.
- Keep webservice field names identical to the `$definition` field names; `getter`-only virtual fields
  need `setter => false` or writes fail validation.
- For read-only reporting resources, list every write method in `forbidden_method`
  (`['POST', 'PUT', 'PATCH', 'DELETE']`) — the extra `PATCH` is ignored by 1.7.8 and needed by 8.1/9.1.
- Generate secrets with `Tools::passwdGen(32)` at install, store them in `Configuration`, show them once
  on the configuration page with a "regenerate" action, and delete them in `uninstall()`.
- When the module's own JS calls its front controller, pass the URL from PHP
  (`Media::addJsDef(['acmeApiUrl' => $link->getModuleLink(...)])`) instead of building it in JS — friendly
  URL and language settings change its shape ([[front-office]]).
- Send `ajax=1` from the module's own JS so the controller takes the `displayAjax*` path and skips page
  assembly; third-party callers that cannot add parameters are handled in `postProcess()` with an explicit
  `exit`.
- Wrap the HTTP client behind one module class with a tiny interface (`request($method, $url, $headers,
  $body)`); swapping cURL for Symfony HttpClient later is then a one-file change and tests can fake it.
- A 9-only API resource can reuse a module Grid: `PaginatedList` takes a grid data factory service id, so
  the list endpoint and the back-office list share one query builder.
- Before promising an endpoint to an integrator, test it with the shop in maintenance mode, with the
  module disabled, over plain HTTP, and with a wrong secret — the four cases where the core answers
  instead of the module.

## Sources

- https://devdocs.prestashop-project.org/9/webservice/ and https://devdocs.prestashop-project.org/9/modules/concepts/webservice/ — legacy webservice usage and the module resource example (compared with source; the endpoint-name statement differs) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/admin-api/ (index, how-to-use, oauth, authorization server, resource server, multi-shop, contribute-to-core-api) — Admin API enable state, token request, scopes, multistore parameters, CQRS operation mapping — accessed 2026-12-23
- https://build.prestashop-project.org/news/2025/breaking-change-guzzle-removal-v9/ — Guzzle removal in 9, recommended HTTP clients, statement on bundling Guzzle — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4: `composer.lock`, `webservice/dispatcher.php`, `admin-api/index.php`, `app/config/admin-api/*`) — dependency versions, dispatcher behaviour, API kernel configuration — accessed 2026-12-23
- https://github.com/PrestaShop/ps_apiresources — real CQRS resource definitions and service declarations — accessed 2026-12-23
- https://github.com/PrestaShop/example-modules (`api_module`) — provider/processor style module resource — accessed 2026-12-23
- https://github.com/api-platform/core (v3.4.17, `ReflectionClassRecursiveIterator`) — resource discovery requires every PHP file in mapped paths — accessed 2026-12-23
- https://github.com/PrestaShopCorp/ps_checkout (as bundled with the releases) — webhook front controller pattern — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
