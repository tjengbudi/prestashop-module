# Payment modules (1.7.8 / 8.1 / 9.1)

How to build a payment module whose single code base runs on PrestaShop 1.7.8, 8.1 and 9.1: class
anatomy, the `paymentOptions` contract (PHP and theme JS), `validateOrder`, order states, asynchronous
gateways (return URL + webhook), refunds, and what differs per version. Neighbours: order/cart totals
and rounding → [[orders-cart-pricing]]; hook mechanics → [[hooks-reference]]; e-mail templates →
[[mail]]; token/signature hardening → [[security]]; cron entry points → [[cron-cli-integrations]];
carriers → [[carrier-modules]].

Evidence tags: `[core]` = read in the three source trees, `[native]` = seen in a native module,
`[docs]` = documentation only.

---

## 1. Class anatomy

```php
use PrestaShop\PrestaShop\Core\Payment\PaymentOption;

class MyPay extends PaymentModule
{
    public function __construct()
    {
        $this->name = 'mypay';
        $this->tab = 'payments_gateways';
        $this->version = '1.0.0';
        $this->author = 'Me';
        $this->controllers = ['validation', 'webhook'];
        $this->currencies = true;            // module is currency-aware
        $this->currencies_mode = 'checkbox'; // or 'radio'
        $this->ps_versions_compliancy = ['min' => '1.7.8.0', 'max' => _PS_VERSION_];
        parent::__construct();
        $this->displayName = $this->trans('My pay', [], 'Modules.Mypay.Admin');
    }
}
```

`PaymentModule` (`classes/PaymentModule.php`) is abstract, extends `Module`, and is the same shape on
all three versions `[core]`: public `$currentOrder`, `$currentOrderReference`, `$currencies = true`,
`$currencies_mode = 'checkbox'`.

### What `PaymentModule::install()` adds `[core]`

| Table | Rows inserted at install | Key |
|---|---|---|
| `module_currency` | `checkbox`: one row per non-deleted currency per shop. `radio`: one row with `id_currency = -2` | `-1` = customer's currency, `-2` = shop default currency, else a currency id |
| `module_country` | every **active** country per shop (`Country::addModuleRestrictions`, `INSERT IGNORE`) | `id_country` |
| `module_carrier` | every carrier (`Carrier::ALL_CARRIERS`, including inactive) per shop | **`id_reference`**, not `id_carrier` |
| `module_group` | every customer group — done by `Module::install()` for *every* module (`Group::addRestrictionsForModule`) | `id_group` |

It also writes four `CONF_<NAME>_FIXED|VAR|FIXED_FOREIGN|VAR_FOREIGN` configuration keys (payment-fee
estimates read only by the back-office dashboard/statistics controllers, never by the checkout). A
`currencies_mode` other than
`checkbox`/`radio` makes `install()` return a *string* (truthy) instead of `false` — the module looks
installed but has no currency rows. `uninstall()` deletes the module's rows from all four tables.

- `checkbox` = merchant ticks several currencies; `getCurrency()` returns an **array of rows**
  (`Currency::getPaymentCurrencies`).
- `radio` = exactly one choice (a currency, "customer currency" or "shop default"); `getCurrency()`
  returns a **`Currency` object**. Use it when the gateway settles in one currency.
- `$this->currencies = false` only changes `getCurrency()` (returns `false`) and `preCall()`; the hook
  filter on `module_currency` still applies (see §3).
- `limited_countries` (array of lower-case ISO codes) only narrows the country *choices* shown for the
  module in **Payment > Preferences** (`PaymentModulePreferencesType`) and the legacy module list on
  1.7.8/8.1. Install still inserts every active country; nothing in the hook filter reads it `[core]`.

### How "Payment > Preferences" hides a module `[core]`

`Hook::exec('paymentOptions')` builds its module list with extra SQL conditions when it runs for a
customer (not an employee) — `classes/Hook.php` (`getHookModuleExecList` on 1.7.8/8.1,
`getAllHookRegistrations` on 9.1):

1. `module_country` must contain `Context->country` (the country of the cart's tax address —
   `PS_TAX_ADDRESS_TYPE` — once the cart has one) for this shop.
2. `module_currency` must contain `Context->currency->id`, `-1` or `-2`.
3. If the cart has a carrier (`cart->id_carrier` loads), `module_carrier` must contain that carrier's
   `id_reference` for this shop. A fully virtual cart has no carrier, so this filter is skipped.
4. With the customer-group feature active, `module_group` must contain one of the customer's groups
   (guest → `PS_GUEST_GROUP`, anonymous → `PS_UNIDENTIFIED_GROUP`).

The payment hooks are excluded from the hook-list cache, so a change in Preferences is effective on the
next request.

---

## 2. The `paymentOptions` hook and `PaymentOption`

`PaymentOptionsFinder::find()` (`classes/checkout/PaymentOptionsFinder.php`) merges three hooks in this
order: `displayPaymentEU` (legacy arrays with `cta_text`, converted), `advancedPaymentOptions`,
`paymentOptions`. Register **`paymentOptions`**; the handler receives the standard params (`cart`,
`cookie`, `altern`) and must return an **array of `PaymentOption`** (one module can return several).

```php
public function hookPaymentOptions($params)
{
    if (!$this->active || empty($params['cart']) || !$this->checkCurrency($params['cart'])) {
        return [];
    }
    $option = new PaymentOption();
    $option->setModuleName($this->name)
        ->setCallToActionText($this->trans('Pay with My pay', [], 'Modules.Mypay.Shop'))
        ->setAction($this->context->link->getModuleLink($this->name, 'validation', [], true))
        ->setAdditionalInformation($this->fetch('module:mypay/views/templates/hook/payment_infos.tpl'));

    return [$option];
}
```

### Every setter (`src/Core/Payment/PaymentOption.php`, identical on the three versions `[core]`)

| Setter | Template key | What the theme does with it |
|---|---|---|
| `setCallToActionText($text)` | `call_to_action_text` | Label next to the radio button (escaped) |
| `setLogo($url)` | `logo` | `<img src>` next to the label |
| `setModuleName($name)` | `module_name` | `data-module-name` on the radio — needed for binary mode |
| `setAction($url)` | `action` | `action` of the generated `<form method="POST">` (printed `nofilter`) |
| `setInputs($inputs)` | `inputs` | Each item needs `type`, `name`, `value` → `<input type name value>` in the generated form |
| `setAdditionalInformation($html)` | `additionalInformation` | Raw HTML shown under the option when selected |
| `setForm($html)` | `form` | Raw HTML **replacing** the generated form; must contain exactly one `<form>` |
| `setBinary($bool)` | `binary` | Adds class `binary` on the radio; the module supplies its own pay button |

