"""Static fixture contracts for the post-installation runner in #13."""

from dataclasses import dataclass
from pathlib import Path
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


@dataclass(frozen=True)
class TestPlan:
    targets: tuple
    level: str
    cases: tuple
    tools: tuple
    exclusions: tuple

    def selection(self):
        return {"targets": self.targets, "level": self.level, "tools": self.tools, "exclusions": self.exclusions,
                "cases": [(package, key, case["probe"], case["fixture"]) for package, key, case, _, _ in self.cases]}


def test_plan(targets, level, declarations, grants, *, example=False):
    registry = EXAMPLE if example else FIXTURES
    require(level in LEVELS and targets and len(set(targets)) == len(targets), "invalid test selection")
    cases, tools, exclusions = [], {}, []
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
            tools.update(dict.fromkeys(fixture.tools))
            permissions = tuple(grants.get((package, key, scope), Authorization(scope, "", 0, False))
                                for scope in fixture.scopes)
            cases.append((package, key, freeze(case), fixture, permissions))
        require(levels == set(LEVELS), f"{package}: both test levels required")
    return TestPlan(tuple(targets), level, tuple(cases), tuple(tools), tuple(exclusions))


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
    def bind(cls, case, build, tools, directory, current, now, remaining):
        package, key, _, fixture, initial = case
        require(ref(list(build))[0] == package and remaining > 0, "wrong installation or expired test")
        require(set(tools) == set(fixture.tools) and all(Path(path).is_absolute() for path in tools.values()),
                "unexpected test tools")
        require(directory.is_absolute() and ".." not in directory.parts, "unsafe test workspace")
        for scope, grant in zip(fixture.scopes, initial):
            require(grant.granted is True and grant.scope == scope and grant.target and grant.expires > now
                    and grant == current.get((package, key, scope)), f"missing or changed authorization: {scope}")
            remaining = min(remaining, grant.expires - now)
        return cls(tuple(build), key, freeze(tools), fixture, directory / "home", directory / "tmp",
                   initial, remaining)
