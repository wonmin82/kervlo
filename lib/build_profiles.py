"""Fixed build inputs and staged file operations for registered profiles."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import stat

from store import checked, confined, directory, entry_policy, require, same_entry


def runtime(context, name):
    require(name in context.plan.recipe.declaration["runtime"], f"expected direct runtime dependency: {name}")
    root = context.dependencies[name]
    directory(root)
    require(root.resolve(strict=True) == root, f"redirected runtime prefix: {root}")
    return root


def executable(path, root):
    info = checked(confined(path, root), stat.S_ISREG)
    require(info.st_mode & stat.S_IXUSR and os.access(path, os.X_OK), f"invalid runtime command: {path}")
    return path


def cppcheck_options(context):
    pcre = runtime(context, "pcre2")
    extension = "dylib" if context.plan.platform["os"] == "Darwin" else "so"
    include = pcre / "include"
    library = pcre / f"lib/libpcre2-8.{extension}"
    directory(confined(include, pcre))
    checked(confined(library, pcre), stat.S_ISREG)
    return (f"-DPython3_EXECUTABLE={context.environment['KERVLO_PYTHON']}",
            f"-DPCRE_INCLUDE={include}", f"-DPCRE_LIBRARY={library}")


def vim_options(context):
    env = context.environment
    lua = runtime(context, "lua")
    ncurses = runtime(context, "ncurses")
    include = ncurses / "include/ncursesw"
    directory(confined(include, ncurses))
    args = ("--with-features=huge", "--enable-multibyte", "--enable-cscope",
            "--with-tlib=ncursesw", "--without-x", "--disable-gui", "--disable-nls",
            "--disable-selinux", "--disable-smack", "--enable-luainterp", "--enable-fail-if-missing",
            "--enable-python3interp=dynamic", "--disable-rubyinterp", "--disable-tclinterp", "--disable-perlinterp",
            f"--with-local-dir={context.paths.prefix}", f"--with-lua-prefix={lua}",
            f"--with-python3-command={env['KERVLO_PYTHON']}", f"--with-python3-config-dir={env['KERVLO_PYTHON_CONFIG']}")
    library = env["KERVLO_PYTHON_LIBRARY"]
    configure_only = (("vi_cv_path_plain_lua", str(executable(lua / "bin/lua", lua))),
                      ("vi_cv_dll_name_python3", library))
    if context.plan.platform["os"] == "Linux":
        # Vim otherwise searches LIBPL for -lpython, even when the shared
        # object lives in LIBDIR. Supply the input to its link test, keeping
        # the test itself and the dynamic loader on the same verified file.
        configure_only += (("vi_cv_path_python3_plibs", library),)
    elif context.plan.platform["os"] == "Darwin":
        args += ("--with-mac-arch=current",)
    return args, (("CPPFLAGS", f"{env['CPPFLAGS']} -I{include}"),), configure_only


def vim_version_flags(context):
    """Change the pathdef.c producer before configure or parallel Make can run."""
    paths = context.paths
    makefile = paths.source / "src/Makefile"
    require(makefile.is_relative_to(paths.work) and makefile.resolve(strict=True) == makefile,
            "unexpected Vim Makefile location")
    work = os.fsencode(paths.work)
    require(re.fullmatch(rb"/[A-Za-z0-9_./+-]+", work), "unsupported Make path for Vim compiler flags")
    mapping = b"-ffile-prefix-map=" + work + b"=."
    require(context.environment["CFLAGS"].split().count(os.fsdecode(mapping)) == 1,
            "missing or ambiguous Vim workspace mapping")
    target = b"auto/pathdef.c: Makefile auto/config.mk"
    line = (b"""\t-@echo 'char_u *all_cflags = (char_u *)"$(CC) -c -I$(srcdir) $(ALL_CFLAGS)";' """
            b"| $(QUOTESED) >>  $@")
    with artifact(makefile, edit=True) as stream:
        lines = stream.read().splitlines(keepends=True)
        rules = [i for i, item in enumerate(lines) if item.startswith(b"auto/pathdef.c:")]
        matches = [i for i, item in enumerate(lines) if b"char_u *all_cflags =" in item]
        require(len(rules) == len(matches) == 1, "ambiguous Vim pathdef.c generator")
        start, index = rules[0], matches[0]
        require(lines[start].rstrip(b"\n") == target and start < index and lines[index] == line + b"\n"
                and all(item.startswith(b"\t") for item in lines[start + 1:index])
                and index + 1 < len(lines) and b"char_u *all_lflags =" in lines[index + 1],
                "unexpected Vim pathdef.c generator")
        lines[index] = lines[index].replace(b"$(ALL_CFLAGS)", b"$(filter-out " + mapping + b",$(ALL_CFLAGS))")
        stream.seek(0)
        stream.writelines(lines)
        stream.truncate()


def curl_options(context):
    env = context.environment
    # Automake already consumes CPPFLAGS. Remove only the matching trailing
    # include list from each compiler's flags, preserving the work path map.
    suffix = " " + env["CPPFLAGS"]
    flags = tuple((key, env[key].removesuffix(suffix)) for key in ("CFLAGS", "CXXFLAGS"))
    args = tuple(f"--with-{name}={runtime(context, name)}" for name in ("openssl", "zlib", "zstd"))
    return args, flags


def git_options(context):
    env = context.environment
    curl = runtime(context, "libcurl")
    config = executable(curl / "bin/curl-config", curl)
    require(config.resolve(strict=True) == config and env["KERVLO_DEP_LIBCURL"] == str(curl),
            f"unexpected curl-config provider: {config}")
    zlib = runtime(context, "zlib")
    args = (f"prefix={context.paths.prefix}", f"CC={env['CC']}", f"AR={env['AR']}", f"CFLAGS={env['CFLAGS']}",
            f"CPPFLAGS={env['CPPFLAGS']}", f"LDFLAGS={env['LDFLAGS']}", f"PERL_PATH={env['KERVLO_HOST_PERL']}",
            f"PYTHON_PATH={env['KERVLO_PYTHON']}", f"CURLDIR={curl}", f"CURL_CONFIG={config}",
            f"CURL_LDFLAGS=-L{curl}/lib -lcurl", f"EXPATDIR={runtime(context, 'expat')}", f"ZLIB_PATH={zlib}",
            f"LIBPCREDIR={runtime(context, 'pcre2')}", f"OPENSSLDIR={runtime(context, 'openssl')}",
            f"PKG_CONFIG={env['PKG_CONFIG']}", "USE_LIBPCRE2=YesPlease", "NO_GETTEXT=YesPlease",
            "NO_TCLTK=YesPlease", "NO_INSTALL_HARDLINKS=YesPlease", "NO_CROSS_DIRECTORY_HARDLINKS=YesPlease")
    return args, (("RUSTFLAGS", f"-Lnative={zlib}/lib -Clinker=cc"),)


def lua_options(context):
    env = context.environment
    target = "macosx" if context.plan.platform["os"] == "Darwin" else "linux"
    prefix = context.paths.prefix
    api = context.identity.build[1].rsplit(".", 1)[0]
    modules = prefix / "share/lua" / api
    # Make passes each macro through a shell. Preserve the C string quotes
    # around both the module path list and the native module path.
    path = f"""-DLUA_PATH_DEFAULT='"{modules}/?.lua;{modules}/?/init.lua"'"""
    cpath = f"""-DLUA_CPATH_DEFAULT='"{prefix}/lib/lua/{api}/?.so"'"""
    return (target, f"CC={env['CC']}", f"AR={env['AR']} rcu", f"RANLIB={env['RANLIB']}",
            f"MYCFLAGS={env['CFLAGS']} -fPIC {path} {cpath}", f"MYLDFLAGS={env['LDFLAGS']}")


@contextmanager
def artifact(path, *, edit=False, executable=False):
    """Open an independent regular file in place, rejecting redirected ancestors."""
    require(path.resolve(strict=True) == path, f"redirected build artifact: {path}")
    expected = checked(path, stat.S_ISREG)
    require(not executable or expected.st_mode & stat.S_IXUSR, f"expected executable: {path}")
    flags = os.O_RDWR if edit else os.O_RDONLY
    with os.fdopen(os.open(path, flags | os.O_NOFOLLOW), "r+b" if edit else "rb") as stream:
        info = entry_policy(path, os.fstat(stream.fileno()), stat.S_ISREG)
        require(same_entry(expected, info), f"changed build artifact: {path}")
        yield stream


def install_data(source, image, relative):
    directory(image)
    require(image.resolve(strict=True) == image, f"redirected image: {image}")
    target = image / relative
    parent = image
    for part in target.relative_to(image).parts[:-1]:
        require(part not in (".", ".."), f"unsafe install path: {relative}")
        parent /= part
        directory(parent, create=True)
    with artifact(source) as src, target.open("xb") as dest:
        shutil.copyfileobj(src, dest)
        os.fchmod(dest.fileno(), 0o644)


def rewrite_interpreter(path, old, new, *, executable=False):
    with artifact(path, edit=True, executable=executable) as stream:
        expected = b"#!" + os.fsencode(old)
        data = stream.read()
        require(data.startswith(expected) and data[len(expected):len(expected) + 1] in (b" ", b"\t", b"\n"),
                f"unexpected interpreter: {path}")
        stream.seek(0)
        stream.write(b"#!" + os.fsencode(new) + data[len(expected):])
        stream.truncate()


def clean_curl_config(paths):
    script = paths.image / "bin/curl-config"
    with artifact(script, edit=True, executable=True) as stream:
        lines = stream.read().splitlines(keepends=True)
        reports = [i + 1 for i, line in enumerate(lines) if line.strip() == b"--configure)"]
        require(len(reports) == 1 and reports[0] < len(lines), f"missing or ambiguous --configure branch: {script}")
        report = reports[0]
        require(re.fullmatch(rb'[ \t]*echo "[^\r\n]*"\r?\n', lines[report]),
                f"unexpected --configure report: {script}")
        mapping = b" -ffile-prefix-map=" + os.fsencode(paths.work) + b"=."
        lines[report] = re.sub(rb"('(?:CFLAGS|CXXFLAGS)=[^']*?)" + re.escape(mapping) + rb"(?=[ \t'])",
                               rb"\g<1>", lines[report])
        stream.seek(0)
        stream.write(b"".join(lines))
        stream.truncate()


def finish_install(context):
    recipe, paths, env = context.plan.recipe, context.paths, context.environment
    image = paths.image
    if recipe.profile == "libcurl":
        clean_curl_config(paths)
    elif recipe.profile == "git":
        rewrite_interpreter(image / "libexec/git-core/git-p4", env["KERVLO_PYTHON"],
                            "/usr/bin/env python3", executable=True)
        for manual in recipe.declaration["man"]:
            source = Path(env["KERVLO_EXTRA_0"]) / Path(manual).relative_to("share/man")
            install_data(source, image, manual)
    elif recipe.profile == "mc":
        install_data(image / "libexec/mc/mc-wrapper.sh", image, "share/kervlo/kervlo-mc-wrapper-path")
    elif recipe.profile == "vim":
        runtime_tools = image / "share/vim/vim92/tools"
        worker = paths.work / "tools"
        for name, old, new in (
            ("demoserver.py", "/usr/bin/python", env["KERVLO_PYTHON"]),
            ("efm_perl.pl", worker / "perl", env["KERVLO_HOST_PERL"]),
            ("mve.awk", worker / "awk", env["KERVLO_HOST_AWK"]),
        ):
            rewrite_interpreter(runtime_tools / name, old, new)
