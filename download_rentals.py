"""서울 열린데이터광장에서 따릉이 대여이력(2024.01-2026.06)을 내려받는다.

사용법: python download_rentals.py
저장 위치: data/raw/rentals/
이미 받은 파일은 건너뛴다. 표준 라이브러리만 사용한다.
"""
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

URL = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false"
INF_ID = "OA-15182"  # 서울시 공공자전거 따릉이 대여이력 정보
INF_SEQ = "1"

# (사이트 파일 번호, 저장 파일명)
FILES = [
    ("95", "서울특별시 공공자전거 대여이력 정보_2024.zip"),
    ("96", "서울특별시 공공자전거 대여이력 정보_2025.zip"),
    ("144", "서울특별시 공공자전거 대여이력 정보_2601.csv"),
    ("145", "서울특별시 공공자전거 대여이력 정보_2602.csv"),
    ("147", "서울특별시 공공자전거 대여이력 정보_2603.csv"),
    ("148", "서울특별시 공공자전거 대여이력 정보_2604.csv"),
    ("149", "서울특별시 공공자전거 대여이력 정보_2605.csv"),
    ("150", "서울특별시 공공자전거 대여이력 정보_2606.csv"),
]

OUT_DIR = Path(__file__).resolve().parent / "data" / "raw" / "rentals"


def is_valid(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 10_000:
        return False
    if path.suffix == ".zip":
        try:
            with zipfile.ZipFile(path) as zf:
                return zf.testzip() is None
        except zipfile.BadZipFile:
            return False
    with open(path, "rb") as f:
        return not f.read(200).lstrip().lower().startswith(b"<html")


def download(seq: str, dest: Path) -> None:
    body = urllib.parse.urlencode(
        {"infId": INF_ID, "seqNo": "", "seq": seq, "infSeq": INF_SEQ}
    ).encode()
    req = urllib.request.Request(
        URL,
        data=body,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.seoul.go.kr/"},
    )
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
        done = 0
        while chunk := resp.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            print(f"\r  {done / 1e6:,.0f} MB", end="", flush=True)
    print()
    tmp.replace(dest)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    failed = []
    for seq, name in FILES:
        dest = OUT_DIR / name
        if is_valid(dest):
            print(f"[건너뜀] {name}")
            continue
        for attempt in range(1, 4):
            print(f"[받는 중 {attempt}/3] {name}")
            try:
                download(seq, dest)
            except Exception as e:  # 네트워크 오류 시 재시도
                print(f"  오류: {e}")
                continue
            if is_valid(dest):
                break
            print("  파일이 손상되어 다시 받습니다.")
        else:
            failed.append(name)
    if failed:
        print("\n받지 못한 파일:", *failed, sep="\n  ")
        return 1
    print(f"\n완료: {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
