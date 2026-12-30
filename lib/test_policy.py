"""Select a dedicated test policy without accepting caller-supplied paths."""

from contextlib import contextmanager
import os
from pathlib import Path
import pwd
import stat
import sys

from store import UID, lookup, require, same_directory


SYSTEM_POLICY = Path("/private/etc" if sys.platform == "darwin" else "/etc") / "kervlo/build-test.json"
POLICY_LIMIT = 1 << 20


def system_policy_present():
    # Only an absent entry can delegate to the Linux account. Never catch
    # access, validation or decoding failures to try another policy.
    for directory in reversed(SYSTEM_POLICY.parents):
        info = lookup(directory)
        if info is None and directory == SYSTEM_POLICY.parent:
            return False
        require(info and stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                "untrusted system policy directory")
    return lookup(SYSTEM_POLICY) is not None


def account_policy_path():
    require(sys.platform == "linux" and UID == os.geteuid() != 0, "expected a non-root Linux test account")
    value = pwd.getpwuid(UID).pw_dir
    home = Path(value)
    require(home.is_absolute() and home.anchor == "/" and home != Path("/") and ".." not in home.parts
            and str(home) == value, "invalid test account home")
    return home / ".config/kervlo/build-test.json"


@contextmanager
def account_directory(path, *, create=False):
    """Pin each directory relative to its verified parent. Never repair existing permissions."""
    home = path.parents[2]
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for directory in reversed(path.parents):
            if directory != Path("/"):
                if create and directory in (path.parents[1], path.parent):
                    try:
                        os.mkdir(directory.name, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                child = os.open(directory.name, flags, dir_fd=fd)
                os.close(fd)
                fd = child
            info = os.fstat(fd)
            owners = (0, UID) if directory in home.parents else (UID,)
            require(info.st_uid in owners and not info.st_mode & 0o7022, "untrusted account policy directory")
            if directory == path.parent:
                require(stat.S_IMODE(info.st_mode) == 0o700, "expected mode 0700 on .config/kervlo")
        require(same_directory(path.parent, fd), "account policy directory changed")
        yield fd
    finally:
        os.close(fd)


def read_policy(path, owner, *, fd=None):
    name = path if fd is None else path.name
    expected = os.stat(name, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISREG(expected.st_mode) and expected.st_uid == owner and not expected.st_mode & 0o7022
            and expected.st_nlink == 1 and expected.st_size <= POLICY_LIMIT, "untrusted test policy")
    if owner != 0:
        require(stat.S_IMODE(expected.st_mode) == 0o600, "expected mode 0600 on account policy")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(os.path.samestat(expected, info) and expected.st_ctime_ns == info.st_ctime_ns,
                "test policy changed before opening")
        content = stream.read(info.st_size + 1)
        latest = path.lstat()
        require(os.path.samestat(info, latest) and latest.st_ctime_ns == info.st_ctime_ns
                and len(content) == info.st_size, "test policy changed while reading")
        return content


def policy_bytes():
    if system_policy_present():
        return SYSTEM_POLICY, read_policy(SYSTEM_POLICY, 0)
    path = account_policy_path()
    with account_directory(path) as fd:
        content = read_policy(path, UID, fd=fd)
        require(same_directory(path.parent, fd) and not system_policy_present(), "policy source changed")
        return path, content
