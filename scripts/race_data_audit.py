#!/usr/bin/env python3
"""race-data-audit: 出馬表・枠順・馬場・オッズの欠損、古いデータ、出走取消、
馬の取り違え（netkeibaのID使い回し、2026-10-25実例）を検査する。

設計方針: 異常があれば予想処理を止める（警告だけで予想に進まない）。
collection.mdを作る前に必ずこれを通す。

使い方: race_data_audit.py <race_id>
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_netkeiba import fetch  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("bs4が必要です", file=sys.stderr)
    sys.exit(1)

JST = timezone(timedelta(hours=9))
# 重大バグ修正(2026-10-25、外部監査3回目で指摘): 以前はdatetime.now()（ホストのローカル時刻）と
# official_datetime（JST前提の裸datetime）を単純減算していた。このクラウド環境のホストは
# UTCで動いているため、age(経過時間)が実際より9時間少なく計算され、本当は3時間以上古い
# （発走済みの疑いが強い）オッズでもFAILを回避できてしまっていた。
# 両方をJST awareなdatetimeにしてから引き算することで、ホストのタイムゾーンに依存しないようにする。
STALE_MINUTES = 30  # オッズのofficial_datetimeがこれより古ければ「古いデータ」扱い（警告のみ）
# これより古いと「発走済みレースへの事後的な予想」(CLAUDE.mdの絶対ルール)の疑いが強いため、
# --historical（過去レースでの手順テスト・バックテスト目的と明示した場合）を渡さない限りFAILにする。
# 以前はSTALE_MINUTESを超えても警告のみでPASSし続ける設計で、情報リーク防止の歯止めが
# 無かった（2026-10-25の外部監査で指摘、修正）。
LIKELY_POST_RACE_MINUTES = 180


@dataclass
class AuditResult:
    race_id: str
    passed: bool = True
    issues: list[str] = field(default_factory=list)
    horse_count: int = 0

    def fail(self, msg: str):
        self.passed = False
        self.issues.append(msg)


def fetch_shutuba_horses(race_id: str) -> dict[str, dict]:
    html = fetch(f"https://race.netkeiba.com/race/shutuba.html?race_id={race_id}")
    soup = BeautifulSoup(html, "html.parser")
    horses = {}
    for row in soup.select("tr.HorseList"):
        umaban_td = row.find("td", class_=re.compile(r"^Umaban\d+$"))
        name_td = row.find("td", class_="HorseInfo")
        check_td = row.find("td", class_="CheckMark")
        if not (umaban_td and name_td):
            continue
        uma = umaban_td.get_text(strip=True)
        scratched = "除外" in row.get_text() or "取消" in (check_td.get_text() if check_td else "")
        horses[uma] = {"name": name_td.get_text(strip=True), "scratched": scratched}
    return horses


def fetch_odds_raw(race_id: str) -> dict:
    raw = fetch(f"https://race.netkeiba.com/api/api_get_jra_odds.html?race_id={race_id}&type=1&action=init")
    return json.loads(raw)


def fetch_shutuba_past_names(race_id: str) -> dict[str, str]:
    """shutuba_past.html（前走表示ページ）の馬番→馬名を取得する。
    2026-10-25実例: このページはnetkeibaの馬ID使い回しにより、shutuba.htmlと
    異なる馬名が返ってくることがあった。cross-checkの比較対象として使う。
    """
    html = fetch(f"https://race.netkeiba.com/race/shutuba_past.html?race_id={race_id}")
    soup = BeautifulSoup(html, "html.parser")
    names = {}
    for row in soup.select("tr.HorseList"):
        umaban_td = row.find("td", class_=re.compile(r"^Umaban\d+$"))
        name_td = row.find("td", class_="HorseInfo") or row.find("span", class_="HorseName")
        if umaban_td and name_td:
            names[umaban_td.get_text(strip=True)] = name_td.get_text(strip=True)
    return names


def audit(race_id: str, historical: bool = False) -> AuditResult:
    result = AuditResult(race_id=race_id)

    try:
        horses = fetch_shutuba_horses(race_id)
    except Exception as e:
        result.fail(f"出馬表取得失敗: {type(e).__name__} {e}")
        return result

    result.horse_count = len(horses)
    if result.horse_count == 0:
        result.fail("出馬表から馬が1頭も取れていない")
        return result

    # 欠損チェック: 馬名が空
    for uma, h in horses.items():
        if not h["name"]:
            result.fail(f"馬番{uma}の馬名が空")

    # 出走取消チェック
    scratched = [uma for uma, h in horses.items() if h["scratched"]]
    if scratched:
        result.issues.append(f"出走取消あり（予想から除外要）: 馬番{scratched}")
        # 取消は致命的エラーではないので fail にはしない。情報として記録するのみ。

    try:
        odds_data = fetch_odds_raw(race_id)
    except Exception as e:
        result.fail(f"オッズ取得失敗: {type(e).__name__} {e}")
        return result

    odds_map = odds_data.get("data", {}).get("odds", {}).get("1", {})
    odds_horse_count = len(odds_map)
    if odds_horse_count != result.horse_count:
        result.fail(f"出馬表の頭数({result.horse_count})とオッズの頭数({odds_horse_count})が不一致"
                     f"（取消・馬番ズレ・取得エラーの可能性）")

    # データ鮮度チェック（JST aware、ホストのタイムゾーンに依存しない。上記JST定義のコメント参照）
    dt_str = odds_data.get("data", {}).get("official_datetime")
    if dt_str:
        try:
            dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=JST)
            now_jst = datetime.now(JST)
            age = now_jst - dt
            age_min = age.total_seconds() / 60
            if age_min >= LIKELY_POST_RACE_MINUTES and not historical:
                result.fail(
                    f"オッズが{age_min:.0f}分前のデータ＝発走済みの可能性が高い。"
                    f"事後的な予想はしない（CLAUDE.mdの絶対ルール）。過去レースでの"
                    f"手順テスト・バックテスト目的なら--historicalを付けて再実行すること。"
                )
            elif age_min >= STALE_MINUTES:
                result.issues.append(f"オッズが古い可能性（official_datetime={dt_str}, "
                                       f"{age_min:.0f}分前）")
        except ValueError:
            if not historical:
                result.fail(f"official_datetimeの形式が想定外、鮮度を確認できない: {dt_str}")
            else:
                result.issues.append(f"official_datetimeの形式が想定外: {dt_str}")
    else:
        if not historical:
            result.fail("official_datetimeが取得できておらず、鮮度（発走済みでないか）を確認できない")
        else:
            result.issues.append("official_datetimeが取得できていない")

    # クロスチェック: shutuba_past.htmlとの馬名不一致（netkeibaの馬ID使い回し対策、2026-10-25実例）
    try:
        past_names = fetch_shutuba_past_names(race_id)
        mismatches = []
        for uma, h in horses.items():
            past_name = past_names.get(uma)
            if past_name and past_name != h["name"]:
                mismatches.append(f"馬番{uma}: shutuba={h['name']!r} / shutuba_past={past_name!r}")
        if mismatches:
            result.fail("複数ページで馬名が不一致（netkeibaの馬ID使い回しの疑い）: "
                        + "; ".join(mismatches))
    except Exception as e:
        result.issues.append(f"クロスチェック用のshutuba_past取得に失敗（監査は続行）: "
                               f"{type(e).__name__} {e}")

    return result


def log_audit_result(r: AuditResult, historical: bool = False) -> None:
    """hooks/enforce_procedure.py がcollection.md作成前のチェックに使う実行ログ。
    data/.audit_log.jsonl に1行JSONで追記する（git管理対象外、実行履歴のみ）。
    historicalフラグも記録する（2026-10-25、外部監査3回目で指摘: 過去レース手順テスト用の
    PASSログか本番用かを区別できないと、監査ログの読み手が誤解しうるため）。
    """
    log_path = Path(__file__).resolve().parent.parent / "data" / ".audit_log.jsonl"
    entry = {
        "race_id": r.race_id,
        "passed": r.passed,
        "horse_count": r.horse_count,
        "issues": r.issues,
        "historical": historical,
        "timestamp": datetime.now(JST).isoformat(timespec="seconds"),
    }
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    historical = "--historical" in sys.argv
    if not args:
        print("使い方: race_data_audit.py <race_id> [--historical]\n"
              "  --historical: 過去レースでの手順テスト・バックテスト目的であることを明示し、"
              "古いオッズによる発走済み判定FAILを警告扱いに下げる", file=sys.stderr)
        sys.exit(1)
    r = audit(args[0], historical=historical)
    status = "PASS" if r.passed else "FAIL"
    print(f"[{status}] race_id={r.race_id} 頭数={r.horse_count}")
    for issue in r.issues:
        print(f"  - {issue}")
    log_audit_result(r, historical=historical)
    sys.exit(0 if r.passed else 1)
