# Email from modules

How a module sends, customises and intercepts email on 1.7.8, 8.1 and 9.1 with one code base: the
`Mail::send()` contract, where templates must live, which hooks exist, the mail-theme (layout) system, order
status emails, logging and local testing. Neighbours: [[configuration-context]] (context and language of the
sender), [[translations]] (subject/body wording), [[cron-cli-integrations]] (sending from background jobs and
queues), [[orders-cart-pricing]] and [[payment-modules]] (order states), [[hooks-reference]].

Evidence: `[core]` = read in `classes/Mail.php`, `classes/order/OrderHistory.php`, `src/Core/MailTemplate`,
`src/Adapter/MailTemplate`, `mails/` of 1.7.8.11, 8.1.6 and 9.1.4.

---

## Sending: `Mail::send()`

```php
$idLang = (int) $customer->id_lang;
$locale = Language::getLocaleById($idLang);
$sent = Mail::send(
    $idLang,                                           // language of template + fallback chain
    'mymod_request_received',                          // template name, no path, no extension
    $this->trans('We received your request', array(), 'Modules.Mymod.Shop', $locale),
    array(                                             // placeholders, braces included
        '{firstname}' => Tools::safeOutput($customer->firstname),
        '{reference}' => Tools::safeOutput($reference),
    ),
    $customer->email,
    $customer->firstname . ' ' . $customer->lastname,
    null,                                              // from      → PS_SHOP_EMAIL
    null,                                              // from name → PS_SHOP_NAME
    null,                                              // attachment(s)
    null,                                              // $mode_smtp (unused)
    _PS_MODULE_DIR_ . $this->name . '/mails/',         // marks the template as this module's
    false,                                             // $die
    (int) $customer->id_shop                           // null → context shop
);
```

Runs unchanged on the three versions (PHP 7.1 syntax). `Mail::Send` (capital S, as core writes it) is the same
method — PHP method names are case-insensitive.

### Signature per version `[core: classes/Mail.php]`

`send($idLang, $template, $subject, $templateVars, $to, $toName = null, $from = null, $fromName = null,
$fileAttachment = null, $mode_smtp = null, $templatePath = _PS_MAIL_DIR_, $die = false, $idShop = null,
$bcc = null, $replyTo = null, $replyToName = …)` — 16 positional parameters on all three; the only
difference is the default of the last one (`null` on 1.7.8 and 8.1, `''` on 9.1).

| # | Parameter | Accepts | What core does with it |
|---|---|---|---|
| 1 | `$idLang` | int | picks `mails/<iso>/`; fallback chain below. Does **not** switch the context language |
| 2 | `$template` | string matching `/^[a-zA-Z0-9_-]+$/` (`Validate::isTplName`) | file base name |
| 3 | `$subject` | string without `<` or `>` (`Validate::isMailSubject`) | prefixed with `[shop name] ` — always on 1.7.8, only when `PS_MAIL_SUBJECT_PREFIX` is on in 8.1/9.1 (installer default: on) |
| 4 | `$templateVars` | `['{name}' => 'value']` | non-array is replaced by `[]`; values are inserted **raw** |
| 5 | `$to` | email or zero-indexed array of emails | each validated with `Validate::isEmail`, converted to punycode; an array puts every address in one `To:` header (recipients see each other) |
| 6 | `$toName` | string or array parallel to `$to` | dropped silently when it contains `<>{}` (`Validate::isMailName`) |
| 7 | `$from` | email | invalid/absent → `PS_SHOP_EMAIL` |
| 8 | `$fromName` | string | invalid/absent → `PS_SHOP_NAME` |
| 9 | `$fileAttachment` | one `['content' => bytes, 'name' => 'x.pdf', 'mime' => 'application/pdf']` or an array of such arrays (any keys) | `content` is the file **contents**, not a path; entries missing one of the three keys are skipped silently |
| 10 | `$mode_smtp` | — | never read by `send()`; only forwarded to `actionEmailSendBefore` |
| 11 | `$templatePath` | directory | used **only to detect a module name** (pattern `modules/<name>/`); the real directory is recomputed, see resolution order |
| 12 | `$die` | bool | on validation failure: `die()` instead of log + `return false` |
| 13 | `$idShop` | int | shop whose configuration, theme, logo and URLs are used |
| 14 | `$bcc` | email or array | invalid single address: logged, then ignored |
| 15 | `$replyTo` | email | invalid/absent → falls back to `$from`; 9.1 omits the header when it equals the first recipient |
| 16 | `$replyToName` | string | |

