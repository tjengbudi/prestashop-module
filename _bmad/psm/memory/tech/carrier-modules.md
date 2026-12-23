# Carrier / shipping modules (1.7.8 / 8.1 / 9.1)

How to build a shipping module that runs unchanged on PrestaShop 1.7.8, 8.1 and 9.1: which carrier
flags make core call which method, creating carriers at install, surviving carrier edits
(`id_reference`), checkout integration (extra content, pickup points, step validation), live rates,
tracking and labels, and what 9.x changed. Neighbours: payment side (incl. the payment × carrier
matrix) → [[payment-modules]]; cart totals, cart rules, taxes → [[orders-cart-pricing]]; hook
mechanics → [[hooks-reference]]; theme markup → [[theme-integration]]; cron/webhooks →
[[cron-cli-integrations]].

Evidence tags: `[core]` = read in the three source trees, `[native]` = seen in a native module,
`[docs]` = documentation only.

---

## 1. The four flags that decide everything

A carrier row (`classes/Carrier.php`, table `carrier`) carries four module-related fields `[core]`:

| Field | Effect in core |
|---|---|
| `is_module` | Carrier belongs to a module: `displayCarrierExtraContent` and `actionValidateStepComplete` are executed for it. Also a **filter**: see below. |
| `external_module_name` | Module technical name used for those hooks and for the price call. |
| `shipping_external` | Core asks the module for the price (`Cart::getPackageShippingCostFromModule`). `false` → core prices from ranges alone. |
| `need_range` | With `shipping_external`: `true` → core computes the range price first and passes it to the module; `false` → module gets no core price. |

### Which method is called `[core]` (`Cart::getPackageShippingCostFromModule`, same on all three)

```
shipping_external = 0                      → module never called for the price
shipping_external = 1, need_range = 0      → $module->getOrderShippingCostExternal($cart)
shipping_external = 1, need_range = 1      → $module->getPackageShippingCost($cart, $shipping_cost, $products)   if the method exists
                                             else $module->getOrderShippingCost($cart, $shipping_cost)
```

- `$params` is the **`Cart` object**, not an array.
- `$shipping_cost` = range price for the zone + handling fee (`PS_SHIPPING_HANDLING` when the carrier
  has `shipping_handling`) + per-product `additional_shipping_cost`, already converted to the cart
  currency. `$products` = the package's physical products.
- Return a **tax-excluded amount in the cart's currency**; core then applies the carrier tax
  (`$carrier->getTaxesRate($address)`) when it needs the tax-included figure, and rounds. Return
  `false` to make the carrier unavailable for this cart.
- If `Module::getInstanceByName($carrier->external_module_name)` does not load, the price is `false`
  and the carrier disappears.

### The filter nobody documents `[core]`

The checkout list comes from `Carrier::getCarriersForOrder()`, which calls `Carrier::getCarriers(...,
Carrier::PS_CARRIERS_AND_CARRIER_MODULES_NEED_RANGE)` → SQL `(c.is_module = 0 OR c.need_range = 1)`.
Identical on 1.7.8, 8.1 and 9.1. Consequences:

- A carrier with **`is_module = 1` and `need_range = 0` never appears in the checkout.**
- A `need_range = 1` carrier must have **at least one range with a `delivery` row for the customer's
  zone** (`getMaxDeliveryPriceByWeight/Price($id_zone) === false` removes it before the module is
  asked), unless the carrier is `is_free`.
- `getOrderShippingCostExternal()` is therefore only reachable for a carrier with
  `shipping_external = 1`, `need_range = 0` **and `is_module = 0`** — which in turn gets no
  extra-content/step-validation hooks.

Practical combinations:

| Goal | `is_module` | `shipping_external` | `need_range` | Ranges |
|---|---|---|---|---|
| Module computes the price (live rates, own tables) and uses checkout hooks | 1 | 1 | 1 | one catch-all range per zone, price 0 |
| Merchant prices with BO ranges, module only adds pickup points / labels | 1 | 0 | 1 | merchant's ranges `[native: psshipping]` |
| Price fully external, no checkout hooks needed | 0 | 1 | 0 | none |

`CarrierModule` (`classes/module/CarrierModule.php`) is an abstract `Module` declaring
`getOrderShippingCost($params, $shipping_cost)` and `getOrderShippingCostExternal($params)` — both
must be implemented even if one is unused. Extending it is only required when `shipping_external = 1`;
psshipping extends plain `Module` `[native]`.

### `$this->id_carrier`

Core sets it right before the price call **only if the property exists**
(`property_exists($module, 'id_carrier')`). `CarrierModule` declares `public $id_carrier` on 9.1 only;
on 1.7.8 and 8.1 the parent does not. Always declare it yourself:

```php
class MyCarrier extends CarrierModule
{
    /** @var int|null filled by core before each price call */
    public $id_carrier;
}
```

Without the declaration a module with several carriers cannot tell them apart on 1.7.8/8.1 (and the
value silently stays `null`).

### It is called many times

`Cart::getDeliveryOptionList()` calls `getPackageShippingCost()` twice per carrier and package (with
and without tax), and totals, the cart summary and payment steps ask again. Core memoises per request
(`Cache` key built from cart id, address, carrier, tax flag, country, zone, product ids; plus a static
delivery-option cache), but the module is still hit several times per request and on every
cart/checkout page. Memoise inside the module and cache remote answers (§6).

