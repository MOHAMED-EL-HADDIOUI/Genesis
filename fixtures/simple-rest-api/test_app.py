from app import health, list_users


def test_list_users():
    users = list_users()
    assert len(users) == 2
    assert users[0]["name"] == "ada"


def test_health():
    assert health() == {"status": "ok"}
