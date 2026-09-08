"""Service entry point for the failing-deployment fixture."""


def load_config() -> dict:
    return {"port": 8080, "ready": False}
