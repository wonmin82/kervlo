"""Closed build contracts. Planning accepts values only, never host probes."""

from dataclasses import dataclass, replace
import json
from pathlib import Path
import re
from types import MappingProxyType
from typing import Optional

from llvm_profile import fixed_options, validate_llvm
from resources import ResourcePolicy
from store import NAME, identity_hash, require, token


def freeze(value):
    if isinstance(value, (dict, MappingProxyType)):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(map(freeze, value))
    require(value is None or type(value) is DependencyPrefix or isinstance(value, (bool, int, str, Path)),
            "unsupported plan input")
    return value


@dataclass(frozen=True)
class BuildIdentity:
    build: tuple
    payload: bytes
    recipe_digest: str
    patch_digests: tuple[tuple[str, str], ...]
    tool_digests: tuple[tuple[str, str, str], ...]

    @classmethod
    def capture(cls, value):
        # Copy only ordered string pins for repeated checks. Keep the record encoding unchanged.
        host = value["host"]
        tools = tuple((name, host["tools"][name], checksum)
                      for name, checksum in host.get("tool_digests", {}).items())
        return cls((value["name"], value["version"], identity_hash(value)), json.dumps(value).encode(),
                   value["recipe"], tuple(value["patches"].items()), tools)

    def record(self):
        # Consumers that write JSON or call existing record validators get independent copies.
        return json.loads(self.payload)


@dataclass(frozen=True)
class DependencyPrefix:
    name: str
    path: str = ""
    tool: bool = False


@dataclass(frozen=True)
class StageToolchain:
    stage: str


@dataclass(frozen=True)
class BuildStage:
    name: str
    output: str
    final: bool
    toolchain: Optional[StageToolchain] = None
    source: str = ""
    private_prefix: str = ""


def relative(path):
    require(isinstance(path, str) and all(re.fullmatch(r"[A-Za-z0-9_+.-]+", part)
            and part not in (".", "..") for part in path.split("/")), f"unsafe relative path: {path!r}")
    return path


def validate_stages(stages):
    previous, paths = set(), set()
    require(stages, "no build stages")
    for index, stage in enumerate(stages):
        token(NAME, stage.name, "stage")
        token(NAME, stage.output, "build directory")
        require(stage.output not in {"home", "tmp", "tools", "source", "dest", "prefix"}
                and stage.output not in paths and stage.name not in previous, "duplicate or reserved stage path")
        require(stage.final is (index == len(stages) - 1), "only the last stage may publish")
        require(stage.final is (not stage.private_prefix), "invalid stage destination")
        if stage.private_prefix:
            token(NAME, stage.private_prefix, "private prefix")
            require(stage.private_prefix not in paths and stage.private_prefix != stage.output
                    and stage.private_prefix.startswith("bootstrap-"), "overlapping private prefix")
            paths.add(stage.private_prefix)
        require(not stage.output.startswith(("worker-", "extra")), "reserved stage directory")
        if stage.toolchain is not None:
            require(stage.toolchain.stage in previous, "stage needs an earlier toolchain")
        if stage.source:
            relative(stage.source)
        require(stage.name not in {"source", "tools", "tmp", "home", "prefix", "dest"}
                and not stage.name.startswith("extra"), "reserved stage directory")
        previous.add(stage.name)
        paths.add(stage.output)
    require(stages[-1].output not in {s.name for s in stages[:-1]}, "overlapping stage directories")
    return tuple(stages)


@dataclass(frozen=True)
class Recipe:
    name: str
    system: str
    generator: str
    profile: str
    native: bool
    source_kind: str
    declaration: object
    arguments: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "declaration", freeze(self.declaration))
        object.__setattr__(self, "arguments", freeze(self.arguments))


@dataclass(frozen=True)
class BuildPlan:
    recipe: Recipe
    platform: object
    stages: tuple
    tools: tuple
    policy: ResourcePolicy
    options: object
    host_rule: str
    worker: bool = False


@dataclass(frozen=True)
class Paths:
    work: Path
    source: Path
    output: Path
    prefix: Path
    dest: Path
    image: Path


@dataclass(frozen=True)
class BuildContext:
    identity: BuildIdentity
    plan: BuildPlan
    stage: BuildStage
    paths: Paths
    dependencies: object
    runtime: tuple
    environment: object
    tools: object
    resources: object


