#!/usr/bin/env python3
"""time-series-split: 大規模過去データのリーク防止付きTrain/Valid/Test分割。

設計方針(ユーザー依頼セクション3「厳格な時系列3分割」・CLAUDE.mdの
「発走済みレースへの事後的な予想を作らない」原則の学習データ版):
日付で明確に境界を切り、学習(Train)が検証(Valid)・最終評価(Test)より
未来の情報を絶対に含まないことをコードで強制する。境界チェックに通らない
場合は例外を出して止める（CLAUDE.mdの「異常なら止める」運用方針と同じ）。

レコードは {date_key: "YYYY-MM-DD", ...} の辞書のリストを想定する。
"""
from __future__ import annotations

from datetime import date, timedelta


def parse_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def train_valid_test_split(
    records: list[dict],
    valid_start: str | date,
    test_start: str | date,
    date_key: str = "race_date",
) -> dict[str, list[dict]]:
    """日付境界で3分割する。valid_start <= test_start が前提
    （呼び出し側の指定ミスを早期に検出するためassertする）。"""
    valid_start_d = parse_date(valid_start)
    test_start_d = parse_date(test_start)
    assert valid_start_d <= test_start_d, "valid_startはtest_start以前でなければならない"

    train, valid, test = [], [], []
    for r in records:
        d = parse_date(r[date_key])
        if d < valid_start_d:
            train.append(r)
        elif d < test_start_d:
            valid.append(r)
        else:
            test.append(r)
    return {"train": train, "valid": valid, "test": test}


def assert_no_leak(split: dict[str, list[dict]], date_key: str = "race_date") -> None:
    """train/valid/testの日付範囲が時系列順に完全分離しているかを検証する。
    違反時はAssertionErrorで処理を止める(数値を出さない)。
    空集合は比較をスキップする(全期間のTestがまだ無い等、呼び出し側の事情を許容)。
    """
    def date_range(rows: list[dict]) -> tuple[date, date] | None:
        if not rows:
            return None
        ds = [parse_date(r[date_key]) for r in rows]
        return (min(ds), max(ds))

    train_range = date_range(split["train"])
    valid_range = date_range(split["valid"])
    test_range = date_range(split["test"])

    if train_range and valid_range:
        assert train_range[1] < valid_range[0], (
            f"リーク検出: trainの最大日付({train_range[1]})がvalidの最小日付"
            f"({valid_range[0]})以上になっている"
        )
    if valid_range and test_range:
        assert valid_range[1] < test_range[0], (
            f"リーク検出: validの最大日付({valid_range[1]})がtestの最小日付"
            f"({test_range[0]})以上になっている"
        )
    if train_range and test_range:
        assert train_range[1] < test_range[0], (
            f"リーク検出: trainの最大日付({train_range[1]})がtestの最小日付"
            f"({test_range[0]})以上になっている"
        )


def walk_forward_windows(
    records: list[dict],
    min_train_months: int = 24,
    test_months: int = 3,
    step_months: int = 3,
    date_key: str = "race_date",
) -> list[dict]:
    """ウォークフォワード検証用の(train, test)窓を複数生成する
    (ユーザー依頼セクション2「ローリング/ウォークフォワード検証」に対応)。
    最初の窓はmin_train_monthsヶ月をTrainとし、以降step_monthsヶ月ずつ
    Test窓を後ろへずらしながら、その時点までの全データをTrainに含める
    (直近データほどTrainに厚みが出る、本番の継続学習に近い設計)。
    """
    if not records:
        return []
    dates = sorted(parse_date(r[date_key]) for r in records)
    start, end = dates[0], dates[-1]

    def add_months(d: date, months: int) -> date:
        # 簡易実装: 1ヶ月=30日として近似(厳密な月末処理は不要な粒度の分析のため)
        return d + timedelta(days=30 * months)

    windows = []
    train_end = add_months(start, min_train_months)
    while train_end < end:
        test_end = add_months(train_end, test_months)
        split = train_valid_test_split(
            records, valid_start=train_end, test_start=train_end, date_key=date_key
        )
        # valid_start=test_startにしてvalidを空にし、train/testの2分割として使う
        test_rows = [r for r in split["test"] if parse_date(r[date_key]) < test_end]
        windows.append({
            "train_end": train_end,
            "test_end": test_end,
            "train": split["train"],
            "test": test_rows,
        })
        train_end = add_months(train_end, step_months)
    return windows


