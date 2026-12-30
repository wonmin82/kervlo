"""Compile reviewed consumers and verify the providers actually exercised."""

import hashlib
from pathlib import Path
import re
import secrets
import shlex

import test_native_sources as src
from test_probes_transfer import endpoint
from test_runtime import Mismatch, Unavailable, Unsafe, check


def native_path(rt, path):
    target = path.resolve(strict=True)
    if not target.is_relative_to(rt.prefix) or not target.is_file():
        raise Unsafe("managed input escaped the installation")
    return target


def compile_program(rt, driver, source, flags, *, name="consumer", cxx=False, archive=False):
    program = rt.work / name
    path = program.with_suffix(".cc" if cxx else ".c")
    path.write_text(source)
    options = ["-H", "-Wl,-t"]
    mapping = program.with_suffix(".map")
    if archive:
        options.append(("-Wl,-map," if rt.system == "Darwin" else "-Wl,-Map,") + str(mapping))
    result = rt.run([driver, *options, path, *flags, "-o", program])
    output = (result.stderr + b"\n" + result.stdout).decode().splitlines()
    headers = [Path(m[1]) for line in output if (m := re.fullmatch(r"\.+ (/.*)", line))]
    links = trace_paths(output)
    return program, headers, links


def trace_paths(output):
    return [Path(line) for line in output if line.startswith("/") and len(line) < 4096 and Path(line).is_file()]


def linker_command(output, expected):
    # Clang -v quotes the tool name. Quoting of individual arguments varies.
    commands = [shlex.split(line) for line in output.splitlines()
                if line.strip().startswith(f'"{expected}" ')]
    check(len(commands) == 1 and commands[0][0] == str(expected), "wrong linker invocation")
    return commands[0]


def header(rt, headers, expected):
    selected = {path.resolve(strict=True) for path in headers if path.name == expected.name}
    check(selected == {native_path(rt, expected)}, "wrong header provider")
    rt.record(header=str(expected))


def images(output):
    return [Path(line[6:].decode()) for line in output.splitlines() if line.startswith(b"image=/")]


def library(paths, stem):
    pattern = re.escape(stem) + r"(?:-[0-9.]+)?(?:\.so(?:\.\d+)*|(?:\.\d+)*\.dylib)"
    return {path.resolve() for path in paths if re.fullmatch(pattern, path.name)}


def shared(rt, stem, expected, links, loaded):
    target = native_path(rt, expected)
    check(library(links, stem) == {target}, "wrong shared link provider")
    check(library(loaded, stem) == {target}, "wrong shared load provider")
    rt.record(link=str(target), loaded=str(target))


def archive_member(mapping, path):
    # Apple link maps may include a member index before the object name.
    check(re.search(r"(?<!\S)" + re.escape(str(path)) + r"(?:\[\d+\])?\([^()\n]+\)", mapping),
          "no member extracted from selected archive")


# Source, primary header, shared or static libraries in link order.
CONSUMERS = {
    "xml-events": (src.XML, "expat.h", ("expat",)),
    "event-timer": (src.EVENT, "event2/event.h", ("event",)),
    "ffi-add": (src.FFI, "ffi.h", ("ffi",)),
    "pcre2-match": (src.PCRE, "pcre2.h", ("pcre2-8",)),
    "unicode-nfc": (src.UNICODE, "utf8proc.h", ("utf8proc",)),
    "ssh-session": (src.SSH, "libssh2.h", ("ssh2",)),
    "zstd-buffer": (src.ZSTD, "zstd.h", ("zstd.a",)),
    "glib-hash": (src.HASH, "glib-2.0/glib.h", ("glib-2.0",)),
    "glib-signals": (src.GLIB, "glib-2.0/glib-object.h", ("gobject-2.0", "glib-2.0")),
    "terminfo-lookup": (src.CURSES, "ncursesw/curses.h", ("ncursesw.a",)),
    "zlib-buffer": (src.ZLIB, "zlib.h", ("z.a",)),
    "lua-embed": (src.LUA, "lua.h", ("lua.a",)),
    "openssl-digest": (src.DIGEST, "openssl/evp.h", ("crypto.a",)),
    "openssl-tls": (src.TLS, "openssl/ssl.h", ("ssl.a", "crypto.a")),
    "curl-url": (src.CURL, "curl/curl.h", ("curl",)),
}
EXTENDED = {
    "xml-chunks": "xml-events",
    "event-socket-pair": "event-timer",
    "ffi-mixed-abi": "ffi-add",
    "pcre2-jit": "pcre2-match",
    "unicode-boundaries": "unicode-nfc",
    "ssh-sftp": "ssh-session",
    "zstd-stream": "zstd-buffer",
    "ncurses-wide": "terminfo-lookup",
    "zlib-stream": "zlib-buffer",
    "curl-https": "curl-url",
}


