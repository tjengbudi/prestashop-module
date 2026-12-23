# Merchant expectations — the quality bar of a professional module

Answers "is this function/module good enough that a merchant keeps it, recommends it and does not ask for a refund — and that a marketplace reviewer accepts it?". Cross-cutting, independent of the module kind.
Neighbours: [[module-archetypes]] (what each kind must contain), [[indonesia-market]] (local rules), [[adversarial-checks]] (code-level review questions), [[elicitation-lenses]] (how to explore intent); technical how-to lives in [[module-lifecycle]], [[distribution-quality]], [[back-office]], [[front-office]], [[theme-integration]], [[translations]], [[mail]], [[performance]], [[security]], [[debugging-tooling]], [[validator-rules]].

Evidence tags: `[core]` verified in the 1.7.8.11, 8.1.6 and 9.1.4 source trees, `[native]` pattern of a native module, `[docs]` official documentation, `[law]` legal text or regulator guidance (URL in Sources — re-check before relying on it; this file is not legal advice), `[heuristic]` experience-based default with no primary source.

## How to apply this file

1. When **proposing** a function: run checklist A (section 13). Every "no" becomes either a task in the plan or an explicit, written non-goal agreed with the owner.
2. When **reviewing** a module: run checklist B. Report findings by severity — *breaks the shop* > *loses data or money* > *legal exposure* > *merchant cannot operate it* > *polish*.
3. Ask the elicitation questions (section 14) only where the code and the owner's brief do not already answer them.
4. Region rules: section 8 for the EU; [[indonesia-market]] for Indonesia. A module sold on the marketplace is used worldwide — default to the strictest reasonable behaviour and make region-specific features switchable.

## 1. Installation and first run

| Expectation | What "done" looks like | Evidence |
|---|---|---|
| Installs without preparation | `install()` succeeds on a fresh shop of every target version, from the BO module manager **and** from the CLI (`bin/console prestashop:module install`), without assuming an employee, a cookie or a controller in context | `[heuristic]`, see [[module-lifecycle]] |
| Fails loudly, not half-way | If a requirement is missing (PHP extension, PrestaShop version, dependency), `install()` returns `false` and adds a translated reason to `$this->_errors`; nothing is left half-created | `[core]` version gate: `Module::checkCompliancy()` compares `_PS_VERSION_` with `ps_versions_compliancy` |
| Nothing changes until configured | Not-yet-configured module renders nothing on the front office, adds no payment option/carrier, sends nothing, throws nothing. Every hook handler starts with a cheap "can I render?" gate | `[native]` `ps_wirepayment` warns in BO when account data is missing; payment option hidden when the currency check fails |
| Sane defaults | Every setting has a default that works; per-language texts are filled for **all installed languages**, and for languages added later | `[native]` `ps_banner` listens to `actionObjectLanguageAddAfter` |
| First-run guidance | Config page opens with a status block: what is configured, what is missing, the next step, a link to documentation, and a "test" action where an external service is involved | `[heuristic]` |
| Module-manager actions all work | Install, uninstall, enable, disable, **reset**, upgrade. Reset calls the module's `reset()` only if it exists; otherwise core runs `uninstall()` + `install()` — so a module whose uninstall drops its tables loses all merchant data on Reset | `[core]` `src/Core/Module/ModuleManager.php` (8.1, 9.1), `src/Core/Addon/Module/ModuleManager.php` (1.7.8) |
| Clean footprint | BO menu entries only when they earn their place; no files written outside the module folder and the shop's upload/cache areas; no change to core tables, overrides only as a documented last resort | `[docs]` marketplace rules, section 11 |

## 2. Configuration UX

| Expectation | Checklist |
|---|---|
| Grouping | Settings grouped by task (connection, display, rules, advanced); common settings first; advanced collapsed; no single wall of 40 fields |
| Per-language texts | Every shopper-visible string the merchant can edit is multilingual with the standard language switcher; empty translation falls back to the default language `[native]` (`BANK_WIRE_CUSTOM_TEXT`, `NW_CONDITIONS` stored per language) |
| Enable/disable switch | A feature switch inside the module, separate from disabling the module, so the merchant can configure first and go live later |
| Test / sandbox mode | Separate test credentials; visible "TEST MODE" badge in BO and (for payments) at checkout; test actions never touch real orders or send real messages |
| Validation | Server-side validation with a specific message per field; the form keeps what the merchant typed after an error `[native]` (`Tools::getValue('CHEQUE_NAME', Configuration::get('CHEQUE_NAME'))` pattern in `ps_checkpayment`) |
| Help text | One line under each non-obvious field: what it does, unit, example value; link to the place in BO where a related core setting lives |
| Preview | For anything visual: live preview or a "view on shop" link that shows the result without publishing to all visitors |
| Feedback | Standard confirmation/error banners after save; long operations show progress and can be resumed |
| Secrets | API keys masked after save, never printed back into HTML/JS, never logged |
| Lists | Where the merchant manages items (banners, accounts, rules): add/edit/duplicate/delete, status toggle, drag-to-order, bulk actions, filters |
| No file editing | Nothing requires FTP, editing templates or SQL; where a theme change is unavoidable, the module shows the exact snippet and detects whether it is present |
| Positions | If output can appear in several places, offer a setting; also work with BO *Design → Positions* (transplanting) instead of fighting it |

Per-shop note (only for multistore-aware modules): every setting must state whether it is global or per shop and respect the BO shop-context selector.

## 3. Front-office behaviour

- **Mobile first.** Most shop traffic is on phones in many markets `[heuristic]`; design the small-screen layout first: no hover-only affordances, no fixed element covering add-to-cart, checkout button or cookie banner, forms with correct `type`/`inputmode`/`autocomplete`.
- **No layout shift, measurable speed.** Reserve space for anything injected late; lazy-load below the fold. Use the Core Web Vitals thresholds as the budget — see section 3.1.
- **Performance budget per page** `[heuristic]`: zero SQL and zero external HTTP on pages where the module shows nothing; assets registered only where needed through `registerStylesheet` / `registerJavascript` so they join the theme's combine-compress-cache pipeline; external calls cached and time-boxed; nothing blocking in `displayHeader`. → [[performance]]
- **Accessibility.** Semantic elements (`button` for actions, `label` for inputs), visible focus, keyboard operation including dialogs (focus trap, Esc), text alternatives, sufficient contrast inherited from the theme, status messages announced (`aria-live`). Legal background in section 8.
- **Theme-neutral styling.** Inherit fonts and colours; use the theme's component classes sparingly and never assume one Bootstrap generation (Classic: Bootstrap 4 alpha; Hummingbird, default for new 9.1 shops: Bootstrap 5) — see [[theme-integration]]. Templates must be overridable from `themes/<theme>/modules/<module>/`.
- **RTL.** For an RTL language core loads `<file>_rtl.css` instead of `<file>.css` when it exists next to it (`classes/assets/StylesheetManager.php`, all three) `[core]` — ship one or use logical CSS properties.
- **Dynamic pages.** The theme replaces parts of the page over AJAX; re-initialise on the events core emits (`updatedProduct`, `updatedCart`, `updateProductList`; all present in `themes/core.js` of the three versions) `[core]`. → [[front-office]]

