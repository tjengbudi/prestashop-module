#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Generate kerangka module PrestaShop baru untuk versi target project.

Deterministik: nama+namespace+versi sama -> kerangka sama. Menghasilkan struktur
minimal yang dijamin lolos psm-validate sejak awal: main file dengan
ps_versions_compliancy + install/uninstall, composer.json (prepend-autoloader:false,
PSR-4), dan index.php di setiap folder.

Rentang `ps_versions_compliancy` diturunkan dari `--target-versions` (= `psm_target_versions`
project): min = versi target terendah, max = `<major tertinggi>.99.99`. Project ber-target `9.1`
mendapat kerangka 9.1.0–9.99.99, bukan klaim 1.7–9 yang tak pernah diuji. `--ps-min`/`--ps-max`
eksplisit tetap menang; tanpa ketiganya rentangnya 1.7.0.0–9.99.99.

Tidak menulis hook/views contoh (kerangka telanjang) — itu diisi belakangan oleh
Budi atau psm-develop.
"""
import argparse
import json
import re
import sys
from pathlib import Path

INDEX_PHP = """<?php
/**
 * Security: redirect ke halaman utama, cegah listing direktori.
 */
header('Expires: Mon, 26 Jul 1997 05:00:00 GMT');
header('Last-Modified: ' . gmdate('D, d M Y H:i:s') . ' GMT');
header('Cache-Control: no-store, no-cache, must-revalidate');
header('Cache-Control: post-check=0, pre-check=0', false);
header('Pragma: no-cache');
header('Location: ../');
exit;
"""


def to_class_name(module_name):
    """ps_mymodule -> PsMymodule: namespace and display name, not the main class."""
    return "".join(part.capitalize() for part in re.split(r"[_\-]", module_name) if part)


def to_main_class(module_name):
    """ps_mymodule -> Ps_Mymodule. PrestaShop loads the class whose name equals the module name, upper
    and lower case aside (Module::coreLoadModule), so the underscores must stay: with `PsMymodule` the
    module cannot be installed on any version."""
    return "_".join(part.capitalize() for part in module_name.split("_"))


def to_domain_name(module_name):
    """ps_mymodule -> Mymodule, my_module -> Mymodule: the module part of a translation domain."""
    return re.sub(r"^ps_", "", module_name).replace("_", "").capitalize()


def version_key(v):
    return tuple(int(x) for x in v.split("."))


def compliancy_from_targets(raw):
    """`psm_target_versions` ("1.7.8,8.1,9.1") -> (min, max, [versi]); ValueError bila tak sah.

    min = versi terendah, dipanjangkan ke bentuk yang dipakai PrestaShop (1.7.8 -> 1.7.8.0,
    9.1 -> 9.1.0); max = `<major tertinggi>.99.99`.
    """
    versions = [v.strip() for v in str(raw).split(",") if v.strip()]
    if not versions or any(not re.fullmatch(r"[0-9]+(\.[0-9]+){1,3}", v) for v in versions):
        raise ValueError(raw)
    versions.sort(key=version_key)
    low = versions[0].split(".")
    want = 4 if low[0] == "1" else 3
    low += ["0"] * (want - len(low))
    return ".".join(low), f"{version_key(versions[-1])[0]}.99.99", versions


def main_file_php(module_name, author, display_name, ps_min, ps_max):
    domain = to_domain_name(module_name)
    # Namespace dipakai via composer (PSR-4), bukan di main file.
    return f"""<?php
/**
 * {display_name}
 * Module PrestaShop, kompatibel {ps_min} - {ps_max}.
 */
if (!defined('_PS_VERSION_')) {{
    exit;
}}

