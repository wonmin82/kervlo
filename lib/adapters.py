"""Materialize approved operations from verified contexts."""

from dataclasses import dataclass
import os
from pathlib import Path
import stat

from build_profiles import cppcheck_options, curl_options, executable, git_options, lua_options, runtime, vim_options, vim_version_flags
from engine import OPENSSL_TARGETS, DependencyPrefix, python_launcher, relative, validate_arguments
from llvm_profile import cmake_arguments
from host_tools import openssl_directory
from store import checked, confined, directory, require


@dataclass(frozen=True)
class Command:
    operation: str
    cwd: Path
    argv: tuple
    environment: tuple = ()


def resolve(context, reference):
    kind = "build" if reference.tool else "runtime"
    require(reference.name in context.plan.recipe.declaration[kind], f"not a direct {kind} dependency")
    prefix = context.dependencies[reference.name]
    directory(prefix)
    if not reference.path:
        require(not reference.tool, "tool path required")
        return str(prefix)
    path = prefix / relative(reference.path)
    target = confined(path, prefix)
    if reference.tool:
        require(reference.path == f"bin/{reference.name}" and checked(target, stat.S_ISREG).st_mode & 0o100,
                f"invalid managed executable: {path}")
    else:
        checked(target, stat.S_ISDIR)
    return str(path)


def cmake_options(env):
    args = ("-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF",
            "-DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF", "-DCMAKE_FIND_USE_CMAKE_ENVIRONMENT_PATH=OFF",
            "-DCMAKE_SYSTEM_IGNORE_PREFIX_PATH=/usr/local;/opt/homebrew;/opt/local",
            "-DFETCHCONTENT_FULLY_DISCONNECTED=ON")
    if "SDKROOT" in env:
        args += (f"-DCMAKE_OSX_SYSROOT={env['SDKROOT']}", f"-DCMAKE_OSX_ARCHITECTURES={env['KERVLO_ARCH']}")
    return args


def create_image(paths):
    """Create a fresh, empty image for engine-owned file installation."""
    directory(paths.dest)
    require(paths.dest.resolve(strict=True) == paths.dest and not any(paths.dest.iterdir()),
            f"unexpected staging destination: {paths.dest}")
    require(paths.image == paths.dest / paths.prefix.relative_to("/"), "incorrect staging image")
    paths.image.mkdir(parents=True)


