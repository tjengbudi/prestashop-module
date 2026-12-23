# Indonesia Market — What a Module Must Handle

What a PrestaShop module has to get right for Indonesian merchants and shoppers: payment habits and gateway integration patterns, rupiah handling, addresses down to district level, courier shipping, chat-first selling, tax, regulation, language and the seasonal calendar — each mapped to what PrestaShop 1.7.8, 8.1 and 9.1 actually provide.
Read it before designing a payment, shipping, checkout or communication module for this market; pair it with [[module-archetypes]] (what each module kind must do) and [[merchant-expectations]] (general quality bar).

**How to read the facts.** Core behaviour is tagged `[core]` and was checked in 1.7.8.11, 8.1.6 and 9.1.4. Market, legal and numeric facts carry a source id (`[S…]`, listed under Sources) and the date of that source; they were read on 2026-12-23. Laws, rates, limits and fees change — **re-open the source before relying on a number**, and treat everything here as product-design input, not legal or tax advice. `[heuristic]` marks practitioner experience without a citable source. No payment, courier or messaging vendor is recommended; vendor pages appear in Sources only as evidence of a pattern. Rupiah amounts are written the local way (`Rp10.000.000`, dot = thousands separator); percentages and other decimals use a decimal point.

## 1. Payments

### 1.1 Methods shoppers expect

| Method | Shopper flow | What the module must model | Dated facts |
|---|---|---|---|
| Manual bank transfer | Places order, transfers from mobile banking to the merchant's account, then confirms or waits for the merchant to match the transfer | Bank account list, exact amount (often with a unique code, see 1.2), deadline, confirmation and manual/automatic matching | The real-time interbank rail (BI-FAST) runs 24/7, caps a transaction at Rp250 million (banks may set less) and caps the sender fee at Rp2.500 — central-bank page, undated, read 2026-12-23 `[S5]` |
| Virtual account (VA) | Gets a bank + account number created for this one order; pays from any channel of that bank; confirmation is automatic | VA number, bank code, amount, expiry, per-channel instructions, notification handling | VA is one of the "credit transfer" services of the national open-API payment standard (SNAP) `[S6]` |
| QRIS (national QR standard) | Scans a QR with any bank or e-wallet app, approves in the app | QR string or image, amount, expiry, a way to pay when the QR is on the same phone (save image / open app) | Mandatory standard for QR payments since 1 Jan 2020 `[S2]`; at most Rp10.000.000 per transaction, issuers may add daily/monthly caps `[S1]` (page undated, read 2026-12-23) |
| E-wallet | Redirect or deep link into the wallet app (QR on desktop), approve, return | Redirect/deeplink URL, return handling when the app does not come back to the browser, expiry | Wallet balance cap: Rp2.000.000 unregistered, Rp20.000.000 registered accounts (regulation of 24 Dec 2025) `[S11]` — large carts can exceed what a wallet holds |
| Card | Card form or hosted page, then an issuer authentication step | Tokenisation in the browser (card data never reaches the shop), authentication redirect, capture/void/refund | — |
| Paylater / instalments | Redirect to the lender for approval; result may arrive later | Same as redirect + pending state; eligibility limits come from the provider API, never hard-coded | — |
| Over-the-counter payment code | Gets a code, pays cash at a retail counter | Code, expiry, instructions | — |
| Cash on delivery (COD) | Pays the courier; the courier remits to the merchant later | See 1.5 and section 4 | A statistics-agency survey of e-commerce businesses (2024 data, reported 13 Dec 2025 by a secondary source) names cash/COD as the most-used payment method for 74.79% of them, bank transfer 16.61%, e-wallet 5.92%, QRIS 2.10%, cards 0.58% `[S13]` |

Legal frame for all of them: payments inside Indonesia must be made in rupiah `[S8]` and businesses must quote prices in rupiah only `[S9]` (law of 2011, central-bank regulation of 2015).

### 1.2 Manual transfer with a unique-amount code

The merchant has no gateway; the order is identified by its amount. Typical design: a 1–3 digit code is added to (or subtracted from) the total, the shopper transfers that exact amount, and the merchant — or a bank-statement checker — matches it.

- [ ] The order is created in an awaiting-payment state that is **not** `logable` (the core awaiting-wire-payment state or a module-owned one → [[payment-modules]]).
- [ ] The code is unique among **open** orders with the same base total, allocated inside a transaction, and released when the order is paid, cancelled or expired.
- [ ] The code is shown as its own line **before** the shopper confirms the order, on the confirmation page, in the e-mail and in the customer's order detail (`displayPaymentReturn`, `displayOrderConfirmation`, `displayOrderDetail`). If the charged amount differs from the displayed price, the trade-ministry price rule says the lowest applies `[S10]` — "subtract" designs are the safe default; "add" designs must be disclosed up front.
- [ ] Core has no payment-fee line. Keep the order totals untouched and store `unique_code`, `amount_expected`, `expires_at` and the confirmation data in a module table keyed by `id_order`. Reason `[core]`: moving an order to a state with `paid = 1` makes `OrderHistory::changeIdOrderState()` create an `OrderPayment` for whatever the invoice still lacks, so a custom "total ± code" payment row would be topped up or contradicted by core.
- [ ] Confirmation channel: a form (bank, sender name, amount, date, proof image with type/size validation, stored outside the web root or behind a controller) and/or a prefilled chat message (section 5). Confirmation ≠ payment: only the merchant or a verified bank feed moves the order to paid.
- [ ] Deadline and stock: core decrements stock when the order is created in any state other than error/cancelled, and puts it back when the order moves to cancelled `[core: OrderDetail, OrderHistory]`. Unpaid orders therefore hold stock until an expiry job cancels them — ship that job ([[cron-cli-integrations]]) and show the deadline with the time zone.
- [ ] Bank accounts are data, not code: several accounts, per-bank logo/name/holder, per-shop, editable without reinstall; an account removed from the list must stay readable on old orders.
- [ ] Money that arrives after cancellation or with the wrong amount is flagged for the merchant, never auto-matched.

### 1.3 Gateway (payment aggregator) integration patterns

An aggregator fronts many methods behind one contract. The patterns below are what such APIs expose; a module usually combines several.

| Pattern | What the server call returns | What the shopper sees | Module work beyond the call |
|---|---|---|---|
| Hosted-page redirect | Payment URL or token | Leaves the shop, pays, comes back to a return URL | `PaymentOption::setAction()` to a module front controller that creates the transaction and redirects; return page must cope with "paid", "pending", "cancelled" and "never came back" |
| Embedded popup / JS widget | Token for a provider script | Overlay on the checkout page with JS callbacks (success, pending, error, closed) | `PaymentOption::setBinary(true)` or an intermediate module page; script loaded only on checkout; callbacks only update the UI — state comes from the server |
| VA number | Bank code, VA number, amount, expiry | Instruction page with copy buttons and per-channel steps | Persist all four values; show them again in order detail and e-mail; countdown |
| QR string | `qrContent`-style text (or a ready image URL) | QR on screen, "save image" on mobile, countdown | Render the string as QR server-side or with a bundled library (no third-party QR image service: the string is payment data); refresh on expiry. The national API standard returns the QR as a string with an optional image `[S4]` |
| E-wallet deeplink | App link and/or web URL | App opens; return to browser is not guaranteed | "I have paid — check status" button; polling on the waiting page |
| Card with tokenisation | Client key for the provider's JS; token posted to the shop | Card fields hosted by the provider, then issuer authentication | Never log or store card data; handle the authentication redirect and its return |
| Payment code | Code + expiry | Instruction page | As VA |
| Direct bank API (no aggregator) | Whatever the bank exposes under the national standard | As VA / QR | Signature scheme of the standard: asymmetric SHA256withRSA for the access token, HMAC-SHA512 over `HTTPMethod:EndpointUrl:AccessToken:lowercase(hex(SHA-256(minified body))):Timestamp` for transactions `[S7]`; the standard is mandatory for providers `[S6]` |

In every pattern **the browser returning is not proof of payment**. Proof is a verified server-to-server notification, confirmed by a status query.

### 1.4 Notification, expiry and polling rules