All setters return `$this`. `toArray()` is what the template receives, plus an `id` of the form
`payment-option-<n>` (counter over all options of all modules, so never hard-code it).

`setForm`: `PaymentOptionFormDecorator::addHiddenSubmitButton()` parses the HTML with `DOMDocument` and
appends `<button style="display:none" id="pay-with-payment-option-<n>" type="submit">`. If the HTML does
not contain **exactly one** `<form>` it returns `false` and the template falls back to the generated
form with `action`/`inputs` — the custom form silently disappears.

The four classic shapes `[docs]`: offline (CTA + action), external redirect (CTA + action [+ inputs]),
embedded (CTA + form), iframe (CTA + additionalInformation containing the iframe).

### The theme/JS contract `[core]`

Markup — `checkout/_partials/steps/payment.tpl`:

| Element | Classic (1.7.8, 8.1, 9.1) | Hummingbird (9.1) |
|---|---|---|
| Radio | `input[name="payment-option"]#payment-option-N`, class `binary` when binary, `data-module-name` | same |
| Additional info | `#payment-option-N-additional-information.js-additional-information`, hidden with class `ps-hidden` | same id/class, hidden with inline `style="display:none"` |
| Form wrapper | `#pay-with-payment-option-N-form.js-payment-option-form` | same |
| Generated form id | `payment-payment-option-N-form` | **`payment-form` for every option** (duplicate ids) |
| Place-order button | `#payment-confirmation button` | same |
| Hooks in the step | `displayPaymentTop`, `displayPaymentByBinaries`; `displayCheckoutBeforeConfirmation` only from 8.1 | same three |

Behaviour lives in `themes/core.js` (shared by both themes; Hummingbird's own `checkout.ts` only
handles step navigation and the terms modal):

- On selection: shows `#<id>-additional-information` and `#pay-with-<id>-form`, hides every
  `.payment-binary, .js-payment-binary`.
- Non-binary option: "Place order" → `$('#pay-with-<id>-form form').submit()`. On 8.1 and 9.1 it first
  POSTs `ajax=1&action=checkCartStillOrderable` to the order page and aborts if the cart is no longer
  orderable; 1.7.8 submits directly.
- Binary option: the core confirmation block is hidden and the element `.js-payment-<module_name>` is
  shown; its `button`/`input` children get `disabled` toggled (and the wrapper class `disabled`)
  according to the terms checkboxes. That element is what the module prints in
  **`hookDisplayPaymentByBinaries`** — conventionally
  `<section class="js-payment-binary js-payment-mypay disabled">…button…</section>` `[native: ps_checkout]`.

### Why a payment option does not show — checklist

1. Not hooked on `paymentOptions`, module inactive for the shop, or handler returned `null`/`[]`.
2. Cart total is exactly 0: `CheckoutPaymentStep::render()` calls `present(true)` → only the built-in
   "free order" option is shown and **no module is called**.
3. Context country missing in `module_country`: unticked in Preferences, or the country was inactive
   when the module was installed (install inserts **active** countries only) and was enabled later by
   a path other than `Country::add()` or the status toggle of the country list
   (`AdminCountriesController::processStatus`) — the only two places that add rows.
4. Context currency missing in `module_currency`. Currencies installed through a localization pack are
   added for all payment modules (`PaymentModule::addCurrencyPermissions`); a currency created by hand
   in the back office is **not** — the merchant must tick it in Preferences.
5. Selected carrier's `id_reference` missing in `module_carrier` (merchant unticked it, or carrier
   created by raw SQL; `Carrier::add()` normally inserts rows for the payment modules it can see).
6. Customer group not allowed in `module_group`.
7. The module's own guards (`checkCurrency`, min/max amount, virtual-cart test as in ps_cashondelivery).
8. A checkout-replacing module (one-page checkout) or a theme override that does not render the step.
9. Handler threw. Returning anything that is not exactly a `PaymentOption` raises
   `The module X did not return expected class` (`HookFinder::find()` compares `get_class()` with
   `in_array`, so a **subclass** of `PaymentOption` is rejected too) and the whole checkout page fails.

---

## 3. Validation front controller (synchronous / offline methods)

File `controllers/front/validation.php`, class `<ModuleClass>ValidationModuleFrontController`. Pattern
shared by ps_wirepayment, ps_checkpayment and ps_cashondelivery `[native]`:

1. Cart sanity: loaded cart, `id_customer`, `id_address_delivery`, `id_address_invoice` non-zero,
   module active → else redirect to the checkout.
2. Module still authorised: loop `Module::getPaymentModules()` (context-aware: billing country +
   groups) and look for the module name — the customer may have changed address after the list was
   rendered.
3. Customer loads (`new Customer($cart->id_customer)` + `Validate::isLoadedObject`).
4. Currency allowed (`checkCurrency`).
5. `validateOrder(...)` with `$customer->secure_key`.
6. Redirect to `order-confirmation`.

### Confirmation redirect — what each version needs `[core]` (`controllers/front/OrderConfirmationController.php`)

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Required query params | `id_cart`, `id_module`, `key` | `id_cart`, `id_module`, `key` | `id_cart`, `key` (others ignored) |
| `key` compared with | `order->secure_key` | same | same |
| Logged-in customer must own the order | **yes** (`order->id_customer == context->customer->id`) | no | no |
| `id_module` must match `order->module` | yes | yes (`-1` for free orders) | derived from the order |
| On failure redirects to | `history` | `history` | `pagenotfound` |

Always send all four (`id_cart`, `id_module`, `id_order`, `key`): harmless on 9.1, mandatory before.
`id_order` is never used for lookup — the order is found by `Order::getIdByCartId($id_cart)`, i.e. only
**one** order of a split cart is shown.

### Return hooks `[core]`

- `displayPaymentReturn` — params `order` (`Order`); executed **only for the module that owns the
  order** (third argument of `Hook::exec`), rendered as `$HOOK_PAYMENT_RETURN`. Name is the same on all
  three; native modules register `displayPaymentReturn` and implement `hookDisplayPaymentReturn`
  (older code and docs say `paymentReturn`; the alias table lives in the database and was not readable
  in the source trees — use the canonical name).
