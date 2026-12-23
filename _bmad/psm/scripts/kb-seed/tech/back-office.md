# Back office — module pages, helpers, tabs, links and admin extension points

Answers how a module builds admin screens that run unchanged on 1.7.8, 8.1 and 9.1: `getContent()`,
the `Helper*` classes, `ModuleAdminController`, tabs and permissions, admin links/tokens/assets, and
injection into core admin pages. Siblings: [[symfony-modern]] (Symfony-native admin code),
[[hooks-reference]], [[translations]], [[security]], [[configuration-context]].

## 1. What renders an admin page on each version

Every version mixes two stacks. What differs is who executes a *legacy* controller and what
`Context::getContext()->controller` is while your code runs.

| Topic | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Legacy admin controller executed by | `Dispatcher` → `Controller::run()` | same | Symfony route matching (`PrestaShopBundle\Routing\LegacyRouterChecker`) + `PrestaShopBundle\Controller\Admin\LegacyController::legacyPageAction()`; `run()` is never called |
| Layout of a legacy page | Smarty `admin-themes/default` (header/footer by `initHeader()`/`initFooter()`/`display()`) | same | Twig `@PrestaShop/Admin/Layout/legacy_layout.html.twig`; only the controller *content* template is fetched from Smarty |
| `context->controller` on a legacy page | your `AdminController` | same | your `AdminController` |
| `context->controller` on a Symfony page | `AdminLegacyLayoutControllerCore` (a real `AdminController`) | same | `PrestaShop\PrestaShop\Core\Context\LegacyControllerContext` (not an `AdminController`) |
| Module configuration page | legacy `AdminModulesController` (`index.php?controller=AdminModules&configure=<m>`) | same | Symfony `ModuleController::configureModuleAction`, route `admin_module_configure_action`, path `/improve/modules/manage/action/configure/{module_name}` |
| Admin token | per controller + employee hash (`Tools::getAdminTokenLite('AdminX')`) | same | one Symfony CSRF token per session for every page; legacy `token=` and `_token=` both accepted |
| `AdminController::l()` / `Helper::l()` | exist | exist (deprecated) | **removed** (fatal) |

`[core]` `classes/controller/Controller.php`, `classes/controller/AdminController.php`,
`src/PrestaShopBundle/Controller/Admin/LegacyController.php` (9.1 only),
`src/Core/Context/LegacyControllerContext.php` (9.1 only),
`src/PrestaShopBundle/Controller/Admin/Improve/ModuleController.php`.

### Legacy vs Symfony matrix of core admin pages

Mechanical result from the three source trees: a legacy class file in `controllers/admin/` and/or
routes carrying `_legacy_controller` in `src/PrestaShopBundle/Resources/config/routing/`.
`S` = Symfony page; `L` = legacy `AdminController` page; `L (S if flag X)` = Symfony routes exist but are
gated by `_legacy_feature_flag: X` and the legacy class is still shipped. The default state of a flag
is install data (`feature_flag` table, column `state`) and was not verifiable from source — read the
table on the target shop instead of assuming.

| Page (legacy controller name) | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Orders list/view/create (`AdminOrders`), invoices, credit slips, delivery slips | S | S | S |
| Customers (`AdminCustomers`), addresses (`AdminAddresses`) | S | S | S |
| Carts (`AdminCarts`) | list L, view S | list L, view S | S |
| Products (`AdminProducts`) | S, product page v1 | S, v1 and v2 both shipped (flag `product_page_v2`) | S, v2 only (legacy class removed) |
| Categories, brands (`AdminManufacturers`), suppliers, attachments, stock | S | S | S |
| Attributes (`AdminAttributesGroups`) | L | L (S if flag `attribute_group`) | S |
| Features (`AdminFeatures`) | L | L | S |
| Cart rules (`AdminCartRules`) | L | L (list S if flag `cart_rule`) | L (S if flag `discount`) |
| Catalog price rules (`AdminSpecificPriceRule`) | L | L (S if flag `catalog_price_rule`) | L (S if flag `catalog_price_rule`) |
| Carriers (`AdminCarriers`) | L | L (list S if flag `carrier`) | L (S if flag `carrier`) |
| Carrier wizard (`AdminCarrierWizard`) | L | L | L |
| Order states (`AdminStatuses`) | list L, forms S | list L (S if flag `order_state`), forms S | S |
| Merchandise returns (`AdminReturn`) | L | L | L (S if flag `merchandise_return`) |
| Customer service (`AdminCustomerThreads`) | L | L (S if flag `customer_threads`) | L (S if flag `customer_threads`) |
| Customer groups (`AdminGroups`), stores (`AdminStores`), tags (`AdminTags`) | L | L | L (S if flag `customer_group` / `store` / `tag`) |
| Countries (`AdminCountries`) | L | L (S if flag `country`) | L (S if flag `country`) |
| States (`AdminStates`) | L | L (S if flag `state`) | S |
| Titles (`AdminGenders`) | L | L (S if flag `title`) | S |
| Tax rules (`AdminTaxRulesGroup`) | L | L (S if flag `tax_rules_group`) | L (S if flag `tax_rules_group`) |
| Zones, taxes, currencies, languages, localization, geolocation | S | S | S |
| Employees, profiles | S | S | S |
| Permissions (`AdminAccess`) | L | L (S if flag `permission`) | L (S if flag `permission`) |
| Translations (`AdminTranslations`) | S; module-classic and e-mail body screens L | same | same |
| CMS pages, SEO & URLs (`AdminMeta`), e-mail, logs, webservice keys, SQL manager, import, backup | S | S | S |
| Payment preferences, shipping preferences, all "Shop parameters"/"Advanced parameters" preference pages | S | S | S |
| Image settings (`AdminImages`), login (`AdminLogin`) | L | L | S |
| Search engines (`AdminSearchEngines`) | L | S | S |
| Module manager | S | S | S |
| Module positions (`AdminModulesPositions`) | S | S | S |
| Dashboard, stats, search settings (`AdminSearchConf`), quick accesses, menus (`AdminTabs`), multistore (`AdminShopGroup`, `AdminShop`, `AdminShopUrl`), PDF (`AdminPdf`), global search | L | L | L |

Consequences for a module:
- Never decide "legacy or Symfony" by version number alone for the flagged rows; a hook that exists only
  in the legacy template (or only in the Twig template) silently stops firing when the merchant flips
  the flag.
- Overrides of legacy core admin controllers/templates do nothing on `S` pages. Use hooks or the Twig
  override in section 10.

## 2. How to build the configuration page (`getContent()`)

`getContent()` returns an HTML string; the core prints it inside the admin layout. Its mere existence
makes the "Configure" button appear.

| Fact | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Caller | `AdminModulesController` (legacy) | same | `ModuleController::configureModuleAction` (Symfony, GET and POST) |
| Canonical URL | `index.php?controller=AdminModules&configure=<m>&token=…` | same | `…/improve/modules/manage/action/configure/<m>?_token=…` |
| Old URL still works | — | — | yes: `LegacyUrlListener` answers a 308 redirect (method and POST body preserved) |
| Access check done by core | `access('edit')` on `AdminModules` **and** `$module->getPermission('configure')` **and** module installed | same | any of read/create/update/delete on `ADMINMODULESSF_`; no per-module `configure` check found in the action |
| `Tools::getValue('configure')` | from `$_GET` | from `$_GET` | works through `Tools::$fallbackParameters` (route attribute `module_name`) |
| `Tools::getValue('action')` when not sent | `false` | `false` | `'configure'` (comes from `_legacy_link: AdminModules:configure`) |
| `$this->context->controller` | `AdminModulesController` | same | `LegacyControllerContext` |
| Assets preloaded | legacy admin set | same | `loadLegacyMedia()` + jQuery plugins `autocomplete`, `fancybox`, `tablefilter` |

`[core]` `controllers/admin/AdminModulesController.php` (1.7.8, 8.1),
`src/PrestaShopBundle/Controller/Admin/Improve/ModuleController.php`,
`src/PrestaShopBundle/Resources/config/routing/admin/improve/modules/_modules.yml`
(`_legacy_link: AdminModules:configure` is commented out on 1.7.8/8.1, active on 9.1),
`src/PrestaShopBundle/EventListener/` legacy parameter and URL listeners, `classes/Tools.php::getValue`.

