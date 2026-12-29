"""Restricted transfer fixtures. Only the operator can supply test endpoints."""

import gzip
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import socket
import stat
import threading
import uuid

from host_tools import SYSTEM_PATH
from source import digest
from test_runtime import Unsafe, Unavailable, check, guard


def required(rt, key, pattern=None):
    value = rt.equipment.get(key)
    if not isinstance(value, str) or not value or (pattern and not re.fullmatch(pattern, value)):
        raise Unavailable(f"missing or invalid equipment field {key}")
    return value


def endpoint(rt):
    host = required(rt, "host")
    port = rt.equipment.get("port")
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError as error:
        raise Unavailable("literal test IPv4 address required") from error
    if (address.is_multicast or address.is_unspecified or host == "255.255.255.255"
            or type(port) is not int or not 1 <= port <= 65535):
        raise Unavailable("invalid test endpoint")
    return host, port


def user_name(rt):
    return required(rt, "user", r"[a-z_][a-z0-9_-]{0,30}")


def restricted(rt):
    if rt.equipment.get("redirect_blocked") != 1:
        raise Unavailable("dedicated host must block off-target connections")


BODY = b"Kervlo\x00fixture\r\n"


def loopback(rt, args):
    """Accept one bounded GET and close the listener on every exit path."""
    rt.authorize()
    complete = threading.Event()
    stop = threading.Event()
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(.1)
        except OSError as error:
            raise Unavailable("loopback HTTP unavailable") from error
        port = listener.getsockname()[1]
        rt.record(loopback_port=port)

        def serve():
            try:
                while not stop.is_set():
                    try:
                        peer, _ = listener.accept()
                        break
                    except TimeoutError:
                        continue
                else:
                    return
                with peer:
                    peer.settimeout(1)
                    request = bytearray()
                    while b"\r\n\r\n" not in request:
                        if len(request) >= 8192 or stop.is_set():
                            return
                        chunk = peer.recv(1024)
                        if not chunk:
                            return
                        request.extend(chunk)
                    if not request.startswith(b"GET /fixture HTTP/1."):
                        return
                    peer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                                 + str(len(BODY)).encode() + b"\r\n\r\n" + BODY)
                    complete.set()
            except OSError:
                return

        worker = threading.Thread(target=serve)

        def confirm_shutdown():
            guard(not worker.is_alive() and listener.fileno() == -1, "unconfirmed HTTP cleanup")

        rt.defer(confirm_shutdown, label="HTTP listener")
        worker.start()
        try:
            rt.run([*args, f"http://127.0.0.1:{port}/fixture"])
        finally:
            stop.set()
            worker.join(3)
            guard(not worker.is_alive(), "HTTP worker still running")
    check(complete.is_set() and (rt.work / "out").read_bytes() == BODY, "incorrect loopback response")
    rt.record(http_bytes=len(BODY), socket_closed=True)


def warc(data):
    identifiers, responses = set(), []
    while data:
        header, separator, data = data.partition(b"\r\n\r\n")
        lines = header.split(b"\r\n")
        check(separator and lines[0] in (b"WARC/1.0", b"WARC/1.1"), "invalid WARC header")
        fields = {}
        for line in lines[1:]:
            name, colon, value = line.partition(b":")
            check(colon and name.lower() not in fields, "invalid or duplicate WARC field")
            fields[name.lower()] = value.strip()
        match = re.fullmatch(rb"<urn:uuid:([0-9a-fA-F-]{36})>", fields[b"warc-record-id"])
        check(match, "invalid WARC ID")
        identifier = uuid.UUID(match.group(1).decode("ascii"))
        check(identifier.int and identifier not in identifiers, "empty or repeated WARC ID")
        identifiers.add(identifier)
        size = int(fields[b"content-length"])
        check(size >= 0 and data[size:size+4] == b"\r\n\r\n", "incorrect WARC content length")
        if fields[b"warc-type"] == b"response":
            responses.append(data[:size].partition(b"\r\n\r\n")[2])
        data = data[size+4:]
    check(responses == [BODY], "wrong archived HTTP body")
    return identifiers


