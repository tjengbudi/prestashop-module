# Orders, cart and pricing from a module (1.7.8 / 8.1 / 9.1)

Answers "how do I read or change a cart, a price, stock, a product, an order or a customer from module code
without breaking one of the three versions". Payment flow details live in [[payment-modules]], shipping cost in
[[carrier-modules]], hook registration mechanics in [[hooks-reference]], the data layer in [[objectmodel-db]],
context building for cron/webhooks in [[cron-cli-integrations]] and [[configuration-context]].

Everything tagged `[core]` was read in `classes/`, `src/` and `config/` of 1.7.8.11, 8.1.6 and 9.1.4. Table
definitions come from `install-dev/data/db_structure.sql` of the same three tags `[schema]`.

---

## 1. Before any price or total: the context decides the answer

Core price code does not take "a cart" as its only input. It reads `Context::getContext()` `[core]`:

| Input | Taken from | Consequence in a webhook / cron / BO action |
|---|---|---|
| Currency | `$context->currency` (`Product::getPriceStatic()`), not `$cart->id_currency` | totals come out in the wrong currency and precision |
| Rounding precision | `$context->getComputingPrecision()` = precision of `$context->currency` | 2 decimals applied to a 0-decimal currency or the reverse |
| Customer group, group reduction, tax display | `$id_customer` argument, else `$context->customer`, else the visitor group | wrong price list |
| Tax address | `$context->cart->{PS_TAX_ADDRESS_TYPE}`, else `$context->country` | wrong tax rate |
| Shop | `$context->shop` | see the multistore note at the end |

`PaymentModule::validateOrder()` rebuilds `cart`, `customer`, `language`, `shop` and `currency` in the context
from the cart before it computes anything (`classes/PaymentModule.php`). Do the same before calling
`getOrderTotal()` outside a normal front request:

```php
$cart = new Cart((int) $idCart);
if (!Validate::isLoadedObject($cart)) {
    return false;
}
$context = Context::getContext();
$context->cart = $cart;
$context->customer = new Customer((int) $cart->id_customer);
$context->currency = new Currency((int) $cart->id_currency);
$context->language = new Language((int) $cart->id_lang);
```

**Trap — 9.1 needs a Symfony container for cart math.** On 9.1 `Cart::newCalculator()`, `Cart::getCartRules()`
and `Cart::addCartRule()` call `(new ContainerFinder(Context::getContext()))->getContainer()` to read feature
flags; with no container reachable it throws `ContainerNotFoundException('Kernel Container is not available')`
(`src/Adapter/ContainerFinder.php`). 1.7.8 and 8.1 have no such call in `Cart`/`CartRule`. A
`ModuleFrontController` or a BO controller always has one; a bare script that only includes
`config/config.inc.php` may not. Put webhooks in a `ModuleFrontController`.

**Trap — computing precision is memoised.** `Context::getComputingPrecision()` caches its first answer in the
protected `priceComputingPrecision` and never recomputes it when you later swap `$context->currency`. Set the
currency *before* the first price call of the request.

---

## 2. Cart

### 2.1 Reading lines: `Cart::getProducts()`

Signature `[core]`: `getProducts($refresh = false, $id_product = false, $id_country = null, $fullInfos = true,
bool $keepOrderPrices = false)`; 9.1 adds a 6th `bool $shouldSplitGiftProductsQuantity = false`. Returns `[]`
for an unsaved cart.

Row keys worth knowing (identical on the three versions unless noted):

| Key | Meaning |
|---|---|
| `id_product`, `id_product_attribute`, `id_customization`, `id_shop` | line identity |
| `cart_quantity` and `quantity` | units of this line in the cart (`quantity` is overwritten with the cart quantity) |
| `stock_quantity`, `quantity_available` | stock of the product/combination |
| `price` = `price_with_reduction_without_tax` | unit price, tax excluded, after specific prices and group reduction |
| `price_wt` = `price_with_reduction` | unit price, tax included, after reductions |
| `price_without_reduction`, `price_without_reduction_without_tax` | unit catalogue price incl. / excl. tax |
| `total`, `total_wt` | line totals excl. / incl. tax, rounded according to `PS_ROUND_TYPE` |
| `rate`, `tax_name` | tax rate (percent) and label added by `Product::getTaxesInformations()` |
| `reduction_applies`, `quantity_discount_applies`, `specific_prices` | whether a specific price hit this line |
| `ecotax`, `weight`, `is_virtual`, `minimal_quantity`, `out_of_stock`, `allow_oosp` | ecotax (combination value wins), weight incl. combination and customization |
| `name`, `reference`, `ean13`, `attributes`, `attributes_small`, `id_image`, `link_rewrite`, `category` | display data in the cart language |
| `is_gift` | `true` on a line created by a gift cart rule |
| `unit_price_tax_excluded`, `unit_price_tax_included` | 8.1 and 9.1 only |

Internal cache `[core]`: results are stored on the **instance** (`$this->_products`). `Cart::update()` (and so
`updateQty()`, which calls it) clears it; a second `new Cart($id)` object has its own empty cache. Pass
`$refresh = true` after you changed `cart_product` by SQL or through another instance. The per-product shortcut
only uses the cache when `$id_product` is a real `int` (`is_int()`), a numeric string triggers a new query.

**Gift lines differ by version.** On 1.7.8/8.1 `Cart::ONLY_PRODUCTS` drops lines flagged `is_gift` from the total;
on 9.1 the default `getProducts()` no longer splits gift quantities, `ONLY_PRODUCTS` includes them and the new
`Cart::ONLY_PRODUCTS_WITHOUT_GIFTS` (9.1 only) excludes them. `getProductsWithSeparatedGifts()` exists on all
three when you need the split list.

### 2.2 Totals: `Cart::getOrderTotal()`

`getOrderTotal($withTaxes = true, $type = Cart::BOTH, $products = null, $id_carrier = null, $use_cache = false,
bool $keepOrderPrices = false)` — same signature on the three versions; `$use_cache` is never read in the body.
The result is `Tools::ps_round()`-ed to the computing precision. `$withTaxes` is forced to `false` when taxes are
disabled (`PS_TAX`).

| Constant | Value | 1.7.8 | 8.1 | 9.1 | Returns |
|---|---|---|---|---|---|
| `Cart::ONLY_PRODUCTS` | 1 | yes | yes | yes | products (gift lines removed on 1.7.8/8.1 only) |
| `Cart::ONLY_DISCOUNTS` | 2 | yes | yes | yes | cart-rule total, positive number; `0` when no cart rule exists in the shop |
| `Cart::BOTH` | 3 | yes | yes | yes | products + shipping + wrapping − discounts: **the amount to charge** |
| `Cart::BOTH_WITHOUT_SHIPPING` | 4 | yes | yes | yes | products + wrapping − discounts (free-shipping rules not processed) |
| `Cart::ONLY_SHIPPING` | 5 | yes | yes | yes | shipping before free-shipping rules; `0` for a virtual cart |
| `Cart::ONLY_WRAPPING` | 6 | yes | yes | yes | gift wrapping |
| `Cart::ONLY_PRODUCTS_WITHOUT_SHIPPING` | 7 | yes (alias of 1) | yes (alias of 1) | **removed** | — |
| `Cart::ONLY_PHYSICAL_PRODUCTS_WITHOUT_SHIPPING` | 8 | yes | yes | yes | products that are not virtual |
| `Cart::ONLY_PRODUCTS_WITHOUT_GIFTS` | 9 | no | no | yes | products minus gift lines |

Any other value throws `Exception('Invalid calculation type: …')`; referencing a missing constant is a PHP
`Error`. Use the integer-safe subset 1–6 and 8 in shared code.

Related helpers `[core]`: `Cart::getTotalCart($id_cart, $use_tax_display, $type)` returns a **formatted price
string**, not a number. `getSummaryDetails($id_lang = null, $refresh = false)` returns an array with `products`,
`gift_products`, `discounts`, `delivery`, `invoice`, `carrier`, `total_products`, `total_products_wt`,
`total_discounts`, `total_discounts_tax_exc`, `total_shipping`, `total_shipping_tax_exc`, `total_wrapping`,
`total_price`, `total_price_without_tax`, `total_tax`, `is_virtual_cart`, `free_ship`; it is heavy (recomputes
every total and fires `actionCartSummary`) — use it for display, not in loops.

### 2.3 Counting

- `$cart->nbProducts()` / `Cart::getNbProducts($id_cart)`: **sum of quantities** (units), cached in a static per
  cart id for the request `[core]`.
- Number of distinct lines: `count($cart->getProducts())`.
- `$cart->hasProducts()`, `$cart->isVirtualCart()` (every line virtual), `$cart->getTotalWeight()`.

### 2.4 Changing quantities: `Cart::updateQty()`

