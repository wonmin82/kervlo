"""Static fixture contracts for the post-installation runner in #13."""

from dataclasses import dataclass
from pathlib import Path
import re
from types import MappingProxyType

from engine import freeze
from store import NAME, ref, require, token


PROBES = ("consumer", "cli", "project", "terminal", "transfer", "debugger")
LEVELS = ("functional", "acceptance")


@dataclass(frozen=True)
class Fixture:
    probe: str
    targets: tuple
    minimum: str
    inputs: tuple
    outputs: tuple
    checks: tuple
    tools: tuple = ()
    scopes: tuple = ()
    allow_expect: bool = False


# Registration belongs to reviewed engine source, never the catalog. These two
# contracts are for the isolated compression example in section 5.6 only.
EXAMPLE = MappingProxyType({
    "compress": Fixture("cli", ("compression-tool",), "functional", ("text",), ("archive",),
                        ("exit-zero", "archive-format")),
    "round-trip": Fixture("cli", ("compression-tool",), "acceptance", ("binary",), ("restored",),
                          ("exit-zero", "byte-equality", "exact-provider")),
})
FIXTURES = MappingProxyType({})


@dataclass(frozen=True)
class Authorization:
    scope: str
    target: str
    expires: int
    granted: bool


def valid_grant(grant, scope):
    # Only public resource identifiers belong here. Credentials stay with the runner.
    return (type(grant) is Authorization and grant.scope == scope
            and type(grant.granted) is bool and type(grant.expires) is int and grant.expires >= 0
            and isinstance(grant.target, str)
            and (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}", grant.target)
                 or (not grant.granted and not grant.target)))


@dataclass(frozen=True)
class TestPlan:
    targets: tuple
    level: str
    cases: tuple
    tools: tuple
    exclusions: tuple

    def selection(self):
        return {"targets": self.targets, "level": self.level, "tools": self.tools, "exclusions": self.exclusions,
                "cases": [(package, key, case["probe"], case["fixture"],
                           [(g.scope, g.target, g.granted, g.expires) for g in initial])
                          for package, key, case, _, initial in self.cases]}


def test_plan(targets, level, declarations, grants, *, example=False):
    registry = EXAMPLE if example else FIXTURES
    require(level in LEVELS and targets and len(set(targets)) == len(targets), "invalid test selection")
    groups = {name: [] for name in LEVELS}
    exclusions = []
    for package in targets:
        token(NAME, package, "test package")
        seen, levels = set(), set()
        for case in declarations[package]:
            require({"id", "probe", "fixture", "level"} <= case.keys() <=
                    {"id", "probe", "fixture", "level", "tools", "expect"}, "invalid test declaration")
            key = token(NAME, case["id"], "case ID")
            require(key not in seen, f"duplicate case {package}/{key}")
            seen.add(key)
            fixture = registry.get(token(NAME, case["fixture"], "fixture"))
            require(fixture and fixture.probe in PROBES and fixture.probe == case["probe"]
                    and package in fixture.targets and fixture.inputs and fixture.outputs and fixture.checks
                    and case["level"] in LEVELS and LEVELS.index(case["level"]) >= LEVELS.index(fixture.minimum)
                    and tuple(case.get("tools", ())) == fixture.tools, f"unsupported contract {package}/{key}")
            if "expect" in case:
                expect = case["expect"]
                require(fixture.allow_expect and isinstance(expect, dict) and expect
                        and set(expect) <= {"exit_code", "stdout"}
                        and type(expect.get("exit_code", 0)) is int and 0 <= expect.get("exit_code", 0) <= 255
                        and isinstance(expect.get("stdout", ""), str) and len(expect.get("stdout", "")) <= 256,
                        "unsupported additional expectation")
            levels.add(case["level"])
            if level == "functional" and level != case["level"]:
                exclusions.append((package, key, "acceptance only"))
                continue
            permissions = tuple(grants.get((package, key, scope), Authorization(scope, "", 0, False))
                                for scope in fixture.scopes)
            require(len(set(fixture.scopes)) == len(fixture.scopes)
                    and all(valid_grant(permissions[i], scope) for i, scope in enumerate(fixture.scopes)),
                    f"invalid initial authorization for {package}/{key}")
            groups[case["level"]].append((package, key, freeze(case), fixture, permissions))
        require(levels == set(LEVELS), f"{package}: both test levels required")
    # Preserve dependency and declaration order within each level, including first use of helpers.
    cases = tuple(case for name in LEVELS for case in groups[name])
    tools = tuple(dict.fromkeys(tool for _, _, _, fixture, _ in cases for tool in fixture.tools))
    return TestPlan(tuple(targets), level, cases, tools, tuple(exclusions))


def intersect_permissions(case, current, now, remaining, *, blocked):
    """Share one blocked set across preparation and use for the entire run."""
    package, key, _, fixture, initial = case
    case_id = (package, key)
    require(case_id not in blocked, f"authorization already blocked for {package}/{key}")
    blocked.add(case_id)
    require(len(initial) == len(fixture.scopes), "incomplete initial authorization")
    effective = []
    for index, scope in enumerate(fixture.scopes):
        grant = initial[index]
        latest = current.get((package, key, scope))
        require(valid_grant(grant, scope) and valid_grant(latest, scope)
                and grant.granted and latest.granted and grant.target == latest.target,
                f"missing or changed authorization: {scope}")
        expires = min(grant.expires, latest.expires)
        remaining = min(remaining, expires - now)
        effective.append(Authorization(scope, grant.target, expires, True))
    require(remaining > 0, "expired authorization or test budget")
    blocked.remove(case_id)
    return tuple(effective), remaining


@dataclass(frozen=True)
class TestContext:
    build: tuple
    case_id: str
    tools: object
    fixture: Fixture
    home: Path
    temporary: Path
    permissions: tuple
    remaining: int

    @classmethod
    def bind(cls, case, build, tools, directory, current, now, remaining, *, blocked):
        package, key, _, fixture, _ = case
        require(ref(list(build))[0] == package, "wrong installation")
        require(set(tools) == set(fixture.tools) and all(Path(path).is_absolute() for path in tools.values()),
                "unexpected test tools")
        require(directory.is_absolute() and ".." not in directory.parts, "unsafe test workspace")
        permissions, remaining = intersect_permissions(case, current, now, remaining, blocked=blocked)
        return cls(tuple(build), key, freeze(tools), fixture, directory / "home", directory / "tmp",
                   permissions, remaining)
