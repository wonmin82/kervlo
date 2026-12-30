"""Reviewed command, project, terminal and transfer fixtures."""

import json
import os
from pathlib import Path
import re
import shlex
import struct
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

from store import lookup
from test_runtime import Mismatch, Unavailable, check, evidence_bytes, guard
from test_probes_terminal import mc, tmux
from test_probes_transfer import cmake_https, git_local, git_remote, repo_init, run_launcher, wget


def pkgconf(rt):
    command = rt.command("pkgconf")
    env = {"PKG_CONFIG_LIBDIR": str(rt.work), "PKG_CONFIG_PATH": ""}

    def pc(name, requires):
        (rt.work / f"{name}.pc").write_text(
            f"Name: {name}\nDescription: fixture\nVersion: 2.1\nRequires: {requires}\n"
            f"Cflags: -I/kervlo/{name}\nLibs: -L/kervlo/{name} -l{name}\n")

    def query(*args):
        return rt.run([command, *args], env=env).stdout.split()

    pc("leaf", "")
    check(query("--modversion", "leaf") == [b"2.1"] and
          query("--cflags", "leaf") == [b"-I/kervlo/leaf"] and
          query("--libs", "leaf") == [b"-L/kervlo/leaf", b"-lleaf"], "wrong .pc data")
    rt.record(version="2.1", matched_flags=True)
    if rt.fixture == "pc-deps":
        pc("top", "leaf >= 2")
        check(query("--libs", "top") == [b"-L/kervlo/top", b"-ltop", b"-L/kervlo/leaf", b"-lleaf"],
              "wrong transitive libraries")
        pc("top", "leaf >= 3")
        rejected = rt.run([command, "--print-errors", "--exists", "top"], env=env, codes=(1,))
        check(b"leaf >= 3" in rejected.stderr and b"2.1" in rejected.stderr, "missing version conflict")
        rt.record(rejection="leaf 2.1 below 3")


def catalog():
    # Little-endian GNU MO revision zero, two sorted string tables and no hash.
    originals = (b"", b"apple\0apples", b"hello")
    translations = (b"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=2; plural=(n != 1);\n",
                    b"pomme\0pommes", b"bonjour")
    strings = bytearray()
    data = bytearray(struct.pack("<7I", 0x950412DE, 0, 3, 28, 52, 0, 0))
    for entry in originals + translations:
        data += struct.pack("<II", len(entry), 76 + len(strings))
        strings += entry + b"\0"
    return data + strings


def gettext(rt):
    command = rt.command("gettext")
    if rt.fixture == "gettext-fallback":
        check(rt.run([command, "-d", "fixture", "unlisted"]).stdout == b"unlisted", "wrong fallback")
        rt.record(fallback="unlisted")
        return
    name = rt.equipment.get("locale", "en_US.UTF-8")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z]{2,3}_[A-Z]{2}\.([Uu][Tt][Ff]-?8)", name):
        raise Unavailable("need a non-C UTF-8 message locale")
    env = {"LC_MESSAGES": name, "LANG": name, "LANGUAGE": "fr", "TEXTDOMAINDIR": str(rt.work)}
    actual = rt.run([sys.executable, "-ISB", "-c",
                     "import locale, sys; print(locale.setlocale(locale.LC_MESSAGES, sys.argv[1]))", name],
                    env=env, codes=(0, 1))
    if actual.returncode or actual.stdout.strip().split(b".")[0] in (b"C", b"POSIX", b""):
        raise Unavailable("non-C message locale unavailable")
    path = rt.work / "fr/LC_MESSAGES"
    path.mkdir(parents=True)
    (path / "fixture.mo").write_bytes(catalog())
    check(rt.run([command, "-d", "fixture", "hello"], env=env).stdout == b"bonjour",
          "wrong singular translation")
    for number, expected in (("1", b"pomme"), ("2", b"pommes")):
        result = rt.run([rt.command("ngettext"), "-d", "fixture", "apple", "apples", number], env=env)
        check(result.stdout == expected, "wrong plural translation")
    rt.record(message_locale=name, translations=3)


