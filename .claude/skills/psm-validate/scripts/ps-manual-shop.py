#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""A PrestaShop that stays, for trying a module by hand from any machine on the LAN.

The test shops of psm-validate live for minutes and belong to a run. This one belongs to the user:
it keeps its data until `destroy`, and no psm cleanup touches it (it carries none of the owner
labels cleanup works on, and takes no slot of psm_e2e_slots).

  ps-manual-shop.py up      <module-path> [--version 9.1]   create or start, current code, address
  ps-manual-shop.py sync    <module-path> [--reinstall]     current code into the shop, data stays
  ps-manual-shop.py seed    <module-path>                   run the sample data again
  ps-manual-shop.py proto   <module-path> <name>            show a prototype; `sync` takes it away
  ps-manual-shop.py status  [<module-path>]                 every shop, or the ones of this module
  ps-manual-shop.py stop    <module-path>                   data stays, `up` brings it back
  ps-manual-shop.py destroy <module-path>                   shop and data are gone

`status`, `stop` and `destroy` need only the module's name: they also work when the folder is gone.

ONE SHOP per module and PrestaShop version. Without --version: the highest of psm_target_versions,
or the only shop the module has. The project config (images, limits, companion modules of
psm_e2e_extra_modules) is read from the module's project; --config names a resolved file instead.

