from pkg_b.service import serve


def test_serve():
    assert serve("hi") == "HI!"