### Return value and the ways it fails quietly `[core]`

| Situation | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| sent | int — number of accepted recipients (Swift) | int | `true` |
| `PS_MAIL_METHOD` = 3 ("never send") | `true` | `true` | `true` |
| a module returned `false` from `actionEmailSendBefore` | `true` | `true` | `true` |
| invalid `$to`, template name, subject; no template file for any candidate language; SMTP host/port empty | `false` + log line | `false` + log line | `false` + log line |
| transport error | `false`, log entry object type `Swift_Message` | `false`, `SwiftMessage` | `false`, `MailerMessage` |
| `$idShop` not a valid shop | PHP error (no guard) | `false` | `false` |
| any other exception | propagates — only `Swift_SwiftException` is caught | same | only `Symfony\Component\Mailer\Exception\ExceptionInterface` is caught |

- **`true` does not mean "an email left the server"** — two of the three `true` cases send nothing. Never
  mark a business step (queue row, "customer notified" flag) done on `true` alone if the shop may run with
  mail disabled; that is acceptable only when "disabled" is what the merchant asked for.
- **In debug mode a validation failure kills the request.** Failures go through `Tools::dieOrLog($msg, $die)`,
  which calls `die()` with HTTP 500 when `$die` is true **or `_PS_MODE_DEV_` is true** — on all three. A
  missing template that is a quiet `false` in production is a blank 500 page on a developer shop.
- Log lines go to `PrestaShopLogger` (Advanced parameters → Logs), default severity 1, and identical
  messages are stored once (`$allowDuplicate = false`) — the log shows the *first* failure only.

### Template resolution order `[core: Mail::send(), Mail::getTemplateBasePath()]`

1. **Language candidates**: iso of `$idLang` → iso of `PS_LANG_DEFAULT` → `en`.
2. **Module detection**: if `$templatePath` contains `<shop physical_uri>modules/<name>/`, the template is a
   module template of `<name>`; otherwise it is a core template.
3. **Directory candidates**, first one that contains `<iso>/<template>.html` *or* `.txt` wins:

| | module template | core template |
|---|---|---|
| 1 | `themes/<theme>/modules/<name>/mails/` | `themes/<theme>/mails/` |
| 2 | `themes/<parent theme>/modules/<name>/mails/` | `themes/<parent theme>/mails/` |
| 3 | `modules/<name>/mails/` | `mails/` |
| 4 | — | **9.1 only**: every `modules/*/mails/` directory, in filesystem order |

4. In the chosen directory the files required by `PS_MAIL_TYPE` must exist; if not, the *next language* is
   tried (there is no fall-through to the next directory).
5. Nothing found → `false` ("The following e-mail template is missing").

`<theme>` is the theme of the shop given by `$idShop`.

Required files per `PS_MAIL_TYPE` (installer default `3`):

| Value | Constant | `.html` | `.txt` | Versions |
|---|---|---|---|---|
| 1 | `Mail::TYPE_HTML` | required | — | all |
| 2 | `Mail::TYPE_TEXT` | — | required | all |
| 3 | `Mail::TYPE_BOTH` | required | required | all |
| 4 | `Mail::TYPE_BOTH_AUTOMATIC_TEXT` | required | generated from the HTML | 9.x only |

**Ship both `<template>.html` and `<template>.txt`, always, and always an `en/` set.** The merchant controls
`PS_MAIL_TYPE`, and `en` is the last fallback for every language the module has no folder for. Each
language folder also needs the usual `index.php` stub → [[distribution-quality]].

### Placeholders that are always available `[core]`

Added by `send()` itself on all three (your own keys of the same name are overwritten):

| Placeholder | Value |
|---|---|
| `{shop_name}` | `PS_SHOP_NAME`, escaped with `Tools::safeOutput()` |
| `{shop_url}` | front page link in `$idLang` for `$idShop` |
| `{shop_logo}` | embedded image reference (`cid:`) of `PS_LOGO_MAIL`, else `PS_LOGO`; `''` when no logo file; 8.1/9.1 do not embed for text-only mail |
| `{my_account_url}`, `{guest_tracking_url}`, `{history_url}`, `{order_slip_url}` | page links |
| `{color}` | `PS_MAIL_COLOR` |

Anything else (`{firstname}`, `{lastname}`, `{email}`, `{order_name}` …) is provided by the caller, per
template. A placeholder nobody provides stays in the email as literal text.

