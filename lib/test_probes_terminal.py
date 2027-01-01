"""Controllers for private tmux servers and MC's interactive commands."""

import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
import time

from host_tools import check_host_permissions, host_file, resolve_host_path
from source import digest
from store import lookup, opened_directory
from test_runtime import Unavailable, Unsafe, check, guard
from test_probes_transfer import endpoint, required, user_name


TERMINFO_DIRS = "/usr/share/terminfo:/lib/terminfo:/etc/terminfo"


ENTRY_LIMIT = 32768
LEGACY_LIMIT = 4096
NAME_LIMIT = 128


def valid_fields(data, start, flags, numbers, width):
    numeric = (start + flags + 1) & ~1
    if numeric + numbers * width > len(data) or any(data[start + flags:numeric]):
        return False
    if any(flag not in (0, 1, 254) for flag in data[start:start + flags]):
        return False
    fmt = "<h" if width == 2 else "<i"
    return all(value >= -2 for value, in struct.iter_unpack(fmt, data[numeric:numeric + numbers * width]))


def valid_extension(data, end, width):
    # term(5) extended storage is independent of the numeric width.
    start = (end + 1) & ~1
    if start + 10 > len(data) or any(data[end:start]):
        return False
    flags, numbers, strings, items, size = struct.unpack_from("<5h", data, start)
    count = flags + numbers + strings
    if min(flags, numbers, strings, items, size) < 0 or not count:
        return False
    start += 10
    offsets = ((start + flags + 1) & ~1) + numbers * width
    table = offsets + 2 * (strings + count)
    if table + size != len(data) or not valid_fields(data, start, flags, numbers, width):
        return False
    # Value offsets start at the table. Name offsets restart at the end
    # of the packed values. Cancelled strings occupy no table item.
    cursor = table
    used = 0
    for offset, in struct.iter_unpack("<h", data[offsets:offsets + 2 * strings]):
        if offset in (-1, -2):
            continue
        if offset != cursor - table:
            return False
        cursor = data.find(b"\0", cursor) + 1
        if not cursor:
            return False
        used += 1
    if items != count + used:
        return False
    names = cursor
    for offset, in struct.iter_unpack("<h", data[offsets + 2 * strings:table]):
        if offset != cursor - names:
            return False
        end = data.find(b"\0", cursor)
        if end <= cursor:
            return False
        cursor = end + 1
    return cursor == len(data)


def entry_capabilities(data, wide):
    if not 12 <= len(data) <= ENTRY_LIMIT:
        return None
    magic, names, flags, numbers, strings, size = struct.unpack_from("<6h", data)
    if magic not in (0x011A, 0x021E) or not 2 <= names <= NAME_LIMIT or min(flags, numbers, strings, size) < 0:
        return None
    start = 12 + names
    if start > len(data) or data.find(b"\0", 12, start) != start - 1:
        return None
    width = 2 if magic == 0x011A else 4
    if not valid_fields(data, start, flags, numbers, width):
        return None
    if any(flag == 1 for flag in data[start:start + flags][6:8]):
        return None  # Generic or hardcopy terminal.
    numeric = (start + flags + 1) & ~1
    offsets = numeric + numbers * width
    table = offsets + strings * 2
    # clear_screen (5) for interactive use, cursor_address (10) for lookup.
    index = 5 if wide else 10
    if table + size > len(data) or strings <= index:
        return None
    base_end = table + size
    if base_end == len(data):
        if magic == 0x011A and base_end > LEGACY_LIMIT:
            return None
    elif not valid_extension(data, base_end, width):
        return None
    if not size or data[base_end - 1] != 0:
        return None
    if any(value < -2 or value >= size for value, in struct.iter_unpack("<h", data[offsets:table])):
        return None
    if not wide and (not numbers or int.from_bytes(data[numeric:numeric + width], "little", signed=True) <= 0):
        return None
    offset, = struct.unpack_from("<h", data, offsets + index * 2)
    if not 0 <= offset < size:
        return None
    end = data.find(b"\0", table + offset, table + size)
    if end <= table + offset:
        return None
    values = {"EXPECTED_CAP": data[table + offset:end].hex()}
    if not wide:
        values["EXPECTED_COLS"] = str(int.from_bytes(data[numeric:numeric + width], "little", signed=True))
    return values


