# Translations — module strings on 1.7.8, 8.1 and 9.1

Answers which translation API a module may call where, how the core resolves and escapes a string on
each version, how keys/domains/files must be named so the back office finds them, and how to ship
translated install-time data. Siblings: [[back-office]], [[front-office]], [[theme-integration]],
[[mail]], [[symfony-modern]], [[objectmodel-db]], [[module-lifecycle]].

## 1. Two systems, both alive on all three versions

| | Classic ("legacy") | New (Symfony translator) |
|---|---|---|
| PHP call | `$this->l('Text')`, `$this->l('Text', 'filebasename')` | `$this->trans('Text', [], 'Modules.Mymodule.Admin')` |
| Smarty | `{l s='Text' mod='mymodule'}` | `{l s='Text' d='Modules.Mymodule.Shop'}` |
| Twig | — | `{{ 'Text'\|trans({}, 'Modules.Mymodule.Admin') }}` |
| Shipped file | `modules/<m>/translations/<iso>.php` (`$_MODULE['<key>'] = '…'`) | `modules/<m>/translations/<locale>/Modules<Name><Part>.<locale>.xlf` |
| Merchant customisations stored in | the same php file (rewritten by the back office) | table `translation` (`id_lang`, `key`, `translation`, `domain`, `theme`) |
| Key | `<{module}theme>source_md5` | source string + domain |
| Works in Symfony controllers / Twig | no `[docs]` | yes |

