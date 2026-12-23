# Making a module work on the Warehouse theme (IQIT-COMMERCE)

Answers: what a module written against Classic/Hummingbird must change (or check) to look right
and keep working on the commercial **Warehouse** theme — hooks, markup, JS events, cart/checkout,
floating layers, CSS/JS load order — and how to ship one template set for all three themes.
Neighbours: [[theme-integration]] (Classic/Hummingbird contract), [[front-office]] (controllers,
assets, `prestashop` JS object), [[hooks-reference]] (core hook list), [[breaking-changes-9]].

> **This file is NOT derived from a licensed copy of the theme.** The theme source is commercial
> and was not available. Every Warehouse fact below carries one of these tags — read them:
>
> | Tag | Meaning | Trust |
> |---|---|---|
> | `[docs]` | Vendor documentation, vendor support FAQ, vendor changelog on the ThemeForest item page | Vendor-stated, often terse or stale (the doc page still says "Version 4.0") |
> | `[demo]` | Observed in the HTML/CSS/JS of the vendor's public demo store on 2026-12-23 (a PrestaShop 9.x build with the 9.2 one-page checkout active — most likely theme 4.8.3; the page does not expose the theme version) | Real output, but one configuration of ~500 options |
> | `[community 4.8.0]` / `[community 4.5.8]` / `[community 4.4.2]` | Read in theme files that shops committed to public repositories (`config/theme.yml` states that version). Third-party copies: may contain shop edits | Good for hook names and structure, not authoritative |
> | `[core]` | Verified in PrestaShop core/Classic/Hummingbird source of 1.7.8.11, 8.1.6 and 9.1.4 | Authoritative |
>
> **Confirm first, as soon as the real theme folder is readable** (in this order):
> 1. `themes/warehouse/config/theme.yml` → `version`, `meta.compatibility.from`,
>    `global_settings.modules.to_disable`, `global_settings.hooks.modules_to_hook`, `dependencies.modules`.
>    Then check whether the active theme is a child (`themes/<child>/config/theme.yml` has `parent: warehouse`).
> 2. `grep -rnE "\{hook h=|\{widget" themes/warehouse/templates themes/warehouse/modules` and diff the
>    hook names against §5. Repeat for `modules/iqit*/views/templates`.
> 3. `themes/warehouse/_dev/package.json` → `bootstrap`, `swiper`, `vanilla-lazyload` versions;
>    `templates/_partials/head.tpl` → Font Awesome version.
> 4. `modules/iqitthemeeditor/iqitthemeeditor.php` → `addJsVars()` (keys of the JS `iqitTheme`
>    object), `hookDisplayHeader()` (asset ids/priorities), `registerCustomHooks()`.
> 5. `themes/warehouse/modules/ps_shoppingcart/ps_shoppingcart.js` and `_dev/js/components/block-cart.js`
>    (cart refresh contract, §10) and `_dev/js/listing.js` (listing events, §9).
> 6. Back office: IqitThemeEditor options actually set on the shop (header layout, cart style,
>    product tabs style, lazy load, infinite scroll) — they change which template variant renders.

---

## 1. Which Warehouse version runs on which PrestaShop

Vendor-stated, from the changelog headings on the ThemeForest item page `[docs]`; the
`theme.yml` column is what the community copies declare.

| Warehouse | PrestaShop the vendor tags it for | `meta.compatibility.from` seen | Front-end stack |
|---|---|---|---|
| 4.0 – 4.1.7 | 1.7.2+ ("Warehouse 4.0 is compatible with Prestashop 1.7.2.0+") | — | Bootstrap 4, slick carousel |
| 4.1.8 – 4.1.x | 1.7.4.0 minimum | — | |
| 4.2.x | 1.7.5.0 minimum | — | |
| 4.3.x (to 4.3.9) | "[PS 1.7.6]" | — | |
| 4.4.0 – 4.4.4 | "[PS 1.7.7 only]" | 1.7.7.0 `[community 4.4.2]` | Bootstrap 4.2.1; **4.4.2 replaced slick with Swiper** |
| **4.5.0 – 4.5.10** | "[PS 1.7.8]" (4.5.0 = 11 Oct 2021; 4.5.10 = 19 Feb 2025) | 1.7.8.5 `[community 4.5.8]` | Bootstrap 4.2.1, Swiper 6.5.0 (bundled file), vanilla-lazyload 17, Font Awesome 4.7.0 |
| 4.6.0 – 4.6.1 | "[PS 8.0]" (PHP 8) | not seen | not seen — assume 4.5 stack |
| **4.6.2 – 4.6.4** | "[PS 8.1]" (4.6.2 adds PS 8.1 WebP; 4.6.3 "compatibility check with PS 8.1.2", removes addthis module) | not seen | not seen — assume 4.5 stack |
| **4.7.0 – 4.7.2** | "[PS 8.x]" (4.7.0 = 19 Feb 2025; 4.7.2 "compatibility check with PS 8.2.2") | not seen | **Bootstrap 5.3.3**, Swiper upgraded, **Font Awesome 6.7.2**, "Bootstrap 4 backward compatibility" |
| 4.8.0 – 4.8.1 | "[PS 9.x]" (4.8.0 = 04 Sep 2025) | 9.0.0 `[community 4.8.0]` | Bootstrap ^5.3.3, Swiper ^11.2, vanilla-lazyload ^17.3 |
| **4.8.2** | "[PS 9.x]" — "PrestaShop 9.1 / PHP 8.5 compatibility check" | — | same |
| 4.8.3 | "[PS 9.x]" — "Verified compatibility with PrestaShop 9.2", "Added support for One Page Checkout" | — | same |

ThemeForest "Software Version" field `[docs]`: PrestaShop 9.1, 9.0, 8.2, 8.1, 8.0, 1.7.8.x.

What this means for a module that targets 1.7.8 / 8.1 / 9.1 at once:

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Warehouse branch you will meet | 4.5.x | 4.6.2–4.6.4 **or** 4.7.x | 4.8.2+ |
| Bootstrap | 4.2.1 | 4.x (4.6) or 5.3.3 (4.7) | 5.3.3 |
| Font Awesome | 4.7.0 | 4.7 (4.6, unverified) or 6.7.2 + v4 class shims (4.7) | 6.7.2 + v4 class shims |
| Material Icons font | **absent by default** | absent by default | absent by default |

One PrestaShop major can therefore carry two different Bootstrap generations of the same
theme (8.1 with 4.6.x vs 4.7.x). Never infer the Bootstrap version from `_PS_VERSION_` or
from the theme name — see §13.

How to read the installed version `[docs]` (vendor FAQ): "look for iqitthemeeditor module and
check version … Theme version in design > themes should not be considered, since it is cached
value during install". The `iqitthemeeditor` module version tracks the theme version
(`4.8.0` in the 4.8.0 copy `[community 4.8.0]`).

## 2. What kind of theme it is

- **Standalone theme, not a Classic child.** `theme.yml` has `name: warehouse` and no `parent:`
  key `[community 4.4.2/4.5.8/4.8.0]`. It is a *derivative* of the Classic template tree: same
  file layout (`templates/catalog/_partials/miniatures/product.tpl`, `checkout/_partials/steps/*.tpl`
  …), mostly the same Smarty block names, same build tooling (`_dev/package.json` is named
  `prestashop-starter-theme-dev-tools`). Vendor docs: "Theme is based on Bootstrap 4 … build with
  Webpack" `[docs]`.
- **Merchants are told to use a child theme** `[docs]`: sample `theme.yml` is
  `parent: warehouse`, `name: warehousechild`, `assets: use_parent_assets: true`. So on a live
  shop `_THEME_NAME_` is often *not* `warehouse`; `_PARENT_THEME_NAME_` is `[core]`
  (`config/config.inc.php` defines both from `$context->shop->theme`).
- **jQuery is present** — it comes from core's `themes/core.js`, as on Classic (`[core]`: jQuery
  3.5.1 in 8.1.6's `core.js`, 3.7.1 in 9.1.4's; `[demo]`: 3.7.1). The theme's own code is
  jQuery-based.
- **Globals the theme exposes** `[community 4.8.0]` `[demo]`: `window.Swiper` (4.4.2+),
  `window.bootstrap` (4.7+ only), `window.iqitTheme` (option subset, §12),
  `prestashop.iqitLazyLoad`, `prestashop.blockcart.showModal`, `prestashop.responsive`,
  `prestashop.themeSelectors`, `window._BStooltip`.
- **Layouts** `[community]`: `layout-full-width` is the default; `category`, `best-sales`,
  `new-products`, `prices-drop` use `layout-left-column`. `layout-both-columns.tpl` is the base
  layout file, exactly as in Classic.
- **Icons**: Font Awesome only (§12.3). Classic's `<i class="material-icons">` renders as the
  literal ligature text ("shopping_cart") unless the merchant turned on the Material option.

## 3. How the theme is updated — and what survives

- Updates are delivered as file packages that overwrite `themes/warehouse/**` and
  `modules/iqit*/**` (the 4.4.2 package ships `Updates/<from> to <to>/files/themes/warehouse/...`
  and `.../files/modules/...` trees) `[community 4.4.2]`. Anything a module or a developer wrote
  **inside `themes/warehouse/`** — including `themes/warehouse/modules/<yourmodule>/…` template
  overrides and edits to `assets/css/custom.css` — is at risk on every theme update.
- Safe locations, in order of preference:
  1. The module's own `views/` (ship a Warehouse-aware default; nothing to override).
  2. The **child theme**: `themes/<child>/modules/<module>/views/templates/hook/x.tpl`. Core checks
     the active theme first and then the parent theme `[core]`
     (`classes/module/Module.php::_isTemplateOverloadedStatic` — `_PS_THEME_DIR_` then
     `_PS_PARENT_THEME_DIR_`, three sub-paths each, identical on all three versions).
  3. IqitThemeEditor "custom CSS / JS" fields — stored in configuration and regenerated, so they
     survive file overwrites (§12.4).
- A module's **CSS/JS can be overridden the same way**: assets registered by relative path
  (`registerStylesheet('…', 'modules/<m>/views/css/x.css')`) are resolved against
  `[_PS_THEME_URI_, _PS_PARENT_THEME_URI_, __PS_BASE_URI__]` in that order `[core]`
  (`classes/controller/FrontController.php` constructor → `StylesheetManager`/`JavascriptManager`;
  `classes/assets/AbstractAssetManager.php::getFullPath`). Warehouse itself uses this to replace
  `modules/ps_shoppingcart/ps_shoppingcart.js` (§10), and the vendor FAQ uses it to neutralise a
  third-party module's CSS (`themes/warehouse/modules/colissimo/views/css/colissimo.modal.css`)
  `[docs]`. Consequence: register assets by **relative path**, never by absolute URL, so a
  merchant can patch them without touching the module.
- Never write files into the theme folder from `install()`. If the module must offer an
  override, document the child-theme path instead.

## 4. Companion modules and the native modules they displace

Confirmed list — `dependencies.modules` + `to_enable` of `theme.yml` `[community 4.8.0]`, names
match the vendor documentation `[docs]`:

