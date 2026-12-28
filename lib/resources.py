"""Read visible CPU limits and choose per-build execution settings."""

from dataclasses import dataclass
from fractions import Fraction
import os
import re
from pathlib import Path
from typing import Optional


MAX_JOBS = 1024
DEFAULT_LINK_JOBS = 1


def minimum(values):
    return min((value for value in values if value is not None), default=None)


def read(path):
    return path.read_text(encoding="ascii").strip()


def mount_path(value):
    return Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value))


def cgroup_mounts():
    membership = {}
    for line in read(Path("/proc/self/cgroup")).splitlines():
        _, controllers, path = line.split(":", 2)
        for controller in controllers.split(","):
            membership[controller] = Path(path)
    mounts = []
    for line in read(Path("/proc/self/mountinfo")).splitlines():
        left, right = line.split(" - ", 1)
        fs, _, options = right.split()[:3]
        if fs in ("cgroup", "cgroup2"):
            root, mount = map(mount_path, left.split()[3:5])
            mounts.append((fs, root, mount, options.split(",")))
    return membership, mounts


def group_path(controller, membership, mounts):
    unified = controller not in membership
    group = membership.get("" if unified else controller)
    if group is None:
        return None
    if not group.is_absolute() or ".." in group.parts:
        raise ValueError("process membership lies outside the visible hierarchy")
    candidates = []
    for fs, root, mount, options in mounts:
        if (fs == "cgroup2" if unified else fs == "cgroup" and controller in options):
            if group == root or root in group.parents:
                leaf = mount / group.relative_to(root)
                if leaf.is_dir():
                    candidates.append((root, mount, leaf))
    if not candidates:
        raise ValueError("no accessible mount matches process membership")
    root, mount, leaf = min(candidates, key=lambda item: len(item[0].parts))
    groups = [leaf, *leaf.parents]
    return unified, root, groups[:groups.index(mount) + 1]


def cpu_count_list(text):
    if not text:
        return None
    ranges = []
    for part in text.split(","):
        match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part)
        if not match:
            raise ValueError("invalid CPU set")
        start, end = int(match[1]), int(match[2] or match[1])
        if start > end:
            raise ValueError("reversed CPU set range")
        ranges.append((start, end))
    count, last = 0, -1
    for start, end in sorted(ranges):
        count += max(0, end - max(start - 1, last))
        last = max(last, end)
    return count


def cgroup_value(controller, unified, group, at_root):
    if controller == "cpu":
        key = "cpu.max" if unified else "cpu.cfs_quota_us"
    elif unified:
        key = "cpuset.cpus.effective"
    else:
        key = "cpuset.effective_cpus" if (group / "cpuset.effective_cpus").is_file() else "cpuset.cpus"
    try:
        value = read(group / key)
    except FileNotFoundError:
        # A v2 controller may be disabled below an ancestor that still imposes a limit.
        if unified:
            controllers = read(group / "cgroup.controllers").split()
            if at_root or controller not in controllers:
                return None
        raise
    if controller == "cpuset":
        return cpu_count_list(value)
    quota, period = value.split() if unified else (value, None)
    if not unified and quota == "-1":
        return None
    period = int(period if unified else read(group / "cpu.cfs_period_us"))
    if period <= 0:
        raise ValueError("invalid CPU quota period")
    if unified and quota == "max":
        return None
    quota = int(quota)
    if quota <= 0:
        raise ValueError("invalid CPU quota")
    return Fraction(quota, period)


def cgroup_limit(controller, membership, mounts, diagnostics):
    try:
        location = group_path(controller, membership, mounts)
    except (OSError, ValueError) as error:
        diagnostics.append(f"cgroup {controller} information unavailable: {error}")
        return None, True
    if location is None:
        return None, False

    unified, root, groups = location
    incomplete = root != Path("/")
    if incomplete:
        message = f"cgroup CPU limits above mount root {root} are not visible"
        if message not in diagnostics:
            diagnostics.append(message)
    limit = None
    for group in groups:
        try:
            value = cgroup_value(controller, unified, group, group == groups[-1] and root == Path("/"))
        except (OSError, ValueError) as error:
            diagnostics.append(f"cgroup {controller} information incomplete at {group}: {error}")
            incomplete = True
        else:
            limit = minimum((limit, value))
    return limit, incomplete