| API | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Module::l($string, $specific = false, $locale = null)` (public) | yes | yes | yes |
| `Module::trans($id, array $parameters = [], $domain = null, $locale = null)` (**protected**) | yes | yes | yes |
| `Module::getTranslator()` (public) | yes | yes | yes |
| `ModuleFrontController::l($string, $specific = false, …)` (protected, forwards to `$this->module->l()`) | yes | yes | yes |
| `Controller::trans()` (protected; front and admin controllers) | yes | yes | yes |
| `AdminController::l()` | yes | deprecated | **removed** |
| `ModuleAdminController::l()` | inherited | own override | **removed** |
| `Helper::l()` | yes | yes | **removed** |
| `Translate::getAdminTranslation()` | yes | deprecated shim | **removed** |
| `Translate::getModuleTranslation()` | yes | yes | yes |
| `Mail::l()` (core mail dictionary only, never module files) | yes | yes | yes |
| Module XLF files loaded by core | yes | yes | yes |
| Console `prestashop:translation:export-module <module> [locale]` | no | no | yes |

`[core]` `classes/module/Module.php`, `classes/Translate.php`, `classes/controller/*.php`,
`classes/helper/Helper.php`, `src/PrestaShopBundle/Translation/TranslatorLanguageLoader.php`,
`src/PrestaShopBundle/Command/ExportModuleTranslationsCommand.php` (9.1).

## 2. How the core resolves a string at run time

There is **no per-module switch**. Each call site picks its own path; `isUsingNewTranslationSystem()`
only steers the back-office translation UI (section 9).

### `l()` and `{l … mod=}` — classic path (`Translate::getModuleTranslation()`, same on all three)

1. Language: `$locale` argument if given, else the context language. Dictionaries are loaded once per
   module and ISO code per request, in this order, later files overriding earlier keys:
   `modules/<m>/translations/<iso>.php`, `modules/<m>/<iso>.php`,
   `themes/<theme>/modules/<m>/translations/<iso>.php`, `themes/<theme>/modules/<m>/<iso>.php`.
2. Key: `strtolower('<{' . $module . '}' . $theme . '>' . $source) . '_' . md5($string)` where
   `$string` is the source with every apostrophe normalised to `\'`. Two keys are tried per lookup:
   theme name first, then the literal `prestashop`. `$source` is the `$specific` argument, or the
   module name when omitted; in Smarty it is the basename of the template file that contains the tag.
   If `$source` ends with lowercase `controller`, the key without that suffix is tried first.
3. Not found ⇒ the source string. Then placeholders (section 5), then escaping (section 4).
4. If the result is still identical to the source, a last attempt is made with the Symfony translator
   in the default (`messages`) domain — never in a `Modules.*` domain.

### `trans()` — new path with a bridge to the classic files (`PrestaShopTranslatorTrait`)

1. If the domain starts with `Modules.` and the loaded catalogue has **no** entry for this source in
   this domain, the translator calls the classic lookup instead: module = lowercase second domain part,
   source = lowercase third part (or the module name when there is no third part), no escaping.
   `$this->trans('Save', [], 'Modules.Mymodule.Admin')` therefore reads
   `$_MODULE['<{mymodule}prestashop>admin_<md5>']` from `translations/<iso>.php`.
2. Otherwise the Symfony catalogue answers (XLF files + database rows), with the usual locale fallback.
3. Nothing anywhere ⇒ the source string, silently. A typo in the domain is never reported.

| Detail of the bridge | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Catalogue consulted for the "has entry" test | current locale | current locale | the `$locale` argument |
| Extra condition | translation equals the source | — | — |

The bridge finds the dictionary only when the lowercase second domain part **equals the module folder
name**. For `my_module` or `ps_foo` the domain is `Modules.Mymodule.*` / `Modules.Foo.*`, the bridge
looks for a module called `mymodule` / `foo`, finds nothing and returns the source.

### Smarty `{l}`

| Tag | Front office | Back office |
|---|---|---|
| `{l s='…' mod='m'}` | classic path, source = template basename; ignored when `d` is also present | same |
| `{l s='…' d='Domain'}` | `translator->trans($s, $sprintf, $d)`; `sprintf` must be an array; `tags` unsupported (exception in dev mode) | same call, then escaped (section 4) |
| `{l s='…'}` with neither | obsolete global `$_LANG` lookup — in practice the source string, escaped | translator call without domain (core `messages` strings) |

`[core]` `config/smartyfront.config.inc.php`, `config/smartyadmin.config.inc.php`.

## 3. Classic system — rules that decide whether a string is found

### File

```php
<?php
global $_MODULE;
$_MODULE = array();
$_MODULE['<{mymodule}prestashop>mymodule_d3b07384d113edec49eaa6238ad5ff00'] = 'Pengaturan';
$_MODULE['<{mymodule}prestashop>adminmymoduleitems_c9cc8cce247e49bae79f15173ce97354'] = 'Simpan';
$_MODULE['<{mymodule}prestashop>display_home_4351cfebe4b61d8aa5efa1d020710005'] = 'Lihat';
```

`<iso>` is the two-letter language ISO code (`id.php`, `fr.php`), not the locale. The docs say the file
"shouldn't be modified manually" `[docs]`; in practice hand-written files work as long as the key
formula is respected, but the back office rewrites the whole file on save (see traps).

### What the back-office parser extracts (legacy screen, identical regexes on all three)

- PHP: `/->l\(\s*(\')(.*[^\\])\'(\s*,\s*?\'(.+)\')?(\s*,\s*?(.+))?\s*\)/Ums` — any `->l(` call whose
  first argument is a **single-quoted literal**. `$this->l("double")`, `$this->l($var)`,
  `$this->l('a' . $b)`, `self::l('x')` and `Translate::getModuleTranslation(…)` are invisible.
- Smarty: `/\{l\s*s=([\'\"])(.*[^\\])\1.*\s+mod=\'<module>\'.*\}/U` — `mod` must be written with
  **single quotes**, equal the module's technical name, and sit on the same line as `s=`.
- Scanned: every `.php` and `.tpl` under the module, recursively, except directories named `img`,
  `js`, `mails`, `override`, dot-directories and files named `<iso>.php`. `vendor/` **is** scanned.
  A file containing the text `IGNORE_THIS_FILE_FOR_TRANSLATION` is skipped.
- The key the parser writes always uses the **basename of the file in which the literal was found**
  (lowercased, extension removed). The second argument of `l()` is ignored by the parser.

Consequence — the `$specific` rule: at run time the source part of the key is `$specific` (or the
module name). The two agree only if

| Call site | Correct call |
|---|---|
| Main module file `mymodule.php` | `$this->l('Text')` |
| `controllers/front/validation.php` | `$this->l('Text', 'validation')` or `$this->module->l('Text', 'validation')` |
| `controllers/admin/AdminMymoduleItemsController.php` | `$this->module->l('Text', 'AdminMymoduleItemsController')` |
| `controllers/admin/AdminMymoduleItems.php` | `$this->module->l('Text', 'AdminMymoduleItems')` |
| `classes/Exporter.php`, `src/Service/Exporter.php` | `$module->l('Text', 'Exporter')` |
| `views/templates/hook/display_home.tpl` | `{l s='Text' mod='mymodule'}` (source `display_home` is automatic) |

The comparison is case-insensitive (the whole key is lowercased). Forgetting `$specific` in a front
controller is the classic bug: `ModuleFrontController::l('Text')` looks up `mymodule_<md5>` while the
parser stored `validation_<md5>`.

## 4. Escaping — what each API returns

| API | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Module::l()`, `ModuleFrontController::l()`, `{l … mod=}` | HTML-escaped: `htmlspecialchars(ENT_COMPAT)` — `& < > "` encoded, `'` kept; with `js=1` in Smarty: `addslashes` instead | same | same |
| `Module::trans()`, `Controller::trans()` — catalogue hit | translation escaped (`ENT_NOQUOTES`) **before** placeholders are inserted; placeholder values stay raw | whole result escaped (`ENT_NOQUOTES`), placeholder values included | **raw** |
| `Module::trans()`, `Controller::trans()` — classic-file hit or no translation (`Modules.*` domain) | raw | escaped (`ENT_NOQUOTES`) | raw |
| `$this->getTranslator()->trans()` / `Context::getContext()->getTranslator()->trans()` | raw | raw | raw |
| `{l … d=}` in front templates | raw | raw | raw |
| `{l … d=}` in admin templates | escaped `ENT_NOQUOTES`; raw with `html=1`; `addslashes` with `js=1`/`slashes=1` | escaped `ENT_COMPAT`; raw with `html=1` or `js=1`; `addslashes` with `js=1`/`slashes=1` | as 8.1 |
| Twig `\|trans` | Twig auto-escaping | same | same |

- 8.1 accepts `'_raw' => true` in `$parameters` to skip escaping (deprecated there). 1.7.8 and 9.1 do
  not know the key: it is treated as a normal placeholder (`vsprintf` gets one argument too many at
  position 0, or the substring `_raw` is replaced). Do not use it in shared code.
- The docs for 9.0 state it plainly: "the function `trans()` does not escape anymore strings" `[docs]`.
- `l()` output is ready for HTML but **wrong for anything else**: e-mail subjects, JSON, CSV, logs,
  `Tab` names, `Configuration` values, `displayName` shown by a UI that escapes again (`&amp;amp;`).

## 5. Placeholders

- New system: `%name%` style (`['%name%' => $value]`, replaced with `strtr`) or `sprintf` style (`%s`,
  `%d`, `%1$s`, positional array, `vsprintf`). The style is detected on the **source** string: sprintf
  only if a sprintf token is present and no `%word%` token is.
- Classic `l()` has no parameter argument: `sprintf($this->l('%d items imported'), $count)`.
  `{l s='%d items' sprintf=[$count] mod='mymodule'}` works in Smarty; with `d=` the `sprintf` value must
  be an array. Always pass arrays: the classic path calls `count($sprintf)`, which is a `TypeError` for
  a scalar on PHP 8.
- A literal percent sign in a parametrised string: with named placeholders write it plainly
  (`'%rate% % off'`); with sprintf placeholders double it (`'%d%% off'`). `'Get 50% off %s'` is parsed as
  sprintf and `% o` is a valid conversion — wrong output or a `ValueError`.
- Never put HTML in the translatable text. Pass tags as placeholders:
  `sprintf($this->l('Read the %sdocumentation%s'), '<a href="…">', '</a>')` — the text is escaped, the
  tags are not. In Smarty with `mod=`, `tags=['<strong>']` and `[1]text[/1]` in the string do the same;
  `tags` is rejected with `d=`.

## 6. New system — domains, files, loading

- Domain: `Modules.<Name>.<Part>`. `<Name>` = module technical name lowercased, a leading `ps_` removed,
  underscores removed, first letter uppercased (`my_module` → `Mymodule`, `ps_emailalerts` →
  `Emailalerts`). `<Part>` is free but must start with an uppercase letter; the convention is `Admin`
  and `Shop` `[docs]`. Rule implemented by `DomainHelper::buildModuleBaseDomain()` of
  `prestashop/translationtools-bundle` (vendor code, not in the inspected trees; corroborated by the
  XLF file names of native modules: `ModulesCheckoutPscheckout…` for ps_checkout,
  `ModulesPsshippingAdmin…` for psshipping).
- File: `modules/<m>/translations/<locale>/<DomainWithoutDots>.<locale>.xlf`, e.g.
  `translations/id-ID/ModulesMymoduleAdmin.id-ID.xlf`. The loader only takes files matching
  `#^Modules<Name>[A-Z][\w.-]+\.<locale>\.xlf$#` — a wrong `<Name>`, a lowercase `<Part>` or a missing
  `<Part>` means the file is ignored without any message. `<locale>` is the language's `locale` field
  (`id-ID`, `fr-FR`), not the ISO code. Module XLF files are supported from 1.7.8 `[docs]`.
- Format (XLIFF 1.2; the lookup key is the `<source>` text, the `id` attribute is conventional):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<xliff xmlns="urn:oasis:names:tc:xliff:document:1.2" version="1.2">
  <file original="modules/mymodule/mymodule.php" source-language="en-US" target-language="id-ID" datatype="plaintext">
    <body>
      <trans-unit id="2d0a8f4f6a0d1f3b0e9d1f6b7f3c1a55">
        <source>Settings saved</source>
        <target>Pengaturan disimpan</target>
      </trans-unit>
    </body>
  </file>
</xliff>
```

- Loading order for one locale (`TranslatorLanguageLoader::loadLanguage()`): core XLF directory
  (`app/Resources/translations` on 1.7.8, `translations/` on 8.1 and 9.1), then the theme's
  `translations/`, then each module's `translations/<locale>/`; for every XLF domain a database
  resource of the same domain is added after the file, so merchant customisations win over shipped
  files.

| Loader detail | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Modules whose XLF files are loaded | active modules | active modules | modules present on disk |
| Back-office translator | container service `translator` | same | `Symfony\Contracts\Translation\TranslatorInterface` service (`translator` no longer public `[docs]`) |
| Front-office translator | built by `Context::getTranslatorFromLocale()`, cached under the cache directory `translations/` | same | same |

- The catalogue is **cached** (cache dir `translations/`, built without freshness checks). New or
  edited XLF files are ignored until the cache is cleared; saving a translation in the back office
  clears it for you.
- On 1.7.8/8.1 a module's XLF files are not loaded while the module is not active — including during
  its own `install()`. See section 8.

`[core]` `src/PrestaShopBundle/Translation/TranslatorLanguageLoader.php`,
`src/PrestaShopBundle/Translation/Loader/SqlTranslationLoader.php`,
`src/PrestaShopBundle/Translation/PrestaShopTranslatorTrait.php`, `classes/Context.php`.

## 7. How to translate in each place

| Place | Safe on all three | Notes |
|---|---|---|
| Module main class | `$this->l('Text')` or `$this->trans('Text', [], 'Modules.Mymodule.Admin')` | `trans()` is protected: callable from the class itself only |
| Other classes of the module | `$module->l('Text', 'FileBasename')` or `$module->getTranslator()->trans('Text', [], 'Modules.Mymodule.Admin')` | `getTranslator()` is public; its output is raw on all three |
| `ModuleFrontController` | `$this->l('Text', 'filebasename')`, `$this->module->l('Text', 'filebasename')` or `$this->trans('Text', [], 'Modules.Mymodule.Shop')` | `$this->trans()` here is escaped on 1.7.8/8.1, raw on 9.1 |
| `ModuleAdminController` | `$this->module->l('Text', 'AdminFooController')` or `$this->trans('Text', [], 'Modules.Mymodule.Admin')` | **never `$this->l()`** — fatal on 9.1 |
| Admin `HelperForm`/`HelperList` definitions | same as the class that builds them | labels are printed unescaped by the helper templates — an escaped `l()` result is what you want there |
| Smarty templates (front, hook, admin) | `{l s='Text' mod='mymodule'}` or `{l s='Text' d='Modules.Mymodule.Shop'}` | keep one style per module |
| Symfony controller of the module | 1.7.8/8.1/9.1: `FrameworkBundleAdminController::trans($key, $domain, array $parameters = [])` (deprecated in 9); 9 only: `PrestaShopAdminController::trans($id, array $parameters = [], ?string $domain = null, ?string $locale = null)` | argument order differs from `Module::trans()`; classic `l()` is not available `[docs]` |
| Symfony form type | `TranslatorAwareType::trans($key, $domain, $parameters = [])` (all three) | [[symfony-modern]] |
| Services | inject the translator service; or `Context::getContext()->getTranslator()` in legacy-style code | raw output |
| Twig | `{{ 'Text'\|trans({}, 'Modules.Mymodule.Admin') }}` | new system only |
| JavaScript | translate in PHP and pass down: `Media::addJsDef(['mymoduleI18n' => ['confirm' => $this->getTranslator()->trans('Delete?', [], 'Modules.Mymodule.Admin')]])`, or `data-*` attributes rendered by the template | use raw strings (JSON-encoded by `addJsDef`); the Smarty block `{addJsDefL}` is registered for admin templates only |
| E-mail subject | translate **before** `Mail::send()`, in the recipient's language, with a raw API and an explicit `$locale` | `Mail::l()` reads only the core `mails/<iso>/lang.php` |
| E-mail body | one static template pair per language: `modules/<m>/mails/<iso>/<name>.html` and `.txt` | read with `file_get_contents`; `{l}` is not evaluated; lookup order recipient ISO → shop default ISO → `en` — always ship `en` ([[mail]]) |
| Tab (menu) names | data, written at install (section 8) | |
| CLI / cron | set the language first (`Context::getContext()->language = new Language($id)`), then a raw API; or pass `$locale` | without a context language there is nothing to translate into |

## 8. Install-time data in every language

Rows written at install (order-state names, tab names, CMS-like content, multilang `Configuration`
defaults) are **data**: they are stored per `id_lang`, never re-translated by the core, and editable by
the merchant afterwards. Do not rely on the translator while installing:

- on 1.7.8/8.1 the module's XLF files are not loaded while it is inactive;
- the classic dictionaries work with an explicit locale (`$this->l('Text', false, $lang['locale'])`),
  but the result is HTML-escaped;
- 1.7.8/8.1 decide "catalogue has no entry → use classic file" with the **current** locale even when
  you pass another one.

The robust pattern is a static map keyed by ISO code with an `en` fallback `[native]` ps_cashondelivery:

```php
private function namesByLanguage(array $byIso)
{
    $names = [];
    foreach (Language::getLanguages(false) as $lang) {
        $iso = (string) $lang['iso_code'];
        $names[(int) $lang['id_lang']] = isset($byIso[$iso]) ? $byIso[$iso] : $byIso['en'];
    }

    return $names;
}

// order state
$state = new OrderState();
$state->name = $this->namesByLanguage(['en' => 'Awaiting bank transfer', 'id' => 'Menunggu transfer bank']);
// multilang configuration default
Configuration::updateValue('MYMOD_TITLE', $this->namesByLanguage(['en' => 'Hello', 'id' => 'Halo']));
```

- Tabs declared through the `$tabs` property accept the same idea natively: `'name' => ['en-US' => …,
  'id-ID' => …]` (keys may be locale, `language_code` or ISO code; other languages take the first
  entry). Tabs carrying `wording` + `wording_domain` are translated through the catalogue by the core
  (`TabTranslator`, and on 9 by the menu builder) — details in [[back-office]].
- Iterate over `Language::getLanguages(false)` (all installed languages, active or not): a language
  activated later must already have its rows.
- A language **installed later** gets its rows by copy: `Language::loadUpdateSQL()` duplicates, for
  every `*_lang` table, the rows of the default language (all three versions). Your `_lang` tables are
  included automatically; the copied text is the default-language text until someone translates it.
- In an upgrade script that adds a multilang row, fill every language again — do not assume the
  language set of install day.

## 9. Multilang ObjectModel fields

- Declare `'lang' => true` in `$definition['fields']` and `'multilang' => true` in the definition; the
  property is then an array `[id_lang => value]` when the object is loaded without `$id_lang`, a scalar
  when loaded with one.
- On save, a **required** lang field that is empty for some language is filled from the default
  language (`PS_LANG_DEFAULT`) value; the default-language value itself must be present or validation
  fails (`ObjectModel::validateFieldsLang()` / `formatFields()`, all three). Optional lang fields stay
  empty — fall back yourself when reading.
- `AdminController::copyFromPost()` expects inputs named `<field>_<id_lang>` (what `HelperForm` emits
  for `'lang' => true`). Schema and queries: [[objectmodel-db]].

## 10. What the back-office "Translations" page finds

`TranslationRouteFinder` (all three) chooses the screen per module with
`$module->isUsingNewTranslationSystem()`: true when the catalogue of the **current back-office
language** contains at least one domain whose normalised name starts with `Modules<Name>`
(a plain prefix test on the string).

| Module state | Screen | What is listed | Where a save goes |
|---|---|---|---|
| No `Modules<Name>*` domain known (only php dictionaries, or nothing) | legacy `AdminTranslations&type=modules&module=<m>&lang=<iso>` (legacy controller still shipped on all three) | literals found by the regexes of section 3 | `translations/<iso>.php` of the module (or of the theme when a theme is selected) — whole file rewritten |
| Has XLF files or database rows in that domain | Symfony translation interface | strings extracted from the module's PHP, Smarty and Twig sources, grouped by domain; shipped XLF as "file" translations, with the legacy php files consulted as a last resort | database table `translation` |

Consequences (from reading the source; the UI itself was not exercised):
- `trans()` calls are invisible on the legacy screen; `l()` calls of a module that also ships XLF are
  shown in the new interface, but a translation saved there lands in the database under a `Modules…`
  domain, which the classic `l()` path never queries (its only fallback is the `messages` domain).
  **Mixing both systems in one module leaves part of the strings untranslatable by the merchant.**
- The prefix test makes module `foo` "use the new system" as soon as module `foobar` ships XLF files.
- A module may override `isUsingNewTranslationSystem()` (public) to force the answer; native modules do
  (`return true;`).
- Extraction only sees literal strings and literal domains `[docs]`; `$this->trans($text, [], $domain)`
  with variables is not extracted.

`[core]` `src/Adapter/Translations/TranslationRouteFinder.php`,
`controllers/admin/AdminTranslationsController.php`, `classes/Link.php` (9.1 keeps
`AdminTranslations` + `type=modules` + `module` on the legacy controller),
`src/PrestaShopBundle/Controller/Admin/Improve/ModuleController.php` (9.1 "Translate" links).

## 11. Precedence summary

| Path | Order (last wins unless stated) |
|---|---|
| Classic | module `translations/<iso>.php` → module `<iso>.php` → theme `modules/<m>/translations/<iso>.php` → theme `modules/<m>/<iso>.php`; at lookup the theme-named key beats the `prestashop` key |
| New | shipped XLF of the domain → database rows of the same domain (merchant edits win); a missing locale falls back to the translator's fallback locale, then to the source string |
| `trans()` with a `Modules.*` domain | catalogue entry if any; otherwise classic dictionaries with source = third domain part |
| `l()` | classic dictionaries; otherwise the `messages` domain of the catalogue; otherwise the source |

A theme can therefore override classic module translations by shipping
`themes/<theme>/modules/<m>/translations/<iso>.php`; module template overrides in the theme keep the
same template basename, so their `{l … mod=}` strings resolve with the module's keys.

## 12. What changed in 8.x and 9.x

| Change | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Module::trans()` / `Controller::trans()` escaping | via internal `legacy` parameter | explicit `htmlspecialchars`, `_raw` opt-out | none |
| `legacy` parameter of the translator | honoured (`htmlspecialchars`/`addslashes`) | ignored with a deprecation | not known (treated as a placeholder) |
| `AdminController::l()`, `Helper::l()`, `Translate::getAdminTranslation()` | present | deprecated | removed |
| Generic `$_LANGADM` fallback inside `getModuleTranslation()` | yes | yes | removed |
| `Translate::smartyPostProcessTranslation()` | yes | yes | renamed `postProcessTranslation()` |
| Core XLF directory | `app/Resources/translations` | `translations/` | `translations/` |
| XLF of inactive (but present) modules loaded | no | no | yes |
| Console export of a module catalogue | — | — | `prestashop:translation:export-module` (`--auto-install` writes into the module) |
| Tab `name` max length | 64 | 64 | 128 |

## Recommended set-up for one code base on 1.7.8–9.1

Pick **one** system per module and stay inside what behaves identically:

- *Classic only* (smallest surface, works for any module name): `l()` with the `$specific` rule
  everywhere, `{l … mod=}` in templates, php dictionaries shipped; never `$this->l()` inside admin
  controllers/helpers (use `$this->module->l()`). Costs: output is always HTML-escaped; not usable in
  Symfony controllers/Twig.
- *New only* (needed as soon as the module has Symfony pages or Twig): literal domains
  `Modules.<Name>.Admin|Shop`, XLF files per locale, `{l … d=}` in Smarty. Call the translator through
  one helper so escaping is the same on all three:

```php
/** Raw (unescaped) translation on 1.7.8, 8.1 and 9.1. Escape at the point of output. */
public function t($text, array $params = [], $part = 'Admin', $locale = null)
{
    return $this->getTranslator()->trans($text, $params, 'Modules.Mymodule.' . $part, $locale);
}
```

  Caveat: the catalogue extractor only recognises direct `trans()` calls with literals `[docs]`, so a
  wrapper hides strings from extraction tools. Keep the XLF files maintained by hand/CI, or keep the
  literal `$this->trans('…', [], 'Modules.Mymodule.Admin')` calls and escape-normalise at output.

## Traps

- **`$this->l()` in a `ModuleAdminController`, `AdminController` subclass or `Helper` is fatal on 9.1**
  ("undefined method"). 8.1 only logs a deprecation, 1.7.8 nothing. Replacement that keeps classic
  dictionaries working: `$this->module->l('Text', '<controller file basename>')`.
- **`Module::trans()` is escaped on 1.7.8 and 8.1 and raw on 9.1.** Code that printed it unescaped was
  safe before and is an XSS vector on 9 when placeholders carry user data; code that escaped it again
  showed `&amp;` before and is right on 9. Decide per output: get the raw string
  (`getTranslator()->trans()`) and escape once.
- **`l()` returns HTML-escaped text.** `Mail::send()` subject, `Tab` name, order-state name, JSON
  payload, log line, PDF text or CLI output built from `l()` contain `&amp;`, `&quot;`, `&lt;`.
- **Signature mix-up.** `Module::trans($id, $parameters, $domain)` versus
  `FrameworkBundleAdminController::trans($key, $domain, $parameters)`. `$this->trans('Text', 'Modules.X.Admin')`
  in a module class passes a string where an array is required — `TypeError`.
- **`trans()` is protected on `Module` and on controllers.** `$this->module->trans()` from a controller
  or `$module->trans()` from a service is a fatal error on all three; use `getTranslator()->trans()`.
- **Module name with underscore or `ps_` prefix + `trans()` + php dictionaries = never translated.** The
  bridge derives the module folder from the domain and cannot rebuild the underscore. Such modules need
  XLF files (or classic `l()` calls).
- **Domain typos are silent.** `Modules.Mymodul.Admin`, `Module.Mymodule.Admin`, `modules.mymodule.admin`
  all return the source string without a notice. Same for XLF file names that do not match the loader
  pattern, and for a lowercase third part.
- **Missing `$specific`** in front controllers and in every class that is not the main file (section 3).
  Symptom: strings translated in the back office stay in the source language on the page.
- **`l()` in a parent class or trait.** The parser keys the string by the file that contains the
  literal; `$this->l('Text', get_class($this))` or `static::class` uses the child's name and misses.
  Pass the literal basename of the file where the call is written. An own `l()` wrapper that passes
  `get_class($this)` is fine when the literals are written in that same controller file: it is what the
  8.1 `ModuleAdminController::l()` did, and `Translate::getModuleTranslation()` also tries the key
  without the `Controller` suffix on all three versions `[core]`.
- **Double quotes.** `$this->l("Text")` is not extracted. `{l s="It's" mod='m'}` is extracted with a
  different md5 than the run-time one (the parser hashes `It's`, the lookup hashes `It\'s`): the
  merchant's translation is saved and never used. Write `{l s='It\'s' mod='m'}`.
- **`mod="mymodule"` with double quotes, or a stale `mod='oldname'` after renaming/forking a module.**
  The parser skips the tag; at run time the wrong module's dictionary is read. Grep for `mod=` after
  every rename.
- **Dynamic strings.** `$this->l($status)`, `$this->l('Status: ' . $x)`, `{l s=$var mod='m'}` are never
  extracted; they only translate if the exact resulting text was extracted from a literal elsewhere.
  Translate a fixed set with a `switch`/map of literals.
- **Multi-line `{l}` tags and line breaks inside strings.** The Smarty regex does not cross lines; the
  PHP regex does, but the back office replaces newlines by spaces when saving and the md5 depends on
  the exact whitespace. Keep each translatable string on one line; use `<br>` placeholders.
- **The legacy screen rewrites the whole `<iso>.php`** with only the strings its parser found and that
  were posted non-empty. Hand-written keys for strings the parser cannot see (bridge keys such as
  `…>admin_<md5>`, dynamic strings) are deleted by the first save in the back office.
- **Same template basename in two folders** (`views/templates/hook/list.tpl` and
  `views/templates/admin/list.tpl`) share one key namespace; an identical source string gets one
  translation for both. Usually fine, surprising when the contexts differ.
- **`{l s='…'}` without `mod` or `d` in a module template** is not a module string: it is not listed
  under the module, and in front templates it ends in an obsolete `$_LANG` lookup that returns the
  source text.
- **Front `{l … d=}` is not escaped.** A translation containing `<` or `&` goes to the page as is;
  `{l … mod=}` is escaped. Switching a template from `mod=` to `d=` changes escaping.
- **`_raw`** (8.1 only) and **`legacy`** (1.7.8 only) parameters corrupt output on the other versions.
- **Stale catalogue cache.** After adding/changing XLF files by hand or by deployment, nothing changes
  until the cache directory `translations/` is cleared (front and back office share the mechanism).
- **Install-time `trans()` on 1.7.8/8.1** returns source strings for a module being installed (its XLF
  is not loaded yet); data written from it stays in English forever.
- **Per-request memoisation of the classic lookup** is keyed by module, string, source, `js` flag and
  ISO code — not by the escape flag. After `l('A & B')` has run, a bridged
  `trans('A & B', [], 'Modules.Mymodule.<Source>')` with the same source part in the same request gets
  the cached **escaped** variant.
- **`Mail::l()` is not a module API**: it never opens module files. A subject passed through it is
  returned unchanged (with `"` turned into `&quot;`).
