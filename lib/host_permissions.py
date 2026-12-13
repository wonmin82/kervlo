"""Validate Linux private-group access for selected host inputs."""

import errno
import grp
import os
import pwd
import re
import stat
from pathlib import Path

from store import require


LOCAL_POSIX_FILESYSTEMS = {"ext4", "xfs", "btrfs"}
ACCESS_ACL = "system.posix_acl_access"


def account_file(name):
    path = Path("/etc") / name
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                f"untrusted local account database: {path}")
        return stream.read()


def require_local_nss():
    settings = {}
    for line in account_file("nsswitch.conf").split("\n"):
        line = line.partition("#")[0].strip(" \t")
        if not re.match(r"^(passwd|group|initgroups)(?=[: \t]|$)", line):
            continue
        key, colon, sources = line.partition(":")
        require(colon and key in {"passwd", "group", "initgroups"} and key not in settings,
                "ambiguous passwd/group/initgroups configuration in /etc/nsswitch.conf")
        settings[key] = sources.split()
    for database in ("passwd", "group", "initgroups"):
        sources = settings.get(database, settings.get("group") if database == "initgroups" else None)
        require(sources == ["files"], f"unsupported NSS configuration for {database} ({sources or 'missing'}); "
                "group write requires the sole 'files' provider")


def account_rows(database, columns, numeric):
    for line in account_file(database).split("\n"):
        if not line or line.startswith("#"):
            continue
        fields = line.split(":")
        require(len(fields) == columns and re.fullmatch(r"[^+\-#,\s][^#,\s]*", fields[0])
                and not re.search(r"[\x00-\x1f\x7f]", line)
                and all(re.fullmatch(r"[0-9]{1,10}", fields[index]) and int(fields[index]) < 2**32 - 1
                        for index in numeric), f"invalid local account record in /etc/{database}")
        yield fields


def require_private_group(uid, gid):
    info = Path("/etc").lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            "untrusted local account directory /etc")
    require_local_nss()
    try:
        user = pwd.getpwuid(uid)
        group = grp.getgrgid(gid)
    except (KeyError, OSError) as error:
        raise ValueError(f"cannot look up current UID {uid} or primary GID {gid} in NSS") from error
    require(user.pw_uid == uid and user.pw_gid == gid and group.gr_gid == gid,
            "process UID or primary GID disagrees with the NSS account records")

    users = [(row[0], int(row[2]), int(row[3])) for row in account_rows("passwd", 7, (2, 3))]
    selected = (user.pw_name, uid, gid)
    require([entry for entry in users if entry[0] == user.pw_name or entry[1] == uid] == [selected],
            "local user record is missing, ambiguous or disagrees with NSS")
    require(all(entry == selected or entry[2] != gid for entry in users),
            "shared primary group: another account has this primary GID")

    groups = [(row[0], int(row[2]), row[3].split(",") if row[3] else [])
              for row in account_rows("group", 4, (2,))]
    require([entry for entry in groups if entry[0] == group.gr_name or entry[1] == gid]
            == [(group.gr_name, gid, group.gr_mem)], "local group record is missing, ambiguous or disagrees with NSS")
    require(all(member == user.pw_name for member in group.gr_mem),
            "shared or unresolved group: a different explicit supplementary member is listed")


def require_local_filesystem(path, device):
    # mountinfo exposes the visible mount's filesystem type and device without an external tool.
    mounts = []
    for line in Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="surrogateescape").split("\n"):
        if not line:
            continue
        before, separator, after = line.partition(" - ")
        fields, filesystem = before.split(), after.split()
        require(separator and len(fields) >= 6 and len(filesystem) == 3,
                "cannot identify ACL semantics: malformed /proc/self/mountinfo")
        mount = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), fields[4]))
        if path == mount or mount in path.parents:
            mounts.append((len(mount.parts), fields[2], filesystem[0]))
    if mounts:
        deepest = max(item[0] for item in mounts)
        selected = [(number, kind) for depth, number, kind in mounts if depth == deepest]
        if len(selected) == 1 and selected[0][0] == f"{os.major(device)}:{os.minor(device)}":
            kind = selected[0][1]
            require(kind in LOCAL_POSIX_FILESYSTEMS, f"unsupported ACL filesystem {kind!r}")
            return
    raise ValueError("cannot identify ACL semantics: no unambiguous mount matches the host path and device")


def require_no_access_acl(path):
    require(hasattr(os, "getxattr") and hasattr(os, "listxattr"), "POSIX access ACL inspection unavailable in Python")
    try:
        os.getxattr(path, ACCESS_ACL, follow_symlinks=False)
    except OSError as error:
        if error.errno != errno.ENODATA:
            raise ValueError(f"POSIX access ACL inspection unavailable: {error.strerror}") from error
        # ENODATA can also mean that an attribute is hidden. Check the listing as well.
        try:
            attributes = os.listxattr(path, follow_symlinks=False)
        except OSError as error:
            raise ValueError(f"POSIX access ACL listing unavailable: {error.strerror}") from error
        require(ACCESS_ACL not in attributes, "POSIX access ACL is listed but cannot be read")
        return
    raise ValueError("an extended POSIX access ACL is present")