def transfer_environment(rt):
    data = rt.equipment
    ssh = rt.fixture == "ssh-sftp"
    try:
        host, port = endpoint(rt)
        digest = data["fingerprint" if ssh else "sha256"]
        valid = re.fullmatch("[0-9a-f]{64}", digest)
        if ssh and valid and re.fullmatch("[a-zA-Z0-9_-]+", data["user"]):
            return {"HOST": host, "PORT": str(port), "ACCOUNT": data["user"], "IDENTITY": data["key"],
                    "FINGERPRINT": digest, "REMOTE": "probe-" + secrets.token_hex(16)}
        if not ssh and valid:
            return {"URL": f"https://{host}:{port}/", "CERTIFICATE": data["ca"]}
    except (KeyError, TypeError, ValueError):
        pass
    raise Unavailable("incomplete transfer equipment")


def consumer(rt):
    fixture = rt.fixture
    source, include, names = CONSUMERS[EXTENDED.get(fixture, fixture)]
    inc = rt.prefix / "include"
    lib = rt.prefix / "lib"
    flags = ["-I", inc]
    if rt.system == "Darwin":
        flags += ["-isysroot", rt.identity["host"]["sdk"]]
    env = {}
    if fixture in EXTENDED:
        flags.append("-DEXTENDED")
    if include.startswith("glib-"):
        flags += ["-I", inc / "glib-2.0", "-I", lib / "glib-2.0/include"]
    if include.startswith("ncursesw/"):
        flags += ["-I", inc / "ncursesw", "-D_XOPEN_SOURCE_EXTENDED=1"]
        from test_probes_terminal import TERMINFO_DIRS, terminal_env
        env = terminal_env(rt, wide=fixture == "ncurses-wide", consumer=True)
    if fixture == "lua-embed":
        root = rt.prefix / "share/lua/5.5"
        env = {"EXPECTED_PATH": f"{root}/?.lua;{root}/?/init.lua",
               "EXPECTED_CPATH": f"{lib}/lua/5.5/?.so"}
    if fixture in ("ssh-sftp", "curl-https"):
        env = transfer_environment(rt)
    if fixture == "curl-https":
        config = rt.command("curl-config")
        check(config.resolve(strict=True) == config == rt.prefix / "bin/curl-config",
              "unexpected curl-config provider")
        report = rt.run([config, "--libs"]).stdout
        check(report == f"-L{lib} -lcurl\n".encode(), "unexpected curl-config link report")
        check(rt.run([config, "--vernum"]).stdout == b"081800\n", "unexpected curl-config version")
        search, library_flag = report[:-1].decode().rsplit(" ", 1)
        flags += [search, library_flag]
        rt.record(curl_config=str(config), search=str(lib), requested=library_flag, version="081800")
    suffix = ".dylib" if rt.system == "Darwin" else ".so"
    libraries = [lib / ("lib" + name + ("" if name.endswith(".a") else suffix)) for name in names]
    for path in libraries:
        native_path(rt, path)
    if fixture in ("terminfo-lookup", "ncurses-wide"):
        search = TERMINFO_DIRS
        # The first string in a binary section may follow non-text data.
        archive = libraries[0].read_bytes()
        report = rb"(?<![ -~])" + re.escape(search.encode()) + b"\0"
        check(re.search(report, archive), "wrong terminfo search order")
        rt.record(terminfo_search=search, term=env["TERM"])
    if fixture != "curl-https":
        flags += libraries
    flags += [f"-Wl,-rpath,{lib}", "-pthread", "-lm"]
    if rt.system == "Linux":
        flags.append("-ldl")
    static = libraries[0].suffix == ".a"
    expected = "roundtrip-ok" if fixture in ("zlib-buffer", "zstd-buffer") else "ok"
    finish = "" if fixture == "curl-https" else f'puts("{expected}");'
    code = src.IMAGES + source + "\nint main(void) { images(); test(); " + finish + " return 0; }\n"
    program, headers, links = compile_program(rt, rt.host("cc"), code, flags, archive=static)
    header(rt, headers, inc / include)
    if static:
        mapping = program.with_suffix(".map").read_text()
        for path in libraries:
            archive_member(mapping, path)
            rt.record(archive=str(path), extracted=True)
    else:
        for path, name in zip(libraries, names, strict=True):
            check(library(links, "lib" + name) == {native_path(rt, path)}, "unexpected link input")
    if fixture == "ncurses-wide":
        output = rt.pty([program], env=env)
        check("界".encode() in output and b"ok\r\n" in output, "wrong wide output or cursor")
        rt.record(character="界", cursor=[0, 2])
        loaded = images(output)
    else:
        codes = (0, 77) if fixture == "terminfo-lookup" else (0,)
        if fixture == "ssh-sftp":
            rt.record(remote_basename=env["REMOTE"])

            def confirm_unlink():
                try:
                    (rt.work / "pending").lstat()
                except FileNotFoundError:
                    return
                rt.record(remote_cleanup_unconfirmed=True)
                raise Unsafe("remote SFTP cleanup unconfirmed")

            rt.defer(confirm_unlink, label="SFTP file")
        result = rt.run([program], env=env, codes=codes)
        check(result.returncode != 77, "setupterm rejected available system entry")
        if fixture == "curl-https":
            digest = hashlib.sha256(result.stdout).hexdigest()
            check(digest == rt.equipment["sha256"], "wrong HTTPS body")
            rt.record(body_sha256=digest, tls_verified=True)
        else:
            check(result.stdout == (expected + "\n").encode(), "wrong consumer output")
            rt.record(stdout=expected, exit_code=0)
        loaded = images(result.stderr)
    check(loaded, "no runtime image inventory")
    for path, name in zip(libraries, names, strict=True):
        if static:
            check(not library(loaded, path.stem), "unexpected shared provider for static consumer")
        else:
            shared(rt, "lib" + name, path, links, loaded)
    if include.startswith("glib-"):
        for dep, stem in (("pcre2", "libpcre2-8"), ("libffi", "libffi")):
            providers = library(loaded, stem)
            if providers:
                root = rt.deps[dep]
                provider = (root / "lib" / (stem + suffix)).resolve(strict=True)
                check(provider.is_relative_to(root) and providers == {provider}, "wrong GLib dependency")
                rt.record(dependency=dep, loaded=provider)
    if fixture == "openssl-tls":
        rt.record(trusted=True, rejected="X509_V_ERR_DEPTH_ZERO_SELF_SIGNED_CERT")
    elif fixture == "ssh-sftp":
        rt.record(server_key_matched=True, roundtrip_bytes=12, unlinked=True)


