#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-dead-code.py. Jalankan: uv run scripts/tests/test-ps-dead-code.py

Kontrak: nama yang hanya muncul di definisinya (komentar tak dihitung, string dihitung) jadi
kandidat; hook terdaftar lewat string/array/alias tak dicurigai; method core-konvensi dan public
di turunan core dilewati kecuali --include-public; template/aset tak dirujuk, key Configuration
write-only, class dan tabel tak terpakai terdeteksi; folder yang dilewati tak ikut.
"""
import importlib.util
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "ps-dead-code.py"
spec = importlib.util.spec_from_file_location("ps_dead_code", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

MAIN = """<?php
class Deadmod extends Module
{
    public function install()
    {
        return parent::install() && $this->registerHook(array('displayHeader', 'actionValidateOrder'))
            && $this->registerHook('header') && $this->registerHook('displayOrphanHook')
            && Configuration::updateValue('DEADMOD_USED', 1) && Configuration::updateValue('DEADMOD_WO', 1)
            && Db::getInstance()->execute('CREATE TABLE IF NOT EXISTS `'._DB_PREFIX_.'deadmod_used` (id INT)')
            && Db::getInstance()->execute('CREATE TABLE IF NOT EXISTS `'._DB_PREFIX_.'deadmod_ghost` (id INT)');
    }
    public function uninstall()
    {
        Configuration::deleteByName('DEADMOD_WO');
        Db::getInstance()->execute('DROP TABLE IF EXISTS `'._DB_PREFIX_.'deadmod_ghost`');
        return parent::uninstall();
    }
    public function hookDisplayHeader($p) { return $this->usedPrivate() . Configuration::get('DEADMOD_USED'); }
    public function hookActionValidateOrder($p) { $this->context->smarty->assign('x', 1); return $this->display(__FILE__, 'views/templates/hook/used.tpl'); }
    public function hookDisplayNeverRegistered($p) { return ''; }
    public function getContent() { $h = new HelperList(); $h->fields_list = array('a' => array('callback' => 'formatCb')); return Db::getInstance()->executeS('SELECT * FROM '._DB_PREFIX_.'deadmod_used'); }
    public function formatCb($v) { return $v; }
    private function usedPrivate() { return 'x'; }
    private function deadPrivate() { return 'y'; }
    // private function commentedRef() -> deadPrivateTwo() disebut di komentar saja
    private function deadPrivateTwo() { return 'z'; }
    public function publicNeverCalled() { return 1; }
    public static function hookIdByName($n) { return 1; }
    public function hooksForThisVersion() { return self::hookIdByName('x'); }
    public function useWidgets() { $c = __NAMESPACE__ . '\\Deadmod_Control_' . 'x'; return $this->hooksForThisVersion(); }
}
class Deadmod_Control_Slider
{
}
"""

HELPER = """<?php
class DeadmodHelper
{
    public static function used() { return 1; }
    protected function lonelyProtected() { return 2; }
}
class DeadmodGhostClass
{
}
function deadmod_global_unused() { return 0; }
function upgrade_module_1_0_1($m) { return true; }
"""

USER = """<?php
class DeadmodUserController extends ModuleFrontController
{
    public function initContent() { parent::initContent(); DeadmodHelper::used(); $this->setTemplate('module:deadmod/views/templates/front/page.tpl'); }
}
"""


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def build(td):
    m = Path(td) / "deadmod"
    for d in ("views/templates/hook", "views/templates/front", "views/js", "controllers/front", "classes",
              "vendor/x", "upgrade", "views/templates/admin/_configure/helpers/form"):
        (m / d).mkdir(parents=True)
    (m / "deadmod.php").write_text(MAIN)
    (m / "classes" / "DeadmodHelper.php").write_text(HELPER)
    (m / "controllers" / "front" / "user.php").write_text(USER)
    (m / "views/templates/hook/used.tpl").write_text("{* hook *}<p>{$x}</p>")
    (m / "views/templates/hook/orphan.tpl").write_text("<p>orphan</p>")
    (m / "views/templates/front/page.tpl").write_text("<p>page</p>")
    (m / "views/templates/admin/_configure/helpers/form/form.tpl").write_text("{extends file='x'}")
    (m / "views/js/front.js").write_text("// dead\n")
    (m / "views/js/front.min.js").write_text("")
    (m / "views/js/lonely.js").write_text("")
    (m / "README.html").write_text("<p>It's help</p>")  # terurut sebelum deadmod.php
    (m / "sql").mkdir()
    (m / "sql" / "install.sql").write_text("CREATE TABLE IF NOT EXISTS `PREFIXdeadmod_sqlused` (id INT);\n"
                                           "CREATE TABLE IF NOT EXISTS `PREFIX_deadmod_sqlghost` (id INT);\n")
    (m / "upgrade" / "upgrade-1.0.1.php").write_text("<?php function upgrade_module_1_0_1($m){ return true; }")
    (m / "vendor" / "x" / "Lib.php").write_text("<?php class VendorLib { private function unusedInVendor(){} }")
    (m / ".psm-optimize-plan.md").write_text("deadPrivate dibahas di rencana")
    (m / "library" / "acme").mkdir(parents=True)
    (m / "library" / "acme" / "LICENSE").write_text("MIT")
    (m / "library" / "acme" / "Acme.php").write_text("<?php\nclass AcmeLib\n{\n    private function libUnused() {}\n}\n")
    (m / "lib2").mkdir()
    (m / "lib2" / "Other.php").write_text("<?php\nclass OtherLib\n{\n    private function otherUnused() {}\n}\n")
    return m


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        m = build(td)
        (m / "deadmod.php").write_text(MAIN.replace("    private function deadPrivate()",
                                                    "    private function deadPrivate()", 1))
        (m / "views/templates/hook/used.tpl").write_text("<script src='front.min.js'></script>")
        r = mod.analyze(m)
        got = {(c["kind"], c["name"]) for c in r["candidates"]}
        by = {(c["kind"], c["name"]): c for c in r["candidates"]}
        ok &= check("private tak dirujuk -> tinggi", by.get(("unused_private_method", "deadPrivate"), {}).get("confidence") == "tinggi")
        ok &= check("rujukan di komentar tak dihitung", ("unused_private_method", "deadPrivateTwo") in got)
        ok &= check("private terpakai & callback string tak dicurigai",
                    ("unused_private_method", "usedPrivate") not in got and ("unused_method", "formatCb") not in got)
        ok &= check("hook tak terdaftar terdeteksi", ("unregistered_hook_method", "hookDisplayNeverRegistered") in got)
        ok &= check("hook via array/alias tak dicurigai",
                    not any(k == "unregistered_hook_method" and n in ("hookDisplayHeader", "hookActionValidateOrder")
                            for k, n in got))
        ok &= check("registerHook tanpa method", ("hook_without_method", "displayorphanhook") in got
                    and ("hook_without_method", "header") not in got)
        ok &= check("public di turunan core dilewati (default)", ("unused_method", "publicNeverCalled") not in got)
        ok &= check("protected tak dirujuk -> sedang", by.get(("unused_method", "lonelyProtected"), {}).get("confidence") == "sedang")
        ok &= check("core-konvensi (install/getContent/initContent) dilewati",
                    not any(n in ("install", "uninstall", "getContent", "initContent") for _, n in got))
        ok &= check("fungsi global tak dirujuk; upgrade_module_* dilewati",
                    ("unused_function", "deadmod_global_unused") in got
                    and not any(n.startswith("upgrade_module_") for _, n in got))
        ok &= check("class tak dirujuk; controller & main dilewati",
                    ("unused_class", "DeadmodGhostClass") in got and ("unused_class", "DeadmodUserController") not in got
                    and ("unused_class", "Deadmod") not in got)
        ok &= check("template tak dirujuk; yang dirujuk & helper _configure dilewati",
                    ("unused_template", "views/templates/hook/orphan.tpl") in got
                    and ("unused_template", "views/templates/hook/used.tpl") not in got
                    and ("unused_template", "views/templates/front/page.tpl") not in got
                    and not any("_configure" in n for _, n in got))
        ok &= check("aset tak dirujuk; sumber minify dilewati",
                    ("unused_asset", "views/js/lonely.js") in got and ("unused_asset", "views/js/front.js") not in got)
        ok &= check("Configuration write-only -> tinggi; yang dibaca tidak",
                    by.get(("config_write_only", "DEADMOD_WO"), {}).get("confidence") == "tinggi"
                    and ("config_write_only", "DEADMOD_USED") not in got)
        ok &= check("placeholder PREFIX/PREFIX_ di .sql dinormalkan",
                    ("unused_table", "deadmod_sqlghost") in got and ("unused_table", "deadmod_sqlused") in got
                    and not any(n.lower().startswith("prefix") for _, n in got))
        ok &= check("tabel tak terpakai; yang di-query tidak",
                    ("unused_table", "deadmod_ghost") in got and ("unused_table", "deadmod_used") not in got)
        ok &= check("vendor/ & file bertitik tak ikut",
                    not any("unusedInVendor" == n for _, n in got) and ("unused_private_method", "deadPrivate") in got)
        ok &= check("helper ber-awalan hook yang dipanggil langsung bukan hook handler",
                    not any(k == "unregistered_hook_method" and n in ("hookIdByName", "hooksForThisVersion")
                            for k, n in got))
        ok &= check("class dirakit dari prefix string -> rendah",
                    by.get(("unused_class", "Deadmod_Control_Slider"), {}).get("confidence") == "rendah")
        ok &= check("library bawaan (LICENSE) dilewati & dicatat",
                    ("unused_private_method", "libUnused") not in got and r["skipped_libraries"] == ["library/acme"])
        ok &= check("tanpa --exclude lib2 ikut; dengan --exclude dilewati",
                    ("unused_private_method", "otherUnused") in got
                    and ("unused_private_method", "otherUnused") not in
                    {(c["kind"], c["name"]) for c in mod.analyze(m, exclude=["lib2"])["candidates"]})
        (m / "library" / "acme" / "LICENSE").unlink()
        ok &= check("kontrol: tanpa LICENSE, library ikut dipindai (libUnused terdeteksi)",
                    ("unused_private_method", "libUnused") in {(c["kind"], c["name"]) for c in mod.analyze(m)["candidates"]})
        r2 = mod.analyze(m, include_public=True)
        ok &= check("--include-public menyertakan public turunan core (rendah)",
                    any(c["name"] == "publicNeverCalled" and c["confidence"] == "rendah" for c in r2["candidates"]))
        ok &= check("urut: tinggi dulu", r["candidates"][0]["confidence"] == "tinggi")
    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