- [ ] **When is the order created?** For asynchronous methods (VA, QR, payment code, paylater) create the order first, in a non-`logable` waiting state, then start the payment. Creating it only when the notification arrives means the cart may have changed meanwhile: `validateOrder()` compares the cart total with `$amount_paid` and, for a `logable` state, switches the order to the payment-error state on any difference `[core]`.
- [ ] Provider-side order id is unique per attempt (order reference or `id_cart` + attempt counter) and stored; a second attempt for the same order never reuses it `[heuristic]`.
- [ ] Notification endpoint = module front controller: no cookie/session assumptions, no CSRF token, POST body read raw; signature verified with `hash_equals()` before anything else; merchant id, amount (integer rupiah, section 2) and currency checked against stored values; then the status is re-queried server-side.
- [ ] Idempotent and order-safe: the same notification delivered five times changes the order once; "pending" arriving after "paid" is ignored; paid never goes back to waiting; concurrent delivery is serialised (row lock or unique transaction key).
- [ ] Answer 2xx only after the order state is persisted; any failure answers non-2xx so the provider retries; processing time stays well under the provider's timeout.
- [ ] Expiry: `expires_at` stored in UTC, displayed in the shop time zone with its abbreviation; a scheduled task cancels expired unpaid orders with `OrderHistory::changeIdOrderState()` (stock returns, see 1.2) and expires the provider transaction too.
- [ ] Polling as safety net: a scheduled status query for waiting transactions (with back-off and an age limit), a "check payment status" button for the shopper (order detail) and for the merchant (BO order page, `displayAdminOrderSide` / `displayAdminOrderMain`).
- [ ] Late or double payment (paid after cancel, paid twice): flagged in BO with the provider reference; refund path documented.
- [ ] Sandbox and production keys are separate settings; the server key never reaches a template; a "test connection" button validates keys and notification URL.
- [ ] Method availability follows provider limits fetched or configured as data (min/max amount per method, wallet caps, QR cap) — a method that cannot take the cart amount is hidden with no error.
- [ ] Bank holidays: clearing-based transfers stop on collective-leave days while the real-time rail keeps running (section 9) — expiry windows must not silently end inside a closure.

### 1.5 PrestaShop touchpoints `[core]`

| Need | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Offer the method | `paymentOptions` → `PaymentOption` (`setCallToActionText`, `setAction`, `setInputs`, `setForm`, `setAdditionalInformation`, `setLogo`, `setBinary`) | same | same |
| Filter/reorder methods of other modules | — | `actionPresentPaymentOptions` | `actionPresentPaymentOptions` |
| Restrict by currency / country / carrier | `PaymentModule::$currencies_mode`, `module_currency`, `module_country`, `module_carrier` (BO *Payment → Preferences*) | same | same |
| Instructions after ordering | `displayPaymentReturn` (paying module only), `displayOrderConfirmation`, `displayOrderDetail` | same | same |
| React to state changes | `actionOrderStatusPostUpdate`, `actionPaymentConfirmation` | same | same |
| Record a payment | `Order::addOrderPayment()`; `OrderHistory::changeIdOrderState()` + `addWithemail()` | same | same |
| Order reference | 9 random letters, column `VARCHAR(9)` | same + `actionGenerateDocumentReference` (must still fit 9 chars) | hook kept, column `VARCHAR(255)` |
| Find order from cart | `Order::getIdByCartId()` (`getOrderByCartId()` also exists) | same | `getIdByCartId()` only |
| COD reference module | not in the 1.7.8.11 build | `ps_cashondelivery` 2.0.1 (own waiting state, hidden for virtual carts) `[native]` | `ps_cashondelivery` 2.0.1 `[native]` |

COD specifics: core has no COD fee and no "COD allowed for this destination" rule. A COD module needs (a) eligibility by carrier/service, destination and cart value — courier COD has caps and fees (section 4), (b) the fee as a visible line the shopper accepts, (c) a state flow *awaiting COD → shipped → delivered-and-collected → remitted*, with the order becoming paid when the courier reports collection, not at checkout, and (d) refusal/return handling. Details of the payment-module contract → [[payment-modules]], [[orders-cart-pricing]].

## 2. Rupiah (IDR) in PrestaShop

Shoppers expect whole-rupiah prices with a dot as thousands separator and no decimals (`Rp150.000`). PrestaShop does **not** do that out of the box.

### 2.1 What core does `[core]` (identical on 1.7.8, 8.1 and 9.1 unless stated)

| Fact | Evidence | Consequence |
|---|---|---|
| The CLDR data bundled with core says `<info iso4217="IDR" digits="2" rounding="0" cashDigits="0" cashRounding="0"/>`; core reads only `digits` | `localization/CLDR/core/common/supplemental/supplementalData.xml` (same file at tags 1.7.8.11, 8.1.6, 9.1.4); `src/Core/Localization/CLDR/Reader.php` | A newly added IDR currency gets **2 decimals** |
| Adding IDR in BO or importing the Indonesia localization pack uses `AddCurrencyCommand`; without an explicit precision the handler takes the CLDR digits | `classes/LocalizationPack.php`, `src/Adapter/Currency/CommandHandler/AddOfficialCurrencyHandler.php` | Fresh Indonesian shops show `Rp150.000,00` until the merchant sets *Decimals* to 0 (BO *International → Localization → Currencies → IDR*) |
| `Currency::$precision` exists as an ObjectModel field and as the "Decimals" field of the BO currency form | `classes/Currency.php`, `src/PrestaShopBundle/Form/Admin/Improve/International/Currencies/CurrencyType.php` | A module can read it everywhere; it must not hard-code 0 or 2 |
| Display: max fraction digits = currency precision, min is clamped to max; locale `id-ID` uses decimal `,`, group `.`, pattern `¤#,##0.00`, symbol `Rp` | `src/Core/Localization/Locale/Repository.php`, `Specification/Number.php`; CLDR `main/id.xml` | Precision 0 → `Rp150.000`; precision 2 → `Rp150.000,00`. Formatting comes from the **language** locale: an English-language page shows `Rp150,000` |
| Computing precision = display precision (`ComputingPrecision::MULTIPLIER = 1`) | `Context::getComputingPrecision()`, `src/Core/Localization/CLDR/ComputingPrecision.php` | With Decimals = 0 every rounding step (unit price with tax, line, discount, shipping, total) is to the whole rupiah, following `PS_PRICE_ROUND_MODE` and `PS_ROUND_TYPE` |
| The Webservice currency resource treats an empty precision as "missing" and refills it from CLDR | `Currency::setIsoCodeForWebService()` (`empty($this->precision)`) | Precision 0 cannot be set for IDR through the Webservice — it comes back as 2. Set it in BO or with the ObjectModel |
| `Tools::displayPrice()` is removed on 9.1; `_PS_PRICE_COMPUTE_PRECISION_` / `_PS_PRICE_DISPLAY_PRECISION_` are defined (as 2) on 1.7.8 and 8.1 only | `classes/Tools.php`, `config/config.inc.php` | Format with `Tools::getContextLocale($context)->formatPrice($amount, 'IDR')`; round with `Tools::ps_round($v, Context::getContext()->getComputingPrecision())` |
| `Locale::formatPrice()` throws `LocalizationException` when the currency is not installed in the shop | `src/Core/Localization/Locale.php` | A module that always formats "in IDR" crashes on a shop where IDR is not installed — check first |
| Money columns are `DECIMAL(20,6)`; `Validate::isPrice()` accepts at most 10 integer digits; `currency.precision` is `int(2)` | `install-dev/data/db_structure.sql` at the three tags; `classes/Validate.php` | Totals up to Rp 9.999.999.999 validate; module tables should use `DECIMAL(20,6)` (or `BIGINT`) — a signed `INT` tops out at about Rp 2.1 billion |
| `order_invoice_tax.amount` is `DECIMAL(10,6)` (max 9999.999999) and receives the shipping and gift-wrapping tax amounts of an invoice | same SQL file; `OrderInvoice::saveCarrierTaxCalculator()` / `saveWrappingTaxCalculator()` | With taxed shipping, a shipping tax of Rp 10.000 or more does not fit: depending on the SQL mode the insert fails or the value is clipped, and the invoice tax breakdown is wrong. Test invoices with realistic rupiah amounts; shops that put shipping in a 0% tax rule are not affected |
| `conversion_rate` is `DECIMAL(13,6)` | same SQL file | With IDR as default currency a foreign rate such as 0.000061 keeps two significant digits (error up to about 1%). Multi-currency shops should not use IDR-based rates for anything exact; gateways that settle in IDR should be offered for IDR carts only |

### 2.2 What a module must do