```
updateQty($quantity, $id_product, $id_product_attribute = null, $id_customization = false, $operator = 'up',
          $id_address_delivery = 0, Shop $shop = null, $auto_add_cart_rule = true,
          $skipAvailabilityCheckOutOfStock = false, bool $preserveGiftRemoval = true, bool $useOrderPrices = false)
```

`$quantity` is a **delta** applied with `$operator` `'up'` or `'down'`, not the target quantity.

| Return | Meaning |
|---|---|
| `true` | line inserted or updated; `actionCartSave` fired through `Cart::update()`; auto cart rules re-evaluated |
| `false` | combination does not belong to the product, product not `available_for_order`, catalogue mode on the front, not enough stock while out-of-stock orders are refused, unknown operator, or the insert failed |
| `-1` | new line below the product/combination minimal quantity |
| result of `deleteProduct()` | `$quantity <= 0`, or a `'down'` that reaches zero |

| Behaviour | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Product id cannot be loaded | `die()` | `die()` with a message | `'down'`: line removed and logged; `'up'`: `PrestaShopException` |
| `$id_address_delivery` | stored on the line | stored on the line | ignored, always `0` |
| Hook before the change | `actionCartUpdateQuantityBefore` and deprecated `actionBeforeCartUpdateQty` | `actionCartUpdateQuantityBefore` | `actionCartUpdateQuantityBefore` |

`actionCartUpdateQuantityBefore` payload `[core]`: `cart`, `product` (object), `id_product_attribute`,
`id_customization`, `quantity`, `operator`, `id_address_delivery`, `shop`, `auto_add_cart_rule`. It cannot veto
the change. The cart must be saved (`$cart->id`) before the first `updateQty()`.

### 2.5 Gift wrapping and customization

- Wrapping `[core]`: `$cart->gift` (bool), `$cart->gift_message`, price from the single shop-wide setting
  `PS_GIFT_WRAPPING_PRICE` (tax rules group `PS_GIFT_WRAPPING_TAX_RULES_GROUP`); `getGiftWrappingPrice($with_taxes,
  $id_address)` returns `0` for a cart without real products. There is no per-product or per-cart wrapping price.
- Customization `[core]`: `addTextFieldToProduct($id_product, $index, $type, $text_value,
  $returnCustomizationId = false)`, `getProductCustomization($id_product, $type = null, $not_in_cart = false)`,
  `Product::getAllCustomizedDatas($id_cart, …)`. A customized line is identified by `id_customization` in
  `cart_product` (part of its primary key `[schema]`), so the same product can appear on several lines.

### 2.6 Cart rules

**Reading.** `$cart->getCartRules($filter = CartRule::FILTER_ACTION_ALL, $autoAdd = true)` returns rows of
`cart_rule` plus `obj` (a `CartRule`), `value_real` (tax incl.) and `value_tax_exc`. Filters:
`FILTER_ACTION_ALL` 1, `_SHIPPING` 2, `_REDUCTION` 3, `_GIFT` 4, `_ALL_NOCAP` 5.

**Trap — reading mutates.** With the default `$autoAdd = true`, `getCartRules()` calls
`CartRule::autoAddToCart()` and may insert rows in `cart_cart_rule`. Pass `false` when you only want to look.

**Auto-apply mechanics `[core]`.** `CartRule::autoAddToCart(Context $context = null)` selects active rules whose
`code` is the **empty string**, `quantity > 0` (or `NULL` on 9.1), `NOW() BETWEEN date_from AND date_to`, matching
customer/group/carrier/shop restrictions, then runs `checkValidity()` and adds them in `priority` order.
`CartRule::autoRemoveFromCart()` re-checks every rule in the cart and removes the invalid ones; it returns the
error strings. Both run at the end of every `updateQty()`.

**Creating one programmatically.** Fields of `CartRule` `[core]` (`classes/CartRule.php`):

| Field | Notes |
|---|---|
| `name` (lang, HTML type) | required on 1.7.8/8.1; on 9.1 validated by `defaultLanguageRequiredWhenActive` — always fill the default language |
| `code` | empty = applied automatically; no unique index on the column `[schema]` |
| `id_customer` | `0` = anybody; otherwise only this customer |
| `date_from`, `date_to` | required, `Y-m-d H:i:s` |
| `quantity`, `quantity_per_user` | default `1` / `1`; total uses left and uses per customer; nullable on 9.1 |
| `priority` | default `1`; lower number is evaluated first (auto-add order, and which rule survives when two are not combinable) |
| `partial_use` | default **`1`**: an amount voucher bigger than the order spawns a new voucher for the remainder |
| `minimum_amount`, `minimum_amount_tax`, `minimum_amount_currency`, `minimum_amount_shipping` | threshold and how it is measured |
| `reduction_percent` | 0–100 |
| `reduction_amount`, `reduction_tax` (1 = amount is tax incl.), `reduction_currency` | fixed amount; currency defaults to the shop default in `add()` |
| `reduction_product` | `0` whole order, `> 0` that product, `-1` cheapest product, `-2` selected products |
| `reduction_exclude_special` | skip products already on a specific price |
| `free_shipping`, `gift_product`, `gift_product_attribute` | other actions |
| `country_restriction`, `carrier_restriction`, `group_restriction`, `cart_rule_restriction`, `product_restriction`, `shop_restriction` | flags; the lists live in the tables below |
| `highlight`, `active` | shown in the cart when applicable; enabled |
| `minimum_product_quantity`, `id_cart_rule_type` | 9.1 only |

Restriction tables `[core]` (deleted by `CartRule::delete()`): `cart_rule_country`, `cart_rule_carrier`
(stores the carrier **reference** id), `cart_rule_group`, `cart_rule_shop`, `cart_rule_combination`
(`id_cart_rule_1`, `id_cart_rule_2`), `cart_rule_product_rule_group` → `cart_rule_product_rule` →
`cart_rule_product_rule_value`. A restriction flag set to `1` with an empty list means "nobody qualifies".

**Trap — the feature switch.** `CartRule::isFeatureActive()` reads `PS_CART_RULE_FEATURE_ACTIVE`. Only
`CartRule::add()`/`update()`/`delete()` maintain it. Insert a rule with raw SQL on a shop that never had one and
every cart-rule method silently returns nothing. Always create rules through the ObjectModel.

**Trap — `CartRule::cartRuleExists($code)` returns `false` while the feature flag is off**, even if the code
exists. For uniqueness checks use `CartRule::getIdByCode($code)`.

**Validity.** `checkValidity(Context $context, $alreadyInCart = false, $display_error = true,
$check_carrier = true, $useOrderPrices = false)` `[core]`:

- with `$display_error = true` (default) it returns an **error string on failure and `null` on success** — a
  truthy return means *invalid*;
- with `$display_error = false` it returns a strict `bool`.

It checks active flag, remaining quantity, dates (PHP clock), per-customer use (counts previous orders not in
`PS_OS_ERROR`), group, delivery country, carrier, shop, product restrictions, customer ownership, minimum
amount, combinability and "cart is empty". `Cart::addCartRule($id_cart_rule)` does **not** call it — it only
refuses a rule that does not exist or is already in the cart. 9.1 adds the hook `actionValidateCartRule`
(payload by reference: `isValidatedByModules`, `isValidatedByModulesError`) which can force a verdict; it does
not exist before 9.

**What happens at order time `[core]`** (`PaymentModule::createOrderCartRules()`): each used rule gets
`quantity = max(0, quantity - 1)` unless the order starts in `PS_OS_ERROR`/`PS_OS_CANCELED`; with
`partial_use = 1`, a single-order cart and an amount larger than what was consumed, a copy of the rule is
created for the remainder (code suffixed `-2`, or a 16-character hash when the original had no code; bound to
the customer unless it is a guest; `quantity = 1`; currency of the order) and the `voucher` e-mail is sent.
Cancelling the order later does not give the use back.

### 2.7 Adding an extra fee or a module discount: the honest options

There is no "cart fee" API in any of the three versions. Totals are computed by
`PrestaShop\PrestaShop\Core\Cart\Calculator` and summed in `validateOrder()`; a number you add in a template or
in `actionCartSummary` is not in `Cart::BOTH` and the order is then flagged `PS_OS_ERROR` for amount mismatch.