Skeleton that behaves the same on all three:

```php
public function getContent()
{
    $output = '';
    if (Tools::isSubmit('submit' . $this->name)) {
        if (!$this->getPermission('configure')) {
            $output .= $this->displayError($this->l('You do not have permission to edit this.'));
        } elseif ($errors = $this->validateSettings()) {   // array of translated strings
            $output .= $this->displayError($errors);
        } else {
            $this->saveSettings();
            Tools::redirectAdmin($this->context->link->getAdminLink(
                'AdminModules', true, [], ['configure' => $this->name, 'conf' => 6]
            ));
        }
    }

    return $output . $this->renderSettingsForm();
}
```

- `Tools::isSubmit($key)` is true when the key (or `key_x` / `key_y`) exists in `$_POST` or `$_GET`;
  it does not read `Tools::$fallbackParameters`. HelperForm always emits a hidden
  `<input name="<submit_action>" value="1">`, so `isSubmit($helper->submit_action)` is true whichever
  button was pressed — distinguish buttons by their own `name`.
- Messages: `displayConfirmation($string)`, `displayError($stringOrArray)`, `displayWarning($stringOrArray)`,
  `displayInformation($stringOrArray)` on all three (`classes/module/Module.php`). They print the text
  **raw** — escape anything that came from the request. `displayConfirmation()` takes a string only.
- Redirect after POST: `conf=<n>` shows a core message on all three (legacy: `AdminController::$_conf`;
  9.1: `LegacySessionAlert`). Useful ids, identical text on all three: `3` creation, `4` "Successful
  update", `6` "The settings have been successfully updated.", `1` deletion, `18` "Successful upload.".
  `Tools::redirectAdmin($url)` sends `Location` and exits.
- Token: the core has already validated the page token before `getContent()` runs (legacy
  `checkToken`, 9.1 Symfony token listener). A form whose `action` lacks a valid token lands on the
  "invalid token" page — always build the action from `getAdminLink()` or `$helper->currentIndex` +
  `$helper->token`.
- Permission: on 9.1 a read-only profile reaches `getContent()` and can POST to it. Guard every write
  with `$this->getPermission('configure')` (`Module::getPermission($variable, $employee = null)`,
  values `view|configure|uninstall`, all three).
- AJAX from the configuration page: there is no `ajaxProcess…` dispatch you can rely on across versions
  (the legacy branch `AdminModules&configure=…&ajax=1&action=x` → `$module->ajaxProcessX()` lives in
  `AdminController::postProcess()` and needs a legacy `AdminModules` controller, which 9.1 no longer
  ships). Handle it at the top of `getContent()` (`if (Tools::getValue('ajax') && Tools::getValue('action') === 'x') { …; exit; }`)
  or, better, use a hidden `ModuleAdminController` (section 6).

## 3. How to use HelperForm

`HelperForm` renders `admin-themes/default/template/helpers/form/form.tpl` (Bootstrap 3 markup). The
class is practically identical on the three versions; the template differs in small ways listed below.

```php
protected function renderSettingsForm()
{
    $helper = new HelperForm();
    $helper->module = $this;
    $helper->name_controller = $this->name;
    $helper->table = $this->table;                 // only used for the form id / default button names
    $helper->identifier = $this->identifier;
    $helper->submit_action = 'submit' . $this->name;
    $helper->token = Tools::getAdminTokenLite('AdminModules');
    $helper->currentIndex = $this->context->link->getAdminLink(
        'AdminModules', false, [], ['configure' => $this->name]
    );
    $helper->default_form_language = (int) $this->context->language->id;
    $helper->allow_employee_form_lang = (int) Configuration::get('PS_BO_ALLOW_EMPLOYEE_FORM_LANG');
    $helper->tpl_vars = [
        'fields_value' => $this->getSettingsValues(),
        'languages' => $this->context->controller->getLanguages(),
        'id_language' => (int) $this->context->language->id,
    ];

    return $helper->generateForm([$this->getSettingsFormDefinition()]);
}
```

- The form tag is `<form action="{$current}&token={$token}" method="post" enctype="multipart/form-data" novalidate>`.
  Because of `novalidate`, `required => true` only adds the red asterisk and an HTML attribute; nothing
  is validated in the browser or on the server. Validate in PHP.
- `getLanguages()` exists on `AdminController` and on 9.1's `LegacyControllerContext`; it returns
  `Language::getLanguages(false)` rows with an added `is_default`. The template needs `id_lang`,
  `iso_code`, `name`, `is_default` per language.
- `generateForm()` takes a list of `['form' => […]]` fieldsets; all of them are rendered inside **one**
  `<form>`. For independent forms on one page create one `HelperForm` per form with distinct
  `submit_action` values and concatenate the HTML.

### Fieldset keys

```php
['form' => [
    'legend' => ['title' => $this->l('Settings'), 'icon' => 'icon-cogs'],
    'description' => $this->l('Shown as an info alert above the fields.'),   // also: 'warning', 'success', 'error'
    'tabs' => ['general' => $this->l('General'), 'advanced' => $this->l('Advanced')],
    'input' => [ /* fields, each may carry 'tab' => 'general' */ ],
    'submit' => ['title' => $this->l('Save'), 'name' => 'submitMymoduleMain'],  // 'class', 'icon', 'id', 'stay' => true
    'buttons' => [['title' => $this->l('Test'), 'name' => 'submitMymoduleTest', 'type' => 'submit',
                   'class' => 'btn btn-default pull-right', 'icon' => 'process-icon-refresh']],
]]
```

`buttons[]` accepts `title, href, class, icon, js, type, name, id`; with `href` it renders a link.
`submit.stay => true` renders a second button named `<name>AndStay`. `reset` (`title, class, icon, id`)
renders a reset button. A cancel button appears when `$helper->show_cancel_button = true`
(`$helper->back_url`).

### Field types and their options

Keys common to most types: `type`, `name`, `label` (printed **unescaped**), `desc` (unescaped; string,
or array of strings / `['id' =>, 'text' =>]`), `hint` (tooltip, escaped), `required`, `disabled`,
`readonly`, `class`, `col` (Bootstrap column width of the field, default 8; label is `col-lg-4`),
`form_group_class`, `prefix`, `suffix`, `maxlength`, `maxchar` (live counter), `size`, `placeholder`,
`id`, `tab`, `lang`, `autocomplete => false`, `condition` (falsy ⇒ the field is dropped by `generate()`).

| `type` | Specific options | Value expected in `fields_value` |
|---|---|---|
| `text` | `lang`, `prefix`/`suffix`, `maxchar`, `string_format` | scalar, or `[id_lang => v]` when `lang` |
| `textarea` | `lang`, `autoload_rte => true` (TinyMCE, CSS classes `rte autoload_rte`), `rows` / `cols` (non-lang only), `maxchar` | same as text |
| `switch` | `values => [['id' => 'active_on', 'value' => 1, 'label' => …], ['id' => 'active_off', 'value' => 0, …]]`; omitted ⇒ core fills Yes/No | scalar, compared loosely with `value` |
| `select` | `options => ['query' => $rows, 'id' => 'key', 'name' => 'labelKey']`, `options.default => ['value' =>, 'label' =>]`, `options.optiongroup` + `options.options`, `multiple => true`, `onchange`, `empty_message` | scalar; with `multiple` the input name becomes `NAME[]` and the value key is **`NAME[]`** holding an array |
| `radio` | `values => [['id' =>, 'value' =>, 'label' =>, 'p' =>, 'disabled' =>]]` | scalar |
| `checkbox` | `values => ['query' => $rows, 'id' => 'key', 'name' => 'labelKey']`, optional per-row `val`; `expand` | one key per box: **`NAME_<id>`** truthy ⇒ checked |
| `color` | — (loads jQuery plugin `colorpicker`) | `#rrggbb` |
| `date` / `datetime` | — (jQuery UI datepicker / timepicker addon; format `yy-mm-dd`) | `Y-m-d` / `Y-m-d H:i:s` |
| `file` | uploader options `multiple, ajax, url, max_files, files`, legacy `image` (HTML of a thumbnail), `size`, `delete_url`, `file` (download URL), `thumb`, `title` | none (never pre-filled) |
| `categories` | `tree => ['id' => 'uniq' (required), 'title', 'selected_categories' => [ids], 'disabled_categories', 'root_category', 'use_search', 'use_checkbox', 'set_data']` | taken from `tree.selected_categories`; only the first `categories` field of a form is rendered |
| `password` | — | always rendered empty; treat an empty POST as "unchanged" |
| `hidden` | — | scalar |
| `html` | `html_content` (raw HTML; falls back to `name`) | none |
| `free` | — | raw HTML string in `fields_value[name]` (printed unescaped) |
| `group` | `values` = customer groups rows | `groupBox_<id>` |
| `shop` / `asso_shop` | multistore only; removed from the form on a single-shop install | — |
| `tags`, `swap`, `birthday`, `textbutton`, `categories_select` | exist in the template on all three; rarely needed | — |
| `change-password` | template block exists on 1.7.8 only (removed in 8.x) — do not use | — |

