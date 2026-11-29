"""경로, 대상 범위, 기간 등 공통 설정."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"
PROCESSED = ROOT / "data" / "processed"
MODELS = ROOT / "models"
REPORTS = ROOT / "reports"

TARGET_GU = ["영등포구", "마포구", "강서구"]
GU_CODE = {g: i for i, g in enumerate(TARGET_GU)}

START = "2024-01-01 00:00:00"
END = "2026-06-30 23:00:00"  # 마지막 시각(포함)

# 학습/검증/테스트 (월 단위, 양 끝 포함)
TRAIN_END = "2025-12-31 23:00:00"
VALID_START, VALID_END = "2026-01-01 00:00:00", "2026-03-31 23:00:00"
TEST_START, TEST_END = "2026-04-01 00:00:00", "2026-06-30 23:00:00"

SHORT_RETURN_SEC = 120  # 같은 대여소 2분 이내 반납은 제거

for d in (INTERIM, PROCESSED, MODELS, REPORTS):
    d.mkdir(parents=True, exist_ok=True)
