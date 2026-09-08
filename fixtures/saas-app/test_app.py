import pytest

from app import can_use_feature, monthly_bill


def test_monthly_bill():
    assert monthly_bill("pro", 3) == 60
    assert monthly_bill("free", 10) == 0


def test_monthly_bill_rejects_unknown_plan():
    with pytest.raises(ValueError):
        monthly_bill("ultra", 1)


def test_feature_gating():
    assert can_use_feature("enterprise", "sso") is True
    assert can_use_feature("pro", "sso") is False
    assert can_use_feature("free", "dashboard") is True