| Option | Works on | Limits |
|---|---|---|
| Discount → real `CartRule` attached with `addCartRule()` | all | the only supported discount path; shows as a voucher line |
| Per-product price change → `SpecificPrice` (optionally bound to `id_cart` and/or `id_customer`) | all | per product line, not per cart; clear caches (§3.3) |
| Fee → hidden/virtual "fee" product added to the cart, price set with a cart-bound `SpecificPrice` | all | visible as a line, has its own tax rule, customer can try to remove it — re-add in `actionCartSave` with a guard against recursion |
| Fee that depends on shipping → carrier module `getOrderShippingCost()` | all | only when your carrier is selected → [[carrier-modules]] |
| Fee on top of any carrier → hook `actionCartGetPackageShippingCost` (`shippingCost` by reference) | 9.1 only | absent on 1.7.8/8.1 |
| Per-line price → hook `actionProductPriceCalculation` (`price` by reference) | 8.1, 9.1 | absent on 1.7.8; runs inside a static-cached function |
| Payment surcharge shown by the gateway | all | must be charged by the gateway itself; PrestaShop's order total will not contain it |
| Override `Cart::getOrderTotal()` | — | not acceptable in a distributable module → [[distribution-quality]] |

---

## 3. Product prices

### 3.1 `Product::getPriceStatic()` — every argument

Same 18 positional arguments on the three versions `[core]` (`classes/Product.php`); 9.1 types the second as
`bool`.

| # | Argument | Default | Effect |
|---|---|---|---|
| 1 | `$id_product` | — | must be a positive id |
| 2 | `$usetax` | `true` | tax included; forced to `false` when taxes are off or the address has a VAT number outside `VATNUMBER_COUNTRY` with `VATNUMBER_MANAGEMENT` on |
| 3 | `$id_product_attribute` | `null` | `null` → default combination; an id → that combination |
| 4 | `$decimals` | `6` | rounding of the result with `Tools::ps_round()` |
| 5 | `$divisor` | `null` | deprecated, leave `null` |
| 6 | `$only_reduc` | `false` | return the specific-price reduction amount instead of the price |
| 7 | `$usereduc` | `true` | apply the specific price |
| 8 | `$quantity` | `1` | quantity used to pick quantity discounts |
| 9 | `$force_associated_tax` | `false` | unused legacy flag |
| 10 | `$id_customer` | `null` | customer whose default group and customer-specific prices apply; `null` → context customer |
| 11 | `$id_cart` | `null` | enables cart-bound specific prices and "quantity in cart" discounts |
| 12 | `$id_address` | `null` | tax address; `null` → the cart's `PS_TAX_ADDRESS_TYPE` address, else `Address::initialize()` |
| 13 | `&$specific_price_output` | `null` | receives the specific-price row that was applied (array) or a falsy value |
| 14 | `$with_ecotax` | `true` | add ecotax |
| 15 | `$use_group_reduction` | `true` | apply the category group reduction, else the group's global reduction |
| 16 | `Context $context` | `null` | context to read currency/shop/cart from |
| 17 | `$use_customer_price` | `true` | `false` ignores customer-specific prices |
| 18 | `$id_customization` | `null` | adds the customization price impact |

The price is returned in the **context currency**, never negative, and `null` when the product/combination pair
has no price row (wrong `id_product_attribute`).

| Failure | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| invalid product id, or no cart in context **and** no `$id_cart` **and** no employee in context | `die()` without message | `die()` with message | `PrestaShopException` |
| `$usetax` is `null` | accepted | accepted | `TypeError` (typed `bool`) |

The second row is why price calls from cron/webhook code must pass `$id_cart` or set `$context->cart` first.
`$product->getPrice($tax = true, $id_product_attribute = null, $decimals = 6, $divisor = null,
$only_reduc = false, $usereduc = true, $quantity = 1)` is a thin wrapper; `getPriceWithoutReduct($notax = false,
$id_product_attribute = null, $decimals = 6)` gives the crossed-out price.

### 3.2 Static caches and when they lie `[core]`

- `Product::priceCalculation()` memoises the final price per argument combination in `Product::$_prices` and the
  base price rows in `Product::$_pricesLevel2`. The key contains product, shop, currency, country, state,
  zipcode, group, quantity, combination, customization, customer, cart id and flags — it does **not** contain
  the product's price itself.
- `SpecificPrice::getSpecificPrice()` memoises per key too, and remembers "this product has no specific price".
- `Product::getProductProperties()` memoises per product/combination/language.

Stale result scenarios: you update `product.price` or a specific price by SQL and re-read in the same request;
a long-running import loop; a hook that changes prices after the listing was built. Reset with
`SpecificPrice::flushCache()` (also calls `Product::flushPriceCache()`), or `Product::flushPriceCache()` alone —
both exist on the three versions. Saving through `SpecificPrice->add()/update()/delete()` flushes for you;
`Product->update()` does not.

On 8.1/9.1 the hook `actionProductPriceCalculation` runs **before** the result is stored, once per cache key,
with `price`, `specific_price` and `specific_price_reduction` by reference plus every input.

### 3.3 Specific prices

`SpecificPrice` fields `[core]`: `id_product`, `id_product_attribute` (0 = all), `id_shop`, `id_shop_group`,
`id_currency`, `id_country`, `id_group`, `id_customer` (0 = any), `id_cart` (0, or a cart for cart-bound prices),
`id_specific_price_rule` (0 unless generated by a catalogue price rule), `price` (**`-1` = keep the product
price**, otherwise a fixed tax-excluded price), `from_quantity` (≥ 1), `reduction`, `reduction_type`
(`'amount'` or `'percentage'`), `reduction_tax` (1 = amount is tax incl.), `from`, `to`
(`0000-00-00 00:00:00` = unbounded).

- **Percentage is a fraction**: `0.2` means 20 % (`$price * $specific_price['reduction']`). `OrderDetail`
  stores the same reduction as `reduction_percent = 20`.
- Almost every field is `required` and the check is `$value === '' || $value === null`: set each id to `0`
  explicitly or `add()` throws "Property SpecificPrice->id_shop is empty".
- Selection order: `SpecificPrice::getPriority($id_product)` returns `id_customer` followed by the product's own
  priority row or the global `PS_SPECIFIC_PRICE_PRIORITIES` (`id_shop;id_currency;id_country;id_group` order is
  configurable). The SQL then orders by combination, cart, `from_quantity` DESC, rule, score, `to`, `from`.
- The table has a `UNIQUE KEY` over (`id_product`, `id_product_attribute`, `id_customer`, `id_cart`, `from`,
  `to`, `id_shop`, `id_shop_group`, `id_currency`, `id_country`, `id_group`, `from_quantity`,
  `id_specific_price_rule`) `[schema]`: a second identical promotion fails on insert. Look up first with
  `SpecificPrice::exists(...)` (same arguments on the three versions) and update.
- Feature switch: `PS_SPECIFIC_PRICE_FEATURE_ACTIVE`, maintained only by the ObjectModel methods. Raw SQL inserts
  are ignored until the flag is set.
- `SpecificPrice::setPriorities()` is deprecated in 8 and **removed in 9.1**; `setSpecificPriority($id_product,
  $priorities)` and `deletePriorities()` remain.

Module-managed promotion, safe on the three versions:

```php
$sp = new SpecificPrice();
$sp->id_product = (int) $idProduct;
$sp->id_product_attribute = 0;
$sp->id_shop = (int) Context::getContext()->shop->id;
$sp->id_shop_group = 0;
$sp->id_currency = 0;
$sp->id_country = 0;
$sp->id_group = 0;
$sp->id_customer = 0;
$sp->id_cart = 0;
$sp->price = -1;
$sp->from_quantity = 1;
$sp->reduction = 0.15;
$sp->reduction_type = 'percentage';
$sp->reduction_tax = 1;
$sp->from = date('Y-m-d H:i:s');
$sp->to = date('Y-m-d H:i:s', strtotime('+7 days'));
$sp->add(); // sets the feature flag and flushes price caches
```

Keep the created `id_specific_price` in your own table and delete by id; `SpecificPrice::deleteByProductId()`
removes every specific price of the product, including the merchant's.

### 3.4 Groups and price display

- `Group::getPriceDisplayMethod($id_group)` → `PS_TAX_EXC` (**1**) or `PS_TAX_INC` (**0**) — note the inverted
  numbering (`config/defines.inc.php`).
- `Product::getTaxCalculationMethod($id_customer = null)` resolves it for a customer's default group (and
  switches to tax-excluded for an intra-community VAT number); without argument it uses the context customer or
  the visitor group. `$cart->setTaxCalculationMethod()` / `$order->getTaxCalculationMethod()` exist for the
  object's own customer.
- `Group::getReductionByIdGroup($id_group)` is the group's global percentage; a category-level group reduction
  (`GroupReduction::getValueForProduct()`) replaces it when present. Both are applied inside `getPriceStatic()`
  when `$use_group_reduction` is true — do not apply them a second time.
- `Group::getCurrent()` = default group of the context customer, else `PS_UNIDENTIFIED_GROUP`.

### 3.5 Taxes

