"""Root pytest guard: never collect the repair-loop fixtures as repo tests.

``fixtures/*/test_app.py`` are runnable mini-projects; ``buggy-project``
fails by design. This hook keeps bare `pytest` runs green while direct
runs inside a fixture dir (different rootdir) still work.
"""


def pytest_ignore_collect(collection_path, config):
    try:
        return "fixtures" in collection_path.parts
    except Exception:
        return False