CXX = """
#include <vector>
#include <iostream>
int main() {
    std::vector<int> values{10,20};
    images();
    std::cout << values[0]+values[1] << std::endl;
}
"""

OPENMP = """
#include <omp.h>
#ifdef __cplusplus
#include <iostream>
#include <vector>
#endif
int main(void) {
    int total=0, team=0;
    omp_set_dynamic(0);
    #pragma omp parallel for num_threads(2) reduction(+:total) reduction(max:team)
    for (int i=1; i<=100; i++) {
        total+=i;
        team=omp_get_num_threads();
    }
    assert(team==2);
    images();
#ifdef __cplusplus
    std::vector<int> values{total};
    std::cout << values[0] << std::endl;
#else
    printf("%d\\n",total);
#endif
    return 0;
}
"""


def cxx_abi(rt, private, headers, links, loaded):
    darwin = rt.system == "Darwin"
    host = rt.identity["host"]
    vectors = {p.resolve() for p in headers if p.name == "vector"}
    libcxx = library(loaded, "libc++")
    libstd = library(loaded, "libstdc++")
    if private:
        base = rt.prefix / "lib/kervlo-cxx"
        header(rt, headers, rt.prefix / "include/kervlo-cxx/v1/vector")
        path = base / ("libc++.1.dylib" if darwin else "libc++.so.1")
        target = native_path(rt, path)
        check(libcxx == {target} and not libstd, "wrong private C++ runtime")
        linked = library(links, "libc++")
        linker = native_path(rt, base / ("libc++.dylib" if darwin else "libc++.so"))
        check(target in linked and linked <= {linker, target}, "wrong private C++ link")
    elif darwin:
        sdk = Path(host["sdk"]).resolve()
        check(len(vectors) == 1 and next(iter(vectors)).is_relative_to(sdk),
              "wrong Apple C++ headers")
        check(libcxx == {Path("/usr/lib/libc++.1.dylib")} and not libstd, "wrong system libc++")
        check(any(path.resolve().is_relative_to(sdk) and path.name.startswith("libc++.")
                  for path in links), "missing SDK libc++ input")
    else:
        inputs = host["gcc_installation"]["inputs"]
        target = Path(inputs["libstdc++.so"]["resolved"])
        check(vectors == {Path(inputs["vector"]["resolved"])}, "wrong GCC headers")
        check(not libcxx and libstd == library(links, "libstdc++") == {target}, "wrong libstdc++")
    rt.record(private=private, vector=str(next(iter(vectors))), cxx_runtime=str(next(iter(libcxx | libstd))))


