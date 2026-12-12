"""Read visible host resources and choose per-build execution limits."""

from dataclasses import dataclass
from fractions import Fraction
import os
import re
import subprocess
from pathlib import Path
from typing import Optional


GIB = 1 << 30
MAX_JOBS = 1024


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


def cgroup_values(controller, unified, root, groups):
    if controller == "cpu":
        key = "cpu.max" if unified else "cpu.cfs_quota_us"
    elif controller == "cpuset":
        key = "cpuset.cpus.effective" if unified else "cpuset.cpus"
    else:
        key = "memory.max" if unified else "memory.limit_in_bytes"
    for group in groups:
        try:
            if controller == "cpuset" and not unified and (group / "cpuset.effective_cpus").is_file():
                value = read(group / "cpuset.effective_cpus")
            else:
                value = read(group / key)
        except FileNotFoundError:
            # The real v2 root has no limit files. A controller may also
            # be disabled below a parent that still imposes a limit.
            if unified:
                controllers = read(group / "cgroup.controllers").split()
                if (group == groups[-1] and root == Path("/")) or controller not in controllers:
                    continue
            raise
        if controller == "cpu":
            quota, period = value.split() if unified else (value, read(group / "cpu.cfs_period_us"))
            period = int(period)
            if period <= 0:
                raise ValueError("invalid CPU quota period")
            if quota != ("max" if unified else "-1"):
                quota = int(quota)
                if quota <= 0:
                    raise ValueError("invalid CPU quota")
                yield Fraction(quota, period), None
        elif controller == "cpuset":
            yield cpu_count_list(value), None
        elif value != ("max" if unified else "-1"):
            limit = int(value)
            if not unified:
                page = os.sysconf("SC_PAGE_SIZE")
                if page <= 0:
                    raise ValueError("invalid host page size")
                if limit >= ((1 << 63) - 1) // page * page:
                    continue
            if limit < 0:
                raise ValueError("invalid memory limit")
            yield limit, None
            usage = int(read(group / ("memory.current" if unified else "memory.usage_in_bytes")))
            if usage < 0:
                raise ValueError("invalid memory usage")
            yield None, max(0, limit - usage)


@dataclass(frozen=True)
class Resources:
    logical: Optional[int]
    affinity: Optional[int]
    quota: Optional[Fraction]
    cpuset: Optional[int]
    physical: Optional[int]
    limit: Optional[int]
    available: Optional[int]
    errors: list[str]
    notes: list[str]

    @property
    def cpus(self):
        quota = None if self.quota is None else self.quota.numerator // self.quota.denominator
        value = minimum((self.logical, self.affinity, quota, self.cpuset))
        return None if value is None else max(1, value)

    @property
    def budget(self):
        if self.errors or self.limit is None or self.available is None or self.cpus is None:
            return None
        return min(self.limit * 3 // 4, self.available)


def detect_resources(os_name):
    errors, notes = [], []
    logical = os.cpu_count()
    affinity = quota = cpuset = physical = available = group_limit = group_free = None
    if os_name == "Linux":
        try:
            affinity = len(os.sched_getaffinity(0)) or None
        except (AttributeError, OSError) as error:
            errors.append(f"CPU affinity unavailable: {error}")
        try:
            memory = read(Path("/proc/meminfo"))
            fields = dict(re.findall(r"^(MemTotal|MemAvailable):\s+([0-9]+) kB$", memory, re.M))
            total = int(fields["MemTotal"]) * 1024
            if total <= 0:
                raise ValueError("invalid physical memory size")
            physical = total
            available = int(fields["MemAvailable"]) * 1024
        except (OSError, ValueError, KeyError) as error:
            errors.append(f"Linux physical or available memory unavailable: {error}")
        try:
            membership, mounts = cgroup_mounts()
        except (OSError, ValueError) as error:
            errors.append(f"cgroup membership or mounts unavailable: {error}")
        else:
            limits = {}
            for controller in ("cpu", "cpuset", "memory"):
                values = []
                try:
                    location = group_path(controller, membership, mounts)
                    if location is not None:
                        unified, root, groups = location
                        if root != Path("/"):
                            message = f"cgroup ancestors above mount root {root} are not visible"
                            if message not in notes:
                                notes.append(message)
                        values.extend(cgroup_values(controller, unified, root, groups))
                except (OSError, ValueError) as error:
                    errors.append(f"cgroup {controller} information incomplete: {error}")
                limits[controller] = (minimum(limit for limit, _ in values),
                                      minimum(free for _, free in values))
            quota = limits["cpu"][0]
            cpuset = limits["cpuset"][0]
            group_limit, group_free = limits["memory"]
            if not membership:
                notes.append("no process cgroup membership reported")
    else:
        try:
            total = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"],
                                                text=True, timeout=5).strip())
            if total <= 0:
                raise ValueError("invalid physical memory size")
            physical = total
            vm = subprocess.check_output(["/usr/bin/vm_stat"], text=True, timeout=5)
            page_size = re.search(r"page size of ([0-9]+) bytes", vm)
            free_pages = re.search(r"^Pages free:\s+([0-9]+)\.$", vm, re.M)
            if page_size is None or int(page_size[1]) <= 0 or free_pages is None:
                raise ValueError("unrecognized vm_stat output")
            available = int(page_size[1]) * int(free_pages[1])
            notes.append("macOS availability uses free pages without assuming reclaimable memory")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            errors.append(f"macOS physical or available memory unavailable: {error}")
    limit = minimum((physical, group_limit))
    available = None if available is None else minimum((available, group_free, limit))
    if all(value is None for value in (logical, affinity, quota, cpuset)):
        errors.append("no CPU count or limit was available")
    return Resources(logical, affinity, quota, cpuset, physical, limit, available, errors, notes)