`[core]` `classes/helper/HelperForm.php`, `admin-themes/default/template/helpers/form/form.tpl`
(987 / 831 / 808 lines on 1.7.8 / 8.1 / 9.1).

### Multilang fields and saving them

A field with `'lang' => true` renders one input per language named `NAME_<id_lang>` and needs
`fields_value['NAME']` as an array keyed by language id — one entry for **every** installed language
(the template indexes the array with each language id).

```php
// read
$values = [];
foreach (Language::getLanguages(false) as $lang) {
    $values[(int) $lang['id_lang']] = Configuration::get('MYMOD_TITLE', (int) $lang['id_lang']);
}
// save: one call, array keyed by id_lang; third argument true keeps HTML (purified)
$title = [];
foreach (Language::getLanguages(false) as $lang) {
    $title[(int) $lang['id_lang']] = (string) Tools::getValue('MYMOD_TITLE_' . (int) $lang['id_lang']);
}
Configuration::updateValue('MYMOD_TITLE', $title, true);
```

- Without the third argument `Configuration::updateValue()` strips tags (`pSQL`) — rich text from
  `autoload_rte` must be saved with `$html = true`.
- The language switcher button only shows when more than one language is installed; test with two.

### File upload from HelperForm

```php
if (isset($_FILES['MYMOD_LOGO']) && !empty($_FILES['MYMOD_LOGO']['tmp_name'])) {
    $error = ImageManager::validateUpload($_FILES['MYMOD_LOGO'], Tools::getMaxUploadSize());
    if ($error) {
        return [$error];
    }
    $ext = strtolower(pathinfo($_FILES['MYMOD_LOGO']['name'], PATHINFO_EXTENSION));
    $name = 'logo-' . md5(uniqid('', true)) . '.' . $ext;      // never keep the client file name
    if (!move_uploaded_file($_FILES['MYMOD_LOGO']['tmp_name'], _PS_MODULE_DIR_ . $this->name . '/views/img/' . $name)) {
        return [$this->l('Upload failed.')];
    }
    Configuration::updateValue('MYMOD_LOGO', $name);
}
```

`ImageManager::validateUpload($file, $maxFileSize = 0, $types = null, $mimeTypeList = null)` and
`Tools::getMaxUploadSize()` exist on all three. For non-image files validate extension and MIME yourself
(see [[security]]). Show the current file with the field's `image` option (an `<img>` HTML string) or a
`desc`.

### Template differences that change rendering

| Detail | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Radio `label`, array-option `select` names | unescaped | unescaped | escaped (`|escape`) — HTML in labels shows as text |
| Default submit button class | `btn btn-default pull-right` | `btn btn-default pull-right` | `btn btn-primary pull-right` |
| `select` CSS class | `fixed-width-xl` | `fixed-width-xl` | `col-12` (full width of its column — set `col` to keep it narrow) |
| `date`/`datetime` `autocomplete="off"` | no | yes | yes |
| `submit.value` key | ignored | supported | supported |

### Overriding a helper template from a module

`Helper::createTemplate()` looks first in the module (identical on all three):
`modules/<m>/views/templates/admin/_configure/helpers/form/form.tpl` when `$helper->module` is set
(configuration page), or `modules/<m>/views/templates/admin/<override_folder>helpers/form/form.tpl`
inside a `ModuleAdminController`. Start the file with
`{extends file="helpers/form/form.tpl"}` and override a block (`input`, `label`, `field`, `footer`,
`script`, `legend`, `input_row`, `other_input` …) — custom input types go in `{block name="input"}`
with `{$smarty.block.parent}` as the fallback.

## 4. How to use HelperList

Inside a `ModuleAdminController` you rarely touch `HelperList` directly (section 6). On a configuration
page:

```php
$helper = new HelperList();
$helper->module = $this;
$helper->shopLinkType = '';
$helper->simple_header = true;              // no filters, no pagination, no sorting
$helper->identifier = 'id_mymodule_item';
$helper->table = 'mymodule_item';
$helper->title = $this->l('Items');
$helper->actions = ['edit', 'delete'];
$helper->token = Tools::getAdminTokenLite('AdminModules');
$helper->currentIndex = $this->context->link->getAdminLink('AdminModules', false, [], ['configure' => $this->name]);
$helper->listTotal = count($rows);
$html = $helper->generateList($rows, [
    'id_mymodule_item' => ['title' => 'ID', 'class' => 'fixed-width-xs', 'align' => 'center'],
    'name' => ['title' => $this->l('Name')],
    'active' => ['title' => $this->l('Enabled'), 'active' => 'status', 'type' => 'bool', 'align' => 'center'],
    'price' => ['title' => $this->l('Price'), 'callback' => 'formatPriceCell', 'callback_object' => $this],
]);
```

- Row links produced by the default action templates: edit → `currentIndex&<identifier>=<id>&update<table>&token=…`,
  delete → `…&delete<table>`, view → `…&view<table>`, status toggle → `…&<active><table>` (here
  `statusmymodule_item`). Detect them with `Tools::isSubmit('update' . $table)` etc.
- Column keys: `title`, `type` (`text|bool|date|datetime|select|price|decimal|percent|float|editable`),
  `align`, `class`, `width`, `prefix`, `suffix`, `maxlength`, `filter_key` (`a!name` style alias),
  `search => false`, `orderby => false`, `list` (options of a `select` filter), `callback` (+
  `callback_object`; called as `callback($value, $row)`), `active` (status toggle; `ajax => true` for
  an AJAX toggle), `activeVisu`, `position`, `image` (+ `image_id`), `icon`, `color`,
  `badge_success|badge_warning|badge_danger`, `hint`, `havingFilter`, `remove_onclick`.
- Escaping: the default cell path is escaped; cells produced by `callback`, `active`, `image`, `float`
  are printed raw — escape inside the callback.
- Custom row action: add `'myaction'` to `$helper->actions` and implement
  `display<Myaction>Link($token, $id, $name = null)`; lookup order is `context->controller`, then
  `$helper->module`, then the helper itself.
- State parameters (when `simple_header` is false): pagination `submitFilter<list_id>` (page) and
  `<list_id>_pagination` (page size; choices 20/50/100/300/1000, default 50), filters
  `<list_id>Filter_<key>`, sort `<list_id>Orderby` / `<list_id>Orderway`, reset
  `submitReset<list_id>`, bulk `submitBulk<action><table>` with ids in `<table>Box[]`. `HelperList`
  only renders the controls; on a configuration page **you** must apply them to your SQL.
  `AdminController::getList()` does it for you in a controller.