### Filling placeholders

- Keys carry their braces: `'{firstname}'`. Replacement is plain string substitution, **no escaping** — put
  `Tools::safeOutput()` / `htmlspecialchars()` around anything a customer typed, or a name like
  `<img src=x>` lands in the merchant's mailbox as markup.
- The same value goes into the `.html` and the `.txt` part. For rich blocks follow core: provide two keys,
  `{items}` (HTML) and `{items_txt}` (plain) `[core: PaymentModule::validateOrder() sets '{products}' and
  '{products_txt}']`.
- Build HTML fragments with Smarty (`$this->context->smarty->fetch(...)` on a module template) rather than
  string concatenation; keep it table-based and inline-styled, mail clients ignore `<style>` blocks and
  external CSS inconsistently.
- Put no placeholders in the **subject**: 9.1 replaces placeholders in the two bodies only (`strtr` on the
  template text). Build the final subject string in PHP.
- URLs in an email must be absolute: `$this->context->link->getModuleLink(…)`, `getPageLink(…)` with the
  recipient's `$idLang` (and see "image links are http" in [[configuration-context]] for background jobs).

## Transport per version

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Library used by `Mail::send()` | SwiftMailer 6 (`Swift_Message`, `Swift_Mailer`) | SwiftMailer 6 | Symfony Mailer 6.4 (`Symfony\Component\Mime\Email`, `Symfony\Component\Mailer\Mailer`) |
| `swiftmailer/swiftmailer` shipped | yes | yes | **no** |
| `PS_MAIL_METHOD` = 1 | `Swift_SendmailTransport` | same | `SendmailTransport` |
| `PS_MAIL_METHOD` = 2 | `Swift_SmtpTransport(host, port, encryption)` | same | `EsmtpTransport(host, port, tls)` — `tls` is true for any `PS_MAIL_SMTP_ENCRYPTION` other than `off` |
| `PS_MAIL_METHOD` = 3 | return `true`, send nothing | same | same |
| DKIM (`PS_MAIL_DKIM_*`) | no | yes | yes |

Library versions from `composer.lock` at the three tags. PHP's `mail()` is not used by any of them
(method 1 is the sendmail binary).

What breaks in 9 when module code touches Swift classes:

- `new Swift_Message`, `Swift_Attachment::fromPath()`, `Swift_Image::fromPath()`, `Swift_Mailer`,
  `Swift_SmtpTransport` → "class not found" fatal.
- `public function hookActionMailAlterMessageBeforeSend(array $params)` with code such as
  `$params['message']->setBody(...)`, `->addPart()`, `->getHeaders()->addTextHeader()` in Swift style →
  "undefined method" on `Symfony\Component\Mime\Email`.
- A type-hinted helper `function decorate(Swift_Message $m)` → `TypeError`.

Safe pattern: use `Mail::send()` for everything it can do (it covers attachments, bcc, reply-to). If the
message object really must be touched, branch on its class:

```php
public function hookActionMailAlterMessageBeforeSend(array $params)
{
    $message = $params['message'];
    if ($message instanceof \Symfony\Component\Mime\Email) {          // 9.x
        $message->getHeaders()->addTextHeader('X-Mymod', '1');
    } elseif (is_a($message, 'Swift_Message')) {                      // 1.7.8 / 8.1
        $message->getHeaders()->addTextHeader('X-Mymod', '1');
    }
}
```

## Attachments and images

- Attachment from a file: `array('content' => file_get_contents($path), 'name' => basename($path),
  'mime' => 'application/pdf')`. Several: an array of those. The content is held in memory and base64-encoded —
  keep attachments small, send a download link for anything big.
- Core PDF as attachment (invoice): render with `(new PDF($order->getInvoicesCollection(),
  PDF::TEMPLATE_INVOICE, $this->context->smarty))->render(false)` — the pattern used by
  `OrderHistory::sendEmail()` on all three.
- Images: `Mail::send()` embeds only the shop logo. Reference other images by absolute `https://` URL
  (`_PS_BASE_URL_SSL_` / `Link`), never by `cid:` and never by a relative path. Many clients block remote
  images by default — the email must make sense without them.
- A module's layout assets for the theme system (below) are served from the module folder URL, not embedded.

## Hooks `[core: classes/Mail.php, src/Core/MailTemplate, src/Adapter/MailTemplate]`

All of these exist on 1.7.8, 8.1 and 9.1. Order of execution inside `send()` is top to bottom.