| Module | Role | Native module it stands in for |
|---|---|---|
| `iqitthemeeditor` | ~500 design/layout options, generated CSS, custom code, creates theme hooks | `ps_themecusto` |
| `iqitelementor` | Page builder (fork of Elementor): home, CMS, category, product, brand, blog content | `ps_customtext`, `ps_banner`, `ps_imageslider` (content blocks) |
| `iqitmegamenu` | Horizontal / vertical / mobile menu | `ps_mainmenu` |
| `iqitsearch` | Header search + autocomplete (registers `displaySearch`) | `ps_searchbar` |
| `iqitlinksmanager` | Link blocks (`displayNav1`, `displayFooter`) | `ps_linklist` |
| `iqithtmlandbanners` | HTML/banner blocks on ~30 hooks | `ps_customtext`, `ps_banner` |
| `iqitcontactpage` | Contact info + map (`displayContactMap`, `displayFooter`) | `ps_contactinfo` |
| `iqitwishlist` | Wishlist | `blockwishlist` |
| `iqitcompare` | Product comparison | — |
| `iqitreviews` | Reviews (`displayProductListReviews`, `displayProductRating`, `displayProductExtraContent`) | `productcomments` (theme still ships template overrides for it) |
| `iqitcrossselling` | "Customers also bought" (`displayFooterProduct`, `displayModalCartCrosseling`, `displayShoppingCart`) — doc: "replacement module for … ps_crossselling" | `ps_crossselling` |
| `iqitadditionaltabs` | Extra product tabs (`displayProductExtraContent`) | — |
| `iqitextendedproduct` | Product video / 360° (`displayAfterProductThumbs`, `displayAsFirstProductImage`, `displayAsLastProductImage`) | — |
| `iqitsizecharts` | Size guide modal (`displayProductVariants`, `displayProductListBelowButton`) | — |
| `iqitcountdown` | Special-price countdown (`displayCountDown`) | — |
| `iqitfreedeliverycount` | "Amount left for free delivery" (`displayCartAjaxInfo`) | — |
| `iqitproductsnav` | Prev/next product (`displayAfterBreadcrumb`) | — |
| `iqitproducttags` | Tags on product page (`displayProductAdditionalInfo`) | — |
| `iqitproductflags` (4.7+) | Campaign flags (`displayProductCampagains` — spelled like that) | — |
| `iqitproductvariants` (4.7+) | Links sibling products as variants | — |
| `iqitcookielaw` | Cookie notice (`displayBeforeBodyClosingTag`) | — |
| `iqitpopup` | Newsletter/HTML popup (`displayBeforeBodyClosingTag`) | — |
| `iqitsociallogin` | Social login (`displayCustomerLoginFormAfter`, `displayRegistrationBeforeForm`, `displayCheckoutLoginFormAfter`) | — |
| `iqitemailsubscriptionconf` | Front controller that shows the `ps_emailsubscription` result on its own page | — |
| `iqitdashboardnews`, `iqitcustomwidget` | Back-office news; dependency entry | — |
| `ph_simpleblog`, `ph_blog_column_custom`, `ph_relatedposts`, `revsliderprestashop` | Bundled third-party blog and Slider Revolution | `ps_imageslider` |
| `iqitaddthisplugin` | Social sharing — **removed in 4.6.3** ("removed deprecated addthis plugin") `[docs]` | `ps_sharebuttons` stays in use |

Modules `theme.yml` **disables when the theme is enabled** (`global_settings.modules.to_disable`):

| | 4.5.8 copy | 4.8.0 copy (adds) |
|---|---|---|
| `to_disable` | `ps_linklist`, `ps_mainmenu`, `ps_categorytree`, `ps_featuredproducts`, `ps_searchbar`, `ps_imageslider`, `ps_customtext`, `blockreassurance`, `ps_banner`, `ps_contactinfo`, `ps_socialfollow`, `blockwishlist` | `ps_bestsellers`, `ps_newproducts`, `ps_viewedproduct`, `ps_specials`, `ps_themecusto`, `psxdesign` |

`[community]` — the 4.8.0 copy's `theme.yml` carries at least one shop-specific line, so treat
the right-hand column as "seen once". Core applies the list at theme-enable time `[core]`
(`src/Core/Addon/Theme/ThemeManager.php`: `doDisableModules`, `doEnableModules`, `doHookModules`).

