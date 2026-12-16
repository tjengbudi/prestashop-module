# Front-office JS libraries — curated recommendations

Policy (stated by Budi 2026-12-16): a front-office JS component uses an established third-party library rather than a hand-written widget. This list is what psm suggests, per module need; the rules for shipping one live in [[ui-standards]] §2.

Only entries verified in a real module/shop belong here. A library nobody has verified yet goes to the project KB `tech/js-libraries.md` as a candidate (see "Collecting entries"), never straight into this list.

## Selection criteria

- Vanilla JS: no jQuery dependency (jQuery is deprecated in Hummingbird and removed in PS10).
- License compatible with distribution inside a module (MIT, BSD, Apache-2.0); record it in the module's `THIRD-PARTY.md`.
- Maintained: a release within the last ~2 years, no open critical security advisory.
- Works without the theme's framework (Bootstrap 4 on Classic, 5.3 on Hummingbird) and ships its own base CSS.
- Accessible out of the box or via documented options (keyboard, ARIA labels, reduced motion).
- Size proportional to the job; prefer a lighter library or the native platform API when it covers the need.

## Recommended, by need

| Need | Library | Verified version | License | Verified in | Notes |
|---|---|---|---|---|---|
| Carousel / slider | Swiper | 11.2.2 | MIT | iqitelementor 1.2.18 (`views/lib/swiper`), PS 9.1 Classic + Hummingbird | Neither core theme ships Swiper CSS — the module must ship `swiper-bundle.min.css` (or the core CSS plus the modules it enables). See the carousel blueprint below. |

Needs with no verified entry yet (research when a module needs one, then collect it): lightbox/gallery, date/time picker, select/autocomplete, modal/dialog (check native `<dialog>` first), tooltips, countdown, lazy loading (native `loading="lazy"` first).

## Prefer the platform

| Instead of | Use | Why |
|---|---|---|
| Waypoints (the build in iqitelementor is a jQuery plugin, `$.fn.waypoint`) | native `IntersectionObserver` | no dependency, supported by every browser PS 1.7–9 themes target |
| Hand-rolled scroll/resize polling | `IntersectionObserver` / `ResizeObserver` | no layout thrash |

## Avoid

| Library | Reason | Seen in |
|---|---|---|
| slick-carousel | jQuery plugin, no release since 2017 | iqitelementor 1.2.18 ships it (~130 KB) but never loads it — dead weight |

## Carousel blueprint (note only — not implemented yet)

Lessons from reviewing iqitelementor's carousels, for the first module that builds one:

- **One carousel factory** in the module script: every carousel widget calls it with its root element; the Swiper options builder exists once (iqitelementor duplicates it ~8 times).
- **Options from PHP** as `data-carousel-options` (whitelisted, cast, `json_encode` + `htmlspecialchars`); the factory maps them to Swiper options.
- **Layout stability**: module CSS reserves the slide width/height before Swiper initialises, so the page does not shift (iqitelementor emits `swiper-cls-fix-*` classes but ships no CSS for them).
- **Lifecycle**: keep the instance on the element; `destroy(true, true)` before re-init; re-init after PrestaShop AJAX updates (`prestashop.on('updatedProduct')`, `'updateProductList'`, and the theme's quickview modal).
- **Accessibility**: enable Swiper's `a11y` with translated labels; turn autoplay off under `prefers-reduced-motion: reduce`; pause on hover/focus.
- **Assets**: library CSS + JS registered only when a carousel can render (cached gate), library before the module script, version from `$this->version`.
- **E2E spec** (none exists in iqitelementor): on Classic and Hummingbird, the root gets `.swiper-initialized`, clicking "next" moves the active slide, and the page has no console error (`expect_no_console_error`).

## Collecting entries

The psm-agent-expert collects; this file is upstream truth and only changes in the psm repo.

1. When a module needs a JS component, suggest from "Recommended" first. With no entry, research candidates against the criteria above and present them to Budi with trade-offs.
2. Record the chosen or evaluated library in the project KB `tech/js-libraries.md`: need, library, version, license, source URL, date, and status (`candidate` → `verified in <module> <version>, PS <versions>, themes <…>` once its E2E passes).
3. A `verified` entry is flagged "upstream to psm-agent-expert/assets/js-libraries.md" so Budi can move it into this list.