---

## 2. Creating carriers at install

```php
protected function installCarrier()
{
    $carrier = new Carrier();
    $carrier->name = 'My carrier';                 // 64 chars; no <>{} (and no ;=# before 9)
    $carrier->active = true;
    $carrier->deleted = false;
    $carrier->is_module = true;
    $carrier->external_module_name = $this->name;
    $carrier->shipping_external = true;
    $carrier->need_range = true;
    $carrier->shipping_method = Carrier::SHIPPING_METHOD_WEIGHT; // 1 weight, 2 price, 0 = shop default
    $carrier->range_behavior = 0;                  // 0 = use highest range when out of range, 1 = disable carrier
    $carrier->shipping_handling = false;           // do not add PS_SHIPPING_HANDLING
    $carrier->is_free = false;
    $carrier->url = 'https://track.example.com/?n=@';   // '@' is replaced by the tracking number
    $carrier->grade = 5;                           // 0-9, "speed" used for best-grade sorting
    $carrier->max_width = 0;                       // 0 = unlimited (cm, kg in shop units)
    $carrier->max_height = 0;
    $carrier->max_depth = 0;
    $carrier->max_weight = 0;
    $carrier->delay = [];
    foreach (Language::getLanguages(false) as $lang) {
        $carrier->delay[(int) $lang['id_lang']] = '2-3 days';      // required, every language
    }
    if (!$carrier->add()) {
        return false;
    }

    $groups = [];
    foreach (Group::getGroups((int) Configuration::get('PS_LANG_DEFAULT')) as $group) {
        $groups[] = (int) $group['id_group'];
    }
    $carrier->setGroups($groups);

    $rangeWeight = new RangeWeight();
    $rangeWeight->id_carrier = (int) $carrier->id;
    $rangeWeight->delimiter1 = 0;
    $rangeWeight->delimiter2 = 1000000;
    $rangeWeight->add();
    $rangePrice = new RangePrice();
    $rangePrice->id_carrier = (int) $carrier->id;
    $rangePrice->delimiter1 = 0;
    $rangePrice->delimiter2 = 1000000;
    $rangePrice->add();

    foreach (Zone::getZones(true) as $zone) {
        $carrier->addZone((int) $zone['id_zone']); // also inserts `delivery` rows (price 0) for existing ranges
    }
    $carrier->setTaxRulesGroup((int) Configuration::get('MYCARRIER_TAX_RULES_GROUP'), true); // 0 = no tax

    @copy(dirname(__FILE__) . '/views/img/carrier.jpg', _PS_SHIP_IMG_DIR_ . (int) $carrier->id . '.jpg');

    return Configuration::updateGlobalValue('MYCARRIER_REFERENCE', (int) $carrier->id_reference ?: (int) $carrier->id);
}
```

Facts behind the snippet `[core]`:

- `Carrier::add()` assigns the position, sets **`id_reference = id_carrier`** with a direct SQL
  `UPDATE` (the object property is not refreshed — hence the fallback to `$carrier->id` above), makes
  the first carrier of the shop `PS_CARRIER_DEFAULT`, and inserts `module_carrier` rows for every
  payment module returned by `Module::getPaymentModules()`.
- Ranges and zones create `delivery` rows in both directions: `RangeWeight::add()` /
  `RangePrice::add()` insert price-0 rows for the carrier's existing zones (skipped while
  `PS_INSTALLATION_IN_PROGRESS` is defined), and `Carrier::addZone()` inserts price-0 rows for
  existing ranges. Do one order consistently and never add the same rows by hand as well.
- Create both a weight and a price range: `shipping_method = 0` follows the shop-wide
  `PS_SHIPPING_METHOD`, and a merchant may switch the carrier's billing mode later.