# System, generator and profile-specific constraints. No plugin discovery.
ADAPTERS = {
    ("autotools", ""): (("make",), ()),
    ("make", ""): (("make",), ()),
    ("cmake", "make"): (("make",), ("cmake",)),
    ("cmake", "ninja"): ((), ("cmake", "ninja")),
    ("meson", "ninja"): ((), ("meson", "ninja")),
    ("bootstrap", ""): ((), ()),
    ("files", ""): ((), ()),
}
PROFILES = {
    "llvm": ("cmake", "ninja", "llvm-bootstrap"),
    "ncurses": ("autotools", "", "ncurses"),
    "openssl": ("make", "", "openssl"),
    "cmake": ("bootstrap", "", "cmake-bootstrap"),
    "ninja": ("bootstrap", "", "ninja-bootstrap"),
    "meson": ("files", "", "meson"),
    "repo": ("files", "", "repo"),
}
# N05 will retire the old bindings with the shell worker. Keep its
# translation separate from the closed TOML profile registry until then.
TOML_PROFILES = {
    **PROFILES,
    "meson": ("files", "", "python-app"), "repo": ("files", "", "python-launcher"),
    "zlib": ("autotools", "", "zlib"), "cppcheck": ("cmake", "make", "cppcheck"),
    "lua": ("make", "", "lua"), "git": ("make", "", "git"),
    "libcurl": ("autotools", "", "libcurl"), "mc": ("autotools", "", "mc"),
    "vim": ("autotools", "", "vim"),
}
# Explicit integration bindings for the trusted pre-cutover worker. No retry on planning errors.
WORKERS = {"git": "make", "gettext": "make", "lua": "make", "libcurl": "autotools",
           "mc": "autotools", "vim": "autotools", "wget": "autotools", "cppcheck": "cmake",
           "zlib": "make", "zstd": "cmake"}
PROFILE_HOST = {"openssl": ("perl",), "cmake-bootstrap": ("make",)}
PROFILE_RUNTIME = {"cmake-bootstrap": ("openssl",), "repo": ("git",), "python-launcher": ("git",)}
OPENSSL_TARGETS = {
    ("Darwin", "arm64"): "darwin64-arm64-cc", ("Darwin", "x86_64"): "darwin64-x86_64-cc",
    ("Linux", "arm64"): "linux-aarch64", ("Linux", "x86_64"): "linux-x86_64",
}
LLVM = ResourcePolicy(True, True, True)
LLVM_STAGES = (
    BuildStage("stage-1", "stage-1", False, source="llvm", private_prefix="bootstrap-1"),
    BuildStage("stage-2", "stage-2", False, StageToolchain("stage-1"), "llvm", "bootstrap-2"),
    BuildStage("stage-3", "stage-3", True, StageToolchain("stage-2"), "llvm"),
)


class Profile:
    @staticmethod
    def requirements(recipe, platform):
        host, managed = ADAPTERS[recipe.system, recipe.generator]
        data = recipe.declaration
        for tool in managed:
            require(tool in data["build"], f"{recipe.name} must declare managed {tool}")
        for name in PROFILE_RUNTIME.get(recipe.profile, ()):
            require(name in data["runtime"], f"{recipe.name} must declare runtime {name}")
        return host + PROFILE_HOST.get(recipe.profile, ())

    @staticmethod
    def resolve_options(recipe, inputs):
        if recipe.profile == "llvm-bootstrap":
            extra = inputs.get("extra_target", "")
            require(extra in ("", "X86", "AArch64"), "invalid LLVM target")
            native = "X86" if inputs["arch"] == "x86_64" else "AArch64"
            return freeze({"extra_target": "" if extra == native else extra})
        return freeze({})

    @staticmethod
    def resource_policy(recipe):
        return LLVM if recipe.profile == "llvm-bootstrap" else ResourcePolicy(recipe.native)

    @staticmethod
    def create_plan(recipe, inputs):
        if recipe.profile == "llvm-bootstrap":
            validate_llvm(recipe, inputs["os"])
            return LLVM_STAGES
        return (BuildStage("build", "build", True),)