def wget(rt):
    args = [rt.command("wget"), "--no-config", "--no-proxy", "--no-hsts", "--max-redirect=0",
            "--tries=1", "-O", "out"]
    if rt.fixture == "wget-http":
        loopback(rt, args)
        return
    if rt.fixture == "wget-warc":
        seen = set()
        for stem, switches, suffix in (("plain", ["--no-warc-compression"], ".warc"),
                                       ("packed", [], ".warc.gz")):
            loopback(rt, [*args, "--warc-file=" + stem, *switches])
            path = rt.work / (stem + suffix)
            with (gzip.open(path, "rb") if not switches else path.open("rb")) as stream:
                data = stream.read(1 << 20)
            check(len(data) < 1 << 20, "archive unexpectedly large")
            ids = warc(data)
            check(seen.isdisjoint(ids), "WARC IDs reused between archives")
            seen.update(ids)
            rt.record(archive=stem, distinct_records=len(ids))
        return
    host, port = endpoint(rt)
    expected = required(rt, "sha256", r"[0-9a-f]{64}")
    if rt.fixture == "wget-ftp":
        restricted(rt)
        rt.run([*args, f"ftp://{host}:{port}/fixture"])
    else:
        url = f"https://{host}:{port}/fixture"
        ca, wrong = required(rt, "ca"), required(rt, "wrong_ca")
        check(digest(Path(ca)) != digest(Path(wrong)), "negative CA identical to test CA")
        empty = rt.work / "empty"
        empty.mkdir()
        args += [f"--ca-directory={empty}"]
        rt.run([*args, f"--ca-certificate={ca}", url])
        check(digest(rt.work / "out") == expected, "wrong HTTPS response")
        rejected = rt.run([*args, "-O", "rejected", f"--ca-certificate={wrong}", url], codes=(5,))
        check(re.search(rb"unable to get (?:local )?issuer certificate|unable to verify the first certificate|"
                        rb"unable to locally verify the issuer.s authority|"
                        rb"self[- ]signed certificate", rejected.stderr, re.I), "missing CA rejection")
        rt.record(rejection="untrusted chain")
    check(digest(rt.work / "out") == expected, "wrong transferred bytes")
    rt.record(digest_match=True)


def cmake_https(rt):
    restricted(rt)
    host, port = endpoint(rt)
    expected = required(rt, "sha256", r"[0-9a-f]{64}")
    script = rt.work / "download.cmake"
    script.write_text("""file(DOWNLOAD "${url}" out TLS_VERIFY ON TLS_CAINFO "${ca}" STATUS status)
list(GET status 0 result)
if(NOT result STREQUAL "0")
  message(FATAL_ERROR "TLS download failed")
endif()
""")
    rt.run([rt.command("cmake"), f"-Durl=https://{host}:{port}/fixture",
            "-Dca=" + required(rt, "ca"), "-P", script])
    check(digest(rt.work / "out") == expected, "wrong CMake HTTPS bytes")
    rt.record(tls_verify=True, status=0, digest_match=True)


def git_env(prefix, protocol):
    return {"PATH": str(prefix / "bin") + os.pathsep + SYSTEM_PATH,
            "GIT_EXEC_PATH": str(prefix / "libexec/git-core"), "GIT_ALLOW_PROTOCOL": protocol,
            "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.followRedirects", "GIT_CONFIG_VALUE_0": "false"}