def cppcheck(rt):
    command = rt.command("cppcheck")
    args = [command, "--quiet", "--template={id}", "--error-exitcode=23"]
    source = rt.work / "case.c"
    if rt.fixture == "cppcheck-rules":
        if rt.system == "Darwin":
            target = shlex.quote(str(rt.prefix / "bin/cppcheck"))
            check(command.read_bytes() == f'#!/bin/sh\nexec {target} "$@"\n'.encode(), "incorrect wrapper")
        # Resolve data by library name using the exported entry point.
        source.write_text("int fixture_probe(void) { return 0; }\n")
        result = rt.run([*args, "--enable=style", "--library=posix",
                         r"--rule=fixture_(?=probe)probe", source], codes=(23,))
        check(b"rule" in result.stderr.splitlines(), "PCRE2 rule not matched")
        rt.record(rule="lookahead", library="posix", wrapper=rt.system == "Darwin")
    else:
        source.write_text("int main(void) { int *p = 0; return *p; }\n")
        result = rt.run([*args, source], codes=(23,))
        check(b"nullPointer" in result.stderr.splitlines(), "missing null pointer diagnosis")
        source.write_text("int main(void) { return 0; }\n")
        check(not rt.run([*args, source]).stderr, "unexpected clean diagnostic")
        rt.record(diagnostic="nullPointer", clean_exit=0)


def repo_help(rt):
    directory = rt.work / "empty"
    directory.mkdir()
    command = rt.command("repo")
    offline = {"REPO_URL": (rt.work / "absent").as_uri(), "GIT_ALLOW_PROTOCOL": "file"}
    result = run_launcher(rt, [command, "--help"], cwd=directory, env=offline)
    check(b"usage:" in (result.stdout + result.stderr).lower(), "missing launcher help")
    bad = run_launcher(rt, [command, "init", "--kervlo-invalid"], cwd=directory, env=offline, codes=(2,))
    check(b"no such option: --kervlo-invalid" in bad.stderr, "wrong launcher rejection")
    rt.record(help=True, rejection="no such option")


def lua(rt):
    result = rt.run([rt.command("lua"), "-E", "-e", "print(6*7)"])
    check(result.stdout == b"42\n", "wrong Lua result")
    rt.record(arithmetic=42)


def vim(rt):
    diff = rt.fixture == "vim-diff"
    name = "vimdiff" if diff else "vim"
    source = rt.work / "input"
    source.write_text("sample\n")
    args = [rt.command(name), "-Nu", "NONE", "-i", "NONE", "-n", "-es", source]
    if diff:
        other = rt.work / "other"
        other.write_text("control\n")
        rt.run([*args, other, "-c", "call writefile([v:progname, string(&diff), $VIMRUNTIME], 'report')",
                "-c", "qa!"])
        program, mode, runtime = (rt.work / "report").read_text().splitlines()
        check(program == name and mode == "1" and Path(runtime).resolve() == rt.prefix / "share/vim/vim92"
              and (Path(runtime) / "doc/help.txt").is_file(), "wrong vimdiff activation or runtime")
        rt.record(program=program, diff=True, runtime=True)
        return
    if rt.fixture == "vim-embed":
        # dladdr on a Python API symbol identifies the loaded library even when
        # sys.executable denotes the editor rather than the embedding interpreter.
        (rt.work / "embed.py").write_text("""
import ctypes as c
import vim
info = (c.c_void_p * 4)()
if not c.CDLL(None).dladdr(c.cast(c.pythonapi.Py_GetVersion, c.c_void_p), c.byref(info)):
    raise RuntimeError("unknown Python provider")
with open("provider", "wb") as report:
    report.write(c.string_at(info[0]))
vim.current.buffer.append("python")
""")
        args += ["-c", "lua vim.buffer()[1] = 'lua'", "-c", "py3file embed.py"]
        expected = b"lua\npython\n"
    else:
        args += ["-c", "%s/sample/edited/"]
        expected = b"edited\n"
    rt.run([*args, "-c", "wq"])
    check(source.read_bytes() == expected, "wrong saved buffer")
    if rt.fixture == "vim-embed":
        provider = Path(os.fsdecode((rt.work / "provider").read_bytes()))
        check(provider.is_absolute() and provider.samefile(rt.python_library), "wrong embedded Python")
        rt.record(embedded_python=True, lua=True)
    rt.record(saved_bytes=len(expected))


