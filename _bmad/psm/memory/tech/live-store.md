# Live store

Facts about the production PrestaShop store the modules of this project are deployed to. Project knowledge (not a seed): stated by the store owner, one dated line per fact. Read before designing or changing anything the shopper sees (templates, CSS, JS, hook placement).

## Facts

- 2026-12-23 — The live store runs the **Warehouse theme** (IQIT-COMMERCE), not Classic or Hummingbird. (Stated by the owner.)
- 2026-12-24 — The live store runs **PrestaShop 9.1.4**. (Stated by the owner.) Same version as the pinned `9.1` test image.
- 2026-12-24 — Warehouse is at **the latest release as of this date**; the owner gave no number. (Stated by the owner.) Reading of the vendor changelog on 2026-12-23: the latest release was 4.8.3 — an inference, not the owner's statement; confirm with `themes/warehouse/config/theme.yml` (`version`) when it is readable.

## Not known yet

- The exact Warehouse version number (see Facts), and whether the active theme is a child theme of Warehouse.
- Which Warehouse companion modules (`iqit*`) are active, and which native `ps_*` modules are disabled.

Ask the owner when a task depends on one of these; record the answer above as a dated line.

## What it means for module work

- With PrestaShop 9.1.4 and the Warehouse 4.8 line, the live front office is **Bootstrap 5.3 with the theme's Bootstrap 4 compatibility layer**, not Bootstrap 4 (per the vendor changelog; see the version map in [[theme-warehouse]]). Markup that relies on Bootstrap 4-only classes or on jQuery Bootstrap plugins needs checking on the live theme.
- The live store is the `9.1` target. The other target versions (`1.7.8`, `8.1`) stay targets of the module, but a defect that shows only on 9.1 is a defect on the live store: weigh it first.
- PrestaShop 9.1.x specifics apply to the live store, among them the database connection behaviour (silent failures, stacked statements accepted) → [[breaking-changes-9]], [[security]].

- Front-office output must work on Warehouse as well as on the themes of the target versions. Theme-neutral markup and runtime theme detection stay the rule (UI standards §2); a hard-coded theme name or path is still an error.
- The validation stack tests on the stock images, which ship Classic (and Hummingbird on 9.1). A `ready` verdict therefore says nothing about Warehouse: state this in plans and summaries for front-office work, and list what the owner should check on the live theme.
- Warehouse specifics (hooks it calls or drops, product miniature and checkout markup, companion modules, page builder placement, known conflicts) → [[theme-warehouse]]. That file is documentation-derived until the theme files are available for inspection.