def git_local(rt):
    command = rt.command("git")
    env = git_env(rt.prefix, "file")

    def git(*args):
        return rt.run([command, *args], env=env).stdout

    git("init", "-b", "main", "source")
    (rt.work / "source/note").write_bytes(BODY)
    git("-C", "source", "add", "note")
    git("-C", "source", "commit", "-m", "fixture")
    check(git("-C", "source", "show", "HEAD:note") == BODY, "wrong committed blob")
    rt.record(blob_bytes=len(BODY))
    if rt.fixture == "git-bare":
        git("init", "--bare", "-b", "main", "remote")
        git("-C", "source", "push", "../remote", "main")
        git("clone", "--no-local", "remote", "copy")
        tree = git("-C", "source", "rev-parse", "HEAD^{tree}")
        check(tree == git("-C", "copy", "rev-parse", "HEAD^{tree}")
              and (rt.work / "copy/note").read_bytes() == BODY, "clone differs from source")
        rt.record(trees_equal=True)


def ssh_config(rt, host, port):
    """Supply exactly one ephemeral key and one pinned server, with no agent."""
    ssh = rt.host("ssh")
    user = user_name(rt)
    identity = required(rt, "key")
    named_host = host if port == 22 else f"[{host}]:{port}"
    entries = []
    for field in ("known_hosts", "wrong_hosts"):
        entry = Path(required(rt, field)).read_text().split()
        if len(entry) != 3 or entry[:2] != [named_host, "ssh-ed25519"]:
            raise Unavailable("need one pinned Ed25519 server per host file")
        entries.append(" ".join(entry) + "\n")
    if entries[0] == entries[1]:
        raise Unavailable("negative pin must be distinct")
    if any(ch in str(rt.work) for ch in '%$"\\\r\n'):
        raise Unavailable("ambiguous SSH configuration path")
    clients = []
    for field in ("known_hosts", "wrong_hosts"):
        config = rt.work / ("config-" + field)
        pin = required(rt, field)
        rt.pin_file(config, f"""Host *
    HostName {host}
    Port {port}
    User {user}
    IdentityFile "{identity}"
    IdentitiesOnly yes
    IdentityAgent none
    UserKnownHostsFile "{pin}"
    GlobalKnownHostsFile /dev/null
    HostKeyAlgorithms ssh-ed25519
    StrictHostKeyChecking yes
    UpdateHostKeys no
    VerifyHostKeyDNS no
    CanonicalizeHostname no
    AddKeysToAgent no
    ClearAllForwardings yes
    ForwardAgent no
    ProxyCommand none
    ControlMaster no
    BatchMode yes
    PreferredAuthentications publickey
    PasswordAuthentication no
    KbdInteractiveAuthentication no
""".encode())
        wrapper = rt.work / ("transport-" + field)
        marker = "transport-" + secrets.token_hex(16)
        script = (f'#!/bin/sh\necho {marker} >&2\n'
                  f'exec {shlex.quote(str(ssh))} -F {shlex.quote(str(config))} "$@"\n')
        rt.pin_file(wrapper, script.encode(), executable=True)
        clients.append((wrapper, marker.encode()))
        # Compare no simulated defaults with a conflicting default, without
        # rewriting a path or touching the account's real SSH directory.
        if field == "wrong_hosts":
            directory = rt.home / ".ssh"
            directory.mkdir(mode=0o700)
            rt.pin_file(directory / "config", b"Host *\n HostName invalid.example\n IdentityFile /invalid\n")
        values = rt.run([ssh, "-G", "-F", config, host]).stdout.decode().splitlines()
        check(f"hostname {host}" in values and f"user {user}" in values and f"port {port}" in values
              and [v for v in values if v.startswith("identityfile ")] == [f"identityfile {identity}"]
              and "identitiesonly yes" in values, "unexpected SSH identity or endpoint")
    return clients


def https_helper(rt, env):
    relative = "libexec/git-core/git-remote-https"
    path = rt.prefix / relative
    files = rt.installation.record["files"]
    try:
        target = path.resolve(strict=True)
        guard(relative in files and target.is_relative_to(rt.prefix) and os.access(path, os.X_OK),
              "unverified Git HTTPS helper")
        item = files.get(target.relative_to(rt.prefix).as_posix())
        guard(item and item[0] == "file" and digest(target) == item[2], "Git HTTPS helper changed")
        rt.pinned[path] = path.lstat()
        rt.pinned[target] = target.lstat()
    except (OSError, RuntimeError) as error:
        raise Unsafe("missing Git HTTPS helper") from error
    guard(os.pathsep not in str(rt.prefix), "ambiguous Git helper search path")
    env["PATH"] = str(path.parent)
    rt.record(https_helper=relative, target=target, sha256=item[2])