- `delay` is multilang, required, `isGenericName`, 512 chars. `url` must pass `isAbsoluteUrl`.
- Logo: `img/s/<id_carrier>.jpg` (`_PS_SHIP_IMG_DIR_`); the delivery list checks `file_exists` on that
  path. It is keyed by **id**, so it must be copied when the id changes (core's own edit paths do it).
- `setGroups()` — a carrier without groups is invisible to everyone.
- `Carrier::getCarriers()` defaults to `PS_CARRIERS_ONLY` (`is_module = 0`). To list module carriers
  pass `Carrier::ALL_CARRIERS` or `Carrier::CARRIERS_MODULE`.

Uninstall: do not delete the row — orders reference it. Soft-delete instead
(`$carrier->deleted = true; $carrier->update();`), and if it was `PS_CARRIER_DEFAULT` point that
configuration at another active carrier. `Carrier::delete()` itself soft-deletes when the carrier is
used by orders (`isUsed()`).

---

## 3. `id_carrier` changes — store the reference

Historised editing: saving a carrier in the back office may create a **new row with a new
`id_carrier`**, flag the old one `deleted = 1`, and copy ranges, zones, tax group, logo and
`id_reference` (`Carrier::copyCarrierData()`).

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Legacy wizard (`AdminCarrierWizardController`) | every save duplicates | every save duplicates | still present; used when the Symfony page is off |
| Symfony carrier page (`src/Adapter/Carrier/CommandHandler/EditCarrierHandler.php`) | — | — | duplicates **only if the carrier has orders** (`CarrierRepository::getEditableOrNewVersion`), otherwise edits in place |
| Hook `actionCarrierUpdate` | `id_carrier` (old id), `carrier` (new `Carrier`) | same | same params; fired on every edit, so old id may equal new id |

Rules:

1. Persist **`id_reference`**, never `id_carrier`. Resolve the live row with
   `Carrier::getCarrierByReference($idReference)` (returns the newest non-deleted `Carrier` or `false`;
   available on all three).
2. In the price method map `$this->id_carrier` → reference:
   `$ref = (int) (new Carrier((int) $this->id_carrier))->id_reference;` (memoise).
3. Core's own side tables already use the reference: `module_carrier.id_reference`,
   `product_carrier.id_carrier_reference`, and `cart_rule_carrier.id_carrier` (joined on
   `carrier.id_reference` in `CartRule::checkValidity`). Do the same in module tables.
4. Still register `actionCarrierUpdate` when you keep anything keyed by id (per-carrier files, caches,
   an id→service map). Make the handler idempotent and tolerant of `old id === new id`.
5. Old orders keep the **old** `id_carrier` (now `deleted = 1`). `new Carrier($order->id_carrier)`
   still loads; use its `id_reference` to recognise "one of mine".

```php
public function hookActionCarrierUpdate($params)
{
    $new = $params['carrier'];
    if (!Validate::isLoadedObject($new) || $new->external_module_name !== $this->name) {
        return;
    }
    // re-assert flags a merchant edit could have dropped, migrate id-keyed data
    if ((int) $params['id_carrier'] !== (int) $new->id) {
        $this->migrateCarrierData((int) $params['id_carrier'], (int) $new->id);
    }
}
```

psshipping listens to the generic `actionObjectCarrierUpdateAfter` instead, to catch the `active`
toggle from the list, which does not go through the edit form `[native]`.

---

## 4. Restrictions, free shipping, fees, tax

Who removes a carrier before/after the module is asked `[core]` (`Carrier::getAvailableCarrierList`,
`Carrier::getCarriersForOrder`):

1. Product-level carrier selection (`product_carrier`, by reference): if a product lists carriers,
   only those (and only if they serve the zone).
2. Zone (`carrier_zone`, zone active), customer group (`carrier_group`), `active`, not `deleted`.
3. `need_range` carriers: no range for the zone → out; with `range_behavior = 1` also out when the
   cart weight/total is outside every range.
4. Dimensions and weight: a product wider/higher/deeper than `max_width/height/depth` (when > 0), or
   `max_weight` (when > 0) below the product quantity weight **or the whole cart weight** → out
   (`SHIPPING_SIZE_EXCEPTION` / `SHIPPING_WEIGHT_EXCEPTION`).
5. Module price `=== false` → out.
6. 8.1 and 9.1 only: hook `actionFilterDeliveryOptionList` (`delivery_option_list` by reference,
   `cart`) lets any module prune or reorder the final list. Not available on 1.7.8.

Payment × carrier matrix: `module_carrier` (by reference), edited in Payment > Preferences; evaluated
when payment options are listed → [[payment-modules]].

**Global free shipping** (`PS_SHIPPING_FREE_PRICE`, `PS_SHIPPING_FREE_WEIGHT`): when the threshold is
met core does **not** return 0 for an external carrier — it calls the module with `$shipping_cost = 0`
and uses what the module returns `[core]`:

| | 1.7.8 / 8.1 | 9.1 |
|---|---|---|
| Module result in the free-shipping branch | returned as is: **no tax added**, `false` still hides the carrier | tax applied and rounded; `false` is cast to **0** → carrier shown as free |
| Threshold hooks | — | `actionOverrideShippingFreePrice`, `actionOverrideShippingFreeWeight` (values by reference) |

So an external carrier must implement the merchant's free-shipping rule itself (compare the cart with
the two configuration values) and should return `0`, never `false`, in that branch.
`getOrderShippingCostExternal()` receives no core price at all, so it cannot even detect the branch.

**Cart rules.** A free-shipping voucher is applied by the cart calculator on top of the module price;
the delivery list prints "Free" when the carrier is `is_free` or any cart rule has `free_shipping`
without carrier restriction (`DeliveryOptionsFinder::isFreeShipping`). Vouchers restricted to carriers
match by reference.

**Handling fee** is inside `$shipping_cost` (need-range path) when the carrier keeps
`shipping_handling = 1`; if the module returns its own figure, add or ignore the fee deliberately.

