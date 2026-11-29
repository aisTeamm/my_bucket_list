"""서울 전체 따릉이 재고 스냅샷을 data/stock/YYYY-MM-DD.csv에 덧붙인다.

cron (10분마다):
*/10 * * * * cd /path/to/backend && .venv/bin/python collect_stock.py >> ../data/stock/collect.log 2>&1
"""
import csv
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.stock import fetch_stock

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "data" / "stock"


def main():
    if not os.environ.get("SEOUL_API_KEY") and (HERE / ".env").exists():  # cron은 .env를 안 읽음
        for line in (HERE / ".env").read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "SEOUL_API_KEY":
                os.environ["SEOUL_API_KEY"] = v.strip().strip("'\"")
    ts = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M")
    try:
        data = fetch_stock()
    except Exception:
        print(ts, "재고 조회 실패", file=sys.stderr)  # 예외 메시지에는 키가 든 URL이 있을 수 있어 출력하지 않음
        sys.exit(1)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{ts[:10]}.csv"
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["ts", "station_id", "bikes", "docks"])
        w.writerows([ts, sid, v["bikes"], v["docks"]] for sid, v in sorted(data.items()))
    print(ts, len(data), "곳 저장", path.name)


if __name__ == "__main__":
    main()
