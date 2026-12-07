-- 查询一：每只标的最新的原始收盘价，同时显示复权收盘价和实际日期。
WITH latest AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY date DESC) AS rn
    FROM prices
)
SELECT ticker, date, close, adj_close FROM latest WHERE rn = 1 ORDER BY ticker;

-- 查询二：最近 12 个完整日历月的月度收益，使用复权收盘价。
-- 先保留各月最后交易日，再计算相邻月份收益；缺少上月价格时收益为 NULL。
WITH month_rows AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY ticker, substr(date, 1, 7) ORDER BY date DESC
    ) AS rn FROM prices WHERE date < date('now', 'start of month')
), month_returns AS (
    SELECT ticker, date, adj_close / LAG(adj_close) OVER (
        PARTITION BY ticker ORDER BY date
    ) - 1.0 AS monthly_return
    FROM month_rows WHERE rn = 1
)
SELECT ticker, date, monthly_return FROM month_returns
WHERE date >= date('now', 'start of month', '-12 months') ORDER BY ticker, date;

-- 查询三：最近完整月末的 126 个交易日动量排名（不含基准 SPY）。
-- 对齐原脚本 main 的 SPY 交易日、pct_change(126) 默认前向填充和 SECTORS 并列顺序。
-- 必须先在全部交易日上计算 LAG，再筛选月末，不能先筛月末再 LAG。
-- 若数据库尚未覆盖上一个完整月份，返回空表，避免把陈旧月份当成最新月末。
-- MOMENTUM_QUERY
WITH sectors(ticker, sector_order) AS (
    VALUES ('XLK', 1), ('XLF', 2), ('XLE', 3), ('XLV', 4), ('XLY', 5),
           ('XLP', 6), ('XLI', 7), ('XLB', 8), ('XLU', 9), ('XLRE', 10), ('XLC', 11)
), calendar AS (
    SELECT date FROM prices WHERE ticker = 'SPY'
), filled_dates AS (
    SELECT s.ticker, s.sector_order, c.date,
           MAX(p.date) OVER (PARTITION BY s.ticker ORDER BY c.date
               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS price_date
    FROM sectors s CROSS JOIN calendar c
    LEFT JOIN prices p ON p.ticker = s.ticker AND p.date = c.date
), daily AS (
    SELECT f.ticker, f.sector_order, f.date, p.adj_close
    FROM filled_dates f LEFT JOIN prices p ON p.ticker=f.ticker AND p.date=f.price_date
), momentum AS (
    SELECT *, adj_close / LAG(adj_close, 126) OVER (
        PARTITION BY ticker ORDER BY date
    ) - 1.0 AS momentum_126 FROM daily
), month_end AS (
    SELECT MAX(date) AS date FROM calendar
    WHERE date >= date('now', 'start of month', '-1 month')
      AND date < date('now', 'start of month')
)
SELECT ROW_NUMBER() OVER (ORDER BY momentum_126 DESC, sector_order) AS rank,
       ticker, date, momentum_126
FROM momentum WHERE date = (SELECT date FROM month_end) AND momentum_126 IS NOT NULL
ORDER BY rank;
