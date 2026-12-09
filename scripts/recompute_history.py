#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
누적 xlsx 전체 소급 재계산 스크립트

배경: calculate_reference_price.py의 월말 판정 버그(달력상 말일이 주말/공휴일과 겹치는
달의 실제 마지막 거래일을 '월말 아님'으로 오판)로, 과거 월말 날짜의 2개월/1개월 VWAP과
기준주가가 잘못 저장돼 있다. 이 스크립트는 data/ 아래 각 회사의 누적 xlsx에서 원자료
(날짜/종가/거래량)만 읽어 수정된 compute_all()로 전체 이력을 다시 계산해 덮어쓴다.

- 원자료(날짜/종가/거래량)는 절대 변경하지 않고, 계산 컬럼만 다시 만든다.
- 회사별 baseline_date는 config.json에서 읽는다 (없으면 2025-10-14).
- --dry-run: 파일을 쓰지 않고 변경될 날짜/값만 출력한다.

사용 예)
  python3 scripts/recompute_history.py --dry-run     # 먼저 영향 범위만 확인
  python3 scripts/recompute_history.py               # 실제 덮어쓰기
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calculate_reference_price as crp  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
CALC_COLS = ["2개월VWAP", "1개월VWAP", "5영업일VWAP", "기준주가"]


def recompute_company(company: str, baseline_date: str, data_dir: Path, dry_run: bool,
                      close_overrides: dict | None = None) -> bool:
    path = data_dir / f"{company}_일별_기준주가.xlsx"
    if not path.exists():
        print(f"[{company}] ⚠ 파일 없음 - 건너뜀: {path}")
        return False

    old = pd.read_excel(path, sheet_name="계산용데이터")
    old["날짜"] = pd.to_datetime(old["날짜"])
    raw = old[crp.REQUIRED_COLS].copy()
    raw = raw.drop_duplicates(subset="날짜", keep="last").sort_values("날짜").reset_index(drop=True)

    # 원자료 종가 수동 보정 (config.json의 "close_overrides": {"YYYY-MM-DD": 종가})
    for d, close in (close_overrides or {}).items():
        mask = raw["날짜"] == pd.Timestamp(d)
        if mask.any():
            print(f"[{company}] 종가 보정 {d}: {raw.loc[mask, '종가'].iloc[0]} -> {close}")
            raw.loc[mask, "종가"] = close
        else:
            print(f"[{company}] ⚠ 보정 대상 날짜가 데이터에 없음: {d}")

    new, baseline_price = crp.compute_all(raw, pd.Timestamp(baseline_date))

    # 변경 내역 비교 (날짜 기준 정렬 후 값 비교)
    merged = old.set_index("날짜")[CALC_COLS].join(
        new.set_index("날짜")[CALC_COLS], lsuffix="_old", rsuffix="_new", how="outer"
    )
    changed_rows = []
    for d, r in merged.iterrows():
        diffs = []
        for col in CALC_COLS:
            o, n = r[f"{col}_old"], r[f"{col}_new"]
            if pd.isna(o) and pd.isna(n):
                continue
            if pd.isna(o) != pd.isna(n) or float(o) != float(n):
                diffs.append(f"{col}: {o} -> {n}")
        if diffs:
            changed_rows.append((d.date(), "; ".join(diffs)))

    print(f"[{company}] 기준일 {baseline_date} | 총 {len(new)}행 | 변경된 날짜 {len(changed_rows)}개")
    for d, msg in changed_rows:
        print(f"    {d}  {msg}")

    if not dry_run:
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            new.to_excel(writer, sheet_name="계산용데이터", index=False)
        print(f"[{company}] ✓ 저장 완료")
    return True


def main():
    ap = argparse.ArgumentParser(description="누적 xlsx 전체 소급 재계산")
    ap.add_argument("--config", default=str(REPO_ROOT / "config.json"))
    ap.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 변경 내역만 출력")
    args = ap.parse_args()

    companies = json.loads(Path(args.config).read_text(encoding="utf-8"))["companies"]
    data_dir = Path(args.data_dir)

    ok = 0
    for entry in companies:
        if recompute_company(entry["company"], entry.get("baseline_date", "2025-10-14"),
                             data_dir, args.dry_run, entry.get("close_overrides")):
            ok += 1
    print(f"\n완료: {ok}/{len(companies)}개 회사 처리" + (" (dry-run, 파일 변경 없음)" if args.dry_run else ""))


if __name__ == "__main__":
    main()
