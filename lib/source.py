"""HTTPS, SHA-256, and a restricted tar extraction policy."""

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def https(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.port not in (443, None) or parts.fragment or re.search(r"\s", url)):
        raise ValueError(f"expected an official HTTPS URL, got {url!r}")
    return url


def curl(url, *args):
    return ["curl", "-q", "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--tlsv1.2",
            "--max-redirs", "5", "--connect-timeout", "20", *args, "--", https(url)]


def metadata(url):
    args = curl(url, "--max-time", "40", "--max-filesize", "1048576")
    with tempfile.TemporaryFile() as output:
        subprocess.run(args, stdout=output, check=True)
        output.seek(0)
        data = output.read(1048577)
    if len(data) > 1048576:
        raise ValueError("upstream metadata exceeds 1 MiB")
    return data.decode("utf-8")


def archive(cache, url, checksum, regular):
    target = cache / checksum
    if os.path.lexists(target):
        regular(target)
        if digest(target) == checksum:
            return target
        raise ValueError(f"cache checksum mismatch: {target}. Run kervlo clean and retry.")
    fd, temporary = tempfile.mkstemp(prefix=".part-", dir=cache)
    try:
        with os.fdopen(fd, "wb") as stream:
            subprocess.run(curl(url, "--max-time", "3600"), stdout=stream, check=True)
        if digest(Path(temporary)) != checksum:
            raise ValueError(f"download checksum mismatch: {url}")
        if os.path.lexists(target):
            raise ValueError(f"cache entry appeared while downloading: {target}")
        os.rename(temporary, target)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)
    return target


def verify_signature(artifact, url, fingerprint, verifier, keyring, work):
    key_home = work / "gpg"
    key_home.mkdir(exist_ok=True)
    signature_path = key_home / "signature"
    with signature_path.open("xb") as stream:
        subprocess.run(curl(url, "--max-time", "40", "--max-filesize", "65536"),
                       stdout=stream, check=True)
    status = subprocess.check_output(
        [verifier, "--homedir", str(key_home), "--keyring", keyring, "--status-fd", "1",
         str(signature_path), str(artifact)], text=True,
    )
    signatures = [line.split() for line in status.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    if not any(fingerprint in (fields[2], fields[-1]) for fields in signatures):
        raise ValueError(f"signature did not match the pinned upstream signer: {url}")


def components(value):
    if value.startswith("/") or "\\" in value or re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError(f"unsafe archive path: {value!r}")
    return [part for part in value.split("/") if part not in ("", ".")]


def extract(source, destination, *, single_root=True):
    """Validate the complete member namespace before creating any entries."""
    with tarfile.open(source, mode="r:*", errorlevel=2) as archive_file:
        members = {}
        for member in archive_file:
            name = tuple(components(member.name))
            if not name and member.isdir():
                continue
            if not name or ".." in name or name in members:
                raise ValueError(f"unsafe or duplicate archive entry: {member.name!r}")
            if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE):
                raise ValueError(f"unsupported archive entry type: {member.name!r}")
            if member.mode & 0o7000:
                raise ValueError(f"privileged archive mode: {member.name!r}")
            members[name] = member
        roots = {name[0] for name in members}
        if not roots or (single_root and len(roots) != 1):
            raise ValueError("source archive must have one top-level directory")
        for name, member in members.items():
            if (len(name) == 1 and not member.isdir()) or any(
                    parent in members and not members[parent].isdir()
                    for parent in (name[:i] for i in range(1, len(name)))):
                raise ValueError(f"archive entry descends through a non-directory: {member.name!r}")
            if member.issym():
                link_parts = components(member.linkname)
                if not link_parts:
                    raise ValueError(f"empty archive link: {member.name!r}")
                target = list(name[:-1])
                for part in link_parts:
                    if part == "..":
                        if len(target) <= 1:
                            raise ValueError(f"archive link escapes source root: {member.name!r}")
                        target.pop()
                    else:
                        target.append(part)
                    if members.get(tuple(target)) and members[tuple(target)].issym():
                        raise ValueError(f"archive link traverses another link: {member.name!r}")
                if not target or target[0] != name[0]:
                    raise ValueError(f"archive link escapes source root: {member.name!r}")
        # Materialize regular files and directories before adding any links.
        for name, member in members.items():
            path = destination.joinpath(*name)
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive_file.extractfile(member) as stream, path.open("xb") as output:
                    shutil.copyfileobj(stream, output)
                path.chmod(0o600 | (member.mode & 0o155))
                os.utime(path, (member.mtime, member.mtime))
        for name, member in members.items():
            if member.issym():
                path = destination.joinpath(*name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(member.linkname)
        return destination / next(iter(roots)) if single_root else destination
