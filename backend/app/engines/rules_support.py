"""Helpers shared by the rule families: language-sensitive labels."""
from __future__ import annotations


def _line(chinese: bool, zh: str, en: str) -> str:
    """Pick the label in the world's language."""
    return zh if chinese else en


def _end(chinese: bool) -> str:
    """Sentence terminator for the world's language."""
    return "。" if chinese else "."
