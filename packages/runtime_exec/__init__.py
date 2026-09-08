"""Pluggable execution runtimes: local / docker / kubernetes + auto-selection."""
from .base import RunResult, RunSpec
from .selector import probe_all, select_runtime

__all__ = ["RunResult", "RunSpec", "probe_all", "select_runtime"]