def plan(recipe, platform, extra_target="", *, worker=False):
    name = token(NAME, recipe.name, "package")
    require(platform.get("os") in ("Linux", "Darwin") and platform.get("arch") in ("arm64", "x86_64"),
            f"{name}: unsupported platform")
    if recipe.system == "cmake" and not recipe.generator:
        recipe = replace(recipe, generator="make")
    combo = (recipe.system, recipe.generator, recipe.profile)
    registry = TOML_PROFILES if "schema" in recipe.declaration else PROFILES
    require(combo[:2] in ADAPTERS and combo == registry.get(name, (*combo[:2], "")),
            f"{name}: unsupported system/generator/profile {combo}")
    require(recipe.system not in ("bootstrap", "files") or recipe.profile, f"{name}: missing profile")
    require(recipe.native is (recipe.system != "files") and recipe.source_kind ==
            ("file" if recipe.profile in ("repo", "python-launcher") else "archive"),
            f"{name}: incompatible native or source capability")
    data = recipe.declaration
    for field in ("host", "build", "runtime"):
        values = data[field]
        require(len(values) == len(set(values)), f"{name}: repeated {field} entry")
        for item in values:
            token(NAME, item, field)
    require(not set(data["build"]) & set(data["runtime"]), f"{name}: overlapping dependency roles")
    require(not data.get("options") or recipe.profile == "llvm-bootstrap",
            f"{name}: unsupported options")
    require(not set(data["build"]) & {"python", "python3"} and not set(data["host"]) & {"python", "python3"},
            f"{name}: Python commands are reserved by the engine")
    require(name not in data["build"] + data["runtime"], f"{name}: self dependency")
    require(not worker or WORKERS.get(name) == recipe.system, f"{name}: no registered worker")
    validate_arguments(recipe)
    if recipe.profile == "ncurses":
        require({"--enable-widec", "--enable-pc-files", "--with-normal", "--without-shared",
                 "--disable-db-install"} <= set(recipe.arguments), "incomplete ncurses features")
    inputs = {**platform, "extra_target": extra_target, "worker": worker}
    stages = validate_stages(Profile.create_plan(recipe, inputs))
    rule = "apple-debugserver" if recipe.profile == "llvm-bootstrap" else ""
    if platform["os"] == "Linux":
        rule = {"openssl": "linux-certificate-directory", "llvm-bootstrap": "linux-gcc"}.get(recipe.profile, "")
    if len(stages) > 1:
        require(recipe.system == "cmake" and not worker, "private stages require direct CMake installation")
    return BuildPlan(recipe, freeze(platform), stages,
                     Profile.requirements(recipe, platform), Profile.resource_policy(recipe),
                     Profile.resolve_options(recipe, inputs), rule, worker)


PREFIX_OPTIONS = {"--with-libssl-prefix": "openssl", "--with-libz-prefix": "zlib"}


# Paths are relative to the final prefix. Strings are fixed system values, including search lists.
PROFILE_OPTIONS = MappingProxyType({
    "ncurses": (
        ("--with-pkg-config-libdir", Path("lib/pkgconfig")),
        ("--with-default-terminfo-dir", "/usr/share/terminfo"),
        ("--with-terminfo-dirs", "/usr/share/terminfo:/lib/terminfo:/etc/terminfo"),
    ),
})


def autotools_key(value):
    name = value.partition("=")[0]
    if name.startswith("--without-"):
        return "--with-" + name[len("--without-"):]
    if name.startswith("--disable-"):
        return "--enable-" + name[len("--disable-"):]
    return name


def validate_arguments(recipe):
    generated = PROFILE_OPTIONS.get(recipe.profile, ())
    reserved = {key for key, _ in generated}
    seen = set()
    for arg in recipe.arguments:
        if isinstance(arg, tuple):
            require(len(arg) == 2 and isinstance(arg[0], str), "invalid prefix option")
            flag, ref = arg
            require(recipe.system == "autotools" and flag in PREFIX_OPTIONS
                    and type(ref) is DependencyPrefix and ref.name == PREFIX_OPTIONS[flag]
                    and ref.path == "" and ref.tool is False and ref.name in recipe.declaration["runtime"],
                    f"{recipe.name}: invalid prefix reference for {flag}")
        else:
            if reserved and isinstance(arg, str):
                require(autotools_key(arg) not in reserved, f"{recipe.name}: profile owns option {arg}")
            flag = validate_argument(recipe.system, arg)
        require(flag not in seen, f"{recipe.name}: duplicate argument {flag}")
        seen.add(flag)
    return generated


