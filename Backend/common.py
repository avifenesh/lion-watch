"""Data hygiene and bounded command helpers, shared by local and remote collectors."""

import hashlib
import json
import math
import re
import subprocess
import time


class Deferred(ValueError):
    """The destination changed or is busy. Nothing has been submitted."""


ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
UNSAFE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
PRIVATE = re.compile(
    r"(?i)(?:-----BEGIN [^-\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\n]*PRIVATE KEY-----|\Z)"
    r"|(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|(?:\b(?:[\w.-]*(?:token|secret|password|passwd|api[_-]?key|cookie|access[_-]?key|credential)[\w.-]*)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]{4,}"
    r"|(?:sk-[A-Za-z0-9_-]{14,}|gh[pousr]_[a-zA-Z0-9_]{18,}|github_pat_[\w]{12,}|AKIA[A-Z0-9]{16}"
    r"|xox[baprs]-[\w-]{10,}|hf_[\w]{14,}|eyJ[\w-]{10,}\.[\w-]{8,}\.[\w-]{6,})"
    r"|(?:https?://)[^\s/:]+:[^/\s]+@|(?:https?://)[^\s?]+\?[^\s]*[=&][^\s]+)"
)


def scrub(text, limit=600, end=False):
    text = UNSAFE.sub("", ANSI.sub("", str(text or "")))
    text = PRIVATE.sub("[redacted]", text).strip()
    if len(text) <= limit:
        return text
    return "…" + text[-limit + 1 :] if end else text[: limit - 1].rstrip() + "…"


def line(text, limit=220):
    return scrub(" ".join(str(text or "").split()), limit)


def digest(*vals):
    return hashlib.sha256(json.dumps(vals, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def number(data, factor=1):
    try:
        n = float(data) * factor
        return round(n, 2) if math.isfinite(n) and n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def read_text(path, limit=16384):
    try:
        with open(path, "r", errors="replace") as stream:
            return stream.read(limit)
    except OSError:
        return ""


def output(cmd, timeout=2.8, stdin=None):
    try:
        p = subprocess.run(
            cmd,
            input=stdin,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return (p.stdout if not p.returncode else "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def now():
    return int(time.time())