| Hook | Parameters | Can change | Notes |
|---|---|---|---|
| `actionEmailSendBefore` | by reference: `idLang`, `template`, `subject`, `templateVars`, `to`, `toName`, `from`, `fromName`, `fileAttachment`, `mode_smtp`, `templatePath`, `die`, `idShop`, `bcc`, `replyTo`; 9.1 adds `replyToName` | everything; **return `false` to cancel** | runs before the "mail disabled" check; a cancelled send makes `Mail::send()` return `true` |
| `sendMailAlterTemplateVars` | `template`, `template_vars` (by reference) | placeholders | runs before core adds `{shop_name}`, `{shop_url}` … — those are not in the array yet and overwrite yours |
| `actionEmailAddBeforeContent` | `template`, `template_html` (ref), `template_txt` (ref), `id_lang` | prepend text to both bodies | strings are empty at this point |
| `actionEmailAddAfterContent` | same | **the full template source**: append, or search/replace inside it | the place to inject a new `{placeholder}` into a core template |
| `actionGetExtraMailTemplateVars` | `template`, `template_vars` (copy, complete), `extra_template_vars` (ref), `id_lang` | add placeholders (merged last, so they win) | the place to give a value to a placeholder you injected |
| `actionMailAlterMessageBeforeSend` | `message` (ref) | headers, parts | object is `Swift_Message` on 1.7.8/8.1, `Symfony\Component\Mime\Email` on 9.1 |
| `actionListMailThemes` | `mailThemes` (`ThemeCollectionInterface`) | add/remove mail themes and layouts | theme system, generation time |
| `actionBuildMailLayoutVariables` | `mailLayout` (`LayoutInterface`), `mailLayoutVariables` (ref) | Twig variables of a layout | generation time |
| `actionGetMailLayoutTransformations` | `mailLayout`, `templateType` (`html`/`txt`), `layoutTransformations` (`TransformationCollectionInterface`) | add/remove transformations | generation time |

Not mail hooks although often listed with them: `actionGetAdminOrderButtons` (extra buttons on the
back-office order page, all three), `actionOrderHistoryAddAfter` / `actionOrderStatusPostUpdate`
(order state change — where a module *triggers* its own email).

Cancelling or redirecting a core email:

```php
public function hookActionEmailSendBefore(array $params)
{
    if ($params['template'] === 'order_conf' && $this->shouldReplace((int) $params['idShop'])) {
        return false;                       // core email not sent; send your own elsewhere
    }
    if ($params['template'] === 'contact') {
        $params['bcc'] = 'archive@example.com';   // by reference: this changes the real call
    }
    return true;
}
```

One module returning `false` cancels for everybody; the caller cannot tell (it gets `true`). Be narrow
(template + shop) and log what you cancel.

### Adding a placeholder to a core email (order confirmation etc.)

Templates are files the merchant can regenerate or translate, so do not ship edited copies of core
templates. Two cooperating hooks do it without touching files:

```php
public function hookActionEmailAddAfterContent(array $params)
{
    if ($params['template'] !== 'order_conf') {
        return;
    }
    $params['template_html'] = str_replace('</body>', '{mymod_block}</body>', $params['template_html']);
    $params['template_txt'] .= "\n{mymod_block_txt}\n";
}

public function hookActionGetExtraMailTemplateVars(array $params)
{
    if ($params['template'] !== 'order_conf') {
        return;
    }
    $params['extra_template_vars']['{mymod_block}'] = $this->renderMailBlock((int) $params['id_lang']);
    $params['extra_template_vars']['{mymod_block_txt}'] = $this->renderMailBlockTxt((int) $params['id_lang']);
}
```

- The hooks receive the template name and language but **not the order or customer**. Identify the entity
  from `$params['template_vars']` (`{order_name}`, `{id_order}` where the caller provided them) or from the
  context, which during `validateOrder()` holds the order's cart and customer.
- Anchoring on `</body>` or another structural tag is fragile across mail themes; test against both
  `classic` and `modern`, and fall back to appending when the anchor is not found.
- For data known when the order is created, payment modules have a simpler route: the `$extra_vars`
  argument of `validateOrder()` and the module property `$this->extra_mail_vars` (merged into order status
  emails for states whose `module_name` is the module) → [[payment-modules]].

## The mail theme (layout) system

Since 1.7.6 `[docs]`, core emails are *generated*: Twig layouts under `mails/themes/<theme>/` are rendered
per language into the static files `Mail::send()` reads. `Mail::send()` itself never renders Twig.