- [ ] Read the precision at runtime (`$currency->precision` of the **order's** currency, not the context's when working in BO/cron).
- [ ] Send integer rupiah to payment and shipping APIs: `(int) round($amount)` — never `(int) $amount` (float 149999.9999 would become 149999).
- [ ] Detect "IDR with Decimals ≠ 0" on the configuration/diagnostics page and tell the merchant; when the shop total has a fraction, refuse or round **and store what was sent** so the notification amount can be compared.
- [ ] Compare amounts from notifications after rounding both sides to the currency precision (core does the same in `PaymentModule::validateOrder()`: a mismatch on a `logable` state sends the order to the payment-error state).
- [ ] Keep unique-amount codes, COD fees, insurance and admin fees as whole rupiah and store them in module tables next to `id_currency`; do not rewrite core order totals.
- [ ] Use the locale formatter for anything shown on a page or e-mail. For plain-text channels (chat, SMS) where a fixed Indonesian format is wanted regardless of page language, `'Rp' . number_format($amount, 0, ',', '.')` is the conventional form.
- [ ] Never parse a formatted price back into a number; `150.000` read as a float is 150.
- [ ] Rounding steps for percentage fees/discounts are defined (round half up to the rupiah) and identical in PHP, JS preview and the provider call.
- [ ] Tax-inclusive round prices: merchants enter the tax-inclusive price in BO; the stored tax-exclusive value has 6 decimals, so the rounded display stays round. A module that sets prices must do the same (compute tax-exclusive with 6 decimals), not round the tax-exclusive price.

## 3. Addresses and phone numbers

### 3.1 What core ships for Indonesia `[core]`

Install data and the Indonesia localization pack are identical at tags 1.7.8.11, 8.1.6 and 9.1.4 (`install-dev/data/xml/country.xml`, `state.xml`, `address_format.xml`, `localization/id.xml`):

| Item | Value | Note |
|---|---|---|
| Country `ID` | zone `Asia`, `call_prefix` 62, `contains_states` 1, `need_zip_code` 1, `zip_code_format` `NNNNN`, `display_tax_label` 1 | Postcode is validated as five digits when given |
| States | 34 provinces with ISO 3166-2 codes (`ID-AC` … `ID-YO`), **all in zone `Asia`** | The list predates the newest provinces (see 3.3) and contains typos ("Kepulauan Bangka Belitug", "Nusa Tengara Barat"); a module must not key on state names |
| Address format | `firstname lastname` / `company` / `vat_number` / `address1` / `address2` / `postcode city` / `State:name` / `Country:name` / `phone` | Editable by the merchant per country |
| Required address fields | first name, last name, address line 1, city, country (+ postcode and state because of the country flags) | **Phone is optional** until the merchant marks it required (BO *Customers → Addresses → required fields*) |
| Taxes in the pack | "PPN ID 10%" and "PPN ID 0%" with matching tax-rule groups | Outdated rate — see section 6 |
| Currency in the pack | IDR, numeric 360 | Precision comes from CLDR, see 2.1 |
| Language | `id`, locale `id-ID`, date formats `Y-m-d` / `Y-m-d H:i:s`, not RTL (`app/Resources/all_languages.json`) | Dates show as 2026-12-23 until the merchant changes the language's date format |

### 3.2 Model limits `[core]`

- The location hierarchy in core is **Country → State**, nothing below: `State` has `id_country`, `id_zone`, `iso_code` (7 chars), `name` (80), `active`. There is no city, district or sub-district entity.
- `Address` offers free text only: `city` (64), `postcode` (12), `address1` / `address2` (128 each), `other` (300), `phone` / `phone_mobile` (32 each, characters `+0-9. ()/-` only — no format check).
- `Customer` and `Address` both require `firstname` **and** `lastname` (no digits allowed). Shoppers with a single name have to repeat it or enter a placeholder; a module cannot relax this without overriding core validation — handle it in copywriting/help text, and never assume `lastname` is meaningful when building courier labels or greetings.
- Native shipping prices are resolved by **zone** (state zone first, then country zone — `Address::getZoneById()`); with all provinces in one zone there is a single nationwide price table unless the merchant creates zones per province. Anything finer (city/district) needs a carrier module → [[carrier-modules]].

### 3.3 The administrative hierarchy shoppers and couriers use

| Level | Local term | Where it can live in PrestaShop | Notes |
|---|---|---|---|
| 1 | Provinsi (province) | `State` | Core ships 34. Upstream CLDR subdivision data (ISO 3166-2 based) lists 38 province-level codes; missing from core: `ID-PD` Papua Barat Daya, `ID-PE` Papua Pegunungan, `ID-PS` Papua Selatan, `ID-PT` Papua Tengah `[S37]` (read 2026-12-23). They must be added as `State` rows by the merchant or the module |
| 2 | Kabupaten (regency) / Kota (city) | `Address::city` (free text) | The same name can exist as both a *kota* and a *kabupaten* — keep the type prefix `[heuristic]` |
| 3 | Kecamatan (district) | nothing in core | The level courier tariffs and rate APIs are usually keyed on (section 4) |
| 4 | Kelurahan / Desa (sub-district / village) | nothing in core | Needed by some couriers and for postcode lookup |
| — | Kode pos, 5 digits | `Address::postcode` | Postal operator: first digit = province, digits 2–3 = regency/city, digit 4 = district `[S28]` (undated page) |

Size of the data set, from the Home Affairs area-code decree of 2025 as reported by a secondary source: 416 regencies, 98 cities, 7285 districts, 8496 kelurahan and 75266 villages `[S27]`. The decree is re-issued periodically — a module that ships area data needs an update path.

### 3.4 How modules add district fields

| Approach | How | Trade-off |
|---|---|---|
| A. Extra fields + own table (recommended) | `additionalCustomerAddressFields` adds selects/autocomplete for city-regency, district (and sub-district); values validated in `actionValidateCustomerAddressForm`, saved in `actionSubmitCustomerAddressForm` to a table keyed by `id_address` holding the area **codes** (official code and/or courier area id). The module also writes the human-readable names into core fields (`city` = city/regency, `address2` = "Kel. …, Kec. …") | Works with invoices, e-mails, BO and exports without template changes; needs care because core does not persist the extra inputs and replaces a used address by a new row on edit (copy the codes to the new `id_address`) |
| B. Reuse core fields only | Replace the `city` input by a search box that fills `city`, `address2`, `postcode` and the state select | No schema, but no stable code for rate lookups — names must be re-matched each time, which breaks on spelling variants |
| C. Mis-use State as city | Import cities/regencies as `State` rows | Looks tidy, but breaks ISO codes, zone logic, tax rules by state and every integration that expects provinces — avoid |

Checklist for approach A:
- [ ] Area data is not shipped to the browser as one file (tens of thousands of rows): server-side search endpoint with debounce, cached; works without JavaScript for the province select at least.
- [ ] Search accepts postcode, sub-district, district or city name and returns the full chain so the shopper types once.
- [ ] Guest checkout, BO address creation and addresses created before the module was installed (no codes yet) are handled: the carrier module falls back to asking, not to a fatal error or a zero rate.
- [ ] Postcode stays editable; one sub-district can share a postcode with others and data sets disagree.
- [ ] Codes are stored together with the data-set version so a later data update can remap.
- [ ] Courier labels get province, city/regency, district, sub-district, postcode and phone as separate values.

### 3.5 Phone numbers

Numbering plan (ministerial regulation of 21 Sep 2018) `[S29]`: country code `62`, national trunk prefix `0`, national significant number up to 13 digits (15 in total with the country code); mobile numbers are the `08…` group and their length is set per operator — so validate "starts with `628` after normalisation, total length ≤ 15 digits", not a fixed length.

- The address form renders `phone` as an `<input type="tel">` on all three versions `[core: CustomerAddressFormatter]`; core accepts any mix of `+0-9. ()/-`.

- Core stores what the shopper typed (`08…`, `+62…`, `62…`, with spaces or dashes). Keep it; store a normalised copy in the module table: strip everything but digits; leading `0` → `62`; leading `8` (no prefix) → `62` + number; leading `62` kept. Reject results that do not start with `628` when a **mobile** number is required (messaging, courier pickup).
- Use `phone_mobile` first, then `phone`; both can be empty.
- Never show the normalised number back as if the shopper typed it; show the original.

## 4. Shipping

### 4.1 What the market expects and what core gives

