from datetime import datetime

import pytest

from app.predictor import Predictor, calendar_features

DRY = dict(temp=18.0, rain=0.0, wind=2.0, humidity=60.0)


@pytest.fixture(scope="module")
def pred():
    return Predictor()


def test_shape_and_nonneg(pred):
    rows = pred.predict(datetime(2026, 5, 13, 8), DRY)
    assert len(rows) == len(pred.stations()) == 508
    assert all(r["rent"] >= 0 and r["ret"] >= 0 for r in rows)
    assert all(abs(r["net_out"] - (r["rent"] - r["ret"])) < 1e-6 for r in rows)


def test_rain_lowers_rent(pred):
    ts = datetime(2026, 5, 13, 8)
    dry = sum(r["rent"] for r in pred.predict(ts, DRY))
    wet = sum(r["rent"] for r in pred.predict(ts, {**DRY, "rain": 5.0}))
    assert wet < dry


def test_calendar():
    c = calendar_features(datetime(2026, 5, 13, 8))  # 수요일
    assert (c["hour"], c["dow"], c["month"], c["is_weekend"], c["is_offday"]) == (8, 2, 5, 0, 0)
    c = calendar_features(datetime(2026, 12, 25, 10))  # 성탄절(금)
    assert (c["is_holiday"], c["is_offday"]) == (1, 1)
    assert calendar_features(datetime(2026, 12, 24, 10))["before_holiday"] == 1
    assert calendar_features(datetime(2026, 12, 28, 10))["after_holiday"] == 1
    c = calendar_features(datetime(2026, 12, 26, 10))  # 토
    assert (c["is_weekend"], c["is_holiday"], c["is_offday"], c["before_holiday"]) == (1, 0, 1, 0)
