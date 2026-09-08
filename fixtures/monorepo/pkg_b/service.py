"""Serving layer (imports package A core)."""

from pkg_a.core import process


def serve(text: str) -> str:
    return process(text) + "!"
