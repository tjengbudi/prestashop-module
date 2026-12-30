#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit tests of ps-manual-shop.py: what is copied, what stays, when a shop is left alone, exit codes.

No Docker: a folder on disk plays the container. The script's own shell commands run in it (paths
rewritten), only PrestaShop itself (console, PHP, pages) is played by the World class.
Run: uv run scripts/tests/test-ps-manual-shop.py
"""
import importlib.util
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("pms", HERE.parent / "ps-manual-shop.py")
assert spec and spec.loader
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)
MAIN = "<?php\nclass MyMod extends Module { function __construct() { $this->version = '%s'; } }\n"
RESULTS = []


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    RESULTS.append(bool(cond))


def done(cp_out="", code=0, err=""):
    return subprocess.CompletedProcess([], code, cp_out, err)


class World:
    """The shops of one Docker daemon."""

    def __init__(self, td):
        self.td, self.boxes, self.pages_ok, self.images, self.fail = Path(td), {}, True, True, {}
        world = self

        class FakeShop(ms.Shop):
            @property
            def box(self):
                return world.boxes[self.ps]

            def sh(self, script, env=None, user="www-data", timeout=600, stdin=None):
                if "php -d memory_limit=-1 \"/tmp/psm-seed" in script:
                    name = (env or {})["SEED"]
                    self.box["log"].append(f"seed {name}")
                    return done("PHP Fatal error: boom", 255) if "bad" in name else done("ok")
                base = str(self.box["dir"])
                for path in ("/var/www/html", "/psm-shop", "/tmp/psm-seed", "/var/log/php"):
                    script = script.replace(path, base + path)
                script = re.sub(r"chown -R www-data:www-data \S+", "true", script)
                full = {k: v.replace("/var/www/html", base + "/var/www/html") for k, v in (env or {}).items()}
                cp = subprocess.run(["sh", "-c", script], cwd=base + "/var/www/html", env={"PATH": "/usr/bin:/bin", **full},
                                    capture_output=True, stdin=stdin)
                return done(cp.stdout.decode(), cp.returncode, cp.stderr.decode())

            def php(self, code, env=None):
                box, mod = self.box, (env or {}).get("MOD_NAME")
                if code is ms.MODULE_PHP:
                    main = box["dir"] / f"var/www/html/modules/{mod}/{mod}.php"
                    version = re.search(r"version = '([^']+)'", main.read_text())
                    if not version:
                        return done("", 255, "PHP Parse error: x")
                    db = box["db"].get(mod, {})
                    return done("noise\nPSM_MODULE=" + json.dumps({"installed": db.get("version"), "code": version.group(1),
                                                                  "enabled": db.get("enabled", False)}) + "\n")
                if code is ms.UNDO_PHP:
                    box["db"][mod] = {"version": env["OLD"], "enabled": True}
                if code is ms.HOST_PHP:
                    box["log"].append(f"host {env['SHOP_HOST']}")
                    return done("\nPSM_HOST_OK\n")
                return done()

            def console(self, *args):
                box = self.box
                if args[0] == "cache:clear":
                    box["log"].append("cache:clear")
                    return done()
                action, mod = args[-2:]
                box["log"].append(f"{action} {mod}")
                if action == "uninstall":
                    box["db"].pop(mod)
                    return done()
                main = (box["dir"] / f"var/www/html/modules/{mod}/{mod}.php").read_text()
                silent = world.fail.get(action) == "silent"
                if not (silent and action == "install"):  # a failed upgrade: new version, switched off (seen on 9.1)
                    box["db"][mod] = {"version": re.search(r"version = '([^']+)'", main).group(1), "enabled": not silent}
                return done("log of " + action)

            def create(self, image, db_image, host, port, bind, startup_timeout):
                self.port, self.bind = port, bind
                box = Path(tempfile.mkdtemp(dir=world.td))
                (box / "var/www/html/modules").mkdir(parents=True)
                (box / "var/log/php").mkdir(parents=True)
                (box / "tmp").mkdir()
                world.boxes[self.ps] = {"dir": box, "db": {}, "log": [], "running": True, "shop": self, "image": image}
                if world.fail.get("boot"):
                    raise ms.ShopError("boot_failed", "no")

            def state(self):
                path = self.box["dir"] / "psm-shop/state.json"
                return json.loads(path.read_text()) if path.is_file() else {}

            def running(self):
                return self.box["running"]

            def password(self):
                return "secret"

            def start(self, startup_timeout):
                self.box["running"] = True

            def remove(self):
                world.boxes.pop(self.ps, None)

        ms.Shop = FakeShop

        def shops(module=None):
            found = []
            for box in self.boxes.values():
                old = box["shop"]
                if module in (None, old.module):
                    found.append((FakeShop(old.module, old.version, old.port, old.bind), box["running"]))
            return sorted(found, key=lambda f: (f[0].module, [-n for n in ms.fl_version(f[0].version)]))
        ms.shops = shops
        ms.answers = lambda url: None if self.pages_ok else f"{url}: HTTP 500"
        ms.lan_address = lambda: "10.0.0.5"
        ms.fl.docker_available = lambda: True
        ms.fl.image_present = lambda ref: self.images

        def docker(*args, **_):
            if args[0] == "stop":
                self.boxes[args[1]]["running"] = False
            return done()
        ms.docker = docker

    def box(self, name="psm-shop-mymod-9.1"):
        return self.boxes[name]

    def file(self, rel, name="psm-shop-mymod-9.1"):
        path = self.box(name)["dir"] / "var/www/html/modules/mymod" / rel
        return path.read_text() if path.is_file() else None

    def log(self, name="psm-shop-mymod-9.1"):
        out, self.box(name)["log"] = self.box(name)["log"], []
        return out


class Project:
    def __init__(self, td, name="p", targets="8.1,9.1"):
        self.root = Path(td) / name
        self.mod, self.data = self.root / "modules/mymod", self.root / "manual-shop/mymod"
        (self.root / "_bmad").mkdir(parents=True)
        (self.root / "_bmad/config.toml").write_text("")
        self.cfg = self.root / "cfg.json"
        self.cfg.write_text(json.dumps({"psm_target_versions": targets,
                                        "psm_flashlight_tag_map": "8.1=8.1.7-nginx,9.1=9.1.4-nginx"}))
        self.write({"mymod.php": MAIN % "1.0.0", "views/css/a.css": "a", "views/templates/h.tpl": "t"})

    def write(self, files, base=None):
        for rel, text in files.items():
            path = (base or self.mod) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def run(self, command, *args, module=True):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ms.main([command, *([str(self.mod)] if module else []), *args, "--config", str(self.cfg)])
        return code, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()


def fresh(td, **kw):
    td = Path(tempfile.mkdtemp(dir=td))
    return World(td), Project(td, **kw)


def test_up(td):
    print("up: a new shop")
    w, p = fresh(td)
    p.write({".psm-develop-plan.md": "secret plan", ".memlog.md": "log", "node_modules/x.js": "x", "tests/e2e/a.json": "{}"})
    p.write({"seed/20-b.php": "<?php", "seed/10-a.php": "<?php", "seed/photos/one.txt": "photo"}, p.data)
    code, out, _ = p.run("up")
    check("runs on the highest target version, exit 0", code == 0 and out["status"] == "running" and out["version"] == "9.1")
    check("image from the project's tag map", w.box()["image"].endswith(":9.1.4-nginx"))
    check("address is the LAN address, port from 8090", re.fullmatch(r"http://10\.0\.0\.5:80[9]\d/", out["url"]))
    check("back office and password are in the answer", out["back_office"].endswith("/admin-dev/") and out["password"] == "secret")
    check("open for the LAN", w.box()["shop"].bind == "0.0.0.0")
    check("module is there, working notes and node_modules are not",
          w.file("mymod.php") and w.file("tests/e2e/a.json") and not any(
              w.file(f) for f in (".psm-develop-plan.md", ".memlog.md", "node_modules/x.js")))
    log = w.log()
    check("installed, then sample data in name order", [x for x in log if x != "cache:clear"] == ["install mymod", "seed 10-a.php", "seed 20-b.php"])
    check("folders beside the seed scripts are copied", (w.box()["dir"] / "tmp/psm-seed/photos/one.txt").is_file())
    check("up_to_date", out["up_to_date"] is True)
    code, out, _ = p.run("up")
    check("a second up keeps the data: no install, no seed", code == 0 and out["seeded"] == [] and w.log() == [])

    w, p = fresh(td)
    p.write({"seed/a.php": "<?php"}, p.data)
    create = ms.Shop.create

    def with_module(self, *args):
        create(self, *args)
        self.box["db"]["mymod"] = {"version": "1.0.0", "enabled": True}
    ms.Shop.create = with_module
    code, out, _ = p.run("up")
    check("a module that PrestaShop brings along gets its sample data too", out["seeded"] == ["a.php"] and "install mymod" not in w.log())

    print("up: other choices")
    w, p = fresh(td)
    code, out, _ = p.run("up", "--host", "localhost", "--version", "8.1")
    check("--host localhost binds to this machine only", w.box("psm-shop-mymod-8.1")["shop"].bind == "127.0.0.1")
    code, _, err = p.run("up", "--host", "10.0.0.5", "--version", "8.1")
    check("... and cannot be opened for the LAN later", code == 2 and "destroy" in err)
    code, out, _ = p.run("up", "--version", "8.1")
    check("a later up keeps the chosen host", code == 0 and out["url"].startswith("http://localhost:"))
    code, _, err = p.run("up", "--version", "8.0")
    check("a version outside psm_target_versions is refused", code == 2 and "8.1, 9.1" in err)
    w.images = False
    code, out, _ = p.run("up", "--version", "9.1")
    check("a missing image is not downloaded unasked", code == 1 and out["status"] == "image_missing" and len(w.boxes) == 1)
    w.images, w.fail = True, {"boot": 1}
    code, out, _ = p.run("up", "--version", "9.1")
    check("a failed start leaves no half shop", code == 1 and out["status"] == "boot_failed" and len(w.boxes) == 1)


def test_sync(td):
    print("sync: files")
    w, p = fresh(td)
    code, out, _ = p.run("sync")
    check("no shop: absent, exit 0", code == 0 and out["status"] == "absent")
    p.run("up")
    w.log()
    made = w.box()["dir"] / "var/www/html/modules/mymod/upload/by-shop.txt"
    made.parent.mkdir()
    made.write_text("x")
    (made.parent.parent / "config_fr.xml").write_text("old cache")
    p.write({"views/css/a.css": "b", "views/css/new.css": "n"})
    (p.mod / "views/templates/h.tpl").unlink()
    check("status knows that the shop is behind", p.run("status")[1]["up_to_date"] is False)
    code, out, err = p.run("sync")
    check("changed and new files arrive", w.file("views/css/a.css") == "b" and w.file("views/css/new.css") == "n")
    check("a file that left the source leaves the shop", w.file("views/templates/h.tpl") is None)
    check("a file the shop made stays", w.file("upload/by-shop.txt") == "x")
    check("PrestaShop's config_fr.xml cache goes", w.file("config_fr.xml") is None)
    check("only css and tpl: back office cache kept", "cache:clear" not in w.log() and "3 files changed, back office cache kept" in err)
    p.write({"config.xml": "<own/>", "src/A.php": "<?php"})
    p.run("sync")
    check("a config.xml of the module itself stays", w.file("config.xml") == "<own/>")
    check("PHP changed: cache cleared, no reinstall", w.log() == ["cache:clear"])

    print("sync: versions")
    p.write({"mymod.php": MAIN % "1.1.0"})
    code, out, _ = p.run("sync")
    check("a new version runs the upgrade", code == 0 and "upgrade mymod" in w.log() and "1.0.0 -> 1.1.0" in out["notes"][0])
    w.fail = {"upgrade": "silent"}
    p.write({"mymod.php": MAIN % "1.2.0"})
    code, out, _ = p.run("sync")
    check("an upgrade that switched the module off is a failure", code == 1 and out["status"] == "upgrade_failed" and out["url"])
    w.fail = {}
    w.log()
    code, out, _ = p.run("sync")
    check("... and runs again at the next sync, though no file changed", code == 0 and "upgrade mymod" in w.log())
    p.write({"mymod.php": MAIN % "1.0.0"})
    code, out, _ = p.run("sync")
    check("older code is reported, not installed over the data", code == 0 and "--reinstall" in out["notes"][0] and "install mymod" not in w.log())
    p.write({"seed/a.php": "<?php"}, p.data)
    code, out, _ = p.run("sync", "--reinstall")
    check("--reinstall: uninstall, install, sample data", [x for x in w.log() if x != "cache:clear"] == ["uninstall mymod", "install mymod", "seed a.php"])
    w.fail = {"install": "silent"}
    code, out, _ = p.run("sync", "--reinstall")
    check("an install() that returned false is a failure", code == 1 and out["status"] == "install_failed" and "log of install" in out["detail"])
    w.fail = {}
    code, out, _ = p.run("sync")
    check("... repaired by the next sync, with sample data", code == 0 and out["seeded"] == ["a.php"])
    w.pages_ok = False
    code, out, _ = p.run("sync")
    check("a home page that does not answer: page_failed", code == 1 and out["status"] == "page_failed" and "HTTP 500" in out["detail"])


def test_owner(td):
    print("the shop holds the code of another folder")
    w, p = fresh(td)
    p.run("up")
    other = Project(p.root.parent, "worktree")
    other.write({"views/css/a.css": "other"})
    for command in ("sync", "up"):
        code, out, _ = other.run(command)
        check(f"{command} leaves it alone and names the folder", code == 1 and out["status"] == "other_source"
              and out["source"] == str(p.mod) and w.file("views/css/a.css") == "a")
    code, out, _ = other.run("sync", "--take-over")
    check("--take-over replaces it", code == 0 and w.file("views/css/a.css") == "other" and out["source"] == str(other.mod))
    shutil.rmtree(other.root)
    code, out, _ = p.run("sync")
    check("a folder that no longer exists owns nothing", code == 0 and w.file("views/css/a.css") == "a")


def test_proto(td):
    print("prototypes")
    w, p = fresh(td)
    p.write({"prototypes/big/page/index.html": "P", "prototypes/big/page/more/x.html": "X", "prototypes/big/module/views/css/a.css": "BIG",
             "prototypes/big/module/views/js/extra.js": "J"}, p.data)
    code, _, _ = p.run("proto", "big")
    check("needs a shop", code == 1)
    p.run("up")
    code, out, _ = p.run("proto", "big")
    check("laid over the module in the shop only", w.file("views/css/a.css") == "BIG" and w.file("views/js/extra.js") == "J"
          and (p.mod / "views/css/a.css").read_text() == "a")
    check("pages have an address, index first", [u.split("/", 3)[3] for u in out["pages"]] == ["psm-prototype/big/index.html", "psm-prototype/big/more/x.html"])
    check("the answer names the prototype and still knows the source", out["prototype"] == "big" and out["up_to_date"] is True)
    code, out, _ = p.run("sync")
    page = w.box()["dir"] / "var/www/html/psm-prototype/big/index.html"
    check("sync takes it away completely", w.file("views/css/a.css") == "a" and w.file("views/js/extra.js") is None
          and not page.exists() and out["prototype"] is None and "pages" not in out)
    for name in ("nope", "../big", "Big"):
        check(f"{name!r} is refused", p.run("proto", name)[0] == 2)


def test_life(td):
    print("seed, stop, address, destroy")
    w, p = fresh(td)
    p.run("up")
    check("seed without sample data is wrong input", p.run("seed")[0] == 2)
    p.write({"seed/1.php": "<?php", "seed/2-bad.php": "<?php", "seed/3.php": "<?php"}, p.data)
    w.log()
    code, out, _ = p.run("seed")
    check("a failing script stops the seed and is named", code == 1 and out["status"] == "seed_failed" and "2-bad.php" in out["detail"] and "seed 3.php" not in w.log())
    code, out, _ = p.run("stop")
    check("stop", code == 0 and out["status"] == "stopped")
    check("sync does not wake it", p.run("sync")[0] == 1 and p.run("sync")[1]["status"] == "stopped")
    ms.lan_address = lambda: "10.0.0.77"
    code, out, _ = p.run("up")
    check("up wakes it and follows the new address of the machine", code == 0 and out["url"].startswith("http://10.0.0.77:")
          and any(x.startswith("host 10.0.0.77:") for x in w.log()) and "moved" in out["notes"][0])
    p.run("up", "--version", "8.1")
    code, _, err = p.run("destroy")
    check("two shops: destroy wants a version", code == 2 and "9.1, 8.1" in err and len(w.boxes) == 2)
    check("status lists both", [s["version"] for s in p.run("status")[1]["shops"]] == ["9.1", "8.1"])
    ports = {b["shop"].port for b in w.boxes.values()}
    check("each has its own port", len(ports) == 2)
    code, out, _ = p.run("destroy", "--version", "8.1")
    check("destroy", code == 0 and out["status"] == "destroyed" and list(w.boxes) == ["psm-shop-mymod-9.1"])
    check("status without a module lists every shop", len(p.run("status", module=False)[1]["shops"]) == 1)
    p.run("destroy")
    check("destroy of an absent shop is fine", p.run("destroy")[1]["status"] == "absent" and p.run("destroy")[0] == 0)
    p.run("up", "--version", "8.1")
    shutil.rmtree(p.root)
    with redirect_stdout(StringIO()) as out:
        code = ms.main(["destroy", "mymod"])
    check("destroy by name after the project is gone", code == 0 and json.loads(out.getvalue())["version"] == "8.1" and not w.boxes)
    p = fresh(td)[1]
    ms.fl.docker_available = lambda: False
    code, out, _ = p.run("up")
    check("no Docker: said, exit 1", code == 1 and out["status"] == "no_docker")


def test_parts(td):
    print("companion modules, git, ports, names")
    w, p = fresh(td)
    mate = p.root / "modules/mate"
    p.write({"mate.php": MAIN % "2.0.0"}, mate)
    cfg = json.loads(p.cfg.read_text())
    p.cfg.write_text(json.dumps({**cfg, "psm_e2e_extra_modules": str(mate)}))
    p.run("up")
    check("psm_e2e_extra_modules are installed first", [x for x in w.log() if x != "cache:clear"] == ["install mate", "install mymod"])
    git = lambda *a: subprocess.run(["git", "-C", str(p.root), "-c", "user.name=t", "-c", "user.email=t@t", *a], capture_output=True, check=True)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "c")
    check("clean commit", ms.git_state(p.mod)["uncommitted"] is False and ms.git_state(p.mod)["commit"])
    p.write({".memlog.md": "x", ".psm-roadmap.md": "x"})
    check("working notes do not count as uncommitted code", ms.git_state(p.mod)["uncommitted"] is False)
    p.write({"mymod.php": MAIN % "1.0.1"})
    check("changed code does", ms.git_state(p.mod)["uncommitted"] is True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        try:
            ms.free_port("127.0.0.1", s.getsockname()[1])
            taken = False
        except ms.InputError:
            taken = True
    check("a port in use is refused", taken)
    check("cleanup of the test shops cannot match a manual shop", not ms.PREFIX.startswith(ms.fl.CONTAINER_PREFIX))
    for args in (["sync"], ["proto", str(p.mod)], ["stop", str(p.mod), "extra"], ["up", str(p.root)]):
        with redirect_stderr(StringIO()):
            check(f"{args[0]} with {len(args) - 1} argument(s): exit 2", ms.main(args) == 2)
    light = ms.LIGHT
    check("files that need the back office rebuilt are not in LIGHT", not {".php", ".twig", ".yml", ".xlf", ".xml", ".json"} & set(light))


def main():
    with tempfile.TemporaryDirectory() as td:
        for test in (test_up, test_sync, test_owner, test_proto, test_life, test_parts):
            test(td)
    print("\nALL TESTS PASS" if all(RESULTS) else f"\n{RESULTS.count(False)} FAILED")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