- Position drag and drop: order the list by a column declared with `'position' => 'position'`, set
  `$helper->position_identifier`, `$helper->orderBy = 'position'`, `$helper->orderWay = 'ASC'`; the
  template then loads `jquery.tablednd.js` + `js/admin/dnd.js`. The table element id is
  `table-<table_id or table>`, rows get id `tr_<group>_<id>_<position>`. On drop, `dnd.js` posts the
  serialized rows plus `action=updatePositions&id=…&way=…&ajax=1` to the page's **JS globals**
  `currentIndex` + `&token=` + `token` (not to `$helper->currentIndex`). In a controller that reaches
  `ajaxProcessUpdatePositions()`, which is yours to implement; the non-AJAX arrows call
  `processPosition()` → `$object->updatePosition($way, $position)`. A table id containing `module-`
  (`$helper->table_id = 'module-<name>'`) posts `updatePositions=true&configure=<name>` instead, i.e.
  back into `getContent()` on 1.7.8/8.1 where the global `currentIndex` is the legacy `AdminModules`
  URL; on 9.1 that URL only works through the legacy-URL redirect (not runtime-tested) — host sortable
  lists in a module controller.
- Template hooks around every list: `displayAdminListBefore`, `displayAdminListAfter`.

`[core]` `classes/helper/HelperList.php`, `admin-themes/default/template/helpers/list/*.tpl`.

## 5. HelperOptions, HelperView, HelperKpi

- **Options** (settings stored in `Configuration`) are easiest through a controller: declare
  `$this->fields_options = ['general' => ['title' => …, 'icon' => 'icon-cogs', 'fields' => [KEY => […]], 'submit' => ['title' => …]]]`.
  Field keys: `title`, `type` (`text|textarea|bool|select|radio|checkbox|color|price|file|hidden|password|textLang|textareaLang|selectLang`),
  `validation` (a `Validate` method name such as `isUnsignedInt`), `cast` (`intval`, `floatval`),
  `required`, `default`, `identifier` + `list` (select), `desc`, `hint`, `suffix`, `visibility`,
  `no_multishop_checkbox`, `auto_value`. Submit name `submitOptions<table>`;
  `AdminController::processUpdateOptions()` validates and writes each key with
  `Configuration::updateValue()` (lang types as `[id_lang => value]`). A method
  `updateOption<Key>($value)` on the controller replaces the default write for one key;
  `beforeUpdateOptions()` runs first.
- **View**: `renderView()` in a controller sets `$this->tpl_view_vars` and renders
  `views/templates/admin/<tpl_folder>/helpers/view/view.tpl` of the module; standalone:
  `HelperView::generateView()` with `$helper->tpl_vars`.
- **KPI**: `HelperKpi` properties `id, icon, chart, color, title, subtitle, value, data, source, refresh,
  href, tooltip`; group with `HelperKpiRow` (`kpis`, `refresh`); return it from `renderKpis()` in a
  controller. `color` is a CSS class; core controllers use `color1`, `color2`, `color3`.

`[core]` `classes/helper/HelperOptions.php`, `HelperView.php`, `HelperKpi.php`, `HelperKpiRow.php`,
`admin-themes/default/template/helpers/options/options.tpl`.

## 6. How to write a `ModuleAdminController`

### Naming, location, registration (identical on all three)

- File `modules/<m>/controllers/admin/Admin<Name>.php` or `Admin<Name>Controller.php`; class
  `Admin<Name>Controller extends ModuleAdminController`. The dispatcher finds the module through the
  `tab` table: a row with `class_name = 'Admin<Name>'` and `module = '<m>'` **must exist**, otherwise the
  URL resolves to "controller not found"; a tab row without `module` makes the constructor throw
  `Admin tab … is not a module tab`.
- URL: `$this->context->link->getAdminLink('Admin<Name>')` → `index.php?controller=Admin<Name>&token=…`
  on all three (no Symfony route exists for it, so the converter falls back to the legacy URL).
- Templates: `modules/<m>/views/templates/admin/<snake_case_name>/…` (`tpl_folder`), plus the theme
  override `themes/<theme>/modules/<m>/views/templates/admin/`.
- `$this->module` is available after `parent::__construct()`.

### Lifecycle per version

| Step | 1.7.8 / 8.1 (`Controller::run()`) | 9.1 (`LegacyController`) |
|---|---|---|
| Construction + `init()` | in the dispatcher | during **route matching**, before the security firewall listeners of the main request |
| Token / access | `checkAccess()` (token) then `viewAccess()` | Symfony token listener, then an outer role check derived from the **query string only** (`LegacyRouterChecker::getPermission()`): `add<table>` ⇒ CREATE; `update<table>`, `edit<table>`, `status<table>`, `position` ⇒ UPDATE; `delete<table>`, `deleteImage` ⇒ DELETE; otherwise the value of `action=` matched by prefix (`add`/`new`/`generator` ⇒ CREATE, `edit`/`update`/`options`/`status` ⇒ UPDATE, `delete` ⇒ DELETE); everything else, including a POST without those markers, ⇒ READ. Failure = `AccessDeniedHttpException` |
| `setMedia()` | yes | yes (`setMedia(false)`) |
| `postProcess()` | yes, **before** `viewAccess()` is consulted for display | yes; echoed output is buffered and prepended to the response |
| Redirect | `redirect()` (`$this->redirect_after`) | `getRedirectAfter()` → Symfony `RedirectResponse` |
| `initHeader()`, `initFooter()`, `display()` | yes | **never called** — the Twig layout builds header, menu, toolbar |
| `initContent()` | yes | yes; then `createTemplate($this->template)->fetch()` is injected in the Twig layout |
| AJAX (`ajax=1`) | `displayAjax<Action>()` or `displayAjax()` after `postProcess()` | `initContent()`, then `displayAjax<Action>()` / `displayAjax()`, output buffered into a `Response` |
| Hooks `actionDispatcherBefore`, `actionDispatcher`, `actionDispatcherAfter` | fired | fired |

Rules that keep one controller working everywhere:
- Put logic in `postProcess()` / `process<Action>()` / `ajaxProcess<Action>()` / `initContent()` /
  `renderList()` / `renderForm()` / `renderView()`. Never override `run()`, `display()`, `initHeader()`
  or `initFooter()` to do work — on 9.1 that code is dead.
- Do not echo + `exit` from `initContent()` for file downloads; do it from `postProcess()` or a
  `process<Action>()` method, after setting headers yourself.
- `$this->l()` is fatal on 9.1 (method removed from `AdminController`; the `ModuleAdminController::l()`
  override exists only in 8.1). Use `$this->module->l('Text', 'AdminMymoduleItems')` or `$this->trans()`
  — see [[translations]].

### CRUD conventions on an ObjectModel

```php
class AdminMymoduleItemsController extends ModuleAdminController
{
    public function __construct()
    {
        $this->bootstrap = true;
        $this->table = 'mymodule_item';            // without prefix
        $this->className = 'MymoduleItem';         // ObjectModel class, must be loadable
        $this->identifier = 'id_mymodule_item';
        $this->lang = true;                        // table has a _lang sibling
        parent::__construct();

        $this->_defaultOrderBy = 'position';
        $this->position_identifier = 'id_mymodule_item';
        $this->fields_list = [
            'id_mymodule_item' => ['title' => 'ID', 'class' => 'fixed-width-xs'],
            'name' => ['title' => $this->module->l('Name', 'AdminMymoduleItems'), 'filter_key' => 'b!name'],
            'active' => ['title' => $this->module->l('Enabled', 'AdminMymoduleItems'),
                         'active' => 'status', 'type' => 'bool', 'align' => 'center'],
        ];
        $this->addRowAction('edit');
        $this->addRowAction('delete');
        $this->bulk_actions = ['delete' => [
            'text' => $this->module->l('Delete selected', 'AdminMymoduleItems'),
            'confirm' => $this->module->l('Delete selected items?', 'AdminMymoduleItems'),
            'icon' => 'icon-trash',
        ]];
    }

    public function renderForm()
    {
        $this->fields_form = [                     // a single fieldset: no ['form' => …] wrapper here
            'legend' => ['title' => $this->module->l('Item', 'AdminMymoduleItems')],
            'input' => [
                ['type' => 'text', 'name' => 'name', 'label' => $this->module->l('Name', 'AdminMymoduleItems'),
                 'lang' => true, 'required' => true],
                ['type' => 'switch', 'name' => 'active', 'label' => $this->module->l('Enabled', 'AdminMymoduleItems'),
                 'values' => [
                    ['id' => 'active_on', 'value' => 1, 'label' => $this->module->l('Yes', 'AdminMymoduleItems')],
                    ['id' => 'active_off', 'value' => 0, 'label' => $this->module->l('No', 'AdminMymoduleItems')],
                 ]],
            ],
            'submit' => ['title' => $this->module->l('Save', 'AdminMymoduleItems')],
        ];

        return parent::renderForm();
    }
}
```

