"""Tiny REST-style API (stdlib-only, runnable, no server needed)."""


class _App:
    def __init__(self):
        self.routes: dict[str, object] = {}

    def get(self, path: str):
        def deco(fn):
            self.routes[f"GET {path}"] = fn
            return fn
        return deco


app = _App()

_USERS = [{"id": 1, "name": "ada"}, {"id": 2, "name": "grace"}]


@app.get("/users")
def list_users() -> list[dict]:
    return list(_USERS)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