@dataclass(frozen=True)
class Resources:
    logical: Optional[int]
    affinity: Optional[int]
    quota: Optional[Fraction]
    cpuset: Optional[int]
    incomplete_controllers: set[str]
    diagnostics: list[str]

    @property
    def cpus(self):
        quota = None if self.quota is None else self.quota.numerator // self.quota.denominator
        value = minimum((self.logical, self.affinity, quota, self.cpuset))
        return None if value is None else max(1, value)

    @property
    def auto_jobs(self):
        return min(self.cpus or 1, MAX_JOBS)


def detect_resources(os_name):
    diagnostics = []
    incomplete_controllers = set()
    try:
        logical = os.cpu_count() or None
    except OSError:
        logical = None
    if logical is None:
        diagnostics.append("Logical CPU count unavailable")
    affinity = quota = cpuset = None
    if os_name == "Linux":
        try:
            affinity = len(os.sched_getaffinity(0)) or None
            if affinity is None:
                diagnostics.append("CPU affinity reported no CPUs")
        except (AttributeError, OSError) as error:
            diagnostics.append(f"CPU affinity unavailable: {error}")
        try:
            membership, mounts = cgroup_mounts()
        except (OSError, ValueError) as error:
            diagnostics.append(f"cgroup CPU membership or mounts unavailable: {error}")
            incomplete_controllers.update(("cpu", "cpuset"))
        else:
            limits = {}
            for controller in ("cpu", "cpuset"):
                limits[controller], incomplete = cgroup_limit(controller, membership, mounts, diagnostics)
                if incomplete:
                    incomplete_controllers.add(controller)
            quota, cpuset = limits["cpu"], limits["cpuset"]
    if all(value is None for value in (logical, affinity, quota, cpuset)):
        diagnostics.append("No CPU count or limit was available. Automatic jobs fall back to 1.")
    return Resources(logical, affinity, quota, cpuset, incomplete_controllers, diagnostics)


@dataclass(frozen=True)
class ResourcePolicy:
    compile: bool
    links: bool = False
    nested: bool = False


@dataclass(frozen=True)
class Parallelism:
    jobs: int
    link_jobs: int
    jobs_source: str
    link_source: str
    warnings: tuple
    nested_jobs: Optional[int] = None


def parallelism(resources, policy, overrides):
    (jobs, jobs_source), (links, link_source) = overrides
    warnings = []
    if not policy.compile:
        for value, source, key in ((jobs, jobs_source, "jobs"), (links, link_source, "link jobs")):
            if value is not None:
                warnings.append(f"{key} from {source} do not apply to this package")
        return Parallelism(1, 1, "not applicable", "not applicable", tuple(warnings))
    if jobs is None:
        jobs = resources.auto_jobs
        jobs_source = "auto, CPU limit" if resources.cpus is not None else "auto, CPU information unavailable"
    if policy.links:
        if links is None:
            links, link_source = DEFAULT_LINK_JOBS, "default"
        elif links > jobs:
            warnings.append("the link pool exceeds the stage job limit, which caps concurrent work")
    else:
        if links is not None:
            warnings.append(f"link jobs from {link_source} do not apply to this package")
        links, link_source = DEFAULT_LINK_JOBS, "not applicable"
    if resources.cpus is not None and jobs > resources.cpus:
        warnings.append("the requested jobs exceed the detected CPU limit")
    return Parallelism(jobs, links, jobs_source, link_source, tuple(warnings), 1 if policy.nested else None)


def stage_settings(stage, settings):
    return {"stage": stage, "jobs": settings.jobs, "link_jobs": settings.link_jobs,
            "nested_jobs": settings.nested_jobs, "jobs_source": settings.jobs_source,
            "link_source": settings.link_source,
            "nested_source": "default" if settings.nested_jobs is not None else "not applicable"}


def print_parallelism(title, value, stream):
    print(f"  {title}", file=stream)
    links = value.link_source != "not applicable"
    print(f"    {'Stage' if links else 'Compile'} jobs: {value.jobs} ({value.jobs_source})", file=stream)
    if links:
        print(f"    Link jobs: {value.link_jobs} ({value.link_source})", file=stream)
    if value.nested_jobs:
        print(f"    Nested jobs: {value.nested_jobs} (default)", file=stream)
    for message in value.warnings:
        print(f"    Note: {message}", file=stream)