What the base class does with it (`AdminController::initProcess()` / `postProcess()`, same on all three):

| Request contains | `$this->action` / `display` | Permission checked | Method |
|---|---|---|---|
| nothing | list | `view` | `renderList()` → `getList()` builds SQL from `fields_list`, `_select`, `_join`, `_where`, `_group`, `_having`, `_orderBy` |
| `add<table>` | `new` / `add` | `add` | `renderForm()` |
| `update<table>&<identifier>=N` | `edit` | `edit` | `renderForm()` with `loadObject()` |
| `submitAdd<table>` (also `…AndStay`, `…AndBackToParent`) | `save` | `edit` if id else `add` | `processSave()` → `processAdd()` / `processUpdate()` (`copyFromPost()`, `validateRules()`, `beforeAdd()`, `afterAdd()`, `afterUpdate()`) |
| `delete<table>&<identifier>=N` | `delete` | `delete` | `processDelete()` |
| `status<table>&<identifier>=N` | `status` | `edit` | `processStatus()` → `$object->toggleStatus()` |
| `view<table>&<identifier>=N` | `view` | `view` | `renderView()` |
| `submitBulk<action><table>` + `<table>Box[]` | `bulk<action>` | by action | `processBulk<Action>()` |
| `submitOptions<table>` | `update_options` | `edit` | `processUpdateOptions()` |
| `export<table>` | `export` | `view` | `processExport()` (needs `$this->allow_export = true`) |
| `action=foo` and a method `processFoo()` exists | `foo` | **none** | `processFoo()` |
| `ajax=1&action=foo` | — | **none** by the base class | `ajaxProcessFoo()`, then `displayAjaxFoo()` |

- Custom actions (`processFoo`, `ajaxProcessFoo`) get **no automatic permission check** from
  `AdminController` on 1.7.8/8.1; 9.1's `LegacyController` only guesses a level from the query string.
  Start each with `if (!$this->access('edit')) { … }`.
- Errors go to `$this->errors[]`; with errors present after a save, the form is redisplayed with the
  posted values. `$this->confirmations[]`, `$this->warnings[]`, `$this->informations[]` render on all
  three (9.1 through the Twig layout).
- After a successful save the base class sets `$this->redirect_after = self::$currentIndex . '&conf=3|4&token=' . $this->token`.
- Form hook for other modules: `action<ControllerName>FormModifier` (params `object`, `fields`,
  `fields_value`, `form_vars`); list hooks: `action<ControllerName>ListingFieldsModifier`,
  `action<ControllerName>ListingResultsModifier`.
- Several fieldsets in one controller form: set `$this->multiple_fieldsets = true` and give
  `$this->fields_form` the `[['form' => …], ['form' => …]]` shape.

### AJAX endpoints

```php
public function ajaxProcessSaveOrder()
{
    if (!$this->access('edit')) {
        http_response_code(403);
        $this->ajaxRender(json_encode(['error' => 'forbidden']));
        return;
    }
    header('Content-Type: application/json');
    $this->ajaxRender(json_encode(['ok' => true]));
}
```

Call it with `getAdminLink('AdminMymoduleItems', true, [], ['ajax' => 1, 'action' => 'saveOrder'])`.
`ajaxRender($value)` (protected, `Controller`) exists on all three and echoes; on 9.1 the echo is
captured into the Symfony response. Hooks `actionAdmin<Action>Before/After` and
`action<ControllerClass><Action>Before/After` wrap every `ajaxProcess`/`process` call. On 9.1 the
outer role check reads the **name** of `action=`: an endpoint called `deleteRow`, `updateOrder`,
`addLine`, `newDraft`, `statusToggle`, `editCell`, `optionsSave` or `generatorRun` demands the
DELETE/UPDATE/CREATE role of the tab before your method runs, while on 1.7.8/8.1 nothing is checked —
name actions deliberately and still call `$this->access()` yourself.

### Toolbar and page header buttons

```php
public function initPageHeaderToolbar()
{
    if (empty($this->display)) {
        $this->page_header_toolbar_btn['new_item'] = [
            'href' => self::$currentIndex . '&add' . $this->table . '&token=' . $this->token,
            'desc' => $this->module->l('Add item', 'AdminMymoduleItems'),
            'icon' => 'process-icon-new',
        ];
    }
    parent::initPageHeaderToolbar();
}
```

Works on all three (9.1 passes `page_header_toolbar_btn` to the Twig layout). Other modules can add
buttons to any legacy page with the hook `actionGetAdminToolbarButtons` — fired on 8.1 and 9.1 only.
`$this->toolbar_title`, `$this->meta_title`, `$this->page_header_toolbar_title` set the titles.

## 7. How to register tabs (menu entries and hidden controllers)

Two mechanisms exist on all three versions; pick one per tab.

1. **Declarative** — public property `$tabs` on the module class, processed by
   `PrestaShop\PrestaShop\Adapter\Module\Tab\ModuleTabRegister` on install/enable through the Symfony
   module manager:

```php
public $tabs = [
    [
        'class_name' => 'AdminMymoduleItems',
        'parent_class_name' => 'AdminParentModulesSf',
        'name' => ['en-US' => 'My items', 'id-ID' => 'Item saya'],   // or a plain string
        'visible' => true,
        'icon' => 'extension',
    ],
];
```

   Keys: `class_name` (required), `name` (string, or array keyed by locale, `language_code` or ISO code;
   missing languages take the first value), `visible` (default true → `active`), `parent_class_name`
   (`ParentClassName` is deprecated), `icon` (Material icon name, top-level entries), `route_name`,
   `wording`, `wording_domain`. Visible without parent ⇒ parent `DEFAULT`. Uninstall deletes every tab
   whose `module` column is the module; disable/enable toggles the `enabled` column.
2. **Manual** — in `install()`:

```php
$tab = new Tab();
$tab->class_name = 'AdminMymoduleAjax';
$tab->module = $this->name;
$tab->id_parent = -1;                       // hidden: reachable by URL, not in the menu
$tab->active = 1;
foreach (Language::getLanguages(false) as $lang) {
    $tab->name[(int) $lang['id_lang']] = 'My module AJAX';
}
$ok = (bool) $tab->add();
```

Facts worth knowing (`[core]` `classes/Tab.php`, `src/Adapter/Module/Tab/ModuleTabRegister.php`,
`ModuleTabUnregister.php`):
- **Auto-registration**: after `install()` returns, the register scans `controllers/admin/*Controller.php`
  (file content must match `/Controller\s+extends\s+/i`) and `_legacy_controller` values of
  `config/routes.yml`; every controller that has no tab yet and is not in `$tabs` gets an invisible tab
  (`active = 0`, `id_parent = 0`). So a controller file named `…Controller.php` is reachable even
  without any tab code — and a file named `AdminFoo.php` (no `Controller` suffix) is **not** scanned.
- A tab declared in `$tabs` that already exists (added manually in `install()`) is skipped with a
  logged error `Cannot register tab "X" because it already exists` — harmless but noisy; do not do both.
- When your tab is the first child of a parent that had none, the register clones the parent as
  `<Parent>_MTR` so the parent link keeps working; the clone is removed with your last tab.
- `Tab::add()` creates the four roles `ROLE_MOD_TAB_<CLASSNAME>_{CREATE,READ,UPDATE,DELETE}` and grants
  them to the SuperAdmin profile and to the profile of the employee doing the install. Other profiles
  get nothing until the merchant ticks them in the Permissions page.
- `name` is required for the default language, validated with `isTabName`, max 64 chars on 1.7.8/8.1
  and 128 on 9.1; `class_name` max 64.
- `Tab::getIdFromClassName($className)` is case-insensitive and returns false/0 when missing — check it
  before adding, and in `uninstall()` delete what you added manually
  (`$tab = new Tab((int) Tab::getIdFromClassName('AdminMymoduleAjax')); $tab->delete();`).
