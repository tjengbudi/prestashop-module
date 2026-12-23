# Front-office JS libraries — curated recommendations

Policy (stated by Budi 2026-12-16): a front-office JS component uses an established third-party library rather than a hand-written widget. This list is what psm suggests, per module need, and how a library is shipped; how a component is wired into a module (options, handlers, loading) is in `ui-standards.md` §2, beside this file.

Only entries verified in a real module/shop belong here. A library nobody has verified yet goes to the project KB `tech/js-libraries.md` as a candidate (see "Collecting entries"), never straight into this list.

## Selection criteria

- Vanilla JS: no jQuery dependency (jQuery is deprecated in Hummingbird and removed in PS10).
- License compatible with distribution inside a module (MIT, BSD, Apache-2.0); record it in the module's `THIRD-PARTY.md`.
- Maintained: a release within the last ~2 years, no open critical security advisory.
- Works without the theme's framework (Bootstrap 4 on Classic, 5.3 on Hummingbird) and ships its own base CSS.
- Accessible out of the box or via documented options (keyboard, ARIA labels, reduced motion).
- Size proportional to the job; prefer a lighter library or the native platform API when it covers the need.

## Shipping a library (no npm, no build)

PrestaShop modules have no build step, so a library is shipped as its **prebuilt distribution files**, committed into the module — the shop, the server and the next developer never need Node/npm.

**Never hardcode a library version** (stated by Budi 2026-12-16): versions in this list are a record of what was verified, never the version to install — libraries move fast (Swiper went from 11.2.2 to 14.5.0 within two years). The version is resolved fresh each time a library is added or upgraded, then pinned inside the module only.

1. Resolve the current stable release: `https://registry.npmjs.org/<package>/latest` (field `version`) or `https://data.jsdelivr.com/v1/packages/npm/<package>/resolved?specifier=latest`. Skip pre-release tags (`beta`, `next`).
2. When its major is newer than the last verified major in this list, read the library's changelog/migration guide for breaking changes in the options and markup the module uses, and tell Budi before going on.
3. Fetch that version's prebuilt files once, by any of: `https://cdn.jsdelivr.net/npm/<package>@<resolved>/<file>`, the registry tarball `https://registry.npmjs.org/<package>/-/<package>-<resolved>.tgz`, or `npm pack <package>@<resolved>` where Node happens to exist (a download tool only). Check that the file list still contains the files named below; bundle names can change between majors.
4. Put them under `views/lib/<library>/` with the module's usual `index.php`, under **version-less file names** as published (`swiper-bundle.min.js`, not `swiper-14.5.0.min.js`); keep the library's version/license header intact and do not edit the files. No library version appears in PHP, templates or the module's own JS — the header and `THIRD-PARTY.md` are the only places it lives, and asset cache-busting uses `$this->version`.
5. Add the library, resolved version, license and source URL to `THIRD-PARTY.md`.
6. Register them through `registerStylesheet`/`registerJavascript` from the module folder — never load a library from a CDN at runtime (third-party dependency, privacy and CSP).
7. Upgrading = resolve the latest again (steps 1–3), replace the files, update `THIRD-PARTY.md`, re-run the E2E spec on Classic and Hummingbird.

## Recommended, by need

| Need | Library (npm package) | License | Verification record | Notes |
|---|---|---|---|---|
| Carousel / slider | Swiper (`swiper`) | MIT | 11.2.2 running in iqitelementor 1.2.18 (`views/lib/swiper`), PS 9.1 Classic + Hummingbird. Latest seen 2026-12-16: 14.5.0, not yet verified in a module — the first module on 14.x reads the 12/13/14 migration notes and records the result here. | Ship `swiper-bundle.min.js` (global `Swiper`, all modules incl. navigation/pagination/autoplay/a11y) **and** `swiper-bundle.min.css`; both still published under these names in 14.5.0. Neither core theme ships Swiper CSS, and iqitelementor forgot it. See the carousel blueprint below. |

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
2. Record the chosen or evaluated library in the project KB `tech/js-libraries.md`: need, library, the version resolved on that date, license, source URL, date, and status (`candidate` → `verified in <module> <version>, PS <versions>, themes <…>` once its E2E passes).
3. A `verified` entry is flagged "upstream to psm-agent-expert/assets/js-libraries.md" and mentioned to Budi, so he can move it into this list.