- Themes shipped: `classic` and `modern` (`PS_MAIL_THEME`, installer default `modern`). Each has
  `core/<template>.html.twig`, `modules/<module>/<template>.html.twig`, `components/` (base `layout.html.twig`,
  header, footer), `assets/` `[core tree: mails/themes/]`. The `modern` layouts in the release are compiled
  responsive HTML (MJML output); there are no MJML sources at runtime.
- Text in layouts is translated at generation time: `{{ 'New Order'|trans({}, 'Emails.Body', locale) }}`;
  runtime placeholders stay as literal `{firstname}`.
- Generation happens when a language is installed or its pack updated (`Language` class dispatches
  `GenerateThemeMailTemplatesCommand` with `PS_MAIL_THEME`), from Design → Email theme in the back office
  `[docs]`, or by console: `php bin/console prestashop:mail:generate <theme> <locale> [coreOutputFolder]
  [modulesOutputFolder] [--overwrite]` (same name and arguments on all three).
- Output: core layouts → `<coreOutputFolder>/<iso>/<name>.html|txt`; module layouts →
  `<modulesOutputFolder>/<module>/mails/<iso>/<name>.html|txt` `[core: MailTemplateGenerator]`. Existing
  files are kept unless overwrite is requested.

How a module plugs in (hook names and parameters verified on all three; usage pattern `[docs]`):

```php
public function hookActionListMailThemes(array $params)
{
    if (!isset($params['mailThemes'])) {
        return;
    }
    foreach ($params['mailThemes'] as $theme) {
        if (!in_array($theme->getName(), array('classic', 'modern'), true)) {
            continue;
        }
        $theme->getLayouts()->add(new \PrestaShop\PrestaShop\Core\MailTemplate\Layout\Layout(
            'mymod_request_received',                                              // template name
            '@Modules/' . $this->name . '/mails/layouts/request_' . $theme->getName() . '.html.twig',
            '',                                                                    // txt layout ('' = derive from html)
            $this->name                                                            // owner module
        ));
    }
}
```

- The layout path must be a **Twig name** (`@Modules/<module>/…`), not a filesystem path `[docs]`.
- Layouts extend `@MailThemes/<theme>/components/layout.html.twig`.
- `actionBuildMailLayoutVariables`: default variables are `languageIsRTL`, `languageDefaultFont`,
  `templateName`, `templateModuleName`, `locale` `[core: LayoutVariablesBuilder]`; add yours to
  `$params['mailLayoutVariables']` after checking `$params['mailLayout']->getModuleName()`.
- `actionGetMailLayoutTransformations`: core applies CSS inlining (skipped for the `modern` theme in 8.1 and 9.1),
  HTML→text and mail-variable transformations; add an object implementing `TransformationInterface`.
- Register the hooks in `install()`; they are plain hooks and cost nothing at send time.

### Static templates or generated layouts?

| | Static files in `mails/<iso>/` | Layouts via `actionListMailThemes` |
|---|---|---|
| Works without Symfony container / on every entry point | yes | generation needs the back office or console |
| New language installed later | falls back to default language, then `en` | generated automatically for that language |
| Matches the merchant's mail theme | no (your own design) | yes |
| Translation | one file set per language, or `en` only | catalogue (`Emails.Body` domain) |
| Effort / risk across 1.7.8–9.1 | lowest | Twig namespaces and theme internals differ between versions — test generation on each |

Default for a cross-version module: ship static `en` templates (plus the languages you really maintain),
optionally add layouts on top. A module that ships only layouts has **no template at all** until generation
has run for the language.

## Translating subjects

- The subject is the caller's job. Translate it into the **recipient's** language, not the context language:
  `$this->trans('…', array(), 'Modules.Mymod.Shop', Language::getLocaleById($idLang))`, or with the classic
  system `$this->l('…', false, $locale)` — both signatures carry a `$locale` argument on all three `[core:
  classes/module/Module.php]`.
- Core and native modules use the `Emails.Subject` domain (`[native]` ps_emailalerts:
  `$this->trans('New order : #%d - %s', [...], 'Emails.Subject', $locale)`); for a third-party module its own
  domain keeps the wording editable under the module's translations → [[translations]].
- `Mail::l()` (the `mails/<iso>/lang.php` mechanism) still exists but is the pre-1.7 system; do not build on it.
- No `<` or `>` in a subject (an order reference in angle brackets makes the send return `false`). Customer
  names in subjects need the same care.

