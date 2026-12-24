# UI Standards (FO & BO)

Default standard for every interface a psm skill builds or changes — front office (`.tpl`, JS, CSS) and back office (config pages, forms, lists, admin controllers). It applies to all modules **until Budi asks for something specific**. A module-specific decision in `projects/<module>.md` (`psm:keputusan`) or an explicit request in the current task overrides it; say so in the plan when that happens. Stated by Budi 2026-11-30.

Paths in this file: `js-libraries.md` sits beside it; `tech/…` and `ecommerce/…` are files of the project knowledge base, `{project-root}/_bmad/psm/memory/`.

## 0. Front-office interface: ask first

Stated by Budi 2026-12-16. When a module or a function brings a front-office interface and `psm:keputusan` holds no interface decision that covers it, ask Budi **one** question before designing it, with the option that fits the function best marked as recommended. Text or a block added to a template the module already renders, with no behaviour of its own, is not a new interface: no question, it follows what is there.

The two options:

- **Simple — HTML5 + CSS following the active theme** (§1–§2, no module JS beyond small glue). Recommend it for displaying information, forms, lists, banners, badges, and anything native HTML/CSS covers: `<details>` for toggles, `<dialog>` for modals, CSS `scroll-snap` for a light swipeable row.
- **Interactive — a third-party JS library** from `js-libraries.md` (rules in §2 "Front-office JS components"). Recommend it when the function needs behaviour HTML/CSS cannot give well (carousel with autoplay/loop/thumbnails, zoomable gallery, live filtering, date picker), or Budi asks for a richer custom experience. Name the library; with no verified entry, say a candidate will be researched first.

Give the trade-off in one line (extra asset, size and upkeep vs richer behaviour). Record the answer as a dated bullet in `psm:keputusan` — `- YYYY-MM-DD — UI FO <function>: simple|interactive (<library>): <reason>` — so it is not asked again; a later function asks only when no recorded decision covers it. Headless: never ask — take the caller's argument, otherwise the recommendation, and report it as an assumption in the memlog and the summary; write nothing to `psm:keputusan`, which holds Budi's answers only, so the question is still asked in the next session with Budi. The back office is never asked: it always uses the admin UI (§3).

## 1. Markup: HTML5

- Semantic HTML5 elements for structure: `section`, `article`, `nav`, `header`, `footer`, `aside`, `ul/ol` for lists, `table` only for tabular data (with `thead`/`th scope`).
- Native controls: `button` for actions (never `a href="#"` or a clickable `div`), `a` only for navigation; `form` with `label for=` tied to each input, correct `input type` (`email`, `tel`, `number`, `url`…), `required`/`autocomplete` where they apply.
- Modules output fragments, not documents: no `<!DOCTYPE>`, `<html>`, `<head>`, `<body>` in hook templates — the theme owns the document.
- Accessibility basics: `alt` on images (empty `alt=""` when decorative), visible focus, ARIA only where native semantics are not enough (`aria-live` for async messages, `aria-expanded` on toggles). No `role` that duplicates the element's own role.
- No inline `style=""`, no inline `on*=""` handlers, no deprecated presentational tags/attributes (`center`, `font`, `align`, `bgcolor`).
- Escape every variable in Smarty/Twig as usual → `tech/validator-rules.md`.

## 2. Front office: follow the active theme

- Never assume a theme. Resolve it at runtime (`Context::getContext()->shop->theme_name`, `_THEME_DIR_`); a hard-coded theme name/path is a 9.1+ Validator error → `tech/validator-rules.md`, `tech/cross-version-patterns.md`.
- Use the theme's own components and classes instead of module CSS: buttons, alerts, forms, cards, grid. A new 9.1 install defaults to **Hummingbird (Bootstrap 5.3)**, 1.7.8/8.1 and upgraded 9.x shops run **Classic (Bootstrap 4)** — class names differ (`.ml-*`→`.ms-*`, `.custom-control`→`.form-check`, `.btn-block`→`.d-grid`, `.sr-only`→`.visually-hidden` …) → `tech/breaking-changes-9.md`. Markup that must work on both: prefer classes present in both, or branch the template by theme, never by PS version alone.
- Templates must stay overridable: keep them under `views/templates/hook|front/` and render through the module so `themes/<theme>/modules/<module>/…` overrides win. Do not inline large markup in PHP.
- Module CSS/JS only for what the theme does not provide; register through `registerStylesheet`/`registerJavascript` with a module-prefixed id, scope selectors under a module root class, and inherit theme colors/fonts (no hard-coded palette or font stacks).
- JS: Vanilla JS for new code (jQuery is deprecated in Hummingbird, removed in PS10) → `tech/cross-version-patterns.md`.
- Front-office JS components (stated by Budi 2026-12-16, distilled from the iqitelementor 1.2.18 review):
  - **Prefer an established third-party library** over a hand-written widget (carousel, lightbox, …). Pick it from `js-libraries.md` and ship it as "Shipping a library" there describes; its version is never hardcoded. Ship the library's own CSS too: no core theme bundles it (e.g. neither Classic nor Hummingbird ships Swiper).
  - **Options travel from PHP as a `data-*` attribute**: whitelist the keys, cast every value (`(int)`, `(bool)`), then `htmlspecialchars(json_encode($opts), ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8')`. JS only reads the attribute; it never trusts free-form markup for configuration.
  - **One handler per component, scoped to its root element**: several instances on a page never share state. Init is idempotent — keep the library instance on the element and destroy it before re-initialising — and is re-run for content PrestaShop injects later (`prestashop.on('updatedProduct' | 'updateProductList' | …)`).
  - **Theme-agnostic behaviour**: delegated listeners on `document`, no call into the theme's framework API (Bootstrap 4 on Classic vs 5.3 without jQuery on Hummingbird); when both the theme and the module may react to the same event, write the same final state so running twice is harmless.
  - **Load only what is used**: register in `displayHeader` only when the shop/page can render the component (gate, cached), skip optional libraries whose widget is unused, give explicit priorities so the library loads before the module script, and cache-bust with `$this->version`, never a version literal.
- Front controllers render inside the theme layout (`setTemplate` + theme `page` blocks), not a standalone page.

## 3. Back office: follow the PrestaShop admin UI

- Build with core admin building blocks, not hand-written pages: `HelperForm`/`HelperList`/`HelperOptions` on legacy pages, Symfony forms + grid on modern pages — whichever the target version supports (→ `tech/cross-version-patterns.md`).
- Use the admin theme's classes and components (panels/cards, alerts, buttons, switches) as the helpers emit them; no module CSS framework, no inline styles, no restyling of core elements.
- Admin links via `Context::getContext()->link->getAdminLink(...)` with a valid token — never build BO URLs by hand.

## 4. Proof

- Interactive work that changes an interface: check it visually in a real shop (psm-validate Lapis 4 screenshots) on each target version, and on both Classic and Hummingbird when 9.1 is a target.
- Violations of this standard are reviewer findings in psm-validate Lapis 3 → `ecommerce/adversarial-checks.md` ("UI standards").
