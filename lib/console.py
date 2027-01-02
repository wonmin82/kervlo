"""Terminal policy and rendering for a single invocation. No store access."""

import os
import re
import sys
import unicodedata


def terminal(stream):
    try:
        return stream.isatty() is True
    except (AttributeError, OSError, ValueError):
        return False


# Consume only normalized launcher bits, before any internal redirection.
OUT = terminal(sys.stdout)
ERR = terminal(sys.stderr)
USABLE = os.environ.pop("KERVLO_TERMINAL", "") == "1"
INTERACTIVE = OUT and ERR and USABLE
PLAIN = os.environ.pop("KERVLO_PLAIN", "") == "1"
COLOR = INTERACTIVE and not PLAIN


def progress_mode(request):
    if request in (None, "auto"):
        return "compact" if INTERACTIVE else "full"
    return request


def query_format(request):
    if request in (None, "auto"):
        return "table" if OUT and USABLE else "tsv"
    return request


def width(stream):
    if terminal(stream):
        try:
            size = os.get_terminal_size(stream.fileno()).columns
            if size > 0:
                return size
        except (AttributeError, OSError, ValueError):
            pass
    return None


def visible(value):
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(value))


def cells(value):
    return sum(0 if unicodedata.category(c) in ("Mn", "Me") else
               2 if unicodedata.east_asian_width(c) in ("F", "W") else 1 for c in value)


def elapsed(seconds):
    n = int(seconds)
    return f"{n // 3600:02}:{n // 60 % 60:02}:{n % 60:02}"


def paint(text, style):
    return f"\033[{style}m{text}\033[0m" if COLOR and style and text else text


def role(label):
    if label in ("Fetch", "Extract", "Patch", "Configure", "Build", "Link", "Audit", "Verify"):
        return "36"
    if label in ("Built", "Saved", "Installed", "Active", "Done", "Pass"):
        return "32"
    if label in ("Warn", "Blocked", "Impact", "Interrupted", "INCOMPLETE", "PENDING"):
        return "33"
    if label in ("Error", "Failed"):
        return "31"
    if label == "Next":
        return "34"
    return ""


def heading(title):
    return paint("==>", "34") + " " + paint(visible(title), "1;33" if title == "Warning" else "1")


def wrap(text, budget, *, usage=False):
    if cells(text) <= budget:
        return [text]
    words = re.findall(r"\[[^\]]+\]|\S+", text) if usage else text.split()
    lines = []
    for word in words:
        if lines and cells(lines[-1]) + 1 + cells(word) <= budget:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines or [""]


def rows(items, stream=None, *, summary=False, table=False):
    """None separates blocks. A third column marks an indivisible value or semantic status."""
    items = list(items)
    longest = max((cells(row[0]) + 1 for row in items if row), default=0)
    lines = []
    for row in items:
        if not row:
            if lines and lines[-1]:
                lines.append("")
            continue
        label, value, *options = row
        kind = options[0] if options else ""
        text = visible(value)
        w = width(stream) or 80
        indent = " " * (4 if w >= 60 else 2)
        field = max(longest, 12 if summary else 10 if w >= 60 else 8)
        offset = len(indent) + field
        budget = w - 1 - offset
        prefix = indent + paint(label, "1" if table else role(label)) + " " * (field - cells(label))
        if kind == "alone":
            lines.append(text)
            continue
        atomic = kind == "copy" or label in ("Logs", "Environment", "Path", "Run")
        # Reserve the larger left margin just before the 60-column threshold.
        copy_budget = min(budget, 59 - 4 - max(longest, 12 if summary else 10)) if w < 60 else budget
        if w < 40 or (atomic and cells(text) > copy_budget):
            if label:
                lines.append(indent + paint(label, "1" if table else role(label)))
            prefix, offset, budget = "", 0, w - 1
        parts = [text] if atomic else wrap(text, budget, usage=label == "Usage")
        for part in parts:
            if cells(part) > budget:
                if prefix.strip():
                    lines.append(prefix.rstrip())
                prefix = ""
            if kind in ("INCOMPLETE", "PENDING", "FAILED", "active", "current", "unknown", "update available"):
                style = "31" if kind == "FAILED" else "32" if kind in ("active", "current") else "33"
                part = part.replace(kind, paint(kind, style), 1)
            lines.append((prefix + part).rstrip())
            prefix = " " * offset
    return "\n".join(lines)