def terminal_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_terminal(rt, root, base, entries, observed):
    path = next(iter(entries.values()))
    expected = observed[path]

    def validate(fd=None):
        guard(resolve_host_path(root) == base and all(host_file(alias) == target for alias, target in entries.items()),
              "terminal database alias changed")
        for component, stamp in observed.items():
            guard(terminal_stamp(component.lstat()) == terminal_stamp(stamp), "terminal database path changed")
        if fd is not None:
            actual = os.fstat(fd)
            check_host_permissions(path, actual)
            guard(terminal_stamp(actual) == terminal_stamp(expected), "terminal database file changed")

    rt.authorize()
    try:
        validate()
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except PermissionError as error:
            validate()
            raise Unavailable("system terminal entry inaccessible") from error
        try:
            validate(fd)
            data = os.read(fd, ENTRY_LIMIT + 1)
            guard(len(data) == min(expected.st_size, ENTRY_LIMIT + 1), "short terminal database read")
            validate(fd)
        finally:
            os.close(fd)
        for component, stamp in observed.items():
            prior = rt.pinned.setdefault(component, stamp)
            guard(terminal_stamp(prior) == terminal_stamp(stamp), "changed terminal input")
        rt.boundary()
        return data
    except (ValueError, OSError) as error:
        raise Unsafe("terminal database changed during verification") from error


def terminal_entry(rt, term, wide):
    # Inspect the first matching directory entry only. A host curses tool
    # may silently fall through to a different compiled-in database.
    observed = {}

    def observe(component, info):
        prior = observed.setdefault(component, info)
        guard(terminal_stamp(prior) == terminal_stamp(info), "unstable terminal path")

    for directory in TERMINFO_DIRS.split(":"):
        root = Path(directory)
        try:
            host_file(Path(directory + ".db"), observe=observe)
        except FileNotFoundError:
            pass
        else:
            raise Unavailable("hashed terminfo database unsupported")
        entries = {}
        for leaf in (term[0], f"{ord(term[0]):02x}"):
            candidate = root / leaf / term
            try:
                path = host_file(candidate, observe=observe)
            except FileNotFoundError:
                guard(not candidate.is_symlink(), "dangling terminal entry")
                continue
            try:
                base = resolve_host_path(root, observe=observe)
            except OSError as error:
                raise Unsafe("terminal database root changed") from error
            aliases = {"/lib/terminfo": Path("/usr/lib/terminfo"), "/etc/terminfo": Path("/private/etc/terminfo")}
            guard(base in (root, aliases.get(directory)) and path.is_relative_to(base),
                  "terminal entry escaped system database")
            entries[candidate] = path
        if not entries:
            continue
        if len({terminal_stamp(observed[path]) for path in entries.values()}) != 1:
            raise Unavailable("ambiguous terminal database layout")
        data = read_terminal(rt, root, base, entries, observed)
        values = entry_capabilities(data, wide)
        if values is None:
            raise Unavailable("required system terminal capabilities unavailable")
        rt.record(terminal_database=directory)
        return values
    raise Unavailable("system terminal entry unavailable")


def terminal_env(rt, *, wide=True, consumer=False):
    term = rt.equipment.get("term", "xterm")
    pattern = r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}"
    if not isinstance(term, str) or not re.fullmatch(pattern, term):
        raise Unavailable("invalid terminal name")
    rt.authorize()
    rt.attempt()
    try:
        expected = terminal_entry(rt, term, wide)
    except PermissionError as error:
        raise Unavailable("system terminal entry inaccessible") from error
    except ValueError as error:
        raise Unsafe("unsafe terminal database path") from error
    extra = expected if consumer else {}
    if not wide:
        rt.record(term=term, terminfo=True)
        return {"TERM": term, **extra}
    name = rt.equipment.get("locale", "en_US.UTF-8")
    if not isinstance(name, str) or not re.fullmatch(pattern, name):
        raise Unavailable("invalid locale name")
    env = {"LANG": name, "LC_CTYPE": name, "TERM": term}
    command = [sys.executable, "-ISB", "-c",
               "import locale, sys; print(locale.setlocale(locale.LC_CTYPE, sys.argv[1])); "
               "print(locale.getencoding())", name]
    result = rt.run(command, env=env, codes=(0, 1))
    if result.returncode or result.stdout.strip().splitlines()[-1].upper().replace(b"-", b"") != b"UTF8":
        raise Unavailable("UTF-8 locale unavailable")
    rt.record(ctype=name, encoding="UTF-8", term=term, terminfo=True)
    return {**env, **extra}


def socket_length(path, system):
    size = len(os.fsencode(path))
    if size >= (104 if system == "Darwin" else 108):
        raise Unavailable("dedicated socket path too long")
    return size