## Order status emails `[core: classes/order/OrderHistory.php, classes/order/OrderState.php]`

`OrderHistory::addWithemail()` → `sendEmail()` sends when the new state has `send_email = 1` and a template
name for the **order's language**:

- Template name: `order_state_lang.template` (per language, `Validate::isTplName`, max 64 chars); subject:
  the state's `name` in the order language.
- Placeholders provided: `{lastname}`, `{firstname}`, `{id_order}`, `{order_name}`, `{followup}`,
  `{shipping_number}`, `{total_paid}`, plus `$template_vars` passed by the caller, plus — when the state's
  `module_name` names an installed module — that module's public `$extra_mail_vars` array.
- Attachments: invoice PDF when the state has `pdf_invoice`, delivery slip when `pdf_delivery`.
- The send uses **`_PS_MAIL_DIR_` as template path on all three** — i.e. it is resolved as a *core* template.

Where the template of a module-created order state must live:

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `themes/<theme>/mails/<iso>/` | found | found | found |
| `mails/<iso>/` (core folder) | found | found | found |
| `modules/<module>/mails/<iso>/` | **not found** | **not found** | found (last resort: `send()` scans every module folder) |

Cross-version consequence — a module that creates its own order state with an email must, on 1.7.8 and 8.1,
either:

1. copy its template files into `_PS_MAIL_DIR_ . '<iso>/'` at install (for every installed language, and
   again for languages installed later), and remove them at uninstall — invasive, and files in `mails/` can
   be overwritten when the merchant regenerates emails; or
2. **set `send_email = 0` on the state and send the email itself** from `actionOrderStatusPostUpdate` (or
   right after `OrderHistory::add()`), with `Mail::send(..., _PS_MODULE_DIR_ . $this->name . '/mails/')`.
   This behaves identically on the three versions and keeps the template in the module.

Option 2 is the safe default. With option 1 on 9.1 remember the scan is by template **name** across all
modules: prefix template names with the module name so another module's `payment_received` cannot be picked.

Other facts that bite:

- Create the state with a `name` **and** `template` for every language (`Language::getLanguages(false)`);
  a language without a row means "no email" for orders in that language — `sendEmail()` returns `true`.
- Store the new state id in `Configuration` and look it up by key; never by name. Reuse the existing state
  on reinstall instead of creating a duplicate → [[orders-cart-pricing]].
- `PaymentModule::validateOrder()` adds the first history row with `addWithemail(true, $extra_vars)` and
  then sends `order_conf` itself; an initial state with `send_email = 1` therefore produces two emails at
  checkout. `$extra_vars` reaches both (status email and `order_conf`).

## Merchant notification emails

- Recipient: `Configuration::get('PS_SHOP_EMAIL')` by default, plus a module setting for extra addresses
  (validated with `Validate::isEmail` when saved). `[native]` ps_emailalerts keeps its own recipient list
  and loops: one `Mail::Send()` per address, not an array `$to` — do the same, it also keeps the merchant
  addresses hidden from each other and gives one `ps_mail` row and one result per recipient.
- Language: the merchant's, not the customer's — default to `(int) Configuration::get('PS_LANG_DEFAULT')`.
  `[native]` ps_emailalerts picks the employee language when the recipient matches an employee.
