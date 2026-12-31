"""Pin a local checkout and compare its index, complete contents and Git ZIP."""

import contextlib
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import sys
import tempfile
import time
import zipfile

from dev_process import Process, idle
from planner import Catalog
from source import AUDIT_METER, audit_checkpoint, engine_digests
from store import require


MISSING = "n06-no-such-recipe"
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
GIT = {**ENV, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
       "GIT_ATTR_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
       "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_NO_REPLACE_OBJECTS": "1",
       "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false",
       "GIT_CONFIG_KEY_1": "core.hooksPath", "GIT_CONFIG_VALUE_1": os.devnull}


def different_roots(left, right):
    require(not left.is_relative_to(right) and not right.is_relative_to(left), "overlapping verification roots")


def valid_path(name):
    require(name and all(part not in ("", ".", "..", ".git") for part in name.split("/"))
            and "\\" not in name and name.isprintable(), "unsafe candidate path")


def check_zip_layout(raw, archive, checkpoint):
    """Check Git's contiguous local records before ZipExtFile clips any reads."""
    header = struct.Struct("<4s5H3I2H")
    cursor = 0
    for item in archive.infolist():
        checkpoint()
        require(cursor == item.header_offset and cursor + header.size <= archive.start_dir <= len(raw),
                "unexpected ZIP record boundary")
        magic, _, flags, method, _, _, crc, packed, size, name, extra = header.unpack_from(raw, cursor)
        require(magic == b"PK\x03\x04" and flags == item.flag_bits and not flags & ~0x800
                and method == item.compress_type == zipfile.ZIP_STORED
                and crc == item.CRC and packed == item.compress_size and size == item.file_size,
                "inconsistent local ZIP header")
        cursor += header.size + name + extra + packed
    require(cursor == archive.start_dir, "unexpected ZIP payload")


def blob(source, size, expected, checkpoint, target=None, *, content=None):
    """Hash the Git header and the exact body, optionally staging a private copy."""
    algorithm = "sha1" if len(expected) == 40 else "sha256"
    digest = hashlib.new(algorithm, f"blob {size}\0".encode())
    left = size
    while left:
        checkpoint()
        block = source.read(min(left, 65536))
        require(0 < len(block) <= left, "short or oversized candidate blob")
        digest.update(block)
        if content is not None:
            content.update(block)
            audit_checkpoint("hash", len(block))
        if target is not None:
            require(target.write(block) == len(block), "short ZIP write")
        left -= len(block)
    checkpoint()
    require(not source.read(1) and digest.hexdigest() == expected, "candidate blob mismatch")


# Only the checkout scan reaches this diagnostic. It descends through pinned
# directories, but the unexpected leaf has no provenance, even with a familiar suffix.
CHECKOUT_PARENT = (r"\.github(?:/workflows)?|bin|checks(?:/examples)?|docs|lib|packages|schemas|tools|work"
                   r"|patches(?:/(?:git|ninja)(?:/[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2})?)?")
CHECKOUT_ENTRY = (r"__pycache__|\.(?:cache|pytest_cache|mypy_cache|ruff_cache|venv|vscode|idea|coverage)"
                  r"|\.DS_Store|Thumbs\.db|work|codex-watch|build|dist|kervlo_equipment\.json"
                  r"|(?:(?:local|new|test|ignored|extra|untracked)[_-])?"
                  r"(?:notes?|draft|scratch|sample|example|hello|foo|bar|file|data|output|report|debug|cache"
                  r"|extra|ignored|untracked|unexpected|local|temp|tmp|test|backup|readme|README|TODO|todo"
                  r"|LICENSE|AGENTS|kervlo)"
                  r"(?:\.(?:txt|md|log|json|toml|py|pyc|pyo|sh|csv))?(?:~|\.(?:bak|orig|tmp|rej|swp|swo))?")


def unexpected_path(name):
    parent, separator, leaf = name.rpartition("/")
    if separator and not re.fullmatch(CHECKOUT_PARENT, parent):
        return "[path withheld]"
    if len(name) <= 160 and re.fullmatch(CHECKOUT_ENTRY, leaf):
        return name
    return (parent or ".") + "/[name withheld]"