| Topic | Expectation (dated facts) | Core support `[core]` (all three versions) | Module work |
|---|---|---|---|
| Courier and service choice | Several couriers, each with tiers (economy, regular, next-day, same-day/instant, cargo), shown with price and estimate before payment `[heuristic]` | One `Carrier` row per option; module carriers use `is_module`, `shipping_external`, `external_module_name`, `need_range`; price from `getOrderShippingCost($params, $shipping_cost)` / `getOrderShippingCostExternal($params)`, `false` hides the carrier | One carrier per courier **service**, created at install and kept in sync (`actionCarrierUpdate` gives the new id after a BO edit) → [[carrier-modules]] |
| District-level tariffs | Rate APIs take a destination id at sub-district level or a postcode, and weight in grams `[S31]`; trucking tariffs are per kg by destination city `[S30]` | Zone only (state zone, else country zone) | Destination code from the address extension (3.4); origin code as a setting; no quote until the address has a code |
| Weight | Charged weight is rounded by courier rules; one operator: below 1.3 kg counts as 1 kg, above as 2 kg; a trucking service has a 10 kg minimum `[S30]` | `PS_WEIGHT_UNIT` (the Indonesia pack sets kg), product/combination weight, `Cart::getTotalWeight()` | Convert from the configured unit to grams; default weight for products with weight 0; rounding tolerance per service as data |
| Volumetric weight | L × W × H (cm) ÷ divisor, the greater of actual and volumetric is charged; published divisors: 6000 (two operators) and 5000 (a trucking service) `[S30]` | Product `width`, `height`, `depth` in `PS_DIMENSION_UNIT`, present in cart product rows; core computes nothing volumetric | Divisor per service as data; multi-item carts are an approximation (sum of volumes) — say so in the docs; send dimensions when the rate API accepts them |
| Rate API (aggregator) | Pattern A: look up a destination id, then POST origin id, destination id, weight (g) and courier codes with an API-key header → list of services with cost and estimate. Pattern B: POST origin/destination as area id, postcode or coordinates plus an item list (weight g, dimensions cm) with a bearer token → price, duration range and a COD-availability flag per service `[S31]` | Carrier cost methods are called many times per page | Cache quotes per (origin, destination, weight bucket, courier set) with a short TTL; hard timeout; defined fallback (hide the carrier, or a merchant-set flat rate); never quote for an incomplete address |
| COD by courier | Published examples: handling fee 3% of the COD amount with a Rp5.000 minimum and remittance twice a week `[S32]`; an aggregator caps COD at Rp15.000.000 with 3/5/7-day disbursement options `[S31]`; when the recipient refuses, the sender decides about the return `[S30]` | No COD fee or cap concept | Eligibility per quote, fee line, cap check, remittance reconciliation, refused-parcel state (1.5) |
| Tracking number (*resi*) | Shoppers expect the number and live status in their account and by chat `[heuristic]`; an aggregator's tracking endpoint returns waybill, courier and status history for shipments booked through it `[S31]` | `OrderCarrier::tracking_number`; carrier `url` with `@` placeholder; `actionAdminOrdersTrackingNumberUpdate`; `OrderCarrier::sendInTransitEmail()` | Bulk entry/import of numbers, status sync by scheduled task, delivered → order state, tracking block in `displayOrderDetail` |
| Insurance | Optional or courier-mandated for valuable parcels `[heuristic]` | none | A visible, configurable fee line; never hidden inside the shipping price |
| Pickup request and labels | Booking a pickup and printing a label from the order list `[heuristic]` | `PS_SHOP_*` contact settings; order grid bulk actions ([[back-office]]) | Origin address with area code; label with province, city/regency, district, sub-district, postcode, phone as separate fields |
| Store pickup | Collect in store | `Store` entity, free carriers | Pickup point choice persisted per cart and order → [[carrier-modules]] |

### 4.2 Checklist for a courier-rate module

- [ ] Works with the 34 shipped provinces **and** with provinces the merchant added; no lookup by province name.
- [ ] Every API failure mode has a decision: timeout, unknown destination, overweight, zero-weight cart, mixed virtual/physical cart.
- [ ] The price shown in the cart estimate, at the delivery step and on the order is the same quote (stored with the cart), not three API calls that can differ.
- [ ] Free-shipping rules of the shop (`PS_SHIPPING_FREE_PRICE`, cart rules with free shipping) still win; 9.1 adds `actionOverrideShippingFreePrice` / `actionOverrideShippingFreeWeight`.
- [ ] Shipping tax is deliberately configured: taxed shipping with large rupiah amounts hits the invoice-tax column limit (section 2.1).
- [ ] Holiday closures and cut-off times are merchant settings that change the estimate text (section 9).

## 5. Messaging-first commerce

Chat is where much of the selling happens: 92.7% of internet users aged 16+ use WhatsApp each month (Digital 2027 country report) `[S35]`; a statistics-agency survey (2023 data, via a secondary source) found 95.33% of e-commerce businesses selling through instant-messaging apps and 1.77% through their own website `[S36]`. No native module or theme of the three versions renders a chat link `[native]` — this is always module territory.

### 5.1 Click-to-chat link `[S33]` (help-centre page, undated, read 2026-12-23)

| Purpose | Format |
|---|---|
| Open a chat with a number | `https://wa.me/<number>` — full international number, **no** `+`, leading zeros, brackets, dashes or spaces: `0812-3456-7890` → `6281234567890` |
| Chat with a prefilled message | `https://wa.me/<number>?text=<url-encoded text>` — encode with `rawurlencode()`; line breaks become `%0A` |
| Prefilled message, recipient chosen by the user | `https://wa.me/?text=<url-encoded text>` |

### 5.2 Where the link earns its place

| Placement | Hook(s) `[core]` | Prefilled content | Watch out |
|---|---|---|---|
| Product question | `displayProductAdditionalInfo`, `displayReassurance` | Product name, reference, selected combination, canonical URL | Combination changes re-render the block via `updatedProduct`; rebuild the link from the response, not from stale DOM |
| Floating contact button | `displayBeforeBodyClosingTag`, `displayFooter` | Page title + URL | Must not cover the cart/checkout buttons on a 360 px viewport; hide on checkout if it competes with payment widgets |
| Order by chat (no checkout) | `displayShoppingCart`, `displayExpressCheckout` | Cart lines, quantities, total | No PrestaShop order exists → no stock decrement, no invoice, no statistics. Offer it knowingly, or create the order first |
| Payment confirmation | `displayPaymentReturn`, `displayOrderConfirmation`, `displayOrderDetail` | Order reference, amount due, bank chosen | Reference and amount only — no address or e-mail in the URL |
| Tracking / after-sales | `displayOrderDetail`, `displayCustomerAccount` | Order reference, tracking number | Route to the right agent/number when several are configured |
| Contact page | `displayContactContent` (theme hook, 8.1 and 9.1 only) | — | On 1.7.8 use a CMS block or `displayFooter` |

Settings merchants ask for: several numbers with names/roles and working hours, round-robin or per-page routing, message templates with placeholders and per-language text, offline behaviour (hide vs "we reply at 08.00 WIB"), click statistics by placement, a toggle per placement.

### 5.3 Plain link or business messaging API?

| | Plain click-to-chat link | Business messaging platform (API) |
|---|---|---|
| Who sends the first message | The shopper (they tap, the app opens, they press send) | The business, server-to-server |
| Setup | A phone number | Business account, registered number, provider or direct API access |
| Consent | The shopper initiates | Opt-in is required before messaging a person `[S34]` |
| Content | Free text prefilled by the link, editable by the shopper | Outside an open conversation only pre-approved templates, each categorised as authentication, marketing or utility; a 24-hour customer-service window opens when the customer writes `[S34]` |
| Cost | None from the platform | Charged per delivered message by category and market since 1 Jul 2025; the pricing page announces further changes (1 Oct 2026 and 1 Jan 2027) `[S34]` — read it before quoting a cost to a merchant |
| Fit | Enquiries, order-by-chat, payment confirmation | Automated order/shipping notifications, payment reminders, abandoned-cart recovery |
| Module work | Number normalisation, templates, placements | Opt-in capture and storage (who, when, wording), template management, queue + retry, delivery-status webhook, per-message cost visibility, fallback to e-mail |

- [ ] Automated messages are triggered from `actionOrderStatusPostUpdate` / `actionValidateOrder` into a **queue**, never sent inline in the hook (a slow API must not slow or break checkout).
- [ ] The opt-in is its own unticked checkbox with its own wording (`additionalCustomerFormFields` or a checkout field), stored with timestamp — not derived from the newsletter flag; it is exported and erased through the `psgdpr` hooks ([[merchant-expectations]]).
- [ ] Phone normalisation follows 3.5; numbers that do not normalise to `628…` are skipped and reported, not guessed.