- Parent class names seen in native modules on all three versions: `AdminParentModulesSf` (Modules
  menu) and `AdminParentThemes` (Design) `[native]` ps_linklist, blockwishlist, psshipping (9.1).
  Hidden tabs with `id_parent = -1`: `[native]` dashgoals, psgdpr, ps_faviconnotificationbo.
- Translated menu labels: see [[translations]] (tab names are data, stored per language at install).

## 8. How to build admin links and deal with tokens

`Link::getAdminLink($controller, $withToken = true, $sfRouteParams = [], $params = [])` — same
signature on all three (`classes/Link.php`).

- Returns `''` when `_PS_ADMIN_DIR_` is not defined: you cannot build admin URLs from front office,
  webservice or a front cron controller.
- `$sfRouteParams['route'] = 'route_name'` ⇒ that Symfony route is generated directly with the
  remaining `$sfRouteParams` (absolute URL).
- Otherwise the legacy→Symfony converter is tried with `controller + $sfRouteParams + $params`
  (`_legacy_link` and `_legacy_parameters` of the routing files map `id_order` → `orderId`, etc.). If
  no Symfony route matches, a legacy URL is built from **`$params` only** — the third argument is
  dropped. For module controllers and other legacy pages always pass query parameters as the
  **fourth** argument.
- Symfony URLs always carry `_token` (added by the admin router) whatever `$withToken` says; legacy
  URLs get `token=` only when `$withToken` is true.

| Target | Call that works on all three |
|---|---|
| Module configuration page | `getAdminLink('AdminModules', true, [], ['configure' => $this->name])` |
| Own module controller + params | `getAdminLink('AdminMymoduleItems', true, [], ['id_mymodule_item' => 3, 'updatemymodule_item' => 1])` |
| Order view | `getAdminLink('AdminOrders', true, [], ['id_order' => $id, 'vieworder' => 1])` → `/sell/orders/<id>/view` |
| Customer view | `getAdminLink('AdminCustomers', true, [], ['id_customer' => $id, 'viewcustomer' => 1])` |
| Product edit | `getAdminLink('AdminProducts', true, ['id_product' => $id, 'updateproduct' => 1])` — the exception: 1.7.8/8.1 have a hard-coded `AdminProducts` branch that reads only the **third** argument (with the id in the fourth you get the catalogue list); 9.1 merges both arguments |
| From Twig | `{{ getAdminLink('AdminMymoduleItems') }}` (function registered on all three) |
| From Smarty (admin) | assign the URL in PHP; do not hand-build `index.php?controller=…` in templates |

Token facts:
- 1.7.8/8.1: `Tools::getAdminTokenLite('AdminX')` = hash of `AdminX` + tab id + employee id. A token
  for one controller is invalid for another; a controller without a tab row yields a token computed
  with tab id 0 that still matches itself.
- 9.1: `Tools::getAdminToken()`/`getAdminTokenLite()` return the Symfony session token for every
  controller (`classes/Tools.php`); `AdminController::checkToken()` accepts `token` or `_token`.
  Tokens are therefore not constant across sessions — never store an admin URL with its token (in
  configuration, e-mails, cron definitions).
- Back links from a module page to the list of modules: `getAdminLink('AdminModulesSf')` (tab class of
  the module manager; route `admin_module_manage`).

## 9. How to load admin CSS/JS

```php
public function hookActionAdminControllerSetMedia()
{
    $controller = $this->context->controller;
    $isConfigPage = Tools::getValue('configure') === $this->name;       // works on 9.1 via fallback parameters
    $isOwnController = isset($controller->controller_name)
        && strpos((string) $controller->controller_name, 'AdminMymodule') === 0;
    if (!$isConfigPage && !$isOwnController) {
        return;
    }
    $controller->addCSS($this->_path . 'views/css/admin.css');
    $controller->addJS($this->_path . 'views/js/admin.js');
    Media::addJsDef(['mymoduleAjaxUrl' => $this->context->link->getAdminLink('AdminMymoduleAjax')]);
}
```

- `actionAdminControllerSetMedia` (no parameters) fires on every admin page of all three versions —
  legacy pages through `AdminController::setMedia()`, Symfony pages through the layout bridge
  (9.1: `src/PrestaShopBundle/Twig/Component/HeadTag.php`). `displayBackOfficeHeader` also fires
  everywhere and may return raw HTML for `<head>`; prefer the action hook for files.
- Safe API on `context->controller` everywhere: `addCSS()`, `addJS()`, `addJqueryUI()`,
  `addJqueryPlugin()`. `addJquery()` exists on 1.7.8/8.1 and is **removed in 9** (jQuery is always
  loaded anyway — never call it). Properties `php_self`, `controller_name`, `controller_type`,
  `className`, `id`, `token`, `currentIndex`, `table` are **readonly** on 9.1's
  `LegacyControllerContext`: assigning one from a hook throws an `Error` on Symfony pages and on the
  module configuration page.
- `Media::addJsDef()` output is printed in the admin `<head>` on all three.
- Inside a `ModuleAdminController` override `setMedia($isNewTheme = false)` and call the parent first.

| Library | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| jQuery on legacy pages (incl. module config page and module controllers) | 3.5.1 + jquery-migrate 3.1.0 | 3.5.1 + migrate 3.1.0 | 3.7.1 + migrate 3.4.0 |
| Bootstrap JS/CSS on legacy pages | 3.1.1 (default admin theme) | 3.1.1 | 3.1.1 |
| jQuery on Symfony pages (new-theme bundle) | 3.6.0 | 3.6.3 | 3.6.3 |
| Bootstrap on Symfony pages | 4.0.0 | 4.4.1 | 4.6.2 |
| Vue inside core bundles | 2.6.12 | 3.2.45 | 3.5.9 |
| PrestaKit (UI kit) | 1.2.3 | 1.2.6 | 2.0.5 |

`[core]` `classes/controller/AdminController.php::setMedia`, `admin-themes/new-theme/package-lock.json`,
`admin-themes/default/js/vendor/bootstrap.min.js`.

- Legacy pages always preload: jQuery, jQuery UI (slider, datepicker) + timepicker addon, plugins
  `scrollTo`, `alerts`, `chosen`, `autosize`, `fancybox`, `growl` (`$.growl.notice({message: …})`),
  Bootstrap 3 JS, `admin.js`, `tools.js`.
- The compiled Vue/TypeScript bundles of the core are not a library a module can import: versions
  differ per release (table) and components are bundled, not exposed. What is exposed on Symfony pages
  on all three is `window.prestashop.component.initComponents([...])` with a per-version list of
  component names (Grid, TranslatableInput, ChoiceTree, TinyMCEEditor, …) — details in
  [[symfony-modern]]. A module that needs Vue ships its own build.
- Markup written for a legacy page (Bootstrap 3: `panel`, `btn-default`, `col-lg-*`, `icon-*` font
  icons) is unstyled when echoed inside a Symfony page (Bootstrap 4 + Material icons), and vice versa.
  The module configuration page and `ModuleAdminController` pages are always the Bootstrap 3 stack.

## 10. How to extend core admin pages from a legacy-style module

A module without any Symfony code can still inject into Symfony pages: display hooks called from Twig
(`{{ renderhook('hookName', {...}) }}`) execute `hookHookName($params)` and print the returned HTML
unescaped.

