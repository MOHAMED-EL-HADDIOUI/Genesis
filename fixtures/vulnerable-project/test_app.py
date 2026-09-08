from app import find_user


def test_find_user_builds_query():
    q = find_user("ada")
    assert "ada" in q
    assert q.startswith("SELECT")
