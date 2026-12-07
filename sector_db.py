# -*- coding: utf-8 -*-
"""美股板块数据库：逐只下载、增量维护和数据自检。"""

import argparse
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
import sqlite3
import time
import urllib.request

import pandas as pd

# ---------------- 基本设置 ----------------
ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "sectors.db"
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP",
           "XLI", "XLB", "XLU", "XLRE", "XLC"]
TICKERS = SECTORS + ["SPY"]
START = "2014-06-01"
COLUMNS = ["open", "high", "low", "close", "adj_close", "volume"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    ticker TEXT, date TEXT, open REAL, high REAL, low REAL,
    close REAL, adj_close REAL, volume INTEGER, PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS update_log (
    run_at TEXT, ticker TEXT, rows_added INTEGER, source TEXT
);
"""


def normalize(frame, start, end, stooq=False):
    """统一字段；排除今天尚未收盘的日线、重复日期和无效价格。"""
    if frame.empty:
        return pd.DataFrame(columns=COLUMNS)
    frame = frame.copy()
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)
    frame.columns = [str(c).lower().replace(" ", "_") for c in frame.columns]
    frame.index = pd.to_datetime(frame.index).tz_localize(None).normalize()
    frame = frame.loc[(frame.index >= start) & (frame.index < end)]
    if stooq:
        # 与原脚本的兜底口径一致：无独立复权列时使用来源 Close，不伪造复权因子。
        frame["adj_close"] = frame["close"]
    frame = frame[COLUMNS].apply(pd.to_numeric, errors="coerce")
    frame = frame.dropna().sort_index()
    frame = frame.loc[~frame.index.duplicated(keep="last")]
    frame = frame.loc[(frame[COLUMNS[:5]] > 0).all(axis=1) & (frame.volume >= 0)]
    return frame


def download(ticker, start, end):
    """yfinance 逐只尝试三次；仍失败则下载 Stooq 指定日期区间。"""
    try:
        import yfinance as yf
        # 避免 yfinance 默认把时区和 cookie 缓存写到项目目录之外。
        yf.set_tz_cache_location(str(ROOT / ".yf-cache"))
    except ImportError as exc:
        yf = None
        print(f"{ticker}: yfinance 不可用：{exc}", flush=True)
    if yf is not None:
        for attempt in range(1, 4):
            try:
                data = yf.download(ticker, start=start, end=end, auto_adjust=False,
                                   progress=False, threads=False, timeout=30)
                frame = normalize(data, start, end)
                if not frame.empty:
                    return frame, "yfinance"
                raise ValueError("没有有效日线（可能尚无新交易日）")
            except Exception as exc:
                print(f"{ticker}: yfinance 第 {attempt}/3 次失败：{exc}", flush=True)
                if attempt < 3:
                    time.sleep(5)
    url = (f"https://stooq.com/q/d/l/?s={ticker.lower()}.us&i=d"
           f"&d1={start.replace('-', '')}&d2={(date.fromisoformat(end) - timedelta(days=1)):%Y%m%d}")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8-sig")
        frame = normalize(pd.read_csv(io.StringIO(raw), index_col="Date"),
                          start, end, stooq=True)
        if frame.empty:
            raise ValueError("没有有效日线（可能尚无新交易日）")
        return frame, "stooq"
    except Exception as exc:
        print(f"{ticker}: Stooq 失败：{exc}", flush=True)
        return pd.DataFrame(columns=COLUMNS), "failed"


def refresh(incremental):
    """每只独立提交，失败保留旧数据；主键保证重复执行不会重复写入。"""
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # 使用美东日期作排他上界，只写入已结束的交易日。
    from zoneinfo import ZoneInfo
    end = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    failed = []
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA)
        for ticker in TICKERS:
            latest = conn.execute("SELECT MAX(date) FROM prices WHERE ticker=?", (ticker,)).fetchone()[0]
            start = ((date.fromisoformat(latest) + timedelta(days=1)).isoformat()
                     if incremental and latest else START)
            source = "no_new_dates"
            rows = []
            if start < end:
                frame, source = download(ticker, start, end)
                rows = [(ticker, day.strftime("%Y-%m-%d"),
                         *[float(row[c]) for c in COLUMNS[:5]], int(row.volume))
                        for day, row in frame.iterrows()]
                if source == "failed":
                    failed.append(ticker)
            before = conn.total_changes
            conn.executemany("INSERT OR IGNORE INTO prices VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
            added = conn.total_changes - before
            conn.execute("INSERT INTO update_log VALUES (?, ?, ?, ?)",
                         (run_at, ticker, added, source))
            conn.commit()
            print(f"{ticker}: 请求 [{start}, {end})，新增 {added} 行，来源 {source}", flush=True)
        total = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    print(f"总行数：{total}；下载失败：{failed or '无'}", flush=True)
    return 1 if failed else 0


def check():
    """检查每只预期标的的数量、日期覆盖和重复键；异常时返回非零。"""
    if not DB_PATH.exists():
        print("检查失败：sectors.db 不存在")
        return 1
    bad = False
    with sqlite3.connect(DB_PATH) as conn:
        print("ticker  rows  start       end         duplicates")
        for ticker in TICKERS:
            count, first, last = conn.execute(
                "SELECT COUNT(*), MIN(date), MAX(date) FROM prices WHERE ticker=?", (ticker,)).fetchone()
            duplicates = conn.execute("""SELECT COALESCE(SUM(n-1),0) FROM (
                SELECT COUNT(*) n FROM prices WHERE ticker=? GROUP BY date HAVING COUNT(*)>1
            )""", (ticker,)).fetchone()[0]
            print(f"{ticker:6} {count:5} {str(first):10} {str(last):10} {duplicates:5}")
            bad |= count == 0 or duplicates != 0
        total = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    print(f"总行数：{total}；检查{'失败' if bad else '通过'}")
    return int(bad)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "update", "check"])
    args = parser.parse_args()
    try:
        return check() if args.command == "check" else refresh(args.command == "update")
    except Exception as exc:
        print(f"执行失败：{type(exc).__name__}: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