| Page | Hooks (parameter) | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| Order view | `displayAdminOrderTop`, `displayAdminOrderSide`, `displayAdminOrderSideBottom`, `displayAdminOrderMain`, `displayAdminOrderMainBottom`, `displayAdminOrder`, `displayAdminOrderTabLink`, `displayAdminOrderTabContent` (`id_order`) | yes | yes | yes |
| Order view toolbar | `actionGetAdminOrderButtons` (`controller`, `id_order`, `actions_bar_buttons_collection`) | yes | yes | yes |
| Order list preview / create page | `displayOrderPreview` (`order_id`), `displayAdminOrderCreateExtraButtons` | yes | yes | yes |
| Customer view | `displayAdminCustomers` (`id_customer`) | yes | yes | yes |
| Product page, module tab | `displayAdminProductsExtra` (`id_product`) | yes | yes (v1 and v2) | yes ("Modules" tab) |
| Product page v1 step hooks | `displayAdminProductsMainStepLeftColumnMiddle`, `…MainStepLeftColumnBottom`, `…MainStepRightColumnBottom`, `…OptionsStepTop`, `…OptionsStepBottom`, `…PriceStepBottom`, `…QuantitiesStepBottom`, `…SeoStepBottom`, `…ShippingStepBottom`, `…CombinationBottom` | yes | only on the v1 page | **no** |
| Any Symfony form | `action<FormName>FormBuilderModifier`, `actionAfterUpdate<FormName>FormHandler`, `actionAfterCreate<FormName>FormHandler` (+ `Before…`) | yes | yes | yes |
| Any Symfony grid | `action<GridId>GridDefinitionModifier`, `…GridQueryBuilderModifier`, `…GridDataModifier` | yes | yes | yes |
| Every admin page | `displayBackOfficeHeader`, `displayBackOfficeTop`, `displayBackOfficeFooter`, `displayAdminAfterHeader`, `displayAdminEndContent`, `displayDashboardToolbarTopMenu`, `displayDashboardTop`, `displayAdminNavBarBeforeEnd` | yes | yes | yes |
| Employee menu | `displayBackOfficeEmployeeMenu` | no | yes | yes |
| Legacy `HelperForm` / `HelperList` pages | `displayAdminForm`, `display<Controller>Form`, `displayAdminListBefore`, `displayAdminListAfter`, `action<Controller>FormModifier`, `action<Controller>ListingFieldsModifier` | yes | yes | yes |

- `displayAdminProductsExtra` is the only product-page display hook that survives on all three. The
  docs for 8 state the step hooks are gone on the new page "from 8.1.0" `[docs]`; on 9.1 only the new
  page exists. Saving data entered in that tab: listen to `actionProductUpdate`/`actionObjectProductUpdateAfter`
  and read your fields with `Tools::getValue()`, or do it properly with
  `actionProductFormBuilderModifier` + `actionAfterUpdateProductFormHandler` ([[symfony-modern]]).
  The fields you print inside `displayAdminProductsExtra` are posted with the product form only if
  they live inside the form and survive its JS serialisation — an own AJAX save button is the robust
  legacy-style choice.
- Form and grid hooks receive Symfony objects (`form_builder`, `definition`, `search_criteria`) but need
  no service configuration in the module; a plain `hookAction…` method works on all three.
- Return HTML built with Smarty (`$this->display(__FILE__, 'views/templates/hook/x.tpl')` or
  `$this->fetch('module:…')`), styled for the host page: order/customer/product pages are Bootstrap 4
  (`card`, `card-header`, `card-body`) on all three versions.

### Overriding a core Twig template from a module

`PrestaShopBundle\Twig\Locator\ModuleTemplateLoader` exists on all three: an **active** module can
shadow `src/PrestaShopBundle/Resources/views/<path>` (Twig namespace `@PrestaShop`) with
`modules/<m>/views/PrestaShop/<path>`, e.g. `views/PrestaShop/Admin/Sell/Order/Order/Blocks/View/…`.
The override is a full replacement of that file, and template paths, variables and block names change
between minor versions, so one override rarely fits 1.7.8, 8.1 and 9.1 at once. Prefer hooks; if you
must override, treat the file as per-version and verify the path in each target tree.

### Flash messages on Symfony pages

There is no cross-version legacy API for Symfony flash messages: the 1.7.8/8.1 core reads them through
the public `session` service, and from 9.0 the services `session` and `session.flash_bag` are no longer
public `[docs]`. A legacy-style module should not depend on them. What does work on all three, on
legacy pages (module controllers) **and** on the module configuration page, is appending to
`$this->context->controller->confirmations[]` / `errors[]` / `warnings[]` / `informations[]` — public
arrays on `AdminController` and on 9.1's `LegacyControllerContext`, rendered by the legacy layout
(9.1: Twig component `LegacySessionAlert`, used by `legacy_layout.html.twig` only). For flash messages
on pure Symfony pages see [[symfony-modern]].

## 11. Employee permissions and profiles

- Each tab owns four roles `ROLE_MOD_TAB_<CLASSNAME>_{CREATE,READ,UPDATE,DELETE}`; each module owns
  `ROLE_MOD_MODULE_<NAME>_{CREATE,READ,UPDATE,DELETE}` (mapped to `Module::getPermission()`:
  `view` → READ, `configure` → UPDATE, `uninstall` → DELETE).
- In a controller: `$this->access('view'|'add'|'edit'|'delete')` (identical on all three;
  `Access::getAuthorizationFromLegacy()` maps `add → CREATE`, `view → READ`, `edit → UPDATE`,
  `delete → DELETE`). `$this->tabAccess` is only a cache array — never read it directly.
- Outside a controller: `Access::isGranted('ROLE_MOD_TAB_ADMINMYMODULEITEMS_UPDATE', (int) $this->context->employee->id_profile)`.
- SuperAdmin (`_PS_ADMIN_PROFILE_`) always passes. New tabs are granted only to SuperAdmin and the
  installing employee's profile — document for merchants that other profiles need the boxes ticked.
- Display hooks on core pages (order, customer, product) run for every employee who can open that
  page; if your block exposes sensitive data or actions, check your own tab/module permission inside
  the hook.
- **Only for multistore-aware modules:** a legacy controller declares where it may be used with
  `$this->multishop_context` (`Shop::CONTEXT_ALL | CONTEXT_GROUP | CONTEXT_SHOP`, default all); on the
  configuration page check `Shop::getContext()` yourself and warn when the page is opened in "All
  shops" if your settings are per shop.

## 12. Notifications, quick access, logging admin actions

- The bell notifications are closed: `Notification::$types = ['order', 'customer_message', 'customer']`
  with no hook on any of the three versions (`classes/Notification.php`). A module cannot add a type
  without overriding; use `displayBackOfficeTop`/`displayAdminAfterHeader` banners or the dashboard
  hooks instead.
- Quick access entries are `QuickAccess` objects (`link` relative admin URL max 255, `new_window`,
  `name` per language max 32). Store the link **without token**; the core tokenizes quick accesses
  when it renders the menu (`QuickAccess::getQuickAccessesWithToken()`).
- Audit trail: `PrestaShopLogger::addLog($message, $severity = 1, $errorCode = null, $objectType = null, $objectId = null, $allowDuplicate = false, $idEmployee = null)`
  on all three; severity 1 info, 2 warning, 3 error, 4 major (9 adds 0 debug). Identical messages are
  de-duplicated unless `$allowDuplicate` is true — pass `true` for audit entries, and pass the employee
  id explicitly when logging from a hook that may also run outside the back office. On 9.1 entries
  below `PS_MIN_LOGGER_LEVEL_IN_DB` are dropped. Visible under Advanced Parameters → Logs.

## Traps

- **`$this->l()` in admin controllers and helpers is fatal on 9.1.** `AdminController::l()` and
  `Helper::l()` were removed; `ModuleAdminController::l()` exists only in 8.1. Code that ran on 1.7.8
  and 8.1 dies with "Call to undefined method" on first page load. Use `$this->module->l('…', '<FileBasename>')`
  or `$this->trans()`.
- **`context->controller` is not an `AdminController` on 9.1 Symfony pages and on the 9.1 configuration
  page.** It has only `addCSS`, `addJS`, `addJqueryUI`, `addJqueryPlugin`, `getLanguages`,
  `getContainer`, `getTwig`, `loadLegacyMedia`, the public arrays (`errors`, `warnings`,
  `informations`, `confirmations`, `css_files`, `js_files`, `page_header_toolbar_btn`) and readonly
  identity properties. Calls such as `$this->context->controller->getTranslator()`, `->access()`,
  `->addJquery()`, `->tpl_view_vars`, or `instanceof AdminController` checks break or silently skip.
- **HelperList callbacks default to `context->controller`.** On a configuration page that object is
  `AdminModulesController` (1.7.8/8.1) or `LegacyControllerContext` (9.1) — neither has your method.
  Always pass `'callback_object' => $this`.
