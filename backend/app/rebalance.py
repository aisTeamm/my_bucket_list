"""예상 재고 판정과 재배치 이동 추천 (기획안 5장, 1차: 가까운 순 탐욕 매칭)."""
import math
from datetime import datetime, timedelta

SHORT_RATIO, SHORT_MIN = 0.2, 2  # 부족: expected < max(docks*0.2, 2)
SURPLUS_RATIO = 1.5              # 과잉: expected > docks*1.5 (거치대보다 많은 건 흔해서 정말 넘치는 곳만)
TARGET_RATIO = 0.5               # 부족 대여소를 이만큼 채운다
MAX_KM = 3.0
H = timedelta(hours=1)


def hour_weights(now: datetime, ts: datetime) -> list[tuple[datetime, float]]:
    """now부터 [ts, ts+1h) 끝까지 각 시간대 예측에 곱할 비율. 현재 시간대는 남은 비율만큼."""
    h0 = now.replace(minute=0, second=0, microsecond=0)
    out = [(h0, (h0 + H - now) / H)]
    t = h0 + H
    while t <= max(ts, h0 + H):
        out.append((t, 1.0))
        t += H
    return out


def status(expected: float | None, docks: int) -> str:
    if expected is None:
        return "unknown"
    if expected < max(docks * SHORT_RATIO, SHORT_MIN):
        return "shortage"
    if expected > docks * SURPLUS_RATIO:
        return "surplus"
    return "normal"


def _km(a: dict, b: dict) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def plan_moves(rows: list[dict], max_km: float = MAX_KM) -> list[dict]:
    """rows: station_id, lat, lon, docks, expected, rent, status. 우선순위 = 필요량 × 예측 대여량."""
    # 과잉 대여소는 거치대 수(100%)까지 빼 간다
    give = {r["station_id"]: math.floor(r["expected"] - r["docks"])
            for r in rows if r["status"] == "surplus"}
    sources = [r for r in rows if give.get(r["station_id"], 0) >= 1]
    needs = [(math.ceil(r["docks"] * TARGET_RATIO - r["expected"]), r) for r in rows if r["status"] == "shortage"]
    needs = sorted(((n, n * r["rent"], r) for n, r in needs if n >= 1), key=lambda x: -x[1])
    moves = []
    # ponytail: 탐욕 O(부족×과잉), 대여소 수천 개 이상이면 공간 인덱스나 최소비용 흐름으로
    for need, prio, r in needs:
        near = sorted(((_km(s, r), s) for s in sources if give[s["station_id"]] > 0), key=lambda x: x[0])
        for d, s in near:
            if d > max_km or need == 0:
                break
            n = min(need, give[s["station_id"]])
            give[s["station_id"]] -= n
            need -= n
            moves.append(dict(from_id=s["station_id"], to_id=r["station_id"], bikes=n,
                              distance_km=round(d, 2), priority=round(prio, 1)))
    return moves