def rpaths(rt, program):
    if rt.system == "Darwin":
        result = rt.run([rt.host("otool"), "-l", program]).stdout.decode()
        return re.findall(r"cmd LC_RPATH\s+cmdsize \d+\s+path (.+?) \(offset \d+\)", result)
    result = rt.run([rt.host("readelf"), "-d", program]).stdout.decode()
    return [item for group in re.findall(r"\((?:RUNPATH|RPATH)\).*?\[(.*?)\]", result)
            for item in group.split(":")]


def llvm_prefix(rt):
    prefix = rt.run([rt.command("llvm-config"), "--prefix"]).stdout
    check(prefix == f"{rt.prefix}\n".encode(), "wrong llvm-config prefix")
    rt.record(llvm_prefix=rt.prefix)


def compile_example(rt):
    if rt.fixture == "clang-add":
        program, _, _ = compile_program(rt, rt.command("clang"),
                                        '#include <stdio.h>\nint main(void){ printf("%d\\n",10+20); }', [])
        check(rt.run([program]).stdout == b"30\n", "wrong C result")
        rt.record(stdout=30)
        return
    omp = rt.fixture == "llvm-openmp"
    if omp:
        llvm_prefix(rt)
        drivers = ("clang", "clang++", "kervlo-clang-libc++")
    else:
        drivers = ("clang++" if rt.fixture == "clang-cxx" else "kervlo-clang-libc++",)
    for driver in drivers:
        cxx = driver != "clang"
        flags = ["-std=c++17"] if cxx else []
        if omp:
            flags += ["-fopenmp=libomp", f"-Wl,-rpath,{rt.prefix}/lib"]
        program, headers, links = compile_program(rt, rt.command(driver), src.IMAGES + (OPENMP if omp else CXX),
                                                  flags, name=driver, cxx=cxx)
        result = rt.run([program])
        check(result.stdout == (b"5050\n" if omp else b"30\n"), "wrong computation")
        loaded = images(result.stderr)
        rt.record(driver=driver, flags=flags, stdout=int(result.stdout), links=links)
        if cxx:
            cxx_abi(rt, driver == "kervlo-clang-libc++", headers, links, loaded)
        if omp:
            header(rt, headers, rt.prefix / "lib/clang/23/include/omp.h")
            paths = rpaths(rt, program)
            check(str(rt.prefix / "lib") in paths, "missing OpenMP RPATH")
            rt.record(rpaths=paths)
            name = "libomp.dylib" if rt.system == "Darwin" else "libomp.so"
            shared(rt, "libomp", rt.prefix / "lib" / name, links, loaded)


def llvm_tools(rt):
    llvm_prefix(rt)
    clang = rt.command("clang")
    root = rt.run([clang, "-print-resource-dir"]).stdout.strip().decode()
    check(Path(root).resolve() == rt.prefix / "lib/clang/23", "incorrect Clang resources")
    check(rt.run([rt.command("llvm-config"), "--version"]).stdout.strip() == b"23.1.7",
          "wrong LLVM version")
    source = rt.work / "loop.c"
    source.write_text("""
void add(int *a) {
    for (int i=0; i<128; ++i) a[i]+=7;
}
int main(void) {
    int a[128]={0};
    add(a);
    return a[127]!=7;
}
""")
    rt.run([clang, "-O1", "-Xclang", "-disable-llvm-passes", "-S", "-emit-llvm", source, "-o", "loop.ll"])
    rt.run([rt.command("llvm-as"), "loop.ll", "-o", "loop.bc"])
    result = rt.run([rt.command("opt"), "-polly", "-passes=default<O3>", "-debug-pass-manager",
                     "loop.bc", "-o", "optimized.bc"])
    check(re.search(rb"Running (?:pass|analysis): .*?(?:Polly|polly::|ScopDetection)", result.stderr),
          "Polly did not run")
    ir = rt.run([rt.command("llvm-dis"), "optimized.bc", "-o", "-"]).stdout
    check(b"@add(" in ir and b"@main(" in ir, "missing optimized functions")
    rt.run([rt.command("llc"), "-relocation-model=pic", "-filetype=obj", "optimized.bc", "-o", "loop.o"])
    nm = rt.run([rt.command("llvm-nm"), "loop.o"]).stdout
    check(re.search(rb" T _?add$", nm, re.M), "missing native symbol")
    linker = rt.command("ld.lld" if rt.system == "Linux" else "ld64.lld")
    result = rt.run([clang, "-v", f"--ld-path={linker}", "loop.o", "-o", "loop"])
    linker_command(result.stderr.decode(), linker)
    rt.run([rt.work / "loop"])
    rt.record(resource=root, polly=True, linker=linker, native_exit=0)


