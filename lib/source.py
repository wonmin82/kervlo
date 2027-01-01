"""HTTPS, SHA-256, and a restricted tar extraction policy."""

from contextvars import ContextVar
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unicodedata
from urllib.parse import urlsplit


# Only the parent test runner installs a meter. No state crosses a lock
# boundary and no prior digest is used to authorize a later operation.
AUDIT_METER = ContextVar("audit_meter", default=None)


def audit_checkpoint(location, size=0):
    meter = AUDIT_METER.get()
    if meter is not None:
        meter(location, size)


def digest(path):
    with path.open("rb") as stream:
        return stream_digest(stream)


def stream_digest(stream):
    sha = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        sha.update(chunk)
        audit_checkpoint("hash", len(chunk))
    return sha.hexdigest()


def valid_input_path(key):
    return (isinstance(key, str) and all(part not in (".", "..") and re.fullmatch(r"[A-Za-z0-9_+.-]+", part)
                                         for part in key.split("/")))


def engine_digests(root, *, candidate=None):
    """Hash the complete executable tree, including unused policies and fixture data."""
    if root.resolve(strict=True) != root:
        raise ValueError("noncanonical engine root")
    files = {}

    def collect(path):
        info = path.lstat()
        relative = path.relative_to(root).as_posix()
        if stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise ValueError("unsafe engine input")
        if candidate is not None:
            candidate.engine_entry(relative, info)
        if path.name in ("__pycache__", ".pytest_cache", ".mypy_cache", ".DS_Store", "docs", ".vscode") or (
                path.name.endswith((".pyc", ".pyo", "~", ".swp", ".tmp", ".md", ".rst", ".schema.json"))):
            return
        if not valid_input_path(relative):
            raise ValueError("invalid engine input path")
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                collect(child)
        else:
            if path.resolve(strict=True) != path or info.st_nlink != 1:
                raise ValueError("unsafe engine file")
            files[relative] = (digest(path) if candidate is None else
                               candidate.engine_digest(path, relative, info))
            if not os.path.samestat(info, path.lstat()):
                raise ValueError("engine file replaced")

    # Preflight and receipt readers can encounter a new name between
    # checkout checks. Filesystem exceptions can contain that name too.
    try:
        for name in ("bin", "lib", "fixtures"):
            path = root / name
            if name != "fixtures" or os.path.lexists(path):
                collect(path)
    except (OSError, RuntimeError):
        raise ValueError("cannot inspect engine input") from None
    if not {"bin/kervlo", "lib/kervlo.py", "lib/build.sh"} <= files.keys():
        raise ValueError("missing engine entry point or worker")
    return dict(sorted(files.items()))


def patch_path(root, name, version, patch):
    path = root / "patches" / name / version / patch
    if not path.is_file() or path.is_symlink() or path.resolve(strict=True) != path or root not in path.parents:
        raise ValueError(f"missing or unsafe patch: {path}")
    return path


def https(url, field="source"):
    """Report only a trusted field label, even when urllib includes input in a parse error."""
    if not isinstance(url, str) or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise ValueError(f"{field}: invalid URL text")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        # Raise outside the handler so no parser exception is attached to the public error.
        reason = "invalid URL authority or port"
    else:
        if parts.username is not None or parts.password is not None:
            reason = "URL credentials are not permitted"
        elif (parts.scheme != "https" or not host or port not in (443, None)
              or parts.netloc.endswith(":") or parts.fragment):
            reason = "expected an official HTTPS URL on port 443 without a fragment"
        else:
            return url
    raise ValueError(f"{field}: {reason}")


def curl(url, *args):
    return ["curl", "-q", "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--tlsv1.2",
            "--max-redirs", "5", "--connect-timeout", "20", *args, "--", https(url)]


def transfer(url, output, operation, *limits):
    """Only the caller's package and field label may reach logs, never curl's argv or stderr."""
    command = curl(url, *limits)
    try:
        status = subprocess.run(command, stdout=output, stderr=subprocess.DEVNULL, check=False).returncode
    except (OSError, ValueError, subprocess.SubprocessError):
        # Discard any launch exception before constructing a public error.
        pass
    else:
        if status:
            raise subprocess.CalledProcessError(status, f"curl {operation}")
        return
    raise OSError(f"could not run curl for {operation}")


def metadata(url, name):
    with tempfile.TemporaryFile() as output:
        transfer(url, output, f"metadata {name}.upstream", "--max-time", "40", "--max-filesize", "1048576")
        output.seek(0)
        data = output.read(1048577)
    if len(data) > 1048576:
        raise ValueError("upstream metadata exceeds 1 MiB")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    raise ValueError(f"{name}.upstream: invalid UTF-8 metadata")