- Rate for a product: `$product->getTaxesRate(Address $address = null)` or
  `Tax::getProductTaxRate($id_product, $id_address = null)` — both build a calculator with
  `TaxManagerFactory::getManager($address, $id_tax_rules_group)->getTaxCalculator()`; calculator methods used by
  core: `getTotalRate()`, `addTaxes($price)`, `removeTaxes($price)`.
- Which address: setting `PS_TAX_ADDRESS_TYPE` holds the **property name** `id_address_delivery` or
  `id_address_invoice`; core reads `$cart->{Configuration::get('PS_TAX_ADDRESS_TYPE')}`. `Cart::getTaxAddressId()`
  wraps it.
- `Address::initialize($id_address = null)` returns a fallback address (context country, else shop country) and
  **caches the object**; the same instance is handed to every caller. Never mutate it; it throws
  `PrestaShopException` for an unknown id.
- Ecotax: stored tax excluded on the product (or combination, which wins when > 0), taxed with the rules group
  `PS_ECOTAX_TAX_RULES_GROUP_ID`, included in prices when `$with_ecotax` is true.
- Taxes disabled globally: `Configuration::get('PS_TAX')` falsy → every "with tax" request silently returns the
  tax-excluded figure.

### 3.6 Rounding

| Thing | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Context::getContext()->getComputingPrecision()` | yes | yes | yes |
| `_PS_PRICE_COMPUTE_PRECISION_`, `_PS_PRICE_DISPLAY_PRECISION_` | defined as `2`, deprecated since 1.7.7 | same | **removed** |
| `Tools::ps_round($value, $precision = 0, $round_mode = null)` | yes | yes | yes |

- `PS_PRICE_ROUND_MODE`: `PS_ROUND_UP` 0, `PS_ROUND_DOWN` 1, `PS_ROUND_HALF_UP` 2, `PS_ROUND_HALF_DOWN` 3,
  `PS_ROUND_HALF_EVEN` 4, `PS_ROUND_HALF_ODD` 5. `Tools::ps_round()` reads it once per request into
  `Tools::$round_mode`.
- `PS_ROUND_TYPE`: `Order::ROUND_ITEM` 1 (round each unit price), `Order::ROUND_LINE` 2 (round each line),
  `Order::ROUND_TOTAL` 3 (round the total only). Both settings are copied onto the order (`round_mode`,
  `round_type`) at creation.
- Computing precision equals the currency's display precision (`ComputingPrecision::MULTIPLIER = 1`), so it is
  `0` for zero-decimal currencies. Never hard-code `2`.
- Compare money the way core does: `number_format($a, $precision) !== number_format($b, $precision)` after
  `ps_round`, never with `==` on floats.

### 3.7 Currencies

- `Tools::convertPrice($price, $currency = null, $to_currency = true)`: default currency → `$currency`
  (object, array or id; `null` = context) or back with `false`. **No rounding.**
- `Tools::convertPriceFull($amount, Currency $from = null, Currency $to = null)`: any → any through the default
  currency, rounded to the *context* computing precision.
- An order keeps its own `id_currency` and `conversion_rate` (rate at creation). Amounts on `Order`,
  `OrderDetail`, `OrderPayment`, `OrderSlip` are in the order currency. Convert historical amounts with the
  stored `conversion_rate`, not today's `Currency->conversion_rate`.
- `Currency::getDefaultCurrencyId()` is 8.1+; `(int) Configuration::get('PS_CURRENCY_DEFAULT')` works everywhere.
  `Currency::getCurrencyInstance($id)`, `Currency::getIsoCodeById(int $id)`, `Currency::getIdByIsoCode($iso)`
  exist on the three versions.

### 3.8 Formatting a price

| API | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Tools::displayPrice($price, $currency)` | deprecated since 1.7.6 | deprecated | **removed** |
| `Tools::displayNumber($number)` | deprecated | deprecated | **removed** |
| `$context->getCurrentLocale()->formatPrice($amount, $isoCode)` | yes | yes | yes, arguments typed `int\|float\|string`, `string` |
| `Tools::getContextLocale($context)` | yes | yes | yes |
| `PrestaShop\PrestaShop\Adapter\Product\PriceFormatter::format($price, $currency = null)` | yes | yes | yes |
| Smarty `{displayPrice price=… currency=…}` | BO and PDF templates only | same | same |

`getCurrentLocale()` can be `null` outside a controller; `Tools::getContextLocale()` falls back to the locale
repository of the container. One helper for the three versions:

```php
public static function formatPrice($amount, $idCurrency = null)
{
    $context = Context::getContext();
    $iso = $idCurrency
        ? Currency::getIsoCodeById((int) $idCurrency)
        : $context->currency->iso_code;

    return Tools::getContextLocale($context)->formatPrice((float) $amount, $iso);
}
```

- Pass a number: on 9.1 `formatPrice(null, …)` is a `TypeError`. An iso code unknown to the locale throws
  `LocalizationException`.
- Front-office Smarty has **no** price function or modifier registered (`config/smartyfront.config.inc.php`
  registers only `widget`, `render`, `form_field`, `widget_block`); `{displayPrice}`, `{convertPrice}`,
  `{displayWtPrice}` are registered in `config/smartyadmin.config.inc.php` and inside `PDF`. Format in PHP and
  assign the string; core front templates receive pre-formatted values from the presenters.
- For an order, format with the **order** currency: `Currency::getIsoCodeById((int) $order->id_currency)`.

---

## 4. Stock

Advanced stock management (warehouses, `depends_on_stock`) is dead: the code paths are still present in 1.7.8
and 8.1 `OrderHistory`, removed in 9.1 together with `StockAvailable::dependsOnStock()` and
`setProductDependsOnStock()`. Use only `StockAvailable`.

| Call | Notes `[core]` |
|---|---|
| `StockAvailable::getQuantityAvailableByProduct($id_product = null, $id_product_attribute = null, $id_shop = null)` | sellable quantity; cached per request in `Cache`; for a product with combinations, attribute `0`/`null` is the sum of combinations |
| `StockAvailable::setQuantity($id_product, $id_product_attribute, $quantity, $id_shop = null, $add_movement = true)` | absolute value; returns `false` for a bad id, otherwise **nothing** (`null`); creates the row when missing; records a stock movement by default |
| `StockAvailable::updateQuantity($id_product, $id_product_attribute, $delta_quantity, $id_shop = null, $add_movement = false, $params = [])` | delta; returns `bool`; handles packs and low-stock alerts; no movement unless asked |
| `StockAvailable::outOfStock($id_product)` / `setProductOutOfStock($id_product, $out_of_stock, $id_shop = null, $id_product_attribute = 0)` | `0` deny orders, `1` allow, `2` follow the shop default `PS_ORDER_OUT_OF_STOCK` |
| `Product::isAvailableWhenOutOfStock($out_of_stock)` | resolves the `2`; always `true` when `PS_STOCK_MANAGEMENT` is off |
| `Product::getQuantity($idProduct, $idProductAttribute = null, $cacheIsPack = null, $cart = null, $idCustomization = null)` | pack-aware; with a cart that has no order yet it subtracts what is already in that cart |

- `actionUpdateQuantity` payload: `id_product`, `id_product_attribute`, `quantity` (new absolute value); 8.1 and
  9.1 add `delta_quantity` and `id_shop` when it comes from `setQuantity()`; the `updateQuantity()` path sends
  `delta_quantity` on the three versions and `id_shop` on 8.1/9.1. It fires for the combination row **and** again for the
  product total row (`id_product_attribute = 0`), because saving a combination's stock recomputes the total
  (`StockAvailable::postSave()`).
- Writing a quantity on attribute `0` of a product that has combinations is overwritten by the next combination
  update.
- Physical vs reserved `[core][schema]`: `stock_available` has `quantity` (sellable), `reserved_quantity`
  (units in orders whose state is not `shipped`, excluding error/cancelled unless the order is `valid`) and
  `physical_quantity = quantity + reserved_quantity`. The last two are **not** ObjectModel fields; they are
  recomputed by SQL in `PrestaShop\PrestaShop\Adapter\StockManager::updatePhysicalProductQuantity()` after each
  status change. Read them with SQL, never write them.
- Stock movements (BO "Stock > Movements") are rows written by `StockManager::saveMovement()`; they are created
  when an order state changes its `shipped` flag and when you pass `$add_movement = true`.
- Packs: `product.pack_stock_type` = `Pack::STOCK_TYPE_PACK_ONLY` 0, `STOCK_TYPE_PRODUCTS_ONLY` 1,
  `STOCK_TYPE_PACK_BOTH` 2, `STOCK_TYPE_DEFAULT` 3 (follow `PS_PACK_STOCK_TYPE`).
- 9.1 adds the override hooks `actionOverrideQuantityAvailableByProduct` and `actionOverrideProductQuantity`
  (return an `int` to replace the answer); nothing equivalent before 9.