## 6. Taxes and invoices

| Topic | Fact (source, date) | PrestaShop side `[core]` | Module implication |
|---|---|---|---|
| VAT (PPN) rate | Statute: 11% from 1 Apr 2022, 12% no later than 1 Jan 2025 `[S14]`. Finance-ministry regulation of 31 Dec 2024 (in force 1 Jan 2025, shown as in force on 2026-12-23): 12% applied to a tax base of 11/12 of the selling price for non-luxury goods — the amount equals 11% of the price — and the full 12% base for luxury goods `[S15]` | The Indonesia localization pack still creates "PPN ID 10%" and 0% rules on all three versions; one `Tax` holds one rate | Never hard-code a rate; read tax from the order/cart. Tell merchants the pack's rate is outdated. How the 12% × 11/12 construction must appear on a tax invoice is a question for the merchant's tax adviser |
| Who charges VAT | Businesses above Rp 4.8 billion annual turnover must register as VAT-able entrepreneurs (regulation of 20 Dec 2013, threshold unchanged by the 2023 procedural regulation) `[S16]` | `PS_TAX` can be off; tax rules can be 0% | Many small merchants charge no VAT: every feature must work with taxes disabled and must not print "incl. PPN" by itself |
| Price display | Price information must state whether tax and other costs are included `[S10]` (regulation of 2013); no rule requiring tax-inclusive display was found | Country `ID` has `display_tax_label` = 1; per-group price display method (`Group::getPriceDisplayMethod()`), `PS_TAX_DISPLAY` | Prices rendered by a module go through the presenter values / `Product::getTaxCalculationMethod()` and keep the tax label; fees added by the module say whether they include tax |
| Retail tax invoice | Tax-office regulation of 22 May 2025: sales to end consumers, including online, are retail; the invoice may be a receipt or electronic, must show seller name/address/tax number, goods, price and discounts, VAT charged (may be included in the price), and a code/serial/date; buyer identity may be omitted `[S17]` (read from a copy hosted by a tax firm) | PDF invoice (`PS_INVOICE`, prefix/number settings), `displayPDFInvoice` (built as `'displayPDF' . $template`), `displayInvoiceLegalFreeText`, shop details in `PS_SHOP_DETAILS` | An invoice-customising module exposes seller tax number and VAT wording as settings; it does not claim to produce an official e-invoice |
| Buyer tax number | — | `Address::vat_number` is part of the shipped address format for `ID`; `dni` exists for an identity number | Reuse those fields before adding new ones |
| Marketplace income-tax collection | A 2025 finance-ministry regulation designates marketplace operators as collectors of 0.5% income tax on sellers' turnover; the tax office postponed its application to 1 Nov 2026 (announcement of 6 Aug 2026); later status not confirmed `[S18]` | — | Relevant to multi-vendor/marketplace modules only: keep per-seller turnover and a configurable withholding line; re-check the status |

## 7. Regulation that shapes module features

| Rule (source, date) | What it says | Feature consequence |
|---|---|---|
| Personal Data Protection Law, 17 Oct 2022; transition ended 17 Oct 2024 `[S19]` | Processing needs a legal basis (explicit consent, contract, legal duty, …); rights to information, correction, access/copy, deletion, consent withdrawal; breach notice in writing within 3 × 24 hours to data subjects and the authority | Consent capture with wording and timestamp; export/erase handlers for every module table holding personal data; minimal data in logs and URLs; a breach-contact setting is the merchant's process, not the module's |
| Implementing government regulation, 16 Jul 2026, effective 6 months later `[S20]` (read from an unofficial mirror — verify in the official gazette) | Repeats the 3 × 24 h breach notice and sets 3 × 24 h deadlines for correction and access requests | Data-request tooling must be fast: one-click export per customer |
| E-commerce government regulation, 25 Nov 2019 `[S21]` | Seller must give true, clear identity and product information; provide a complaint service with contact, procedure and resolution time; the offer must show specification, price, payment mechanism and deadline, delivery mechanism, risks; an order must be answered with a storable confirmation; consumer contracts in Indonesian; at least 2 working days after receipt for exchange or cancellation on listed grounds (mismatch, late delivery, hidden defect, damage, expiry) | Identity/complaint block in footer and e-mails; payment deadline and delivery mechanism visible before ordering; order confirmation e-mail always sent; terms available in Indonesian; return-request flow that fits the 2-day minimum (`PS_ORDER_RETURN`, `PS_ORDER_RETURN_NB_DAYS`) |
| Trade-ministry e-commerce regulation of 8 Jun 2026, which revoked the 2023 one `[S22]` | A merchant selling through its own website/app is "Retail Online"; a business licence is required; listings must show, where applicable, the standard/registration number, halal certificate number, product registration numbers, and domestic or foreign origin | Product-level fields for licence/registration/halal numbers and origin (features or a module table) shown on the product page and in feeds |
| Electronic-system-operator registration (ministerial regulation of 2020, government regulation of 2019) `[S23]` | Private operators of sites used to offer or trade goods/services must register, before the system is used | A footer slot for the registration mark/number; nothing to automate |
| Halal product assurance (government regulation of 17 Oct 2024 as amended 14 Oct 2026) `[S24]` | Certification already mandatory for food/drink of medium and large businesses since 18 Oct 2024; micro and small food/drink, cosmetics, supplements and listed consumer goods have until 17 Oct 2028; certified products must carry the halal label; products from non-halal materials must state that they are not halal | Per-product halal status (certified + number / not halal / not applicable) with a badge and filter; never a shop-wide "halal" badge by default |
| Food-and-drug agency regulation on online distribution, 19 Jul 2024 `[S25]` | Drugs and food sold online need a marketing authorisation; the system must show the seller's traceable identity, label data and the authorisation number; prescription drugs must not be displayed for advertising or sale on public systems; an annex lists products banned from direct online sale | Authorisation-number field shown on the product page; ability to block categories from catalogue feeds and promotions |
| Consumer Protection Law, 20 Apr 1999 `[S26]` | Right to correct, clear, honest information; goods must come with information/instructions in Indonesian | Indonesian content is a requirement, not a nicety: translatable fields for everything a module prints |
| Price-display regulation, 29 Jul 2013 `[S10]` | Prices in rupiah; rounding to circulating denominations allowed if disclosed at payment; online prices must be easy to access; if displayed and charged prices differ, the lowest applies | No silent rounding, surcharges or unique codes — every difference from the displayed price is shown before the order is placed |
| Rupiah obligation `[S8]` `[S9]` | Domestic payments in rupiah; prices quoted only in rupiah | A currency switcher on a shop selling inside Indonesia is a legal question for the merchant; payment modules for domestic methods accept IDR carts only |

## 8. Language and localisation

| Topic | Evidence | What to do in a module |
|---|---|---|
| Core language | `id` — "Bahasa Indonesia (Indonesian)", locale `id-ID`, not RTL — is in `app/Resources/all_languages.json` on all three versions `[core]` | Test with the language installed **and** set as default; also set it as the employee's BO language once to see the module's configuration page in Indonesian |
| Core translation coverage | Official language packs exist for the three versions; measured on 2026-12-23 the 9.1.4 Indonesian pack held 6554 translation units against 8296 in the French pack (about 79%), the 8.1.6 pack 6801 and the 1.7.8.11 pack 8013 `[S43]` | Expect untranslated core strings around the module; that is not the module's bug, but the module's own strings must be complete |
| Module strings | Classic system reads `translations/id.php` in the module, and a theme copy under `modules/<name>/translations/`, on all three versions `[core: Translate.php]`; the newer catalogue system → [[translations]] | Ship Indonesian for every FO string, e-mail and the most-used BO strings; keep sentences whole (no concatenation — word order differs from English) |
| E-mails | Core picks the template of the recipient's language, then the default language, then `en` ([[mail]]) | Ship `mails/id/` for each module template (HTML and text); an English mail to an Indonesian shopper reads as a scam `[heuristic]` |
| Dates | The shipped date formats for `id` are `Y-m-d` and `Y-m-d H:i:s` `[core]`; CLDR patterns for the locale are day-first (`d MMMM y`, short `dd/MM/yy`, `d/M/yy` since CLDR 49) `[S37]` | Use `Tools::displayDate()` (signature differs per version → [[cross-version-patterns]]) so the merchant's format applies; for deadlines print day, month name, time **and** zone |
| Time zones | One shop time zone (`PS_TIMEZONE`); the installer offers `Asia/Jakarta`, `Asia/Pontianak`, `Asia/Makassar`, `Asia/Jayapura`; the bundled locale data abbreviates the western zone as WIB `[core]` | Store instants in UTC; show deadlines and campaign times with the zone abbreviation; never rely on the browser's zone for a payment deadline |
| Numbers and prices | Decimal comma, dot for thousands, `Rp` prefix `[core: bundled CLDR]` | Section 2; never format in JavaScript with a hand-made pattern |
| Names | First and last name are both mandatory in core (section 3.2) | Greetings use the first name only; labels and exports must survive a repeated or placeholder last name |
| Mobile first | 84.31% of surveyed internet users name the smartphone as their access device; internet penetration 81.72% (industry-association survey, fieldwork Feb–Mar 2026) `[S12]` | Design and test at 360 px first; tap targets, numeric keypad for phone/postcode/amount inputs, copy buttons for account numbers, light pages on slow mobile data ([[performance]]) |
| Marketplace-shaped habits `[heuristic]` | Shoppers learned e-commerce on marketplaces and chat | Shipping cost per courier visible early; vouchers and free-shipping thresholds; COD; chat with the seller; order status timeline with tracking number; "pay before" countdown |