class {to_main_class(module_name)} extends Module
{{
    public function __construct()
    {{
        $this->name = '{module_name}';
        $this->tab = 'others';
        $this->version = '1.0.0';
        $this->author = '{author}';
        $this->need_instance = 0;
        // Kompatibilitas lintas versi — WAJIB (divalidasi PrestaShop Validator).
        $this->ps_versions_compliancy = ['min' => '{ps_min}', 'max' => '{ps_max}'];
        $this->bootstrap = true;

        parent::__construct();

        $this->displayName = $this->trans('{display_name}', [], 'Modules.{domain}.Admin');
        $this->description = $this->trans('Module {display_name}.', [], 'Modules.{domain}.Admin');
    }}

    public function install()
    {{
        return parent::install();
    }}

    public function uninstall()
    {{
        return parent::uninstall();
    }}
}}
"""


def composer_json(module_name, namespace, author, php_require):
    return json.dumps({
        "name": f"{author.lower().replace(' ', '')}/{module_name}",
        "description": f"Module PrestaShop {module_name}",
        "type": "prestashop-module",
        "authors": [{"name": author}],
        "require": {"php": php_require},
        "autoload": {"psr-4": {f"{namespace}\\": "src/"}},
        "config": {"prefer-stable": True, "prepend-autoloader": False},
    }, indent=4)


def php_require_for(ps_min):
    """PS 1.7 lawas -> PHP >=7.2; bila min sudah 8.x/9.x -> >=8.1."""
    return ">=8.1" if int(ps_min.split(".")[0]) >= 8 else ">=7.2"


def main():
    ap = argparse.ArgumentParser(description="Generate kerangka module PrestaShop cross-version.")
    ap.add_argument("module_name", help="Nama module (lowercase, mis. ps_mybanner)")
    ap.add_argument("--dest", required=True, help="Folder induk tempat module dibuat")
    ap.add_argument("--namespace", help="Namespace PSR-4 (default: PrestaShop\\Module\\<Class>)")
    ap.add_argument("--author", default="PrestaShop Module Builder", help="Nama author")
    ap.add_argument("--display-name", help="Nama tampilan (default: dari nama module)")
    ap.add_argument("--target-versions", help="psm_target_versions project (mis. 9.1 atau "
                    "1.7.8,8.1,9.1): rentang compliancy diturunkan darinya")
    ap.add_argument("--ps-min", help="Versi PrestaShop minimum (default: versi target terendah, "
                    "else 1.7.0.0)")
    ap.add_argument("--ps-max", help="Versi PrestaShop maksimum (default: <major target "
                    "tertinggi>.99.99, else 9.99.99)")
    ap.add_argument("-o", "--output", help="Tulis ringkasan JSON ke file (default stdout)")
    ap.add_argument("--force", action="store_true", help="Timpa bila folder module sudah ada")
    args = ap.parse_args()

    name = args.module_name.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        print(f"error: nama module tak valid '{name}' (huruf kecil, angka, underscore; mulai huruf)", file=sys.stderr)
        return 2

    targets = None
    t_min, t_max = "1.7.0.0", "9.99.99"
    if args.target_versions is not None:
        try:
            t_min, t_max, targets = compliancy_from_targets(args.target_versions)
        except ValueError:
            print(f"error: --target-versions tak valid '{args.target_versions}' (versi bertitik "
                  "dipisah koma, mis. 9.1 atau 1.7.8,8.1,9.1)", file=sys.stderr)
            return 2
    args.ps_min = args.ps_min or t_min
    args.ps_max = args.ps_max or t_max
    for label, val in (("--ps-min", args.ps_min), ("--ps-max", args.ps_max)):
        if not re.fullmatch(r"[0-9]+(\.[0-9]+){1,3}", val):
            print(f"error: {label} tak valid '{val}' (versi bertitik 2-4 segmen, mis. 1.7.0.0 atau 8.1)", file=sys.stderr)
            return 2

    class_name = to_class_name(name)
    namespace = args.namespace or f"PrestaShop\\Module\\{class_name}"
    display_name = args.display_name or class_name
    module_dir = Path(args.dest).resolve() / name
    if module_dir.exists() and not args.force:
        print(f"error: {module_dir} sudah ada (pakai --force untuk timpa)", file=sys.stderr)
        return 2

    # Struktur folder minimal telanjang.
    dirs = [module_dir, module_dir / "src", module_dir / "views",
            module_dir / "views" / "templates", module_dir / "translations"]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)

    php_require = php_require_for(args.ps_min)
    files = {
        module_dir / f"{name}.php": main_file_php(name, args.author, display_name, args.ps_min, args.ps_max),
        module_dir / "composer.json": composer_json(name, namespace, args.author, php_require),
    }
    for path, content in files.items():
        path.write_text(content, encoding="utf-8")

    # index.php di SETIAP folder (keamanan + syarat Validator).
    index_dirs = [module_dir, *[p for p in module_dir.rglob("*") if p.is_dir()]]
    for d in index_dirs:
        (d / "index.php").write_text(INDEX_PHP, encoding="utf-8")

    result = {
        "module": name, "class": to_main_class(name), "namespace": namespace,
        "path": str(module_dir), "php_require": php_require,
        "ps_compliancy": {"min": args.ps_min, "max": args.ps_max},
        "target_versions": targets,
        "files_created": sorted(str(p.relative_to(module_dir)) for p in module_dir.rglob("*") if p.is_file()),
        "next": "Jalankan 'composer dump-autoload' di folder module, lalu psm-validate.",
    }
    out = json.dumps(result, indent=2, ensure_ascii=False)
    (Path(args.output).write_text(out, encoding="utf-8") if args.output else print(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