RUNTIME = r"""
static int initialized;
static volatile int number=4;
__attribute__((constructor)) static void start(void) {
    initialized=1;
    puts("init");
}
__attribute__((destructor)) static void end(void) {
    assert(initialized==2);
    puts("end");
}
int main(void) {
    assert(initialized==1);
    volatile int a[2]={0,5};
    int n=number+1;
    volatile unsigned __int128 divisor=3;
    assert(a[n%2]==5 && 15/divisor==5);
    initialized=2;
    images();
    puts("run");
    return 0;
}
"""


def linux_startup(rt, links, managed):
    inputs = rt.identity["host"]["gcc_installation"]["inputs"]
    startup = {p.name: p.resolve() for p in links if p.name.endswith(".o") and "crt" in p.name}
    required = [{"crt1.o", "Scrt1.o"}, {"crti.o"}, {"crtn.o"}]
    if not managed:
        required += [{"crtbegin.o", "crtbeginS.o"}, {"crtend.o", "crtendS.o"}]
    for group in required:
        found = group & startup.keys()
        check(len(found) == 1, "wrong Linux startup objects")
        key = next(iter(found))
        check(startup[key] == Path(inputs[key]["resolved"]), "wrong host startup object")
    if managed:
        machine = "aarch64" if rt.arch == "arm64" else "x86_64"
        for label in ("crtbegin", "crtend"):
            name = f"clang_rt.{label}-{machine}.o"
            check(startup.get(name) == native_path(rt, rt.prefix / "lib/clang/23/lib/linux" / name),
                  "wrong native compiler-rt CRT")
    rt.record(startup=startup)


def runtimes(rt):
    clang = rt.command("clang")
    darwin = rt.system == "Darwin"
    resource = rt.prefix / "lib/clang/23/lib" / ("darwin" if darwin else "linux")
    machine = "aarch64" if rt.arch == "arm64" else "x86_64"
    if darwin:
        sdk = Path(rt.identity["host"]["sdk"])
        check(rt.run([rt.host("xcrun"), "--sdk", "macosx", "--show-sdk-path"], setup=True).stdout.strip()
              == str(sdk).encode(), "Apple SDK changed")
    source = rt.work / "runtime.c"
    source.write_text(src.IMAGES + RUNTIME)
    for name, symbol in (("default", ""), ("builtins", ""), ("asan", "__asan_report_"),
                         ("ubsan", "__ubsan_handle_add_overflow")):
        flags = []
        if name == "builtins":
            flags = ["-rtlib=compiler-rt"]
        if symbol:
            flags = ["-fsanitize=address" if name == "asan" else "-fsanitize=undefined",
                     "-fno-sanitize-recover=all"]
        rt.run([clang, *flags, "-O0", "-c", source, "-o", "runtime.o"])
        if symbol:
            nm = rt.run([rt.command("llvm-nm"), "-u", "runtime.o"]).stdout.decode()
            check(symbol in nm, "missing sanitizer instrumentation")
        program = rt.work / name
        mapping = rt.work / "runtime.map"
        result = rt.run([clang, *flags, "-v", "-Wl,-t", "-Wl,-map,runtime.map" if darwin
                         else "-Wl,-Map,runtime.map", "runtime.o", "-o", program])
        output = (result.stderr + b"\n" + result.stdout).decode()
        links = trace_paths(output.splitlines())
        command = linker_command(output, rt.host("ld"))
        if darwin:
            check(command.count("-syslibroot") == 1 and command[command.index("-syslibroot")+1] == str(sdk) and
                  any(p.name.startswith("libSystem.") and p.resolve().is_relative_to(sdk.resolve())
                      for p in links), "missing SDK link evidence")
        else:
            linux_startup(rt, links, name == "builtins")
        result = rt.run([program])
        check(result.stdout == b"init\nrun\nend\n", "incorrect runtime lifecycle")
        loaded = images(result.stderr)
        rt.record(runtime=name, flags=flags, instrumentation=symbol, links=links, images=loaded,
                  lifecycle="init run end")
        if darwin:
            check(Path("/usr/lib/libSystem.B.dylib") in loaded, "missing system runtime")
            if symbol:
                stem = f"libclang_rt.{name}_osx_dynamic"
                shared(rt, stem, resource / (stem + ".dylib"), links, loaded)
            elif name == "builtins":
                check(native_path(rt, resource / "libclang_rt.osx.a") in {p.resolve() for p in links},
                      "wrong Darwin builtins")
        elif name != "default":
            runtime = "ubsan_standalone" if name == "ubsan" else name
            archive = resource / f"libclang_rt.{runtime}-{machine}.a"
            native_path(rt, archive)
            archive_member(mapping.read_text(), archive)
            check(not any("libclang_rt." in path.name or path.name.startswith(("libasan.", "libubsan."))
                          for path in loaded), "unexpected dynamic sanitizer runtime")
            rt.record(archive=archive, extracted=True)


