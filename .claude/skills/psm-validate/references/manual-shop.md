# Manual shop: a shop Budi can try, and prototypes before a plan

The test shops of the layers live for minutes and nobody looks at them. The manual shop stays, is open on the
LAN, and holds sample data, so Budi tries the module from their own computer or phone. One script does it:
`scripts/ps-manual-shop.py`; commands, folders and output fields are in its `--help`.

It is not evidence. A shop that looks right does not replace a layer, and no verdict reads it.

## When

| Situation | Do |
|---|---|
| Budi asks for a shop to try the module, or psm-fix needs to see a page | `up <module-path>` (first start takes minutes: run it in the background) |
| A function is applied and validated (psm-develop, before the closing question) | `sync <module-path>` |
| A plan changes what a shopper or merchant sees | offer a prototype, below |
| "What is running", "what was the password" | `status` |

The first shop of a module opens a port on Budi's machine, so it is made only when Budi asks for it or says yes
to an offer. After that `sync` needs no question. `destroy` and `sync --reinstall` delete data Budi may have
typed in by hand: only on their word.

## Reading the answer

Give Budi `url` (and `back_office`, `login`, `password` when the work is in the back office). The password goes
into the conversation only, never into a file, memlog or commit.

| `status` | Do |
|---|---|
| `running` | give the address; mention `notes` when there are any |
| `absent` (from `sync`) | nothing; when the new function can be seen in the shop, one sentence in the closing message offers a shop |
| `stopped` | `sync` never wakes a shop Budi stopped; say so in one sentence |
| `other_source` | the shop holds the code of `source`, often a parallel worktree that Budi is trying. Leave it; say whose code it is. `--take-over` only when Budi asks |
| `install_failed`, `upgrade_failed`, `page_failed` | a fault of the module until proven otherwise: `detail` holds the PHP error. An upgrade that fails here fails in a live shop with data too, also after a green verdict: treat it as a failure of class `kode` (`failure-routing.md`) |
| `seed_failed` | the script named in `detail` is wrong, or the module changed under it: repair it, then `seed` |
| `image_missing` | ask before the download (1.5 GB), then `--allow-image-pull` |
| `boot_failed`, `no_docker` | say it; the work goes on without a shop |

A new hook or table without a new module version does not reach an installed shop. That is what a live shop
would do too: raise the version and write the upgrade script. `--reinstall` is for a module that was never
released.

## Sample data

PrestaShop's own demo catalogue is always there. Add `manual-shop/<module>/seed/*.php` when the module needs
data of its own to show anything, and extend it when a new function would otherwise stay invisible.

- Through the module's own classes where they exist, so the data stays valid when a table changes. Fixtures the
  module already has may be used: `require _PS_MODULE_DIR_ . "<module>/tests/scenarios/fixtures/<file>.php";`.
- Every script can run twice: look for the row before adding it, or clear only what the script itself made.
- Cases worth seeing: a long name, a product without a picture, one out of stock, one with a discount, more
  items than fit on the screen.
- No real customer data, keys or passwords: the folder is in git and the shop is open on the LAN. A module that
  talks to an outside service talks to the real one from here; use its test account.

## Prototypes

**When to offer.** The plan adds or rebuilds something Budi will judge by eye: a new block or page, a layout, a
movement, a way of choosing or buying. Offer it once, before the plan is written, as one question with what the
prototype would show. Not for a text, a colour, a field on a standard back office form, or anything the
approved plan or `psm:keputusan` already settles. Budi says no, or the run is headless: plan as usual.

**Why before the plan.** Words about a layout are read differently by everyone. In the carousel project the
fullscreen view was built first and redesigned after Budi had tried it.

**Making one.** `manual-shop/<module>/prototypes/<name>/`, then `proto <module-path> <name>`:

- `module/` lays changed files (CSS, JS, templates) over the module, in the shop only. Best when the part
  already exists: Budi sees the real thing with real data.
- `page/` holds static pages for something that does not exist yet. Start from the shop's own page (save the
  HTML of `url`, keep its links to CSS), so it carries the real theme, and change only the part in question.
- Two directions worth comparing are two names. Never more than three.
- It shows the look and the behaviour, with fixed data. No tables, no PHP classes, no settings: a prototype that
  grows into the function has skipped the plan.
- Look at it yourself first, at 1280 and 375 pixels wide, and use it once as a shopper would.

**After the answer.** Changes Budi asks for go into the prototype until they agree. Then write what was agreed
into the plan as sentences that can be checked (sizes, order, what happens on a click, what happens on a phone),
because psm-develop and the review read the plan, not the prototype, and add the line
`Prototype: manual-shop/<module>/prototypes/<name>` to that function's section. The code of the prototype is a
sketch: psm-develop writes the function anew under the module's conventions. Run `sync` so that the shop shows
the module as it is again.

`manual-shop/` belongs to the project and is committed with the plan or function it was made for.