Native modules the theme **requires to stay enabled**: `ps_shoppingcart` (rendered with
`{widget_block name="ps_shoppingcart"}`; FAQ: "make sure ps_shoppingcart module is installed,
enabled and … ajax cart is enabled" `[docs]`), `ps_customersignin`, `ps_languageselector`,
`ps_currencyselector`, `ps_emailsubscription` (`{widget name="ps_emailsubscription" hook='displayFooter'}`
in every footer variant), `ps_facetedsearch` (`{widget name="ps_facetedsearch"}` above the list),
`contactform` (`{widget name="contactform"}` on the contact page) `[community 4.8.0]`.

What this means for a custom module:
- **Do not depend on a displaced native module** (its hook output, its JS, its CSS classes, its
  configuration keys): `Module::isEnabled('ps_searchbar')` is false, `#search_widget` is
  `iqitsearch`'s, `.blockreassurance_product` does not exist, `blockwishlist`'s JS/API is absent.
  Guard: `if (Module::isEnabled('ps_xxx')) { … }` (`[core]` — static method on all three).
- **Do not render another module's widget blindly**: `{widget name='ps_mainmenu'}` on a disabled
  module outputs nothing — fine — but styles written for its markup will not apply to
  `iqitmegamenu`'s (`#iqitmegamenu-horizontal`, `nav#cbp-hrmenu`).
- The reassurance area still exists as a **hook** (`displayReassurance` is dispatched on product,
  cart and checkout, §5) even though `blockreassurance` is off.

## 5. Hooks — kept, dropped, relocated, added

Method: every `{hook h=…}` / `$HOOK_*` in `themes/warehouse/templates/**` of the 4.5.8 and
4.8.0 copies, diffed against Classic's `templates/**` of the matching PrestaShop version
(1.7.8.11 and 9.1.4) and against Hummingbird 9.1.4. Warehouse figures are `[community]`,
Classic/Hummingbird figures are `[core]`.

### 5.1 Standard hooks that Warehouse templates do NOT dispatch

| Hook | Classic 1.7.8 | Classic 8.1 | Classic 9.1 | Warehouse 4.5.8 | Warehouse 4.8.0 | What to use instead |
|---|---|---|---|---|---|---|
| `displayLeftColumnProduct` | yes | yes | yes | **no** | **no** | `displayRightColumnProduct` (product sidebar, §8) or `displayProductAdditionalInfo` |
| `displayContactLeftColumn`, `displayContactRightColumn`, `displayContactContent` | — | yes | yes | n/a | **no** | The contact page calls `{widget name="iqitcontactpage" …}` and `{widget name="contactform"}` directly; no generic hook. Use `displayContentWrapperTop/Bottom` + a page-name check |
| `displayCartExtraProductInfo` | — | yes | yes | n/a | **no** | `displayCartExtraProductActions` (dispatched) |
| `displayCustomerAccountTop` | — | — | yes | n/a | **no** | `displayCustomerAccount`, or theme hook `displayMyAccountDashboard` |
| `displayModalContent` (Hummingbird only) | — | — | — | — | **no** | `displayBeforeBodyClosingTag` |
| `displayOrderDetail` as `{hook}` (Hummingbird) | — | — | — | — | uses `{$HOOK_DISPLAYORDERDETAIL nofilter}` like Classic | Register `displayOrderDetail`; core fills the variable (`controllers/front/OrderDetailController.php`) `[core]` |

Everything else Classic dispatches from its templates is also dispatched by Warehouse 4.8.0,
including `displayAfterBodyOpeningTag`, `displayBeforeBodyClosingTag`, `displayWrapperTop/Bottom`,
`displayContentWrapperTop/Bottom`, `displayBanner`, `displayNav1/2`, `displayTop`,
`displayNavFullWidth`, `displayLeftColumn`, `displayRightColumn`, `displayFooterBefore`,
`displayFooter`, `displayFooterAfter`, `displayHeaderCategory`, `displayFooterCategory`,
`displayProductPriceBlock`, `displayProductListReviews`, `displayAfterProductThumbs`,
`displayProductActions`, `displayProductAdditionalInfo`, `displayReassurance`,
`displayRightColumnProduct`, `displayFooterProduct`, `displayShoppingCart`,
`displayShoppingCartFooter`, `displayCartExtraProductActions`, `displayCrossSellingShoppingCart`,
`displayExpressCheckout`, `displayCheckoutSummaryTop`, `displayCheckoutSubtotalDetails`,
`displayPersonalInformationTop`, `displayPaymentTop`, `displayPaymentByBinaries`,
`displayAddressSelectorBottom` and `displayCheckoutBeforeConfirmation` (the last two only from
4.8.0, as in Classic 9.1), `displayOrderConfirmation1/2`, `displayCustomerAccount`,
`displayCustomerLoginFormAfter`, `displayCMSDisputeInformation`, `displayCMSPrintButton`,
`displayNotFound`, `displaySearch` (404 page, still called in 4.8.0), `displayAfterTitleTag`,
`displayAdditionalCustomerAddressFields`, `displayGDPRConsent`, `displayNewsletterRegistration`,
`displayMyAccountBlock`, `displayCartModalContent`, `displayCartModalFooter`.

"Dispatched" does not mean "visible": several of those sit inside a template *variant* that the
merchant may not have selected (§8 tabs, §11 header layouts), and on mobile the whole desktop
header is replaced (§11.3).

### 5.2 Same hook, different place or wrapper

| Hook | Classic `[core]` | Warehouse `[community 4.8.0]` | Consequence |
|---|---|---|---|
| `displayProductListReviews` | after the price block | grid layouts 1 and 3: **before** the price, after brand/reference; layout 2: after the price | Do not rely on "stars sit under the price" spacing |
| `displayProductPriceBlock` (list) | `old_price`, `before_price`, `custom_price`, `unit_price`, `weight` | same types in the grid miniatures; **`custom_price` is not called** in the list-view, small and small-grid miniatures | A module replacing the price via `custom_price` leaves list view / sidebars with the core price |
| `displayAfterProductThumbs` | inside `product-cover-thumbnails.tpl`, under the thumbs | in `product.tpl`, wrapped in `<div class="after-cover-tumbnails text-center">` (sic); `iqitextendedproduct` puts its video/360 buttons there | Content is centred; it shares the row with theme buttons |
| `displayProductActions` | inside `.product-add-to-cart`, after the quantity row | same file, same place — but the theme's own wishlist/compare buttons use `displayAfterProductAddCartBtn` *inside* the button row | To sit next to the button use the theme hook (§5.3); `displayProductActions` output lands on its own line below |
| `displayReassurance` | product page (under additional info), cart, checkout | same three places; nothing native is hooked (blockreassurance disabled); the page builder / `iqithtmlandbanners` can target it | Area may be empty or contain merchant HTML |
| `displayTop` | inside `.header-top .row`, next to the logo; carries menu, search, cart | inside `<div class="col-12"><div class="row">…</div></div>` **under** the header row in all 8 desktop variants; search, sign-in and cart are *not* rendered through it | Output must be a Bootstrap `.col…`; it is a full-width strip, not "next to the cart" |
| `displayNav1` / `displayNav2` | top bar left / right | top bar `.left-nav` / `.right-nav` of `nav.header-nav` (desktop only) | Hidden on mobile (§11.3) |
| `displayNavFullWidth` | under the header | after the header block in variants 1–5 and 8; **not called in variants 6 and 7** (sidebar headers) | |
| `displayLeftColumn` | left column | left column, preceded by `displayVerticalMenu`; only on layouts with a left column (category, best-sales, new-products, prices-drop by default) | Not on product/home/cart |
| `displayFooter` | `.footer-container .row` | `#footer-container-main .row`; expects **column blocks** (§11.4) | Bare `<div>` breaks the grid |
| `displayHome` | home content | `index.tpl` prints `$HOOK_HOME`; `revsliderprestashop` and `iqitelementor` are hooked there, so module output is above or below the *whole* page-builder layout | To sit between builder sections use the Module widget (§6) |
| `displayCartModalContent` / `displayCartModalFooter` | add-to-cart modal | modal template only — **not rendered when the merchant chose "notification" or "open cart" confirmation** (§10.1) | |

### 5.3 Hooks that exist only on Warehouse

Positions read from the templates `[community 4.8.0]`; all but the four marked † are also in 4.5.8.

| Hook | Where it renders | Parameters / wrapper |
|---|---|---|
| `displayAfterTitle` | `<head>`, right after `<title>` (next to core's `displayAfterTitleTag`) | — |
| `displayNavCenter` | top bar, centre column | `.col.col-auto.center-nav.text-center` |
| `displayHeaderTop` | first child of `#desktop-header`, above the logo row | — |
| `displayHeaderLeft` / `displayHeaderCenter` / `displayHeaderRight` | logo column / centre column / under the buttons column of the desktop header (all 8 variants) | free HTML |
| `displayHeaderButtons` | between sign-in and cart in the "button" header variants (2, 3, 4, 6, 8) | wrap in `<div class="col col-auto header-btn-w">` + `<a class="header-btn"><i class="fa … icon"></i><span class="title">…</span></a>` to match `[demo]` |
| `displayHeaderButtonsMobile` | mobile header bar, between account and cart (all 3 mobile variants) | `<div class="col col-auto col-mobile-btn"><a class="m-nav-btn"><i class="fa …"></i><span>…</span></a></div>` `[demo]` |
| `displayMainMenu` / `displayVerticalMenu` | menu slot of the header (variants 1–5, 8) / left column or sidebar header (6, 7) | owned by `iqitmegamenu` |
| `displayAfterIqitMegamenu` | inside `iqitmegamenu`'s horizontal template | — |
| `displayAboveMobileMenu` / `displayBelowMobileMenu` | top / bottom of the off-canvas mobile menu (`iqitmegamenu` `mobile.tpl`) — since 4.4.0 `[docs]` | — |
| `displayBelowHeader` | after desktop + mobile header, before `#wrapper` | full width |
| `displayAfterBreadcrumb` | right end of the breadcrumb row | `iqitproductsnav` uses it |
| `displayWrapperTopInContainer` / `displayWrapperBottomInContainer` | first / last child of `#inner-wrapper.container` | inside the page container (core's `displayWrapperTop/Bottom` are outside it) |
| `displayProductListFunctionalButtons` | product miniature, icon strip over the image (`.product-functional-buttons-links`), before the quick-view icon | param `product`; output one `<a>` with an `<i class="fa …">`. Core also knows this hook name (native `blockwishlist` uses it) but Classic's templates do not call it |
| `displayProductListBelowButton` | product miniature, after the add-to-cart block | param `product` |
| `displayCountDown` | miniature price block (when discounted) and product price block | no params (`iqitcountdown`) |
| `displayProductCampagains` † | miniature (above the name, `position='miniature'`) and product page (`position='small-product'` / `'highlighted-product'`) | params `product`, `position`, `align` |
| `displayGridBanners` † | end of the product grid | param `nbProdutsShown` (sic) |
| `displayProductRating` | product page header, under the H1 | param `product`; `iqitreviews` (4.5.8 `theme.yml` also hooks `productcomments` here) |
| `displayProductVariants` | product page form, above the attribute selectors; also in quick view | param `product` |
| `displayAfterProductAddCartBtn` | product page, **inside** the quantity/add-to-cart `.row`, after the button | param `product`; output `<div class="col col-sm-auto"><button class="btn btn-secondary btn-lg btn-iconic">…</button></div>` `[demo]` |
| `displayAfterProductThumbs2` | product page, under the gallery, second block (`.after-cover-tumbnails2.mt-4`) | param `product`; free area — nothing hooked by default |
| `displayAsFirstProductImage` / `displayAsLastProductImage` | inside the gallery Swiper (cover and thumbs) as an extra slide | params `product`, `imageCarusel` = `'large'` or `'thumb'`; must output a `.swiper-slide` |
| `displayAboveProductsTabs` | product page, between the info row and the tabs | — |
| `displayProductElementor` / `displayCategoryElementor` / `displayManufacturerElementor` / `displayBlogElementor` / `isJustElementor` | page-builder content slots | owned by `iqitelementor`; do not hook |
| `displayCartAjaxInfo` | side/drop-down cart, add-to-cart modal, notification, checkout summary totals | `iqitfreedeliverycount` |
| `displayCartAjaxInfoBlock` / `displayCartAjaxInfoModal` | side/drop-down cart only / add-to-cart modal only | free areas |
| `displayModalCartCrosseling` | add-to-cart modal, product carousel area | param `product` (sic spelling) |
| `displayMyAccountDashboard` | customer account landing page (since 4.1.x `[docs]`) | — |
| `displayRegistrationBeforeForm` / `displayCheckoutLoginFormAfter` | registration page above the form / checkout step 1 after the login form | social login |
| `displayCheckoutFooter` | simplified checkout footer (only when that theme option is on) | `.row` → output columns |
| `displayAmazzingFilter` | above the product list, next to `{widget name="ps_facetedsearch"}` | built-in slot for the third-party Amazzing Filter module |
| `litespeedEsiBegin` / `litespeedEsiEnd` | around cart, sign-in, search, selectors | LiteSpeed Cache ESI punch-holes ("build in lightspeed module compability" `[docs]`) |

Hook rows that `iqitthemeeditor` creates in the `hook` table at install (`registerCustomHooks()`
`[community 4.8.0]`): `displayHeaderLeft`, `displayHeaderButtons`, `displayMyAccountDashboard`,
`displayWrapperBottomInContainer`, `displayWrapperTopInContainer`, `displayNavCenter`,
`displayHeaderButtonsMobile`, `displayBelowHeader`, `displayCheckoutFooter`,
`displayAboveMobileMenu`, `displayBelowMobileMenu`, `displayCartAjaxInfoModal`,
`displayCartAjaxInfoBlock`, `displayHeaderTop`, `displayNotFound`, `displayAboveProductsTabs`,
`displayAsLastProductImage`, `displayAsFirstProductImage`. The other theme hooks get their row
when the first module registers them.

### 5.4 How to use a theme-only hook from a cross-theme module

`Hook::registerHook()` creates a missing hook row on all three versions `[core]`
(`classes/Hook.php`: "If hook does not exist, we create it"). So this is legal everywhere:

```php
// install(): the theme hook is simply never dispatched on Classic/Hummingbird
$this->registerHook('displayProductAdditionalInfo');        // portable fallback
$this->registerHook('displayAfterProductAddCartBtn');       // Warehouse: next to the button

public function hookDisplayAfterProductAddCartBtn(array $params)
{
    return $this->renderButton($params, 'warehouse-btn');   // .col wrapper variant
}

public function hookDisplayProductAdditionalInfo(array $params)
{
    if ($this->getThemeFlavour() === 'warehouse'           // §13
        && $this->isRegisteredInHook('displayAfterProductAddCartBtn')) {
        return '';                                          // avoid rendering twice
    }
    return $this->renderButton($params, 'default');
}
```

- The method **must exist** for every registered hook: on 8.x/9.x core throws
  `PrestaShopModuleException` in dev mode for a registered hook without a `hookXxx` method (unless
  the module implements `WidgetInterface`) `[core]`. See [[hooks]].
- Cost of the extra row on non-Warehouse shops: one line in `ps_hook` and one in
  `ps_hook_module`; the hook is never executed. If the project rule is "no dead hook rows",
  register theme hooks from the configuration page ("Re-detect theme" action) instead of
  `install()` — but then a later theme switch needs that action again.
- Always keep a **portable fallback hook** registered; a merchant can unhook the fallback in
  Design > Positions, a missing registration cannot be added without code.

### 5.5 Enabling the theme re-writes hook registrations (module "disappears")

`theme.yml` → `global_settings.hooks.modules_to_hook` is applied when the theme is enabled (and
on "reset to defaults"). For every display hook listed there, core **replaces** the module list;
previously hooked modules are kept **only if the list contains the `~` placeholder** `[core]`
(`src/Core/Module/HookConfigurator.php::getThemeHooksConfiguration`, same algorithm on all three).

Warehouse's list `[community 4.5.8/4.8.0]`:

| Listed **without** `~` → third-party modules are unhooked | Listed **with** `~` → others kept |
|---|---|
| `displayNav1`, `displayNav2`, `displayFooter`, `displayLeftColumn`, `displayAfterProductAddCartBtn`, `displayProductListFunctionalButtons`, `displayRightColumnProduct`, `displayCustomerLoginFormAfter`, `displayRegistrationBeforeForm`, `displayCheckoutLoginFormAfter`, `displayCMSDisputeInformation`, `displayFooterBefore` (empty list), `displayTopColumn` (4.5.8), `displayReassurance` (4.5.8), `display*Elementor` | `displayHome`, `displayProductAdditionalInfo`, `displayCustomerAccount`, `displayBeforeBodyClosingTag`, `displayBackOfficeHeader` |

So a module installed **before** the shop switched to Warehouse loses its place in
`displayFooter`, `displayNav2`, `displayLeftColumn`, … without any error. Diagnose with
`$module->isRegisteredInHook('displayFooter')` (`[core]`, all three) or Design > Positions;
fix by re-hooking (a "Restore hooks" button on the module's configuration page that re-runs the
`registerHook` list is cheap insurance).

## 6. Placing module content through the page builder and the theme editor

`iqitelementor` `[community 4.8.0]` offers three routes:

1. **"Module" widget** ("PrestaShop → Module"; flagged "only for advanced users … not supported").
   The merchant picks a module and one of six hook names: `displayHome`, `displayLeftColumn`,
   `displayRightColumn`, `displayTopColumn`, `displayTop`, `displayFooter`. The widget then calls
   the module **directly**: `hook<Name>($args)` if that method is callable, otherwise
   `renderWidget($hookName, $args)` when the module implements `WidgetInterface`. Registration in
   Design > Positions is not required. `$args` contains only `cookie`, `cart` and `altern` — no
   `product`, no `smarty`.
   - To be placeable: implement `PrestaShop\PrestaShop\Core\Module\WidgetInterface`
     (`renderWidget` + `getWidgetVariables`) — it then works for all six names — or provide
     `hookDisplayHome`.
   - The widget's module list is every installed module minus a hard-coded exclusion list (native
     selectors, cart, search, faceted search, most `iqit*` modules, stats modules …). A custom
     module is listed unless its technical name collides with that list.
   - Output lands inside `.elementor-widget-container`; the column can be any width → the markup
     must be fluid (no fixed widths, no assumption of `.container`).
   - The editor preview and cached builder output run the same code: do not `exit`, do not rely
     on `Tools::getValue('id_product')`, tolerate being rendered twice on one page (unique ids).
2. **"Custom Tpl file" widget**: renders a Smarty file from
   `modules/iqitelementor/views/templates/widgets/customtpls/*.tpl`; the widget description says
   "you can create own files in this directory". A merchant can drop
   `{hook h='displayMyModuleSlot'}` or `{widget name='mymodule'}` there. That folder belongs to
   the module package — keep a copy, a module update may replace it.
3. **"Content on hooks"** (since 4.3.5 `[docs]`): builder layouts attached to a hook. Selectable
   names: `displayBanner`, `displayHeaderLeft`, `displayProductAfterTabs`,
   `displayShoppingCartFooter`, `displayHeaderCategory`, `displayAboveMobileMenu`,
   `displayBelowMobileMenu`, `displayFooterProduct`, `displayAboveProductsTabs`,
   `displayMyAccountDashboard`, `displayCheckoutFooter`, `displayShoppingCart`, `displayFooter`,
   `displayFooterBefore`, `displayFooterAfter`, `displayLeftColumn`, `displayRightColumn`,
   `displayWrapperTopInContainer`, `displayWrapperTop`, `displayWrapperBottom`,
   `displayWrapperBottomInContainer`, `displayCartAjaxInfoModal`, `displayCartAjaxInfoBlock`,
   `displayTop`, `displayHeaderTop`, `displayNotFound`, `displayReassurance`,
   `displayRightColumnProduct`, `displayAfterProductThumbs2`, `displayProductAdditionalInfo`,
   `displayBelowHeader`, `displayBelowProductsCategory`, `displayCustomerLoginFormAfter`.
   `iqithtmlandbanners` offers a similar list plus `displayNav1`, `displayNav2`,
   `displayNavCenter`, `displayNavFullWidth`, `displayHeaderButtons`, `displayHeaderButtonsMobile`.
   Meaning for a module: on these hooks its output is stacked with merchant-built blocks; order is
   Design > Positions.

No shortcode mechanism was found in the 4.8.0 widget list (accordion, alert, banner, button,
html, icon-box, image-carousel, image-gallery, instagram, lottie, prestashop widgets …)
`[community 4.8.0]`; the plain **HTML widget** accepts markup/JS, so a module can also expose a
JS-mounted embed (`<div data-mymodule-embed>`).

Theme-editor "custom hook areas": the editor itself has HTML fields rendered by the theme
(`$iqitTheme.h_txt` → `.header-custom-html` in the header, footer text/image fields,
`codes_head`, `codes_body`) — they take raw HTML, not module calls `[community 4.8.0]`.

## 7. Product listing — miniature anatomy

Grid miniature, `[demo]` + `[community 4.8.0]` (three selectable layouts:
`product-miniature-layout-1|2|3`, plus list view and two "small" variants):

```html
<div class="js-product-miniature-wrapper js-product-miniature-wrapper-{id} col-6 col-md-4 col-lg-3 col-xl-15">
  <article class="product-miniature product-miniature-default product-miniature-grid
                  product-miniature-layout-1 js-product-miniature"
           data-id-product="…" data-id-product-attribute="…">
    <div class="thumbnail-container">
      <a class="thumbnail product-thumbnail"><picture><img class="img-fluid js-lazy-product-image
           lazy-product-image product-thumbnail-first" data-src="…" src="data:image/svg+xml,…"></picture></a>
      <ul class="product-flags js-product-flags"><li class="product-flag discount">-5%</li>…</ul>
      <div class="product-functional-buttons product-functional-buttons-bottom">
        <div class="product-functional-buttons-links">
          <!-- displayProductListFunctionalButtons -->
          <a class="js-quick-view-iqit" data-link-action="quickview"><i class="fa fa-eye"></i></a>
        </div>
      </div>
      <div class="product-availability d-block">…</div>
    </div>
    <div class="product-description">
      <div class="product-category-name text-muted">…</div>
      <!-- displayProductCampagains (4.7+) -->
      <h2 class="h3 product-title"><a>…</a></h2>
      <div class="product-brand text-muted">…</div> <div class="product-reference text-muted">…</div>
      <!-- displayProductListReviews -->
      <div class="product-price-and-shipping">
        <!-- displayProductPriceBlock before_price -->
        <a><span class="product-price" content="28.98">$28.98</span></a>   <!-- custom_price replaces the text -->
        <!-- old_price --> <span class="regular-price text-muted">$30.50</span>
        <!-- unit_price, weight, displayCountDown -->
      </div>
      <div class="products-variants">…</div>
      <div class="product-description-short text-muted">…</div>
      <div class="product-add-cart js-product-add-cart-{id}-{ipa}">
        <form action="…/cart" method="post"> <input name="id_product"> <input name="token">
          <input name="id_product_attribute"> <input type="number" name="qty" class="form-control input-qty">
          <button class="btn btn-product-list add-to-cart" data-button-action="add-to-cart" type="submit">…</button>
        </form>
      </div>
      <!-- displayProductListBelowButton -->
    </div>
  </article>
</div>
```

Selector differences that break module JS/CSS written for Classic:

| What | Classic (identical on 1.7.8 / 8.1 / 9.1) `[core]` | Warehouse | Hummingbird 9.1 `[core]` |
|---|---|---|---|
| Outer wrapper | `div.js-product.product` | `div.js-product-miniature-wrapper` (+ grid columns, or `.product-carousel` in sliders) | different (BEM `product-miniature__*`) |
| Article | `article.product-miniature.js-product-miniature` | same two classes + layout modifiers | — |
| Current price | `span.price` | **`span.product-price`** (wrapped in `<a>`) | — |
| Old price | `span.regular-price` | `span.regular-price` | — |
| Discount badge in price block | `.discount-percentage` / `.discount-amount` | not in the price block (flag `li.product-flag.discount` instead) | — |
| Flags | `ul.product-flags.js-product-flags` | same | — |
| Quick view trigger | `a.quick-view.js-quick-view` (core's default selector `prestashop.selectors.listing.quickview` is `.quick-view, .js-quick-view` in 9.1.4's `core.js`) | `a.js-quick-view-iqit[data-link-action="quickview"]`, click bound by the theme, which then emits the standard `clickQuickView` | — |
| Quick view modal | `#quickview-modal-{id}-{ipa}.modal.quickview` | **`#quickview-modal.modal.quickview`** (one id, content swapped; prev/next arrows) | — |
| Hover overlay | `.highlighted-informations` | none (`.product-functional-buttons`) | — |
| Add to cart in list | none | form per miniature (`.product-add-cart`), optional quantity input (`iqitTheme.pl_grid_qty`) | button |
| Title | `h3.product-title` / `h2.product-title` | `h2.h3.product-title` (4.8.0); `a.h3.product-title` on `[demo]` | — |

Rules:
- Target only the **stable intersection**: `.js-product-miniature`, its `data-id-product` /
  `data-id-product-attribute`, `.product-thumbnail`, `.product-flags`,
  `.product-price-and-shipping`, `.regular-price`. Never `.price` alone, never `.js-product`,
  never `.highlighted-informations`.
- Output for `displayProductListReviews` must be **inline-safe and centred-safe**: in layouts 1
  and 3 it sits between reference and price in a centred column.
- A list page is not always a full page load: faceted search, the theme's **infinite scroll**
  (`iqitTheme.pl_infinity`) and grid/list switching replace or append miniatures by XHR (§9).
- Miniatures appear in six templates (grid ×3 layouts, list, small, small-grid) and are reused by
  the page-builder product widgets, the mega menu and the cross-selling modal; hooks are not
  identical in each (§5.2).

## 8. Product page

Skeleton `[community 4.8.0]` `[demo]` (column widths are theme options):

```
#main
 └ #main-product-wrapper.product-container.js-product-container
    ├ .row.product-info-row
    │  ├ .col-product-image
    │  │   ├ .images-container.js-images-container   (#product-images-large, #product-images-thumbs — Swiper)
    │  │   ├ .after-cover-tumbnails   ← displayAfterProductThumbs
    │  │   └ .after-cover-tumbnails2  ← displayAfterProductThumbs2
    │  ├ .col-product-info > #col-product-info
    │  │   ├ .product_header_container  (h1.page-title, brand logo, displayProductRating, [prices if "below-title"])
    │  │   └ .product-information
    │  │       ├ displayProductCampagains ×2, #product-description-short-{id}
    │  │       └ .product-actions.js-product-actions
    │  │           ├ form#add-to-cart-or-refresh
    │  │           │   ├ displayProductVariants, .product-variants.js-product-variants
    │  │           │   ├ [.product_p_price_container > .product-prices.js-product-prices  if "above-button"]
    │  │           │   ├ .product-add-to-cart.js-product-add-to-cart
    │  │           │   │    ├ .row.product-quantity: #quantity_wanted | button.add-to-cart | displayAfterProductAddCartBtn
    │  │           │   │    └ displayProductActions
    │  │           │   └ .product-discounts.js-product-discounts
    │  │           ├ .product-additional-info.js-product-additional-info  ← displayProductAdditionalInfo
    │  │           ├ displayReassurance
    │  │           └ [tabs when placement = "rightcolumn"]
    │  └ .col-md-N.sidebar.product-sidebar  (only if a sidebar width is set)
    │        accessories carousel, displayRightColumnProduct
    ├ displayAboveProductsTabs
    └ tabs (placement "footer", default) → then accessories, displayFooterProduct, images modal
```

Core-driven refresh still works: the `js-*` hooks core.js needs are present
(`.js-product-container`, `.js-product-actions`, `.js-product-prices`,
`.js-product-add-to-cart`, `.js-product-variants`, `.js-product-discounts`,
`.js-product-additional-info`, `.js-images-container`, `.js-product-images-modal`,
`#add-to-cart-or-refresh`, `#quantity_wanted`, `#product_customization_id`) `[demo]`. As on
Classic, **`displayProductAdditionalInfo` is re-rendered on every combination change**; content
from `displayAfterProductAddCartBtn` / `displayProductActions` is replaced with the
`.js-product-add-to-cart` block too. Re-bind on `prestashop.on('updatedProduct', …)`.

Price block: `.product-prices.js-product-prices` → `.current-price > span.product-price.current-price-value[content]`,
`.product-discount > .regular-price`, `span.badge.badge-discount.discount.discount-percentage|discount-amount`,
`.tax-shipping-delivery-label` (hosts `displayProductPriceBlock` `price` and `after_price`),
then `displayCountDown`. `displayProductPriceBlock` types on the product page are the same as
Classic: `custom_price` (`hook_origin='product_sheet'`), `old_price`, `weight`, `price`,
`after_price`.

### 8.1 `displayProductExtraContent` — four possible renderings

`$product.extraContent` is looped in each tab template `[community 4.8.0]`; which template is
used is `iqitTheme.pp_tabs` × `pp_tabs_placement` (`footer` | `rightcolumn` | `leftcolumn`):

| `pp_tabs` | Markup for an extra-content item | Your `title` / `attr` |
|---|---|---|
| `tabh` (default) | `<a class="nav-link {attr.class}" data-bs-toggle="tab" href="#extra-{n}">` + `<div class="tab-pane" id="extra-{n}">` (`data-toggle` on 4.5.x) | `title` printed with `nofilter` (HTML allowed); every `attr` key copied onto the `<a>` |
| `tabha` | same as `tabh`, converted to an accordion (`#product-infos-accordion-mobile`) under 576 px by theme JS | same |
| `section` | `<section class="product-extracontent-section block-section {attr.class}"><h4 class="section-title"><span>title</span></h4>…` — everything visible, no tabs | `attr.id` etc. applied to the `<section>` |
| `accordion` | `.iqit-accordion#productdaas-accordion` → `.card` + `#productdaas-accordion-extra-{n}.collapse` | — |

Consequences: do not deep-link with `#extra-0` or `a[href="#extra-0"]` — set
`->setAttr(['id' => 'mymodule-tab', 'class' => 'mymodule-tab'])` on the
`ProductExtraContent` and select by that; content hidden in a tab/collapse has zero width at
load (charts, sliders, maps must initialise on `shown.bs.tab` / `shown.bs.collapse`, or with an
`IntersectionObserver` that covers all four variants). Tabs can also be inside the right or left
column — keep extra content fluid down to ~300 px.

### 8.2 Gallery, zoom, sticky parts

- Gallery = two Swiper instances: `#product-images-large` (cover, fade effect) and
  `#product-images-thumbs`; rebuilt on every `updatedProduct` (the theme destroys and re-creates
  them). Options: `pp_image_layout` = `carousel` | `column` (all images stacked; becomes a
  Swiper under 768 px), `pp_thumbs` = `bottom` | `left` | `leftd`, `pp_zoom` = `inner`
  (EasyZoom on `.easyzoom-product`) | `modalzoom` (`#product-modal.js-product-images-modal`) |
  off `[community 4.8.0]`.
- To add media to the gallery use `displayAsFirstProductImage` / `displayAsLastProductImage`
  and output a `.swiper-slide` for **both** `imageCarusel='large'` and `'thumb'` (slide counts
  must match or thumbs go out of sync). Do not append slides with JS after load: the next
  `updatedProduct` wipes them.
- **No sticky add-to-cart bar exists in the theme** (4.5.8 and 4.8.0 templates/JS searched)
  `[community]`. Sticky things that do exist: desktop header (`iqitTheme.h_sticky` = `menu` |
  `header`; with `menu` the cart button is moved into `#sticky-cart-wrapper`), mobile header
  (`rm_sticky` = `up` | `down`), and — with `pp_image_layout = column` — the info column
  `#col-product-info`, whose `top` the theme sets inline when the header sticks. A module that
  adds its own sticky buy bar must clear a 5000-level header (§11.5) and must not assume the
  native button is off-screen on desktop.

## 9. Carousels, lazy images, quick view — what to do when you inject content

Libraries: **Swiper** from 4.4.2 ("change from slick carousel plugin to swiper" `[docs]`) —
6.5.0 on 4.5.8, `^11.2` on 4.8.0 `[community]`; older themes used slick. **vanilla-lazyload**
`^17.3` for listing images. Slick is not available on current branches — a module that calls
`$(…).slick()` must ship its own copy (prefer shipping nothing and using `window.Swiper`
behind a feature test).

| Situation | What the theme does | What the module must do |
|---|---|---|
| Server-rendered product carousel | On DOM ready the theme runs `new Swiper(el, opts)` for every `.swiper-default-carousel`; per-instance overrides from a JSON `data-swiper_options` attribute `[community 4.8.0]` | Emit the theme's structure and let it initialise: `<div class="products products-grid swiper swiper-container swiper-default-carousel"><div class="swiper-wrapper"><div class="swiper-slide">{include miniature … carousel=true}</div>…</div><div class="swiper-pagination swiper-pagination-product"></div><div class="swiper-button-prev"></div><div class="swiper-button-next"></div></div>` (4.5.x: without the `swiper` class). Portable modules should instead ship their own carousel and markup — this structure means nothing on Classic |
| Carousel injected by AJAX | nothing — the DOM-ready pass is over | `if (window.Swiper) new Swiper(el, {…})` yourself, after insertion; destroy the old instance first (`el.swiper && el.swiper.destroy(true, true)`) |
| Adding slides to a theme carousel | — | Use the instance on the element: `el.swiper.appendSlide(html); el.swiper.update();` — not raw DOM appends |
| Miniatures injected by AJAX (theme template reused) | images carry `data-src` + a transparent SVG `src` and class `js-lazy-product-image` (only when `iqitTheme.pl_lazyload`; inside carousels the template uses native `loading="lazy"` + `swiper-lazy` instead) | Call `prestashop.iqitLazyLoad.update()` after insertion, guarded: `if (window.prestashop && prestashop.iqitLazyLoad) …`. Otherwise images stay blank |
| Faceted search / sort / pagination | core.js emits `updateProductList`; the theme replaces `#search_filters`, `#js-active-search-filters`, `#js-product-list-top`, `#js-product-list`, `#js-product-list-bottom`, `#js-product-list-header`, then emits **`afterUpdateProductListFacets`** and **`afterUpdateProductList`** | Re-decorate miniatures on `afterUpdateProductList` (Warehouse) **and** on `updateProductList` deferred by `setTimeout(fn, 0)` (Classic has no "after" event `[core]`) |
| Infinite scroll (`pl_infinity`) | theme fetches the next page URL + `from-xhr`, **appends** `.products` children, replaces pagination, `history.pushState`, emits `afterUpdateProductList`; `updateProductList` is **not** emitted | Same listener; make decoration idempotent (mark processed nodes) because old miniatures are still there |
| Quick view | theme posts `action=quickview` to the product controller, injects `#quickview-modal`, builds a Swiper + TouchSpin inside, emits **`quickViewShown`** `{modal}` after `shown.bs.modal` | Bind inside the modal on `quickViewShown` (Warehouse) and on `clickQuickView`-then-poll or `shown.bs.modal` delegated on `document` (Classic) |
| Add to cart from a miniature | form submit handled by core.js (`data-button-action="add-to-cart"`); after the cart refresh the theme emits `updateProductListAddToCart` and swaps `.js-product-add-cart-{id}-{ipa}` | Do not cache references to nodes inside `.product-add-cart` |

Events seen in the theme's own source that do **not** exist on Classic `[core]` (zero matches in
Classic's `theme.js` and in `core.js` of all three versions): `afterUpdateProductList`,
`afterUpdateProductListFacets`, `quickViewShown`, `updatedAjaxCart`,
`updateProductListAddToCart`, plus `clickIqitWishlistAdd/Remove`, `clickIqitCompareAdd/Remove/RemoveAll`.
Events shared with Classic: `updateCart`, `updatedCart`, `updateProduct`, `updatedProduct`,
`updateFacets`, `updateProductList`, `clickQuickView`, `handleError`,
`showErrorNextToAddtoCartButton`, `updatedDeliveryForm`, `responsive update`,
`themeSelectorsInit`.

Portable listener (plain JS, no theme API calls):

```js
(function () {
  function decorate(root) {
    (root || document).querySelectorAll('.js-product-miniature:not([data-mymod])').forEach(function (el) {
      el.setAttribute('data-mymod', '1');
      /* … */
    });
    if (window.prestashop && prestashop.iqitLazyLoad) { prestashop.iqitLazyLoad.update(); } // only if you injected lazy <img>
  }
  document.addEventListener('DOMContentLoaded', function () {
    decorate();
    if (!window.prestashop || !prestashop.on) { return; }
    prestashop.on('updateProductList', function () { setTimeout(decorate, 0); }); // Classic / Hummingbird
    prestashop.on('afterUpdateProductList', function () { decorate(); });        // Warehouse (facets + infinite scroll)
    prestashop.on('quickViewShown', function (e) { decorate(e && e.modal && e.modal[0]); });
  });
})();
```

## 10. Cart and checkout

### 10.1 AJAX cart: three "cart styles" × three confirmations

`ps_shoppingcart` stays enabled, but the theme **replaces its JavaScript**
(`themes/warehouse/modules/ps_shoppingcart/ps_shoppingcart.js`, resolved by the asset lookup of
§3) and all of its templates `[community 4.8.0]`.

| Option (`iqitTheme.…`) | Values | Effect |
|---|---|---|
| `cart_style` | `floating` (default; drop-down under the header button) / `side` (off-canvas panel, `position:fixed`, full height, right edge) | wrapper `#ps-shoppingcart.ps-shoppingcart.dropdown` or `.side-cart`; content in `#blockcart-content`, toggled by `#cart-toogle` (sic) / `#mobile-cart-toogle` |
| `cart_confirmation` | `modal` (default) / `notification` / `open` | `modal`: `#blockcart-modal-wrap > #blockcart-modal.modal` (id `#blockcart-modal` kept from Classic) with cross-selling Swiper. `notification`: toast `#blockcart-notification.ns-box` for 3.5 s, **no modal hooks**. `open`: opens the drop-down / side cart, no modal, no toast |

Differences from native behaviour `[core]` (`modules/ps_shoppingcart/ps_shoppingcart.js`, same
on all three: `$('.blockcart').replaceWith($(resp.preview).find('.blockcart'))`):

- Warehouse does **not** replace `.blockcart`. On `updateCart` it posts to the same refresh URL
  (`#blockcart[data-refresh-url]`) and swaps only the **innerHTML of `#cart-toogle` and
  `#blockcart-content`**, updates `#mobile-cart-products-count`, then emits
  **`updatedAjaxCart`**, then `updateProductListAddToCart`, then calls
  `prestashop.blockcart.showModal(resp.modal)` (the extension point documented in the native
  script — the theme supplies its own implementation).
- Hence: anything a module injected into `#blockcart-content` is wiped on each update — re-inject
  on `updatedAjaxCart`, or better render it server-side through `displayCartAjaxInfoBlock`
  (side/drop-down cart) and `displayCartAjaxInfoModal` / `displayCartModalContent` /
  `displayCartModalFooter` (modal).
- A module that overrides `prestashop.blockcart.showModal` itself fights the theme: load order
  decides who wins, and the theme's version also drives the "notification" and "open" modes.
  Do not override it; listen to `updateCart` / `updatedAjaxCart`.
- Do not detect "product added" by waiting for `#blockcart-modal`: with `notification` or `open`
  it never appears. Use the `updateCart` event payload (`event.reason.linkAction === 'add-to-cart'`,
  `event.resp`) — emitted by core.js on every theme.
- Errors: the theme shows `event.resp.errors` in `#cart-error-toast.toast` (fixed, top-right,
  z-index 999999) in addition to emitting `showErrorNextToAddtoCartButton`.
- Mobile: the same cart content is moved between `#_desktop_blockcart-content` and
  `#_mobile_blockcart-content` by the generic `_desktop_*` ↔ `_mobile_*` swap (breakpoint
  991 px, Classic's is 768 `[core]`).

Cart **page** keeps the core contract `[demo]`: `.cart-grid`, `.cart-overview.js-cart[data-refresh-url]`,
`ul.cart-items`, `.cart-detailed-totals.js-cart-detailed-totals`,
`.cart-detailed-subtotals.js-cart-detailed-subtotals`, `.cart-summary-totals.js-cart-summary-totals`,
`.cart-voucher.js-cart-voucher`, `.cart-detailed-actions.js-cart-detailed-actions`,
`.js-cart-line-product-quantity`; hooks `displayShoppingCart`, `displayShoppingCartFooter`,
`displayReassurance`, `displayCrossSellingShoppingCart`, `displayExpressCheckout`,
`displayCartExtraProductActions`, `displayCheckoutSubtotalDetails` `[community 4.8.0]`.
Quantity inputs are Bootstrap TouchSpin, re-created by the theme on `updatedCart` /
`updatedAjaxCart`.

### 10.2 Checkout

- The standard multi-step checkout **markup and ids are kept**. Diffing
  `checkout/_partials/steps/*.tpl` of Warehouse 4.8.0 against Classic 9.1.4 gives the same
  ids/classes: `section#{identifier}.checkout-step` (+ `-current`, `-reachable`, `-complete`,
  `js-current-step`), `.step-title.js-step-title`, `#delivery-addresses`,
  `#invoice-addresses`, `.js-address-form`, `#js-delivery`, `.delivery-options`,
  `.delivery-option.js-delivery-option`, `.carrier-extra-content.js-carrier-extra-content`,
  `#hook-display-before-carrier`, `#hook-display-after-carrier`, `#extra_carrier`,
  `.payment-options`, `.payment-option`, `.js-additional-information`,
  `.js-payment-option-form`, `#conditions-to-approve`, `#payment-confirmation`,
  `.js-payment-confirmation`, `.js-alert-payment-conditions` `[community 4.8.0]` vs `[core]`.
- **Step 1 is the exception**: Classic renders guest/login as two tab panes
  `#checkout-guest-form` / `#checkout-login-form` `[core]`; Warehouse 4.8.0 prints the guest/
  register form directly and puts the login form in a collapse `#personal-information-step-login`
  opened by a "Log in instead!" link, followed by the theme hook `displayCheckoutLoginFormAfter`
  `[community 4.8.0]`. Module JS that targets the Classic tab ids finds nothing.
- Carrier extra content: `{$carrier.extraContent nofilter}` inside
  `.row.carrier-extra-content.js-carrier-extra-content` right after its carrier row;
  `$hookDisplayBeforeCarrier` / `$hookDisplayAfterCarrier` above/below the list — as Classic.
  Payment: `{$option.additionalInformation nofilter}` and `{$option.form nofilter}` under each
  option; `displayPaymentTop`, `displayPaymentByBinaries`, `displayCheckoutBeforeConfirmation`
  (4.8.0). See [[payment-modules]], [[carrier-modules]].
- **Page chrome differs from Classic.** Classic's `checkout.tpl` swaps in a minimal header
  (`checkout/_partials/header.tpl`) `[core]`; Warehouse's `checkout.tpl` extends `page.tpl`, so
  by default (`checkout_header = default`) the **full store header, mega menu, side cart and
  footer are present on the checkout page**. With the "simple" option a `#checkout-header` /
  `#checkout-footer` (+ hook `displayCheckoutFooter`) is rendered `[community 4.8.0]`. Layout:
  `#main > .row > .col-md-8` (steps) + `.col-md-4.cart-grid-right` (summary, then
  `displayReassurance`). A terms modal `#modal.js-checkout-modal` exists as in Classic.
- Body id is still `#checkout`, class `page-order` `[demo]`.
- **Third-party one-page-checkout modules** replace the whole `checkout/*.tpl` tree with their
  own; theme compatibility is then the OPC vendor's business. Evidence is thin: one OPC vendor's
  public changelog lists Warehouse-specific fixes (quantity buttons, popup display) `[community]`;
  the theme vendor publishes no compatibility list. A payment/carrier module should rely only on
  the hook output and the `js-*` contract above, never on Warehouse's step wrappers.
- **PrestaShop 9.2+ only (outside the 1.7.8/8.1/9.1 targets):** theme 4.8.3 "Added support for
  One Page Checkout" `[docs]`; the demo runs the native `ps_onepagecheckout` layout
  (`form#opc-form.one-page-checkout`, `#opc-delivery-methods`, `#opc-payment-methods`,
  `#opc-pay-button`, events `opcCartSummaryUpdated`, `opcCarriersUpdated`) `[demo]` — none of the
  step ids listed above exist in that mode.
- Vendor FAQ `[docs]`: a checkout that "logs the customer out"/breaks was a corrupted translation
  placeholder (`[/ 1]` instead of `[/1]`); a third-party pickup-point modal was invisible because
  that module's CSS re-styled Bootstrap's `.modal.in` (§14).

## 11. Header, footer, mobile, floating layers

### 11.1 Desktop header (8 variants, `iqitTheme.h_layout` 1–8)

```
header#header.desktop-header-style-w-{n}
 ├ .header-banner                    ← displayBanner
 ├ nav.header-nav > .row             ← displayNav1 | displayNavCenter | displayNav2   (top bar)
 ├ #desktop-header.desktop-header-style-{n}
 │    ├ displayHeaderTop
 │    └ .header-top > #desktop-header-container > .row
 │         logo + displayHeaderLeft | [menu] displayHeaderCenter | search · sign-in · displayHeaderButtons · cart · displayHeaderRight
 │         .col-12 > .row            ← displayTop
 │    displayMainMenu / displayNavFullWidth (variants 1–5, 8)
 ├ #mobile-header.mobile-header-style-{1..3}   (§11.3)
 └ displayBelowHeader
```
`[community 4.8.0]`. Variants 6 and 7 are **vertical sidebar headers**: `#header` is
`position:fixed; left:0; width:280px; min-height:100vh; z-index:5002` `[demo]` — full-width
overlays and left-anchored floating widgets must account for a 280 px offset on desktop. The
`<body>` carries `body-desktop-header-style-w-{n}`.

Search, sign-in and cart are printed with `{widget_block name="…"}` directly in the variant
file. They are not in `displayTop`/`displayNav2`; if `ps_shoppingcart` is *also* hooked there
the cart shows twice (vendor FAQ: unhook it from `displayTop`/`displayNav2`, do not disable it)
`[docs]`.

### 11.2 Sticky header

`h_sticky` = `menu` (default) | `header` | off; implemented with Waypoints Sticky: the element
(`#iqitmegamenu-wrapper` or `#desktop-header`) gets `.stuck.stuck-header-element` and is wrapped
in `.sticky-desktop-wrapper`; fixed at `top:0`, **z-index 5000** `[community 4.8.0]` `[demo]`.
In-page anchors and "scroll to" code must subtract the stuck element's height
(`document.querySelector('.stuck-header-element, #mobile-header-sticky.stuck')` → `offsetHeight`).

### 11.3 Mobile header and off-canvas menu

- Under the breakpoint (JS: `prestashop.responsive.mobile` = width ≤ 991; option `rm_breakpoint`
  forces the mobile header at every width) the desktop header is hidden and
  `#mobile-header > #mobile-header-sticky` is shown: logo, search drop-down, account, **`displayHeaderButtonsMobile`**,
  cart, hamburger `[community 4.8.0]`.
- The mobile header templates call **none** of `displayNav1`, `displayNav2`, `displayTop`,
  `displayNavFullWidth`, `displayHeaderLeft/Center/Right`, `displayHeaderButtons`. Content hooked
  only there is invisible on phones. Mobile equivalents: `displayHeaderButtonsMobile` (bar),
  `displayAboveMobileMenu` / `displayBelowMobileMenu` (menu panel), `displayBelowHeader` (both).
- Menu: `#iqitmegamenu-mobile.mobile-menu.js-mobile-menu`, moved into
  `#_mobile_iqitmegamenu-mobile.dropdown-menu`; panel type `iqitTheme.mm_type` (`push` default;
  overlay element `#mobile_menu_click_overlay`). Language, currency and sign-in are rendered
  inside the menu by `widget_block`.
- A generic helper exists as on Classic: children of any `#_desktop_<x>` are swapped with
  `#_mobile_<x>` when crossing the breakpoint, and `prestashop.emit('responsive update', {mobile})`
  fires `[community 4.8.0]`. A module can reuse the convention, but only inside areas that exist
  in both headers.
- There is **no mobile bottom navigation bar** in the theme templates `[community 4.5.8/4.8.0]`;
  many Warehouse shops add one with a third-party module or custom HTML — check the live shop.
- Viewport meta is `user-scalable=no, maximum-scale=1` unless the "pinch zoom" option is on
  `[community 4.8.0]`.

### 11.4 Footer and block markup

5 footer variants (`f_layout`), each: `#footer-container-first` (optional) →
`#footer-container-main.footer-container.footer-style-{n} > .container` with three `.row`s
(`displayFooterBefore`, `displayFooter` + built-in social/newsletter column, `displayFooterAfter`)
→ `#footer-copyrights`. Option `f_fixed` = "footer reveal" (footer fixed behind the page)
`[community 4.8.0]` `[demo]`.

Vendor-documented block structure for third-party modules `[docs]`:

```html
<!-- footer (displayFooter) -->
<div class="col col-md block block-toggle js-block-toggle">
  <h5 class="block-title"><span>Title</span></h5>
  <div class="block-content">…</div>
</div>
<!-- sidebar (displayLeftColumn / displayRightColumn): same without the col classes -->
<div class="block block-toggle js-block-toggle"> … </div>
```
"if your block is a link list add `block-links` class". `.js-block-toggle` makes the block
collapsible on mobile (theme JS `MobileAccordion`). Section-style blocks in the page body use
`<section class="block block-section"><h4 class="section-title"><span>…</span></h4><div class="block-content">…`.
These classes do nothing on Classic (which uses `.block_newsletter`, `.links`, `.h3` titles) —
emit both sets or branch per theme (§13).

### 11.5 Floating layers — z-index map

From the demo stylesheet `[demo]` (theme 4.8.x; values can be changed by merchant CSS):

| Element | Position | z-index |
|---|---|---|
| `#iqitcompare-floating` | fixed, bottom 0, right 100px | 98 |
| `#header` | — | 100 |
| `#back-to-top` (2.5rem square; visible after 300px scroll via `.-back-to-top-visible`) | fixed, **bottom 1rem, right 1rem** | 120 |
| `.ps-shoppingcart.dropdown #blockcart-content` | absolute | 1000 |
| sticky header / sticky mobile header | fixed top | 5000 |
| sidebar header (variants 6/7) | fixed left, 280px | 5002 |
| `.ps-shoppingcart.side-cart #blockcart-content`, `#sticky-cart-wrapper` | fixed right, 100vh | 5005 |
| `#iqitcookielaw` | fixed, **bottom 1rem, left 1rem** | 5101 |
| `#iqitpopup` overlay / box | fixed, centred | 5103 / 5104 |
| `.modal-backdrop` / `.modal` | fixed | 999992 / 999996 |
| `.ns-box` (cart/wishlist/compare notifications), `#cart-error-toast`, `.autocomplete-suggestions` | fixed top 2rem right 2rem | 999999 |

For a chat-style floating button:
- Bottom-right collides with `#back-to-top` (and, when comparison is on, `#iqitcompare-floating`
  100 px from the right). Bottom-left collides with the cookie notice until it is accepted.
  Make the corner and offsets **configurable**, default to bottom-right with
  `bottom: calc(1rem + 2.5rem + .75rem)` when `#back-to-top` exists, and add
  `env(safe-area-inset-bottom)`.
- Pick a z-index **between 121 and 4999**: above content and the back-to-top button, below sticky
  headers, side cart, cookie bar, popups and modals. Values like `2147483647` put the widget on
  top of the side cart and of Bootstrap modals.
- Hide or lower the widget while `body.modal-open` is set or the cart panel is open (Bootstrap
  drop-down state: `#_desktop_blockcart-content.show` / `#_mobile_blockcart-content.show`), and
  on `#checkout` if the merchant wants a clean funnel.
- The theme's preloader option fades `#main-page-content` in from `opacity:0`; fixed children of
  `<body>` are not affected, children of `#main-page-content` are.

## 12. CSS and JS integration

### 12.1 Load order `[core]` + `[community 4.8.0]`

| Asset | Registered by | Priority |
|---|---|---|
| `themes/core.js` | core | 0 |
| `assets/css/theme.css`, `assets/js/theme.js` | core (`theme-main`) | 50 |
| module assets with default options | `registerStylesheet/Javascript` | 50 (`AbstractAssetManager::DEFAULT_PRIORITY`), after `theme-main` in registration order |
| `iqit*` module `front.css` / `front.js` | each `iqit*` module | 150 |
| `modules/iqitthemeeditor/views/css/custom_s_{id_shop}.css` — **the generated design + merchant custom CSS** | `iqitthemeeditor::hookDisplayHeader` (`modules-iqitthemeeditor-style-custom`) | 150 |
| `modules/iqitthemeeditor/views/js/custom_s_{id_shop}.js` — merchant custom JS | same hook | 150, bottom |
| `assets/css/custom.css`, `assets/js/custom.js` | core (`theme-custom`) | 1000 |

So the theme-editor stylesheet loads **after** a module stylesheet registered at the default
priority and wins every equal-specificity tie (buttons, titles, form controls, modals are all
re-declared there). To beat it, raise specificity under a module root class
(`.mymodule .btn-primary { … }`) rather than raising priority or adding `!important`; to *follow*
it, do not declare colours at all.

### 12.2 Bootstrap generations

| | Classic `[core]` | Warehouse 4.5.x `[community 4.5.8]` | Warehouse 4.7+/4.8 `[community 4.8.0]` `[demo]` | Hummingbird `[core]` |
|---|---|---|---|---|
| Bootstrap | 4.0.0-alpha.5 (banner in Classic `theme.js`) | 4.2.1 | 5.3.3 | 5.x |
| Shown modal / collapse class | `.in` | `.show` | `.show` | `.show` |
| Data API | `data-toggle`, `data-dismiss`, `data-target` | same | `data-bs-*`; BS4 attributes are **converted once at DOM ready** (`bootstrap-compatibility-layer` → `updateAllDataAttributes()`) | `data-bs-*` |
| jQuery plugins `$.fn.modal/dropdown/tooltip/collapse` | yes | yes | yes — the theme's own code calls `.modal('show')`, `.dropdown('toggle')`, `.toast('show')` | deprecated |
| Global `bootstrap` | no | no | `window.bootstrap` | yes |

- **AJAX-injected markup with `data-toggle="modal|tab|collapse|dropdown"` is dead on 4.7+**:
  the attribute rewrite ran before the markup existed. Either emit both attribute sets
  (`data-toggle="collapse" data-bs-toggle="collapse" data-target="#x" data-bs-target="#x"`) or
  open components from JS.
- CSS class compatibility on the Bootstrap 5 branch is **partial** `[demo]`. Present in the demo
  CSS: `.ml-1/.mr-1`, `.text-left/.text-right`, `.float-left/.float-right`, `.pull-right`,
  `.no-gutters`, `.btn-block`, `.sr-only`, `.custom-checkbox/.custom-radio`,
  `.hidden-sm-down/.hidden-md-up/.hidden-xs-up`, `.col-xs-6/.col-xs-12`, `.card-block`,
  `.input-group-btn`, `.close` — next to the BS5 names (`.ms-1/.me-1`, `.text-end`, `.float-end`,
  `.g-0`, `.d-grid`, `.form-check`, `.form-select`, `.visually-hidden`, `.btn-close`, `.fw-bold`).
  **Not found**: `.ml-auto/.mr-auto`, `.pl-0`, `.custom-select`, `.input-group-append`,
  `.badge-danger`, `.font-weight-bold`, `.text-xs-center`, `.jumbotron`.
- Grid: 5 breakpoints with `xl` at **1140px** and a custom `.col-xl-15` (five per row) `[demo]`.
- Safe subset for module markup on all four stacks: `.container`, `.row`, `.col-*`/`.col-md-*`,
  `.btn`, `.btn-primary`, `.btn-secondary`, `.form-control`, `.alert`, `.alert-*`, `.modal*`,
  `.d-none`, `.d-flex`, `.text-center`, `.text-muted`, `.img-fluid`, `.card`. For anything else
  (spacing, floats, visibility, badges) use the module's own prefixed classes.
- A module must not ship its own Bootstrap CSS/JS: a second copy re-binds the data API and
  breaks the theme's modals and drop-downs.

### 12.3 Icons

- Font Awesome is the theme's icon font: **4.7.0** on 4.5.x (`font-family: FontAwesome`, classes
  `fa fa-xxx`) `[docs]` `[community 4.5.8]`; **6.7.2 Free** on 4.7+ with the v4 names kept
  working (`fa fa-heart-o` resolves; the theme's JS also uses `fa-solid fa-angle-up`) `[docs]`
  `[demo]`. Loaded from `themes/warehouse/assets/css/font-awesome/` with font preloads.
- **Material Icons are not loaded** (no `@font-face` for it in the demo CSS `[demo]`; theme-editor
  option `typo_material` defaults to `0` `[community 4.8.0]`). The vendor added "option to load
  Prestashop classic template material icons from themeeditor" `[docs]` — merchant-controlled.
  Community reports of "missing material icons … warehouse theme" date back to 2018 `[community]`.
- Hummingbird and Classic ship Material Icons, not Font Awesome `[core]`. **No icon font is
  common to the three themes.** Use inline SVG (`fill="currentColor"`, `width="1em"`) in module
  templates; it inherits colour and size everywhere and costs no request.

### 12.4 Can a module inherit the merchant's colours and fonts?

- The theme-editor design is compiled **server-side from SCSS variables** (scssphp:
  option values are prepended as SCSS vars to `views/scss/iqitthemeeditor.scss`, output written
  to `custom_s_{id_shop}.css`) `[community 4.8.0]`. It does **not** publish CSS custom
  properties: the only `:root` variables on the demo are Bootstrap's `--bs-*` (compiled defaults,
  e.g. `--bs-primary:#2fb5d2`, *not* the merchant's accent), Swiper's, and per-component
  `--iqit-freedelivery-*` `[demo]`. `var(--bs-primary)` is therefore the wrong colour on
  Warehouse and undefined on Classic.
- What works: inherit through **classes and the cascade** — `.btn.btn-primary` /
  `.btn-secondary` for actions, `.block-title` / `.section-title` / `.page-title` for headings,
  `.form-control` for inputs, `color: inherit`, `font: inherit`, `currentColor` for borders and
  SVG. Leave `font-family` unset.
- Merchant-entered code `[community 4.8.0]`: custom CSS (`codes_css`, appended to the generated
  file), custom JS (`codes_js`, its own file), raw HTML for `<head>` (`codes_head`) and body
  (`codes_body`), Google Tag Manager id (`codes_gtm`, 4.3.5+ `[docs]`), gtag id. Saving the editor
  regenerates both files and empties `themes/<theme>/assets/cache/*`. Developers additionally
  have `assets/css/custom.css` / `assets/js/custom.js` `[docs]` (overwritten risk, §3).
- Smarty: `{$iqitTheme.<option>}` is assigned globally by `iqitthemeeditor::hookDisplayHeader`
  (all ~526 options) and a 27-key subset is exported to JS as `iqitTheme` (`rm_sticky`,
  `rm_breakpoint`, `op_preloader`, `cart_style`, `cart_confirmation`, `h_layout`, `f_fixed`,
  `f_layout`, `h_absolute`, `h_sticky`, `hw_width`, `mm_content`, `hm_submenu_width`,
  `h_search_type`, `pl_lazyload`, `pl_infinity`, `pl_rollover`, `pl_crsl_autoplay`,
  `pl_slider_ld/d/t/p`, `pp_thumbs`, `pp_zoom`, `pp_image_layout`, `pp_tabs`, `pl_grid_qty`)
  `[community 4.8.0]` `[demo]`. Core runs `displayHeader` from `FrontController::initContent()`
  `[core]`; templates rendered earlier, or in AJAX controllers that answer before
  `parent::initContent()`, do not have the variable → always `{if isset($iqitTheme.x)}`.

**Only for multistore-aware modules:** the generated files are per shop
(`custom_s_{id_shop}.css/.js`) and are only registered when the context is a single shop.

### 12.5 CCC, defer, performance features

- The theme adds **no asset pipeline of its own**: `_partials/stylesheets.tpl` and
  `javascript.tpl` are the Classic ones; combine/minify is core's CCC (the demo serves
  `assets/cache/theme-<hash>.css` and one `bottom-<hash>.js`) `[community 4.8.0]` `[demo]`.
  With CCC on, every local module file is concatenated into those bundles: a syntax error in one
  module file breaks the whole bundle, `'use strict'` at file top leaks into followers, and
  relative `url()` in CSS must survive relocation. See [[performance]].
- All JS is at the bottom; inline `<script>` in a hook template runs **before** jQuery and
  `prestashop` exist. Use registered files, or wrap inline code in `DOMContentLoaded`.
- Lazy loading: listing images via vanilla-lazyload (`data-src`), carousels via native
  `loading="lazy"`; page-builder image carousels lazy-load too `[docs]`. A module must not run a
  second lazy-loader over `.js-lazy-product-image`, and performance modules that rewrite `<img>`
  (`data-lazy`, `loading` injection) can double-handle these images.
- WebP/AVIF: miniatures and product images are `<picture>` with `<source type="image/avif|webp">`
  when core provides `sources` (theme 4.6.2+ "WebP image support of PrestaShop 8.1" `[docs]`;
  seen in 4.8.0 `[community]`). Module JS that swaps a product image must update the
  `<source srcset>` siblings, not only `img.src`, or the browser keeps showing the old picture.
- LiteSpeed Cache: ESI blocks are built in (`litespeedEsiBegin/End` around cart, sign-in, search)
  `[docs]` `[community]`. Shops on LiteSpeed serve cached full pages: per-customer module output
  outside an ESI block is frozen for everyone — load it by AJAX.
- No critical-CSS feature was found in docs or templates.
- `theme.yml` sets `PS_IMAGE_QUALITY: png`, `PS_QUICK_VIEW: true`, `PS_BLOCK_CART_AJAX: true`,
  `PS_PRODUCTS_PER_PAGE: 24` and its own image types (`home_default` 236×305, `large_default`
  381×492, `medium_default` 452×584, `cart_default` 125×162, `small_default` 98×127,
  `thickbox_default` 1100×1422 — portrait ratios; merchants change them) `[community]`. Ask core
  for a type by name and read `width`/`height` from the result; never hard-code Classic's sizes.

## 13. One template set for Classic, Hummingbird and Warehouse

1. **Theme-neutral core markup.** Module root element with a prefixed class
   (`.mymodule`), own layout CSS (flex/grid) under that root, the safe Bootstrap subset of §12.2
   for buttons/forms, inline SVG icons, no ids that could repeat, no dependency on a theme JS API.
   This alone is correct on all three themes for most hooks.
2. **Reuse the theme's own partials where they exist on all three**:
   `{include file='catalog/_partials/miniatures/product.tpl' product=$product}` resolves on
   Classic, Hummingbird and Warehouse `[core]`/`[community]` and gives native-looking cards —
   but then §9 applies (lazy `data-src`, wrapper classes): on Warehouse wrap them in
   `<div class="products row products-grid">` and call `prestashop.iqitLazyLoad.update()` after
   AJAX insertion.
3. **Detect the theme at runtime — by capability first, name second.** Never by path, never by
   `_PS_VERSION_`.

```php
/** PHP 7.1-safe. Returns 'warehouse', 'hummingbird', 'classic' or 'default'. */
protected function getThemeFlavour()
{
    $theme  = $this->context->shop->theme;                 // Core\Addon\Theme\Theme
    $name   = (string) $theme->getName();
    $parent = (string) $theme->get('parent', '');          // child themes: 'warehouse'
    $names  = array($name, $parent);

    if (in_array('hummingbird', $names, true)) {
        return 'hummingbird';
    }
    if (in_array('classic', $names, true)) {
        return 'classic';
    }
    // name/parent match, or a renamed copy that still runs the theme's editor module
    if (in_array('warehouse', $names, true) || Module::isEnabled('iqitthemeeditor')) {
        return 'warehouse';
    }
    return 'default';
}
```
   `Theme::getName()`, `Theme::get($attr, $default)`, `_THEME_NAME_`, `_PARENT_THEME_NAME_`,
   `Module::isEnabled()` exist on all three versions `[core]`. `Module::isEnabled('iqitthemeeditor')`
   catches renamed copies; it is checked *after* Classic/Hummingbird because that module can stay
   enabled while another theme is active (it then still assigns `$iqitTheme` and `window.iqitTheme`,
   so `{if isset($iqitTheme)}` / `typeof window.iqitTheme !== 'undefined'` are hints, not proof).
   A theme-name string is not a path, so the "no hard-coded theme path" validator rule
   ([[validator-rules]]) is not triggered, but keep the literals in one method.
   For the Bootstrap generation, test the capability:
   `window.bootstrap && bootstrap.Modal && bootstrap.Modal.VERSION` (5.x) vs
   `jQuery.fn.modal && jQuery.fn.modal.Constructor.VERSION`.
4. **Optional theme-specific partials, resolved without hard-coded theme paths:**

```php
protected function themedTemplate($base)                    // e.g. 'views/templates/hook/list'
{
    $candidate = $base . '.' . $this->getThemeFlavour() . '.tpl';
    if (!file_exists($this->getLocalPath() . $candidate)) {
        $candidate = $base . '.tpl';                         // neutral default always ships
    }
    return 'module:' . $this->name . '/' . $candidate;       // still overridable from the (child) theme
}
// usage: return $this->fetch($this->themedTemplate('views/templates/hook/list'));
```
   Keep the partials tiny (wrapper + class names) and include one shared body, so the three
   variants cannot drift. Expose the flavour to JS/CSS as a class on the root element
   (`<div class="mymodule mymodule--{$mymodule_flavour|escape:'htmlall':'UTF-8'}">`).
5. **Leave the merchant an exit**: all templates through `module:` resources (overridable in
   `themes/<child>/modules/<module>/…`), all assets by relative path (overridable the same way),
   a configuration switch for every auto-detected behaviour (hook position, floating corner).

## 14. Known compatibility problems and fixes

| Symptom on Warehouse | Cause | Fix |
|---|---|---|
| Icons show as words (`shopping_cart`, `search`) | Module uses `material-icons`; font not loaded `[demo]` `[community]` | Inline SVG in the module; or merchant enables the theme-editor Material option `[docs]` |
| Module modal/popup never becomes visible, or backdrop stays grey | Module CSS/JS written for Classic's Bootstrap 4 alpha (`.modal.in`, `.fade.in`) or re-styles `.modal` globally; vendor FAQ case: a carrier pickup-point modal `[docs]` | Scope module CSS to its own class; open with the Bootstrap API of the page; never restyle `.modal`, `.fade`, `.collapse` globally. Merchant-side patch: theme-level CSS override file (§3) |
| Tabs/collapses/drop-downs in AJAX-loaded module HTML do nothing (4.7+) | BS4 `data-toggle` attributes are only converted at DOM ready `[community 4.8.0]` | Emit `data-bs-*` as well, or drive from JS |
| Module vanished from footer / top bar / left column after the theme was enabled | `modules_to_hook` replaces lists without `~` `[core]` (§5.5) | Re-hook; ship a "restore hooks" action |
| Content hooked on `displayNav2`/`displayTop` missing on phones | Mobile header does not call those hooks (§11.3) | Also register `displayHeaderButtonsMobile` or `displayBelowHeader` |
| Product images blank in a module's AJAX product list | `data-src` lazy images not scanned (§9) | `prestashop.iqitLazyLoad.update()` |
| Module carousel is a vertical stack | Markup expects slick / Classic carousel JS that is not there | Ship own carousel code or use `window.Swiper` |
| Price replaced by module on grid but not in list view / sidebars | `custom_price` hook type not called in those miniatures (§5.2) | Also handle `before_price`/`old_price`, or accept core price there |
| Module badge/price JS finds nothing | Selector `.price` / `.js-product` / `.quick-view` (§7) | Use the shared selectors |
| "Added to cart" tracking never fires | Waits for `#blockcart-modal`; shop uses notification/open mode (§10.1) | Listen to `updateCart` |
| Extra block in mini-cart disappears after first update | `#blockcart-content` innerHTML replaced (§10.1) | `displayCartAjaxInfoBlock` or re-inject on `updatedAjaxCart` |
| Cart shown twice in the header | `ps_shoppingcart` also hooked to `displayTop`/`displayNav2` `[docs]` | Unhook there; keep module enabled |
| Faceted filters do nothing | Faceted block rendered twice (above list + left column) `[docs]` | Disable one of the two placements |
| `ps_categoryproducts` / `ps_viewedproduct` show the price only on the first product | Core module template cache `[docs]` (vendor FAQ) | Disable caching for that module's widget |
| Brand missing on some miniatures after filtering | Reported against `ps_facetedsearch` by a Warehouse user; closed without reproduction on Classic `[community]` | Unresolved — do not assume `manufacturer_name` is present on XHR-rendered miniatures |
| Module front controller page has no theme styling / "page not found" on module controllers | Tabs/meta not installed after early-1.7 installs `[docs]` | Vendor `fix_tabs.php` procedure; unrelated to module code |
| Floating chat button hidden behind / on top of everything | z-index outside the 121–4999 band (§11.5) | Configurable offset + sane z-index |
| Module content cut or overlapped on desktop with header variants 6/7 | 280px fixed sidebar header (§11.1) | Avoid `left:0; width:100vw` fixed bars; use `#wrapper` as reference |
| Styles differ from the rest of the shop (blue buttons) | Module hard-codes Classic's `#2fb5d2` or reads `--bs-primary` (§12.4) | Use `.btn-primary`, `inherit`, `currentColor` |
| Elementor editor does not load with a third-party shipping module | Vendor FAQ names a UPS module setting `[docs]` | Front-office module JS must not throw when loaded inside the builder's preview iframe; no `document.write`, no top-level redirects |

## 15. "Test on Warehouse" checklist

Run with the shop's real theme-editor settings, then flip the options in **bold** once.

Setup
- [ ] Theme version = `iqitthemeeditor` version; child theme or not; Bootstrap generation known.
- [ ] Module hooks present after theme enable: Design > Positions shows every registered hook.
- [ ] CCC **on** and **off**; PrestaShop cache on; LiteSpeed/page cache if the shop has one.

Listing (category, search, brand, new/specials, home product widgets)
- [ ] Each grid layout (**1/2/3**) and **list view**: module output aligned, not duplicated.
- [ ] Filter by a facet, sort, paginate → output still there (XHR re-render).
- [ ] **Infinite scroll on**: output on appended products, no duplicates on the first ones.
- [ ] Quick view: module output/JS works inside `#quickview-modal`, also on prev/next.
- [ ] Add to cart from a miniature (with **quantity field on**).
- [ ] Lazy images: nothing injected by the module stays blank.

Product page
- [ ] Tabs style **tabh / tabha (resize < 576px) / section / accordion**, placement
      **footer / right column**: extra-content tab renders and its JS initialises when shown.
- [ ] Change a combination: module output survives or is correctly re-rendered; no duplicate
      listeners (change 5 times, check the console and network).
- [ ] Image layout **carousel / column**, zoom **inner / modal**: no overlap with module badges.
- [ ] Price position **below title / above button**; discounted and non-discounted product.
- [ ] Product with customisation, pack, out of stock, virtual product.

Cart
- [ ] Cart style **floating / side**, confirmation **modal / notification / open**: module
      reacts to add, quantity change and delete; mini-cart extras survive updates.
- [ ] Cart page: voucher add/remove, quantity spinner → module output re-rendered.

Checkout
- [ ] Guest and logged-in; every step; switch carrier (extra content shows/hides) and payment
      option (form/additional info toggles); terms checkbox; binary payment button if any.
- [ ] Checkout header **default / simple**; no floating widget covering the pay button on mobile.
- [ ] If the shop uses a one-page-checkout module (or 9.2 native OPC): repeat there.

Header / footer / mobile (360, 390, 768, 992, 1200, 1440 px)
- [ ] Header layout in use (+ one **sidebar** variant 6/7 if the module has fixed elements).
- [ ] Sticky header on: anchors and module sticky elements not hidden under it.
- [ ] Mobile header: module entry point reachable; off-canvas menu and side cart cover the
      module's floating elements; cookie bar and back-to-top not overlapped.
- [ ] Footer block collapses/expands on mobile like the theme's own blocks.

Page builder
- [ ] Module placed with the Module widget in a 1/1, 1/2 and 1/4 column; twice on one page.
- [ ] Builder editor opens and saves on a page containing the module; no JS error in the preview.
- [ ] Home page: module on `displayHome` appears where expected relative to the builder layout.

Cross-theme regression
- [ ] Same scenarios on Classic for each target version and on Hummingbird (9.1), console clean.

## Traps

- **Assuming "Warehouse = Classic with a skin".** It is a separate template tree: about 40 extra
  hook names, six miniature templates, four product-tab renderings, eight headers, a replaced
  `ps_shoppingcart.js`. Selectors and hook *positions* differ even where hook *names* match.
- **Assuming one Bootstrap per PrestaShop version.** 8.1 shops run either 4.6.x (Bootstrap 4)
  or 4.7.x (Bootstrap 5); 1.7.8 shops Bootstrap 4.2; 9.x Bootstrap 5. Classic stays on
  4.0.0-alpha.5 on all three `[core]`. Test capability, not version.
- **`data-toggle` markup inserted after DOM ready** is inert on 4.7+ (§12.2).
- **Writing an override into `themes/warehouse/`** — wiped by the next theme update; and when a
  child theme is active the parent copy may not even be the one used (§3).
- **Theme enable silently unhooks modules** from `displayFooter`, `displayNav1/2`,
  `displayLeftColumn` and others (§5.5) — looks like "module broken on Warehouse".
- **`material-icons`** in module templates → literal text (§12.3).
- **`span.price`** does not exist in miniatures; **`.js-product`** wrapper does not exist (§7).
- **Mini-cart DOM is partially replaced**, not swapped as a whole; `.blockcart` node identity
  survives but its children do not (§10.1). The reverse assumption breaks on Classic.
- **Add-to-cart modal may never open** (notification / open modes).
- **`$iqitTheme` undefined** in early or AJAX rendering → Smarty notice in dev mode; guard with
  `isset` (§12.4).
- **Hooking `displayTop` expecting the header button row**: on Warehouse it is a full-width row
  under the header and needs `.col` children (§5.2).
- **Relying on `displayLeftColumnProduct`, `displayContact*`, `displayCustomerAccountTop`,
  `displayCartExtraProductInfo`** — never dispatched (§5.1).
- **`#extra-0` deep links / `a[href="#extra-…"]` selectors** — break in section and accordion
  modes and when another module adds a tab before yours (§8.1).
- **Fixed z-index maxima** for floating widgets cover the side cart, popups and modals (§11.5).
- **Reading `--bs-primary`** — compiled default, not the merchant's colour; undefined on Classic.
- **Shipping Bootstrap, slick, a second lazy-loader or Font Awesome** with the module: duplicates
  fight the theme's copies (double-bound data API, different FA major → wrong glyphs).
- **Treating the theme version in Design > Themes as truth** — cached at install `[docs]`.
- **Hook names are misspelled in the theme** and must be copied exactly:
  `displayProductCampagains`, `displayModalCartCrosseling`, element ids `#cart-toogle`,
  `#mobile-cart-toogle`, class `after-cover-tumbnails`.
- **Registering a theme hook without a method** → dev-mode exception on 8.x/9.x `[core]`.

## Tips and tricks

- First question to answer on a bug report from a Warehouse shop: theme version, child theme?,
  and five options — header layout, cart style/confirmation, product tabs style/placement,
  lazy load, infinite scroll. `JSON.stringify(window.iqitTheme)` in the browser console gives all
  of them in one line; ask the merchant for it.
- `window.iqitTheme` is the cheapest feature switchboard in JS:
  `iqitTheme.cart_confirmation`, `iqitTheme.pp_tabs`, `iqitTheme.pl_infinity`,
  `iqitTheme.h_sticky`, `iqitTheme.pl_lazyload`.
- Prefer **server-side hook output over DOM injection** on this theme: nearly every spot a
  module would want has a hook (button row, under thumbs, above tabs, mini-cart, modal, header
  buttons desktop and mobile, mobile menu). Injection by selector is what breaks between the
  six miniature templates and four tab modes.
- Implement `WidgetInterface` even for hook-driven modules: it makes the module placeable from
  the page-builder Module widget and from `{widget name='…'}` in a child-theme template, with no
  extra hook registration.
- For a header entry point register three hooks and render per hook: `displayNav2` (portable),
  `displayHeaderButtons` (Warehouse desktop button headers), `displayHeaderButtonsMobile`
  (Warehouse phones); suppress the `displayNav2` output when the theme flavour is `warehouse`
  and the specific hooks are registered.
- For "next to the add-to-cart button": `displayAfterProductAddCartBtn` with a
  `<div class="col col-sm-auto">` wrapper; fallback `displayProductActions`.
- For a free block under the gallery: `displayAfterProductThumbs2`; above the tabs:
  `displayAboveProductsTabs`; product sidebar: `displayRightColumnProduct` (only rendered when a
  sidebar width is configured).
- When a module must scroll to its own element, compute the offset from whichever header is
  stuck at that moment; the same code then works with the option off, on Classic, and on phones.
- Unknown at build time whether the merchant's page is cached (LiteSpeed ESI): render
  customer-specific fragments through a small AJAX endpoint, keep the hook output anonymous.
- Reproducing without the theme: Classic + CSS that hides nothing proves little. The only
  faithful test is the merchant's staging copy; second best is the vendor demo for *read-only*
  checks of markup and events (it will not have your module).
- If a merchant-side hot-fix is needed before a module release, the supported lever is a file in
  the child theme at `themes/<child>/modules/<module>/…` (template, CSS or JS by the same
  relative path) — no core or theme file edited, survives theme updates.

## Sources

- https://iqit-commerce.com/xdocs/warehouse-theme-documentation/ (redirects to
  https://iqit-commerce.com/documentation/) — install requirement ("4.0 … 1.7.2.0+"), child theme
  `theme.yml`, Font Awesome note for child themes, "based on Bootstrap 4 … Webpack",
  `custom.css`/`custom.js`, third-party block structure, companion module descriptions, hooks of
  `iqitcrossselling` and `iqitwishlist`, update notes — accessed 2026-12-23
- https://iqit-commerce.com/documentation/assets/downloads/2021-02-warehousechild.zip and
  `…/2017-02-warehousechild.zip` — vendor child-theme samples (`theme.yml`, Font Awesome 4.7.0
  files) — accessed 2026-12-23
- https://themeforest.net/item/warehouse-responsive-prestashop-16-theme-blog/3178575 — "Software
  Version" field, last update date, changelog headings 4.5.0 → 4.8.3 with PrestaShop tags, 4.7.0
  Bootstrap 5.3.3 / Swiper / Font Awesome 6.7.2 / new modules, 4.6.x WebP and addthis removal,
  4.8.2/4.8.3 notes — accessed 2026-12-23
- https://iqitcommerce.ticksy.com/articles/100007514?print= — vendor support FAQ: how to read the
  theme version, cart shown twice, pickup-point modal CSS override path, faceted search doubled,
  elementor hook list, category/viewed products cache bug, checkout translation bug — accessed
  2026-12-23
- https://iqit-commerce.com/theme-selector/ and https://iqit-commerce.com/ps17/en/ (+ `/demo3/`,
  `/demo9/`, `/demo14/`, a category, a product, cart, checkout page and the CCC CSS/JS bundles) —
  vendor demo: markup, classes, `iqitTheme` object, z-index values, Bootstrap 5.3.3 / jQuery 3.7.1
  banners, Font Awesome 6.7.2, absence of a Material Icons font face, events in the bundle —
  accessed 2026-12-23
- Vendor changelog file (4.0 beta → 4.4.2) found inside a public repository holding the 4.4.2
  package — per-version PrestaShop minimums up to 1.7.7, slick → Swiper in 4.4.2, "content on
  hooks", mobile-menu hooks, LiteSpeed support, Material Icons option — accessed 2026-12-23
- Three public shop repositories on GitHub whose `themes/warehouse/config/theme.yml` declare
  4.4.2, 4.5.8 and 4.8.0 (located with code search for `displayAfterProductThumbs2` /
  `iqitTheme.pp_tabs`) — hook calls in templates, `theme.yml` module and hook lists, `_dev` JS
  sources and `package.json`, `iqit*` module hook registrations. Not linked: they contain a
  commercial theme; re-verify against the licensed copy — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop/issues/31422 — brand missing on miniatures with
  faceted search on a Warehouse shop — accessed 2026-12-23
- https://www.module-addon.com/2018/05/missing-material-icons-in-prestashop-17.html — community
  report of missing Material Icons on Warehouse (search-result summary only) — accessed 2026-12-23
- https://forum.prestashop.com/topic/1071849-module-one-page-checkout-ps-quick-and-easy-purchase-on-single-page/
  — a third-party OPC module's changelog mentioning Warehouse fixes (search-result summary only) —
  accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/checkout/module-developers/ — PrestaShop 9.2
  native one-page checkout (context for the 4.8.3 note; search-result summary only) — accessed
  2026-12-23
- PrestaShop source (relative paths): `classes/module/Module.php`, `classes/Hook.php`,
  `classes/controller/FrontController.php`, `classes/controller/Controller.php`,
  `classes/assets/AbstractAssetManager.php`, `config/config.inc.php`,
  `config/defines_uri.inc.php`, `src/Core/Addon/Theme/Theme.php`,
  `src/Core/Addon/Theme/ThemeManager.php`, `src/Core/Module/HookConfigurator.php`,
  `themes/core.js`, `themes/classic/templates/**`, `themes/classic/assets/js/theme.js`,
  `themes/hummingbird/templates/**`, `modules/ps_shoppingcart/ps_shoppingcart.js`

Verified in core: 1.7.8.11, 8.1.6, 9.1.4 (claims tagged `[core]` only — no Warehouse claim is core-verified)