def git_remote(rt):
    command = rt.command("git")
    host, port = endpoint(rt)
    ssh = rt.fixture == "git-ssh"
    protocol = "ssh" if ssh else "https"
    url = f"{protocol}://{host}:{port}/fixture.git"
    env = git_env(rt.prefix, protocol)
    expected = required(rt, "tree" if ssh else "commit", r"[0-9a-f]{40}")
    if ssh:
        (wrapper, marker), (negative, wrong_marker) = ssh_config(rt, host, port)
        env.update(GIT_SSH_COMMAND=shlex.quote(str(wrapper)), GIT_SSH_VARIANT="ssh")
    else:
        https_helper(rt, env)
        env["GIT_SSL_CAINFO"] = required(rt, "ca")
    clone = rt.run([command, "clone", "--no-checkout", url, "copy"], env=env)
    repo = [command, "-C", "copy"]
    revision = "HEAD^{tree}" if ssh else "HEAD"
    check(rt.run([*repo, "rev-parse", revision], env=env).stdout.strip() == expected.encode(),
          "unexpected cloned revision")
    if ssh:
        check(clone.stderr.splitlines().count(marker) == 1, "specified SSH client not selected")
        rt.record(pinned_identity_match=True, tree_match=True)
        env["GIT_SSH_COMMAND"] = shlex.quote(str(negative))
        result = rt.run([command, "ls-remote", url, "HEAD"], env=env, codes=(128,))
        check(result.stderr.splitlines().count(wrong_marker) == 1 and b"REMOTE HOST IDENTIFICATION HAS CHANGED" in result.stderr
              and b"Host key verification failed" in result.stderr, "expected host key mismatch not proven")
        rt.record(pinned_identity_match=False, rejection="server key mismatch")
    else:
        rt.run([*repo, "fetch", "origin", "HEAD"], env=env)
        check(rt.run([*repo, "rev-parse", "FETCH_HEAD"], env=env).stdout.strip() == expected.encode(),
              "unexpected fetched commit")
        rt.record(clone_commit_match=True, fetch_commit_match=True)


# Git's start event may lack repository data. Observe the detached signature
# and signed bytes at gpg.program while the invoking Git is still alive.
VERIFY_OBSERVER = r"""
import ctypes, hashlib, json, os, subprocess, sys
from pathlib import Path

git, gpg, proof, *args = sys.argv[1:]
if "--verify" not in args or args[-1] != "-":
    sys.exit(2)
parent = os.getppid()
if sys.platform == "darwin":
    buf = ctypes.create_string_buffer(4096)
    if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath(parent, buf, len(buf)) <= 0:
        sys.exit(2)
    provider = os.fsdecode(buf.value)
else:
    provider = f"/proc/{parent}/exe"
if not os.path.samefile(provider, git):
    sys.exit(2)
env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_TRACE")}
directory = subprocess.check_output([git, "rev-parse", "--absolute-git-dir"], env=env)
repo = os.stat(os.fsdecode(directory.removesuffix(b"\n")))
payload = sys.stdin.buffer.read()
signature = Path(args[-2]).read_bytes()
result = subprocess.run([gpg, *args], input=payload)
if result.returncode or os.getppid() != parent:
    sys.exit(2)
with open(proof, "x") as stream:
    json.dump([parent, os.getpid(), repo.st_dev, repo.st_ino, hashlib.sha256(payload + signature).hexdigest()], stream)
"""


