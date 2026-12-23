# Live store

Facts about the production PrestaShop store the modules of this project are deployed to. Project knowledge (not a seed): stated by the store owner, one dated line per fact. Read before designing or changing anything the shopper sees (templates, CSS, JS, hook placement).

## Facts

- 2026-12-23 — The live store runs the **Warehouse theme** (IQIT-COMMERCE), not Classic or Hummingbird. (Stated by the owner.)

## Not known yet

- PrestaShop version of the live store and the Warehouse version installed there.
- Which Warehouse companion modules (`iqit*`) are active, and which native `ps_*` modules are disabled.

Ask the owner when a task depends on one of these; record the answer above as a dated line.

## What it means for module work

- Front-office output must work on Warehouse as well as on the themes of the target versions. Theme-neutral markup and runtime theme detection stay the rule (UI standards §2); a hard-coded theme name or path is still an error.
- The validation stack tests on the stock images, which ship Classic (and Hummingbird on 9.1). A `ready` verdict therefore says nothing about Warehouse: state this in plans and summaries for front-office work, and list what the owner should check on the live theme.
- Warehouse specifics (hooks it calls or drops, product miniature and checkout markup, companion modules, page builder placement, known conflicts) → [[theme-warehouse]]. That file is documentation-derived until the theme files are available for inspection.
