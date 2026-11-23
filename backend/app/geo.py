"""입지 추천용 지리 계산. 좌표는 (lat, lon), GeoJSON 다각형은 [lon, lat]."""
import numpy as np

R = 6371000
M_PER_DEG = 111195  # 위도 1°


def dist_m(lat1, lon1, lat2, lon2):
    la1, lo1, la2, lo2 = map(np.radians, (lat1, lon1, lat2, lon2))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(h))


def _each(pts, others):
    for la, lo in pts:  # 점마다 한 줄씩: n×m 행렬을 통째로 만들지 않는다
        yield dist_m(la, lo, others[:, 0], others[:, 1])


def count_within(pts, others, r):
    return np.array([int((d <= r).sum()) for d in _each(pts, others)])


def nearest_m(pts, others):
    return np.array([float(d.min()) for d in _each(pts, others)])


def _in_ring(lat, lon, ring) -> bool:
    inside, n = False, len(ring)
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i][:2], ring[i - 1][:2]
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def in_multipolygon(lat, lon, mp) -> bool:
    return any(_in_ring(lat, lon, poly[0]) and not any(_in_ring(lat, lon, h) for h in poly[1:]) for poly in mp)


def _ring_m2(ring) -> float:
    a = np.asarray(ring)[:, :2]
    k = M_PER_DEG * np.cos(np.radians(a[:, 1].mean()))
    x, y = a[:, 0] * k, a[:, 1] * M_PER_DEG
    return abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2


def area_km2(mp) -> float:
    return sum(_ring_m2(p[0]) - sum(_ring_m2(h) for h in p[1:]) for p in mp) / 1e6


def grid(lat0, lat1, lon0, lon1, cell_m):
    dlat = cell_m / M_PER_DEG
    dlon = cell_m / (M_PER_DEG * np.cos(np.radians((lat0 + lat1) / 2)))
    la, lo = np.meshgrid(np.arange(lat0 + dlat / 2, lat1, dlat), np.arange(lon0 + dlon / 2, lon1, dlon), indexing="ij")
    return np.column_stack([la.ravel(), lo.ravel()])
