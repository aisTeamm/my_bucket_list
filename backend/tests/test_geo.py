import numpy as np

from app.geo import area_km2, count_within, dist_m, grid, in_multipolygon, nearest_m


def test_dist():
    assert abs(dist_m(37.5, 126.9, 37.501, 126.9) - 111.2) < 0.5


def test_count_within_and_nearest():
    pts = np.array([[37.5, 126.9]])
    others = np.array([[37.5, 126.9], [37.5039, 126.9], [37.5046, 126.9]])  # 0m, 434m, 512m
    assert count_within(pts, others, 500).tolist() == [2]
    assert nearest_m(np.array([[37.501, 126.9]]), others).round().tolist() == [111]


# 0.01° 정사각형(바깥)과 가운데 0.002° 구멍. GeoJSON은 [lon, lat]
SQ = [[[[126.9, 37.5], [126.91, 37.5], [126.91, 37.51], [126.9, 37.51], [126.9, 37.5]],
       [[126.904, 37.504], [126.906, 37.504], [126.906, 37.506], [126.904, 37.506], [126.904, 37.504]]]]


def test_in_multipolygon_with_hole():
    assert in_multipolygon(37.501, 126.901, SQ)
    assert not in_multipolygon(37.505, 126.905, SQ)  # 구멍 안
    assert not in_multipolygon(37.52, 126.905, SQ)


def test_area():
    dlat, dlon = 1000 / 111195, 1000 / (111195 * np.cos(np.radians(37.5)))
    mp = [[[[126.9, 37.5], [126.9 + dlon, 37.5], [126.9 + dlon, 37.5 + dlat], [126.9, 37.5 + dlat], [126.9, 37.5]]]]
    assert abs(area_km2(mp) - 1.0) < 0.02


def test_grid_spacing():
    g = grid(37.5, 37.51, 126.9, 126.91, 250)
    d = dist_m(g[0, 0], g[0, 1], g[1, 0], g[1, 1])
    assert len(g) > 10 and abs(d - 250) < 5