def server_candidate(rt, previous=None):
    if rt.system == "Linux":
        return rt.command("lldb-server").resolve(strict=True), None
    from apple_server import AppleServer, MissingServer, candidate, confirm_absence, file_identity, server_roots
    from host_tools import HostPathError, checked_tool_digest

    selected = False
    stage = "developer and SDK selection"
    try:
        sdk = Path(rt.run([rt.host("xcrun"), "--sdk", "macosx", "--show-sdk-path"], setup=True).stdout.strip().decode())
        developer = Path(rt.run([rt.host("xcode-select"), "-p"], setup=True).stdout.strip().decode())
        if str(sdk) != rt.identity["host"]["sdk"]:
            raise Unsafe("changed Apple SDK")
        requested = developer, sdk
        expected = previous.anchors if previous is not None else None
        developer, sdk, anchors = server_roots(*requested, expected=expected)
        stage = "candidate path or link"
        try:
            provider, chosen, path, walk = candidate(developer, sdk)
        except MissingServer:
            if server_roots(*requested, expected=anchors) != (developer, sdk, anchors):
                raise Unsafe("Apple developer or SDK changed during search")
            if previous is not None:
                confirm_absence(previous)
            raise
        selected = True
        paths = developer, sdk, chosen, path
        before = tuple(map(file_identity, paths))
        stage = "signature"
        rt.run([rt.host("codesign"), "--verify", "--strict", "--all-architectures",
                '-R=anchor apple and identifier "com.apple.debugserver"', path], setup=True)
        stage = "architecture"
        check(rt.arch.encode() in rt.run([rt.host("lipo"), "-archs", path], setup=True).stdout.split(),
              "wrong Apple server architecture")
        stage = "file identity"
        digest = checked_tool_digest(path, {})
        if (server_roots(*requested, expected=anchors) != (developer, sdk, anchors)
                or tuple(map(file_identity, paths)) != before
                or candidate(developer, sdk) != (provider, chosen, path, walk)):
            raise Unsafe("Apple debugserver changed during verification")
    except MissingServer as error:
        if selected:
            raise Unsafe("Apple debugserver disappeared during verification") from error
        raise Unavailable("Apple debugserver absent") from error
    except Mismatch as error:
        raise Unsafe(f"Apple debugserver {stage} check failed") from error
    except HostPathError as error:
        raise Unsafe(f"Apple debugserver {stage}: {error.reason}") from error
    except (OSError, ValueError, RuntimeError, Unavailable) as error:
        raise Unsafe(f"Apple debugserver {stage} failed: {type(error).__name__}") from error
    rt.record(provider=provider, apple_signature=True, server_sha256=digest)
    return path, AppleServer(developer, sdk, provider, chosen, path, rt.arch, before, digest, walk, anchors)


def process_image(system, pid):
    if system == "Linux":
        return Path(f"/proc/{pid}/exe").resolve(strict=True)
    import ctypes
    api = ctypes.CDLL("/usr/lib/libproc.dylib")
    buf = ctypes.create_string_buffer(4096)
    check(api.proc_pidpath(pid, buf, len(buf)) > 0, "cannot verify process image")
    return Path(buf.value.decode()).resolve(strict=True)


def server_process(system, pid):
    if system == "Linux":
        children = set()
        for task in Path(f"/proc/{pid}/task").iterdir():
            try:
                children.update(map(int, (task / "children").read_text().split()))
            except FileNotFoundError:
                continue  # A helper thread may already have exited.
    else:
        import ctypes
        api = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = (ctypes.c_int * 64)()
        count = api.proc_listchildpids(pid, buf, ctypes.sizeof(buf))
        check(0 < count < len(buf), "cannot inspect debugger children")
        children = set(buf[:count]) - {0}
    check(len(children) == 1, "missing or ambiguous debugger server")
    child = children.pop()
    return child, process_image(system, child)


