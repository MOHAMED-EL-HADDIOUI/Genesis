from app import classify_intent, confidence


def test_classify_billing():
    assert classify_intent("my invoice charge is wrong") == "billing"


def test_classify_unknown():
    assert classify_intent("quantum zebras orbit") == "unknown"


def test_confidence_bounds():
    assert confidence("") == 0.0
    assert 0.0 < confidence("hello there, help with my bill") <= 1.0