def validate_argument(system, value):
    # Only reviewed feature switches can enter argv. No free-form cache variables or make expressions.
    switches = {
        "autotools": r"--(?:enable|disable|without)-[a-z0-9-]+|"
                     r"--with-(?:crypto=openssl|libz|normal|ssl=openssl|included-regex|screen=ncursesw|search-engine=glib)",
        "cmake": r"-D(?:EXPAT_[A-Z_]+|BUILD_SHARED_LIBS|UTF8PROC_ENABLE_TESTING|"
                 r"ZSTD_BUILD_(?:SHARED|STATIC|PROGRAMS|TESTS)|CMAKE_POSITION_INDEPENDENT_CODE|"
                 r"HAVE_RULES|BUILD_(?:CLI|GUI|TESTS|MANPAGE)|USE_BUNDLED_TINYXML2)=(?:ON|OFF)",
        "meson": r"-D(?:tests|nls|documentation|man-pages|introspection|selinux|libmount|libelf|dtrace|systemtap|sysprof)=(?:false|disabled)",
    }
    require(system in switches and isinstance(value, str) and re.fullmatch(switches[system], value),
            f"unsupported {system} feature: {value!r}")
    if system == "autotools":
        key = autotools_key(value)
        require(key not in PREFIX_OPTIONS, f"reserved dependency prefix option: {value}")
        return key
    if system in ("cmake", "meson"):
        return value.partition("=")[0]
    return value


def current_recipe(name, data):
    """Translate only current catalog metadata. The TOML loader will construct Recipe directly."""
    system = WORKERS.get(name, {"glib": "meson"}.get(name, data["adapter"]))
    default = {"cmake": "make", "meson": "ninja"}.get(system, "")
    system, generator, profile = PROFILES.get(name, (system, default, ""))
    args = tuple(data["features"]) if name not in WORKERS else ()
    if name == "libssh2":
        args = ("--with-crypto=openssl", ("--with-libssl-prefix", DependencyPrefix("openssl")),
                "--with-libz", ("--with-libz-prefix", DependencyPrefix("zlib")), "--disable-examples-build")
    return Recipe(name, system, generator, profile, data.get("native", "yes") == "yes" and
                  data["adapter"] != "script", "file" if data["adapter"] == "script" else "archive",
                  data, args)


def current_plan(name, data, platform, extra_target=""):
    recipe = current_recipe(name, data)
    if recipe.profile == "llvm-bootstrap":
        recipe = replace(recipe, declaration={**data, "source_dir": "llvm", "options": fixed_options(platform["os"])})
    return plan(recipe, platform, extra_target, worker=name in WORKERS)


INSTALL_TOOLS = {"bash", "cat", "chmod", "cp", "install", "mkdir", "sh"}
NATIVE_BUILD_TOOLS = set("""
awk basename bzip2 cksum cmp comm cut date dd diff dirname echo env expr false
file find getconf grep gzip head hostname id ln ls mktemp mv od paste printf pwd
readlink rm rmdir sed sleep sort stat strip tail tar tee test touch tr true uname uniq wc whoami xargs
""".split())
PYTHON_COMMANDS = ("python", "python3")


def shared_tools(native, os_name, patches):
    result = set(INSTALL_TOOLS)
    if native:
        result |= NATIVE_BUILD_TOOLS | {"ar", "as", "ld", "nm", "ranlib"}
        result |= {"xcrun", "libtool", "lipo"} if os_name == "Darwin" else {"readelf"}
    if patches:
        result.add("patch")
    return result


def reserved_commands(native):
    return PYTHON_COMMANDS + (("cc", "c++") if native else ())


def providers(build_plan, shared, reserved):
    data = build_plan.recipe.declaration
    claims = {}

    def add(command, origin, provider):
        previous = claims.get(command)
        require(previous is None or previous[0] == provider,
                f"command {command} conflict: {previous} and {origin} ({provider})")
        claims[command] = (provider, origin)

    for command in reserved:
        add(command, "engine", "reserved")
    for command in sorted(shared):
        add(command, "shared", "host")
    for command in build_plan.tools:
        add(command, "adapter/profile", "host")
    for command in data["host"]:
        add(command, "dependencies.host", "host")
    for command in data["build"]:
        add(command, "dependencies.build", "managed")
    return {key for key, (kind, _) in claims.items() if kind == "host"}
