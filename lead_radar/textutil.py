"""Shared text helpers for untrusted map and listing data."""

from __future__ import annotations

# Map Turkish letters before casefold so "İ"/"I"/"ı" and ASCII spellings compare equal.
_FOLD = str.maketrans({
    "İ": "i", "I": "i", "ı": "i",
    "Ş": "s", "ş": "s",
    "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u",
    "Ö": "o", "ö": "o",
    "Ç": "c", "ç": "c",
    "Â": "a", "â": "a", "Î": "i", "î": "i", "Û": "u", "û": "u",
})


def fold(value: str) -> str:
    """Lowercase, strip Turkish diacritics, and collapse whitespace."""
    return " ".join((value or "").translate(_FOLD).casefold().split())


def clean(value: str) -> str:
    """Collapse whitespace and drop control characters from untrusted text."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in (value or "")).split())