def attach_target(rt, target, debugger_pid):
    """Start a dedicated target and wait for its debugger setup to finish."""
    import time

    args = [target, "wait"]
    if rt.system == "Linux":
        try:
            scope = Path("/proc/sys/kernel/yama/ptrace_scope").read_bytes().strip()
        except FileNotFoundError:
            scope = None  # Yama is optional.
        except PermissionError:
            rt.record(debug_stage="ptrace-scope", permission_denied=True)
            check(False, "cannot read Linux debugger policy")
        check(scope in (None, b"0", b"1", b"2", b"3"), "unexpected Linux debugger policy")
        rt.record(ptrace_scope=int(scope) if scope is not None else None)
        if scope == b"1":
            # The PTY owns the unreaped LLDB child, so this PID cannot be
            # recycled while the target designates LLDB and its server.
            check(type(debugger_pid) is int and debugger_pid > 1, "invalid debugger PID")
            args.append(str(debugger_pid))
    child = rt.spawn(args)
    rt.observe(child.pid)
    while not (rt.work / "ready").is_file():
        rt.checkpoint()
        code = child.poll()
        if code is not None:
            rt.record(debug_stage="target-start", target_exit=code, permission_denied=code == 4)
            check(code != 4, "test target denied permission to designate LLDB")
            check(code not in (3, 5), "test target could not designate LLDB")
            check(False, "debug target exited before readiness")
        time.sleep(.02)
    return child


