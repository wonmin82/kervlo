"""Validate the running interpreter and publish the user setting and CLI link."""

import fcntl
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import sys

import console

from dev_records import publish_once
from dev_runs import managed_name, outside
from host_tools import SYSTEM_PATH, host_file
from store import directory, lookup, mode_safe_home, opened_directory, require


def portable(value):
    return (isinstance(value, str) and len(value) <= 4095 and value.strip("/")
            and re.fullmatch(r"/[A-Za-z0-9_./+-]+", value)
            and not {".", ".."}.intersection(value.split("/")))


def stable_location(path):
    folder = path.parent
    require(not any(managed_name(parent, "shims") for parent in path.parents)
            and not (managed_name(folder.parent, ".venv") and managed_name(folder, "bin"))
            and lookup(folder / "pyvenv.cfg") is None and lookup(folder.parent / "pyvenv.cfg") is None,
            "Python must be outside virtual environments and dynamic shims")


def identity(info):
    fields = (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid)
    if stat.S_ISDIR(info.st_mode):
        return fields
    return (*fields, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def interpreter(selected):
    entries = []

    def observe(path, info):
        entries.append((path, identity(info)))

    require(portable(selected) and portable(sys.executable), "unsupported selected or running Python path")
    for name in dict.fromkeys((selected, sys.executable)):
        path = Path(name)
        stable_location(path)
        resolved = host_file(path, executable=True, observe=observe, check_path=stable_location)
        stable_location(resolved)
        require(resolved.samefile(sys.executable), "selected and running Python differ")
    return entries


def read_setting(path, info):
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 4096, "unsafe Python setting")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        expected = identity(info)
        require(identity(os.fstat(stream.fileno())) == expected, "Python setting replaced before reading")
        data = stream.read(4097)
        require(len(data) == info.st_size and identity(os.fstat(stream.fileno())) == expected
                and identity(path.lstat()) == expected, "Python setting changed while reading")
    value = data.removesuffix(b"\n").decode("ascii", errors="replace")
    require(portable(value), "invalid Python setting")
    return value


def destinations(home, setting, link, target):
    outside(home)
    require(mode_safe_home() == home, "HOME changed during setup")
    state = {home: identity(directory(home))}
    for leaf in (setting, link):
        for parent in (leaf.parent.parent, leaf.parent):
            state[parent] = None
            if lookup(parent) is not None:
                info = directory(parent)
                if parent == setting.parent:
                    require(stat.S_IMODE(info.st_mode) == 0o700, "expected ~/.config/kervlo mode 0700")
                require(os.access(parent, os.X_OK), "inaccessible setup directory")
                state[parent] = identity(info)
    info = target.lstat()
    require(target.resolve(strict=True) == target and stat.S_ISREG(info.st_mode)
            and info.st_uid in (0, os.getuid()) and not info.st_mode & 0o7022 and os.access(target, os.X_OK),
            "unsafe checkout launcher")
    state[target] = identity(info)
    info = lookup(setting)
    state[setting] = None if info is None else (identity(info), read_setting(setting, info))
    info = lookup(link)
    if info is not None:
        require(stat.S_ISLNK(info.st_mode) and info.st_uid == os.getuid()
                and os.readlink(link) == str(target) and link.samefile(target), "preserved conflicting CLI path")
    state[link] = None if info is None else identity(info)
    return state


def write_parent(path, state):
    while state[path] is None:
        path = path.parent
    require(os.access(path, os.R_OK | os.W_OK | os.X_OK), f"setup directory is not writable: {path}")


def make_parents(path, state, recheck):
    for parent in (path.parent.parent, path.parent):
        if state[parent] is None:
            with opened_directory(parent.parent) as fd:
                recheck()
                os.mkdir(parent.name, mode=0o700, dir_fd=fd)
                state[parent] = identity(directory(parent, private=True))
                require(state[parent] == identity(os.stat(parent.name, dir_fd=fd, follow_symlinks=False)),
                        "created directory changed")
    recheck()
    write_parent(path.parent, state)