## 9. Seasonality and operations

| Event | Dated facts | Effect | Module consequence |
|---|---|---|---|
| Ramadan and Idul Fitri (Lebaran) | 2026: Ramadan began 19 Feb; Idul Fitri 21–22 Mar with collective leave 20, 23, 24 Mar. 2027: Idul Fitri 10–11 Mar with collective leave 9, 12, 15 Mar (joint ministerial decree announced 15 Sep 2026); dates move earlier each year and the 2027 start of Ramadan was not yet fixed `[S39]`. The religious-holiday allowance must be paid at least 7 days before the holiday `[S41]` | Demand peak in the weeks before, then a logistics pause | Schedulable campaigns; shipping estimate text and "last order date for delivery before the holiday" as merchant settings; payment deadlines that account for closures |
| Bank operations on leave days | Lebaran 2026 (18–24 Mar): the large-value and clearing systems did not operate, the real-time rail ran fully. Year end: both closed on 24, 25 Dec 2026 and 1 Jan 2027 `[S40]` | Clearing-based transfers arrive after the closure | Manual-transfer deadlines configurable in hours **and** extendable over closure days; merchant notice on the confirmation page |
| National online shopping day (Harbolnas, 12.12) | 2026 edition 10–16 Dec with a Rp 40 trillion target; 2025 realised Rp 36.4 trillion, +17% on 2024 (trade-ministry releases of 4 Dec 2026 and Jan 2026) `[S38]` | Traffic and order spikes, heavy voucher use | Countdown/flash-sale features must be cache-safe and stock-safe; cart rules with `date_from`/`date_to`, quantity and per-user limits are the core tools ([[orders-cart-pricing]]) |
| Double-date campaigns (9.9, 10.10, 11.11) `[heuristic]` | Marketplace campaign habit, no official source | Same as above, monthly rhythm | A reusable campaign scheduler beats a one-off banner |
| Courier holiday schedules `[heuristic]` | Announced per courier each year; no stable source | Pickups stop or slow for several days | "Non-shipping days" calendar that feeds estimates, the checkout notice and automated messages |

Campaign times are evaluated in the shop time zone: a sale "starting at midnight" starts at midnight of `PS_TIMEZONE`, which is one or two hours off for shoppers in the central and eastern zones — print the zone.

## 10. Checklist — module ready for Indonesia

**Currency**
- [ ] Works with IDR at Decimals = 0 and warns (or copes) at Decimals = 2; no hard-coded precision; integer rupiah sent to every API.
- [ ] Prices formatted by the core locale; no JS re-formatting; no parsing of formatted prices.
- [ ] Module money columns hold at least Rp 9.999.999.999; tested with a cart above Rp100.000.000.

**Payments**
- [ ] Each offered method has a waiting state, instructions repeated in confirmation page / e-mail / order detail, an expiry, and a status-check path.
- [ ] Notifications verified, idempotent, order-independent; return URL never marks an order paid.
- [ ] Unpaid orders expire and release stock; late payments are flagged.
- [ ] Limits per method are data; methods that cannot take the amount are hidden.
- [ ] Unique codes, COD fees and admin fees are shown before the order is placed.

**Address and phone**
- [ ] District-level destination captured with stable codes; survives address edit (new `id_address`), guest checkout and BO-created addresses.
- [ ] Provinces added after the 34 shipped ones are supported.
- [ ] Phone normalised to `62…` in a module column; original kept; phone required only if the merchant made it required or the feature needs it (then validated with a clear message).
- [ ] Single-name customers are not blocked by the module's own validation.

**Shipping**
- [ ] One carrier per courier service; quotes cached, time-boxed, with a fallback.
- [ ] Weight unit conversion, zero weight default, volumetric divisor per service.
- [ ] COD eligibility, fee and cap per quote; tracking number stored through `OrderCarrier`; statuses synced.

**Communication**
- [ ] Chat links use the international number format and `rawurlencode()`d text; templates per language; placements switchable.
- [ ] Automated messages only with stored opt-in, sent from a queue, with e-mail fallback.
- [ ] All FO strings and e-mails exist in Indonesian; dates carry month names and time zone.

**Tax and compliance**
- [ ] Runs with taxes disabled, with an 11% rule and with a 12% rule; no rate in code.
- [ ] Fees state whether they include tax; invoices keep core numbering.
- [ ] Personal data in module tables is exportable and erasable; consent is recorded.
- [ ] Product-level compliance data (halal status/number, authorisation numbers, origin) has a home if the module touches product display or feeds.

**Operations**
- [ ] Holiday/closure calendar affects estimates and deadlines.
- [ ] Campaign features are schedulable and survive full-page caching.
- [ ] Usable on a 360 px screen with one hand; copy buttons for numbers the shopper must retype elsewhere.

## 11. Elicitation questions

Ask the merchant or the module owner before designing:

1. Which payment methods do your customers use today, and through what — your own bank accounts, a gateway, the courier (COD)? Which one causes the most manual work?
2. For manual transfers: how do you match a transfer to an order now (unique amount, proof by chat, bank statement)? Who confirms, and how fast outside office hours?
3. How long may an unpaid order hold stock? What should happen to a payment that arrives after cancellation?
4. Is IDR your only currency? Are decimals for IDR already set to 0 in the shop?
5. Do you charge VAT (registered above the turnover threshold) or not? Are your catalogue prices tax-inclusive?
6. Which couriers and service tiers do you ship with, from how many origins? Do you already have an account with a rate/booking API?
7. Do you need district-level shipping rates at checkout, or is a per-province table enough for your catalogue?
8. Are your product weights and dimensions filled in? What should a product without weight cost to ship?
9. Do you offer COD? Up to what order value, to which areas, and who pays the COD fee? What happens when a parcel is refused?
10. Who enters tracking numbers, how many per day, and where do customers expect to see them?
11. Which chat numbers serve which purpose (sales, payment confirmation, after-sales), and during which hours?
12. Should customers be able to order by chat without checkout — and if so, how do those orders reach your stock and reports?
13. Do you want automated messages (order, shipment, payment reminder)? Do you have a business messaging account and a place to record opt-in?
14. Do you sell regulated goods (food, drugs, cosmetics, supplements) that need authorisation or halal information on the page?
15. Which company identity, complaint contact and registration marks must appear in the footer and e-mails?
16. What is your Ramadan/Lebaran and 12.12 plan — campaign dates, last shipping day, closure days?
17. Which languages does the shop run, and who maintains the Indonesian texts?
18. What share of your visitors is on mobile, and on which pages do they drop off?

## Traps