- `displayOrderConfirmation` — params `order`; executed for every module, rendered as
  `$HOOK_ORDER_CONFIRMATION`. Guard with `$params['order']->module !== $this->name`. ps_cashondelivery
  still reads `$params['objOrder']` as a fallback for old cores; on the three targets only `order` is set.
- On the customer order-detail page use `displayOrderDetail` (see [[front-office]] for the Hummingbird
  note).

---

## 4. `PaymentModule::validateOrder`

### Signature per version `[core]`

```php
validateOrder(
    $id_cart, $id_order_state, $amount_paid,
    $payment_method = 'Unknown', $message = null, $extra_vars = [],
    $currency_special = null, $dont_touch_amount = false, $secure_key = false,
    Shop $shop = null            // ?Shop on 9.1
    /* , ?string $order_reference = null   — 8.1 and 9.1 only */
)
```

| Parameter | Meaning (from the code, not the docblock) |
|---|---|
| `$id_cart` | Cart to convert. Context cart/customer/language/shop/currency are **reloaded from it** inside the method. |
| `$id_order_state` | Initial state. Its `logable` flag decides whether a payment row is created and whether the amount check runs. |
| `$amount_paid` | Amount in the **order currency** (compared with `Cart::getOrderTotal(true, Cart::BOTH)`), despite the docblock saying "default currency". |
| `$payment_method` | Stored in `orders.payment` and on the payment row. Validated by `isGenericName`: no `<>{}` (and no `=` on 1.7.8/8.1). Max 255 chars on 9.1. |
| `$message` | Private `Message` attached to each order (`strip_tags` except `<br>`). |
| `$extra_vars` | Merged into the `order_conf` e-mail variables **and** passed to the first state e-mail; the key `transaction_id` is also stored on the `OrderPayment`. |
| `$currency_special` | Overrides the order currency id. Totals are still computed by the cart in the cart's currency, so pass `(int) $cart->id_currency` or `null` — anything else yields an order whose currency and amounts disagree. |
| `$dont_touch_amount` | Skips one `Tools::ps_round()` of `$amount_paid` inside `createOrderFromCart()`; that value only feeds the mismatch test, so the flag has no effect on stored totals. |
| `$secure_key` | Must equal `cart->secure_key` (= customer's key) or be `false`. Stored in `orders.secure_key` (`isMd5`, 32 chars) — do not pass your own token. `false` appends a "secure key is empty" warning to the order message. |
| `$shop` | Shop object; defaults to the cart's shop. |
| `$order_reference` | 8.1+: force the order reference instead of a random 9-letter one. Passing it on 1.7.8 is silently ignored by PHP (extra argument). |

Returns `true`; the created order id is `$this->currentOrder` (the **last** order when the cart was
split) and the common reference `$this->currentOrderReference`.

### Failure mode per version `[core]`

| Situation | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Module not active | `die()` with empty message | `die('Error processing order…')` | `PrestaShopException` |
| Cart not loaded / order already exists for the cart | `die(message)` | `die(message)` | `PrestaShopException` |
| Secure key mismatch | `die()` | `die(message)` | `PrestaShopException` |
| Order state cannot be loaded, order or payment cannot be saved, country inactive | `PrestaShopException` | same | same |

`die()` answers HTTP 200 with a text body — a webhook caller sees "success". Guard *before* calling:
`$this->module->active`, `$cart->orderExists()`, and wrap the call in `try { } catch (Exception $e)`.

### What it does, in order `[core]`

1. 9.1 only: hook `actionValidateOrderBefore` (`cart`, `customer`, `currency`, `id_order_state` by
   reference, `payment_method`) — fired with the *pre-reload* context.
2. Reloads context from the cart; loads the `OrderState`; checks module active, cart loaded,
   `!$cart->orderExists()`, secure key.
3. Builds packages (`Cart::getDeliveryOptionList()`, `getPackageList()`, `getDeliveryOption()`); if the
   stored delivery option is missing or invalid the **first valid option** is used silently.
4. Picks one reference for all orders; computes `cart_total_paid`.
5. Re-validates every cart rule (`CartRule::checkValidity`). An invalid rule is removed; then —
   - 1.7.8/8.1: if the *cookie* has a logged customer and the rule has a code → `Tools::redirect()` to
     the checkout (script ends, no order); otherwise logs and continues.
   - 9.1: the test is on `context->customer->id`, which the method has just loaded — so the redirect
     also fires inside a webhook, which then answers `302` and creates nothing.
6. Amount check: if the state is `logable` and `number_format(cart_total, precision) !==
   number_format(amount_paid, precision)` → `$id_order_state = PS_OS_ERROR`.
7. One `createOrderFromCart()` per package → `Order::add()`, `OrderDetail::createList()` (stock is
   decremented unless the state is `PS_OS_ERROR`/`PS_OS_CANCELED`), one `OrderCarrier` row.
   9.1 with the `improved_shipment` feature flag on: a single order plus `Shipment` rows instead.
8. If the *requested* state is `logable`: `Order::addOrderPayment($amount_paid, null, $transaction_id)`
   — **once**, on the last order; the payment is linked by order reference, not by order id.
9. Per order: private message; e-mail product list (9.1 fires `actionPaymentModuleProductVarTplAfter`);
   `createOrderCartRules()` (cart-rule usage, partial-use voucher + its `voucher` e-mail); customer
   message → customer thread; **hook `actionValidateOrder`** (`cart`, `order`, `customer`, `currency`,
   `orderStatus`); `ProductSale`; first `OrderHistory` (`changeIdOrderState(..., true)` then
   `addWithemail(true, $extra_vars)`) — this is where `actionOrderStatusUpdate`,
   `actionPaymentConfirmation` (states `PS_OS_PAYMENT`/`PS_OS_WS_PAYMENT` only), `actionSetInvoice`,
   `actionOrderStatusPostUpdate`, `actionOrderHistoryAddAfter` fire; optional switch to
   `PS_OS_OUTOFSTOCK_PAID|UNPAID`; the `order_conf` e-mail (skipped for `PS_OS_ERROR`/`PS_OS_CANCELED`,
   invoice PDF attached when the state has `invoice` and an invoice number exists); stock sync.
10. Sets `$this->currentOrder`; 8.1 and 9.1 fire `actionValidateOrderAfter` (`cart`, `order`, `orders`,
    `customer`, `currency`, `orderStatus`). Not on 1.7.8.

### Amount mismatch, in detail

- The check runs only for `logable` states. A "waiting for payment" state (`logable = 0`) never
  triggers it and never creates a payment row — that is the right initial state for redirect gateways.
- On mismatch the order goes to `PS_OS_ERROR`, **but** the payment row is still written with the
  amount received, stock is not decremented, no `order_conf` e-mail is sent, and
  `hookActionValidateOrder` still receives `orderStatus` = the state you *asked for* (the object is
  loaded before the override). Read `$params['order']->getCurrentState()` later, not `orderStatus`,
  when the distinction matters.
- Precision is `Context::getComputingPrecision()`, derived from the context currency and **memoised on
  the Context** at first use. In a webhook, calling `$cart->getOrderTotal()` before the context
  currency is the cart's currency caches the wrong precision for the rest of the request (think of a
  0-decimal currency on a shop whose default has 2).