C_PROGRAM = '#include <stdio.h>\nint main(void) { puts("42"); return 0; }\n'


def meson(rt):
    source = rt.work / "meson.build"
    source.write_text("project('sample', 'c', version: '1.2')\n"
                      "test('value', executable('answer', 'main.c'))\n")
    (rt.work / "main.c").write_text(C_PROGRAM)
    command = rt.command("meson")
    if rt.fixture == "meson-projectinfo":
        info = json.loads(rt.run([command, "introspect", "--projectinfo", source]).stdout)
        check(info["descriptive_name"] == "sample" and info["version"] == "1.2", "wrong project info")
        rt.record(project="sample", version="1.2")
        return
    # Give Meson only one choice and observe each actual backend invocation.
    ninja = rt.tools["ninja"]
    tools = rt.work / "tools"
    tools.mkdir()
    for name in ("ar", "as", "ld", "nm", "ranlib", "strip", "sh"):
        (tools / name).symlink_to(rt.host(name))
    wrapper = tools / "ninja"
    trace = rt.work / "backend"
    wrapper.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(trace))} || exit 1\n'
                       f'exec {shlex.quote(str(ninja))} "$@"\n')
    wrapper.chmod(0o700)
    env = {"CC": str(rt.host("cc")), "NINJA": str(wrapper), "PATH": str(tools)}
    rt.run([command, "setup", "--backend=ninja", "--wrap-mode=nodownload", "build"], env=env)
    trace.write_text("")
    rt.run([command, "compile", "-C", "build", "-j", "1"], env=env)
    check(any("-C" in line.split() or "-j" in line.split() or "-j1" in line.split()
              for line in trace.read_text().splitlines()), "managed Ninja was not invoked")
    rt.run([command, "test", "-C", "build", "--no-rebuild"], env=env)
    report = json.loads((rt.work / "build/meson-logs/testlog.json").read_text())
    check(report["result"] == "OK" and report["stdout"] == "42\n", "unexpected Meson test result")
    rt.record(managed_backend=True, test_output=42)


def ninja(rt):
    (rt.work / "build.ninja").write_text("""rule copy
  command = cat $in > $out && echo $out >> steps
build one: copy a
build two: copy b
build final: copy one two
default final
""")
    (rt.work / "a").write_bytes(b"A")
    (rt.work / "b").write_bytes(b"B")
    steps = rt.work / "steps"

    def build(expected, body):
        steps.write_text("")
        rt.run([rt.command("ninja"), "-j1"])
        observed = steps.read_text().splitlines()
        rt.record(steps=observed)
        check(observed in expected and (rt.work / "final").read_bytes() == body,
              "wrong build steps or artifact")

    build((["one", "two", "final"], ["two", "one", "final"]), b"AB")
    if rt.fixture == "ninja-incremental":
        build(([],), b"AB")
        # Wait out coarse filesystem timestamps without making inputs future-dated.
        while True:
            (rt.work / "a").write_bytes(b"X")
            if (rt.work / "a").stat().st_mtime_ns > (rt.work / "one").stat().st_mtime_ns:
                break
            rt.authorize()
            time.sleep(0.05)
        build((["one", "final"],), b"XB")