- When stock moves with order states is described in §6.3.

---

## 5. Products and combinations

### 5.1 Reading

- Default combination: `Product::getDefaultAttribute($id_product, $minimum_quantity = 0, $reset = false)` (cached;
  `product_shop.cache_default_attribute` holds the same id).
- All combinations in one query: `$product->getAttributeCombinations($id_lang)` — one row **per attribute** of
  each combination (`id_product_attribute`, `group_name`, `attribute_name`, `id_attribute`, `price`, `reference`,
  `quantity`, `default_on`…); group rows by `id_product_attribute` yourself. `getAttributesGroups($id_lang)` is
  the front variant with colours and availability. Ids only: `Product::getProductAttributesIds($id_product)`.
- `Product::getIdProductAttributeByIdAttributes($idProduct, $idAttributes, $findBest = false)` resolves a
  combination from attribute ids on the three versions (the plural `getIdProductAttributesByIdAttributes()` is
  1.7.8 only).
- Listing rows → front data: `Product::getProductProperties($id_lang, $row)` wants a full core-style listing
  row (it reads `id_product`, `out_of_stock`, `minimal_quantity` without guards; 1.7.8/8.1 also
  `id_category_default` and `link_rewrite`), returns `false` without `id_product`, and adds on the three versions
  `price` (tax incl.), `price_tax_exc`, `price_without_reduction`, `price_without_reduction_without_tax`,
  `reduction`, `reduction_without_tax`, `specific_prices`, `quantity`, `quantity_all_versions`, `allow_oosp`,
  `pack`, `ecotax_rate`. **1.7.8 and 8.1 also add `features`, `attachments`, `id_image`, `cover_image_id`,
  `link`, `category`, `category_name`, `virtual`, `customization_required`, `attribute_price`; 9.1 does not** —
  code that read `$row['link']` or `$row['features']` after this call gets nothing on 9.1; fetch them yourself
  (`$link->getProductLink()`, `Product::getFrontFeaturesStatic()`). Hooks `actionGetProductPropertiesBefore` /
  `After` / `AfterUnitPrice` exist on the three versions.
- Images: `Image::getCover($idProduct)`, `Image::getImages($idLang, $idProduct, $idProductAttribute = null)`,
  URL with `$link->getImageLink($linkRewrite, $idImage, $type)`; image type names through
  `ImageType::getFormattedName('home')` (two t — the single-t `getFormatedName()` exists only on 1.7.8).
- Features: `Product::getFrontFeaturesStatic($id_lang, $id_product)` (name/value pairs).
- Lists: `Product::getProducts($id_lang, $start, $limit, $order_by, $order_way, $id_category = false,
  $only_active = false)` returns raw rows without prices and, outside a front controller, without the
  visibility filter. For anything else write SQL with the two core join helpers:

```php
$sql = 'SELECT p.id_product, pl.name, stock.quantity
        FROM ' . _DB_PREFIX_ . 'product p
        ' . Shop::addSqlAssociation('product', 'p') . '
        LEFT JOIN ' . _DB_PREFIX_ . 'product_lang pl
            ON (pl.id_product = p.id_product AND pl.id_lang = ' . (int) $idLang
            . Shop::addSqlRestrictionOnLang('pl') . ')
        ' . Product::sqlStock('p', 0) . '
        WHERE product_shop.active = 1';
$rows = Db::getInstance()->executeS($sql);
```

`Shop::addSqlAssociation('product', 'p')` joins `product_shop` under the alias `product_shop` (price, active,
visibility and default category live there, not in `product`); `Product::sqlStock($alias, $attribute)` joins
`stock_available` as `stock`.

### 5.2 `product_type` and the BO product page

`Product::$product_type` exists on the three versions `[core]` with the values of
`PrestaShop\PrestaShop\Core\Domain\Product\ValueObject\ProductType`: `'standard'`, `'pack'`, `'virtual'`,
`'combinations'`, `''` (undefined). Default of the property: `''` on 1.7.8 and 8.1, `'standard'` on 9.1.
`getProductType()` falls back to a dynamic guess when the column is empty. The 8.1/9.1 product page decides
which tabs to show from this column, so a module that creates combinations must leave the product consistent:
`Product::updateDefaultAttribute($id_product)` sets `cache_default_attribute` and switches `product_type` to
`'combinations'` when a default combination exists.

### 5.3 Creating or updating a product from a module

`Product::add()` / `update()` write `product`, `product_shop`, `product_lang`, create the stock row and fire
`actionProductSave` (and `actionProductUpdate` on update). They do **not** touch categories, search index,
images or combinations. Sequence that works on the three versions `[core]`:

1. `new Product()`; set lang arrays for `name` and `link_rewrite` (`Tools::str2url($name)` —
   `Tools::link_rewrite()` is gone in 9.1), `price` (tax excluded), `id_tax_rules_group`, `id_category_default`,
   `active`; `add()`.
2. `$product->addToCategories([$idCategory, …])` (or `updateCategories()` to replace).
3. Combinations: `addCombinationEntity(...)` or `addAttribute(...)` (parameter lists grew in 8: use positional
   arguments up to `$mpn` only), then `$combination->setAttributes([$idAttribute, …])`,
   `$product->checkDefaultAttributes()` and `Product::updateDefaultAttribute($product->id)`.
4. Stock: `StockAvailable::setQuantity($product->id, $idProductAttribute, $qty)`.
5. Search: `Search::indexation(false, $product->id)`.
6. `actionProductAdd` is fired by the legacy BO controller on 1.7.8/8.1 only — fire nothing yourself, and do not
   rely on it for products created elsewhere; `actionProductSave` is the common denominator.

### Only for multistore-aware modules

`Shop::addSqlAssociation()` restricts to the context shop when one is selected, otherwise to the product's
default shop; `Product::sqlStock()` and `StockAvailable::*` take an optional shop and resolve shared stock by
shop group. `Order::getIdByCartId()`, `Order::getCustomerOrders()` and `Customer::customerExists()` append
`Shop::addSqlRestriction()`, so in an "all shops" BO context or a webhook with the wrong shop they can miss
rows. `Hook::exec()` for the order status hooks is called with the order's `id_shop`.

---

## 6. Orders

### 6.1 Creation and structure

Orders are created only by `PaymentModule::validateOrder()` (→ [[payment-modules]]). `(new Order())->add()`
writes one row and nothing else: no lines, no carrier, no history, no stock change, no hooks of the order
lifecycle.

| Object / table | What it holds `[core]` |
|---|---|
| `Order` / `orders` | totals (`total_paid`, `total_paid_tax_incl/excl`, `total_products`, `total_products_wt`, `total_shipping*`, `total_discounts*`, `total_wrapping*`), `total_paid_real` (sum of payments), `current_state`, `valid`, `reference`, `module`, `payment`, `id_cart`, `id_currency`, `conversion_rate`, `round_mode`, `round_type`, `note` |
| `OrderDetail` / `order_detail` | one row per line: `product_id`, `product_attribute_id`, `id_customization`, `product_name` (with combination text), `product_quantity`, `product_quantity_refunded/return/reinjected`, prices below |
| `order_detail_tax` | authoritative tax per line: `id_order_detail`, `id_tax`, `unit_amount`, `total_amount` |
| `OrderCarrier` / `order_carrier` | carrier, `weight`, `shipping_cost_tax_excl/incl`, `tracking_number` |
| `OrderPayment` / `order_payment` | linked by **`order_reference`**, not by order id; `amount`, `transaction_id`, `payment_method`, `id_currency`, `conversion_rate` |
| `OrderInvoice` / `order_invoice` | invoice and delivery slip numbers; `order_invoice_payment` links payments |
| `OrderSlip` / `order_slip` (+ `order_slip_detail`) | credit slips |
| `OrderHistory` / `order_history` | one row per status change |
| `OrderCartRule` / `order_cart_rule` | vouchers used: `value` (tax incl.), `value_tax_excl`, `free_shipping`, `deleted` |
| `OrderReturn` / `order_return` | customer return requests |

`OrderDetail` money fields: `unit_price_tax_excl` / `unit_price_tax_incl` (after reductions),
`total_price_tax_excl` / `total_price_tax_incl`, `product_price` (= unit tax excl.), `original_product_price`
(catalogue price before reductions, tax excl.), `reduction_percent` (0–100), `reduction_amount_tax_incl/excl`,
`group_reduction`, `ecotax`, `ecotax_tax_rate`, `purchase_supplier_price`, `total_refunded_tax_excl/incl`.
`tax_rate` is filled at creation with the total rate but flagged deprecated and `tax_name` holds the literal
`'deprecated'`.

