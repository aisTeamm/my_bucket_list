"""재배치 트럭 순회 경로 (픽업·배송 VRP, OR-Tools).

이동 추천(어디서 몇 대 빼서 어디에 넣을지)을 받아 트럭별 방문 순서를 만든다.
창고 위치가 없으므로 출발·도착 지점이 없는 열린 경로로 푼다(가상 창고까지 거리 0).
"""
import math

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

TRUCKS, CAPACITY, MAX_MOVES, SECONDS = 2, 20, 30, 1


def _m(a: tuple, b: tuple) -> int:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return round(2 * 6371000 * math.asin(math.sqrt(h)))


def plan_routes(moves: list[dict], coords: dict[int, tuple[float, float]], trucks: int = TRUCKS,
                capacity: int = CAPACITY, max_moves: int = MAX_MOVES, seconds: int = SECONDS) -> dict:
    """moves는 우선순위 순(from_id, to_id, bikes). 앞에서 max_moves건만 경로에 넣는다."""
    ok = [m for m in moves if m["from_id"] in coords and m["to_id"] in coords]
    use = ok[:max_moves]
    dropped = len(moves) - len(use)
    # 트럭보다 큰 이동은 나눠 싣는다
    pairs = [(m["from_id"], m["to_id"], min(capacity, m["bikes"] - k))
             for m in use for k in range(0, m["bikes"], capacity)]
    if not pairs:
        return {"routes": [], "dropped": dropped}

    sid = [None] + [s for a, b, _ in pairs for s in (a, b)]  # 0 = 가상 창고, 이후 (싣기, 내리기) 쌍
    demand = [0] + [d for _, _, n in pairs for d in (n, -n)]
    dist = [[0 if i == 0 or j == 0 else _m(coords[sid[i]], coords[sid[j]]) for j in range(len(sid))]
            for i in range(len(sid))]

    mgr = pywrapcp.RoutingIndexManager(len(sid), trucks, 0)
    rt = pywrapcp.RoutingModel(mgr)
    cost = rt.RegisterTransitCallback(lambda i, j: dist[mgr.IndexToNode(i)][mgr.IndexToNode(j)])
    rt.SetArcCostEvaluatorOfAllVehicles(cost)
    rt.AddDimension(cost, 0, 10**8, True, "dist")
    dim = rt.GetDimensionOrDie("dist")
    dim.SetGlobalSpanCostCoefficient(100)  # 한 트럭에 몰지 않고 가장 긴 경로를 줄인다
    load = rt.RegisterUnaryTransitCallback(lambda i: demand[mgr.IndexToNode(i)])
    rt.AddDimensionWithVehicleCapacity(load, 0, [capacity] * trucks, True, "load")
    for k in range(len(pairs)):
        p, d = mgr.NodeToIndex(2 * k + 1), mgr.NodeToIndex(2 * k + 2)
        rt.AddPickupAndDelivery(p, d)
        rt.solver().Add(rt.VehicleVar(p) == rt.VehicleVar(d))
        rt.solver().Add(dim.CumulVar(p) <= dim.CumulVar(d))

    prm = pywrapcp.DefaultRoutingSearchParameters()
    prm.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    prm.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    prm.time_limit.seconds = seconds
    sol = rt.SolveWithParameters(prm)
    if sol is None:
        return {"routes": [], "dropped": len(moves)}

    routes = []
    for v in range(trucks):
        i, stops, have, meters = sol.Value(rt.NextVar(rt.Start(v))), [], 0, 0
        prev = None
        while not rt.IsEnd(i):
            n = mgr.IndexToNode(i)
            have += demand[n]
            if prev is not None:
                meters += dist[prev][n]
            stops.append(dict(station_id=sid[n], action="pickup" if demand[n] > 0 else "drop",
                              bikes=abs(demand[n]), load=have))
            prev, i = n, sol.Value(rt.NextVar(i))
        if stops:
            routes.append(dict(truck=len(routes) + 1, distance_km=round(meters / 1000, 2), stops=stops))
    return {"routes": routes, "dropped": dropped}