- Sources of real-world mismatch: gateway amount formatted with a different rounding mode
  (`PS_PRICE_ROUND_MODE`) or type (`PS_ROUND_TYPE`: per item / per line / total); cart changed in
  another tab between redirect and return; a cart rule that expired meanwhile (step 5); fees added by
  the module outside the cart. For asynchronous flows pass the amount **the gateway reports**, never a
  fresh `getOrderTotal()` `[docs]` — a mismatch must land in "Payment error", not be hidden.

---

## 5. Order states

### Core states `[core]`

`config/config.inc.php` defines, on all three versions, a constant `_<KEY>_` =
`Configuration::get('<KEY>')` for each of these keys: `PS_OS_CHEQUE`, `PS_OS_PAYMENT`,
`PS_OS_PREPARATION`, `PS_OS_SHIPPING`, `PS_OS_DELIVERED`, `PS_OS_CANCELED`, `PS_OS_REFUND`,
`PS_OS_ERROR`, `PS_OS_OUTOFSTOCK`, `PS_OS_OUTOFSTOCK_PAID`, `PS_OS_OUTOFSTOCK_UNPAID`,
`PS_OS_BANKWIRE` (awaiting wire payment), `PS_OS_PAYPAL`, `PS_OS_WS_PAYMENT`,
`PS_OS_COD_VALIDATION`. Always read them with `Configuration::get('PS_OS_PAYMENT')`
etc. — ids differ between shops. Keys core code itself relies on: `PS_OS_ERROR`, `PS_OS_CANCELED`,
`PS_OS_PAYMENT`, `PS_OS_WS_PAYMENT`, `PS_OS_OUTOFSTOCK_PAID`, `PS_OS_OUTOFSTOCK_UNPAID`,
`PS_OS_SHIPPING`, `PS_OS_PREPARATION`. `PS_OS_PAYPAL` is a leftover and may be empty;
`PS_OS_COD_VALIDATION` is (re)created by ps_cashondelivery when missing `[native]`, so do not assume
it exists on a shop without that module.

### Create a custom state at install (idempotent)

```php
protected function installOrderState()
{
    $id = (int) Configuration::getGlobalValue('MYPAY_OS_PENDING');
    $state = new OrderState($id);
    if (Validate::isLoadedObject($state) && $state->module_name === $this->name && !$state->deleted) {
        return true;                              // reinstall: reuse, never duplicate
    }
    $state = new OrderState();
    $state->module_name = $this->name;
    $state->color = '#4169E1';
    $state->logable = false;      // order counted as valid/sold
    $state->paid = false;         // auto-register payment for the invoice remainder
    $state->invoice = false;      // generate the invoice
    $state->shipped = false;
    $state->delivery = false;     // generate the delivery slip
    $state->pdf_invoice = false;  // attach invoice PDF to the state e-mail
    $state->pdf_delivery = false;
    $state->send_email = false;
    $state->hidden = false;       // hidden from the customer's order history
    $state->unremovable = true;
    $state->deleted = false;
    $state->name = [];
    $state->template = [];
    foreach (Language::getLanguages(false) as $lang) {
        $state->name[(int) $lang['id_lang']] = 'Awaiting My pay payment';
        $state->template[(int) $lang['id_lang']] = '';
    }
    if (!$state->add()) {
        return false;
    }
    @copy(dirname(__FILE__) . '/views/img/os.gif', _PS_ORDER_STATE_IMG_DIR_ . (int) $state->id . '.gif');

    return Configuration::updateGlobalValue('MYPAY_OS_PENDING', (int) $state->id);
}
```

Verified in `classes/order/OrderState.php` on the three versions: `name` and `template` are multilang;
`name` is required, max 64 chars, `isGenericName`; `template` is `isTplName` (letters, digits, `_`,
`-`), max 64; `module_name` is `isModuleName`; `color` is `isColor`. Fill **every** installed language
(`Language::getLanguages(false)`), otherwise the state shows an empty label in that language. The icon
is `img/os/<id>.gif` (`_PS_ORDER_STATE_IMG_DIR_`).

**Never delete states on uninstall**: existing orders and their history point at the id. Keep the row
(optionally keep the configuration key too, so a reinstall finds it — the snippet above reuses it).

### State e-mails `[core]` (`OrderHistory::sendEmail`)

- Sent by `addWithemail()` when the state has `send_email = 1` and a `template` for the order language.
- Variables: `{lastname}`, `{firstname}`, `{id_order}`, `{order_name}`, `{followup}`,
  `{shipping_number}`, `{total_paid}`, + **`$module->extra_mail_vars`** of the module named in
  `order_state.module_name` (public array property, set it in the constructor like ps_wirepayment),
  + the `$template_vars` argument.
- Template lookup uses the core mail directory. 1.7.8 and 8.1 search only
  `themes/<theme>/mails/<iso>/`, the parent theme and `mails/<iso>/`. 9.1 adds a fallback that scans
  every `modules/*/mails/<iso>/` (`Mail::getTemplateBasePath`). Cross-version options: copy the
  module's `.html`/`.txt` into `mails/<iso>/` at install for every language, **or** keep
  `send_email = 0` and send your own mail from `actionOrderStatusPostUpdate` with the module's mail
  directory as `$templatePath` (see [[mail]]).

---

## 6. Asynchronous gateways (redirect / hosted page / QR)

### Who creates the order?

| Strategy | Flow | Trade-off |
|---|---|---|
| **A. Order first** | Validation controller creates the order in a non-`logable` "awaiting" state, then redirects to the gateway. Webhook/return only *changes the state*. | Stock reserved, order visible, cart frozen (customer cannot alter it mid-payment). Abandoned payments leave pending orders → needs an auto-cancel job. |
| **B. Order on confirmation** | Redirect with the cart id; the first valid confirmation (webhook or return) calls `validateOrder` with a paid state. | No junk orders, but cart may change during payment (amount check catches it → Payment error), stock may be gone, and two entry points race. |

