# US Sector Rotation Backtest & Database

美股行业板块动量轮动策略回测 + 配套 SQLite 行情数据库。

## 策略与结果（2014–2026，11 只 SPDR 板块 ETF vs SPY）

| 指标 | 轮动策略 | SPY |
|---|---|---|
| 年化收益 | 10.53% | 13.03% |
| 期末净值 | 3.33 | 4.35 |
| 最大回撤 | -28.6% | -33.7% |
| 夏普比率 | 0.61 | 0.74 |

调仓 145 次。策略收益跑输基准，但回撤更浅。结果详见 results.md。

## 数据库

sector_db.py 建 SQLite 数据库：36,366 行日线、零重复；queries.sql 的动量排名与 pandas 计算逐项一致。说明见 DB_README.md。

## 复刻验证

同一策略另用 Backtrader 复刻一遍：年化 10.34%，145 次调仓选股逐次一致，差异来自调仓时点口径。

## 文件

- rotation_backtest.py — 回测主程序
- sector_db.py — 数据库构建
- queries.sql — SQL 动量查询
- results.md / DB_README.md — 结果与数据库说明

数据为公开市场行情。本项目为个人研究项目，开发过程有 AI 工具协作，策略与结论由本人核验。