def recency_weights(dates: list[str | date], as_of: str | date, half_life_days: float = 365.0) -> list[float]:
    """直近のデータほど重みを大きくする指数減衰の重み(ユーザー依頼セクション2
    「直近重視のサンプル重み付け」でレジームシフトへ対応するための補助関数)。
    as_ofから half_life_days 日前のサンプルの重みが0.5になる。
    """
    as_of_d = parse_date(as_of)
    weights = []
    for d in dates:
        age_days = (as_of_d - parse_date(d)).days
        age_days = max(age_days, 0)
        weights.append(0.5 ** (age_days / half_life_days))
    return weights


if __name__ == "__main__":
    # 自己テスト: 3分割が日付境界通りに正しく切れ、リーク検知が機能するか確認
    sample = (
        [{"race_date": f"2023-0{m}-01", "id": f"train{m}"} for m in range(1, 7)]
        + [{"race_date": f"2023-0{m}-01", "id": f"valid{m}"} for m in range(7, 9)]
        + [{"race_date": f"2023-{m}-01", "id": f"test{m}"} for m in range(10, 12)]
    )
    split = train_valid_test_split(sample, valid_start="2023-07-01", test_start="2023-10-01")
    assert len(split["train"]) == 6 and len(split["valid"]) == 2 and len(split["test"]) == 2
    assert all(r["id"].startswith("train") for r in split["train"])
    assert all(r["id"].startswith("valid") for r in split["valid"])
    assert all(r["id"].startswith("test") for r in split["test"])
    assert_no_leak(split)  # 正常系: 例外が出ないことを確認
    print("train_valid_test_split: 日付境界通りに分割・リーク無しを確認")

    # 異常系: trainに未来日付が混ざっているケースでAssertionErrorが出ることを確認
    leaking_split = {
        "train": [{"race_date": "2023-08-15", "id": "leak"}],
        "valid": split["valid"],
        "test": split["test"],
    }
    try:
        assert_no_leak(leaking_split)
        raise RuntimeError("リークを検知できていない(テスト失敗)")
    except AssertionError:
        print("assert_no_leak: リーク混入を正しく検知してAssertionErrorを出すことを確認")

    # walk_forward_windows: 窓が時系列順に進み、各窓のtrain最大日付がtest最小日付より前か確認
    long_history = [
        {"race_date": (date(2020, 1, 1) + timedelta(days=30 * i)).isoformat(), "id": i}
        for i in range(48)  # 約4年分、月次
    ]
    windows = walk_forward_windows(long_history, min_train_months=24, test_months=3, step_months=3)
    assert len(windows) > 0, "ウォークフォワード窓が1つも生成されていない"
    for w in windows:
        if w["train"] and w["test"]:
            train_max = max(parse_date(r["race_date"]) for r in w["train"])
            test_min = min(parse_date(r["race_date"]) for r in w["test"])
            assert train_max < test_min, "ウォークフォワード窓内でリークが発生している"
    print(f"walk_forward_windows: {len(windows)}個の窓を生成し、全窓でリーク無しを確認")

    # recency_weights: half_life_days経過で重みが0.5になることを確認
    w = recency_weights(["2022-01-01"], as_of="2023-01-01", half_life_days=365.0)
    assert abs(w[0] - 0.5) < 1e-6, f"1年前のサンプルは重み0.5になるはず: {w[0]}"
    w_old = recency_weights(["2010-01-01"], as_of="2023-01-01", half_life_days=365.0)
    assert w_old[0] < 0.01, "13年前のサンプルは重みがほぼ0になるはず(レジームシフト対応)"
    print("recency_weights: 半減期通りに減衰することを確認")

    print("time_series_split.py 自己テストすべてOK")
