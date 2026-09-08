"""Core text processing (package A)."""


def process(text: str) -> str:
    return text.strip().upper()


def slug(text: str) -> str:
    return "-".join(text.strip().lower().split())