- From stays the shop address; put the customer in **Reply-To** so the merchant can answer directly
  (`[native]` contactform passes the customer's address as the 15th argument).
- A back-office link in such an email cannot come from `Link::getAdminLink()` when the code runs in the
  front office (it returns `''`) → [[configuration-context]].

## Logging

- `PS_LOG_EMAILS` (installer default `1`): after a successful send one row per recipient (to, cc, bcc) in
  `ps_mail`: `recipient` (255), `template` (62), `subject` (255), `id_lang`, `date_add`. No body, no status.
  Visible under Advanced parameters → E-mail. `Mail::eraseLog($id)` / `Mail::eraseAllLogs()` exist on all three.
- Failures are in `ps_log` (see above), not in `ps_mail`.
- For a module that must prove delivery attempts (queues, reminders) keep its own log table with the
  business key (order, customer), the template, the result and the error text.

## Testing locally

- A containerised development shop normally has no sendmail binary, so with `PS_MAIL_METHOD = 1` sends fail
  with a logged transport error (not verified per image). Point the shop at an SMTP catcher (Mailpit, MailHog — any container that accepts SMTP and shows a
  web inbox) on the same Docker network:

```sql
UPDATE ps_configuration SET value = '2'       WHERE name = 'PS_MAIL_METHOD';
UPDATE ps_configuration SET value = 'mailpit' WHERE name = 'PS_MAIL_SERVER';          -- service name
UPDATE ps_configuration SET value = '1025'    WHERE name = 'PS_MAIL_SMTP_PORT';       -- catcher's SMTP port
UPDATE ps_configuration SET value = 'off'     WHERE name = 'PS_MAIL_SMTP_ENCRYPTION';
UPDATE ps_configuration SET value = ''        WHERE name IN ('PS_MAIL_USER', 'PS_MAIL_PASSWD');
```

  (adapt the table prefix; these are exactly the keys `Mail::send()` reads). The test images document no
  mail-related environment variable `[docs: image README]`, so this is a post-install step.
- `PS_MAIL_METHOD` values: `1` sendmail binary, `2` SMTP, `3` never send (`Mail::METHOD_DISABLE`) — with `3`
  every `Mail::send()` returns `true`, which makes it the right setting for test suites that must not send
  but useless for asserting on content.
- Assert on content through the catcher's HTTP API, or — without a catcher — hook
  `actionEmailSendBefore` in a test helper module, record the parameters and return `false`.
- Test matrix worth running once per template: `PS_MAIL_TYPE` 1, 2 and 3; a customer whose language has no
  template folder; a shop with a logo and without; debug mode on (to see the `die()` behaviour) and off.
- `Mail::sendMailTest()` is what the back-office "send a test email" button calls (returns `true` or the
  error string); its parameter list grew DKIM arguments in 8.

## Deliverability basics

- **From must be an address of the shop's own domain** (`PS_SHOP_EMAIL`). Sending "from" the customer's
  address fails SPF/DMARC at most providers; use Reply-To for the customer.
- Do not override `$from` with a module setting unless the merchant understands it needs SPF/DKIM for that
  domain. 8.1+ can DKIM-sign (`PS_MAIL_DKIM_ENABLE`, `_DOMAIN`, `_SELECTOR`, `_KEY`).
- A `text` part improves spam scoring — one more reason to ship `.txt`.
- Addresses are converted to punycode by core (`Mail::toPunycode`); do not pre-encode.

## Bulk and delayed sending

- `Mail::send()` opens a new transport (SMTP connection) **per call** `[core]`. Sending hundreds of emails in
  one web request hits the host's rate limit and the PHP time limit.
- Queue instead: a module table (`id`, recipient, `id_lang`, `id_shop`, template, JSON vars, attempts,
  `next_attempt_at`, status, last error) filled by the hook, drained by a cron entry in small batches (20–50
  per run) with retry and back-off → [[cron-cli-integrations]].
- Draining from cron means a background context: set language/shop explicitly per row, pass `$idShop`, and
  build links with an explicit `$idLang`.
- Marketing/bulk mail needs consent and an unsubscribe link → [[security]] / GDPR notes in
  [[merchant-expectations]].

---

## Traps

- **`$templatePath` is not where the file is read from.** It only yields a module name; the directory is
  rebuilt from theme and module folders. Pointing it at `var/`, an upload folder or a temp directory does
  nothing. And if the path does not contain `<physical_uri>modules/<name>/` (shop served under a URL prefix
  that is not part of the filesystem path), the template is treated as a core one and not found on 1.7.8/8.1.
- **A theme override with only the `.html` file breaks the email.** The theme directory wins because one of
  the two files exists; with `PS_MAIL_TYPE = 3` the missing `.txt` then fails the language and the send
  falls to the next language (or to `false`). Overrides must be complete pairs.
- **Dev-mode `die()`** on validation failures (see return table) — a `Mail::send()` inside an AJAX endpoint
  answers a bare 500 with a plain-text message.
- **`Mail::send()` returns `true` when mail is disabled or cancelled by another module.**
- **With mail disabled (`PS_MAIL_METHOD = 3`) only `actionEmailSendBefore` still fires**; every later hook is
  skipped, so a module that relies on `actionGetExtraMailTemplateVars` for side effects does nothing.
- **`sendMailAlterTemplateVars` cannot override `{shop_name}`/`{shop_url}`/`{color}`** — core sets them after
  the hook. Use `actionGetExtraMailTemplateVars` (merged last).
- **1.7.8 always prefixes the subject with `[Shop name]`**; 8.1/9.1 only with `PS_MAIL_SUBJECT_PREFIX`. Do not
  add your own prefix.
- **Subject or recipient name with `<`, `>` (and `{`, `}` for names)**: subject → send fails; name → name
  dropped. Strip them from customer-provided text before building the subject.
- **Order-state template in the module folder** works on 9.1 and silently sends nothing on 1.7.8/8.1
  (logged as "template is missing"). See the options above.
- **`$idLang` does not translate your variables.** Core switches only the template folder. Product names,
  state names and dates inside `$templateVars` must be loaded in that language by the caller.
- **Background sends use the wrong language/shop unless told**: pass `$idLang` and `$idShop` explicitly;
  `$idShop = null` means "context shop", which in CLI is the default shop.
- **`{shop_logo}` is a `cid:` reference, not a URL** — it only works inside `<img src="{shop_logo}">` of the
  HTML part produced by `Mail::send()`; reusing the rendered HTML elsewhere (preview page, PDF) shows a
  broken image.
- **Attachment arrays with a wrong key name** (`'filename'` instead of `'name'`) are skipped without error.
- **Each failed language candidate writes a log line** ("template is missing") even when a later candidate
  succeeds — a module shipping only `en` fills `ps_log` once per missing language file; not an error.
- **Swift-specific code** in `actionMailAlterMessageBeforeSend` is the usual 8→9 mail fatal → branch on class.

## Tips and tricks

- Name templates `<module>_<purpose>`: unique across modules (9.1 scans all module folders for core-path
  lookups) and recognisable in the `ps_mail` log (62 characters are kept).
- Let merchants customise without touching the module: document that
  `themes/<theme>/modules/<module>/mails/<iso>/<template>.html|txt` overrides the shipped files (both files).
- A "preview" action in the module configuration that sends the template to the logged-in employee's address
  with sample variables finds 90 % of template mistakes before a customer does.
- To find out why nothing arrives, check in this order: `PS_MAIL_METHOD` (3 = off), `ps_log` for
  "template is missing" / transport errors, `ps_mail` for a row (row present = handed to the transport),
  then the SMTP side.
- For tests, `actionEmailSendBefore` gives you the complete call (template, vars, recipients) before any
  transport is involved — assert there instead of parsing MIME.
- Keep `.txt` templates genuinely plain: core runs them through `strip_tags(html_entity_decode(...))`, so
  HTML you leave in is removed, and entities are decoded.
- When a module needs the same block in several emails, render it once per language and cache it for the
  request; `actionGetExtraMailTemplateVars` fires for every email sent in that request.
- Use `Mail::TYPE_*` and `Mail::METHOD_SMTP` / `Mail::METHOD_DISABLE` constants in code instead of bare
  numbers (`TYPE_BOTH_AUTOMATIC_TEXT` only exists in 9 — compare against `4` if you must detect it).

## Sources

- https://devdocs.prestashop-project.org/9/modules/concepts/mail-templates/ — mail themes introduced in 1.7.6; list of module tutorials — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/mail-templates/add-a-layout-from-module/ — `hookActionListMailThemes` usage, `Layout` arguments, `@Modules/…` Twig path requirement, generation on language install / back office — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/development/components/console/ — `prestashop:mail:generate` listed among console commands — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4): `composer.lock` (swiftmailer 6.3.0 on 1.7.8/8.1, absent on 9.1; symfony/mailer 6.4 on 9.1), `install-dev/data/xml/configuration.xml` (defaults of `PS_MAIL_TYPE`, `PS_MAIL_METHOD`, `PS_LOG_EMAILS`, `PS_MAIL_SUBJECT_PREFIX`, `PS_MAIL_THEME`), `install-dev/data/db_structure.sql` (`mail` table) — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/prestashop-flashlight/main/README.md — no mail-related environment variables documented — accessed 2026-12-23
- Core files read: `classes/Mail.php`, `classes/Tools.php` (`dieOrLog`), `classes/Validate.php`, `classes/order/OrderHistory.php`, `classes/order/OrderState.php`, `classes/PaymentModule.php`, `classes/Language.php`, `classes/PrestaShopLogger.php`, `src/Core/MailTemplate/**`, `src/Adapter/MailTemplate/**`, `src/Core/Email/MailOption.php`, `src/PrestaShopBundle/Command/GenerateMailTemplatesCommand.php`, `mails/themes/**`; native modules read: ps_emailalerts, contactform

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