**Split orders.** One cart can produce several orders (several packages) sharing the same `reference`; payments
are attached to the reference. `$order->getUniqReference()` appends `#n` when the cart has more than one order.

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `orders.reference` / `order_payment.order_reference` column `[schema]` | `VARCHAR(9)` | `VARCHAR(9)` | `VARCHAR(255)` |
| `validateOrder(..., $order_reference)` 11th argument | no | yes | yes |
| `Order::generateReference()` | 9 random letters | same, overridable by hook `actionGenerateDocumentReference` | same as 8.1 |

Keep a custom reference at 9 characters or fewer on every version: on 8.1 the column is still `VARCHAR(9)` and
`OrderPayment::order_reference` validates `size => 9`; on 9.1 the column is wide, but the payment row that
`changeIdOrderState()` creates for a `paid` state still stores `Tools::substr($order->reference, 0, 9)`
(`classes/order/OrderHistory.php`, the three versions), which no longer matches a longer reference.

### 6.2 Finding orders

| Call | 1.7.8 | 8.1 | 9.1 | Returns |
|---|---|---|---|---|
| `Order::getIdByCartId($id_cart)` | yes | yes | yes | first order id or `false` |
| `Order::getByCartId($id_cart)` | yes | yes | yes | `Order` or `null` |
| `Order::getOrderByCartId($id_cart)` | yes | yes | **removed** | — |
| `Order::getByReference($reference)` | yes | yes | yes | `PrestaShopCollection` of every order with that reference |
| `Order::getCustomerOrders($id_customer, $show_hidden_status = false)` | yes | yes | yes | rows, newest first, with `id_order_state`, `order_state`, `nb_products` |
| `Order::getCustomerNbOrders($id_customer)` | yes | yes | yes | count of all orders, any state |
| `Cart::getCartIdByOrderId($id_order)`, `$cart->orderExists()` | yes | yes | yes | |

`getIdByCartId()` uses the query cache on 1.7.8/8.1 (9.1 disables it): with the SQL cache enabled a webhook that
polls "is there an order for this cart yet?" can keep reading `false`. All orders of a cart:

```php
$ids = Db::getInstance()->executeS(
    'SELECT id_order FROM ' . _DB_PREFIX_ . 'orders WHERE id_cart = ' . (int) $idCart,
    true,
    false
);
```

### 6.3 State and status changes