FILES of the user, in git, outside the module folder so that no scanner, fingerprint, test shop or
release ZIP sees them:
  <project-root>/manual-shop/<module>/seed/*.php        sample data, in name order, run as the web
      user with /var/www/html as working folder. A script starts with
      `require "config/config.inc.php";` and must be able to run twice. The whole seed/ folder is
      copied, so photos may lie beside the scripts (`__DIR__`). After the first install `up` runs
      them by itself.
  <project-root>/manual-shop/<module>/prototypes/<name>/page/    static files, shown at
      /psm-prototype/<name>/
  <project-root>/manual-shop/<module>/prototypes/<name>/module/  files laid over the module, in the
      shop only (same paths as in the module)

SYNC copies the working tree (not the commit) without .git, node_modules, .psm-* and .memlog.md.
Files it copied earlier and that are gone from the source are removed; files the shop itself wrote
into the module folder stay. A changed `$this->version` runs the module's upgrade. A new hook or
table without a new version needs --reinstall, which deletes the module's data and seeds again.
A shop that holds the code of another folder (a parallel worktree) is left alone: `other_source`,
unless that folder no longer exists or --take-over is given.

ADDRESS. The LAN address of this machine, first free port from 8090, kept for the life of the shop.
When the machine gets another address, the next `up` moves the shop to it. --host localhost keeps
the shop on this machine only. The back office password is random, `status` shows it. The shop can
reach the internet: a module that talks to an outside service talks to the real one.

OUTPUT one JSON object; progress on stderr.
  status  running | stopped | absent | destroyed | other_source, or what went wrong: no_docker,
          image_missing (--allow-image-pull), boot_failed, install_failed, upgrade_failed,
          seed_failed, page_failed (home page or back office does not answer; the shop stays up)
  url, back_office, login, password, port, version, source, commit, uncommitted, synced_at,
  prototype, pages [url], seeded [file], up_to_date (the shop holds the source as it is now),
  notes [str], detail (end of the log of a failure)
EXIT 0 the command did what it says (`sync` and `destroy` of an absent shop too); 1 it did not;
2 wrong input.
"""
import argparse
import hashlib
import importlib.util
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load(file, name):
    spec = importlib.util.spec_from_file_location(name, _HERE / file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fl = _load("ps-flashlight-run.py", "ps_flashlight_run")

PREFIX = "psm-shop"  # not CONTAINER_PREFIX: `--cleanup-orphans` looks at psm-fl-* only
LABEL, LABEL_VERSION, LABEL_PORT = "psm.shop", "psm.shop-version", "psm.shop-port"
LABEL_BIND = "psm.shop-bind"
FIRST_PORT, PORTS = 8090, 100
PAGE_TIMEOUT = 300
ROOT, MODULES = "/var/www/html", "/var/www/html/modules"
STATE = "/psm-shop"
LOGIN = "admin@prestashop.com"
LOCAL_HOSTS = ("localhost", "127.0.0.1")
SKIP_DIRS = {".git", "node_modules", "__pycache__"}
# A change in these alone leaves the compiled back office (services, routes, Twig) valid. Rebuilding it is
# most of the time a sync takes.
LIGHT = (".css", ".js", ".map", ".tpl", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".ico", ".mp4",
         ".woff", ".woff2", ".ttf", ".eot", ".md", ".txt")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
OK = ("running", "stopped", "absent", "destroyed")
# Only errors that end the script (E_ERROR, E_PARSE, E_CORE_ERROR, E_COMPILE_ERROR), and on stderr.
PHP = ("php -d memory_limit=-1 -d error_reporting=85 -d display_errors=0 -d log_errors=1 "
       "-d error_log=/dev/stderr")

# The image lets browsers keep CSS for a day (a sync has to be visible on the next click) and gives a page
# 30 s, in nginx and in PHP; the first back office page after a cache clear needs more on a busy machine. PHP errors
# of a page go nowhere in the image; PAGE_LOG is emptied by every sync.
PAGE_LOG = "/var/log/php/psm-shop.log"
WEB_SERVER_SH = r"""
C=/etc/nginx/nginx.conf
[ -f $C ] || exit 0
sed -i -e 's/expires 1d;/expires -1;/' -e 's/Cache-Control "public"/Cache-Control "no-cache"/' \
  -e 's/(?:css|eot/(?:css|js|eot/' -e 's/\(fastcgi_[a-z]*_timeout\) 30s;/\1 300s;/' \
  -e 's/^\( *\)fastcgi_index index.php;/&\n\1fastcgi_param PHP_VALUE "max_execution_time=300\\nlog_errors=1\\nerror_log=__LOG__";/' $C && nginx -t -q && nginx -s reload
""".replace("__LOG__", PAGE_LOG.replace("/", r"\/"))
MODULE_PHP = r"""
require "config/config.inc.php";
$n = getenv("MOD_NAME");
$v = Db::getInstance()->getValue("SELECT version FROM " . _DB_PREFIX_ . "module WHERE name='" . pSQL($n) . "'", false);
$m = Module::getInstanceByName($n);
echo "\nPSM_MODULE=" . json_encode(["installed" => $v ?: null, "code" => $m ? $m->version : null,
    "enabled" => (bool) Module::isEnabled($n)]) . "\n";
"""
# A failed upgrade leaves the module switched off and at the new version, so the repaired script would never run.
UNDO_PHP = r"""
require "config/config.inc.php";
$n = getenv("MOD_NAME");
Db::getInstance()->execute("UPDATE " . _DB_PREFIX_ . "module SET version='" . pSQL(getenv("OLD")) . "' WHERE name='" . pSQL($n) . "'");
Module::enableByName($n);
"""
HOST_PHP = r"""
require "config/config.inc.php";
$h = getenv("SHOP_HOST");
Db::getInstance()->execute("UPDATE " . _DB_PREFIX_ . "shop_url SET domain='" . pSQL($h) . "', domain_ssl='" . pSQL($h) . "'");
Configuration::updateGlobalValue("PS_SHOP_DOMAIN", $h);
Configuration::updateGlobalValue("PS_SHOP_DOMAIN_SSL", $h);
echo "\nPSM_HOST_OK\n";
"""


class InputError(Exception):
    """Wrong input: exit 2."""


class ShopError(Exception):
    """The command could not do its work: `status` says what, `detail` is the end of a log."""

    def __init__(self, status, detail=""):
        super().__init__(status)
        self.status, self.detail = status, detail.strip()[-1500:]


_START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - _START:4.0f}s] {text}", file=sys.stderr, flush=True)


def docker(*args, timeout=120, stdin=None, text=True):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=text, timeout=timeout, stdin=stdin)
    except subprocess.TimeoutExpired:
        raise ShopError("boot_failed", f"docker {args[0]} gave no answer in {timeout} s") from None


# ---------------------------------------------------------------------------
# Files that go into the shop
# ---------------------------------------------------------------------------
def tree(folder):
    """{relative path: Path} of a folder; links to files are followed, links to folders are not."""
    out = {}
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            path = Path(base) / name
            if path.is_file():
                out[path.relative_to(folder).as_posix()] = path
    return out


def module_files(module_dir):
    """The module as a merchant would have it plus its tests: seed scripts may use their fixtures.
    Working notes stay out: everyone on the LAN can ask the shop for a file."""
    return {rel: p for rel, p in tree(module_dir).items()
            if not (rel.split("/")[0].startswith(".psm-") or rel == ".memlog.md")}


def hashes(files):
    return {rel: hashlib.sha256(path.read_bytes()).hexdigest() for rel, path in files.items()}


def digest(files):
    return hashlib.sha256(json.dumps(hashes(files), sort_keys=True).encode()).hexdigest()


def tar_of(files, prefix=""):
    """An open temporary tar. Every file is dated now: Smarty and opcache compare file dates, and a
    file that returns from a prototype would otherwise be older than its compiled copy."""
    tmp = tempfile.TemporaryFile()
    now = int(time.time())
    with tarfile.open(fileobj=tmp, mode="w") as tar:
        for rel, src in sorted(files.items()):
            data = src if isinstance(src, bytes) else src.read_bytes()
            info = tarfile.TarInfo(prefix + rel)
            info.size, info.mtime = len(data), now
            info.mode = 0o755 if not isinstance(src, bytes) and os.access(src, os.X_OK) else 0o644
            tar.addfile(info, io.BytesIO(data))
    tmp.seek(0)
    return tmp


def git_state(module_dir):
    def git(*args):
        return subprocess.run(["git", "-C", str(module_dir), *args], capture_output=True, text=True)
    head = git("rev-parse", "--short", "HEAD")
    if head.returncode != 0:
        return {"commit": None, "uncommitted": None}
    changed = [line[3:] for line in git("status", "--porcelain", "--", ".").stdout.splitlines()]
    notes = re.compile(r"(^|/)(\.psm-[^/]*|\.memlog\.md)$")
    return {"commit": head.stdout.strip(), "uncommitted": any(not notes.search(p.strip('"')) for p in changed)}


# ---------------------------------------------------------------------------
# One shop
# ---------------------------------------------------------------------------
class Shop:
    def __init__(self, module, version, port=None, bind=None):
        self.module, self.version, self.port, self.bind = module, version, port, bind
        self.ps = f"{PREFIX}-{module}-{version}"
        self.db, self.net = f"{self.ps}-db", f"{self.ps}-net"
        self.notes = []

    # --- inside the container
    def sh(self, script, env=None, user="www-data", timeout=600, stdin=None):
        flags = [a for k, v in (env or {}).items() for a in ("-e", f"{k}={v}")]
        return docker("exec", *(["-i"] if stdin else []), "-u", user, "-w", ROOT, *flags, self.ps, "sh", "-c", script,
                      timeout=timeout, stdin=stdin)

    def root(self, script, what, **kw):
        cp = self.sh(script, user="0", **kw)
        if cp.returncode != 0:
            raise ShopError("boot_failed", f"{what}: {cp.stderr or cp.stdout}")
        return cp

    def php(self, code, env=None):
        return self.sh(f"{PHP} -r \"$PSM_CODE\"", {**(env or {}), "PSM_CODE": code})

    def console(self, *args):
        return self.sh("php -d memory_limit=-1 bin/console " + " ".join(args))

    # --- notes the shop carries itself (readable while it is stopped), so no file on this machine can disagree
    def state(self):
        cp = docker("cp", f"{self.ps}:{STATE}/state.json", "-", text=False)
        if cp.returncode != 0:
            return {}
        try:
            with tarfile.open(fileobj=io.BytesIO(cp.stdout)) as tar:
                member = tar.extractfile("state.json")
                return json.loads(member.read()) if member else {}
        except (tarfile.TarError, KeyError, ValueError):
            return {}

    def note(self, **values):
        state = {**self.state(), **values}
        with tar_of({"state.json": json.dumps(state).encode()}) as tar:
            self.root(f"mkdir -p {STATE} && tar -x -C {STATE} -f - && chmod 700 {STATE}", "state", stdin=tar)
        return state

    def running(self):
        cp = docker("inspect", "--format", "{{.State.Running}}", self.ps)
        return cp.returncode == 0 and cp.stdout.strip() == "true"

    def password(self):
        cp = docker("inspect", "--format", "{{range .Config.Env}}{{println .}}{{end}}", self.ps)
        found = re.search(r"^ADMIN_PASSWORD_OVERRIDE=(.*)$", cp.stdout, re.MULTILINE)
        return found.group(1) if found else None

    # --- life
    def create(self, image, db_image, host, port, bind, startup_timeout):
        self.port, self.bind = port, bind
        label = ["--label", f"{LABEL}={self.module}", "--label", f"{LABEL_VERSION}={self.version}"]
        login = ["-e", f"MYSQL_USER={fl.DB_USER}", "-e", f"MYSQL_PASSWORD={fl.DB_PASSWORD}",
                 "-e", f"MYSQL_DATABASE={fl.DB_NAME}"]

        def check(what, cp):
            if cp.returncode != 0:
                raise ShopError("boot_failed", f"{what}: {cp.stderr}")

        def step(what, *args):
            check(what, docker(*args))
        check("network", fl.with_spare_subnet(lambda subnet: docker(
            "network", "create", *label, *(["--subnet", subnet] if subnet else []), self.net)))
        step("database", "run", "-d", "--name", self.db, *label, *fl._limit_flags("db"), "--network", self.net,
             "--network-alias", "db", *login, "-e", f"MYSQL_ROOT_PASSWORD={fl.DB_PASSWORD}",
             "--health-cmd", "healthcheck.sh --connect", "--health-interval", "5s", "--health-timeout", "10s",
             "--health-retries", "20", db_image)
        self.healthy(self.db, startup_timeout)
        step("shop", "run", "-d", "--name", self.ps, *label, "--label", f"{LABEL_PORT}={port}",
             "--label", f"{LABEL_BIND}={bind}", *fl._limit_flags("ps"), "--network", self.net,
             "-p", f"{bind}:{port}:80", *login, "-e", "MYSQL_HOST=db", "-e", "MYSQL_PORT=3306",
             "-e", f"PS_DOMAIN={host}:{port}", "-e", f"ADMIN_PASSWORD_OVERRIDE={secrets.token_urlsafe(9)}", image)
        self.healthy(self.ps, startup_timeout)
        self.root(WEB_SERVER_SH, "nginx")

    def healthy(self, container, timeout):
        ok, status = fl.wait_healthy(container, timeout)
        if not ok:
            raise ShopError("boot_failed", f"{container}: {status}\n{fl._logs(container)}")

    def start(self, startup_timeout):
        for container in (self.db, self.ps):
            cp = docker("start", container)
            if cp.returncode != 0:
                raise ShopError("boot_failed", cp.stderr)
            self.healthy(container, startup_timeout)

    def remove(self):
        docker("rm", "-f", "-v", self.ps, self.db)
        docker("network", "rm", self.net)

    # --- content
    def push(self, module, files):
        """The files into modules/<module>, and away with what an earlier push brought and is not in `files`.
        Returns the paths that changed."""
        listing, env, new = f"files-{module}.json", {"D": f"{MODULES}/{module}"}, hashes(files)
        known = self.sh(f"cat {STATE}/{listing} 2>/dev/null", user="0").stdout
        old = json.loads(known) if known else {}
        if not old:
            self.root('rm -rf "$D"', "remove", env=env)  # a copy that came with the image
        gone = sorted(set(old) - set(new))
        if gone:
            with tempfile.TemporaryFile() as tmp:
                tmp.write("\0".join(gone).encode())
                tmp.seek(0)
                self.root('cd "$D" && xargs -0 rm -f --', "remove", env=env, stdin=tmp)
        changed = {rel: files[rel] for rel in new if old.get(rel) != new[rel]}
        if changed:
            own = " ".join(f"! -name {f}" for f in files if re.fullmatch(r"config(_[a-z]{2})?\.xml", f))
            with tar_of(changed, prefix=f"{module}/") as tar:  # other config*.xml = PrestaShop's cache of the old version
                self.root(f"tar -x -C {MODULES} --no-same-owner -f - && chown -R www-data:www-data \"$D\" && "
                          f"find \"$D\" -maxdepth 1 -name 'config*.xml' {own} -delete", "copy", env=env, stdin=tar)
        with tar_of({listing: json.dumps(new).encode()}) as tar:
            self.root(f"mkdir -p {STATE} && tar -x -C {STATE} -f -", "list", stdin=tar)
        return sorted([*changed, *gone])

    def versions(self, module):
        cp = self.php(MODULE_PHP, {"MOD_NAME": module})
        found = re.search(r"^PSM_MODULE=(.*)$", cp.stdout, re.MULTILINE)
        if not found:
            raise ShopError("install_failed", f"{module} cannot be loaded: {cp.stdout[-700:]}{cp.stderr[-700:]}")
        return json.loads(found.group(1))

    def refresh(self, light=False):
        """No page shows an old copy: compiled templates, combined CSS/JS (they get a new number), back office."""
        if light:
            self.sh("rm -rf var/cache/prod/smarty/cache var/cache/prod/smarty/compile")
        else:
            self.console("cache:clear", "--no-warmup", "--env=prod", "--no-debug")
        self.php('require "config/config.inc.php"; Media::clearCache();')
        self.sh(f": > {PAGE_LOG}")

    def install(self, module, reinstall=False):
        """Installed and at the version of the code. Returns True when this call installed it."""
        have = self.versions(module)
        if reinstall and have["installed"]:
            self.act("uninstall", module, "install_failed")
            have["installed"] = None
        if not have["installed"]:
            say(f"install {module}")
            log = self.act("install", module, "install_failed")
            if not self.versions(module)["installed"]:  # the console says "succeeded" for an install() that returned false
                raise ShopError("install_failed", log)
            return True
        if have["code"] and have["code"] != have["installed"]:
            if fl_version(have["code"]) < fl_version(have["installed"]):
                self.notes.append(f"{module}: the shop has version {have['installed']}, the code is the older "
                                  f"{have['code']}; --reinstall starts again with it (deletes the module's data)")
                return False
            say(f"upgrade {module} {have['installed']} -> {have['code']}")
            log = self.act("upgrade", module, "upgrade_failed")
            now = self.versions(module)
            if now["installed"] != have["code"] or (have["enabled"] and not now["enabled"]):
                self.php(UNDO_PHP, {"MOD_NAME": module, "OLD": have["installed"]})
                raise ShopError("upgrade_failed", f"{log}\nupgrade {have['installed']} -> {have['code']} did not succeed; "
                                "the next sync runs it again")
            self.notes.append(f"{module}: upgraded {have['installed']} -> {have['code']}")
        return False

    def act(self, action, module, status):
        cp = self.console("prestashop:module", "--no-interaction", action, module)
        if cp.returncode != 0:
            raise ShopError(status, cp.stdout + cp.stderr)
        return cp.stdout + cp.stderr

    def last_error(self):
        """What PHP said about the page that failed: the page itself only answers "500"."""
        return self.sh(f"grep -E 'PHP (Fatal|Parse) error' {PAGE_LOG} | tail -n 1").stdout[-900:]

    def seed(self, folder):
        """Runs seed/*.php in name order. Returns their names."""
        files = tree(folder) if folder and folder.is_dir() else {}
        scripts = sorted(f for f in files if f.endswith(".php") and "/" not in f)
        if not scripts:
            return []
        with tar_of(files) as tar:
            self.root("rm -rf /tmp/psm-seed && mkdir /tmp/psm-seed && tar -x -C /tmp/psm-seed --no-same-owner -f - && "
                      "chown -R www-data:www-data /tmp/psm-seed", "seed files", stdin=tar)
        for name in scripts:
            say(f"seed {name}")
            cp = self.sh('php -d memory_limit=-1 "/tmp/psm-seed/$SEED"', {"SEED": name}, timeout=1800)
            if cp.returncode != 0 or "PHP Fatal error" in cp.stdout + cp.stderr:
                raise ShopError("seed_failed", f"{name}: {cp.stdout[-900:]}{cp.stderr[-600:]}")
        return scripts

    def pages(self, name, folder):
        """Static prototype pages under /psm-prototype/<name>/; without a name the old ones are only removed."""
        files = tree(folder) if folder and folder.is_dir() else {}
        with tar_of(files, prefix=f"{name}/" if name else "") as tar:
            self.root(f"rm -rf {ROOT}/psm-prototype && mkdir {ROOT}/psm-prototype && "
                      f"tar -x -C {ROOT}/psm-prototype --no-same-owner -f - && "
                      f"chown -R www-data:www-data {ROOT}/psm-prototype", "pages", stdin=tar)
        html = [f for f in files if f.endswith(".html")]
        return [f"psm-prototype/{name}/{f}" for f in sorted(html, key=lambda f: (f != "index.html", f.count("/"), f))]


def fl_version(text):
    return tuple(int(n) for n in re.findall(r"\d+", text or ""))


# ---------------------------------------------------------------------------
# This machine
# ---------------------------------------------------------------------------
def shops(module=None):
    """Every manual shop of this Docker daemon, running or not: [(Shop, running)], newest version first."""
    fmt = "\t".join(["{{.State}}"] + [f'{{{{.Label "{k}"}}}}' for k in (LABEL, LABEL_VERSION, LABEL_PORT, LABEL_BIND)])
    cp = docker("ps", "-a", "--filter", f"label={LABEL_PORT}", "--format", fmt)
    if cp.returncode != 0:
        raise ShopError("no_docker", cp.stderr)
    found = []
    for line in cp.stdout.splitlines():
        state, name, version, port, bind = line.split("\t")
        if module in (None, name):
            found.append((Shop(name, version, int(port), bind), state == "running"))
    return sorted(found, key=lambda f: (f[0].module, [-n for n in fl_version(f[0].version)]))


def lan_address():
    """The address other machines use for this one: the source address of the default route (nothing is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "localhost"


def free_port(bind, wanted=None):
    taken = {shop.port for shop, _ in shops()}  # also the port of a stopped shop
    for port in [wanted] if wanted else range(FIRST_PORT, FIRST_PORT + PORTS):
        if port in taken:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((bind, port))
                return port
            except OSError:
                continue
    raise InputError(f"port {wanted} is taken" if wanted else f"no free port from {FIRST_PORT}")


def answers(url):
    """None when the page is fine, else what is wrong with it."""
    try:
        with urllib.request.urlopen(url, timeout=PAGE_TIMEOUT) as r:
            body = r.read(400_000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        return f"{url}: HTTP {e.code} {e.read(600).decode(errors='replace')}"
    except (OSError, ValueError) as e:
        return f"{url}: {e}"
    return f"{url}: fatal error in the page" if "Fatal error" in body else None


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
class Run:
    def __init__(self, args, parser):
        self.args = args
        self.module_dir = Path(args.module_path).resolve() if args.module_path else None
        self.name = self.module_dir.name if self.module_dir else None
        self.data, self.extra, self.targets = None, [], [args.version or ""]
        if args.command in ("status", "stop", "destroy") or not self.module_dir:
            return  # a shop can be stopped and removed after its project is gone or has other target versions
        if not (self.module_dir / f"{self.name}.php").is_file():
            raise InputError(f"no module in {self.module_dir}: {self.name}.php is missing")
        root = fl.find_project_root(self.module_dir)
        base = Path(args.data_dir).resolve() if args.data_dir else root / "manual-shop" / self.name if root else None
        self.data = base
        self.config(root, parser)

    def config(self, root, parser):
        """Target versions, images and limits of the project. Without --config the project's resolver is asked."""
        args = self.args
        resolver = root / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py" if root else None
        with tempfile.TemporaryDirectory() as td:
            if not args.config and resolver and resolver.is_file():
                cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(root)], capture_output=True, text=True)
                if cp.returncode != 0:
                    raise InputError(f"project config: {cp.stderr.strip()[-400:]}")
                args.config = str(Path(td) / "psm-config.json")
                Path(args.config).write_text(cp.stdout, encoding="utf-8")
            wanted, args.versions = args.version, parser.get_default("versions")
            fl.apply_target_config(args, parser, self.module_dir)
            if args.config:
                raw = fl.read_config_json(args.config).get("psm_e2e_extra_modules")
                extra, err = fl.parse_extra_modules(raw)
                if err:
                    raise InputError(err)
                self.extra = [e for e in extra if e["name"] != self.name]
        self.targets = fl.normalize_versions(args.versions)
        if wanted and wanted not in self.targets:
            raise InputError(f"--version {wanted}: not one of psm_target_versions ({', '.join(self.targets)})")

    def pick(self):
        """(shop, exists, running) the command is about."""
        mine = shops(self.name)
        for shop, running in mine:
            if self.args.version == shop.version or (not self.args.version and len(mine) == 1):
                return shop, True, running
        if mine and not self.args.version:
            if self.args.command in ("stop", "destroy"):
                raise InputError(f"{self.name} has shops for {', '.join(s.version for s, _ in mine)}: name one with --version")
            for shop, running in mine:
                if shop.version == self.targets[-1]:
                    return shop, True, running
        return Shop(self.name, self.args.version or self.targets[-1]), False, False

    # --- answers
    def describe(self, shop, running, status=None, **more):
        state = shop.state()
        host = state.get("host", "localhost")
        url = f"http://{host}:{shop.port}/"
        out = {"status": status or ("running" if running else "stopped"), "module": shop.module, "version": shop.version,
               "url": url, "back_office": f"{url}admin-dev/", "login": LOGIN, "password": shop.password(),
               "port": shop.port}
        out.update({k: state.get(k) for k in ("source", "commit", "uncommitted", "synced_at", "prototype")})
        source = Path(state["source"]) if state.get("source") else None
        out["up_to_date"] = bool(source and source.is_dir() and digest(module_files(source)) == state.get("digest"))
        if state.get("pages"):
            out["pages"] = [url + p for p in state["pages"]]
        out["notes"] = shop.notes
        return {**out, **more}

    def status(self):
        if self.module_dir and not shops(self.name):
            return {"status": "absent", "module": self.name}
        listed = [self.describe(shop, running) for shop, running in shops(self.name)]
        if self.args.version:
            listed = [s for s in listed if s["version"] == self.args.version]
        if self.module_dir and len(listed) == 1:
            return listed[0]
        return {"status": "running" if any(s["status"] == "running" for s in listed) else "stopped" if listed else "absent",
                "shops": listed}

    def other_source(self, shop, state):
        """The folder whose code the shop holds, when it is a different one that still exists."""
        source = state.get("source")
        if not source or self.args.take_over or Path(source) == self.module_dir or not Path(source).is_dir():
            return None
        return source

    def load(self, shop, proto=None, reinstall=False):
        """Current code (plus a prototype) into the running shop. Returns True when the module was installed by it."""
        files = module_files(self.module_dir)
        own = digest(files)
        proto_dir = self.data / "prototypes" / proto if proto and self.data else None
        if proto_dir:
            files.update(tree(proto_dir / "module"))
        changed = []
        for extra in self.extra:
            changed += shop.push(extra["name"], module_files(Path(extra["path"])))
        changed += shop.push(self.name, files)
        light = shop.state().get("installed", False) and not reinstall and all(f.startswith("tests/") or f.lower().endswith(LIGHT) for f in changed)
        say(f"{len(changed)} files changed" + (", back office cache kept" if light and changed else ""))
        pages = shop.pages(proto, proto_dir / "page" if proto_dir else None)
        # Noted before the install: a shop whose install fails must still say whose code it holds.
        shop.note(source=str(self.module_dir), digest=own, prototype=proto, pages=pages, installed=light,
                  synced_at=datetime.now().isoformat(timespec="seconds"), **git_state(self.module_dir))
        if changed or not light:
            shop.refresh(light)
        if light:
            return False
        for extra in self.extra:
            shop.install(extra["name"])
        done = shop.install(self.name, reinstall)
        shop.note(installed=True)
        return done

    def finish(self, shop, **more):
        """Home page and back office answer (which also warms them), then the description."""
        say("check pages")
        out = self.describe(shop, True, **more)
        bad = [e for e in (answers(out["url"]), answers(out["back_office"])) if e]
        if bad:
            out.update(status="page_failed", detail="\n".join([*(e[:400] for e in bad), shop.last_error()]).strip())
        return out

    def failure(self, error):
        """What went wrong, with the address when there is a shop to look at."""
        out = {"status": error.status, "module": self.name, "detail": error.detail}
        try:
            shop, exists, running = self.pick()
            return self.describe(shop, running, **out) if exists else out
        except (ShopError, InputError):
            return out

    def seed_dir(self):
        return self.data / "seed" if self.data else None

    def up(self):
        shop, exists, running = self.pick()
        wanted = self.args.host
        host = wanted or lan_address()
        bind = "127.0.0.1" if host in LOCAL_HOSTS else "0.0.0.0"
        if not exists:
            tag = fl.resolve_tag(fl.parse_tag_map(self.args.tag_map), shop.version)
            if not tag:
                raise InputError(f"no image for PrestaShop {shop.version} in psm_flashlight_tag_map")
            image = f"{fl.IMAGE}:{tag}"
            for ref in (image, self.args.db_image):
                if fl.image_present(ref):
                    continue
                if not self.args.allow_image_pull:
                    raise ShopError("image_missing", ref)
                err = fl.pull_image(ref, 1800)
                if err:
                    raise ShopError("image_missing", err)
            port = free_port(bind, self.args.port)
            say(f"start PrestaShop {shop.version} on {host}:{port}")
            shop.remove()  # what a killed `up` left behind
            try:
                shop.create(image, self.args.db_image, host, port, bind, self.args.startup_timeout)
                shop.note(host=host, fixed_host=bool(wanted))
            except BaseException:
                shop.remove()  # half a shop would be taken for a shop by the next `up`
                raise
        else:
            if self.args.port and self.args.port != shop.port:
                raise InputError(f"this shop has port {shop.port}; another port needs `destroy` first")
            if not running:
                say("start")
                shop.start(self.args.startup_timeout)
            state = shop.state()
            if not wanted and (state.get("fixed_host") or shop.bind == "127.0.0.1"):
                host = state.get("host", host)
            if host != state.get("host"):
                if shop.bind == "127.0.0.1" and host not in LOCAL_HOSTS:
                    raise InputError("this shop was made for this machine only; the LAN needs `destroy` first")
                self.move(shop, host)
                shop.note(host=host, fixed_host=bool(wanted))
            other = self.other_source(shop, state)
            if other:
                return self.finish(shop, status="other_source")
        installed = self.load(shop)
        # A module that comes with PrestaShop is already installed in a new shop.
        return self.finish(shop, seeded=shop.seed(self.seed_dir()) if installed or not exists else [])

    def move(self, shop, host):
        say(f"address is now {host}:{shop.port}")
        cp = shop.php(HOST_PHP, {"SHOP_HOST": f"{host}:{shop.port}"})
        if "PSM_HOST_OK" not in cp.stdout:
            raise ShopError("boot_failed", f"address: {cp.stdout[-500:]}{cp.stderr[-500:]}")
        shop.refresh()
        shop.notes.append(f"the shop moved to {host}:{shop.port}")

    def present(self):
        """The running shop for sync, seed and proto, or an answer that ends the command."""
        shop, exists, running = self.pick()
        if not exists:
            return None, {"status": "absent", "module": self.name}
        if not running:
            return None, self.describe(shop, False)
        if self.other_source(shop, shop.state()):
            return None, self.describe(shop, True, "other_source")
        return shop, None

    def sync(self):
        shop, answer = self.present()
        if not shop:
            return answer
        installed = self.load(shop, reinstall=self.args.reinstall)
        return self.finish(shop, seeded=shop.seed(self.seed_dir()) if installed else [])

    def seed(self):
        shop, answer = self.present()
        if not shop:
            return answer
        done = shop.seed(self.seed_dir())
        if not done:
            raise InputError(f"no sample data: {self.seed_dir()}/*.php")
        shop.refresh()
        return self.finish(shop, seeded=done)

    def proto(self):
        name = self.args.name
        folder = self.data / "prototypes" / name if self.data and NAME_RE.match(name) else None
        if not folder or not ((folder / "page").is_dir() or (folder / "module").is_dir()):
            raise InputError(f"no prototype {name!r}: expected {folder or 'a lower case name'} with page/ or module/")
        shop, answer = self.present()
        if not shop:
            return answer
        self.load(shop, proto=name)
        return self.finish(shop)

    def stop(self):
        shop, exists, _ = self.pick()
        if not exists:
            return {"status": "absent", "module": self.name}
        docker("stop", shop.ps, shop.db)
        return self.describe(shop, False)

    def destroy(self):
        shop, exists, _ = self.pick()
        if not exists:
            return {"status": "absent", "module": self.name}
        shop.remove()
        if any(s.ps == shop.ps for s, _ in shops(self.name)):
            raise ShopError("destroy_failed", shop.ps)
        return {"status": "destroyed", "module": self.name, "version": shop.version}


def main(argv=None):
    ap = argparse.ArgumentParser(description="A PrestaShop that stays, for trying a module by hand.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["up", "sync", "seed", "proto", "status", "stop", "destroy"])
    ap.add_argument("module_path", nargs="?")
    ap.add_argument("name", nargs="?", help="proto: name of the folder in prototypes/")
    ap.add_argument("--version", help="PrestaShop version, one of psm_target_versions")
    ap.add_argument("--host", help="address in the shop's URLs (default: LAN address of this machine)")
    ap.add_argument("--port", type=int, help=f"default: first free port from {FIRST_PORT}")
    ap.add_argument("--data-dir", help="default: <project-root>/manual-shop/<module>")
    ap.add_argument("--reinstall", action="store_true", help="sync: uninstall and install; the module's data is deleted")
    ap.add_argument("--take-over", action="store_true", help="replace the code of another folder in this shop")
    ap.add_argument("--allow-image-pull", action="store_true")
    ap.add_argument("--config", help="JSON of resolve-psm-config.py (default: asked from the module's project)")
    ap.set_defaults(versions="1.7.8,8.1,9.1", tag_map="", db_image=fl.DEFAULT_DB_IMAGE,
                    startup_timeout=fl.DEFAULT_STARTUP_TIMEOUT)
    args = ap.parse_args(argv)
    try:
        if not args.module_path and args.command != "status":
            raise InputError(f"{args.command} needs the module folder")
        if (args.command == "proto") != bool(args.name):
            raise InputError("proto needs the name of a prototype" if args.command == "proto" else f"unknown argument {args.name}")
        run = Run(args, ap)
        if fl.docker_available():
            try:
                out = getattr(run, args.command)()
            except ShopError as e:
                out = run.failure(e)
        else:
            out = {"status": "no_docker", "module": run.name}
    except (InputError, fl.CellConfigError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    done = out["status"] in OK and not (args.command in ("seed", "proto", "sync") and out["status"] == "stopped") \
        and not (args.command in ("seed", "proto") and out["status"] == "absent")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
