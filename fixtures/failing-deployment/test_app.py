from app import load_config


def test_config_loads():
    assert load_config()["port"] == 8080
