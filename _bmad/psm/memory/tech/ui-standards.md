# UI Standards (FO & BO)

Default standard for every interface a psm skill builds or changes — front office (`.tpl`, JS, CSS) and back office (config pages, forms, lists, admin controllers). It applies to all modules **until Budi asks for something specific**. A module-specific decision in `projects/<module>.md` (`psm:keputusan`) or an explicit request in the current task overrides it; say so in the plan when that happens. Stated by Budi 2026-11-30.

## 1. Markup: HTML5

- Semantic HTML5 elements for structure: `section`, `article`, `nav`, `header`, `footer`, `aside`, `ul/ol` for lists, `table` only for tabular data (with `thead`/`th scope`).
- Native controls: `button` for actions (never `a href="#"` or a clickable `div`), `a` only for navigation; `form` with `label for=` tied to each input, correct `input type` (`email`, `tel`, `number`, `url`…), `required`/`autocomplete` where they apply.
- Modules output fragments, not documents: no `<!DOCTYPE>`, `<html>`, `<head>`, `<body>` in hook templates — the theme owns the document.
- Accessibility basics: `alt` on images (empty `alt=""` when decorative), visible focus, ARIA only where native semantics are not enough (`aria-live` for async messages, `aria-expanded` on toggles). No `role` that duplicates the element's own role.
- No inline `style=""`, no inline `on*=""` handlers, no deprecated presentational tags/attributes (`center`, `font`, `align`, `bgcolor`).
- Escape every variable in Smarty/Twig as usual → [[validator-rules]].

## 2. Front office: follow the active theme

- Never assume a theme. Resolve it at runtime (`Context::getContext()->shop->theme_name`, `_THEME_DIR_`); a hard-coded theme name/path is a 9.1+ Validator error → [[validator-rules]], [[cross-version-patterns]].
- Use the theme's own components and classes instead of module CSS: buttons, alerts, forms, cards, grid. A new 9.1 install defaults to **Hummingbird (Bootstrap 5.3)**, 1.7.8/8.1 and upgraded 9.x shops run **Classic (Bootstrap 4)** — class names differ (`.ml-*`→`.ms-*`, `.custom-control`→`.form-check`, `.btn-block`→`.d-grid`, `.sr-only`→`.visually-hidden` …) → [[breaking-changes-9]]. Markup that must work on both: prefer classes present in both, or branch the template by theme, never by PS version alone.
- Templates must stay overridable: keep them under `views/templates/hook|front/` and render through the module so `themes/<theme>/modules/<module>/…` overrides win. Do not inline large markup in PHP.
- Module CSS/JS only for what the theme does not provide; register through `registerStylesheet`/`registerJavascript` with a module-prefixed id, scope selectors under a module root class, and inherit theme colors/fonts (no hard-coded palette or font stacks).
- JS: Vanilla JS for new code (jQuery is deprecated in Hummingbird, removed in PS10) → [[cross-version-patterns]].
- Front controllers render inside the theme layout (`setTemplate` + theme `page` blocks), not a standalone page.

## 3. Back office: follow the PrestaShop admin UI

- Build with core admin building blocks, not hand-written pages: `HelperForm`/`HelperList`/`HelperOptions` on legacy pages, Symfony forms + grid on modern pages — whichever the target version supports (→ [[cross-version-patterns]]).
- Use the admin theme's classes and components (panels/cards, alerts, buttons, switches) as the helpers emit them; no module CSS framework, no inline styles, no restyling of core elements.
- Admin links via `Context::getContext()->link->getAdminLink(...)` with a valid token — never build BO URLs by hand.

## 4. Proof

- Interactive work that changes an interface: check it visually in a real shop (psm-validate Lapis 4 screenshots) on each target version, and on both Classic and Hummingbird when 9.1 is a target.
- Violations of this standard are reviewer findings in psm-validate Lapis 3 → [[adversarial-checks]] ("UI standards").