def verify_tmux_directory(root, stamp):
    info = root.lstat()
    guard(os.path.samestat(stamp, info) and stat.S_ISDIR(info.st_mode)
          and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
          "unsafe tmux directory")


class Server:
    """Keep the server itself as a child (-D), with detached sessions (-d)."""

    def __init__(self, rt, root, stamp, label, env):
        self.rt, self.root, self.stamp, self.env = rt, root, stamp, env
        self.socket = root / label
        self.identity = None
        self.rejected = False
        self.argv = [rt.command("tmux"), "-S", self.socket, "-f", "/dev/null"]
        verify_tmux_directory(root, stamp)
        rt.record(socket=label, path_bytes=socket_length(self.socket, rt.system))
        guard(lookup(self.socket) is None, "socket name occupied")
        self.process = rt.spawn([*self.argv, "-D"], env=env)
        rt.defer(self.close, label=f"tmux {label} server")
        self.ready()
        self.call("new-session", "-d", "-s", "sample", str(rt.host("sleep")), "600")
        self.query()

    def ready(self, cleaning=False):
        limit = time.monotonic() + 3
        while self.process.poll() is None:
            verify_tmux_directory(self.root, self.stamp)
            if lookup(self.socket) is not None:
                self.verify_socket()
                return
            if not cleaning:
                self.rt.remaining()
            if time.monotonic() >= limit:
                break
            time.sleep(.02)
        check(False, "tmux server not ready")

    def verify_socket(self):
        verify_tmux_directory(self.root, self.stamp)
        info = self.socket.lstat()
        guard(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
              and (self.identity is None or os.path.samestat(info, self.identity))
              and self.process.poll() is None, "unconfirmed tmux socket ownership")
        if self.identity is None:
            self.rt.record(socket_path=self.socket, device=info.st_dev, inode=info.st_ino,
                           expected_server=self.process.pid)
            self.identity = info

    def confirm_server(self, cleaning=False):
        guard(not self.rejected, "tmux ownership previously lost")
        self.verify_socket()
        run = self.rt.cleanup_run if cleaning else self.rt.run
        # An interrupted observation has no verdict. Cleanup still has its
        # bounded read-only check. A mismatch is final for this server.
        reply = run([*self.argv, "-N", "display-message", "-p", "#{pid}"], env=self.env)
        self.verify_socket()
        if reply.stdout.strip() != str(self.process.pid).encode():
            self.rejected = True
            raise Unsafe("unowned tmux server")
        self.rt.record(verified_socket=self.socket, owned_server=self.process.pid)

    def call(self, *args, cleaning=False):
        self.confirm_server(cleaning)
        # -N prevents an accidental new server even if the original just exited.
        run = self.rt.cleanup_run if cleaning else self.rt.run
        return run([*self.argv, "-N", *args], env=self.env).stdout.strip()

    def query(self, cleaning=False):
        data = self.call("display-message", "-p", "-t", "sample", "#{pid}:#{session_name}:#{session_attached}",
                         cleaning=cleaning)
        if data != f"{self.process.pid}:sample:0".encode():
            self.rejected = True
            raise Unsafe("wrong server or detached session")
        self.rt.record(owned_server=self.process.pid, detached=True, control_check=cleaning)

    def close(self):
        guard(self.process.poll() is None, "dedicated server exited before shutdown")
        if self.identity is None:
            self.ready(cleaning=True)
        self.call("kill-server", cleaning=True)
        check(self.process.wait(timeout=5) == 0, "tmux shutdown failed")
        # A stopped tmux server can leave its socket name behind. Only remove
        # the entry verified while that exact child was alive.
        with opened_directory(self.root, expected=self.stamp) as fd:
            verify_tmux_directory(self.root, self.stamp)
            info = lookup(self.socket, fd)
            stale = info is not None
            if stale:
                guard(self.identity is not None and stat.S_ISSOCK(info.st_mode)
                      and info.st_uid == os.getuid() and info.st_nlink == 1
                      and os.path.samestat(info, self.identity), "tmux socket changed before removal")
                os.unlink(self.socket.name, dir_fd=fd)
            verify_tmux_directory(self.root, self.stamp)
            guard(lookup(self.socket, fd) is None, "tmux socket not released")
        self.rt.record(server_stopped=self.process.pid, socket_removed=True, socket_unlinked=stale)