- **`Tools::getValue('action')` is `'configure'` on the 9.1 configuration page** when the request has
  no `action` parameter. A `switch (Tools::getValue('action'))` with a default branch, or
  `if (Tools::getValue('action'))`, behaves differently from 1.7.8/8.1. Test explicit values only.
- **Third vs fourth argument of `getAdminLink()`.** Parameters given as `$sfRouteParams` vanish from the
  URL of any controller that has no Symfony route (all module controllers). Symptom: edit links open
  the list. `AdminProducts` is the reverse on 1.7.8/8.1 (third argument only).
- **String-concatenating `&configure=…` onto `getAdminLink('AdminModules')` works by accident** (the URL
  always has a query string because of the token; on 9.1 it produces the legacy URL and costs a 308
  redirect on every click and form post). It breaks when tokens are disabled for the environment. Pass
  the array instead.
- **Constructor and `init()` of a module admin controller run during routing on 9.1**, before access is
  decided — keep them free of side effects (no writes, no redirects, no output).
- **Work done in `initHeader()`, `initFooter()`, `display()` or `run()` overrides is skipped on 9.1.**
  Typical casualty: assigning Smarty variables for a custom layout in `initHeader()`.
- **`postProcess()` runs even when the employee lacks view permission** (1.7.8/8.1 order of `run()`),
  and custom `action=`/`ajaxProcess` methods are not permission-checked by the base class. An AJAX
  endpoint without `$this->access()` is writable by any logged-in employee who knows the URL and has a
  token for it.
- **9.1 configuration page: no per-module `configure` permission check** was found in the Symfony action
  (source reading of 9.1.4). Guard saves with `$this->getPermission('configure')`.
- **`multiple` select and checkbox naming.** `select` + `multiple` needs `fields_value['NAME[]']`
  (array); checkboxes need one `NAME_<id>` entry each and post `NAME_<id>` — there is no `NAME[]` array
  in `$_POST`. Unchecked boxes post nothing: iterate over the known ids when saving.
- **`switch` posts the string `"0"`/`"1"`; a `disabled` input posts nothing.** A disabled switch saved
  with `(int) Tools::getValue()` silently becomes 0. Skip disabled keys on save.
- **`password` fields are always empty on display.** Saving the posted value unconditionally wipes the
  stored secret every time the form is saved.
- **`desc`, `label`, `html_content`, `free` values, module `display*()` messages and list cells from
  callbacks are printed raw.** Anything derived from the request or the database must be escaped by
  you (`Tools::safeOutput()`, `htmlspecialchars`). 9.1 additionally escapes radio labels and
  array-option select names, so HTML you relied on there shows as text.
- **A `textarea` anywhere in the form loads TinyMCE scripts** (even without `autoload_rte`), and
  `autoload_rte` content saved without `$html = true` loses all tags.
- **Only the first `categories` field of a form renders**, and `tree.id` is mandatory (exception
  otherwise).
- **Feature-flagged pages.** A hook present only in a legacy template (for example on `AdminCarriers`,
  `AdminCartRules`, `AdminStores`, `AdminGroups` in 9.1) stops firing once the merchant enables the
  Symfony version of that page; plan both extension points.
- **Auto-registered tabs.** Any `controllers/admin/*Controller.php` becomes a reachable (hidden)
  controller for every employee whose profile is granted the auto-created roles — the installing
  profile and SuperAdmin. Do not leave experimental controllers in the package.
- **Stored admin URLs.** Tokens are per employee (1.7.8/8.1) or per session (9.1); a URL saved in
  configuration or sent by e-mail lands on the invalid-token page. Store the controller name and
  parameters, build the link at render time.
- **Bootstrap 3 vs 4.** HTML returned by a hook on a Symfony page and the same HTML on a legacy page are
  styled by different frameworks; `panel`/`btn-default`/`icon-cogs` on an order page look broken on all
  three versions.

## Tips and tricks

- One private method `getConfigUrl(array $extra = [])` wrapping
  `getAdminLink('AdminModules', true, [], ['configure' => $this->name] + $extra)` removes every
  version difference of the configuration page (form action, redirects, list links, tab links).
- Put every non-trivial admin interaction (AJAX, uploads, CRUD) in a hidden `ModuleAdminController`
  instead of growing `getContent()`: you get tokens, permissions per role, `ajaxProcess…` dispatch and
  the same behaviour on the three versions. Keep `getContent()` for plain settings.
- Use `conf=<n>` redirects instead of concatenating `displayConfirmation()` after a save: the message
  survives the redirect on all three, and a browser refresh no longer re-posts the form.
- To show validation errors next to preserved input, build `fields_value` from
  `Tools::getValue($key, Configuration::get($key))` — posted values win, stored values are the default.
- `HelperForm` tabs (`'tabs' => [...]` + `'tab' => 'key'` per input) cost nothing and are rendered by
  the stock template on all three. The key `is_bool` found in many copied `switch` definitions is read
  by neither `HelperForm` nor `form.tpl` — drop it.
- For a settings screen with 30+ simple keys, a controller with `$this->fields_options` is less code
  than `HelperForm`: validation (`validation`), casting (`cast`) and saving are done by the core.
- Detect "am I on my own admin page" by `Tools::getValue('configure') === $this->name` (configuration
  page, all three) or by `Tools::getValue('controller')` (set from `$_GET` on legacy URLs and from
  fallback parameters on Symfony routes with `_legacy_controller`).
- In `actionAdminControllerSetMedia`, return early for foreign pages: the hook runs on every admin
  request including AJAX-free Symfony pages.
- `$this->context->controller->confirmations[] = '…'` (and `errors[]`, `warnings[]`,
  `informations[]`) is the one message API shared by module controllers and the configuration page on
  all three versions.
- When a list needs data the ObjectModel table lacks, extend `$this->_select`, `$this->_join` and give
  the column a `filter_key` (`alias!column`) so sorting and filtering keep working; add
  `'havingFilter' => true` for computed columns.
- Tabs are registered on install/enable events only. After changing `$tabs` or adding or renaming a
  controller file during development, uninstall and install the module again: a class renamed on disk
  keeps its old `class_name` row, and the new name has no row (controller not found).
- On 9.1 a module admin controller runs inside a Symfony request (`LegacyController`); when a page
  misbehaves only there, start from the Symfony side — see [[debugging-tooling]].

## Sources

- https://devdocs.prestashop-project.org/9/modules/creation/adding-configuration-page/ — `getContent()` flow, `getAdminLink('AdminModules', false, [], ['configure' => …])`, `Tools::getAdminTokenLite('AdminModules')` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/8/modules/creation/adding-configuration-page/ — 8.x variant using `AdminController::$currentIndex` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.0/ — layout fully handled by Symfony, services no longer public, new product page the only one in 9 — accessed 2026-12-23
- https://devdocs.prestashop-project.org/8/modules/core-updates/8.1/ — new product page introduced in 8.1, Vue 2.6 → 3.2 — accessed 2026-12-23
- https://devdocs.prestashop-project.org/8/modules/sample-modules/extend-product-page/ — product page hooks removed on the new page, `displayAdminProductsExtra` kept, form builder modifiers — accessed 2026-12-23
- Core source (read in the three trees): `classes/helper/Helper*.php`, `classes/controller/{Controller,AdminController,ModuleAdminController}.php`, `classes/{Link,Tools,Tab,Access,Notification,QuickAccess,PrestaShopLogger}.php`, `classes/module/Module.php`, `controllers/admin/*`, `src/Adapter/Module/Tab/*`, `src/PrestaShopBundle/Resources/config/routing/**`, `src/PrestaShopBundle/Controller/Admin/{LegacyController,Improve/ModuleController}.php`, `src/Core/Context/LegacyControllerContext.php`, `src/PrestaShopBundle/Service/Routing/Router.php`, `admin-themes/default/template/helpers/**`, `admin-themes/new-theme/package-lock.json`
- Native modules read for patterns: ps_customtext, ps_categorytree, ps_emailsubscription, ps_imageslider, ps_linklist, dashgoals, psgdpr, psshipping

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
