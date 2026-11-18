from datetime import datetime

from app.rebalance import hour_weights, plan_moves, status


def test_hour_weights():
    now = datetime(2026, 11, 18, 16, 30)
    assert hour_weights(now, datetime(2026, 11, 18, 17)) == [(datetime(2026, 11, 18, 16), 0.5),
                                                            (datetime(2026, 11, 18, 17), 1.0)]
    # 과거/현재 시간대를 고르면 다음 정각까지로 본다
    assert hour_weights(now, datetime(2026, 11, 18, 15)) == hour_weights(now, datetime(2026, 11, 18, 17))
    assert len(hour_weights(now, datetime(2026, 11, 18, 19))) == 4


def test_status_boundaries():
    assert status(1.9, 10) == "shortage"
    assert status(2.0, 10) == "normal"
    assert status(10.0, 10) == "normal"
    assert status(15.0, 10) == "normal"   # 과잉은 거치대의 150% 초과
    assert status(15.1, 10) == "surplus"
    assert status(3.9, 20) == "shortage"  # 20% = 4대
    assert status(-3, 10) == "shortage"
    assert status(None, 10) == "unknown"


def st(sid, lat, lon, docks, expected, rent=1.0):
    return dict(station_id=sid, lat=lat, lon=lon, docks=docks, expected=expected, rent=rent,
                status=status(expected, docks))


# 위도 0.009도 ≈ 1km
def test_moves_nearest_and_capped():
    rows = [st(1, 37.5, 127.0, 10, 0),        # 부족, need = 5
            st(2, 37.509, 127.0, 2, 5),       # 1km, 과잉(>3), give 5-2 = 3
            st(3, 37.518, 127.0, 10, 20),     # 2km, give 10
            st(4, 37.6, 127.0, 10, 30)]       # 11km, 범위 밖
    moves = plan_moves(rows)
    assert [(m["from_id"], m["to_id"], m["bikes"]) for m in moves] == [(2, 1, 3), (3, 1, 2)]
    assert 0.9 < moves[0]["distance_km"] < 1.1


def test_priority_order_takes_first():
    rows = [st(1, 37.5, 127.0, 10, 0, rent=1.0),     # need 5, priority 5
            st(2, 37.5, 127.001, 10, 0, rent=10.0),  # need 5, priority 50
            st(3, 37.509, 127.0, 4, 8)]              # 과잉(>6), give 8-4 = 4
    moves = plan_moves(rows)
    assert [(m["from_id"], m["to_id"], m["bikes"]) for m in moves] == [(3, 2, 4)]
    assert moves[0]["priority"] == 50.0


def test_no_moves():
    assert plan_moves([st(1, 37.5, 127.0, 10, 5), st(2, 37.5, 127.0, 10, None)]) == []


def test_equal_distance_sources():
    rows = [st(1, 37.5, 127.0, 10, 0), st(2, 37.509, 127.0, 4, 6.5), st(3, 37.491, 127.0, 4, 6.5)]  # 각 give 2
    assert sum(m["bikes"] for m in plan_moves(rows)) == 4