- **`displayName`/`description` in the constructor** are translated on every instantiation in the
  current context language; in CLI or webservice contexts that may be the default language, and with
  `l()` they are HTML-escaped. Never use them as identifiers or compare them.

## Tips and tricks

- Source strings in English, always. The source text is the key in both systems and the final
  fallback everywhere; a non-English source makes the English shop show that language and breaks the
  `en` fallback conventions of mails and tabs.
- To verify a classic key by hand: `md5` of the source with apostrophes written as `\'`, prefixed by
  `<{module}prestashop>` + lowercase file basename + `_`. If the page shows the source text, compute the
  key and grep the `<iso>.php` — nine times out of ten the source part differs.
- One literal, one place: wrap repeated UI strings in a small method (`getLabels()` returning an array
  of `$this->l('…')` literals) in the **main module file**; they then share the default source (module
  name) and can be reused from controllers and services without `$specific` bookkeeping.
- For strings needed raw (subjects, JSON, API errors) in a classic-only module, call
  `Translate::getModuleTranslation($this->name, 'Text', $this->name, null, false, $locale, true, false)`
  — the last argument disables escaping (signature identical on all three). Keep an `l('Text')` literal
  somewhere in the main file so the parser extracts the same string.
- Put `IGNORE_THIS_FILE_FOR_TRANSLATION` (inside a comment) in generated or third-party PHP/TPL files
  of the package so the legacy screen does not scan them; it scans `vendor/` too, which makes the
  screen slow or time out for dependency-heavy modules.