def screen(title, items, stream=None, *, tight=False):
    return heading(title) + ("\n" if tight else "\n\n") + rows(items, stream) + "\n"


class DeliveryError(OSError):
    """A required result was not delivered."""


def deliver(stream, text):
    try:
        if stream is None or stream.write(text) != len(text):
            raise DeliveryError("Output unavailable or incomplete")
        stream.flush()
    except (AttributeError, OSError, ValueError) as error:
        raise DeliveryError("Could not deliver required output") from error


def confirm(plan, question, *, strict=False):
    """The caller has already delivered the default plan to stdout."""
    if not terminal(sys.stdin):
        raise ValueError("Confirmation requires a terminal")
    identity = os.fstat(sys.stdin.fileno())
    for stream in (sys.stdout, sys.stderr):
        if not terminal(stream):
            continue
        try:
            other = os.fstat(stream.fileno())
            if not os.path.samestat(identity, other) or identity.st_rdev != other.st_rdev:
                continue
        except (OSError, ValueError):
            continue
        if stream is not sys.stdout:
            deliver(stream, plan(stream))
        deliver(stream, "\n" + paint(question + " [y/N]", "33") + " ")
        answer = sys.stdin.readline()
        if not answer:
            raise ValueError("Confirmation ended at EOF. No changes made.")
        reply = answer.rstrip("\n") if strict else answer.strip()
        return reply.lower() in ("y", "yes")
    raise ValueError("Cannot verify a confirmation terminal shared with stdin")


def show_table(title, headers, data, empty, *, upstream=False):
    """Pick one layout for a section, including its headers."""
    stream = sys.stdout
    w = width(stream) or 80
    indent = " " * (4 if w >= 60 else 2)
    deliver(stream, heading(title) + "\n\n")
    if not data:
        deliver(stream, indent + empty + "\n")
        return
    records = [headers] + [tuple(map(visible, record)) for record in data]
    sizes = [max(map(cells, col)) for col in zip(*records)]
    gap = [12, 13, 14] if upstream else [12, 15, 13]
    natural = [size + 2 for size in sizes[:-1]]
    compact = [size + (1 if i == 0 else 2) for i, size in enumerate(sizes[:-1])]
    wide = [max(a, b) for a, b in zip(natural, gap)]
    widths = None
    if w >= 60 or not upstream:
        for choice in ([wide, natural, compact] if w >= 60 else [compact]):
            if len(indent) + sum(choice) + sizes[-1] < w:
                widths = choice
                break

    def cell(value, header, status=False):
        style = "1" if header else ""
        if status and not header:
            if value in ("active", "current"):
                style = "32"
            elif value in ("unknown", "update available"):
                style = "33"
        return paint(value, style)

    def column(value, size, header):
        return cell(value, header) + " " * (size - cells(value))

    lines = []
    for i, record in enumerate(records):
        header = i == 0
        if widths and w >= 40:
            lines.append(indent + "".join(column(t, n, header) for t, n in zip(record, widths))
                         + cell(record[-1], header, True))
        elif len(headers) == 4 and w >= 40:
            name, version, build, status = record
            if upstream:
                lines.append(indent + column(name, sizes[0] + 2, header) + cell(status, header, True))
                if not header:
                    lines.append(indent + "  Pinned " + column(version, sizes[1] + 2, False) + "Upstream " + build)
            else:
                lines.append(indent + column(name, sizes[0] + 1, header) + cell(version, header))
                lines.append(indent + "  " + column(build, sizes[2] + 3, header) + cell(status, header, True))
    if not lines or any(cells(re.sub(r"\033\[[0-9;]+m", "", line)) >= w for line in lines):
        lines = [rows([(key, val, val if key == "Status" else "copy") for key, val in zip(headers, record)],
                      stream, table=True) for record in records[1:]]
    deliver(stream, "\n".join(lines) + "\n")
