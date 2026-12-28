"""Compare committed TOML bytes across isolated Python parsers, without importing Kervlo."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib


# The integration branch has no production TOML until N05.
ROOT = Path("checks/examples")
EXAMPLES = {"tmux", "libssh2", "llvm"}


def git(*args):
    return subprocess.check_output(["git", *args])


def snapshot(commit):
    entries = git("ls-tree", "-rz", commit, "--", str(ROOT)).split(b"\0")
    sources = {}
    for entry in filter(None, entries):
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.split()
        if not name.isascii():
            raise ValueError("invalid source path encoding")
        path = Path(name.decode("ascii"))
        if (mode != b"100644" or kind != b"blob" or path.parent != ROOT
                or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}\.toml", path.name)):
            raise ValueError("unexpected source entry")
        sources[str(path)] = git("cat-file", "blob", oid.decode("ascii"))
    if set(sources) != {str(ROOT / f"{name}.toml") for name in EXAMPLES}:
        raise ValueError("expected the three complete examples from design section 4")
    return dict(sorted(sources.items()))


def read_sources(sources):
    rows = []
    for path, data in sources.items():
        row = {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
        try:
            tomllib.loads(data.decode("utf-8"))
        except (ValueError, RecursionError) as error:
            location = re.search(r"at (?:line [0-9]+, column [0-9]+|end of document)\)$", str(error))
            row.update(status="FAIL", error="invalid UTF-8 TOML", location=location[0][:-1] if location else None)
        else:
            row.update(status="PASS")
        rows.append(row)
    return rows


def observe():
    commit = git("rev-parse", "HEAD").decode().strip()
    tree = git("rev-parse", commit + "^{tree}").decode().strip()
    rows = read_sources(snapshot(commit))
    try:
        tomllib.loads("expect = { exit_code = 0, }")
    except tomllib.TOMLDecodeError:
        accepted = False
    else:
        accepted = True
    valid = accepted == (sys.version_info[:2] >= (3, 15)) and all(r["status"] == "PASS" for r in rows)
    return dict(commit=commit, tree=tree, scope=str(ROOT), sources=rows, parser="tomllib",
                version=list(sys.version_info[:3]), trailing_comma_accepted=accepted,
                status="PASS" if valid else "FAIL")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minimum", help="absolute path to Python 3.11 for comparison on Python 3.15+")
    args = parser.parse_args()
    current = observe()
    if not args.minimum:
        print(json.dumps(current, sort_keys=True))
        return int(current["status"] != "PASS")
    if not Path(args.minimum).is_absolute():
        parser.error("expected an absolute interpreter path")
    check = subprocess.run([args.minimum, "-I", "-S", "-B", __file__], stdout=subprocess.PIPE)
    minimum = json.loads(check.stdout)
    same = all(minimum[key] == current[key] for key in ("commit", "tree", "scope", "sources"))
    passed = (same and check.returncode == 0 and minimum["version"][:2] == [3, 11]
              and current["version"][:2] >= [3, 15] and minimum["status"] == current["status"] == "PASS")
    print(json.dumps(dict(minimum=minimum, latest=current, identical=same,
                          status="PASS" if passed else "FAIL"), sort_keys=True))
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