def check_ctest_report(path):
    """Validate the single CTest result independently of its console summary."""
    data = evidence_bytes(path, 64 << 10)
    # The fixture needs no DTD or entity declarations. Reject them before parsing.
    check(b"<!" not in data and b"\0" not in data, "unsupported CTest XML")
    try:
        suite = ET.fromstring(data.decode("utf-8"))
    except (ET.ParseError, UnicodeError, LookupError) as error:
        raise Mismatch("malformed CTest XML") from error
    # CTest writes disabled and skipped counts but can omit the errors count.
    check(suite.tag == "testsuite" and suite.get("tests") == "1" and len(suite) == 1
          and all(suite.get(key) == "0" for key in ("failures", "disabled", "skipped"))
          and suite.get("errors", "0") == "0", "wrong CTest suite result")
    case = suite[0]
    check(case.tag == "testcase" and case.get("name") == "value" and case.get("status") == "run"
          and all(child.tag in ("properties", "system-out") and len(child) == 0 for child in case)
          and len(case.findall("system-out")) == 1 and case.findtext("system-out").strip() == "42",
          "wrong CTest case result")


def cmake(rt):
    (rt.work / "main.c").write_text(C_PROGRAM)
    (rt.work / "CMakeLists.txt").write_text("""cmake_minimum_required(VERSION 3.15)
project(sample VERSION 1.0.0 LANGUAGES C)
add_executable(answer main.c)
enable_testing()
add_test(NAME value COMMAND answer)
set_tests_properties(value PROPERTIES PASS_REGULAR_EXPRESSION "42")
install(TARGETS answer DESTINATION bin)
set(CPACK_INCLUDE_TOPLEVEL_DIRECTORY OFF)
include(CPack)
""")
    command = rt.command("cmake")
    rt.run([command, "-S", ".", "-B", "build", "-G", "Unix Makefiles",
            f"-DCMAKE_C_COMPILER={rt.host('cc')}", f"-DCMAKE_MAKE_PROGRAM={rt.host('make')}"],
           stage="cmake-configure")
    rt.run([command, "--build", "build", "--parallel", "1"], stage="cmake-build")
    build = rt.work / "build"
    check(rt.run([build / "answer"], stage="cmake-answer").stdout == b"42\n", "wrong C program result")
    rt.record(answer=42)
    if rt.fixture == "cmake-tools":
        report = rt.work / "ctest.xml"
        guard(lookup(report) is None, "CTest report path occupied")
        rt.run([rt.command("ctest"), "--no-tests=error", "--output-junit", report], cwd=build, stage="ctest")
        check_ctest_report(report)
        rt.record(ctest=1, testcase="value")
        rt.run([rt.command("cpack"), "-G", "ZIP", "-D", "CPACK_PACKAGE_FILE_NAME=sample"],
               cwd=build, stage="cpack")
        with zipfile.ZipFile(build / "sample.zip") as archive:
            check([p.filename for p in archive.infolist() if not p.is_dir()] == ["bin/answer"]
                  and archive.testzip() is None, "invalid CPack archive")
        rt.record(archive="bin/answer")


HANDLERS = {
    "pc-library": pkgconf, "pc-deps": pkgconf,
    "tmux-session": tmux, "tmux-utf8": tmux,
    "wget-http": wget, "wget-https": wget, "wget-ftp": wget, "wget-warc": wget,
    "gettext-fallback": gettext, "gettext-catalog": gettext,
    "cppcheck-sample": cppcheck, "cppcheck-rules": cppcheck,
    "meson-projectinfo": meson, "meson-ninja": meson,
    "repo-help": repo_help, "repo-verified-init": repo_init,
    "lua-arithmetic": lua, "ninja-graph": ninja, "ninja-incremental": ninja,
    "cmake-c": cmake, "cmake-tools": cmake, "cmake-https": cmake_https,
    "git-local": git_local, "git-bare": git_local, "git-https": git_remote, "git-ssh": git_remote,
    "mc-view": mc, "mc-edit": mc, "mc-sftp": mc,
    "vim-batch": vim, "vim-embed": vim, "vim-diff": vim,
}
