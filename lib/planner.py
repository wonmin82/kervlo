"""Read one local catalog snapshot. No store access, worker or tool probes."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from types import MappingProxyType

import console
from engine import OPENSSL_TARGETS
from test_contracts import EXAMPLE, FIXTURES
from recipe import DEPENDENCY_VERSIONS, SHARED_LIBRARIES, TARGETS, decode, effective_plan
from store import NAME, claim_exports, export_destinations, matches, require


def safe_entry(path, directory=False):
    info = path.lstat()
    require((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
             and info.st_nlink == 1 and not info.st_mode & 0o111)
            and info.st_uid in (0, os.getuid()) and not info.st_mode & 0o022,
            f"unsafe input: {path.name}")
    return info


def read_input(root, relative, *, candidate=None):
    if candidate is not None:
        require(root == candidate.root and relative.as_posix() in candidate.items, "unlisted candidate input")
    path = root
    for part in relative.parts[:-1]:
        path /= part
        safe_entry(path, directory=True)
    path /= relative.name
    before = safe_entry(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(os.path.samestat(before, opened) and path.resolve(strict=True) == path, f"replaced {relative}")
        raw = stream.read() if candidate is None else candidate.catalog_bytes(relative, stream)
        final = safe_entry(path)
        require(os.path.samestat(opened, final) and before.st_ctime_ns == final.st_ctime_ns
                and len(raw) == before.st_size and path.resolve(strict=True) == path, f"changed {relative}")
    return raw


class Catalog:
    """List names once. Read only the selected closure, including separate test inputs."""

    def __init__(self, root, *, example=False, candidate=None):
        self.registry = EXAMPLE if example else FIXTURES
        require(root.resolve(strict=True) == root, "noncanonical catalog root")
        self.root = root
        safe_entry(root, directory=True)
        safe_entry(root / "packages", directory=True)
        self.entries = {}
        for path in sorted((root / "packages").iterdir()):
            self.entries.setdefault(path.stem.casefold(), []).append(path.name)
        self.candidate = candidate
        if candidate is not None:
            candidate.check_catalog(root, self.entries)
        self.inputs = {}
        self.recipes = {}
        self.failures = {}
        self.plans = {}
        self.errors = {}

    def names(self):
        return tuple(name for name in self.entries if matches(NAME, name))

    def read(self, path):
        if path not in self.inputs:
            try:
                self.inputs[path] = read_input(self.root, path, candidate=self.candidate)
            except (OSError, ValueError, RuntimeError):
                if self.candidate is None:
                    raise
                raise ValueError("candidate catalog input changed or unavailable") from None
        return self.inputs[path]

    def raw_recipe(self, name):
        require(matches(NAME, name), "invalid recipe name")
        names = self.entries.get(name)
        require(names, "missing TOML file")
        require(names == [name + ".toml"], "unsupported format, duplicate or case collision")
        return self.read(Path("packages", name + ".toml"))

    def load(self, name):
        require(matches(NAME, name), "invalid recipe name")
        if name in self.failures:
            raise ValueError(f"secondary: {self.failures[name]}")
        if name not in self.recipes:
            try:
                raw = self.raw_recipe(name)
                data = decode(raw, self.registry)
                patches = {}
                for item in data["source"].get("patches", ()):
                    relative = Path("patches", name, data["package"]["version"], item)
                    patches[item] = sha256(self.read(relative)).hexdigest()
                self.recipes[name] = data, sha256(raw).hexdigest(), patches
            except (ValueError, OSError, RuntimeError) as error:
                self.failures[name] = str(error)
                raise
        return self.recipes[name]

    def effective(self, name, target, extra_target):
        key = name, target, extra_target
        if key in self.errors:
            raise ValueError(f"secondary: {self.errors[key]}")
        if key not in self.plans:
            data, digest, patches = self.load(name)
            try:
                self.plans[key] = effective_plan(name, data, target, digest, patches, extra_target, self.registry)
            except (ValueError, OSError, RuntimeError) as error:
                self.errors[key] = str(error)
                raise
        return self.plans[key]

    def recheck(self, nodes=None):
        current = Catalog(self.root, example=self.registry is EXAMPLE, candidate=self.candidate)
        require(current.entries == self.entries, "catalog inventory changed")
        if nodes is not None:
            selected = tuple(nodes)
            require(current.source_inputs(selected) == self.source_inputs(selected), "execution inputs changed")
            return
        for relative, raw in self.inputs.items():
            require(current.read(relative) == raw, f"changed input: {relative}")

    def inventory(self):
        return {str(path): sha256(raw).hexdigest() for path, raw in sorted(self.inputs.items())}

    def source_inputs(self, nodes):
        """Full recipe snapshot with patches restricted to the actual execution graph."""
        recipes, patches = {}, {}
        for name in self.names():
            recipes[name] = sha256(self.raw_recipe(name)).hexdigest()
        require(len(recipes) == len(self.entries), "invalid file in catalog")
        for name in nodes:
            data, _, hashes = self.load(name)
            for patch, digest in hashes.items():
                patches[f"patches/{name}/{data['package']['version']}/{patch}"] = digest
        return recipes, patches


@dataclass(frozen=True)
class Resolution:
    primary: object
    auxiliary: object
    disabled: object
    nodes: object


def resolve(catalog, target, roots, *, validate=False, extra_target=""):
    nodes, failed, disabled, completed = {}, set(), {}, set()
    errors, active = [], []
    owners = {}

    def visit(name, via, direct=False):
        path = " -> ".join([*active, name])
        where = f"{'/'.join(target)} {path} ({via} → packages/{name}.toml)"
        if name in active:
            errors.append(f"{where}: dependency cycle")
            return False
        if name in failed:
            errors.append(f"{where}: secondary failure")
            return False
        if name not in nodes:
            try:
                node = catalog.effective(name, target, extra_target)
                if "disabled" not in node.recipe.declaration:
                    claim_exports(owners, name, export_destinations(node.recipe.declaration))
                nodes[name] = node
            except (ValueError, OSError, RuntimeError) as error:
                errors.append(f"{where}: {error}")
                failed.add(name)
                return False
        declaration = nodes[name].recipe.declaration
        if "disabled" in declaration:
            if not (direct and validate):
                errors.append(f"{where}: package.disabled: {declaration['disabled']}")
                return False
            disabled[name] = declaration["disabled"]
        if name in completed:
            return True
        active.append(name)
        valid = True
        pins = DEPENDENCY_VERSIONS.get(name, {})
        for field in ("build", "runtime"):
            for i, dependency in enumerate(declaration[field]):
                location = declaration["dependency_locations"][field][i]
                if not visit(dependency, f"{name}.{location}"):
                    valid = False
                elif field == "build" and f"bin/{dependency}" not in artifacts(nodes[dependency])["required"]:
                    errors.append(f"{where}: {location} requires a provider of bin/{dependency}")
                    valid = False
                elif dependency in pins and nodes[dependency].recipe.declaration["version"] != pins[dependency]:
                    errors.append(f"{where}: {location} needs {dependency} {pins[dependency]}")
                    valid = False
        for location, case in zip(declaration["test_locations"], declaration["tests"], strict=True):
            for i, tool in enumerate(case.get("tools", ())):
                if not visit(tool, f"{name}/{case['id']} {location}.tools[{i}]"):
                    valid = False
        active.pop()
        (completed if valid else failed).add(name)
        return valid

    for name in roots:
        visit(name, "request", True)
    require(not errors, "\n".join(errors))

    def ordered(names):
        result = {}

        def add(name):
            if name in result or name in disabled:
                return
            data = nodes[name].recipe.declaration
            for item in data["build"] + data["runtime"]:
                add(item)
            result[name] = nodes[name]

        for name in names:
            add(name)
        return MappingProxyType(result)

    primary = ordered(roots)
    tools = (tool for node in primary.values() for case in node.recipe.declaration["tests"]
             for tool in case.get("tools", ()))
    return Resolution(primary, ordered(tools), MappingProxyType(disabled), MappingProxyType(nodes))


def as_dict(value):
    if isinstance(value, MappingProxyType):
        return {k: as_dict(v) for k, v in value.items()}
    return value


# Logical installation paths. No lookup or claim of their current presence.
PRIVATE_OUTPUTS = {
    "gettext": ("bin/gettext", "bin/ngettext"), "lua": ("bin/lua", "lib/liblua.a"),
    "meson": ("bin/meson", "share/meson/meson.py"), "pkgconf": ("bin/pkgconf",),
    "libcurl": ("bin/curl-config",), "ncurses": ("lib/libncursesw.a",),
    "openssl": ("lib/libssl.a", "lib/libcrypto.a"), "zlib": ("lib/libz.a",),
    "zstd": ("lib/libzstd.a",), "repo": ("libexec/android-repo/repo",),
}


def artifacts(node):
    return artifact_contract(node.recipe.name, node.recipe.declaration, node.platform["os"],
                             node.platform["arch"], node.recipe.profile == "llvm-bootstrap")


def artifact_contract(name, data, system, arch, llvm):
    mac = system == "Darwin"
    suffix = "dylib" if mac else "so"
    required = [f"bin/{command}" for command in data["bin"]]
    required.extend(data["man"])
    required.extend(f"share/kervlo/{helper}" for helper in data["helpers"])
    required.extend(PRIVATE_OUTPUTS.get(name, ()))
    optional = []
    if name in SHARED_LIBRARIES:
        required.append(f"lib/lib{SHARED_LIBRARIES[name]}.{suffix}")
    if llvm:
        required.extend((f"lib/libomp.{suffix}", "lib/clang/23/include/omp.h", "include/kervlo-cxx/v1/vector",
                         "lib/cmake/llvm/LLVMConfig.cmake", "share/kervlo/libcxx.cfg",
                         f"lib/kervlo-cxx/libc++.{suffix}",
                         "lib/kervlo-cxx/libc++.1.dylib" if mac else "lib/kervlo-cxx/libc++.so.1"))
        optional.append("bin/llvm-lit")
        if mac:
            optional.append("bin/lldb-server")
        else:
            machine = "aarch64" if arch == "arm64" else "x86_64"
            required.extend(f"lib/clang/23/lib/linux/clang_rt.{obj}-{machine}.o" for obj in ("crtbegin", "crtend"))
            required.append(f"bin/{machine}-unknown-linux-gnu.cfg")
            if machine == "x86_64":
                required.append("bin/x86_64-pc-linux-gnu.cfg")
    return {"required": required, "optional": optional}


def describe(node):
    recipe = node.recipe
    data = recipe.declaration
    build = data["config"]["build"]
    options = {k: as_dict(v) for k, v in build.items() if k not in ("system", "generator", "profile", "options")}
    options.update(as_dict(build.get("options", MappingProxyType({}))))
    options.update(node.options)
    if recipe.profile == "openssl":
        options["target"] = OPENSSL_TARGETS[node.platform["os"], node.platform["arch"]]
    if node.host_rule == "linux-certificate-directory":
        options["openssldir_rule"] = {"if_directory": "/etc/pki/tls", "otherwise": "/etc/ssl"}
    return {
        "name": recipe.name, "version": data["version"], "system": recipe.system,
        "generator": recipe.generator or None, "profile": recipe.profile or "default",
        "dependencies": as_dict(data["config"]["dependencies"]), "options": options,
        "stages": [{"name": stage.name, "toolchain": stage.toolchain.stage if stage.toolchain else "host",
                    "destination": "final" if stage.final else "private"} for stage in node.stages],
        "exports": as_dict(data["config"]["exports"]), "artifacts": artifacts(node),
    }


def render(roots, target, primary, machine):
    packages = [describe(item) for item in primary.values()]
    if machine:
        return json.dumps({"schema": 1, "kind": "static", "platform": {"os": target[0], "arch": target[1]},
                           "roots": roots, "order": list(primary), "packages": packages}) + "\n"
    items = [("Request", " ".join(roots)), ("Target", "/".join(target)),
             ("Order", " -> ".join(primary)), ("Scope", "Static plan. Reuse has not been checked.")]
    for item in packages:
        items.extend([None, ("Package", "{name} {version}".format(**item)),
                      ("Adapter", f"{item['system']}   {item['profile']}   {item['generator'] or '-'}")])
        if "openssldir_rule" in item["options"]:
            items.append(("Rule", "OpenSSL uses /etc/pki/tls if present, otherwise /etc/ssl"))
        for key, values in item["dependencies"].items():
            items.append((key.capitalize(), " ".join(values) or "None"))
        for key in ("options", "stages", "artifacts"):
            items.append((key.capitalize(), json.dumps(item[key])))
        items.extend(("Export", path, "copy") for path in export_destinations(item["exports"]))
    return console.screen("Planning", items, sys.stdout)


class MissingRecipe(ValueError):
    def __init__(self, name, target):
        self.items = [("Error", "Recipe not found"), ("Target", "/".join(target)),
                      ("Path", f"packages/{name}.toml"), None, ("Next", "kervlo list", "copy")]
        super().__init__("Recipe not found")


def offline(root, args):
    if args.command == "plan":
        host = os.uname()
        target = ({"Darwin": "macos", "Linux": "linux"}.get(host.sysname),
                  "arm64" if host.machine == "aarch64" else host.machine)
        require(target in TARGETS, "unsupported OS or architecture")
        catalog = Catalog(root)
        extra = os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")
        require(extra in ("", "X86", "AArch64"), "KERVLO_LLVM_EXTRA_TARGET must be X86 or AArch64")
        for name in args.names:
            if name not in catalog.entries:
                raise MissingRecipe(name, target)
        result = resolve(catalog, target, args.names, extra_target=extra)
        catalog.recheck()
        return render(args.names, target, result.primary, args.json)
    parser = f"Python {sys.version.split()[0]} tomllib"
    try:
        catalog = Catalog(root)
        roots = catalog.names() if args.all else args.names
        errors, disabled = [], {}
        if args.all:
            for name in catalog.entries:
                if not matches(NAME, name):
                    errors.append("packages/: invalid catalog filename")
        require(roots, "\n".join(errors) or "no TOML recipes in packages/")
        for target in TARGETS:
            try:
                disabled.update(resolve(catalog, target, roots, validate=True).disabled)
            except ValueError as error:
                errors.append(str(error))
        require(not errors, "\n".join(errors))
        catalog.recheck()
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f"{parser} FAIL: {error}") from error
    items = [("Parser", f"Python {sys.version.split()[0]}   tomllib"),
             ("Pass", f"{len(roots)} roots   {len(TARGETS)} targets")]
    items.extend(("Disabled", f"{name}   {reason}") for name, reason in disabled.items())
    return console.screen("Recipes", items, sys.stdout)