def commands(context):
    recipe, paths = context.plan.recipe, context.paths
    env = context.environment
    src, out, prefix, dest = paths.source, str(paths.output), str(paths.prefix), str(paths.dest)
    jobs = str(context.resources.jobs)
    generated = validate_arguments(recipe)
    args = tuple(f"{v[0]}={resolve(context, v[1])}" if isinstance(v, tuple) else v for v in recipe.arguments)

    def managed(name):
        return resolve(context, DependencyPrefix(name, f"bin/{name}", True))

    if recipe.system == "cmake":
        if recipe.profile == "llvm-bootstrap":
            args = cmake_arguments(context)
        elif recipe.profile == "cppcheck":
            args += cppcheck_options(context)
        cmake = managed("cmake")
        ninja = recipe.generator == "ninja"
        generator = "Ninja" if ninja else "Unix Makefiles"
        program = managed("ninja") if ninja else env["KERVLO_HOST_MAKE"]
        tools = tuple(f"-DCMAKE_{key}={env[var]}" for key, var in (
            ("C_COMPILER", "CC"), ("CXX_COMPILER", "CXX"), ("LINKER", "LD"),
            ("AR", "AR"), ("RANLIB", "RANLIB"), ("NM", "NM")))
        yield Command("configure", src, (
            cmake, "-S", str(src), "-B", out, "-G", generator, *cmake_options(env),
            f"-DCMAKE_MAKE_PROGRAM={program}", f"-DCMAKE_INSTALL_PREFIX={prefix}", "-DCMAKE_INSTALL_LIBDIR=lib",
            *tools, f"-DCMAKE_PREFIX_PATH={env['KERVLO_CMAKE_PREFIXES']}", "-DCMAKE_FIND_NO_INSTALL_PREFIX=ON",
            "-DCMAKE_EXPORT_NO_PACKAGE_REGISTRY=ON", "-DCMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH=OFF",
            f"-DCMAKE_INSTALL_RPATH={env['KERVLO_INSTALL_RPATH']}", "-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=OFF",
            f"-DPKG_CONFIG_EXECUTABLE={env['PKG_CONFIG']}", "-DPKG_CONFIG_USE_CMAKE_PREFIX_PATH=OFF", *args))
        yield Command("build", src, (cmake, "--build", out, "--parallel", jobs))
        yield Command("install", src, (cmake, "--install", out),
                      (("DESTDIR", dest),) if context.stage.final else ())
        return
    if recipe.system == "meson":
        meson = managed("meson")
        ninja = (("NINJA", managed("ninja")),)
        yield Command("configure", src, (meson, "setup", out, str(src), f"--prefix={prefix}", "--libdir=lib",
                      "--wrap-mode=nofallback", "--buildtype=release", "--default-library=shared", *args), ninja)
        yield Command("build", src, (meson, "compile", "-C", out, "-j", jobs), ninja)
        yield Command("install", src, (meson, "install", "-C", out, "--no-rebuild", f"--destdir={dest}"), ninja)
        return
    if recipe.system == "files":
        yield from files(context)
        return
    if recipe.profile == "ninja-bootstrap":
        yield Command("bootstrap", src, (env["KERVLO_PYTHON"], "configure.py", "--bootstrap",
                                         f"--with-python={env['KERVLO_PYTHON']}"))
        checked(src / "ninja", stat.S_ISREG)
        create_image(paths)
        target = paths.image / "bin"
        target.mkdir()
        yield Command("install", src, (context.tools["install"], "-m", "755", "ninja", str(target / "ninja")))
        return
    settings = recipe.declaration["config"]["build"]
    make_args = make_env = make_dir = ()
    install = "install"
    if recipe.profile == "cmake-bootstrap":
        ssl = resolve(context, DependencyPrefix("openssl"))
        yield Command("bootstrap", src, ("./bootstrap", f"--prefix={prefix}", f"--parallel={jobs}", "--",
                      *cmake_options(env), "-DBUILD_TESTING=OFF", "-DBUILD_CursesDialog=OFF",
                      "-DCMAKE_USE_OPENSSL=ON", f"-DOPENSSL_ROOT_DIR={ssl}", "-DOPENSSL_USE_STATIC_LIBS=ON",
                      "-DCURL_CA_FALLBACK=ON", "-DCMAKE_DISABLE_FIND_PACKAGE_Libidn2=TRUE"))
    elif recipe.profile == "openssl":
        host = context.identity.record()["host"]
        cert = host["openssldir"] if host["os"] == "Linux" else "/etc/ssl"
        yield Command("Configure", src, (env["KERVLO_HOST_PERL"], "./Configure", OPENSSL_TARGETS[host["os"], host["arch"]],
                      f"--prefix={prefix}", f"--openssldir={cert}", "--libdir=lib",
                      "no-shared", "no-module", "no-tests", "-fPIC"))
        install = "install_sw"
    elif recipe.system == "autotools":
        args += tuple(f"{key}={paths.prefix / value if isinstance(value, Path) else value}"
                      for key, value in generated)
        before = configure_only = ()
        if recipe.profile in ("ncurses", "zlib"):
            require(settings["env"]["CFLAGS"] == ("-fPIC",), "missing PIC declaration")
            make_env = (("CFLAGS", env["CFLAGS"] + " -fPIC"),)
            if recipe.profile == "zlib":
                before = ("--static",)
        elif recipe.profile == "libcurl":
            options, make_env = curl_options(context)
            args = options + args
        elif recipe.profile == "mc":
            make_env = (("PERL_FOR_BUILD", env["KERVLO_HOST_PERL"]), ("PERL", "/usr/bin/env perl"),
                        ("PYTHON", "/usr/bin/env python3"))
        elif recipe.profile == "vim":
            args, make_env, configure_only = vim_options(context)
        yield Command("configure", src, ("./configure", *before, f"--prefix={prefix}", f"--libdir={prefix}/lib", *args),
                      make_env + configure_only)
        if recipe.profile == "zlib":
            make_env = ()
        if "make_dir" in settings:
            make_dir = ("-C", relative(settings["make_dir"]))
    elif recipe.profile == "git":
        make_args, make_env = git_options(context)
        worker = Path(__file__).with_name("build.sh")
        yield Command("curl-config", src, ("/bin/bash", "-p", str(worker), "curl-config"))
    elif recipe.profile == "lua":
        make_args = lua_options(context)
    make = env["KERVLO_HOST_MAKE"]
    yield Command("build", src, (make, *make_dir, "-j", jobs, *make_args), make_env)
    if recipe.profile == "lua":
        yield Command("install", src, (make, f"INSTALL_TOP={paths.image}", "install"))
    else:
        yield Command("install", src, (make, *make_dir, *make_args, f"DESTDIR={dest}", install), make_env)


def check_openssl_directory(plan, host):
    if plan.host_rule == "linux-certificate-directory":
        require(openssl_directory() == host["openssldir"],
                "OpenSSL configuration directory changed after planning")


def operation_path(context, command):
    """Locate the real build directory or staging image for diagnostics."""
    if command.operation == "install":
        return context.paths.image
    if context.plan.recipe.system in ("cmake", "meson"):
        return context.paths.output
    if command.argv[1:2] == ("-C",):
        return command.cwd / command.argv[2]
    return command.cwd


def before_command(context, command):
    if context.plan.recipe.profile == "vim" and command.operation == "configure":
        vim_version_flags(context)
    if command.operation == "Configure":
        check_openssl_directory(context.plan, context.identity.record()["host"])
    if command.argv[1:2] == ("-C",):
        directory(confined(command.cwd / command.argv[2], command.cwd))


def files(context):
    paths = context.paths
    name = context.plan.recipe.name
    profile = context.plan.recipe.profile
    create_image(paths)
    binary = paths.image / python_launcher(name, profile)
    binary.parent.mkdir()
    python = context.environment["KERVLO_PYTHON"]
    if profile == "python-launcher":
        script = "libexec/android-repo/repo"
        target = paths.image / script
        target.parent.mkdir(parents=True)
        checked(paths.source, stat.S_ISREG)
        yield Command("install", paths.work, (context.tools["install"], "-m", "644", str(paths.source), str(target)))
        git = runtime(context, "git")
        executable(git / "bin/git", git)
        header = f'PATH="{git}/bin:$PATH"\nexport PATH\n'
        flags = "-E -s"
    else:
        require(profile == "python-app", "unregistered file installation")
        script = "share/meson/meson.py"
        target = paths.image / "share/meson"
        target.mkdir(parents=True)
        checked(paths.source / "meson.py", stat.S_ISREG)
        directory(paths.source / "mesonbuild")
        yield Command("install", paths.source, (context.tools["cp"], "-R", "meson.py", "mesonbuild", str(target)))
        header, flags = "", "-E -s -B"
    with binary.open("x") as stream:
        stream.write(f'#!/bin/sh\n{header}exec "{python}" {flags} "{paths.prefix}/{script}" "$@"\n')
        os.fchmod(stream.fileno(), 0o755)
