"""Names that are safe to use as folders and files on Windows, macOS and Linux.

Client and apartment names become folders, and uploaded files keep the path
the field gave them, so every name that reaches the disk goes through here.
Names are checked and refused, not quietly rewritten: apart from spare spaces,
what the field typed is what the office sees.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# characters Windows does not allow in a file name, plus the two path separators
_FORBIDDEN = set('<>:"/\\|?*')
# device names Windows keeps for itself, with or without an extension
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
             *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}

MAX_NAME = 80
MAX_SEGMENT = 120
MAX_DEPTH = 6
MAX_PATH = 300


class BadName(ValueError):
    """The name cannot be used. The message is written for the person who typed it."""


def safe_name(value, what: str = "name", *, limit: int = MAX_NAME) -> str:
    """Return the name, tidied (outer spaces removed), or raise BadName."""
    if not isinstance(value, str):
        raise BadName(f"The {what} is missing.")
    name = unicodedata.normalize("NFC", value)
    name = re.sub(" +", " ", name).strip(" ")
    if not name:
        raise BadName(f"The {what} is empty. Type a name.")
    if len(name) > limit:
        raise BadName(f"The {what} is too long. Keep it under {limit} characters.")
    for ch in name:
        if ch in _FORBIDDEN:
            raise BadName(f"The {what} cannot contain {ch!r}. Use letters, numbers, spaces, - and _.")
        if unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}:
            raise BadName(f"The {what} contains a character that cannot be shown. Type it again.")
    if name.startswith("."):
        raise BadName(f"The {what} cannot start with a dot.")
    if name.endswith("."):
        raise BadName(f"The {what} cannot end with a dot.")
    if name.split(".")[0].strip().upper() in _RESERVED:
        raise BadName(f"The {what} {name!r} is a name Windows keeps for itself. Choose another.")
    return name


def safe_relpath(value, what: str = "file name") -> tuple[str, ...]:
    """Split a path like photos/IMG_1.jpg into safe parts, or raise BadName."""
    if not isinstance(value, str) or not value:
        raise BadName(f"The {what} is missing.")
    if len(value) > MAX_PATH:
        raise BadName(f"The {what} is too long.")
    if "\\" in value:
        raise BadName(f"The {what} cannot contain a backslash. Use / between folders.")
    parts = value.split("/")
    if len(parts) > MAX_DEPTH:
        raise BadName(f"The {what} is inside too many folders.")
    clean = []
    for part in parts:
        if part in ("", ".", ".."):
            raise BadName(f"The {what} is not a plain path inside the job folder.")
        name = safe_name(part, what, limit=MAX_SEGMENT)
        if name != part:
            raise BadName(f"The {what} has spaces at the start or end of a folder or file name.")
        if name.lower().endswith(".part"):
            raise BadName(f"The {what} cannot end with .part, which the server uses for unfinished uploads.")
        clean.append(name)
    return tuple(clean)


def inside(base: Path, parts: tuple[str, ...]) -> Path:
    """Join parts under base and confirm the result really is under base."""
    base = base.resolve()
    target = base.joinpath(*parts).resolve()
    if target == base or not target.is_relative_to(base):
        raise BadName("That path leaves the job folder.")
    return target