Either way: the **server-to-server notification is the source of truth**; the browser return URL is
only UX (the customer may close the tab, and query parameters are forgeable). The return controller
should verify with the gateway (or wait/poll for the webhook) and then redirect to
`order-confirmation`.

### Idempotency and double-callback protection

Gateways retry and often call webhook and return URL within the same second.

- Existence checks available on all three `[core]`: `$cart->orderExists()` (uncached `COUNT(*)`),
  `Order::getIdByCartId($id_cart)` (int|false; shop-restricted; **query-cached on 1.7.8 and 8.1**,
  uncached on 9.1), `Order::getByCartId($id_cart)` (object|null). `Order::getOrderByCartId()` exists on
  1.7.8/8.1 only — gone in 9.
- A check-then-act is not a lock. Claim the cart first in a module table with a `UNIQUE` key
  (`id_cart` or the gateway reference): the losing `INSERT` fails and that request stops or just
  re-reads the result. See [[objectmodel-db]] for why `ps_configuration` cannot be the lock.
- Store the gateway transaction id and the last processed event; ignore events that do not move the
  order forward (paid → pending must be a no-op).
- Never call `validateOrder` twice for a cart: on 1.7.8/8.1 the second call `die()`s with HTTP 200.

### Webhook controller: build the context yourself

A webhook has no customer cookie: `FrontController::init()` gives an empty cart, an anonymous
customer, the shop default currency and a country guessed from the default/geolocation. Before any
total computation:

```php
$cart = new Cart((int) $idCart);
if (!Validate::isLoadedObject($cart)) { /* 404 + exit */ }
$ctx = Context::getContext();
$ctx->cart = $cart;
$ctx->customer = new Customer((int) $cart->id_customer);
$ctx->currency = new Currency((int) $cart->id_currency);   // before any getOrderTotal()
$ctx->language = new Language((int) $cart->id_lang);
$address = new Address((int) $cart->{Configuration::get('PS_TAX_ADDRESS_TYPE')});
$ctx->country = new Country((int) $address->id_country, (int) $cart->id_lang);
```

`validateOrder` reloads cart/customer/language/shop/currency itself, but not the country when taxes
are based on the invoice address, and not the memoised price precision.

Controller-level gates to neutralise (all `protected`/public on the three versions `[core]`):

```php
class MyPayWebhookModuleFrontController extends ModuleFrontController
{
    public $ssl = true;
    public $auth = false;

    protected function displayMaintenancePage() {}        // else 503 while the shop is in maintenance
    protected function displayRestrictedCountryPage() {}  // else geolocation may block the gateway IP

    public function postProcess()
    {
        $raw = file_get_contents('php://input');
        if (!$this->module->isValidSignature($raw)) {
            header('HTTP/1.1 401 Unauthorized');
            exit;
        }
        // … claim, load context, create/update order …
        header('Content-Type: application/json');
        exit(json_encode(['ok' => true]));
    }
}
```

Do not run the "module still authorised" loop (`Module::getPaymentModules()`) in a webhook: it
evaluates the anonymous visitor, and the money has already moved — always record the payment.

9.1 detail: `validateOrder` asks the service container for the feature-flag checker
(`$this->get(FeatureFlagStateCheckerInterface::class)`). Inside any front or admin controller a
container exists; in a bare CLI script that only includes `config/config.inc.php` and has no container
`Module::get()` returns `null` and the call fatals. Run background order creation through a module
front controller (or a Symfony command), see [[cron-cli-integrations]].

### Changing the state later

```php
$order = new Order((int) $idOrder);
if ((int) $order->current_state !== (int) $newState) {
    $history = new OrderHistory();
    $history->id_order = (int) $order->id;
    $history->changeIdOrderState((int) $newState, $order, true);
    $history->addWithemail(true, $mailVars);   // add() + state e-mail; use add() for no e-mail
}
```

`changeIdOrderState($state, $orderOrId, $use_existing_payment = false)` `[core]`:

- Fires `actionPaymentConfirmation` (`id_order`) when the new state is `PS_OS_PAYMENT` or
  `PS_OS_WS_PAYMENT`; `actionOrderStatusUpdate` **before** saving and `actionOrderStatusPostUpdate`
  after. Params: `newOrderStatus`, `id_order` on all three; `oldOrderStatus` only on 8.1 and 9.1.
- Stock and best-sales bookkeeping when `logable` flips or the order enters/leaves error/cancelled.
- Sets `orders.valid = new_state.logable`; creates the invoice when the state has `invoice` and none
  exists (`Order::setInvoice($use_existing_payment)`), the delivery slip when it has `delivery`.
- When the state has `paid = 1`: for each invoice whose remainder is > 0 it **creates an
  `OrderPayment` for the remainder** (method = module display name, no transaction id).
- It does **not** insert the history row — call `add()` / `addWithemail()` afterwards.
- `$use_existing_payment = true` makes `setInvoice()` attach payments already recorded for the order
  reference to the new invoice, so the remainder is 0 and no duplicate payment is created. That is
  what `Order::setCurrentState()` passes when the order has no invoice yet.
- For a split cart, loop over `Order::getByReference($order->reference)` (collection) — each sibling
  has its own state.

### Registering payments

`Order::addOrderPayment($amount, $payment_method = null, $transaction_id = null, $currency = null,
$date = null, $order_invoice = null)` on all three (+ `?int $id_employee` from 8.1). It writes an
`OrderPayment` keyed by **`order_reference`**, adds to `orders.total_paid_real`, and links to an
invoice only if you pass one.

`OrderPayment` fields `[core]`: `order_reference`, `id_currency`, `amount`, `payment_method`,
`conversion_rate`, `transaction_id` (254), `card_number`, `card_brand`, `card_expiration`,
`card_holder`, `date_add`; `id_employee` from 8.1. The `order_reference` field definition has
`size => 9` on **1.7.8 and 8.1** (255 on 9.1), so ObjectModel validation rejects a longer value there;
and the automatic payment created by a `paid` state stores `substr(reference, 0, 9)` on **all three**
(`OrderHistory::changeIdOrderState`), which no longer matches a longer order reference. Keep a custom
`$order_reference` ≤ 9 characters.

Two safe recipes for "pending → paid":

