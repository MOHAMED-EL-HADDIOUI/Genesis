"""Multi-repo workstream: hosting providers, repo graphs, webhooks, review bot, triage.

Stdlib only. Live vendor calls require tokens (``GITHUB_TOKEN`` /
``GITLAB_TOKEN`` / ``BITBUCKET_TOKEN``); without them providers raise
:exc:`hosting.UnavailableError` and tests exercise the real HTTP shapes
against local stub servers instead.
"""

from __future__ import annotations

from . import graphset, hosting, reviewbot, triage, webhooks  # noqa: F401

__all__ = ["graphset", "hosting", "reviewbot", "triage", "webhooks"]
