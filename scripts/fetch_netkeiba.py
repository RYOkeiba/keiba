#!/usr/bin/env python3
"""netkeibaページを正しいエンコーディングで取得する共通関数。

発見(2026-10-25): db.netkeiba.com は WebFetch ツールだと文字化けして読めないが、
直接urllibで取得し EUC-JP でdecodeすれば文字化けしない。race.netkeiba.com系はUTF-8。

運用ルール: netkeibaへのアクセスは2秒以上間隔をあける（handover/ALL.md §4）。
"""
import re
import time
import urllib.request

MIN_INTERVAL_SEC = 2.0
_last_fetch = 0.0

ENCODING_BY_HOST = {
    "db.netkeiba.com": "utf-8",  # 2026-11-14訂正: euc-jpは誤り(サイト側がutf-8に移行済み)。
    # errors="replace"のため文字化けのまま気づかれず収集され続けていた(武蔵野S収集時に発見)。
    "race.netkeiba.com": "utf-8",
    "jra.go.jp": "utf-8",  # 2026-10-25 許可リスト反映・動作確認済み
    "gkeiba51.com": "utf-8",  # 2026-10-25 許可リスト反映・動作確認済み(粗品氏予想の取得元)
    "youtube.com": "utf-8",  # 2026-10-25 *.youtube.com化で解決・動作確認済み
    "jbis.or.jp": "utf-8",  # 2026-10-25 *.jbis.or.jp化で解決・動作確認済み(血統データ)
}


def _wait_rate_limit():
    global _last_fetch
    elapsed = time.monotonic() - _last_fetch
    if elapsed < MIN_INTERVAL_SEC:
        time.sleep(MIN_INTERVAL_SEC - elapsed)
    _last_fetch = time.monotonic()


def fetch(url: str) -> str:
    """URLを取得し、ホストに応じた正しいエンコーディングでdecodeして返す。"""
    _wait_rate_limit()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
    for host, enc in ENCODING_BY_HOST.items():
        if host in url:
            return raw.decode(enc, errors="replace")
    # 未知のホストは候補を順に試す
    for enc in ("utf-8", "euc-jp", "shift_jis"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_jockey_ids(shutuba_html: str) -> list[tuple[str, str]]:
    """出馬表HTMLから (jockey_id, 騎手名) のリストを抽出する。"""
    return re.findall(r'jockey/result/recent/(\d+)/"[^>]*>([^<]+)<', shutuba_html)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("使い方: fetch_netkeiba.py <URL>", file=sys.stderr)
        sys.exit(1)
    print(fetch(sys.argv[1]))
