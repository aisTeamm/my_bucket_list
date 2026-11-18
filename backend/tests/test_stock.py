import pytest

from app import stock


def row(n, bikes=5, docks=10):
    return {"stationName": f"{n}. 어딘가", "parkingBikeTotCnt": str(bikes), "rackTotCnt": str(docks)}


class FakeResp:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return self

    def json(self):
        return self.body


def ok(rows):
    return FakeResp({"rentBikeStatus": {"RESULT": {"CODE": "INFO-000"}, "row": rows}})


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("SEOUL_API_KEY", "SECRETKEY")
    monkeypatch.setattr(stock, "_cache", {"at": 0.0, "data": None, "failed_at": None})


def test_parse_station_id():
    assert stock.parse_station_id("102. 망원역 1번출구 앞") == 102
    assert stock.parse_station_id(" 3787.역삼") == 3787
    assert stock.parse_station_id("테스트 대여소") is None


def test_station_name():
    assert stock.station_name("102. 망원역 1번출구 앞") == "망원역 1번출구 앞"
    assert stock.station_name(" 3787.역삼") == "역삼"


def test_paging(monkeypatch):
    urls = []
    pages = [ok([row(i) for i in range(1, 1001)]), ok([row(2000, bikes=7)])]

    def fake_get(url, **k):
        urls.append(url)
        return pages[len(urls) - 1]
    monkeypatch.setattr(stock.httpx, "get", fake_get)
    data = stock.fetch_stock()
    assert len(urls) == 2 and urls[1].endswith("/1001/2000/")
    assert len(data) == 1001 and data[2000] == {"bikes": 7, "docks": 10, "name": "어딘가"}


def test_error_code_is_unavailable(monkeypatch):
    bad = FakeResp({"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})
    monkeypatch.setattr(stock.httpx, "get", lambda url, **k: bad)
    with pytest.raises(stock.StockUnavailable):
        stock.get_stock()


def test_no_key_is_unavailable(monkeypatch):
    monkeypatch.delenv("SEOUL_API_KEY")
    with pytest.raises(stock.StockUnavailable):
        stock.get_stock()


def test_failure_cached_and_key_not_in_error(monkeypatch):
    calls = []

    def boom(url, **k):
        calls.append(1)
        raise OSError(f"failed {url}")
    monkeypatch.setattr(stock.httpx, "get", boom)
    for _ in range(2):
        with pytest.raises(stock.StockUnavailable) as e:
            stock.get_stock()
        assert "SECRETKEY" not in str(e.value) and e.value.__cause__ is None
    assert calls == [1]


def test_httpx_does_not_log_urls():
    import logging
    # 누가 logging.basicConfig(level=INFO)를 해도 httpx는 키가 든 URL을 찍지 않아야 한다
    assert logging.getLogger("httpx").level >= logging.WARNING


def test_error_has_no_attached_httpx_exception(monkeypatch):
    def boom(url, **k):
        raise OSError(f"failed {url}")
    monkeypatch.setattr(stock.httpx, "get", boom)
    with pytest.raises(stock.StockUnavailable) as e:
        stock.get_stock()
    assert e.value.__context__ is None
