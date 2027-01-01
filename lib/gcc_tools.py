"""Validate the selected Linux GCC development environment for LLVM."""

import os
import re
import subprocess
from pathlib import Path

from audit import check_elf_arch
from host_tools import PROBE_ENV, check_host_directory, host_file, probe, probe_stderr, resolve_host_path
from source import digest
from store import require


FRONTENDS = ("cc1", "cc1plus")


def check_gcc_inputs(installation):
    for name, item in installation["inputs"].items():
        current = development_input(item["path"], name, executable=name in FRONTENDS)
        require(current == item, f"GCC development input changed after planning: {name}")


def development_path(value, name):
    require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", value), f"missing or invalid {name}: {value!r}")
    path = Path(os.path.normpath(value))
    resolved = resolve_host_path(Path(value), allow_parent=True)
    require(resolved == resolve_host_path(path), f"ambiguous {name} path: {value}")
    return path, host_file(resolved)


def development_input(value, name, *, readelf=None, arch=None, executable=False):
    path, resolved = development_path(value, name)
    if executable:
        host_file(resolved, executable=True)
    if readelf:
        require(path.name == name, f"unexpected GCC input for {name}: {path}")
        # A linker script can select arbitrary additional inputs outside the pinned set.
        with resolved.open("rb") as stream:
            require(stream.read(4) == b"\x7fELF", f"expected native ELF for {name}: {path}")
        info = probe(readelf, "-W", "-h", str(resolved))
        check_elf_arch(path, arch, info)
        expected = "REL" if name.endswith(".o") else "DYN" if name.endswith(".so") else "(?:EXEC|DYN)"
        require(re.search(r"^\s*Type:\s+" + expected + r"\b", info, re.M),
                f"unexpected GCC input type for {name}: {path}")
    return {"path": str(path), "resolved": str(resolved), "sha256": digest(resolved)}


def cxx_headers(cxx, install):
    # GCC -M preprocesses stdin and writes Make dependencies instead of compiling an object.
    dependencies = subprocess.check_output(
        [cxx, "-M", "-MT", "kervlo", "-x", "c++", "-"], cwd="/", env=PROBE_ENV,
        input="#include <vector>\n", text=True, timeout=20, stderr=probe_stderr(),
    )
    paths = [Path(path) for path in dependencies.replace("\\\n", " ").split()[1:]]
    headers = {}
    for name, suffix in (("vector", ("vector",)), ("c++config.h", ("bits", "c++config.h"))):
        matches = [path for path in paths if path.parts[-len(suffix):] == suffix]
        require(len(matches) == 1, f"unable to identify selected libstdc++ header {name}")
        headers[name] = development_input(str(matches[0]), name)
    version = install.name
    prefix = install.parents[2].parent
    triple = install.parent.name
    release = version.split(".")
    gentoo = [install / "include" / f"g++-v{part}"
              for part in dict.fromkeys((version, ".".join(release[:2]), release[0]))]
    candidates = [prefix / triple / "include/c++" / version, install / "include/c++",
                  prefix / "include/c++" / version, *gentoo]
    vector_root = Path(headers["vector"]["resolved"]).parent
    require(any(path.resolve() == vector_root for path in candidates),
            f"libstdc++ headers are outside the selected GCC installation's Clang layouts: {vector_root}")
    multiarch = probe(cxx, "-print-multiarch")
    require(not multiarch or re.fullmatch(r"[A-Za-z0-9_.+-]+", multiarch),
            f"invalid GCC multiarch directory name: {multiarch!r}")
    config_roots = [vector_root, vector_root / triple]
    if multiarch:
        config_roots.append(prefix / "include" / multiarch / "c++" / version)
    config_root = Path(headers["c++config.h"]["resolved"]).parent.parent
    require(any(path.resolve() == config_root for path in config_roots),
            f"libstdc++ c++config.h has an incompatible Clang include layout: {config_root}")
    return headers


def gcc_development(native, readelf):
    """Return stable GCC selection inputs for a native Linux LLVM build."""
    cc, cxx = (native["tools"][key] for key in ("cc", "cxx"))
    target = native["compiler_target"]
    arch = native["arch"]
    machine = "aarch64" if arch == "arm64" else "x86_64"
    release = install = None
    try:
        for path in (cc, cxx, native["tools"]["ld"]):
            host_file(Path(path), executable=True)
        release = probe(cxx, "-dumpfullversion")
        require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", release), f"unrecognized GCC version: {release!r}")
        require(probe(cc, "-dumpfullversion") == release
                and probe(cxx, "-dumpmachine") == probe(cc, "-dumpmachine") == target,
                "selected GCC and G++ releases or targets disagree")
        require(re.fullmatch(rf"{machine}(?:-[a-zA-Z0-9_.+]+)?-linux(?:-gnu)?", target),
                f"expected a native glibc GCC target: {target}")

        libgcc = development_input(probe(cxx, "-print-libgcc-file-name"), "libgcc.a")
        install = Path(libgcc["path"]).parent
        with Path(libgcc["resolved"]).open("rb") as archive:
            require(archive.read(8) == b"!<arch>\n", f"expected a GCC development archive: {libgcc['path']}")
        c_libgcc, resolved = development_path(probe(cc, "-print-libgcc-file-name"), "GCC libgcc.a")
        install_real = resolve_host_path(install)
        require(resolved == Path(libgcc["resolved"]) and resolve_host_path(c_libgcc.parent) == install_real,
                f"GCC and G++ select different installations: {c_libgcc.parent} and {install}")
        require(Path(libgcc["path"]).name == "libgcc.a" and install.parent.name == target
                and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", install.name)
                and (release == install.name or release.startswith(install.name + ".")),
                f"expected a native GCC target/version installation layout: {install}")
        check_host_directory(install_real, install_real.lstat(), selected=install)

        inputs = {"libgcc.a": libgcc}
        frontend_dirs = {install_real}
        # GCC also uses a parallel libexec/gcc/<target>/<version> hierarchy.
        libexec = install.parents[2].parent / "libexec/gcc" / target / install.name
        if libexec.is_dir():
            frontend_dirs.add(resolve_host_path(libexec))
        for driver, name in zip((cc, cxx), FRONTENDS):
            inputs[name] = development_input(probe(driver, f"-print-prog-name={name}"), name,
                                             readelf=readelf, arch=arch, executable=True)
            frontend = Path(inputs[name]["resolved"])
            require(frontend.name == name and frontend.parent in frontend_dirs,
                    f"unexpected GCC frontend for {name}: {frontend}")
        for name in ("libstdc++.so", "crtbegin.o", "crtbeginS.o", "crtend.o", "crtendS.o"):
            inputs[name] = development_input(probe(cxx, f"-print-file-name={name}"), name,
                                             readelf=readelf, arch=arch)
            path = Path(inputs[name]["path"])
            require(path.name == name and resolve_host_path(path.parent) == install_real,
                    f"{name} is not supplied by the selected GCC installation: {inputs[name]['path']}")
        for name in ("crt1.o", "Scrt1.o", "crti.o", "crtn.o"):
            inputs[name] = development_input(probe(cxx, f"-print-file-name={name}"), name,
                                             readelf=readelf, arch=arch)
        inputs.update(cxx_headers(cxx, install))
        return {"directory": str(install), "release": release,
                "driver_target": f"{machine}-unknown-linux-gnu", "inputs": inputs}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise ValueError(
            f"LLVM host GCC prerequisite: {cc} and {cxx} ({target}, GCC {release or 'unknown'}, "
            f"installation {install or 'unknown'}): {error}. "
            "Provide a complete matching native GCC/G++ development installation."
        ) from error