@dataclass(frozen=True)
class Parallelism:
    jobs: int
    link_jobs: int
    jobs_source: str
    link_source: str
    warnings: list[str]


def llvm_memory(jobs, links):
    # An LLVM ExternalProject build uses one parent slot. Its nested
    # serial linker can overlap links controlled by the parent pool.
    return (4 * jobs + 12 * min(jobs, links + 1)) * GIB


def parallelism(resources, llvm, overrides):
    (jobs, jobs_source), (links, link_source) = overrides
    cpu_cap = min(resources.cpus or 1, MAX_JOBS)
    budget = resources.budget
    warnings = [*resources.errors, *resources.notes]
    if jobs is None:
        if budget is None:
            jobs, jobs_source = 1, "auto, incomplete resource data"
        else:
            if llvm:
                jobs = max((count for count in range(1, cpu_cap + 1)
                            if llvm_memory(count, links or 1) <= budget), default=1)
            else:
                jobs = max(1, min(cpu_cap, budget // (2 * GIB)))
            jobs_source = "auto, memory-limited" if jobs < cpu_cap else "auto, CPU or job cap"
    if llvm:
        if links is None:
            links = 2 if jobs >= 2 and budget is not None and llvm_memory(jobs, 2) <= budget else 1
        elif links > jobs:
            warnings.append("the LLVM link pool exceeds the stage job limit, which caps concurrent work")
        estimate = llvm_memory(jobs, links)
    else:
        if links is not None:
            warnings.append(f"link jobs from {link_source} do not apply to this package")
        links, link_source = 1, "not applicable"
        estimate = jobs * 2 * GIB
    if resources.cpus is not None and jobs > resources.cpus:
        warnings.append("the requested jobs exceed the detected CPU limit")
    if budget is None:
        warnings.append("a safe resource budget could not be determined")
    elif estimate > budget:
        warnings.append(f"estimated concurrent memory {gib(estimate)} exceeds the {gib(budget)} budget; "
                        "the build may run out of memory")
    return Parallelism(jobs, links, jobs_source, link_source, warnings)


def gib(value):
    return "unknown" if value is None else f"{value / GIB:.1f} GiB"


def print_parallelism(title, value, stream):
    print(f"  {title}", file=stream)
    print(f"    Compile jobs: {value.jobs} ({value.jobs_source})", file=stream)
    if value.link_source != "not applicable":
        print(f"    Link jobs: {value.link_jobs} ({value.link_source})", file=stream)
    for message in value.warnings:
        print(f"    Note: {message}", file=stream)