def tmux(rt):
    env = terminal_env(rt)
    parent = Path("/tmp").resolve(strict=True)
    info = parent.lstat()
    guard(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and info.st_mode & stat.S_ISVTX,
          "unsafe short socket parent")
    rt.authorize()
    try:
        root = Path(tempfile.mkdtemp(prefix="kv-", dir=parent))
    except OSError as error:
        raise Unavailable("short socket directory unavailable") from error
    stamp = root.lstat()

    def remove():
        verify_tmux_directory(root, stamp)
        root.rmdir()

    rt.defer(remove, label="tmux socket directory")
    rt.record(socket_directory=root, device=stamp.st_dev, inode=stamp.st_ino)
    control = Server(rt, root, stamp, "control", env)
    # Cleanup is LIFO, so verify the control after the target's shutdown,
    # including when setup, a command, or the case itself is interrupted.
    rt.defer(lambda: control.query(cleaning=True), label="tmux control session")
    target = Server(rt, root, stamp, "target", env)
    if rt.fixture == "tmux-utf8":
        target.confirm_server()
        text = "Kervlo-한글"
        rt.pty([*target.argv, "-N", "split-window", "-t", "sample",
                f"printf '%s\\n' '{text}'; exec sleep 600"], env=env)
        check(len(target.call("list-panes", "-t", "sample").splitlines()) == 2, "split failed")
        until = time.monotonic() + 5
        while text.encode() not in target.call("capture-pane", "-p", "-t", "sample").splitlines():
            check(time.monotonic() < until, "Unicode text not captured")
            rt.remaining()
            time.sleep(.05)
        rt.record(panes=2, capture=text)


def mc(rt):
    env = terminal_env(rt)
    settings = rt.home / ".config/mc"
    settings.mkdir(parents=True, mode=0o700)
    config = "[Midnight-Commander]\nconfirm_exit=false\n"
    if rt.fixture == "mc-edit":
        # Select the default help file while retaining the verified UTF-8 character locale.
        env["LC_MESSAGES"] = "C"
        config += "editor_edit_confirm_save=true\n[Layout]\nkeybar_visible=true\nmessage_visible=false\n"
    (settings / "ini").write_text(config)
    source = rt.work / "note"
    quit_key = b"\x1b[21~"
    if rt.fixture == "mc-sftp":
        host, port = endpoint(rt)
        user = user_name(rt)
        directory = rt.home / ".ssh"
        directory.mkdir(mode=0o700)
        identity = directory / "id_rsa"
        rt.pin_file(identity, Path(required(rt, "key")).read_bytes())
        public = rt.run([rt.host("ssh-keygen"), "-y", "-P", "", "-f", identity])
        rt.pin_file(directory / "id_rsa.pub", public.stdout)
        rt.pin_file(directory / "known_hosts", Path(required(rt, "known_hosts")).read_bytes())
        expect = required(rt, "sha256", r"[0-9a-f]{64}")
        # Read-only test account. Only note and .. in its root. Never answer
        # an unknown host, password, or overwrite prompt affirmatively.
        address = f"sftp://{user}@{host}:{port}/"
        rt.pty([rt.command("mc"), "-u", address, rt.work], env=env,
               steps=[(b"note", b"\x1b[F\x1b[15~"), (b"Copy file", b"\r" + quit_key)])
        check(source.is_file() and not source.is_symlink() and digest(source) == expect,
              "wrong SFTP file")
        rt.record(sftp_bytes=source.stat().st_size, digest_match=True)
        return
    source.write_bytes(b"KervloData\n")
    if rt.fixture == "mc-view":
        rt.pty([rt.command("mcview"), source], env=env, steps=[(b"KervloData", b"q")])
        rt.record(viewer="KervloData")
    else:
        # Wait for the dialog title. The editor already shows "Save" in the F2 label.
        rt.pty([rt.command("mcedit"), source], env=env,
               steps=[(b"KervloData", b"X\x1bOQ"), (b"Save file", b"\r" + quit_key)],
               stages=("mc-editor-open", "mc-editor-save", "mc-editor-exit"), step_timeout=20)
        check(source.read_bytes() == b"XKervloData\n", "MC editor bytes differ")
        rt.record(editor_bytes=source.stat().st_size)
        # The help link displays "contents". F10 closes help, then the main
        # panel's F6 label reappears before we can safely send the second F10.
        rt.pty([rt.command("mc"), "-u"], env=env,
               steps=[(b"Quit", b"\x1bOP"), (b"contents", quit_key), (b"RenMov", quit_key)],
               stages=("mc-panel-open", "mc-help-open", "mc-panel-return", "mc-panel-exit"), step_timeout=20)
        rt.record(help="contents")