def listing(output, width):
    items = {}
    require(output.endswith(b"\0"), "incomplete tree inventory")
    for line in output[:-1].split(b"\0"):
        meta, name = line.decode().split("\t", 1)
        mode, kind, oid, size = meta.split()
        valid_path(name)
        require(name not in items and mode in ("100644", "100755") and kind == "blob"
                and re.fullmatch("[a-f0-9]+", oid) and len(oid) == width and size.isdecimal(),
                "unsupported Git entry")
        items[name] = mode, oid, int(size)
    return items


def parents(items):
    return {parent.as_posix() for name in items for parent in Path(name).parents if parent != Path(".")}


class Candidate:
    def __init__(self, root, args, checkpoint, warning):
        uname = os.uname()
        arch = {"aarch64": "arm64"}.get(uname.machine, uname.machine)
        require(uname.sysname == "Linux" and arch in ("x86_64", "arm64")
                and (os.confstr("CS_GNU_LIBC_VERSION") or "").startswith("glibc ")
                and Path(sys.executable).is_absolute(), "smoke requires glibc Linux x86_64 or ARM64")
        self.root, self.args, self.checkpoint = root, args, checkpoint
        self.warning = warning
        self.host = dict(os="Linux", arch=arch)
        self.request = os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")
        require(self.request in ("", "X86", "AArch64"), "invalid KERVLO_LLVM_EXTRA_TARGET")
        self.effective = "" if self.request == ("X86" if arch == "x86_64" else "AArch64") else self.request
        self.recovered = True
        self.temporary = Path("/tmp").resolve(strict=True)
        require(not self.temporary.is_relative_to(root), "temporary storage inside checkout")
        home = Path(os.environ.get("HOME", ""))
        for name in ("kervlo-test-runs", "kervlo-test-logs"):
            if home.is_absolute():
                managed = (home / name).resolve()
                different_roots(root, managed)
                require(not self.temporary.is_relative_to(managed), "temporary storage inside managed root")
        self.check_idle()
        self.started_ns = time.time_ns()
        self.deadline = time.monotonic() + 600
        require(self.git("rev-parse", "--show-toplevel") == os.fsencode(root) + b"\n",
                "launcher is outside the Git root")
        self.objects = self.object_store()
        self.head = self.git("rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        require(re.fullmatch("[a-f0-9]{40}([a-f0-9]{24})?", self.head), "invalid Git HEAD")
        self.tree = self.tree_id()
        self.revision = dict(head=self.head, tree=self.tree, dirty=False)
        self.items = self.inventory()
        self.directories = parents(self.items)
        self.check_source(root, checkout=True)
        require(MISSING not in Catalog(root).entries, "negative smoke name is already registered")
        self.engine = self.engine_snapshot()
        self.remaining = self.deadline - time.monotonic()
        require(self.remaining > 0, "candidate inspection timed out")
        self.deadline = None  # Ordinary preflight and N07 are outside the N06 budget.

    def check_idle(self):
        try:
            idle()
        except (Exception, KeyboardInterrupt):
            self.recovered = False
            raise

    def check_time(self):
        self.checkpoint()
        require(self.deadline is None or time.monotonic() < self.deadline, "smoke deadline exceeded")

    def git(self, *args, env=GIT):
        self.check_time()
        end = time.monotonic() + 60
        proc = Process()
        try:
            proc.run(["git", "--no-replace-objects", *args], self.root, env,
                     min(end, self.deadline or end), self.checkpoint)
        finally:
            self.recovered &= proc.recovered
        require(proc.reason is None and proc.recovered and proc.returncode == 0,
                "local Git " + args[0] + " failed, check objects and checkout")
        return bytes(proc.out.data)

    def object_store(self):
        path = self.git("rev-parse", "--path-format=absolute", "--git-path", "objects")
        objects = Path(os.fsdecode(path[:-1]))
        require(objects.is_absolute() and objects.resolve(strict=True) == objects
                and not os.path.lexists(objects / "info/alternates")
                and not os.path.lexists(objects / "info/http-alternates"), "alternate Git objects")
        return objects

    def tree_id(self):
        tree = self.git("rev-parse", "--verify", self.head + "^{tree}").decode().strip()
        require(len(tree) == len(self.head) and re.fullmatch("[a-f0-9]+", tree), "invalid Git tree")
        return tree

    def inventory(self):
        require(not self.git("for-each-ref", "--format=%(refname)", "refs/replace/"), "replacement refs present")
        items = listing(self.git("ls-tree", "-r", "-z", "-l", self.head), len(self.head))
        index = self.git("ls-files", "--stage", "-v", "-z")
        expected = b"".join(f"H {mode} {oid} 0\t{name}\0".encode()
                            for name, (mode, oid, _) in sorted(items.items()))
        require(index == expected, "index differs from pinned tree or hides entries")
        return items

    def check_source(self, root, *, checkout=False):
        require(root.resolve(strict=True) == root and stat.S_ISDIR(root.lstat().st_mode), "candidate root replaced")
        expected = set(self.items) | parents(self.items)
        seen = set()

        def scan(path):
            for entry in path.iterdir():
                self.check_time()
                if checkout and path == root and entry.name == ".git":
                    continue
                name = entry.relative_to(root).as_posix()
                if name not in expected or name in seen:
                    if checkout:
                        self.warning(f"Checkout entry outside the pinned inventory: {unexpected_path(name)}\n")
                    raise ValueError("unexpected candidate entry, files preserved")
                seen.add(name)
                before = entry.lstat()
                require(before.st_uid in (0, os.getuid()) and not before.st_mode & 0o6022, "unsafe candidate permissions")
                if name not in self.items:
                    require(stat.S_ISDIR(before.st_mode), "unsafe candidate directory")
                    scan(entry)
                    continue
                mode, oid, size = self.items[name]
                require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size == size
                        and bool(before.st_mode & 0o100) == (mode == "100755")
                        and not (mode == "100644" and before.st_mode & 0o111), "file mode or size changed")
                with os.fdopen(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
                    require(os.path.samestat(before, os.fstat(stream.fileno())), "candidate file replaced")
                    blob(stream, size, oid, self.check_time)
                    after = entry.lstat()
                    require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns,
                            "candidate file changed")

        scan(root)
        require(seen == expected, "candidate files missing")

    def check_catalog(self, root, entries):
        # Doctor and planning both enumerate packages before the next Git check.
        # No newly discovered name may become a root or enter a resolver error.
        expected = {path for path in self.items if path.startswith("packages/")}
        actual = {"packages/" + name for group in entries.values() for name in group}
        require(root == self.root and actual == expected, "candidate packages inventory changed, files preserved")

    def catalog_bytes(self, relative, stream):
        def checkpoint():
            # Outside the smoke budget the caller owns cancellation. In
            # particular N07 must finish receipts and seals after a signal.
            if self.deadline is not None:
                self.check_time()

        _, oid, size = self.items[relative.as_posix()]
        with io.BytesIO() as verified:
            blob(stream, size, oid, checkpoint, verified)
            return verified.getvalue()

    def engine_checkpoint(self):
        if self.deadline is not None:
            self.check_time()

    def engine_entry(self, relative, info):
        self.engine_checkpoint()
        if stat.S_ISDIR(info.st_mode):
            require(relative in self.directories, "unexpected engine directory")
        else:
            require(relative in self.items and self.items[relative][2] == info.st_size,
                    "unexpected engine input")

    def engine_digest(self, path, relative, before):
        mode, oid, size = self.items[relative]
        require(before.st_uid in (0, os.getuid()) and not before.st_mode & 0o6022
                and bool(before.st_mode & 0o100) == (mode == "100755")
                and not (mode == "100644" and before.st_mode & 0o111), "unsafe engine permissions")
        content = hashlib.sha256()
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            require(os.path.samestat(before, os.fstat(stream.fileno())), "engine input replaced")
            blob(stream, size, oid, self.engine_checkpoint, content=content)
            after = path.lstat()
            require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns,
                    "engine input changed")
        return content.hexdigest()

    def engine_snapshot(self):
        # Only scan the engine after the checkout passes the complete Git inventory.
        # A later replacement must not introduce an unfiltered diagnostic.
        self.check_time()
        token = AUDIT_METER.set(lambda location, size: self.check_time())
        try:
            snapshot = engine_digests(self.root, candidate=self)
        except (OSError, ValueError):
            raise ValueError("candidate engine unavailable or changed") from None
        finally:
            AUDIT_METER.reset(token)
        self.check_time()
        require(os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "") == self.request, "LLVM request changed")
        return snapshot

    def check_engine(self):
        require(self.args.engine == self.engine_snapshot() and all(
            self.args.engine.get(name) == stamp for name, stamp in self.args.loaded.items()), "engine changed")

    def recheck(self, compare=None):
        require(self.object_store() == self.objects, "Git object store changed")
        require(self.tree_id() == self.tree and self.inventory() == self.items, "pinned tree changed")
        self.check_source(self.root, checkout=True)
        if compare is None:
            self.check_engine()
        else:
            # The engine comparison also checks loaded code, recipes and patches.
            compare()
            require(os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "") == self.request, "LLVM request changed")
        require(self.git("rev-parse", "--verify", "HEAD^{commit}") == self.head.encode() + b"\n",
                "HEAD changed during verification")
        self.check_time()

    @contextlib.contextmanager
    def workspace(self):
        path = Path(tempfile.mkdtemp(prefix="kervlo-", dir=self.temporary))
        stamp = path.lstat()
        try:
            yield path
        finally:
            self.check_idle()
            require(self.recovered and os.path.samestat(path.lstat(), stamp) and stamp.st_uid == os.getuid()
                    and shutil.rmtree.avoids_symlink_attacks, "temporary ownership or recovery uncertain")
            shutil.rmtree(path)
            require(not os.path.lexists(path), "temporary cleanup incomplete")

    def archive(self, work):
        # Read only the original object store. Exclude local archive filters,
        # remote configuration, worktree attributes and repository hooks.
        objects = self.object_store()
        require(objects == self.objects, "Git object store changed")
        view = work / "git"
        view.mkdir()
        (view / "refs").mkdir()
        (view / "objects").mkdir()
        (view / "HEAD").write_text(self.head + "\n")
        if len(self.head) == 64:
            (view / "config").write_text("[core]\nrepositoryFormatVersion = 1\n[extensions]\nobjectFormat = sha256\n")
        env = dict(GIT, GIT_DIR=str(view), GIT_OBJECT_DIRECTORY=str(objects))
        # ZipExtFile may clip decompressed output at the advertised size.
        # Ask Git for stored entries so the entire payload has a known extent.
        return self.git("archive", "--format=zip", "-0", self.head, env=env)

    def extract(self, raw, root):
        directories = parents(self.items)
        expected = set(self.items) | {name + "/" for name in directories}
        root.mkdir()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            require(archive.comment == self.head.encode() and len(names) == len(expected)
                    and set(names) == expected, "ZIP identity or inventory mismatch")
            check_zip_layout(raw, archive, self.check_time)
            for name in sorted(directories):
                self.check_time()
                (root / name).mkdir()
            for item in archive.infolist():
                self.check_time()
                mode = item.external_attr >> 16
                require(item.orig_filename == item.filename and not item.flag_bits & 1
                        and item.compress_type == zipfile.ZIP_STORED
                        and item.compress_size == item.file_size, "unsafe ZIP record")
                if item.is_dir():
                    require(item.file_size == item.CRC == 0 and (not mode or stat.S_ISDIR(mode)),
                            "invalid ZIP directory")
                    with archive.open(item) as source:
                        require(not source.read(1), "nonempty ZIP directory")
                    continue
                name = item.filename
                wanted, oid, size = self.items[name]
                require((not mode or stat.S_ISREG(mode)) and bool(mode & 0o111) == (wanted == "100755")
                        and item.file_size == size, "ZIP file mode or size mismatch")
                with tempfile.NamedTemporaryFile(dir=root.parent) as target:
                    with archive.open(item) as source:
                        blob(source, size, oid, self.check_time, target)
                    target.flush()
                    os.fchmod(target.fileno(), 0o700 if wanted == "100755" else 0o600)
                    staged = os.fstat(target.fileno())
                    require(staged.st_nlink == 1 and staged.st_size == size
                            and os.path.samestat(staged, os.lstat(target.name)), "ZIP staging file changed")
                    self.check_time()
                    # Link exclusively. The temporary name disappears before the final inventory scan.
                    os.link(target.name, root / name, follow_symlinks=False)
                published = (root / name).lstat()
                require(os.path.samestat(staged, published) and published.st_nlink == 1, "ZIP entry replaced")
        self.check_source(root)