**Tax.** Carrier tax group per shop: `carrier_tax_rules_group_shop`, set with
`setTaxRulesGroup($id, $allShops)`. Core multiplies the module's amount by the rate of the tax
address. With `PS_ATCP_SHIPWRAP` (shipping taxed at the products' average rate) core treats the
module's amount as tax-included and derives the pre-tax value.

**Range hooks** (all three): `actionDeliveryPriceByWeight` / `actionDeliveryPriceByPrice`
(`id_carrier`, `total_weight`|`order_total`, `id_zone`) let a module replace a *range* price for any
carrier. 9.1 adds `actionCartGetPackageShippingCost` (`cart`, `id_carrier`, `use_tax`, `product_list`,
`id_zone`, `shippingCost` by reference…) fired after every computation.

---

## 5. Checkout integration

### Hooks of the delivery step `[core]` (`classes/checkout/CheckoutDeliveryStep.php`, `DeliveryOptionsFinder.php` — same on all three)

| Hook | Params | When / notes |
|---|---|---|
| `displayBeforeCarrier`, `displayAfterCarrier` | `cart` | Around the carrier list, every render of the step |
| `displayCarrierExtraContent` | `carrier` = presented array (`id`, `id_reference`, `name`, `delay`, `price`, `logo`, `is_module`, `external_module_name`, …) | Per listed carrier with `is_module = 1`, **only for the owning module**; rendered for every such carrier, not just the selected one |
| `actionCarrierProcess` | `cart` | End of the step's `handleRequest()` — i.e. on **every** request to the order page, including the AJAX carrier selection |
| `actionValidateStepComplete` | `step_name` (`'delivery'`), `request_params`, `completed` (by reference) | Only when the customer clicks Continue and the selected option `is_module`; executed for the owning module only |

```php
public function hookActionValidateStepComplete($params)
{
    if ($params['step_name'] !== 'delivery') {
        return;
    }
    if (!$this->hasPickupPointForCart((int) $this->context->cart->id)) {
        $this->context->controller->errors[] = $this->trans('Please choose a pickup point.', [], 'Modules.Mycarrier.Shop');
        $params['completed'] = false;      // keeps the customer on the delivery step
    }
}
```

`completed` works because the array holds a reference; assigning `$params['completed']` is enough.
Errors pushed to the controller are printed by the theme's `_partials/notifications.tpl`.

### Template and JS contract

| | Classic (1.7.8, 8.1, 9.1) | Hummingbird (9.1) |
|---|---|---|
| Form | `<form id="js-delivery" data-url-update="…ajax=1&action=selectDeliveryOption">` | same id and attribute |
| Option row | `.delivery-option.js-delivery-option` containing `input[name="delivery_option[<id_address>]"]#delivery_option_<id_carrier>` with value `"<id_carrier>,"` | `.delivery-option__item.js-delivery-option`, same input |
| Extra content | `<div class="row carrier-extra-content js-carrier-extra-content">` **sibling after** the option row; inline `display:none` unless selected | `.js-carrier-extra[data-active]` **inside** the option item, wrapping `.js-carrier-extra-content` (only when the hook returned something) |
| Show/hide on change | theme JS: hides all `.carrier-extra-content, .js-carrier-extra-content`, `slideDown()` the one after the option | theme JS toggles the `data-active` attribute |

Shared behaviour (`themes/core.js` `[core]`):

- `$('body').on('change', '#js-delivery input', …)` — **any `<input>` change inside the form**,
  including inputs your extra content adds, POSTs the serialised form to `data-url-update`, replaces
  the cart summary, then emits `prestashop.emit('updatedDeliveryForm', {dataForm, deliveryOption, resp})`.
  `<select>` and `<textarea>` changes do not trigger it.
- `deliveryOption` is the jQuery set of `.delivery-option, .js-delivery-option` ancestors of the
  changed input — empty when the input lives in Classic's sibling extra-content block.
- The response contains only `preview` (cart summary HTML); the carrier list is **not** re-rendered,
  so a price shown in the list does not refresh after your input changes — reload the step or update
  the label yourself.

Because the extra content sits inside the form, its named inputs travel with every AJAX selection and
with the final submit. Persist them server-side in `hookActionCarrierProcess` (read
`Tools::getValue('mycarrier_point')`, validate against your own list, store per cart) and enforce in
`hookActionValidateStepComplete`. Do not rely on the POST alone: the delivery step is marked complete
once and the customer can come back later with a different address.

### Pickup points / time slots pattern

- Store the choice in a module table keyed by `id_cart` (unique) with carrier **reference**, point id
  and a snapshot of the point's address; copy it to an order-keyed table in `hookActionValidateOrder`
  (`$params['cart']`, `$params['order']`) — one row per order when the cart is split.
- Invalidate the stored choice when the delivery address changes (compare a hash of the address or use
  `actionCarrierProcess`); 9.1 also fires `actionUpdateCartAddress` on the cart, not available before.
- Replacing the delivery address with the pickup address makes core documents, taxes and the carrier's
  zone follow the pickup location, but creates addresses in the customer's book and changes tax when
  tax is based on the delivery address. Keeping the customer's address and printing the pickup point
  from the module table (order page, `displayPDFDeliverySlip`, e-mails) is less invasive; choose one
  and state it in the module documentation.
- Map/widget assets: load them on the order page only (`actionFrontControllerSetMedia`, test
  `$this->context->controller->php_self === 'order'`), initialise on DOM ready **and** on
  `updatedDeliveryForm`, and make the script work when the extra-content container is hidden at load.

---

## 6. Live rates from a remote API

- Never let the checkout depend on the API: short connect/read timeouts (2–4 s total), catch
  everything, and on failure return a configured fallback price (or `false` if the merchant prefers to
  hide the carrier) — a slow API multiplied by the call count of §1 freezes the cart page too.
- Cache key = carrier reference + destination (country, postcode, city/district id) + rounded package
  weight/dimensions + cart currency. Do **not** key on cart id alone: the cart changes while the id
  stays. Layers: static array (per request) → `Cache`/module table with a TTL of minutes.
  Hash long keys before handing them to `Cache`.
- The price method runs with whatever address the cart has: before the address step
  `id_address_delivery` is 0 and core falls back to the context country's zone. Return the fallback
  (or `false`) instead of calling the API with an empty destination.
- Weight: `$cart->getTotalWeight($products)` sums `weight_attribute` (or `weight`) × quantity in the
  shop's weight unit (`PS_WEIGHT_UNIT`); products without weight count 0 — apply a merchant-defined
  default/minimum. Dimensions exist per product only (`width`, `height`, `depth`, `PS_DIMENSION_UNIT`);
  there is no core box-packing, so volumetric weight is the module's job.
- Convert an API price quoted in another currency to the cart currency yourself
  (`Tools::convertPriceFull`), and return it tax-excluded.
- Multiple packages: core calls the module once per package with that package's `$products`
  (`getPackageShippingCost` signature) — quote per package, not per cart, when the method is defined.

`Cart::getPackageList()` `[core]`: products are grouped by the set of carriers able to ship them and,
when `PS_SHIP_WHEN_AVAILABLE` is on, by in-stock / out-of-stock; 1.7.8 and 8.1 additionally group by
warehouse under advanced stock management, 9.1 always reports `id_warehouse = 0`. Each package becomes
one order with one `order_carrier` row (see [[payment-modules]] §4).

---

## 7. After the order

### `OrderCarrier` and tracking `[core]`

- `order_carrier` (`classes/order/OrderCarrier.php`): `id_order`, `id_carrier`, `id_order_invoice`,
  `weight`, `shipping_cost_tax_excl`, `shipping_cost_tax_incl`, `tracking_number` (`isTrackingNumber`;
  size 64 declared on 9.1), `date_add`. Created by `validateOrder` — not for virtual carts.
- `orders.shipping_number` is legacy: `$order->shipping_number` is a declared field on 1.7.8 only.
  Portable accessors on all three: `$order->getWsShippingNumber()` / `setWsShippingNumber($n)` and
  `$order->getIdOrderCarrier()`; `$order->getShippingNumber()` exists from 8.1.

Setting a tracking number from code (cron, webhook, label creation):

```php
$orderCarrier = new OrderCarrier((int) $order->getIdOrderCarrier());
if (Validate::isLoadedObject($orderCarrier) && Validate::isTrackingNumber($number)
    && $orderCarrier->tracking_number !== $number) {
    $orderCarrier->tracking_number = pSQL($number);
    if ($orderCarrier->update()) {
        $orderCarrier->sendInTransitEmail($order);   // 'in_transit' template
    }
}
```

- `sendInTransitEmail()` returns `true` **without sending** when the carrier's `url` is empty, builds
  `{followup}` by replacing `@` in the carrier URL, and calls `Mail::Send` with `$die = true`.
- The hook `actionAdminOrdersTrackingNumberUpdate` (`order`, `customer`, `carrier`) is fired only by
  the back-office handler (`UpdateOrderShippingDetailsHandler`) when an employee saves a new, non-empty
  number — not by the snippet above. Use it to push merchant-typed numbers to the carrier API.
- The state e-mails (`shipped` etc.) also receive `{followup}` and `{shipping_number}`
  (`OrderHistory::sendEmail`).
- Changing the carrier of an order in the back office goes through the same handler: it rewrites the
  cart's delivery option and recomputes the order totals (`OrderAmountUpdater`) — the price method runs **in the back
  office** with an employee context. Do not assume a front controller or a customer session there.

### Back-office order page

Symfony page on all three; panels through `displayAdminOrderMain` / `displayAdminOrderSide` (+
`…Bottom`), `displayAdminOrderTabLink` + `displayAdminOrderTabContent`, toolbar button through
`actionGetAdminOrderButtons` — parameters and the `ActionsBarButton` class difference are listed in
[[payment-modules]] §7. psshipping adds a "Print shipping label" button that way and renders its panel
in the tab hooks `[native]`. Generate labels from a module admin controller (token-protected), store
the PDF outside the web root or stream it, and record carrier-side ids in a module table keyed by
`id_order_carrier`.

### Status sync and returns

- Poll or receive webhooks through a module front controller with a secret token; map carrier events
  to order states chosen by the merchant in configuration (never hard-code state ids); change state
  with `OrderHistory::changeIdOrderState()` + `addWithemail()` and skip when the state is unchanged
  ([[payment-modules]] §6). Core hooks to react to merchant-driven changes: `actionOrderStatusUpdate`,
  `actionOrderStatusPostUpdate`.
- 9.1 lets modules answer `Order::hasBeenDelivered()` / `hasBeenShipped()` through the hooks
  `actionOrderHasBeenDelivered` / `actionOrderHasBeenShipped` (`order`); absent on 1.7.8 and 8.1.
- Returns: merchant-side flows are the order-return (`OrderReturn`) and refund features; a return
  label is a module feature — hook `actionProductCancel` / `actionOrderSlipAdd` if a refund must
  trigger carrier actions.

### Address data a carrier needs

- `Address` fields available everywhere: `phone`, `phone_mobile`, `postcode`, `city`, `id_state`,
  `id_country`, `address1`, `address2`, `other`, `dni`, `company`. Which are shown/required depends on
  the country's address format and required-fields settings — a carrier that needs a phone number must
  validate it itself (e.g. in `actionValidateStepComplete`) rather than assume it is present.
- Postcode format is validated per country (`zip_code_format`); states exist only for countries with
  `contains_states`.
- Sub-state levels (district, sub-district, village) have no core field. Options: store a code in a
  module table keyed by `id_address`, injected into the address form through the form hooks
  ([[front-office]]), or resolve it from postcode/city at rate time. Keep the mapping by `id_address`
  **and** re-validate when the address is edited (address edits of used addresses create a new id).

---

## 8. What 9.x changed

Verified in the 9.1.4 tree `[core]`:

- **New Symfony carrier page** (`PrestaShopBundle\Controller\Admin\Improve\Shipping\CarrierController`,
  CQRS commands under `src/Core/Domain/Carrier/Command`: `AddCarrierCommand`, `EditCarrierCommand`,
  `SetCarrierRangesCommand`, `SetCarrierTaxRuleGroupCommand`, …). Routes carry
  `_legacy_feature_flag: carrier`; the legacy wizard remains in the tree for when the flag is off. 8.1
  has only delete/toggle commands. A module should keep creating carriers with the `Carrier`
  ObjectModel — it works on all three and both pages show the result.
- **Edit no longer always changes the id** (§3). Neither the form nor the commands expose `is_module`,
  `external_module_name`, `shipping_external` or `need_range`: the merchant cannot change them there,
  and a carrier created from that page is never a module carrier.
- **`CarrierModule::$id_carrier` is declared** (§1).
- **Free-shipping branch** applies tax and casts `false` to 0; two new threshold hooks (§4).
- **New hooks**: `actionCartGetPackageShippingCost`, `actionOverrideShippingFreePrice`,
  `actionOverrideShippingFreeWeight`, `actionUpdateCartAddress`; `actionFilterDeliveryOptionList`
  dates from 8.x.
- **Warehouses gone from packages**: `id_warehouse` is always 0; no advanced-stock split.
- **Carrier name validation relaxed** (`isCarrierName`: `<>{}` forbidden; 1.7.8/8.1 also forbid `;=#`).
- **`Carrier::getCarrierNameFromShopName()`** exists on 1.7.8 only (removed in 8).
- **Multi-shipment ("improved shipment")**, behind the feature flag
  `FeatureFlagSettings::FEATURE_FLAG_IMPROVED_SHIPMENT` (`improved_shipment`), off by default `[docs]`:
  - New entities/tables `shipment` and `shipment_product` (`PrestaShopBundle\Entity\Shipment`:
    order, carrier, delivery address, shipping cost excl/incl, `tracking_number`, `packed_at`,
    `shipped_at`, `delivered_at`, `cancelled_at`) and a `src/Core/Domain/Shipment` command set (split,
    merge, switch carrier…).
  - `validateOrder` then creates **one order for the whole cart**, one `Shipment` **and** one
    `order_carrier` row per carrier — so `Order::getIdOrderCarrier()` (single value) no longer
    identifies "the" shipment.
  - The checkout uses `src/Adapter/Shipment/DeliveryOptionsProvider.php` instead of
    `DeliveryOptionsFinder`; for an option combining several carriers it calls
    `displayCarrierExtraContent` with `carrier` = the **`Carrier` object** (not the presented array)
    and resolves the module id from the carrier id, so the call may not reach the owning module.
  - Write hooks that accept both shapes (`is_array($params['carrier']) ? $params['carrier']['id'] :
    $params['carrier']->id`) and never assume one carrier per order. Do not build on the feature yet.

---

## 9. Minimal cross-version skeleton

```php
if (!defined('_PS_VERSION_')) {
    exit;
}

class MyCarrier extends CarrierModule
{
    /** @var int|null */
    public $id_carrier;

    /** @var array per-request memo */
    protected static $quotes = [];

    public function __construct()
    {
        $this->name = 'mycarrier';
        $this->tab = 'shipping_logistics';
        $this->version = '1.0.0';
        $this->author = 'Me';
        $this->ps_versions_compliancy = ['min' => '1.7.8.0', 'max' => _PS_VERSION_];
        parent::__construct();
        $this->displayName = $this->trans('My carrier', [], 'Modules.Mycarrier.Admin');
    }

    public function install()
    {
        return parent::install()
            && $this->registerHook('actionCarrierUpdate')
            && $this->registerHook('displayCarrierExtraContent')
            && $this->registerHook('actionCarrierProcess')
            && $this->registerHook('actionValidateStepComplete')
            && $this->registerHook('actionValidateOrder')
            && $this->installCarrier();          // §2
    }

    public function uninstall()
    {
        $carrier = Carrier::getCarrierByReference((int) Configuration::getGlobalValue('MYCARRIER_REFERENCE'));
        if ($carrier) {
            $carrier->deleted = true;
            $carrier->update();
        }

        return parent::uninstall();
    }

    public function getOrderShippingCost($params, $shipping_cost)
    {
        /** @var Cart $cart */
        $cart = $params;
        $carrier = new Carrier((int) $this->id_carrier);
        if ((int) $carrier->id_reference !== (int) Configuration::getGlobalValue('MYCARRIER_REFERENCE')) {
            return false;                         // not one of ours
        }
        if (!$cart->id_address_delivery) {
            return (float) Configuration::get('MYCARRIER_FALLBACK_PRICE');
        }
        $key = md5((int) $cart->id_address_delivery . '|' . (float) $cart->getTotalWeight() . '|' . (int) $cart->id_currency);
        if (!isset(self::$quotes[$key])) {
            try {
                self::$quotes[$key] = $this->quote($cart);   // tax excluded, cart currency, cached remotely
            } catch (Exception $e) {
                self::$quotes[$key] = (float) Configuration::get('MYCARRIER_FALLBACK_PRICE');
            }
        }

        return self::$quotes[$key];
    }

    public function getOrderShippingCostExternal($params)
    {
        return $this->getOrderShippingCost($params, 0);
    }

    public function hookDisplayCarrierExtraContent($params)
    {
        $carrier = $params['carrier'];
        $idCarrier = is_array($carrier) ? (int) $carrier['id'] : (int) $carrier->id;
        $this->smarty->assign(['mycarrier_id_carrier' => $idCarrier]);

        return $this->fetch('module:mycarrier/views/templates/hook/extra_content.tpl');
    }

    public function hookActionCarrierProcess($params)
    {
        // persist Tools::getValue('mycarrier_point') for $params['cart']->id after validating it
    }
}
```

Add `hookActionCarrierUpdate` (§3), `hookActionValidateStepComplete` (§5) and
`hookActionValidateOrder` (copy the cart choice to the order). Keep `quote()` free of
`Context`-dependent code that assumes a front controller: the method also runs in the back office.

---

## Traps

| # | What breaks | Where | Why | Safe pattern |
|---|---|---|---|---|
| 1 | Carrier never listed at checkout | all | `is_module = 1` with `need_range = 0` is filtered out by `getCarriersForOrder()` | `need_range = 1` + catch-all ranges, or `is_module = 0` |
| 2 | Carrier listed in BO but not for the customer | all | No range/`delivery` row for the zone, zone inactive, no `carrier_group` row, or `max_weight` below the cart weight | Create both ranges, add zones after ranges, `setGroups()`, keep `max_*` at 0 unless real limits |
| 3 | `$this->id_carrier` is `null` | 1.7.8, 8.1 | Core only sets it when the property is declared; the parent declares it on 9.1 only | Declare `public $id_carrier;` in the module |
| 4 | Module stops recognising its carrier after a merchant edit | all | New `id_carrier`; stored id is stale | Store `id_reference`; `getCarrierByReference()`; handle `actionCarrierUpdate` |
| 5 | `actionCarrierUpdate` handler migrates onto itself | 9.1 | Edit in place: old id === new id | Compare ids before migrating |
| 6 | Free-shipping threshold ignored, or shipping untaxed above it | all / 1.7.8–8.1 | External carriers are still asked in the free branch; 1.7.8/8.1 skip tax there | Apply the merchant's thresholds in the module; return 0 |
| 7 | Hidden carrier shows up as "Free" | 9.1 | `false` cast to 0 in the free-shipping branch | Same as 6 — never return `false` once the threshold is met unless it must be hidden; then filter with `actionFilterDeliveryOptionList` |
| 8 | Price doubled or wrong currency | all | Module returned tax-included or default-currency amount; core adds tax and assumes cart currency | Return tax-excluded, cart currency |
| 9 | Cart and checkout pages slow | all | Price method called several times per request, each hitting the API | Static memo + persistent cache + timeout + fallback |
| 10 | Every keystroke/radio in the extra content fires an AJAX round trip and `actionCarrierProcess` | all | `core.js` listens to `change` on any `input` in `#js-delivery` | Expect it (cheap, idempotent handler) or use `<select>`/custom elements and save through your own AJAX controller |
| 11 | Extra-content JS works in Classic, not in Hummingbird (or the reverse) | 9.1 | Sibling `.carrier-extra-content` vs nested `.js-carrier-extra[data-active]`; hidden by inline style vs attribute | Scope selectors to your own root element; init on `updatedDeliveryForm`; do not depend on the wrapper |
| 12 | Customer passes the delivery step without choosing a point | all | Step validation only runs on Continue; stored completion survives later changes | Enforce in `actionValidateStepComplete` **and** re-check in `actionValidateOrder`/before payment |
| 13 | `Carrier::getCarriers()` returns no module carriers | all | Default filter `PS_CARRIERS_ONLY` | Pass `Carrier::ALL_CARRIERS` |
| 14 | `$order->shipping_number` empty / dynamic-property notice | 8.1, 9.1 | Field dropped from `Order`; tracking lives in `order_carrier` | `getWsShippingNumber()` / `OrderCarrier` |
| 15 | No "in transit" e-mail | all | Carrier `url` empty → `sendInTransitEmail()` returns `true` silently | Set a tracking URL containing `@` |
| 16 | Tracking pushed by the module does not trigger other modules | all | `actionAdminOrdersTrackingNumberUpdate` only fires from the BO form | Call the hook yourself with the same params if integrations expect it |
| 17 | Carrier name rejected on install | 1.7.8, 8.1 | `;`, `=`, `#` forbidden there | Plain alphanumeric names |
| 18 | Carrier logo lost | all | File is `img/s/<id_carrier>.jpg`, keyed by id | Core edit paths copy it; module-side id migrations must too |
| 19 | Price method fatals in the back office | all | Runs when an employee changes the order's carrier or creates a BO order; no customer cookie | Use the `Cart` argument, never `$this->context->customer`/`cookie` |
| 20 | Payment module hidden for the new carrier | all | `module_carrier` rows are inserted by `Carrier::add()` for the payment modules visible in that context only | After creating a carrier in CLI/front contexts, check Payment > Preferences ([[payment-modules]]) |
| 21 | Logic assumes one `order_carrier` per order | 9.1 (flag on) | Multi-shipment creates several | Iterate `order_carrier` rows by `id_order` |

## Tips and tricks

- Give each service level its own carrier row (own reference, logo, delay) and one
  `external_module_name`; keep a module table `reference → service code`.
- `Carrier::getCarrierByReference()` orders by `id_carrier DESC` among non-deleted rows — it is also the
  quickest way to learn the current id for links and SQL.
- To hide a carrier for reasons core cannot express (postcode list, cart content), return `false` from
  the price method — it is the only hook-free switch that works on all three versions.
- The catch-all ranges also keep the merchant-facing carrier form consistent: an external carrier
  without ranges looks broken in the legacy wizard.
- `grade` (0–9) feeds the "best grade" delivery option and `PS_CARRIER_DEFAULT = -2`; `position`
  feeds the default sort unless `PS_CARRIER_DEFAULT_SORT` is by price.
- `actionCarrierProcess` is a convenient place to drop a stored pickup point when
  `$params['cart']->id_carrier` is no longer one of the module's carriers.
- For a module that only decorates merchant-priced carriers (labels, pickup points), skip
  `CarrierModule` entirely: `is_module = 1`, `need_range = 1`, `shipping_external = 0` `[native: psshipping]`.
- In tests, flush with `$cart->getDeliveryOptionList(null, true)` — the second argument bypasses the
  static cache when asserting prices twice in one process.
- Weight and dimension units are shop settings (`PS_WEIGHT_UNIT`, `PS_DIMENSION_UNIT`); convert before
  calling an API that expects kg/cm.

## Test checklist

- [ ] Fresh install on each version: carrier visible in BO and at checkout for a customer in each zone/group.
- [ ] Edit the carrier in BO (name, delay) with and without existing orders → module still prices it; `actionCarrierUpdate` handled; logo kept.
- [ ] Toggle the carrier off/on from the list; uninstall → carrier soft-deleted, old orders still open.
- [ ] Cart below / above `PS_SHIPPING_FREE_PRICE` and `PS_SHIPPING_FREE_WEIGHT`; with a free-shipping voucher; tax-included vs tax-excluded customer group.
- [ ] Non-default currency: displayed price equals quote converted once.
- [ ] API down / slow: checkout still loads, fallback price or hidden carrier as configured.
- [ ] Guest and logged-in checkout; address changed after choosing a pickup point; back from payment step to delivery step.
- [ ] Classic and Hummingbird (9.1): extra content shows for the selected carrier, hides for others, survives carrier switch.
- [ ] Continue without a pickup point → error shown, step not completed.
- [ ] Product restricted to another carrier; product heavier than `max_weight`; virtual-only cart (no carrier step).
- [ ] Order created: `order_carrier` row has weight and cost; module table copied from cart to order; split cart → one row per order.
- [ ] Tracking number set by module and by employee → e-mail sent once, `{followup}` link correct.
- [ ] Change carrier on an existing order in BO → no fatal, shipping recomputed.
- [ ] Payment methods still offered for the module's carriers ([[payment-modules]] checklist).

## Sources

- https://devdocs.prestashop-project.org/9/modules/carrier/ — purpose of the three price methods, `actionCarrierUpdate` example, "use `id_reference`" — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/hooks/list-of-hooks/actionvalidatestepcomplete/ — hook parameters and origin file — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.1/ — multi-shipment is behind a feature flag, disabled by default, work in progress — accessed 2026-12-23
- Core files read per version: `classes/module/CarrierModule.php`, `classes/Carrier.php`, `classes/Cart.php` (`getPackageShippingCost*`, `getPackageShippingCostFromModule`, `getDeliveryOptionList`, `getPackageList`), `classes/checkout/CheckoutDeliveryStep.php`, `DeliveryOptionsFinder.php`, `CheckoutSession.php`, `classes/CartRule.php`, `classes/range/RangeWeight.php`, `classes/order/OrderCarrier.php`, `classes/order/Order.php`, `controllers/admin/AdminCarrierWizardController.php`, `controllers/front/OrderController.php`, `src/Adapter/Order/CommandHandler/UpdateOrderShippingDetailsHandler.php`, `themes/core.js`, `themes/classic/templates/checkout/_partials/steps/shipping.tpl`, `themes/classic/assets/js/theme.js`; 9.1 only: `src/Adapter/Carrier/**`, `src/Core/Domain/Carrier/**`, `src/Adapter/Shipment/**`, `src/PrestaShopBundle/Entity/Shipment.php`, `themes/hummingbird/templates/checkout/_partials/steps/shipping.tpl`, `themes/hummingbird/src/js/pages/checkout.ts`
- Native module read: psshipping 2.1.3 (hook list, carrier DTO, order buttons)

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