- Give each admin controller file a unique basename across the module (also versus templates):
  basenames are the only namespace classic keys have.
- When a module must work for merchants who translate in the back office, test the round trip on each
  version: translate one string per file type through the screen, reload the page, then check the
  written file/row. It is the only test that catches `$specific`, quoting and `mod=` mistakes.
- For plural forms there is no cross-version helper on `Module`; write two literals and choose in PHP
  (`$n === 1 ? $this->l('1 item') : sprintf($this->l('%d items'), $n)`).
- A language pack for a new locale in the new system is just a folder: copy
  `translations/en-US/*.xlf`, rename the locale in folder and file names and in `target-language`, fill
  `<target>`. Keep `<source>` byte-identical to the literal in code.
- Shipping both `translations/<iso>.php` (for the bridge and `l()` calls) and XLF for the same strings
  is redundant and makes the back office pick the new interface; ship one.
- In shared code, the only translation call whose output is byte-identical on 1.7.8, 8.1 and 9.1 is
  `getTranslator()->trans($id, $params, $domain, $locale)`; everything else differs in escaping or
  existence.

## Sources

- https://devdocs.prestashop-project.org/9/modules/creation/module-translation/new-system/ — domain naming (`Modules.Nameofthemodule.Specificpart`, no underscores, `ps_` stripped), literals only, XLF export, database storage — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/module-translation/classic-system/ — key format, file location, "shouldn't be modified manually", `$this->module->l()` in controllers — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/module-translation/ — comparison of both systems, classic system unavailable in Symfony controllers/Twig, XLF for modules from 1.7.8 — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.0/ — `trans()` no longer escapes; `translator` service no longer public — accessed 2026-12-23
- https://devdocs.prestashop-project.org/8/modules/core-updates/8.1/ — introduction of the `_raw` translation parameter — accessed 2026-12-23
- https://github.com/PrestaShop/TranslationToolsBundle — class `PrestaShop\TranslationToolsBundle\TranslationTools\DomainHelper`, `buildModuleBaseDomain()` rule (vendor code, not part of the inspected trees) — accessed 2026-12-23
- Core source (read in the three trees): `classes/Translate.php`, `classes/module/Module.php`, `classes/Context.php`, `classes/Mail.php`, `classes/Language.php`, `classes/ObjectModel.php`, `classes/controller/{Controller,AdminController,ModuleAdminController,ModuleFrontController}.php`, `config/smartyfront.config.inc.php`, `config/smartyadmin.config.inc.php`, `controllers/admin/AdminTranslationsController.php`, `src/PrestaShopBundle/Translation/{PrestaShopTranslatorTrait,TranslatorLanguageLoader}.php`, `src/PrestaShopBundle/Translation/Loader/SqlTranslationLoader.php`, `src/Adapter/Translations/TranslationRouteFinder.php`, `src/Adapter/Module/Tab/ModuleTabRegister.php`
- Native modules read for patterns: ps_cashondelivery (ISO-keyed names at install), ps_emailalerts (subjects with explicit locale), psshipping and ps_checkout (XLF file naming)

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
