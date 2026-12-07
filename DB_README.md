# 板块日线数据库

本目录的 `sector_db.py` 维护 `sectors.db`，不修改 `rotation_backtest.py`。
标的为 XLK、XLF、XLE、XLV、XLY、XLP、XLI、XLB、XLU、XLRE、XLC 和 SPY。
请求起点为 2014-06-01；新成立 ETF 从来源实际提供的首日开始，不补造上市前行情。
以美东当天为排他上界，保守排除当天日线。

## 环境和命令

使用本目录现有虚拟环境（Python 3、pandas、yfinance），无需账号或 API key：

```sh
.venv/bin/python -m pip install pandas yfinance
.venv/bin/python sector_db.py init
.venv/bin/python sector_db.py update
.venv/bin/python sector_db.py check
sqlite3 -header -column sectors.db < queries.sql
.venv/bin/python verify_db.py
```

`init` 逐只请求完整历史；yfinance 每只最多尝试三次，失败才用 Stooq。
主键配合 `INSERT OR IGNORE` 保留已有记录，重复初始化不会生成重复行。
`update` 从每只标的库内最大日期的次日开始请求，不重新下载已有区间；没有新日期时记录 `no_new_dates`。
`check` 列出每只标的的行数、起止日期、重复数；缺数据或重复时返回非零退出码。
网络失败会打印实际错误、记录 `failed` 并返回非零，保留已成功写入的其他标的。
yfinance 的本地缓存保存在本目录 `.yf-cache/`。

## 表结构和数据口径

```sql
CREATE TABLE prices (
    ticker TEXT, date TEXT, open REAL, high REAL, low REAL,
    close REAL, adj_close REAL, volume INTEGER,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE update_log (
    run_at TEXT, ticker TEXT, rows_added INTEGER, source TEXT
);
```

`date` 是 `YYYY-MM-DD`，`run_at` 是 UTC 时间。
`update_log` 每轮每只记录实际新增行数及来源：`yfinance`、`stooq`、`failed` 或 `no_new_dates`。
yfinance 使用 `auto_adjust=False`：OHLC 为其原始价格字段，`adj_close` 为独立复权收盘价。
Stooq 无独立复权列时将来源 Close 存入 `adj_close`，与原回测兜底口径一致；不声称它具有 yfinance 的分红复权口径。
不填充数据库中的缺失日线，不伪造 OHLC、成交量或复权因子。
增量模式不会修订历史复权值；未来除息、拆股或来源修订可能需要另行刷新历史，本次验收使用同轮完整下载数据。

## 查询和动量自查

`queries.sql` 按顺序输出：最新收盘价及复权价、最近 12 个完整月份的月收益、最近完整月末的 126 交易日动量排名。
排名不含 SPY，以 SPY 交易日对齐，缺失价格前向填充；先在全部日线上用 `LAG(...,126)`，再选月末。
并列按原脚本 SECTORS 顺序；若上个完整月没有数据则返回空表。

`verify_db.py` 运行真实 `init` 和 `check`，执行三段 SQL，然后将数据库复权价 pivot 成宽表，
按 SPY 交易日筛选，用 `prices[SECTORS].ffill().pct_change(126, fill_method=None)` 重现原脚本的动量口径，
在同一最近月末调用 `nlargest(3)`，核对 SQL 前三名。
之后连续运行两次真实 `update`，比较两次更新后的行数，核实原回测文件 SHA-256 未改变。
全部通过返回 0，否则返回 1；完整标准输出和错误追加到 `db_demo_output.txt`，旧失败记录保留。

## 以后如何让回测读取数据库

后续可将 `load_prices()` 的下载部分替换为以下读取代码，并保留原 `main()` 的 SPY 交易日筛选和策略逻辑。
本次只提供说明，没有修改回测脚本。

```python
import sqlite3
from pathlib import Path

with sqlite3.connect(Path(__file__).resolve().parent / "sectors.db") as conn:
    data = pd.read_sql_query(
        "SELECT ticker, date, adj_close FROM prices ORDER BY date", conn,
        parse_dates=["date"],
    )
prices = data.pivot(index="date", columns="ticker", values="adj_close")
prices = prices.reindex(columns=SECTORS + [BENCHMARK])
return prices
```

## 实际验收

2026-12-01 UTC 实际运行 `.venv/bin/python verify_db.py`，退出码 0，全部验收 PASS。
本次环境：Python 3.9.6、pandas 2.3.3、yfinance 1.2.0。
全部 12 只由 yfinance 下载成功，无 Stooq 混用；XLI、XLC 的临时连接错误和恢复过程均保留在日志中。
`db_demo_output.txt` 末尾是本轮成功结果，前面的旧失败记录不代表当前数据库状态。

- [x] `sectors.db` 存在，`prices` 共 36,366 行，12 只标的齐全，最新日期均为 2026-11-30。
- [x] `check` 退出码 0，每只重复数为 0；额外执行 SQLite `integrity_check` 返回 `ok`。
- [x] 最近完整月末 2026-11-30，SQL 与 pandas 的前三名均为 XLV、XLP、XLF。
- [x] 连续两次 `update` 退出码均为 0；初始化及两次更新后行数为 36,366 → 36,366 → 36,366。

补充：4 项现有离线逻辑测试通过；`rotation_backtest.py` SHA-256 保持为
`ef274dedde5aae55f69166649c3a1f049b4e7e3a184d04a5eeda08c1e0f9bdda`。
XLRE 实际历史起点 2015-10-08（2,802 行），XLC 为 2018-06-19（2,124 行），其余每只 3,144 行，起于 2014-06-02。
两次更新均因已经覆盖所有截止日前数据而记录 `no_new_dates`；本轮证明重复运行幂等，未将其描述为新增交易日写入的现场验证。