def archive(store, url, checksum, field):
    with store.download(checksum) as (target, stream):
        if stream is not None:
            transfer(url, stream, f"download {field}", "--max-time", "3600")
    return target


def components(value):
    if (re.match(r"^(?:/|[A-Za-z]:)", value) or "\\" in value
            or any(unicodedata.category(char) in ("Cc", "Cs") for char in value)):
        raise ValueError(f"unsafe archive path: {value!r}")
    return [part for part in value.split("/") if part]


def archive_links(members, directories, single_root):
    """Resolve link targets in the validated namespace, without touching the filesystem."""
    def symbolic(name, chain, budget):
        budget[0] -= 1
        if name in chain or budget[0] < 0:
            raise ValueError(f"cyclic or excessive archive symbolic links: {'/'.join(name)}")
        member = members[name]
        parts = components(member.linkname)
        if not parts:
            raise ValueError(f"empty archive link: {member.name!r}")
        if member.linkname.endswith("/"):
            parts.append(".")
        target = name[:-1]
        for part in parts:
            if target not in directories:
                raise ValueError(f"archive link traverses a non-directory: {member.name!r}")
            if part == "..":
                if len(target) <= int(single_root):
                    raise ValueError(f"archive link escapes source root: {member.name!r}")
                target = target[:-1]
            elif part != ".":
                target += (part,)
                entry = members.get(target)
                if entry is not None and entry.issym():
                    target = symbolic(target, (*chain, name), budget)
        if target not in directories and target not in members:
            raise ValueError(f"unresolved archive symbolic link: {member.name!r}")
        return target

    hardlinks = {}
    for name, member in members.items():
        if member.issym():
            symbolic(name, (), [40])
        elif member.islnk():
            target = name
            seen = set()
            while members[target].islnk():
                if target in seen:
                    raise ValueError(f"cyclic archive hard link: {member.name!r}")
                seen.add(target)
                path = members[target].linkname
                target = tuple(part for part in components(path) if part != ".")
                if (target not in members or ".." in target or path.endswith("/")
                        or (single_root and target[0] != name[0])):
                    raise ValueError(f"unsafe archive hard link: {member.name!r}")
            if not members[target].isfile():
                raise ValueError(f"archive hard link must target a regular file: {member.name!r}")
            hardlinks[name] = target
    return hardlinks


def extract(source, destination, *, single_root=True):
    """Validate the complete member namespace before creating any entries."""
    with tarfile.open(source, mode="r:*", errorlevel=2) as archive_file:
        members = {}
        directories = {()}
        folded = {}
        for member in archive_file:
            name = tuple(part for part in components(member.name) if part != ".")
            if ".." in name or name in members or (not name and not member.isdir()):
                raise ValueError(f"unsafe or duplicate archive entry: {member.name!r}")
            if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE,
                                   tarfile.SYMTYPE, tarfile.LNKTYPE):
                raise ValueError(f"unsupported archive entry type: {member.name!r}")
            if member.mode & 0o7000:
                raise ValueError(f"privileged archive mode: {member.name!r}")
            for length in range(1, len(name) + 1):
                prefix = name[:length]
                key = unicodedata.normalize("NFD", "/".join(prefix).casefold())
                if folded.setdefault(key, prefix) != prefix:
                    raise ValueError(f"ambiguous archive path: {member.name!r}")
                if length < len(name) or member.isdir():
                    directories.add(prefix)
            members[name] = member
        roots = {name[0] for name in members if name}
        if not roots or (single_root and len(roots) != 1):
            raise ValueError("source archive must have one top-level directory")
        for name, member in members.items():
            if (name in directories or (single_root and len(name) == 1)) and not member.isdir():
                raise ValueError(f"archive directory/type collision: {member.name!r}")
        hardlinks = archive_links(members, directories, single_root)
        for name in sorted(directories - {()}):
            destination.joinpath(*name).mkdir()
        for name, member in members.items():
            if member.isfile():
                path = destination.joinpath(*name)
                with archive_file.extractfile(member) as stream, path.open("xb") as output:
                    shutil.copyfileobj(stream, output)
                path.chmod(0o600 | (member.mode & 0o155))
                os.utime(path, (member.mtime, member.mtime))
        # Copy validated hard links and create symbolic links only after all file writes.
        for name, target in hardlinks.items():
            path = destination.joinpath(*name)
            with destination.joinpath(*target).open("rb") as stream, path.open("xb") as output:
                shutil.copyfileobj(stream, output)
            member = members[target]
            path.chmod(0o600 | (member.mode & 0o155))
            os.utime(path, (member.mtime, member.mtime))
        for name, member in members.items():
            if member.issym():
                destination.joinpath(*name).symlink_to(member.linkname)
        return destination / next(iter(roots)) if single_root else destination