def debugger(rt):
    import os
    import time

    attach = rt.fixture == "lldb-attach-detach"
    clang = rt.command("clang")
    source = rt.work / "debug.c"
    target = rt.work / "debug"
    source.write_text(src.DEBUG)
    rt.run([clang, "-O0", "-g", source, "-o", target], stage="debug-build", setup=True)
    original = target.lstat()
    lldb = rt.command("lldb")
    check(lldb.resolve(strict=True) == native_path(rt, rt.prefix / "bin/lldb"), "inactive LLDB")
    version = rt.run([lldb, "-x", "--version"], stage="debug-version", setup=True).stdout.decode().splitlines()[0]
    check("23.1.7" in version, "wrong LLDB version")
    selection = server_candidate(rt)
    candidate = selection[0]
    rt.record(version=version, candidate=candidate, target=target, compiler=clang,
              system=rt.system, arch=rt.arch, source=src.DEBUG, expected=[7, 9])
    child = attach_target(rt, target, None) if attach and rt.system == "Darwin" else None

    def begin(pid, transcript):
        nonlocal child
        check(process_image(rt.system, pid) == lldb.resolve(strict=True), "wrong active debugger")
        if not os.path.samestat(original, target.lstat()):
            raise Unsafe("debug input changed")
        if server_candidate(rt, selection[1]) != selection:
            raise Unsafe("debug server selection changed")
        if attach:
            if rt.system == "Linux":
                child = attach_target(rt, target, pid)
                check(process_image(rt.system, pid) == lldb.resolve(strict=True), "debugger changed")
            # Do not reap this child during attach. Its PID cannot be reused.
            check(child.poll() is None and process_image(rt.system, child.pid) == target,
                  "debug target changed")
            command = f"process attach --pid {child.pid}\n".encode()
        else:
            check(b"Breakpoint 1:" in transcript and b"debug.c:11" in transcript, "breakpoint not resolved")
            command = b"run\n"
        rt.record(debugger_pid=pid, attach_pid=child.pid if attach else None,
                  operation="attach" if attach else "launch", process_audit_required=True)
        return command

    def abort(pid, transcript):
        # Request cleanup only through this session's dedicated PTY. Never
        # signal a PID extracted from LLDB output. Even a graceful LLDB exit
        # still needs the runner's descendant and observed-process checks.
        if not rt.attempted:
            return b"quit\n"
        action = b"process detach\n" if attach else b"process kill\n"
        return b"\x03" + action + b"quit\ny\n"

    def stopped(pid, response):
        match = re.search(rb"(?m)^Process (\d+) stopped\b", response)
        if not match:
            errors = [line.strip() for line in response.splitlines() if line.lstrip().startswith(b"error:")]
            scope_error = rt.system == "Linux" and any(
                re.fullmatch(rb"(?i)error:\s+(?:(?:attach|launch) failed:\s+)?"
                             rb"(?:(?:the (?:current )?value of )?(?:yama[ /])?ptrace_scope(?: is |\s*=\s*| )[1-3]"
                             rb"[, ]+(?:which )?(?:prevents|blocks|disallows) (?:ptrace )?(?:attach(?:ing)?|tracing)\b.*"
                             rb"|(?:attach|ptrace|tracing) (?:is )?(?:blocked|denied) by "
                             rb"(?:the )?(?:yama ptrace policy|ptrace_scope)\.?)", line) for line in errors)
            denied = any(re.search(rb"(?i)(?:^error: |: )(?:operation not permitted|permission denied|"
                                   rb"not allowed to attach to process)[.]?\s*$", line) for line in errors)
            rt.record(debug_stage="attach-stop" if attach else "launch-stop",
                      debugger_rejected=bool(errors), ptrace_scope_error=scope_error, permission_denied=denied)
            check(not scope_error, "debugger rejected by Linux ptrace policy")
            check(not denied, "debugger permission denied")
            check(not errors, "debugger rejected the command")
            check(False, "debugger failed to stop target")
        inferior = int(match[1])
        if attach:
            check(inferior == child.pid and child.poll() is None, "wrong attached process")
        else:
            rt.observe(inferior)
        check(process_image(rt.system, inferior) == target, "wrong debug image")
        server, path = server_process(rt.system, pid)
        rt.observe(server)
        rt.record(server_pid=server, server_image=path, matches_candidate=path == candidate, target_pid=inferior)
        if rt.system == "Darwin" and path != candidate:
            raise Unsafe("unexpected Apple debug server")
        check(path == candidate, "unexpected debug server")
        return b"thread backtrace\n"

    prompt = b"(lldb) "
    if attach:
        actions = [begin, stopped, b"process detach\n", b"quit\n"]
        stages = ("debugger-ready", "attach-stop", "attach-stack", "detach", "debugger-exit")
    else:
        actions = [b"target create ./debug\n", b"breakpoint set --name caller\n", begin, stopped, b"thread step-in\n",
                   b"frame variable value\n", b"thread backtrace\n", b"thread step-over\n",
                   b"frame variable value\n", b"continue\n", b"quit\n"]
        stages = ("debugger-ready", "target-create", "breakpoint", "launch-stop", "launch-stack",
                  "step-in", "variable-before", "callee-stack", "step-over", "variable-after",
                  "continue", "debugger-exit")
    output = rt.pty([lldb, "-x", "--no-use-colors"], env={"TERM": "dumb"},
                    steps=[(prompt, action) for action in actions], stages=stages, abort=abort, attempt_step=begin)
    check(b"error:" not in output, "debug operation failed")
    if attach:
        check(re.search(rb"frame #\d+: .*?\x60wait_point.*? at debug.c:", output)
              and re.search(rb"frame #\d+: .*?\x60main.*? at debug.c:", output),
              "wrong attached stack")
        check(f"Process {child.pid} detached".encode() in output and child.poll() is None,
              "detach not confirmed")
        (rt.work / "continue").touch(exist_ok=False)
        while child.poll() is None:
            rt.checkpoint()
            time.sleep(.02)
        check(child.returncode != 6, "test target could not clear LLDB permission")
        check(child.returncode == 0, "target did not resume normally")
        rt.record(stack=["wait_point", "main"], detached=True, resumed_exit=0)
    else:
        patterns = (rb"stop reason = breakpoint 1\.1", rb"frame #0: .*?\x60caller.*? at debug.c:11",
                    rb"frame #0: .*?\x60callee.*? at debug.c:7", rb"\(int\) value = 7\b",
                    rb"frame #1: .*?\x60caller.*? at debug.c:11", rb"frame #0: .*?\x60callee.*? at debug.c:8",
                    rb"\(int\) value = 9\b", rb"Process \d+ exited with status = 0\b")
        for pattern in patterns:
            match = re.search(pattern, output)
            check(match, "missing breakpoint, step, frame, variable or exit evidence")
            output = output[match.end():]
        rt.record(stop="breakpoint 1.1", lines=[11, 7, 8], stack=["callee", "caller"],
                  observed_values=[7, 9], launch_exit=0)


HANDLERS = {
    **dict.fromkeys(CONSUMERS, consumer),
    **dict.fromkeys(EXTENDED, consumer),
    "clang-add": compile_example,
    "clang-cxx": compile_example,
    "llvm-private-cxx": compile_example,
    "llvm-openmp": compile_example,
    "llvm-tools": llvm_tools,
    "llvm-runtimes": runtimes,
    "lldb-break-step": debugger,
    "lldb-attach-detach": debugger,
}