- **IDR shows two decimals on a fresh shop.** Core's bundled CLDR gives IDR 2 digits on 1.7.8, 8.1 and 9.1; upstream CLDR switched IDR to 0 digits in release 48 `[S37]`. Browsers, Node and PHP `intl` built on newer data therefore format IDR without decimals while PrestaShop prints `,00` — any price formatted in JavaScript (`Intl.NumberFormat`) or with PHP's `NumberFormatter` can disagree with the page. Use server-formatted strings from the core locale only.
- **Precision 0 cannot be written through the Webservice** — `empty(0)` refills it from CLDR (section 2.1). Provisioning scripts must use BO or the ObjectModel.
- **`(int)` on a float amount truncates.** `(int) 149999.99999` is 149999; gateways then report an amount mismatch that nobody can reproduce. Round first.
- **Shipping tax of Rp 10.000 or more overflows `order_invoice_tax.amount`** (`DECIMAL(10,6)`) on all three versions. It only shows up with taxed shipping and realistic rupiah amounts — demo data in EUR never triggers it.
- **Hard-coded tax rate.** The shipped pack says 10%, the statute says 11% then 12%, the current regulation computes 12% on 11/12 of the price. Any constant in code is wrong at some point.
- **Province list is not the country's.** 34 shipped, 38 in current ISO-based data, two names misspelled. Match provinces by ISO code, and let the merchant map unknown ones.
- **Using `State` rows for cities** breaks zones, tax-by-state and every integration expecting ISO province codes.
- **Editing a used address creates a new address id** — district codes keyed on `id_address` vanish unless the module copies them in `actionSubmitCustomerAddressForm` / on object add.
- **`actionValidateCustomerAddressForm` return value**: on 1.7.8 and 8.1 any non-empty return is cast to bool; on 9.1 only a strict `false` invalidates. Return an explicit boolean → [[hooks]].
- **Phone is optional by default** and free-format; a COD, courier-booking or chat-notification feature that assumes a valid mobile number fails for real orders.
- **Last name is mandatory in core.** Rejecting "same as first name" or a dash in the module's own validation locks out single-name customers.
- **Treating the gateway return URL as success.** Shoppers close the wallet app, the tab, or pay hours later by VA. Without notification handling and polling, paid orders stay "awaiting payment" — the top support ticket of this market `[heuristic]`.
- **Creating the order at notification time** lets a changed cart produce a total mismatch and a payment-error order although the money arrived (1.4).
- **Unpaid orders hold stock.** Without an expiry job, a flash sale sells out to shoppers who never pay.
- **`Order::getOrderByCartId()` is gone on 9.1**; use `Order::getIdByCartId()` (all three).
- **Order reference is 9 characters on 1.7.8 and 8.1** — do not append suffixes to it in core columns; keep provider ids in a module table.
- **QR on the same phone.** A shopper on mobile cannot scan their own screen; without "save image" or an app link the method is unusable for most visitors `[heuristic]`.
- **Chat link with `+`, spaces or a leading 0** does not open the right chat; build it from the normalised number only.
- **"Order by chat" without an order** leaves stock, invoices and statistics untouched — merchants discover it at stock-taking.
- **Business-API messages without opt-in or outside templates** are rejected by the platform `[S34]`; newsletter consent is not messaging consent.
- **Dates as `2027-03-10` and deadlines without a zone** — the shipped date format is ISO-style and the country has three time zones.
- **Citing a law by memory.** In 2026 alone the trade-ministry e-commerce regulation was replaced and the halal deadlines moved `[S22]` `[S24]`. Put dated facts in configuration and documentation, not in code.

## Tips and tricks

- Ship a **diagnostics panel** for this market: IDR installed? Decimals = 0? default country `ID`? Indonesian language active? provinces count? phone required? weight unit? shop time zone? cron last run? notification URL reachable? Each line with a fix link.
- Keep one **normalised-phone helper** and one **rupiah-integer helper** in the module and route every chat link, courier call and gateway call through them; unit-test them with `0812…`, `+62 812…`, `62812…`, `812…`, landlines, empty, and with 149999.99999.
- Store **area codes plus the data-set version**; expose "re-map addresses" as a maintenance action after a data update.
- Persist the **chosen shipping quote** (service code, price, estimate, COD flag) with the cart, and copy it to a module table at `actionValidateOrder` — support can then answer "why this price".
- For manual transfer, a **prefilled chat confirmation** ("Order ABCDEFGHI, Rp150.123, transferred to <bank>") gets more confirmations than a web form; keep both.
- Make every **instruction block reusable**: the same partial renders VA/QR/transfer instructions on the confirmation page, in order detail and in the e-mail variables (`actionGetExtraMailTemplateVars`).
- Put **limits and fees in data with an "as of" note** in the BO help text (QR cap, wallet cap, COD fee, volumetric divisor), so the merchant can correct them the day a rule changes.
- Offer a **closure calendar** once and let shipping estimates, payment deadlines and automated messages read from it.
- When a courier or gateway API is down, **degrade visibly in BO and quietly in FO**: hide the option, log once per interval (`PrestaShopLogger`), show a BO notice.
- Test data: one order per province group (western, central, eastern), a cart above Rp100.000.000, a guest order, a single-name customer, an address created in BO, a product with weight 0, and taxes on/off.

Only for multistore-aware modules: bank accounts, chat numbers, origin address/area code, gateway keys and the closure calendar are per-shop values; unique-code allocation must be unique across shops that share a bank account.

## Sources

Regulatory and market sources were read on 2026-12-23; each line gives the document date where the page states one. Re-check before relying on any number.

