#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-lens-index.py — indeks per lensa Lapis 3.

Kontrak: (1) satu file per lensa bernama `<module>-<tag>-<lensa>.md`, sudah ada = tak ditulis
ulang; (2) peta file melewatkan vendor/tests/terjemahan/*.min.js dan bundel tanpa akhiran .min;
(3) titik panas lensa menunjuk `file:line` yang benar, perf menandai panggilan DB di dalam loop;
(4) input salah (bukan folder, tag bukan hex, lensa tak dikenal) = exit 2.
Jalankan: uv run scripts/tests/test-ps-lens-index.py
"""
import contextlib
import importlib.util
import io
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "ps-lens-index.py"
spec = importlib.util.spec_from_file_location("ps_lens_index", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

MAIN = """<?php
class Lensmod extends PaymentModule
{
    public function install()
    {
        return parent::install() && $this->registerHook('displayHeader');
    }

    public function hookDisplayHeader($params)
    {
        $id = Tools::getValue('id_order');
        $rows = Db::getInstance()->executeS('SELECT * FROM ' . _DB_PREFIX_ . 'orders WHERE id_order = ' . $id);
        foreach ($rows as $row) {
            Db::getInstance()->getValue('SELECT 1 FROM x WHERE id = ' . (int) $row['id']);
        }
        if (version_compare(_PS_VERSION_, '8.0.0', '>=')) {
            return '';
        }
    }
}
"""


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def _module(root):
    m = Path(root) / "lensmod"
    (m / "vendor" / "lib").mkdir(parents=True)
    (m / "tests").mkdir()
    (m / "views" / "js").mkdir(parents=True)
    (m / "lensmod.php").write_text(MAIN, encoding="utf-8")
    (m / "vendor" / "lib" / "x.php").write_text("<?php Tools::getValue('v');\n", encoding="utf-8")
    (m / "tests" / "t.php").write_text("<?php Tools::getValue('t');\n", encoding="utf-8")
    (m / "views" / "js" / "a.min.js").write_text("var a=1;\n", encoding="utf-8")
    (m / "views" / "js" / "bundle.js").write_text(("x=1;" * 2000 + "\n") * 12, encoding="utf-8")
    (m / "views" / "js" / "front.js").write_text("$.post(url, {token: t});\n", encoding="utf-8")
    return m


def run(*argv):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = mod.main([str(a) for a in argv])
    return rc, err.getvalue()


def test_index():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        m = _module(td)
        out = Path(td) / "idx"
        rc = run(m, "--out-dir", out, "--tag", "0123456789abcdef")[0]
        files = sorted(p.name for p in out.iterdir())
        ok &= check("satu file per lensa, nama <module>-<tag>-<lensa>.md",
                    rc == 0 and files == [f"lensmod-0123456789abcdef-{x}.md"
                                          for x in ("cart", "perf", "sec", "xver")])
        sec = (out / "lensmod-0123456789abcdef-sec.md").read_text(encoding="utf-8")
        ok &= check("peta file: lensmod.php + front.js; vendor/tests/min.js/bundel tak masuk",
                    "`lensmod.php`" in sec and "`views/js/front.js`" in sec
                    and "`vendor/" not in sec
                    and "a.min.js" not in sec and "bundle.js" not in sec and "tests/t.php" not in sec)
        ok &= check("outline: class + function bernomor baris",
                    "- L2 class Lensmod extends PaymentModule" in sec
                    and "L9   function hookDisplayHeader()" in sec)
        ok &= check("sec: input request & SQL dinamis menunjuk baris benar",
                    "`lensmod.php:11` $id = Tools::getValue('id_order');" in sec
                    and "`lensmod.php:12`" in sec.split("### SQL dinamis")[1].split("###")[0])
        perf = (out / "lensmod-0123456789abcdef-perf.md").read_text(encoding="utf-8")
        loop = perf.split("### panggilan DB di dalam loop")[1].split("###")[0]
        ok &= check("perf: DB di dalam foreach ditandai, executeS sebelum loop tidak",
                    "`lensmod.php:14`" in loop and "`lensmod.php:12`" not in loop)
        xver = (out / "lensmod-0123456789abcdef-xver.md").read_text(encoding="utf-8")
        ok &= check("xver: cabang versi & registerHook", "`lensmod.php:16`" in xver
                    and "`lensmod.php:6`" in xver)
        (out / "lensmod-0123456789abcdef-sec.md").write_text("lama", encoding="utf-8")
        rc2, err2 = run(m, "--out-dir", out, "--tag", "0123456789abcdef")
        ok &= check("sudah ada -> tak ditulis ulang (isi dipakai ulang per fingerprint)",
                    rc2 == 0 and (out / "lensmod-0123456789abcdef-sec.md").read_text() == "lama"
                    and "ada:" in err2)
        ok &= check("input salah -> exit 2",
                    run(Path(td) / "tiada", "--out-dir", out, "--tag", "abcdef12")[0] == 2
                    and run(m, "--out-dir", out, "--tag", "XYZ")[0] == 2
                    and run(m, "--out-dir", out, "--tag", "abcdef12", "--lenses", "ux")[0] == 2)
    return ok


def main():
    ok = test_index()
    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
