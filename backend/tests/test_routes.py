from app.routes import plan_routes

# 1·2·3: 과잉(싣는 곳), 11·12·13: 부족(내리는 곳). 대략 망원동 근처
C = {1: (37.556, 126.910), 2: (37.553, 126.905), 3: (37.560, 126.920),
     11: (37.555, 126.912), 12: (37.552, 126.903), 13: (37.562, 126.922)}


def mv(a, b, n):
    return dict(from_id=a, to_id=b, bikes=n)


def replay(route, capacity):
    """경로를 따라가며 적재량을 다시 계산하고, 대여소별 실은/내린 대수를 돌려준다."""
    load, picked, dropped = 0, {}, {}
    for s in route["stops"]:
        sign = 1 if s["action"] == "pickup" else -1
        load += sign * s["bikes"]
        assert 0 <= load <= capacity and s["load"] == load
        box = picked if sign > 0 else dropped
        box[s["station_id"]] = box.get(s["station_id"], 0) + s["bikes"]
    assert load == 0
    return picked, dropped


def test_empty():
    assert plan_routes([], C) == {"routes": [], "dropped": 0, "failed": False}


def test_all_moves_served_within_capacity():
    moves = [mv(1, 11, 5), mv(2, 12, 8), mv(3, 13, 6), mv(1, 12, 4)]
    out = plan_routes(moves, C, trucks=2, capacity=10)
    assert out["dropped"] == 0 and 1 <= len(out["routes"]) <= 2
    picked, dropped = {}, {}
    for r in out["routes"]:
        p, d = replay(r, 10)
        for k, v in p.items():
            picked[k] = picked.get(k, 0) + v
        for k, v in d.items():
            dropped[k] = dropped.get(k, 0) + v
        assert r["distance_km"] >= 0 and r["truck"] in (1, 2)
    assert picked == {1: 9, 2: 8, 3: 6} and dropped == {11: 5, 12: 12, 13: 6}


def test_move_bigger_than_truck_is_split():
    out = plan_routes([mv(1, 11, 25)], C, trucks=1, capacity=10)
    (r,) = out["routes"]
    picked, dropped = replay(r, 10)
    assert picked == {1: 25} and dropped == {11: 25}


def test_only_top_moves_are_routed():
    moves = [mv(1, 11, 1)] * 5
    out = plan_routes(moves, C, max_pairs=3)
    assert out["dropped"] == 2
    assert sum(s["bikes"] for r in out["routes"] for s in r["stops"] if s["action"] == "drop") == 3


def test_unknown_station_is_skipped():
    out = plan_routes([mv(1, 999, 3), mv(2, 12, 2)], C)
    assert out["dropped"] == 1
    assert {s["station_id"] for r in out["routes"] for s in r["stops"]} == {2, 12}


def test_small_case_does_not_wait_for_time_limit():
    import time
    t = time.perf_counter()
    plan_routes([mv(1, 11, 3)], C)
    assert time.perf_counter() - t < 0.5


def test_split_pairs_are_capped():
    # 20대 이동 10건을 5대 트럭으로 나누면 40쌍 → 30쌍(7건, 28쌍)까지만
    out = plan_routes([mv(1, 11, 20)] * 10, C, capacity=5, max_pairs=30)
    assert out["dropped"] == 3
    assert sum(s["bikes"] for r in out["routes"] for s in r["stops"] if s["action"] == "drop") == 7 * 20
