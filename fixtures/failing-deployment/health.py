"""Deployment health gate (fails: service not ready)."""

import sys


def check() -> bool:
    return False


if __name__ == "__main__":
    sys.exit(0 if check() else 1)