The module must respect shop state it does not own:

| Shop state | What the module must do | Core anchor `[core]` |
|---|---|---|
| Catalog mode | No prices, no add-to-cart, no cart-dependent widgets | `Configuration::isCatalogMode()` (true also when the visitor's group has `show_prices = 0` or geolocation restricts the country) |
| Maintenance mode | Front controllers of modules answer HTTP 503 like the rest of the shop (`FrontController::displayMaintenancePage()`); a webhook/cron endpoint that must stay reachable needs a deliberate, documented exception | `PS_SHOP_ENABLE`, `PS_MAINTENANCE_IP`; `PS_MAINTENANCE_ALLOW_ADMINS` exists on 8.1 and 9.1 only |
| Customer groups | Prices, tax display and visibility follow the visitor's group. The merchant can also un-authorise a module per group (BO *Customers → Groups*): on the front office `Hook::getHookModuleExecList()` then skips the module for that group — "it does not show for some customers" is often this setting | `Group::getPriceDisplayMethod()`, table `module_group` joined in `classes/Hook.php` |
| Device toggles | 1.7.8 and 8.1 filter hook execution by the module's per-device enable mask; 9.1 has no such filter | `module_shop.enable_device` in `classes/Hook.php` (1.7.8, 8.1) |
| Currency | Amounts shown in the context currency, formatted by the locale (`Tools::getContextLocale($context)->formatPrice($amount, $iso)`); stored amounts carry their currency id. `Tools::displayPrice()` does not exist on 9.1 | `classes/Tools.php` |
| Language | Every string through the translation system; merchant texts per language; dates through `Tools::displayDate()` | [[translations]] |
| Tax display | "Tax incl./excl." follows the customer group's price display method; the separate tax line in the cart follows `PS_TAX_DISPLAY` ("display tax in cart"); never hard-code "incl. tax" | `Product::getTaxCalculationMethod()`, `Group::getPriceDisplayMethod()` |
| Guest vs logged-in | Features work for guests or state clearly that an account is needed; no personal data in HTML served to anonymous visitors | — |
| Caching | Output cached with Smarty must vary by everything it depends on. The default module cache id already varies by shop, customer groups, language, currency, country and SSL — anything else (product, cart, customer) must be added to the cache id or not cached | `Module::getCacheId()` |

### 3.1 Speed budget

`[docs]` Google's Core Web Vitals (web.dev, last updated 2024-10-31) define "good" as: Largest Contentful Paint within 2.5 s, Interaction to Next Paint of 200 ms or less, Cumulative Layout Shift of 0.1 or less — each measured at the 75th percentile of page loads, separately for mobile and desktop. A module must not move a page from "good" to "not good" on any of the three:

| Metric | Typical way a module breaks it | Guard |
|---|---|---|
| LCP | Render-blocking CSS/JS in `<head>`, slider/banner image without dimensions or preload, external font/script on the critical path | Defer scripts, size and lazy-load images below the fold, self-host small assets |
| INP | Heavy handlers on scroll/input, synchronous XHR, large third-party SDKs initialised on load | Initialise on interaction or idle, delegate events |
| CLS | Banner, popup trigger, badge, cookie bar or price widget injected after first paint without reserved space | Reserve height, use overlays that do not push content |

Measure before/after on the pages the module touches with the module on and off; record the numbers in the release notes.

## 4. Back-office behaviour

| Expectation | Checklist |
|---|---|
| Information where staff work | Order-related data appears on the order page (and in the order list as a filterable column when staff triage by it), customer-related data on the customer page — not only in a separate module screen. Hooks: [[module-archetypes]] |
| Lists | Sortable, filterable, paginated, exportable (CSV with a choice of delimiter); row actions and bulk actions; empty state that explains what will appear here |
| Destructive actions | Confirmation, and an undo or a log entry (who, when, what) |
| Permissions | Respect employee profiles: a module screen is a BO tab with view/add/edit/delete rights; module-level rights (configure, uninstall) are checked by core (`Module::getPermission()`), but anything the module exposes through its own AJAX or front controller needs its own check `[core]` |
| Native look | Core form/list helpers or Symfony forms/grids so the screen matches the rest of the BO on each version → [[back-office]] |
| No surprises for other screens | Assets loaded only on the module's own BO pages; no global JS/CSS on every admin page; hooks on core pages return fast |
| Works when the order did not come from checkout | Orders created in BO, by API or by another module have no front-office context; handlers must not assume a cookie, a cart in session or a front controller |

## 5. Data and lifecycle

- **Upgrade keeps everything.** New version = upgrade script per change (tables, columns, new hooks, new defaults). Settings, content and history survive; new options default to the previous behaviour. → [[module-lifecycle]]
- **Uninstall is a decision, not an accident** `[heuristic]`: offer "keep my data" vs "remove everything" (or keep by default and provide a "delete all data" button on the config page). Remember that *Reset* in the module manager equals uninstall + install unless the module implements `reset()` `[core]`.
- **Disable ≠ uninstall.** Disabled module leaves data intact and removes all effects (including cron endpoints answering "disabled").
- **Export / import settings.** One file to move configuration from staging to production or to send to support; secrets excluded or masked.
- **History and audit.** For money, stock, messages and state changes: an immutable log with timestamps and actor.
- **Retention.** Logs and queues are pruned (configurable); uploaded files are stored outside public reach and deleted with their parent record.
- **Personal data.** Anything linked to a customer answers the three hooks dispatched by the official privacy module (`registerGDPRConsent`, `actionExportGDPRData`, `actionDeleteGDPRCustomer`) `[native]`; orders/invoices that must be kept are anonymised, not deleted.
- **Shop duplication / new language / new currency** do not break the module (`actionShopDataDuplication`, `actionObjectLanguageAddAfter` are the usual anchors `[native]`).

## 6. E-mails and notifications

- Use the core mail pipeline so the merchant's SMTP settings, mail theme, logo and BO e-mail log apply → [[mail]].
- A template exists for every language the module ships; core looks for the template in the recipient language, then the shop default language, then English, and reports "template is missing" otherwise (`classes/Mail.php`) `[core]`. A module that ships only one language must make sure it is found by that chain.
- Send in the language of the order/customer, not of the employee who triggered the action.
- Merchant can edit wording per language (the BO translation screen covers module mail templates) and switch each notification on/off.
- Exactly once per event; never for hidden/internal states; no customer mail triggered by imports or migrations.
- Plain-text part included; links absolute and HTTPS; no tracking pixels without consent where required.
- Merchant notifications go to configurable recipients (several addresses), not only to the shop e-mail.
- SMS / messaging apps: explicit opt-in, sender identity, quiet hours, delivery log, and a fallback when the provider fails.

## 7. Internationalisation

| Topic | Checklist | Core anchor |
|---|---|---|
| Languages | All module strings translatable in BO; no text in images; no concatenated sentence fragments; plural-safe wording | [[translations]] |
| RTL | Layout mirrors; `_rtl.css` or logical properties; icons with direction flipped | `Language::is_rtl`, `StylesheetManager` `[core]` |
| Currencies | Any number of decimals (0, 2, 3); thousands/decimal separators and symbol position from the locale; conversion via core; amounts stored with `id_currency` | `Currency::precision`, `Locale::formatPrice()` `[core]` |
| Rounding | Same rounding mode and type as the shop (`PS_PRICE_ROUND_MODE`, `PS_ROUND_TYPE`), same precision as the currency (`Context::getComputingPrecision()`); the compile-time precision constants are gone on 9.1 | `[core]` |
| Tax display B2C / B2B | Follow group price display; show tax label only where the country has `display_tax_label`; never compute tax with a fixed rate | `Group`, `Country::display_tax_label`, tax rules `[core]` |
| Dates and numbers | Dates through `Tools::displayDate()` (uses the language's `date_format_lite` / `date_format_full`); store UTC or shop time consistently and say which | `[core]`, see Traps |
| Addresses | Never assume the fields of one country: state may be absent, postcode optional or alphanumeric, phone optional (required by default: first name, last name, address line 1, city, country — `AddressFormat::$requireFormFieldsList`); render addresses with the country's address format | `AddressFormat`, `Country::need_zip_code`, `zip_code_format` `[core]` |
| Names and phones | One-word names exist; phone numbers come in local or international form — normalise before sending to an API, keep what the customer typed | `Validate::isPhoneNumber()` only restricts characters `[core]` |
| Time zones | Schedules and cut-offs use the shop time zone (`PS_TIMEZONE`), shown to the merchant explicitly | `[core]` |
| Units | Weight and dimensions in the shop units (`PS_WEIGHT_UNIT`, `PS_DIMENSION_UNIT`), converted for external APIs | `[core]` |

## 8. Legal and compliance by region

Facts below are quoted from the legal texts or the regulator/vendor pages listed in Sources, read on 2026-12-23. Laws change and national transpositions differ: say "as of the source date" to the owner and tell them to confirm with their own counsel. Indonesia: [[indonesia-market]].

### 8.1 European Union

| Topic | Rule (as of the source) `[law]` | What it means for a module |
|---|---|---|
| Personal data (GDPR, Regulation (EU) 2016/679, applies since 25 May 2018) | Processing needs a lawful basis (art. 6); the controller must be able to demonstrate consent and withdrawal must be as easy as giving it (art. 7); rights of access (art. 15), erasure (art. 17), portability in a "structured, commonly used and machine-readable format" (art. 20); by default only data necessary for the purpose (art. 25(2)); breach notification "not later than 72 hours" (art. 33) | Collect the minimum; consent checkbox + stored proof where consent is the basis; implement export/erase hooks; retention setting; no personal data in logs/URLs; document which third parties receive data |
| Cookies and trackers (ePrivacy Directive 2002/58/EC art. 5(3) as amended by 2009/136/EC) | Storing or reading information on the device needs prior consent, except what is "strictly necessary" for a service the user explicitly requested. EDPB Guidelines 05/2020: access must not be conditional on consent ("cookie walls"); scrolling or swiping is never consent | A module that sets non-essential cookies/localStorage or loads third-party tags must wait for the shop's consent signal; offer an integration point (JS event/callback + setting "requires consent category X"); functional cookies only for what the shopper asked for |
| Consent signals for ad/analytics tags (Google consent mode, vendor docs updated 2026-10-13) | For EEA users consent must be collected and passed to Google; consent mode v2 has four parameters: `ad_storage`, `analytics_storage`, `ad_user_data`, `ad_personalization`; *basic* mode loads no tag before interaction with the banner, *advanced* mode loads tags and sends cookieless pings while denied | Tracking modules: send default "denied" before any tag, update on choice, expose both modes; consent modules: emit the four signals |
| Price reductions (Directive 98/6/EC art. 6a, added by Directive (EU) 2019/2161; applied from 28 May 2022) | "Any announcement of a price reduction shall indicate the prior price", which is "the lowest price applied by the trader during a period of time not shorter than 30 days prior to the application of the price reduction". Commission guidance 2021/C 526/02: the lowest price includes earlier promotional prices in the window; general claims ("best prices"), loyalty programmes and personalised reductions are outside art. 6a; Member States may set different rules for perishables and products on sale for less than 30 days | Countdown, badge, flash-sale, strike-through and feed modules must take the reference price from a price history, not from the current catalogue price. Core stores no price history on 1.7.8/8.1/9.1 (see [[module-archetypes]] §10) — the module has to record it, per product/combination, and (where prices differ) per currency/country/group |
| Reviews (Directive 2005/29/EC as amended) | Information on "whether and how the trader ensures that the published reviews originate from consumers who have actually used or purchased the product" is material (art. 7(6)); claiming reviews are from real buyers without reasonable checks, and submitting or commissioning false reviews, are banned practices (Annex I 23b, 23c) | Review modules: verified-buyer flag from orders, a visible statement of the verification method, no option to seed fake reviews, imported reviews labelled with their origin |
| Ranking and personalised price | Main parameters determining ranking of search results must be available (UCPD art. 7(4a)); undisclosed paid placement is banned (Annex I 11a); the consumer must be told when "the price was personalised on the basis of automated decision-making" (Directive 2011/83/EU art. 6(1)(ea)) | Search/sort/recommendation modules need an explanation text setting; "sponsored" labels; dynamic-pricing modules need a disclosure hook |
| Distance-selling information and order button (Directive 2011/83/EU) | Pre-contractual information "in a clear and comprehensible manner" before the consumer is bound (art. 6); the order button must be labelled "only with the words 'order with obligation to pay' or a corresponding unambiguous formulation", otherwise the consumer is not bound (art. 8(2)); confirmation on a durable medium at the latest at delivery (art. 8(7)) | Checkout modules (one-page checkout, express buttons, payment buttons that place the order) must keep a compliant button label and the summary before it; order e-mails must carry the contract confirmation |
| Right of withdrawal (Directive 2011/83/EU art. 9, 16) | 14 days without giving a reason for distance contracts; exceptions include goods "made to the consumer's specifications or clearly personalised", goods liable to deteriorate, sealed goods unsealed after delivery (hygiene), and digital content once performance began with the consumer's prior express consent and acknowledgement of losing the right | Customisation/booking/digital-goods modules: capture the express consent + acknowledgement at checkout and keep proof; return modules: default window ≥ 14 days, exceptions per product |
| Withdrawal function (Directive (EU) 2023/2673, new art. 11a; measures apply from 19 June 2026) | For distance contracts concluded through an online interface the trader must provide a withdrawal function "labelled with the words 'withdraw from contract here' or an unambiguous corresponding formulation", "continuously available throughout the withdrawal period" and prominently displayed; pre-contractual information must mention it | Customer-account, returns and order-detail modules: a withdrawal entry point per order with acknowledgement of receipt; one-page-checkout and theme modules must not hide it |
| Payment authentication (PSD2, Directive (EU) 2015/2366 art. 97; RTS Delegated Regulation (EU) 2018/389, applies since 14 Sept 2019) | Strong customer authentication when the payer "initiates an electronic payment transaction". RTS exemptions include remote payments up to EUR 30 (with cumulative limits), transaction-risk analysis thresholds, trusted beneficiaries, and recurring payments of the same amount to the same payee after the first one. EBA Q&A 2018_4031: transactions initiated by the payee only (merchant-initiated, under a mandate) are outside SCA. Successor texts (PSR/PSD3) were voted by the European Parliament in second reading on 15 Dec 2026 and were awaiting publication — not yet applicable | Gateway modules must support the provider's redirect/challenge step (3-D Secure) and the "pending authentication" state; subscription modules need a first authenticated payment and then provider-side merchant-initiated charges; never try to bypass the challenge |
| Accessibility (European Accessibility Act, Directive (EU) 2019/882) | Applies to "e-commerce services" provided to consumers after 28 June 2025 (art. 2(2)(f)); microenterprises providing services (fewer than 10 persons and ≤ EUR 2 million turnover or balance sheet) are exempt (art. 4(5)); existing service contracts may run until 28 June 2030 at the latest. Presumption of conformity only through harmonised standards cited in the Official Journal; the standard cited for the public-sector Web Accessibility Directive is EN 301 549 v3.2.1, which uses WCAG 2.1 | Front-office output of a module is part of the merchant's e-commerce service: keyboard operation, names/labels, contrast, focus management, no information by colour alone, accessible error messages. Use WCAG 2.1 A/AA success criteria as the working checklist `[heuristic]` |
| Product safety information (Regulation (EU) 2023/988 art. 19, applies from 13 Dec 2024) | Online offers must "clearly and visibly indicate at least": manufacturer name and postal + electronic address; the EU responsible person when the manufacturer is outside the Union; product identification "including a picture of it, its type and any other product identifier"; warnings/safety information in a language consumers easily understand | Catalogue, feed and marketplace modules need fields for manufacturer contact, responsible person and safety text per product (or per brand), shown on the product page and exported |
| Price display and VAT | "Selling price" is the final price including VAT and all other taxes (Directive 98/6/EC art. 2(a)); since 1 July 2021 cross-border B2C sales use an EU-wide EUR 10 000 threshold and the One-Stop-Shop scheme (Commission OSS page); VAT numbers can be checked with VIES | Price widgets for consumers show tax-inclusive amounts in the destination country's rate; B2B modules validate VAT numbers server-side and cache the result with a timestamp |
| Digital content and subscriptions | Directive (EU) 2019/770 (applies from 1 Jan 2022): the trader must supply updates, including security updates, needed to keep digital content in conformity (art. 8(2)). National example: Germany § 312k BGB requires a cancellation button labelled "Verträge hier kündigen" (or equally clear), permanently available and directly accessible | Subscription modules: cancellation as easy as sign-up, reachable without login hurdles; digital-goods modules: update delivery and notification |
| E-invoicing (pointer) | Council Directive (EU) 2025/516 ("VAT in the digital age", 11 March 2025) introduces changes in stages from 2027 to 1 July 2030 | Invoice/ERP modules: keep invoice data structured and exportable; details are national |
| Age-restricted goods | No EU-wide rule for ordinary shops was found; DSA art. 28 addresses online platforms accessible to minors, and the Commission's 14 July 2025 guidelines exempt micro and small enterprises | Age-verification modules must be configurable per country/category and should not store more personal data than needed |

### 8.2 Applying it

- Treat every row as a **switchable capability with a safe default**, because the same module is installed in and outside the EU.
- Evidence beats claims: store consent records, price history, review verification and withdrawal acknowledgements in module tables with timestamps; make them exportable.
- A module must not make the merchant non-compliant by itself: no tracker before consent, no reference price without history, no auto-published unverified reviews, no hidden renewal.

## 9. Supportability

| Expectation | Checklist |
|---|---|
| Logs the merchant can find | Business events and errors written to the core log (BO *Advanced Parameters → Logs*) with the object type/id, or to a module log screen; one line per event, no secrets or full personal data |
| Debug switch | A setting that raises log detail for a limited time; off by default; never changes behaviour |
| Diagnostics page | One screen (or a "copy diagnostics" button) with: module version, PrestaShop/PHP version, active theme, hooks registered vs expected (and whether the theme renders the display hooks), overrides touching the module, cron last run, external API reachability, pending queue size |
| Self-healing | A "repair" action that re-registers missing hooks, re-creates missing settings, clears the module's caches |
| Documentation | Install/configure/troubleshoot guide in the listing languages, with screenshots matching the current version; changelog per release; documented cron URL/command and required server settings |
| Error messages | Tell the merchant what to do next; technical detail goes to the log |
| Support hand-off | Diagnostics export + settings export are enough for support to reproduce without BO/FTP access |

`[core]` Logging facts: `PrestaShopLogger::addLog($message, $severity = 1, $errorCode = null, $objectType = null, $objectId = null, $allowDuplicate = false, $idEmployee = null)` has the same signature on the three versions. With `$allowDuplicate = false` an identical message is stored once. On 9.1 `addLog()` returns `false` without storing when `$severity` is below the shop's `PS_MIN_LOGGER_LEVEL_IN_DB` (default 1, raised by merchants to cut noise) — do not treat the log as guaranteed storage for audit data.

## 10. Compatibility promises

State them in the listing and enforce them in code; untested promises are the main source of refunds `[heuristic]`.

| Dimension | What to promise and how to keep it |
|---|---|
| PrestaShop versions | Declared range in `ps_versions_compliancy` equals the range actually tested. Three majors behave differently in BO pages, product page hooks, themes and removed APIs → [[cross-version-patterns]], [[breaking-changes-8]], [[breaking-changes-9]] |
| PHP versions | Core `composer.json` of the pinned tags requires `^7.1.3` (1.7.8.11), `>=7.2.5` (8.1.6), `>=8.1` (9.1.4): **no single PHP version runs all three**. Shared module code must parse on PHP 7.1 and run without fatal deprecations on the newest PHP each line supports. `[docs]` Official system-requirement pages (1.7/8 pages last changed 2024-11-25, 9 page 2026-11-30): 1.7.8 supports PHP 7.1–7.4; 8.0–8.2 support 7.2–8.1 (8.1 recommended); 9.0 supports 8.1–8.4; 9.1–9.2 support 8.1–8.5 (8.5 recommended); database MySQL 5.7+ or MariaDB 10.2+. Maintenance status (project release notes): 1.7 has been unmaintained since 9.0.0 was released on 10 June 2025; 8.2.x receives only security and critical fixes; patch releases continue on the newest 9.x branch — many live shops still run the older lines, which is why the promise matters |
| Themes | Tested on Classic (all versions) and Hummingbird (9.1); for other themes promise "standard hooks" and give override instructions. Hooks dispatched from templates differ per theme → [[module-archetypes]] |
| Caches | Works with Smarty cache on, CCC (combine/compress) on, opcode cache, and a server/page cache or CDN in front: no per-visitor data in cacheable HTML, cache-busting through the module version on assets |
| Other modules | No class-name, CSS-class, cookie-name or config-key collisions (prefix everything); no dependency on a specific third-party module without detection and a clear message; overrides avoided because two modules cannot override the same method |
| Checkout variants | Native checkout guaranteed; one-page-checkout modules listed explicitly as supported / not supported |
| Data volume | Stated scale (products, orders, subscribers) at which lists, exports and cron jobs were tested |
| Server | Required PHP extensions, outbound HTTPS, cron availability and memory/time limits documented and checked by the diagnostics page |

## 11. Marketplace: pricing, licensing and listing requirements

The official marketplace (PrestaShop Marketplace, historically "Addons") publishes its rules in the *PrestaShop Marketplace Guidelines* and in two help centers (sellers and merchants). The developer documentation has a "Sell on the marketplace" section only for 1.7 (legacy); the guidelines are the live rulebook. Facts below are `[docs]`, as of the source dates in Sources — commercial terms change, re-read them before a submission.

### 11.1 Commercial model

| Topic | Rule (as of the source) | Consequence for design |
|---|---|---|
| Price | Chosen from a fixed list from €49.99 to €4,999.99 excl. tax; free products only from official partners | A "free core + paid add-on" model is not available to ordinary sellers; the paid module must justify at least the entry price over the native free module |
| Seller fee | Annual fee of €99 per module or theme since May 2024 | Many tiny modules cost more than one well-scoped module |
| Licence | "strictly limited to a single production store", tied to one production URL; extra installs on test/development environments are permitted; the purchase stays owned by the buyer | Licence checks must not block staging copies or domain changes during migration; never phone home in a way that breaks the shop when the check fails |
| Support & updates ("Business Care") | Mandatory after-sales subscription included with every paid product: 12 months, auto-renewing yearly at 40 % of the product price; covers all minor and major updates and unlimited support while active. Without it the buyer keeps the licence but may be refused support and gets no new updates. It replaced the former 3-month "Zen" guarantee on 1 July 2021 | Merchants expect at least a year of compatibility updates and answered tickets; updates must be safe to apply (upgrade scripts) because they are part of what was paid for |
| Seller support duties | Answer within one working day (auto-replies do not count); resolve anomalies within 30 working days or reimburse; support runs through the marketplace messaging | Diagnostics/export features (section 9) pay for themselves; documentation must let support work without FTP access |
| Compatibility duty | New submissions must be compatible with the latest PrestaShop version or are rejected; since 1 Feb 2026 updates of products not compatible with the latest version are rejected; sellers must keep compatibility "within 6 months following the release" of a new version | Plan and budget each new PrestaShop release; keep the cross-version test matrix alive |
| Quality badge ("Verified+") | Requires working on at least the two latest majors (8.x and 9.x), clean validation, and only unavoidable overrides | Avoiding overrides and deprecated APIs has direct commercial value |
| Refunds to buyers | Eligible up to one month after purchase when: not downloaded; technical malfunction after an unsuccessful support contact; or the product sheet/demo misled the buyer about essential qualities. The marketplace may refund without the seller's consent when obligations are not met; no statutory withdrawal right once the digital content is downloaded | The listing is a contract: every claimed feature must work on every claimed version/theme; "misleading sheet" is a refund ground |
| Reviews and ranking | Only buyers/downloaders can review; invitation about 10 days after purchase; ratings below 3/5 are held 7 days so the seller can react; ranking factors listed as sales in the last 3 months, update frequency, ratings, review count | First-week experience (install, first run) decides the rating; regular releases help ranking |

### 11.2 Technical rules that cause automatic rejection

From the guidelines' *Technical development standards* ("These rules are non-negotiable"):

- Technical name identical across all ZIP versions (since December 2025); ZIP named after the module, same folder name, no version number; `module_key` in the constructor; semantic versioning, a validated version number cannot be re-submitted.
- Every PHP file starts with the `_PS_VERSION_` guard; every directory contains `index.php`; the module root contains `.htaccess`.
- Compatibility declared precisely in `ps_versions_compliancy` — the guideline's example comments "Never use `_PS_VERSION_` here" for `max` (native modules still do; for a marketplace build set an explicit upper bound).
- Never alter core tables; never modify core or other modules' files.
- Zero errors, warnings or notices with debug mode on.
- Code, comments and default texts in English.
- All SQL variables sanitised; all Smarty variables escaped; secure token on AJAX and external entry points.
- Forbidden functions: `serialize`/`unserialize`, `eval`, unrestricted file operations.
- Overrides: not forbidden but "use sparingly" (help center: at most 2–3); they are listed publicly on the product page.

Still cited from the legacy 1.7 checklist and the developer good-practices page: the ZIP must be self-sufficient (nothing downloaded after install); AJAX and cron scripts live in controllers; configuration keys prefixed with the module name; `CREATE TABLE … IF NOT EXISTS`; no obfuscated code; no external links or personal contact details in code or documentation; no leftover debug code or commented-out code; check PHP extensions before using them. Details and the automated checks: [[validator-rules]], [[distribution-quality]].

### 11.3 Listing requirements

| Element | Requirement (guidelines, *Content and marketing standards*) |
|---|---|
| Name | Max 70 characters; no "PrestaShop", "Module", version numbers or unproven superlatives |
| Short description | Max 250 characters; at least 3 distinct features in the description |
| Icon | 256 × 256 px |
| Screenshots | At least 3 per supported language, minimum 1000 × 1000 px, mix of back-office and front-office views |
| Documentation | PDF, English mandatory plus one per listing language, named `readme_<iso>.pdf` |
| Demo | "Highly recommended (soon mandatory)" with a back-office demo account |
| Changelog | Detailed English description of changes for every submission |
| Product page (generated) | Shows compatibility range, minimum PHP and an override report |

Validation runs in stages (automated check, then technical review, then marketing review), with a maximum of 3 submissions per day.

## 12. Why modules get bad reviews and refund requests

What is documented `[docs]` (marketplace help centers, section 11): the three refund grounds — never downloaded, **malfunction not solved by support**, **listing or demo misled the buyer** — and the seller duties whose breach lets the marketplace refund directly (no answer within one working day, no fix within 30 working days).

Community and agency write-ups (secondary evidence, dated 2026; URLs in Sources) describe the recurring causes behind those two grounds:

| Cause reported | Typical trigger | Prevention in the module |
|---|---|---|
| An update breaks the shop | PrestaShop, PHP or module update; "the merchant discovers the issue when customers can no longer order" | Cross-version tests for every release; defensive hooks; upgrade scripts; clear compatibility matrix |
| Module lags an external API | Carrier/payment provider changes an endpoint without notice | Timeouts, fallbacks, version pinning, monitoring of API errors in the diagnostics page |
| Module not updated with the core | "An older module calls a method that the new core no longer has" | Static scan against removed APIs; no reliance on deprecated helpers ([[breaking-changes-8]], [[breaking-changes-9]]) |
| Override collisions and stale cache | Two modules overriding the same class; overrides colliding with core changes | Hooks instead of overrides; cache clearing on install/upgrade |
| Developer goes quiet | No compatibility updates over several releases, unanswered support thread, changelog that stops | Release cadence and changelog as part of the product |
| Abandoned or forgotten components | Old modules and overrides left installed become security liabilities | Clean uninstall; security fixes back-ported to supported lines |

Experience-based heuristics `[heuristic]` (no primary source — use as review prompts, not as facts):

1. **First-run failure**: fatal error or blank page on install, or nothing visible after install with no hint what to configure.
2. **"Does not work with my theme"**: output depends on a hook or markup the theme changed; no fallback, no instructions.
3. **Checkout regressions**: a marketing or tracking module slows or breaks cart/checkout; merchants uninstall immediately and rate 1 star.
4. **Feature gap vs listing**: the screenshot shows an option that exists only in one context (desktop, one language, simple products).
5. **Wrong amounts**: prices, discounts or totals that differ between widget, cart and order (tax mode, currency, combinations, group prices).
6. **Lost settings or data on upgrade/reset.**
7. **No per-language texts** or hard-coded wording in one language.
8. **Speed**: assets and queries on every page; merchants measure with public speed tools and blame the last module installed.
9. **Silent failure**: external API down or credentials wrong, nothing in BO says so.
10. **Leftovers after uninstall**: tabs, tables, hooks, cron jobs, overrides.
11. **Support cannot diagnose**: no logs, no diagnostics, so every ticket becomes a request for BO/FTP access.
12. **Licence or call-home logic** that breaks staging copies or domain migrations.

## 13. Checklists

### A. Before proposing a function (design time)

- [ ] The merchant's job-to-be-done is written in one sentence, with who does what before and after.
- [ ] The function is useful with default settings right after install; first-run guidance is defined.
- [ ] Every shopper-visible text is per-language; every amount follows currency, rounding and tax display of the context.
- [ ] Behaviour is defined for: guest, logged-in, other customer group, catalog mode, maintenance, mobile, RTL, second currency, product with combinations, out-of-stock, virtual product, order created outside checkout.
- [ ] Core object reused where one exists (cart rule, specific price, order state, order payment, credit slip, customer thread, carrier) instead of parallel storage.
- [ ] Where the merchant sees the result in BO (order page, list column, log, report) is defined.
- [ ] Data stored, its retention, export/erase behaviour and what uninstall/reset does are defined.
- [ ] Failure behaviour is defined for every external dependency (timeout, wrong credentials, quota): the shop keeps selling.
- [ ] Legal touchpoints identified for the target regions (consent, price reductions, reviews, withdrawal, accessibility, payment authentication).
- [ ] Hooks used exist on every target version **and** in every target theme, or a fallback is planned.
- [ ] Performance: which pages get assets/queries, and the budget.
- [ ] What a test must prove is listed (take it from the archetype profile).

### B. Reviewing an existing module (ship gate)

- [ ] Fresh install → no notice/warning/exception on front and back office with default settings; module manager actions (enable, disable, reset, uninstall, reinstall, upgrade from the previous release) all succeed.
- [ ] With the module unconfigured or its external service down: front office unchanged, checkout works.
- [ ] Config form: validation messages specific, values kept on error, per-language fields, secrets masked, help texts present.
- [ ] Front office on phone width and desktop, Classic and (9.1) Hummingbird: no overlap, no layout shift, keyboard-operable, strings translated, RTL sane.
- [ ] Guest / customer / second group / second currency / tax-excl. group each show correct amounts; catalog mode hides commerce features.
- [ ] Pages where the module shows nothing: no module asset, no module query.
- [ ] BO: data visible on the relevant core page; lists filter/sort/export; permissions respected; destructive actions confirmed.
- [ ] E-mails/notifications: right language, once per event, switchable, templates present for shipped languages.
- [ ] Upgrade from previous version keeps settings and data; uninstall behaviour matches what the UI promises.
- [ ] Customer-linked data is exported and erased through the privacy hooks.
- [ ] Logs useful and free of secrets/personal data; diagnostics available; documentation and changelog match the release.
- [ ] Declared compatibility (versions, PHP, themes) equals what was tested.
- [ ] Marketplace technical rules pass ([[validator-rules]], [[distribution-quality]]).

## 14. Elicitation questions for the module owner

Ask what is not already evident; record the answers as decisions.

**Market and buyer**
1. Who is the merchant (size, catalogue, country, technical skill) and who operates the module day to day — owner, staff, agency?
2. Which countries, languages and currencies must work at launch? Any RTL language?
3. B2C, B2B or both? Do customer groups see different prices or tax display?
4. Is it sold on the marketplace, delivered to one client, or internal? Free, one-off, or with paid support/updates?

**Function and flow**
5. What does the merchant do by hand today that this replaces? What is the single outcome that makes them keep the module?
6. What must work immediately after install with no configuration?
7. Which core setting or native module does this overlap with, and should it extend or replace it?
8. What happens for guests, for orders created in the back office, and for orders paid later?
9. Where should staff see the result: order page, order list, customer page, a report, an e-mail?

**Quality bar**
10. Which PrestaShop and PHP versions, which themes and which checkout (native or a one-page-checkout module) are promised?
11. Expected scale: products, orders per day, subscribers, API calls per day?
12. What is the acceptable impact on page speed, and on which pages may assets load?
13. Which external services are involved, and what should shoppers and staff see when one is down?

**Data, legal, support**
14. What personal data is stored, for how long, and who may see it in BO?
15. On uninstall or reset: keep data, ask, or delete?
16. Which regional rules apply (consent before tracking, price-reduction history, review authenticity, withdrawal information, accessibility, payment authentication, local tax/invoice rules)?
17. Who answers support requests, in which languages, and what do they need from the merchant to diagnose (logs, diagnostics export)?
18. What is the update policy when PrestaShop releases a new minor/major?

## Traps

- **"Reset" wipes data** `[core]`: without a `reset()` method, the module manager's Reset runs `uninstall()` then `install()`. Support teams tell merchants to "reset the module" as a first step.
- **A hook exception is fatal on 1.7.8 and silent on 8.1/9.1** `[core]`: `Hook::callHookOn()` (`classes/Hook.php`) has no try/catch on 1.7.8; on 8.1 and 9.1 it catches `Exception` — not PHP `Error` — and returns an empty string unless debug mode is on. The same bug is an error page on one version and a feature that "does nothing" with no trace on another, and a `TypeError` or undefined method still breaks the page everywhere. Handlers that touch external services or optional data catch `\Throwable`, log, and render nothing.
- **Group authorisation silently hides a module** `[core]`: front-office hook execution is filtered by `module_group`; a new customer group created after install may not be authorised for the module, so its hooks do not run for those customers. A diagnostics page should list unauthorised groups.
- **`Tools::displayDate()` changed shape** `[core]`: 1.7.8 `displayDate($date, $id_lang = null, $full = false, $separator = null)`; 8.1 `displayDate($date, $full = false)`; 9.1 `displayDate($date, bool $full = false)`. A legacy call `displayDate($d, null, true)` shows no time on 8.1 and raises a `TypeError` on 9.1 (null into a `bool` parameter). Call it with one argument for a date; for date + time format with the language's `date_format_full` yourself.
- **`Tools::displayPrice()` removed on 9.1** `[core]`: it still exists (deprecated) on 1.7.8 and 8.1. The Smarty `{displayPrice}` function is registered for the admin Smarty only (`config/smartyadmin.config.inc.php`), implemented by `Tools::displayPriceSmarty()` on all three.
- **Maintenance mode blocks module endpoints** `[core]`: payment notifications and cron URLs handled by a `ModuleFrontController` get the 503 maintenance page unless the controller deliberately opts out. Merchants enable maintenance during upgrades — exactly when missed notifications hurt.
- **Log is not an audit trail on 9.1** `[core]`: `PS_MIN_LOGGER_LEVEL_IN_DB` can drop informative entries; duplicates are collapsed unless `$allowDuplicate` is true. Keep money/consent evidence in module tables.
- **Mail template language fallback hides missing translations** `[core]`: the chain recipient language → default language → English means a missing translation is sent in another language rather than failing; tests must assert the language, not only delivery.
- **Smarty cache varies by group, not by customer** `[core]`: caching a block that contains customer- or cart-specific content with the default cache id leaks it to other visitors of the same group.
- **Phone and postcode are optional by default** `[core]`: features that need them (messaging, courier rates) must handle absence and should tell the merchant how to make them required (BO *Customers → Addresses → required fields*; country settings for postcode).
- **A promise of "compatible with all themes"** `[heuristic]` is unfalsifiable and generates refunds; promise standard hooks plus documented overrides.

## Tips and tricks

- Write the listing's feature list first, then check each line against checklist A — features that cannot survive "guest / second currency / mobile / order from BO" are cut or scoped before code exists.
- Ship a diagnostics page early: it is the cheapest way to cut support time, and it doubles as an install self-test (hooks registered, theme renders them, cron ran, API reachable).
- Give every notification, widget and rule a "send test / preview as customer X" action; merchants configure by trial.
- Default to *off* for anything that sends data to a third party or contacts a customer; default to *on* for passive display with safe defaults.
- Put the module version in every asset URL through core's asset registration so CDN/browser caches refresh on upgrade.
- When a feature depends on a core setting (stock management, guest checkout, cart rules, B2B mode), read it and explain in the config page why the feature is inactive instead of failing silently.
- Keep one "compatibility matrix" table in the documentation (PrestaShop × PHP × theme × checkout) and update it from automated test results, not from memory.

## Sources

All accessed 2026-12-23. EU acts were read from the Publications Office copy of the official text (`publications.europa.eu/resource/celex/<CELEX>`), the same text EUR-Lex serves.

PrestaShop project and marketplace
- https://prestashop.com/docs/prestashop-marketplace-guidelines/ (pages *technical-development-standards*, *content-and-marketing-standards*, *prestashop-recommended-quality-standards*, *submission-and-validation-process*, *post-launch-management*, *compliance-and-legal-obligations*; site metadata updated 2026-12-09) — mandatory technical rules, listing specification, validation stages, latest-version compatibility rule, Verified+ criteria
- https://devdocs.prestashop-project.org/1.7/modules/sell/ (legacy, last changed 2021-07-30) — self-sufficient ZIP, controllers for AJAX/cron, prefixed configuration keys, licences
- https://devdocs.prestashop-project.org/9/modules/creation/good-practices/ (last changed 2026-04-13) — overrides tolerance, uninstall clean-up, extension checks, no obfuscation/external links
- https://helpcenter-partners.prestashop.com/hc/en-us/articles/28089957680018-Guide-technical-validation (2025-07-15) — technical validation guide, override limit
- https://helpcenter-partners.prestashop.com/hc/en-us/articles/18768561206162 , …/19941147081874 , …/18369626453522 , …/20177440553874 , …/22329303881618 , …/18371101719314 (updated between 2025-07 and 2026-12) — annual fee, seller obligations (response and resolution times, compatibility within 6 months), Business Care renewal, product sheet, free products, former Zen option
- https://help-center.prestashop.com/hc/en-us/articles/24406738681618 , …/24491043284882 , …/11559491666962 , …/9201828604050 (updated up to 2026-12-07) — licence scope (one production store), Business Care content and price, what happens after expiry
- https://helpcenter-partners.prestashop.com/hc/en-us/articles/18370571411090-How-can-I-make-a-refund (2026-06-30) and https://help-center.prestashop.com/hc/en-us/articles/9753602543250-Cancel-an-order-on-the-PrestaShop-Marketplace (2026-06-10) — refund grounds and limits
- https://helpcenter-partners.prestashop.com/hc/en-us/articles/27121214762514 , …/25135908209042 , …/19059490316690 , …/20883667929234 and https://help-center.prestashop.com/hc/en-us/articles/20797136369170 — reviews (who can review, timing, 7-day hold), ranking factors, product-page conformity block
- https://devdocs.prestashop-project.org/9/basics/installation/system-requirements/ (2026-11-30), https://devdocs.prestashop-project.org/8/basics/installation/system-requirements/ and https://devdocs.prestashop-project.org/1.7/basics/installation/system-requirements/ (2024-11-25) — PHP and database support per version
- https://github.com/PrestaShop/PrestaShop (`composer.json` at tags 1.7.8.11, 8.1.6, 9.1.4) — PHP constraints `^7.1.3`, `>=7.2.5`, `>=8.1`
- https://www.prestashop-project.org/project-organization/release-cycle/ , https://build.prestashop-project.org/news/2023/178-in-extended-support-phase/ (2023-01-05), https://build.prestashop-project.org/news/2025/82x-extended-support-phase/ (2025-07-04), https://build.prestashop-project.org/news/2026/prestashop-8-2-9-security-release/ (2026-11-09) — maintenance status of 1.7, 8.2, 9.x
- https://devdocs.prestashop-project.org/9/modules/concepts/hooks/list-of-hooks/actiondeletegdprcustomer/ , …/actionexportgdprdata/ , …/displaygdprconsent/ and https://github.com/PrestaShop/psgdpr — privacy hooks (`registerGDPRConsent` is in the module source only)

Web standards
- https://web.dev/articles/vitals (last updated 2024-10-31) — Core Web Vitals thresholds and the 75th-percentile rule
- https://digital-strategy.ec.europa.eu/en/policies/web-accessibility-directive-standards-and-harmonisation — EN 301 549 v3.2.1 harmonised (18 Aug 2021), based on WCAG 2.1
- https://developers.google.com/tag-platform/security/guides/consent (2026-10-13), https://developers.google.com/tag-platform/security/concepts/consent-mode (2026-07-30), https://support.google.com/google-ads/answer/13695607 — consent mode v2 parameters, basic vs advanced mode, EEA requirement

EU law (CELEX numbers)
- 32016R0679 — GDPR art. 6, 7, 15, 17, 20, 25, 33
- 02002L0058-20091219 — ePrivacy Directive art. 5(3); https://www.edpb.europa.eu/system/files/documents/files/file1/edpb_guidelines_202005_consent_en.pdf (v1.1, 4 May 2020) — cookie walls, scrolling is not consent
- 32019L2161, 01998L0006-20220528, 02005L0029-20220528, 52021XC1229(06) — Omnibus: price-reduction rule (art. 6a), reviews, ranking; Commission guidance 2021/C 526/02
- 02011L0083-20220528 and 32023L2673 — Consumer Rights Directive art. 6, 8, 9, 16; withdrawal function (art. 11a, applies from 19 June 2026)
- 32015L2366 and 32018R0389; https://www.eba.europa.eu/single-rule-book-qa/qna/view/publicId/2018_4031 ; https://oeil.europarl.europa.eu/oeil/en/procedure-file?reference=2023/0210(COD) — PSD2 SCA, RTS exemptions, merchant-initiated transactions, status of the successor texts
- 32019L0882 — European Accessibility Act art. 2(2)(f), 3, 4(5), 14, 15 and transitional measures
- 32023R0988 — General Product Safety Regulation art. 19, 52
- 32019L0770 and https://www.gesetze-im-internet.de/bgb/__312k.html — digital content updates; German cancellation button
- 32017L2455, https://vat-one-stop-shop.ec.europa.eu/index_en , https://europa.eu/youreurope/business/finance-and-tax/vat/check-vat-number-vies/index_en.htm (last checked 2026-06-18) — OSS, EUR 10 000 threshold, VIES
- 32025L0516 — VAT in the digital age (staged dates)
- 32022R2065 art. 28 and https://digital-strategy.ec.europa.eu/en/library/commission-publishes-guidelines-protection-minors (2025-07-14) — minors-protection scope

Community / secondary (causes of complaints)
- https://www.mon-site-bug.fr/en/blog/modules-livraison-prestashop-colissimo-mondial-relay (2026-03-18) — updates breaking shipping modules, external API changes
- https://informatix.com.pl/en/blog/prestashop-update-problems (2026-10-21) — modules not updated with the core, override collisions
- https://mypresta.rocks/knowledge-base/guides/prestashop-troubleshooting — override conflicts
- https://www.fmemodules.com/en/blog/556-when-should-you-use-a-prestashop-module-instead-of-custom-development (2026-10-09) — unmaintained modules
- https://bithub.it/en/blog/prestashop-woocommerce-plugin-vulnerabilities/ (2026-08-24) — abandoned components

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
