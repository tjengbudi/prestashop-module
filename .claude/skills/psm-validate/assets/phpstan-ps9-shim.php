<?php
/*
 * psm-validate: PHPStan-only shim for PrestaShop 9 — never loaded by PrestaShop itself.
 *
 * The official coding-standards extension registers the shop autoloader. PHPStan hands it names it
 * cannot resolve (e.g. `class_exists('PrestaShop' . 'Autoload')`, a normal cross-version branch),
 * and PrestaShop\Autoload\Autoloader::loadClassAlias() evals an alias for the global
 * `PrestaShopAutoload` class that PrestaShop 9 removed. The eval throws and PHPStan aborts the whole
 * analysis ("Internal error: Class "PrestaShopAutoload" not found"). Declaring the names here gives
 * the alias a target. Guarded, so it is a no-op where core still ships the class (1.7.x).
 *
 * The harness adds this file to its auto-generated neon on 9.x. A module that ships its own
 * phpstan.neon copies it (e.g. tests/phpstan/ps9-shim.php) and lists it under
 * `parameters.bootstrapFiles`.
 */
if (!class_exists('PrestaShopAutoload', false)) {
    class PrestaShopAutoload
    {
        private static $instance;

        public static function getInstance()
        {
            return self::$instance ?: (self::$instance = new self());
        }

        public function getClassPath($class)
        {
            return null;
        }
    }
}
if (!class_exists('Autoload', false)) {
    class Autoload extends PrestaShopAutoload
    {
    }
}