- Record first, then change state: `$order->addOrderPayment($amount, null, $txnId)` (pass the invoice
  if one already exists), then `changeIdOrderState($paidState, $order, true)`.
- Let the `paid` state create the payment, then stamp the transaction id on it
  (`$order->getOrderPaymentCollection()` → set `transaction_id` → `update()`), or listen to
  `actionObjectOrderPaymentAddAfter` as ps_checkout does `[native]`.

Doing both without `use_existing_payment` gives the classic double payment line in the back office.

### Refunds, cancellations, capture-later

Back-office refunds run through `src/Adapter/Order/CommandHandler/Issue*RefundHandler.php` and
`Refund/OrderSlipCreator.php` on all three `[core]`. Core never talks to the gateway — hook in:

| Hook | Params | Fired when |
|---|---|---|
| `actionProductCancel` | `order`, `id_order_detail`, `cancel_quantity`, `action` (`CancellationActionType`: 0 cancel, 1 standard refund, 2 partial refund, 3 return), `cancel_amount` (partial refund only) | once per order line |
| `actionOrderSlipAdd` | `order`, `productList`, `qtyList`; **9.1 adds `orderSlipCreated`** (the `OrderSlip`) | once per credit slip |
| `actionOrderStatusUpdate` / `PostUpdate` | see above | merchant sets "Refunded"/"Cancelled" by hand — refund handlers do **not** change the order state |

Cross-version way to get the refunded amount in `hookActionOrderSlipAdd`: take the newest row of
`OrderSlip::getOrdersSlip($order->id_customer, $order->id)` (exists on all three) and use its
`total_products_tax_incl + total_shipping_tax_incl`; on 9.1 `$params['orderSlipCreated']` is that slip.
Make the gateway call idempotent (key = credit-slip id) and store the gateway refund id; on failure
log and surface the error to the employee — the credit slip already exists.

Capture-later (authorise at checkout, capture at shipping): create the order in a custom
"authorised" state (`logable = 1`, `paid = 0`) so stock is reserved but no payment row is written;
capture in `actionOrderStatusPostUpdate` when the order reaches the merchant-chosen state, then
`addOrderPayment()` with the capture id. Void the authorisation when the order is cancelled.

---

## 7. Fees, currencies, display

**Payment fees / surcharges.** There is no fee slot in `Cart`/`Order`: `validateOrder` rebuilds every
total from the cart, and an `amount_paid` that includes a fee fails the amount check. Options, from
least to most invasive: absorb the fee in prices; add a hidden virtual "fee" product to the cart when
the option is chosen (taxable, appears on invoice, but pollutes catalog/statistics and must be removed
if the customer picks another method); edit the order after creation (`actionValidateOrder`) — touches
invoice totals and is fragile across versions. Check local law before surcharging at all.

**Currencies.** `checkCurrency($cart)` from ps_wirepayment `[native]` is the portable guard: compare
`$cart->id_currency` with `getCurrency($cart->id_currency)` (array in checkbox mode). For a
single-settlement-currency gateway use `radio` mode and convert the amount you *send to the gateway*
with `Tools::convertPriceFull($amount, $from, $to)`; keep the order in the cart currency and pass the
cart-currency amount to `validateOrder`.

**Back-office order page** (Symfony page on all three; hooks in
`src/PrestaShopBundle/Resources/views/Admin/Sell/Order/Order/` `[core]`): `displayAdminOrderTop`,
`displayAdminOrderSide`, `displayAdminOrderSideBottom`, `displayAdminOrderMain`,
`displayAdminOrderMainBottom` (just under the Payments block — where ps_checkout puts its panel),
`displayAdminOrder`, `displayAdminOrderTabLink` + `displayAdminOrderTabContent` — all receive
`id_order`. Toolbar buttons: `actionGetAdminOrderButtons` (`controller`, `id_order`,
`actions_bar_buttons_collection`); the button class is
`PrestaShopBundle\Controller\Admin\Sell\Order\ActionsBarButton` on 1.7.8,
`PrestaShop\PrestaShop\Core\Action\ActionsBarButton` on 9.1, both exist on 8.1 — branch on the version
as psshipping does `[native]`.

**PDF.** `HTMLTemplate::assignHookData()` fires `displayPDF<Template>` — `displayPDFInvoice`,
`displayPDFDeliverySlip`, `displayPDFOrderSlip`… — with `object` (e.g. the `OrderInvoice`) and
`smarty`; the output is `$HOOK_DISPLAY_PDF`. `displayInvoiceLegalFreeText` (`order`) fills the legal
text block of the invoice. PDF HTML goes through TCPDF: tables and inline styles only.

**E-mails with payment instructions.** `$extra_vars` keys are literal placeholders (`'{mypay_account}'
=> …`) usable in `order_conf` only if the merchant's template contains them — the stock template does
not. Reliable options: a module-owned state with its own template (state e-mail receives
`extra_mail_vars` + the `$extra_vars` of `validateOrder`), or a separate `Mail::send` from the module.

---

## 8. Other checkout situations

- **Terms checkbox / legal modules.** `ConditionsToApproveFinder` collects `termsAndConditions` hook
  results plus the default terms. Acceptance is enforced **only in JavaScript** (`core.js` disables the
  confirm button / the binary button); no PHP in core validates it. Do not render your own submit
  button outside the binary contract, and do not auto-submit the form — both bypass the terms.
- **Guest checkout.** The cart has a customer with `is_guest = 1`; everything above works. The
  confirmation page logs the guest out after rendering (`mylogout`), so a later return visit has no
  session; on **1.7.8** the confirmation page additionally requires the session customer to own the
  order — a customer coming back from the gateway in another browser lands on the history/login page
  although the order is fine. Show the result from your own controller in that case.
- **Split carts.** One cart can produce several orders sharing a reference (packages by carrier
  availability and, with `PS_SHIP_WHEN_AVAILABLE`, by stock; also by warehouse on 1.7.8/8.1 when
  advanced stock management is on). Payment rows
  belong to the reference; `Order::getOrdersTotalPaid()` sums siblings; state changes are per order.
  9.1 `improved_shipment` flag: one order, several shipments — do not assume either model.
- **Virtual carts.** `id_carrier = 0`, no carrier filter, no shipping step. Cash-on-delivery-like
  methods should return `[]` when `$cart->isVirtualCart()` `[native: ps_cashondelivery]`.
- **Zero total.** Modules are not asked; core's `PaymentFree` validates with `PS_OS_PAYMENT`, amount 0,
  `module = free_order`, via `order-confirmation?free_order=1`. A 100 % voucher therefore bypasses
  your module entirely.