- `$order->current_state` is the state id; `$order->valid` mirrors the `logable` flag of that state ("counts as
  a sale"). `OrderState` flags: `logable`, `paid`, `shipped`, `delivery`, `invoice`, `send_email`, `hidden`,
  `pdf_invoice`, `pdf_delivery`, `module_name`, `template`.
- `hasBeenPaid()`, `hasBeenShipped()`, `hasBeenDelivered()` return the **number of history rows** whose state
  has the flag *today* — "has ever been", not "is now" — and are memoised per request
  (`Order::cleanHistoryCache()`). For "is paid now" read `(new OrderState($order->current_state))->paid`.
- Well-known state ids are configuration keys: `PS_OS_PAYMENT`, `PS_OS_PREPARATION`, `PS_OS_SHIPPING`,
  `PS_OS_DELIVERED`, `PS_OS_CANCELED`, `PS_OS_REFUND`, `PS_OS_ERROR`, `PS_OS_OUTOFSTOCK_PAID`,
  `PS_OS_OUTOFSTOCK_UNPAID`, `PS_OS_WS_PAYMENT`, `PS_OS_COD_VALIDATION`, `PS_OS_CHEQUE`. Merchants can delete or
  repurpose states; never hard-code ids.

**Changing the status** `[core]`. Two equivalent paths on the three versions:

```php
// A. one call, refuses a no-op
$order->setCurrentState((int) $idState, (int) $idEmployee); // false when $idState is empty or already current

// B. explicit, when you need mail variables
$history = new OrderHistory();
$history->id_order = (int) $order->id;
$history->changeIdOrderState((int) $idState, $order, !$order->hasInvoice());
$history->addWithemail(true, ['{followup}' => $trackingUrl]);
```

`changeIdOrderState()` does the work (hooks, stock, `current_state`, `valid`, invoice, payments);
`addWithemail()` inserts the history row, fires `actionOrderHistoryAddAfter` and sends the state's e-mail.
Calling only one of the two leaves the order inconsistent. Side effects of `changeIdOrderState()`:

| Effect | Condition |
|---|---|
| download-link e-mail | order has virtual products and the state goes from not logable to logable |
| product sales counter +/− | logable flag changes |
| stock given back (`+quantity`) | new state is `PS_OS_ERROR` or `PS_OS_CANCELED` and the old one was not (packs are skipped when the old state was logable) |
| stock taken again (`−quantity`) | leaving error/cancelled for any other state (packs skipped when the new state is logable) |
| stock movement row | `shipped` flag changes (9.1 always; 1.7.8/8.1 only when advanced stock is off) |
| invoice number created | new state has `invoice` and the order has none (needs `PS_INVOICE`) |
| delivery slip number | new state has `delivery`, the order has none, and no invoice was created in the same call |
| `OrderPayment` auto-created for the unpaid rest of each invoice | new state has `paid` |
| reserved/physical quantities recomputed | always, at the end |

Behaviours to know: `changeIdOrderState()` has **no** same-state guard (path B re-fires every hook and e-mail
when called twice; path A and the BO `UpdateOrderStatusHandler` refuse a same-state change on the three
versions). `setCurrentState()` returns `false` for a refused no-op and **nothing (`null`) on success**, so never
test its return value for success. `addWithemail()` returns `false` when the e-mail could not be sent
**although the status has changed**. An invalid state id is a `die()` on 1.7.8 and a
`PrestaShopException` on 8.1/9.1. If the state has a `module_name`, that module's public array
`$extra_mail_vars` is merged into the e-mail variables.

### 6.4 Editing an order after creation

Core does it through CQRS handlers used by the BO order page: `AddProductToOrderCommand`,
`UpdateProductInOrderCommand`, `DeleteProductFromOrderCommand` (namespace
`PrestaShop\PrestaShop\Core\Domain\Order\Product\Command`), `AddCartRuleToOrderCommand`,
`DeleteCartRuleFromOrderCommand`, `UpdateOrderStatusCommand`, `IssuePartialRefundCommand`,
`IssueStandardRefundCommand`, `IssueReturnProductCommand`, `CancelOrderProductCommand`
(`…\Core\Domain\Order\Command`), `AddPaymentCommand` (`…\Order\Payment\Command`). The class files are present on
the three versions `[core]`, but constructor signatures and handler behaviour are not guaranteed stable, they
need the Symfony container (`prestashop.core.command_bus`) and they assume a back-office context (employee,
shop). They recompute totals, taxes, invoices and stock and fire `actionOrderEdited`.

Rules for modules: do not write `orders`/`order_detail` totals by hand (taxes, invoices, slips and reserved
stock drift apart); if you must add a line, dispatch the core command from a BO Symfony context and test on
each version → [[symfony-modern]]; `Order::addDiscount()` and `Order::getDiscounts()` are **removed in 9.1**
(`Order::addCartRule($id_cart_rule, $name, $values, $id_order_invoice = 0, $free_shipping = null)` only records
an `order_cart_rule` row, it does not change totals).

### 6.5 Payments, messages, notes

- `$order->addOrderPayment($amount_paid, $payment_method = null, $payment_transaction_id = null,
  $currency = null, $date = null, $order_invoice = null)` — a 7th `$id_employee` exists on 8.1/9.1. It adds to
  `total_paid_real` and fires `actionPaymentCCAdd` (`paymentCC` = the `OrderPayment`). It does not change the
  status.
- Internal note: `$order->note` (an HTML-type field on the three versions, so it is purified and may contain
  markup — escape on output).
- Messages: `validateOrder()` stores its `$message` argument as a private `Message` (`id_order`, `id_cart`,
  `id_customer`, `private`). Customer-visible conversation = `CustomerThread` (one per order/e-mail) +
  `CustomerMessage`; read with `Message::getMessagesByOrderId($idOrder, $private)` and
  `CustomerThread::getCustomerMessagesOrder($id_customer, $id_order)`. `OrderMessage` is only the BO catalogue
  of predefined replies.

---

## 7. Order lifecycle hooks, in firing order

Placing an order through `validateOrder()` `[core]`:

| # | Hook | 1.7.8 | 8.1 | 9.1 | Payload / moment |
|---|---|---|---|---|---|
| 1 | `actionValidateOrderBefore` | no | no | yes | `cart`, `customer`, `currency`, `id_order_state` (by reference), `payment_method`; before anything is created |
| 2 | `actionObjectOrderAddBefore/After`, `actionObjectOrderDetailAdd*`, `actionObjectOrderCarrierAdd*`… | yes | yes | yes | generic ObjectModel hooks, `object` |
| 3 | `actionPaymentCCAdd` | yes | yes | yes | only when the initial state is logable (a payment row is written) |
| 4 | `actionValidateOrder` | yes | yes | yes | `cart`, `order`, `customer`, `currency`, `orderStatus`; **once per order of the cart**; the order has no state and no history yet |
| 5 | `actionPaymentConfirmation` | yes | yes | yes | `id_order`; only if the new state **is** `PS_OS_PAYMENT` or `PS_OS_WS_PAYMENT` |
| 6 | `actionOrderStatusUpdate` | yes | yes | yes | `newOrderStatus`, `id_order` (+ `oldOrderStatus` on 8.1/9.1); the order row still has the old state |
| 7 | `actionSetInvoice` | yes | yes | yes | when an invoice is generated; keys `Order`, `OrderInvoice`, `use_existing_payment` |
| 8 | `actionOrderStatusPostUpdate` | yes | yes | yes | same payload as 6; order row updated, history row **not yet inserted** |
| 9 | `actionOrderHistoryAddAfter` | yes | yes | yes | `order_history` |
| 10 | `actionPDFInvoiceRender`, mail hooks | yes | yes | yes | while the confirmation e-mail is built |
| 11 | `actionValidateOrderAfter` | no | yes | yes | `cart`, `order` (last one), `orders` (all), `customer`, `currency`, `orderStatus`; once per cart |

Later status changes fire 5–9 again (5 under the same condition). Other moments:

| Hook | Fired by | Payload |
|---|---|---|
| `actionOrderEdited` | add/update/delete product handlers of the BO order page | `order` |
| `actionOrderSlipAdd` | `OrderSlipCreator` (standard, partial, return refunds) | `order`, `productList`, `qtyList`; 9.1 adds `orderSlipCreated` |
| `actionProductCancel` | refund/cancel handlers | `order`, `id_order_detail`, `cancel_quantity`, `action` (`CancellationActionType` constant), `cancel_amount` for partial refunds |
| `actionOrderReturn` | front "merchandise return" form | `orderReturn` |
| `actionUpdateQuantity` | every stock write | §4 |
| `actionOrderHasBeenShipped`, `actionOrderHasBeenDelivered` | `Order::hasBeenShipped()/Delivered()` on 9.1 only | `order`; return a `bool` to override |

Traps in this table:

- **`oldOrderStatus` does not exist on 1.7.8.** In `actionOrderStatusUpdate` read the previous state from
  `(new Order($params['id_order']))->current_state` (not yet changed). In `actionOrderStatusPostUpdate` the row
  is already updated; the latest row of `order_history` is still the previous state there.
- **`actionPaymentConfirmation` is tied to two state ids, not to the `paid` flag.** A custom "paid" state does
  not fire it. For "the order became paid" use `actionOrderStatusPostUpdate` and test `$newOrderStatus->paid`.
- **`actionValidateOrder` fires per split order and before the first status**: `$params['order']->current_state`
  is empty there; use `$params['orderStatus']`.
- Status hooks receive `newOrderStatus` as an `OrderState` object loaded in the **order language**.
- Hooks 5–8 run inside `changeIdOrderState()`; an exception thrown from a module there aborts the status change
  midway (hooks done, order row not updated).

---

## 8. Customers and addresses

- `(new Customer())->getByEmail($email, $plaintextPassword = null, $ignoreGuest = true)` returns the hydrated
  object or `false`; guests are skipped unless `$ignoreGuest = false`; it throws `InvalidArgumentException` for
  a malformed e-mail on the three versions.
- `Customer::customerExists($email, $returnId = false, $ignoreGuest = true)` → `bool` or id. `customer.email` is
  not unique `[schema]`: the same address can have one registered row and several guest rows —
  `Customer::getCustomersByEmail($email)` returns them all.
- Guest: `$customer->is_guest`, `isGuest()`, `transformToCustomer($idLang, $password = null)`. Guest checkout
  depends on `PS_GUEST_CHECKOUT_ENABLED`.
- Groups: `id_default_group` drives prices; `getGroups()` / `Customer::getGroupsStatic($id)` list memberships,
  `addGroups([...])`, `updateGroup([...])`, `cleanGroups()`. Built-in ids are configuration keys
  `PS_UNIDENTIFIED_GROUP`, `PS_GUEST_GROUP`, `PS_CUSTOMER_GROUP`.
- `Address` required fields `[core]`: `id_country`, `alias`, `lastname`, `firstname`, `address1`, `city`; `dni` is
  required when the country has `need_identification_number` (`Address::dniRequired($idCountry)`); state when
  `Country::containsStates($idCountry)`; postcode format through `Country::getNeedZipCode()` /
  `Country::getZipCodeFormat()` and `$country->checkZipCode($zip)`. Merchant-defined extra required fields come
  from the `required_field` table (→ [[objectmodel-db]]).
- `Address::delete()` soft-deletes (`deleted = 1`) when an order uses the address; `Address::update()` on a used
  address skips the DB-configured required fields. Never edit an address referenced by an order — create a new
  one, as the front office does.
- Formatting per country: `AddressFormat::generateAddress($address, $patternRules = [], $newLine = "\n",
  $separator = ' ', $style = [])` returns the address laid out with the country's format;
  `AddressFormat::getFormattedLayoutData($address)` returns `ordered`, `formated`, `object`;
  `AddressFormat::getOrderedAddressFields($idCountry)` lists the fields. `Address::getFieldsValidate()` is
  removed in 9.1.

---

## 9. Invoices and PDF

- `displayPDFInvoice`, `displayPDFDeliverySlip`, `displayPDFOrderSlip`, `displayPDFOrderReturn`,
  `displayPDFSupplyOrderForm`: built dynamically as `'displayPDF' . <template>` in
  `classes/pdf/HTMLTemplate.php` on the three versions; payload `object` (the `OrderInvoice`, `OrderSlip`…) and
  `smarty` (a clone that does **not** escape HTML — escape yourself). The returned HTML lands in the template
  variable `HOOK_DISPLAY_PDF`.
- `displayInvoiceLegalFreeText` (`order`): legal text block of the invoice.
- `actionPDFInvoiceRender` (`order_invoice_list`): before an invoice PDF is rendered for an e-mail attachment.
- `actionInvoiceNumberFormatted`: lets a module format the invoice number (`OrderInvoice`).
- 9.1 only: `actionGetPdfTemplateObject` (return an `HTMLTemplate` subclass to replace the template object) and
  `actionGetPdfRenderer` (return a `PDFGenerator`).
- Own document: `new PDF($objects, 'MyDoc', Context::getContext()->smarty)` instantiates the class
  `HTMLTemplateMyDoc`, which must already be loaded (require it from the module) and extend `HTMLTemplate`.
  Template files are looked up in the theme's `pdf/` folder first, then in the core `pdf/` folder.
- Invoices exist only when `PS_INVOICE` is on and a state with the `invoice` flag was reached;
  `$order->hasInvoice()`, `$order->getInvoicesCollection()`.

---

## 10. Recipes

**Total a payment gateway must charge.**

```php
$cart = $this->context->cart; // in a ModuleFrontController
$total = (float) $cart->getOrderTotal(true, Cart::BOTH);
$currency = new Currency((int) $cart->id_currency);
// send $total with $currency->iso_code; keep the float for validateOrder()
$this->module->validateOrder(
    (int) $cart->id,
    (int) Configuration::get('PS_OS_PAYMENT'),
    $total,
    $this->module->displayName,
    null,
    ['transaction_id' => $txId],
    (int) $cart->id_currency,
    false,
    $cart->secure_key
);
```

Recompute the total in the callback (context rebuilt as in §1) and compare with what the gateway reports using
`number_format()` at the computing precision; a logable state with a different amount is turned into
`PS_OS_ERROR` by core. Minor units for the gateway: `(int) round($total * pow(10, (int) $currency->precision))`.

**One-time discount code for one customer.**

```php
$rule = new CartRule();
foreach (Language::getIDs(false) as $idLang) {
    $rule->name[(int) $idLang] = 'Welcome back';
}
do {
    $code = 'WB-' . Tools::passwdGen(8, 'NO_NUMERIC');
} while (CartRule::getIdByCode($code));
$rule->code = $code;
$rule->id_customer = (int) $idCustomer;
$rule->date_from = date('Y-m-d H:i:s');
$rule->date_to = date('Y-m-d H:i:s', strtotime('+30 days'));
$rule->quantity = 1;
$rule->quantity_per_user = 1;
$rule->partial_use = 0;
$rule->reduction_amount = 50000;
$rule->reduction_tax = 1;
$rule->reduction_currency = (int) Configuration::get('PS_CURRENCY_DEFAULT');
$rule->minimum_amount_currency = (int) Configuration::get('PS_CURRENCY_DEFAULT');
$rule->active = 1;
$rule->add();
```

To put it in a cart: `if (!$rule->checkValidity($context, false, false)) { /* not applicable */ } else {
$cart->addCartRule((int) $rule->id); }`. Leave `code` empty instead to have core apply it automatically.

**Order lines with correct tax.**

```php
foreach (OrderDetail::getList((int) $order->id) as $line) {
    $unitExcl = (float) $line['unit_price_tax_excl'];
    $totalExcl = (float) $line['total_price_tax_excl'];
    $totalIncl = (float) $line['total_price_tax_incl'];
    $taxAmount = $totalIncl - $totalExcl;
    $rate = $totalExcl > 0 ? round($taxAmount / $totalExcl * 100, 3) : 0.0;
}
```

Use the stored figures; never recompute from the current product price or tax rule. For a per-tax breakdown read
`order_detail_tax` or `$order->getProductTaxesBreakdown()`. Shipping, wrapping and discounts are not lines: take
`total_shipping_tax_excl/incl`, `total_wrapping_tax_excl/incl`, `total_discounts_tax_excl/incl` from the order
(`total_paid_tax_incl` = products + shipping + wrapping − discounts).

**First paid order of a customer** (in `actionOrderStatusPostUpdate`):

```php
$state = $params['newOrderStatus'];
if (!$state->paid) {
    return;
}
$order = new Order((int) $params['id_order']);
$others = (int) Db::getInstance()->getValue(
    'SELECT COUNT(*) FROM ' . _DB_PREFIX_ . 'orders o
     INNER JOIN ' . _DB_PREFIX_ . 'order_state os ON os.id_order_state = o.current_state
     WHERE o.id_customer = ' . (int) $order->id_customer . '
       AND o.id_order != ' . (int) $order->id . '
       AND o.reference != \'' . pSQL($order->reference) . '\'
       AND os.paid = 1',
    false
);
$isFirst = ($others === 0);
```

The hook fires again on every later paid-flag state (e.g. "shipped" states are usually `paid` too): persist "already
rewarded" per customer in your own table with a `UNIQUE` key and let an `INSERT IGNORE` decide
(`Db::INSERT_IGNORE` + `Affected_Rows()`, → [[objectmodel-db]]).
Guests: the same person can hold several customer ids; match on e-mail if that matters.

**Change the status safely from a webhook.**

```php
$order = new Order((int) $idOrder);
if (!Validate::isLoadedObject($order) || $order->module !== $this->module->name) {
    return 'ignored';
}
$target = (int) Configuration::get('PS_OS_PAYMENT');
if ((int) $order->current_state === $target || $order->hasBeenPaid()) {
    return 'already done';
}
// claim the event first: INSERT IGNORE the gateway event id into a module table with a UNIQUE key
// and stop when Affected_Rows() is 0 (duplicate delivery or concurrent worker), see objectmodel-db
try {
    $order->setCurrentState($target);
} catch (Exception $e) {
    PrestaShopLogger::addLog('mymodule: status change failed: ' . $e->getMessage(), 3, null, 'Order', (int) $order->id, true);
    return 'retry';
}
```

Verify signature and amount before this point (→ [[payment-modules]], [[security]]); reload the order by id in
the webhook instead of trusting a cached object; for split orders loop over
`Order::getByReference($order->reference)`; respond 200 only after the claim row and the state are both written.

---

## Traps

1. `getOrderTotal()` in the wrong context currency → amount mismatch → order in `PS_OS_ERROR` (§1).
2. `Cart::ONLY_PRODUCTS_WITHOUT_SHIPPING`, `_PS_PRICE_COMPUTE_PRECISION_`, `Tools::displayPrice()`,
   `Tools::displayNumber()`, `Order::getOrderByCartId()`, `Order::addDiscount()`, `Cart::containsProduct()`,
   `SpecificPrice::setPriorities()`, `StockAvailable::dependsOnStock()`, `Tools::link_rewrite()` are all gone in
   9.1 while present in 1.7.8 and 8.1.
3. `checkValidity()` truthy = error; `getCartRules()` default auto-adds rules; `cartRuleExists()` lies when the
   feature flag is off (§2.6).
4. Feature flags `PS_CART_RULE_FEATURE_ACTIVE` and `PS_SPECIFIC_PRICE_FEATURE_ACTIVE` are only maintained by the
   ObjectModel classes — never insert these rows by SQL.
5. `partial_use` defaults to `1`: an amount voucher silently breeds a second voucher and an e-mail.
6. `getPriceStatic()` kills the request (`die`) on 1.7.8/8.1 when it has neither a cart nor an employee.
7. Static price caches survive your own writes within a request (§3.2).
8. Specific-price percentage is `0.15`, order-detail percentage is `15`.
9. `PS_TAX_EXC` is `1`, `PS_TAX_INC` is `0`.
10. `hasBeenPaid()` means "ever", is cached, and depends on current state flags.
11. `actionOrderStatusUpdate`/`PostUpdate` have no `oldOrderStatus` on 1.7.8; `actionPaymentConfirmation` ignores
    custom paid states; `actionValidateOrderAfter` is 8.1+, `actionValidateOrderBefore` 9.1 only.
12. `changeIdOrderState()` without `addWithemail()` (or the reverse) corrupts the order timeline; calling the pair
    twice duplicates e-mails, stock moves and payments' side effects.
13. `StockAvailable::setQuantity()` returns `null` on success; `updateQty()` returns `-1` for "below minimum".
14. Front Smarty has no `{displayPrice}`.
15. `Cart::getTotalCart()` returns a formatted string.
16. 9.1 `updateQty()` ignores `$id_address_delivery`; 1.7.8/8.1 `die()` when the product cannot be loaded.
17. `orders.reference` is 9 characters before 9.1.

## Tips and tricks

- Keep one private helper per concern (`formatPrice`, `cartTotal`, `changeOrderState`) and route every call
  through it; the version differences above then live in three functions instead of thirty call sites.
- Pass `$id_cart` and `$id_customer` explicitly to `getPriceStatic()`; it removes the dependency on the context
  and makes the `die()` path unreachable.
- To show a crossed-out price, call `getPriceStatic()` twice with `$usereduc` `true`/`false` and the same
  quantity; do not subtract `reduction` yourself (group reductions are applied after it).
- `&$specific_price_output` tells you *why* a price is reduced (`id_specific_price`, `from_quantity`, `to`) —
  useful for countdown badges without a second query.
- For "N left in stock" use `StockAvailable::getQuantityAvailableByProduct()` with the combination id shown, not
  `$product->quantity` (a property that is only filled in some loading paths).
- In BO lists, compute money columns in SQL in the order currency and format with the order's iso code; mixing
  currencies in one sum is a silent bug on multi-currency shops.
- When a module adds a "fee product", mark it in your own table and filter it out of product feeds, search and
  stock alerts instead of relying on visibility flags alone.
- Reserve `actionValidateOrder` for "an order exists" bookkeeping and `actionOrderStatusPostUpdate` for
  "something became true" (paid, shipped): the first runs once, the second runs on every transition.
- A status e-mail needs both `send_email` on the state and a template name; test on a state without template
  before assuming `addWithemail()` failed.
- Unit-test price logic on a shop with: taxes off, a zero-decimal currency, a customer group in tax-excluded
  display, a cart with a gift rule, and a split (two-package) cart. Those five configurations reach most of the
  branches listed in this file.

## Sources

- PrestaShop core source, tags 1.7.8.11, 8.1.6, 9.1.4: `classes/Cart.php`, `classes/CartRule.php`,
  `classes/Product.php`, `classes/SpecificPrice.php`, `classes/PaymentModule.php`, `classes/Tools.php`,
  `classes/Context.php`, `classes/Customer.php`, `classes/Address.php`, `classes/AddressFormat.php`,
  `classes/Group.php`, `classes/Currency.php`, `classes/order/*.php`, `classes/stock/StockAvailable.php`,
  `classes/tax/*.php`, `classes/pdf/*.php`, `src/Core/Stock/StockManager.php`, `src/Adapter/StockManager.php`,
  `src/Adapter/ContainerFinder.php`, `src/Adapter/Presenter/**`, `src/Adapter/Order/**`,
  `src/Core/Domain/Order/**`, `src/Core/Localization/**`, `config/defines.inc.php`, `config/config.inc.php`,
  `config/smarty*.config.inc.php` — every `[core]` statement — accessed 2026-12-23.
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/1.7.8.11/install-dev/data/db_structure.sql (and the
  same path at tags `8.1.6`, `9.1.4`) — column types, unique keys and indexes tagged `[schema]` — accessed
  2026-12-23.
- https://devdocs.prestashop-project.org/9/basics/installation/system-requirements/ — PHP versions per branch
  (context for typed-argument remarks) — accessed 2026-12-23.

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