- `[S1]` https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/kanal-layanan/QRIS/default.aspx — central bank QRIS page: per-transaction limit, modes, fee table (undated) — accessed 2026-12-23
- `[S2]` https://www.bi.go.id/id/publikasi/peraturan/Documents/padg_211819.pdf — QRIS regulation PADG 21/18/PADG/2019 (16 Aug 2019): mandatory use, static/dynamic and merchant/customer-presented modes; and https://www.bi.go.id/id/publikasi/ruang-media/news-release/Pages/Bank-Indonesia-Terbitkan-Ketentuan-Pelaksanaan-QRIS.aspx — effective 1 Jan 2020 — accessed 2026-12-23
- `[S4]` https://apidevportal.aspi-indonesia.or.id/api-services/transfer-kredit/mpm — national open-API standard, QR service: QR returned as string or image — accessed 2026-12-23
- `[S5]` https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/infrastruktur/default.aspx — BI-FAST fee cap, limit, 24/7 (undated); https://www.bi.go.id/id/publikasi/ruang-media/news-release/Pages/sp_2327021.aspx (22 Oct 2021) — accessed 2026-12-23
- `[S6]` https://www.bi.go.id/id/layanan/Standar/SNAP/default.aspx and https://www.bi.go.id/id/publikasi/peraturan/PublishingImages/Pages/PADG_231521/PADG_231521.pdf — SNAP scope and obligation (PADG 23/15/PADG/2021, 16 Aug 2021); https://apidevportal.aspi-indonesia.or.id/api-services — service groups — accessed 2026-12-23
- `[S7]` https://apidevportal.aspi-indonesia.or.id/api-services/keamanan — SNAP signature schemes — accessed 2026-12-23
- `[S8]` https://peraturan.bpk.go.id/Details/39182/uu-no-7-tahun-2011 — Currency Law 7/2011 (28 Jun 2011), art. 21: rupiah for domestic payments — accessed 2026-12-23
- `[S9]` https://peraturan.bpk.go.id/Details/135519/peraturan-bi-no-173pbi2015-tahun-2015 — PBI 17/3/PBI/2015 (31 Mar 2015): prices quoted in rupiah only — accessed 2026-12-23
- `[S10]` https://peraturan.bpk.go.id/Details/129288/permendag-no-35m-dagper72013-tahun-2013 — Permendag 35/M-DAG/PER/7/2013 (29 Jul 2013): price display, rounding, online prices, lowest-price rule, tax-inclusion statement — accessed 2026-12-23
- `[S11]` https://www.bi.go.id/id/publikasi/peraturan/Documents/PADG-322025-Rev.pdf — PADG 32/2025 (24 Dec 2025): e-money balance caps — accessed 2026-12-23
- `[S12]` https://survei.apjii.or.id/uploads/1790827973204-Survei-Penetrasi-Internet-dan-Perilaku-Penggunaan-Internet-2026.pdf — internet-provider association survey 2026: penetration and access device — accessed 2026-12-23
- `[S13]` https://data.goodstats.id/statistic/metode-pembayaran-tunai-dominasi-transaksi-e-commerce-2024-smjEM — secondary report (13 Dec 2025) of the statistics agency's "Statistik E-Commerce 2024": most-used payment method among e-commerce businesses; agency publication page https://www.bps.go.id/id/publication/2025/11/28/647323224ecc656c2933571b/e-commerce-statistics-2024.html — accessed 2026-12-23
- `[S14]` https://peraturan.bpk.go.id/Details/185162/uu-no-7-tahun-2021 — Tax Harmonisation Law 7/2021 (29 Oct 2021): VAT 11% / 12% — accessed 2026-12-23
- `[S15]` https://jdih.kemenkeu.go.id/dok/pmk-131-tahun-2024 — PMK 131/2024 (31 Dec 2024): 12% on 11/12 base, luxury goods — accessed 2026-12-23
- `[S16]` https://jdih.kemenkeu.go.id/dok/197-pmk-03-2013 (20 Dec 2013) and https://jdih.kemenkeu.go.id/dok/pmk-164-tahun-2023 (29 Dec 2023) — VAT registration threshold — accessed 2026-12-23
- `[S17]` https://www.pbtaxand.com/assets/uploads/files/1748272002-PER%2011%20PJ%202025.pdf?typeKey=public — copy of PER-11/PJ/2025 (22 May 2025), art. 51–53: retail tax invoice — accessed 2026-12-23
- `[S18]` https://jdih.kemenkeu.go.id/dok/pmk-37-tahun-2025 (abstract; 11 Jun 2025) and https://www.pajak.go.id/id/pengumuman/penundaan-waktu-pemberlakuan-ketentuan-pemungutan-pph-pasal-22-oleh-marketplace (6 Aug 2026) — marketplace income-tax collection and its postponement — accessed 2026-12-23
- `[S19]` https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022 — Personal Data Protection Law 27/2022 (17 Oct 2022) — accessed 2026-12-23
- `[S20]` https://pemerintahdigital.id/assets/resources/PP33_2026-PeraturanPelaksanaanUU27_2022_PerlindunganDataPribadi.pdf — unofficial mirror of PP 33/2026 (16 Jul 2026) — accessed 2026-12-23
- `[S21]` https://peraturan.bpk.go.id/Details/126143/pp-no-80-tahun-2019 — PP 80/2019 on e-commerce (25 Nov 2019), art. 9, 13, 15, 27, 39, 46, 53, 55, 69 — accessed 2026-12-23
- `[S22]` https://peraturan.bpk.go.id/Details/351720/permendag-no-19-tahun-2026 — Permendag 19/2026 (8 Jun 2026); https://peraturan.bpk.go.id/Details/265202/permendag-no-31-tahun-2023 — status "not in force, revoked by 19/2026" — accessed 2026-12-23
- `[S23]` https://peraturan.bpk.go.id/Details/203049/permenkominfo-no-5-tahun-2020 and https://peraturan.bpk.go.id/Details/122030/pp-no-71-tahun-2019 — private electronic-system-operator registration — accessed 2026-12-23
- `[S24]` https://peraturan.bpk.go.id/Details/304896/pp-no-42-tahun-2024 (17 Oct 2024); https://peraturan.bpk.go.id/Details/361782/pp-no-40-tahun-2026-perubahan-atas-peraturan-pemerintah-nomor-42-tahun-2024-tent (14 Oct 2026); https://ppid.halal.go.id/main/read/penyesuaian-penahapan-kewajiban-sertifikasi-halal-diatur-dalam-pp-40-tahun-2026-begini-rinciannya — halal obligation phases — accessed 2026-12-23
- `[S25]` https://peraturan.bpk.go.id/Details/297143/peraturan-bpom-no-14-tahun-2024 — food-and-drug agency regulation 14/2024 (19 Jul 2024) — accessed 2026-12-23
- `[S26]` https://peraturan.bpk.go.id/Details/45288/uu-no-8-tahun-1999 — Consumer Protection Law 8/1999 (20 Apr 1999), art. 4, 7, 8 — accessed 2026-12-23
- `[S27]` https://peraturan.bpk.go.id/Details/322912/keputusan-mendagri-no-30022-2430-tahun-2025 — Home Affairs area-code decree (23 Jun 2025); counts taken from a secondary encyclopedia article citing the decree — accessed 2026-12-23
- `[S28]` https://www.posindonesia.co.id/id/blogs/sejarah-kode-pos-indonesia-dan-perannya-dalam-logistik — postcode structure (undated) — accessed 2026-12-23
- `[S29]` https://peraturan.bpk.go.id/Details/149731/permenkominfo-no-14-tahun-2018 — national numbering plan (21 Sep 2018) — accessed 2026-12-23
- `[S30]` https://help.jet.co.id/web-show/NXRTVktVTE4xOHRoWHJMdDRFRldsdz09 ; https://jet.co.id/information/faq ; https://www.posindonesia.co.id/id/blogs/bingung-cara-menghitung-volume-barang-ekspedisi-baca-di-sini ; https://www.jne.co.id/jtr-indonesia — published volumetric divisors, weight rounding, refusal handling, per-kg city tariff (undated operator pages) — accessed 2026-12-23
- `[S31]` https://www.rajaongkir.com/docs/shipping-cost/endpoint-rajaongkir-for-search-base/calculate-domestic-cost ; https://biteship.com/en/docs/api/rates/retrieve ; https://biteship.com/en/docs/api/trackings/retrieve — two rate-aggregator API shapes, COD cap, tracking endpoint (undated docs) — accessed 2026-12-23
- `[S32]` https://www.ninjaxpress.co/id-id/support/shipper-support/billing-and-invoicing/cash-on-delivery-cod — one courier's COD fee and remittance schedule (undated) — accessed 2026-12-23
- `[S33]` https://faq.whatsapp.com/5913398998672934 — click-to-chat link format (undated) — accessed 2026-12-23
- `[S34]` https://developers.facebook.com/docs/whatsapp/pricing ; https://developers.facebook.com/docs/whatsapp/overview/getting-opt-in ; https://developers.facebook.com/docs/whatsapp/business-management-api/message-templates ; https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages — opt-in, templates, service window, per-message pricing — accessed 2026-12-23
- `[S35]` https://datareportal.com/reports/digital-2027-indonesia — platform usage among internet users 16+ — accessed 2026-12-23
- `[S36]` https://goodstats.id/article/mayoritas-usaha-e-commerce-berjualan-lewat-aplikasi-pesan-instan-HmFph — secondary report of the statistics agency's "Statistik E-Commerce 2023": sales channels — accessed 2026-12-23
- `[S37]` https://raw.githubusercontent.com/unicode-org/cldr/main/common/supplemental/supplementalData.xml (and tags `release-47`, `release-48`); https://raw.githubusercontent.com/unicode-org/cldr/main/common/supplemental/subdivisions.xml ; https://raw.githubusercontent.com/unicode-org/cldr/main/common/main/id.xml ; https://cldr.unicode.org/index/downloads — upstream IDR digits, province codes, date patterns, release dates — accessed 2026-12-23
- `[S38]` https://www.kemendag.go.id/berita/siaran-pers/harbolnas-2026-bidik-transaksi-rp40-triliun (4 Dec 2026); https://www.kemendag.go.id/berita/pojok-media/transaksi-harbolnas-2025-lampaui-target-capai-rp364-triliun (Jan 2026) — accessed 2026-12-23
- `[S39]` https://www.kemenkopmk.go.id/pemerintah-tetapkan-17-hari-libur-nasional-dan-8-hari-cuti-bersama-tahun-2026 (19 Sep 2025); https://www.kemenkopmk.go.id/pemerintah-tetapkan-18-hari-libur-nasional-dan-8-cuti-bersama-tahun-2027 (15 Sep 2026); https://kemenag.go.id/pers-rilis/pemerintah-tetapkan-1-ramadan-1447-h-jatuh-pada-19-februari-2026-ELDWq — holidays and collective leave — accessed 2026-12-23
- `[S40]` https://www.bi.go.id/id/publikasi/ruang-media/news-release/Pages/sp_286126.aspx (9 Mar 2026); https://www.bi.go.id/id/publikasi/ruang-media/news-release/Pages/sp_2827226.aspx (17 Dec 2026) — payment-system operating days during leave — accessed 2026-12-23
- `[S41]` https://peraturan.bpk.go.id/Details/146101/permenaker-no-6-tahun-2016 — religious-holiday allowance timing (8 Mar 2016) — accessed 2026-12-23
- `[S42]` https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4): `localization/id.xml`, `localization/CLDR/core/common/supplemental/supplementalData.xml`, `localization/CLDR/core/common/main/id.xml`, `app/Resources/all_languages.json`, `install-dev/data/db_structure.sql`, `install-dev/data/xml/{country,state,zone,address_format,timezone}.xml` — install-time data not present in an installed shop — accessed 2026-12-23
- `[S43]` https://i18n.prestashop-project.org/translations/9.1.4/id-ID/id-ID.zip (same URL scheme for 8.1.6 and 1.7.8.11; French 9.1.0 pack for comparison) — translation-unit counts — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