- **Sandbox/live.** Keep two credential sets plus a mode switch in `Configuration`; derive endpoints
  from the mode in one method; show a visible "TEST MODE" note in `additionalInformation`; never fall
  back from live to sandbox on error. Verify webhook signatures in both modes.
- **Logging.** `PrestaShopLogger::addLog($msg, $severity, $errorCode, 'Cart'|'Order', $id, true)` (as
  core does in `validateOrder`) puts entries next to the object in Advanced Parameters > Logs. Log
  gateway reference, event type, decision; never log card data, full signatures or API keys.
- **PCI / SCA.** Never let card numbers reach PrestaShop: use redirect, an iframe, or the gateway's
  hosted fields inside `setForm()`/binary mode, and submit only a token. After 3-D Secure the customer
  returns on a new request — treat it exactly like the redirect return (verify server-side, idempotent).

### What ps_checkout does differently `[native]`

Binary payment options with buttons printed in `displayPaymentByBinaries`; order creation driven by its
own front controllers (`create`, `check`, `validate`, `DispatchWebHook`, `cancel`) rather than a form
POST; listens to `actionObjectOrderPaymentAddAfter`/`UpdateAfter` to map PrestaShop payments to gateway
captures and to `actionOrderStatusPostUpdate`; back-office panel in `displayAdminOrderMainBottom`;
invoice text through `displayInvoiceLegalFreeText`; friendly URLs through `moduleRoutes`. It is a
reference for an API-first gateway, not for a minimal module.

---

## 9. Minimal cross-version skeleton

Main class (add to §1/§2/§5 snippets):

```php
public function install()
{
    return parent::install()
        && $this->registerHook('paymentOptions')
        && $this->registerHook('displayPaymentReturn')
        && $this->installOrderState();
}

public function checkCurrency($cart)
{
    $orderCurrency = new Currency((int) $cart->id_currency);
    $allowed = $this->getCurrency((int) $cart->id_currency);
    if (is_array($allowed)) {
        foreach ($allowed as $row) {
            if ((int) $orderCurrency->id === (int) $row['id_currency']) {
                return true;
            }
        }
    }

    return false;
}

public function hookDisplayPaymentReturn($params)
{
    if (!$this->active || empty($params['order']) || $params['order']->module !== $this->name) {
        return '';
    }
    $this->smarty->assign(['reference' => $params['order']->reference]);

    return $this->fetch('module:mypay/views/templates/hook/payment_return.tpl');
}
```

`controllers/front/validation.php`:

```php
class MyPayValidationModuleFrontController extends ModuleFrontController
{
    public $ssl = true;

    public function postProcess()
    {
        $cart = $this->context->cart;
        $checkoutUrl = $this->context->link->getPageLink('order', true, null, ['step' => 1]);
        if (!Validate::isLoadedObject($cart) || !$cart->id_customer || !$cart->id_address_delivery
            || !$cart->id_address_invoice || !$this->module->active) {
            Tools::redirect($checkoutUrl);
        }
        $authorized = false;
        foreach (Module::getPaymentModules() as $module) {
            if ($module['name'] === $this->module->name) {
                $authorized = true;
                break;
            }
        }
        $customer = new Customer((int) $cart->id_customer);
        if (!$authorized || !Validate::isLoadedObject($customer) || !$this->module->checkCurrency($cart)) {
            $this->errors[] = $this->module->getTranslator()->trans(
                'This payment method is not available.', [], 'Modules.Mypay.Shop'
            );
            $this->redirectWithNotifications($checkoutUrl);
        }
        if (!$cart->orderExists()) {                       // double click / refresh
            try {
                $this->module->validateOrder(
                    (int) $cart->id,
                    (int) Configuration::getGlobalValue('MYPAY_OS_PENDING'),
                    (float) $cart->getOrderTotal(true, Cart::BOTH),
                    $this->module->displayName,
                    null,
                    [],
                    (int) $cart->id_currency,
                    false,
                    $customer->secure_key
                );
            } catch (Exception $e) {
                PrestaShopLogger::addLog('mypay: ' . $e->getMessage(), 3, null, 'Cart', (int) $cart->id, true);
                $this->errors[] = $this->module->getTranslator()->trans(
                    'Your order could not be created.', [], 'Modules.Mypay.Shop'
                );
                $this->redirectWithNotifications($checkoutUrl);
            }
        }
        Tools::redirect($this->context->link->getPageLink('order-confirmation', true, null, [
            'id_cart' => (int) $cart->id,
            'id_module' => (int) $this->module->id,
            'id_order' => (int) Order::getIdByCartId((int) $cart->id),
            'key' => $customer->secure_key,
        ]));
    }
}
```

For a redirect gateway, replace the final redirect with the gateway URL and add the webhook controller
of §6. Front-controller methods of the base classes carry no return types on any of the three
versions, so untyped overrides are safe.

---

## Traps