def publish_setting(path, value, state, recheck):
    make_parents(path, state, recheck)
    data = (value + "\n").encode("ascii")
    temp = path.with_name(".python-" + secrets.token_hex(16))
    with opened_directory(path.parent) as fd:
        recheck()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(temp.name, flags, 0o600, dir_fd=fd), "wb") as stream:
            created = os.fstat(stream.fileno())
            try:
                stream.write(data)
                stream.flush()
                written = os.fstat(stream.fileno())
                require(os.path.samestat(created, written) and written.st_size == len(data)
                        and read_setting(temp, written) == value, "invalid temporary Python setting")

                def before_publish():
                    recheck()
                    require(identity(os.stat(temp.name, dir_fd=fd, follow_symlinks=False)) == identity(written),
                            "temporary setting replaced")

                if state[path] is None:
                    try:
                        publish_once(fd, temp.name, path.name, checkpoint=before_publish)
                    except (AttributeError, ImportError) as error:
                        raise ValueError("exclusive setting publication unavailable") from error
                else:
                    before_publish()
                    os.replace(temp.name, path.name, src_dir_fd=fd, dst_dir_fd=fd)
            finally:
                current = lookup(temp, fd)
                if current is not None and os.path.samestat(current, created):
                    os.unlink(temp.name, dir_fd=fd)
            installed = os.fstat(stream.fileno())
            require(installed.st_nlink == 1 and os.path.samestat(installed, path.lstat()),
                    "published Python setting changed")
            state[path] = (identity(installed), value)
    recheck()


def setup(root, home, host, requested, shellenv):
    target = root / "bin/kervlo"
    link = home / ".local/bin/kervlo"
    setting = home / ".config/kervlo/python"
    state = destinations(home, setting, link, target)
    saved = state[setting][1] if state[setting] else None
    if requested is not None:
        source, selected = "registration", requested
    elif saved:
        source, selected = "saved", saved
    else:
        source, selected = "system", shutil.which("python3", path=SYSTEM_PATH)
    engine = interpreter(selected)
    save = requested is not None and requested != saved
    install = state[link] is None

    def recheck():
        require(interpreter(selected) == engine and destinations(home, setting, link, target) == state,
                "setup paths changed during validation")

    recheck()
    if save:
        write_parent(setting.parent, state)
    if install:
        write_parent(link.parent, state)
    if save or install:
        # The same existing directory serializes link-only and registration runs.
        with opened_directory(home) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            recheck()
            try:
                if save:
                    publish_setting(setting, selected, state, recheck)
                if install:
                    make_parents(link, state, recheck)
                    with opened_directory(link.parent) as parent:
                        recheck()
                        os.symlink(target, link.name, dir_fd=parent)
                        state[link] = identity(link.lstat())
                recheck()
            except (OSError, ValueError, RuntimeError, KeyboardInterrupt) as error:
                items = []
                if save and state[setting] and state[setting][1] == selected:
                    items.append(("Saved", "Python selection"))
                items.extend([("Interrupted" if isinstance(error, KeyboardInterrupt) else "Error",
                               "Setup did not complete"), ("Path", link),
                              ("Impact", "CLI link status unknown"), None,
                              ("Next", "Inspect the destination before retrying from the original checkout."),
                              ("", "./bin/kervlo setup", "copy")])
                try:
                    console.deliver(sys.stderr, console.screen("Setting up Kervlo", items, sys.stderr))
                    error.reported = True
                except console.DeliveryError:
                    pass
                raise

    items = [("Python", f"{source}   {sys.version.split()[0]}   {host['arch']}"),
             ("Selected", selected, "copy"), ("Executable", sys.executable, "copy"),
             ("Saved" if save else "Setting", "Python selection" if save else "unchanged" if saved else "absent"),
             ("Path", setting), ("Installed" if install else "Unchanged", link, "copy")]
    console.deliver(sys.stdout, console.screen("Setting up Kervlo", items, sys.stdout))
    try:
        shellenv(home)
    except (OSError, ValueError, RuntimeError) as error:
        raise ValueError(f"public paths failed validation. Setup changes retained. Inspect the profile: {error}") from error
    print(console.rows([("Pass", "Public paths verified")], sys.stdout))