def evidence_bytes(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        guard(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
              and info.st_size <= limit, "unsafe verification evidence")
        data = stream.read(limit + 1)
        guard(len(data) == info.st_size and os.path.samestat(info, path.lstat())
              and os.fstat(stream.fileno()).st_ctime_ns == info.st_ctime_ns, "changed verification evidence")
        return data


def verified_release(trace, tag, proof, checkout, expected, observer):
    """Match one complete verifier session, including events preceding start."""
    pid, child_pid, device, inode, digest_seen = json.loads(evidence_bytes(proof, 4096))
    repo = checkout.stat()
    if (device, inode, digest_seen) != (repo.st_dev, repo.st_ino, expected):
        return False
    session = None
    events = []
    for line in evidence_bytes(trace, 16 << 20).splitlines():
        event = json.loads(line)
        sid, kind = event["sid"], event["event"]
        if kind == "start":
            args = event["argv"][1:]
            if "verify-tag" in args or ("tag" in args and ("-v" in args or "--verify" in args)):
                if (session is not None or not sid.endswith(f"-P{pid:08x}")
                        or args[-1] not in (tag, "refs/tags/" + tag)
                        or args[:-1] not in (["tag", "-v"], ["verify-tag"], ["verify-tag", "--raw"])):
                    return False
                session = sid
        if sid.endswith(f"-P{pid:08x}") or (kind == "child_start" and str(observer) in event["argv"]):
            events.append(event)
    if not session:
        return False
    order = []
    child = None
    for event in events:
        kind = event["event"]
        if event["sid"] != session:
            return False
        if kind == "child_start":
            if event["argv"][0] != str(observer) or "--verify" not in event["argv"]:
                return False
            child = event["child_id"]
        if kind == "child_exit" and (event["child_id"] != child or event["pid"] != child_pid):
            return False
        if kind in ("child_exit", "exit", "atexit") and event["code"] != 0:
            return False
        if kind in ("start", "child_start", "child_exit", "exit", "atexit"):
            order.append(kind)
    required = ["start", "child_start", "child_exit", "exit"]
    return order in (required, required + ["atexit"])


def run_launcher(rt, argv, *, cwd=None, **options):
    def outside_checkout():
        directory = Path(cwd or rt.work).resolve(strict=True)
        for root in (directory, *directory.parents):
            try:
                (root / ".repo").lstat()
            except FileNotFoundError:
                continue
            except OSError as error:
                raise Unsafe("cannot verify Repo isolation") from error
            raise Unsafe("existing Repo workspace in launch path")

    outside_checkout()
    return rt.run(argv, cwd=cwd, before_spawn=outside_checkout, **options)


def repo_init(rt):
    restricted(rt)
    launcher = rt.command("repo")
    python = rt.host("python")
    prefix = rt.deps["git"]
    git = prefix / "bin/git"
    script = rt.prefix / "libexec/android-repo/repo"
    # Inspect the installed launcher, then execute it through its public link.
    # The wrapper pins both providers before Git's trace starts.
    wrapper = launcher.read_text()
    check(wrapper == (f'#!/bin/sh\nPATH="{prefix}/bin:$PATH"\nexport PATH\n'
                      f'exec "{python}" -E -s "{script}" "$@"\n'), "wrong Repo providers")
    mirror = Path(required(rt, "mirror"))
    tag = required(rt, "tag", r"v[0-9]+\.[0-9]+(?:\.[0-9]+)?")
    commit = required(rt, "commit", r"[0-9a-f]{40}")
    signer = required(rt, "signer", r"[A-F0-9]{40}")
    keys = required(rt, "release_keys")
    client, manifest = mirror / "repo.git", mirror / "manifest.git"
    if not mirror.is_absolute() or not all(p.is_dir() for p in (client, manifest)):
        raise Unavailable("dedicated local Repo mirror missing")
    for directory in (client, manifest):
        info = directory.lstat()
        guard(directory.resolve(strict=True) == directory and info.st_uid in (0, os.getuid())
              and not info.st_mode & 0o022, "untrusted Repo mirror")
        bare = rt.run([git, "--git-dir", directory, "rev-parse", "--is-bare-repository"],
                      env=git_env(prefix, "file"), codes=range(256))
        if bare.returncode or bare.stdout.strip() != b"true":
            raise Unavailable("expected a dedicated bare Repo mirror")
        rt.pinned[directory] = info
    gpg = rt.host("gpg")
    ring = rt.home / ".repoconfig/gnupg"
    tools = rt.work / "tools"
    try:
        tools.mkdir(mode=0o700)
        ring.mkdir(parents=True, mode=0o700)
        isolated = tools / "gpg"
        script = (f'#!/bin/sh\nexec {shlex.quote(str(gpg))} --no-options --no-autostart '
                  '--no-auto-key-retrieve --batch "$@"\n')
        rt.pin_file(isolated, script.encode(), executable=True)
    except OSError as error:
        raise Unavailable("cannot prepare Repo keyring") from error
    env = git_env(prefix, "file")
    env.update(GNUPGHOME=str(ring), PATH=str(tools) + os.pathsep + env["PATH"],
               GIT_CONFIG_COUNT="4", GIT_CONFIG_KEY_1="user.name", GIT_CONFIG_VALUE_1="Fixture",
               GIT_CONFIG_KEY_2="user.email", GIT_CONFIG_VALUE_2="fixture@example.invalid",
               GIT_CONFIG_KEY_3="gpg.program", GIT_CONFIG_VALUE_3=str(isolated))
    if rt.run([isolated, "--import", keys], env=env, codes=range(256)).returncode:
        raise Unavailable("cannot import release keys")
    listed = rt.run([isolated, "--with-colons", "--fingerprint", "--fingerprint", "--list-keys"],
                    env=env, codes=range(256))
    if listed.returncode or b":" + signer.encode() + b":" not in listed.stdout:
        raise Unavailable("expected release key missing")

    def verify(directory, ref):
        args = [git, "--git-dir", directory]
        result = rt.run([*args, "verify-tag", "--raw", ref], env=env)
        check(b"[GNUPG:] VALIDSIG " + signer.encode() + b" " in result.stderr, "wrong release signer")
        head = rt.run([*args, "rev-parse", ref + "^{commit}"], env=env)
        check(head.stdout.strip() == commit.encode(), "signed tag points to wrong commit")
        raw = rt.run([*args, "cat-file", "tag", ref], env=env).stdout
        return hashlib.sha256(raw).hexdigest()

    ref = "refs/tags/" + tag
    expected = verify(client, ref)
    proof = rt.work / "verification.json"
    helper = tools / "observe.py"
    observer = tools / "verify-release"
    rt.pin_file(helper, VERIFY_OBSERVER.encode())
    argv = [python, "-I", "-S", "-B", helper, git, isolated, proof]
    wrapper = '#!/bin/sh\nexec ' + shlex.join(list(map(str, argv))) + ' "$@"\n'
    rt.pin_file(observer, wrapper.encode(), executable=True)
    trace = rt.work / "git-events"
    run_launcher(rt, [launcher, "init", "--repo-url", client.as_uri(), "--repo-rev", tag,
            "--no-clone-bundle", "-u", manifest.as_uri(), "-b", "main"],
           env={**env, "GIT_CONFIG_VALUE_3": str(observer), "GIT_TRACE2_EVENT": str(trace)})
    checkout = rt.work / ".repo/repo/.git"
    guard(checkout.resolve(strict=True) == checkout and checkout.is_dir(), "unsafe Repo checkout")
    check(verified_release(trace, tag, proof, checkout, expected, observer),
          "missing or inconsistent launcher release verification")
    check(verify(checkout, ref) == expected, "signed release object changed")
    final = rt.run([git, "--git-dir", checkout, "rev-parse", "HEAD"], env=env)
    check(final.stdout.strip() == commit.encode(), "final Repo checkout differs from release")
    rt.record(managed_git=True, recorded_python=True, verified_tag=tag, signed_object_match=True, checkout_match=True, commit_match=True, signer_match=True)
