"""Monorepo entry point (uses pkg_b service)."""

from pkg_b.service import serve


def main() -> str:
    return serve("hello")


if __name__ == "__main__":
    print(main())