| # | What breaks | Where | Why | Safe pattern |
|---|---|---|---|---|
| 1 | Checkout page fatal "did not return expected class" | all | Handler returned a subclass of `PaymentOption`, a string, or an array of arrays | Return `[]` or an array of plain `PaymentOption` objects |
| 2 | Custom `setForm()` HTML vanishes | all | Zero or several `<form>` tags → decorator returns `false` | Exactly one `<form>`; put extra markup in `additionalInformation` |
| 3 | JS targets `#payment-form` / `#payment-payment-option-2-form` | Hummingbird vs Classic | Ids differ; Hummingbird repeats `payment-form` | Select `#pay-with-<radio id>-form form`, or give your own form an id via `setForm()` |
| 4 | Second callback prints text with HTTP 200 and stops | 1.7.8, 8.1 | `validateOrder` `die()`s when an order exists / module inactive / key mismatch; 9.1 throws | Check `orderExists()` and `active` first; `try/catch` anyway |
| 5 | Webhook answers 302, no order | 9.1 (cookie-less requests) | Invalid cart rule with a code triggers `Tools::redirect()` because `context->customer` was just loaded | Revalidate cart rules yourself before calling; on a 302 outcome record the payment and alert the merchant |
| 6 | Order ends in "Payment error" although paid | all | Amount check on `logable` states; precision memoised with the wrong currency; cart changed during payment | Set context currency before totals; pass the gateway amount; freeze the cart (strategy A) |
| 7 | `hookActionValidateOrder` thinks the order is paid | all | `orderStatus` param is the requested state even after the `PS_OS_ERROR` override | Compare with `Configuration::get('PS_OS_ERROR')` via the order's real state |
| 8 | Double payment lines | all | `addOrderPayment()` + a `paid` state without `use_existing_payment` | Pass `true` as third argument of `changeIdOrderState` (or let the state create the payment) |
| 9 | Payment rejected or not attached with a custom reference | 8.1, 9.1 | `OrderPayment.order_reference` size 9 on 8.1; `substr(…, 0, 9)` in the automatic payment on all | Custom `$order_reference` ≤ 9 chars (the argument does not exist on 1.7.8) |
| 10 | `Exception` on order save | all | `$secure_key` not a 32-char md5, or `$payment_method` with `<>{}` (`=` too before 9) | Pass `$customer->secure_key`; sanitise the method label |
| 11 | Method hidden after merchant adds a currency | all | Hand-made currencies get no `module_currency` rows | Tell the merchant (configuration-page warning as ps_wirepayment does with `Currency::checkPaymentCurrencies`) |
| 12 | Customer sent to login/history after paying | 1.7.8 | Confirmation page requires the session customer to own the order | Own return controller that shows the result when the session is gone |
| 13 | Webhook gets 503 or "restricted country" page | all | Maintenance mode / geolocation run in `FrontController::init()` | Override `displayMaintenancePage()` and `displayRestrictedCountryPage()` in the webhook controller |
| 14 | State e-mail "template is missing" | 1.7.8, 8.1 | State templates are looked up in core/theme mail folders only; 9.1 also scans module folders | Copy templates to `mails/<iso>/` at install, or send your own mail |
| 15 | Fatal in a CLI script calling `validateOrder` | 9.1 | Feature-flag lookup needs a container | Run through a module front controller or console command |
| 16 | Wrong carrier on the order | all | Missing/invalid delivery option → first valid option chosen silently | Validate the cart's delivery option before redirecting to the gateway |
| 17 | `OrderPayment::getByOrderId()`, `OrderHistory::getLastOrderState()`, `Order::getOrderByCartId()` undefined | 8.1 (first two), 9.1 (all) | Removed | `getByOrderReference()`, `$order->getCurrentState()`, `Order::getByCartId()` |
| 18 | Terms "accepted" assumed server-side | all | Only JS enforces the checkboxes | Treat the POST to your controller as untrusted; never auto-submit |

## Tips and tricks

- Use a non-`logable` state for "awaiting payment": no payment row, no amount check, no sale counted;
  `orders.valid` stays 0 so statistics and loyalty modules ignore the order until it is paid.
- Put `'transaction_id' => $ref` in `$extra_vars` when validating directly in a paid state — it lands
  on the `OrderPayment` without extra code.
- Define `$this->extra_mail_vars` in the constructor: every e-mail of a state owned by the module
  (including the ones a merchant triggers by hand from the back office) gets those placeholders.
- `Order::getByReference($ref)` returns a collection — iterate it instead of assuming one order.
- `$order->getOrdersTotalPaid() - $order->getTotalPaid()` is the still-due amount across siblings
  (used by ps_wirepayment's return hook).
- `PaymentModule::DEBUG_MODE` is a class constant (`false`); to trace `validateOrder` temporarily,
  flip it in a local override of the class, not in the module.
- Test the "option not shown" matrix by toggling one Preferences table at a time; the four tables are
  small enough to diff with SQL (`SELECT * FROM ps_module_currency WHERE id_module = …`).
- Version-specific hooks worth registering behind a version branch: `actionValidateOrderAfter` (≥ 8.1),
  `actionPresentPaymentOptions` (≥ 8.1, `paymentOptions` by reference — reorder/relabel options),
  `actionValidateOrderBefore` (9.1).

## Test checklist

- [ ] Option visible/hidden for: allowed vs. disallowed country, currency, carrier, customer group; virtual cart; guest.
- [ ] Zero-total cart shows only the free-order option; module untouched.
- [ ] Classic **and** Hummingbird (9.1): select option, additional info toggles, terms gate, place order.
- [ ] Order created once on double click, on refresh of the validation URL, and on webhook + return arriving together.
- [ ] Amount mismatch (edit the cart in another tab during payment) → "Payment error", merchant can see why.
- [ ] Expired voucher between redirect and callback (9.1 webhook path).
- [ ] Pending → paid: exactly one payment line with the transaction id; invoice generated once.
- [ ] Split cart (products with disjoint carriers): all sibling orders change state; totals add up.
- [ ] Partial refund, standard refund, product return → gateway called once each; failure surfaced.
- [ ] Webhook while the shop is in maintenance mode; webhook with a bad signature → 401, nothing written.
- [ ] State e-mail and `order_conf` in every installed language; placeholders resolved.
- [ ] Uninstall keeps order states; reinstall reuses them; Preferences rows recreated.
- [ ] 1.7.8: return from the gateway in a fresh browser session.

## Sources

- https://devdocs.prestashop-project.org/9/modules/payment/ — the four option shapes, "no submit button", "use the amount from the external system", signature advice — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.1/ — multi-shipment and discount feature flags are off by default — accessed 2026-12-23
- https://github.com/PrestaShop/paymentexample — official example module referenced by the docs (not re-read; cited as pointer) — accessed 2026-12-23
- Core files read per version: `classes/PaymentModule.php`, `classes/checkout/PaymentOptionsFinder.php`, `classes/checkout/CheckoutPaymentStep.php`, `classes/checkout/ConditionsToApproveFinder.php`, `src/Core/Payment/PaymentOption.php`, `src/Core/Payment/PaymentOptionFormDecorator.php`, `src/PrestaShopBundle/Service/Hook/HookFinder.php`, `classes/Hook.php`, `classes/module/Module.php`, `controllers/front/OrderConfirmationController.php`, `controllers/front/OrderController.php`, `classes/order/Order.php`, `OrderHistory.php`, `OrderPayment.php`, `OrderState.php`, `OrderSlip.php`, `classes/Mail.php`, `classes/Context.php`, `classes/controller/FrontController.php`, `src/Adapter/Order/**`, `themes/core.js`, `themes/classic/templates/checkout/**`, `themes/hummingbird/templates/checkout/**` (9.1)
- Native modules read: ps_wirepayment 2.1.3 / 2.2.1 and ps_cashondelivery 2.0.1 (main class + validation controller), ps_checkpayment 2.1.0 (hook list), ps_checkout 9.5 (hook list, binary template, order actions)

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
