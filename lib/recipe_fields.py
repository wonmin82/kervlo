"""Closed field definitions shared with the static editor schema generator.

A trailing ! makes a key required. [] denotes an array. Table names and
scalar names refer only to the literal definitions here.
"""

TABLES = {
    "recipe": {"schema!": "version1", "package!": "package", "source!": "source",
               "update!": "update", "dependencies": "dependencies", "requirements": "requirements",
               "build!": "build", "exports": "exports", "tests": "case[]", "platform": "platform"},
    "package": {"version!": "version", "disabled": "string", "native": "boolean"},
    "source": {"url!": "url", "sha256": "hash", "kind": "kind", "provenance!": "url",
               "extra": "extra[]", "patches": "patch[]"},
    "extra": {"url!": "url", "sha256!": "hash"},
    "update": {"url!": "url", "pattern!": "string"},
    "dependencies": {"build": "name[]", "host": "name[]", "runtime": "name[]", "external": "external[]"},
    "requirements": {"python_min": "python", "perl_min": "perl", "optional_interpreters": "script[]"},
    "script": {"script!": "private", "interpreter!": "interpreter"},
    "exports": {"bin": "command[]", "helpers": "command[]", "man": "manual[]", "wrappers": "command[]"},
    "case": {"id!": "name", "level!": "level", "probe!": "probe", "fixture!": "fixture",
             "tools": "tool[]", "expect": "expect"},
    "expect": {"exit_code": "zero", "stdout": "stdout"},
    "configure": {"enable": "feature[]", "disable": "feature[]", "with": "with", "without": "library[]"},
    "with": {"crypto": "openssl", "libssl-prefix": "sslref", "libz-prefix": "zref", "libz": "true",
             "normal": "true", "ssl": "openssl", "included-regex": "true", "screen": "ncursesw",
             "search-engine": "glib"},
    "sslref": {"dependency!": "openssl"},
    "zref": {"dependency!": "zlib"},
    "defines": {"EXPAT_BUILD_TOOLS": "boolean", "EXPAT_BUILD_TESTS": "boolean",
                "EXPAT_BUILD_EXAMPLES": "boolean", "EXPAT_BUILD_DOCS": "boolean", "EXPAT_SHARED_LIBS": "boolean",
                "BUILD_SHARED_LIBS": "boolean", "UTF8PROC_ENABLE_TESTING": "boolean",
                "ZSTD_BUILD_SHARED": "boolean", "ZSTD_BUILD_STATIC": "boolean", "ZSTD_BUILD_PROGRAMS": "boolean",
                "ZSTD_BUILD_TESTS": "boolean", "CMAKE_POSITION_INDEPENDENT_CODE": "true",
                "HAVE_RULES": "true", "BUILD_CLI": "true", "BUILD_GUI": "false", "BUILD_TESTS": "false",
                "BUILD_MANPAGE": "false", "USE_BUNDLED_TINYXML2": "true"},
    "meson": {"tests": "false", "nls": "disabled", "documentation": "false", "man-pages": "disabled",
              "introspection": "disabled", "selinux": "disabled", "libmount": "disabled", "libelf": "disabled",
              "dtrace": "disabled", "systemtap": "disabled", "sysprof": "disabled"},
    "llvm": {"projects": "project[]", "runtimes": "runtime[]", "assertions": "false",
             "tests": "false", "examples": "false", "benchmarks": "false", "lto": "false"},
    "env": {"CFLAGS": "pic[]"},
}

# system, generator (empty means forbidden), profiles, permitted build fields.
# Profile selection is common-only. LLVM has a distinct, closed set of options.
ADAPTER_FIELDS = {
    "autotools": ("", ["default", "ncurses", "zlib", "libcurl", "mc", "vim"],
                  {"configure": "configure", "make_dir": "make_dir", "env": "env"}),
    "make": ("", ["default", "openssl", "lua", "git"], {}),
    "cmake": ("generator", ["default", "cppcheck"], {"defines": "defines", "source_dir": "source_dir"}),
    "llvm": ("ninja", ["llvm-bootstrap"], {"options": "llvm", "source_dir": "llvm_dir"}),
    "meson": ("ninja", ["default"], {"options": "meson", "buildtype": "release", "default_library": "shared"}),
    "bootstrap": ("", ["cmake-bootstrap", "ninja-bootstrap"], {}),
    "files": ("", ["python-launcher", "python-app"], {}),
}

PATTERNS = {
    "version": r"[0-9][a-zA-Z0-9._-]{0,47}", "hash": "[0-9a-f]{64}",
    "name": "[a-z][a-z0-9-]{0,47}", "command": "[A-Za-z0-9][A-Za-z0-9_.+-]*",
    "manual": r"share/man/man([1-9][a-z]?)/[A-Za-z0-9][A-Za-z0-9_.+-]*\.\1(?:\.gz)?",
    "patch": r"[A-Za-z0-9][A-Za-z0-9_.-]*\.patch", "url": r"https://[^\s\x00-\x1f\x7f]+",
    "python": r"3\.[0-9]+", "perl": r"5\.[0-9]+\.[0-9]+",
}

ENUMS = {
    "kind": ["archive", "file"], "external": ["python", "python-embed", "perl"],
    "level": ["functional", "acceptance"], "probe": ["consumer", "cli", "project", "terminal", "transfer", "debugger"],
    "tool": ["ninja"], "stdout": ["roundtrip-ok\n", "30\n"],
    "feature": ["openssl", "libevent-regress", "samples", "docs", "shared", "static", "jit",
                "pcre2grep-libz", "pcre2grep-libbz2", "pcre2test-libreadline", "pcre2test-libedit",
                "utf8proc", "utempter", "systemd", "cgroups", "jemalloc", "sixel", "examples-build",
                "iri", "nls", "widec", "pc-files", "db-install", "java", "csharp", "acl",
                "ldap", "ldaps", "manual", "vfs-sftp", "vfs-undelfs"],
    "library": ["libpsl", "metalink", "libuuid", "shared", "debug", "ada", "cxx-binding", "tests", "manpages",
                "emacs", "libidn2", "brotli", "libssh", "libssh2", "nghttp2", "nghttp3", "ngtcp2", "gssapi",
                "x", "gpm-mouse", "normal", "libz", "crypto", "ssl", "screen", "search-engine", "included-regex"],
    "openssl": ["openssl"], "zlib": ["zlib"], "ncursesw": ["ncursesw"], "glib": ["glib"],
    "generator": ["make", "ninja"], "ninja": ["ninja"], "release": ["release"], "shared": ["shared"],
    "disabled": ["disabled"], "project": ["clang", "clang-tools-extra", "lld", "polly", "lldb"],
    "runtime": ["compiler-rt", "libunwind", "libcxxabi", "libcxx", "openmp"],
    "llvm_dir": ["llvm"], "source_dir": ["build/cmake"], "make_dir": ["gettext-runtime"],
    "pic": ["-fPIC"], "private": ["share/vim/vim92/tools/vim132"], "interpreter": ["/bin/csh"],
}
