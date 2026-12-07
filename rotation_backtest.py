# -*- coding: utf-8 -*-
"""
美股板块轮动策略回测（动量因子）

思路一句话：
    每月末看过去 6 个月哪个行业板块涨得最猛，买入涨幅前 3 名、等权持有，
    下个月末再换一次。和"买入 SPY 一直拿着"比一比，看动量轮动到底赚不赚钱。

标的：11 只 SPDR 行业板块 ETF + 基准 SPY
成本假设：每次调仓，按实际换手（买卖权重变化合计）收 0.05% 成本
数据来源：yfinance（复权价，含分红再投资）；下载失败自动改用 Stooq 免费 CSV

运行：python rotation_backtest.py
输出：chart.png（净值曲线图）、终端打印指标对比表
"""

import io
import urllib.request

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

# ---------------- 基本设置 ----------------
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP",
           "XLI", "XLB", "XLU", "XLRE", "XLC"]   # 11 个行业板块
BENCHMARK = "SPY"                                # 基准：标普 500 ETF
START = "2014-06-01"                             # 多下一年数据，给动量窗口留预热期
LOOKBACK = 126                                   # 动量窗口：约 6 个月交易日
TOP_N = 3                                        # 每期持有涨幅前 3 名
COST_RATE = 0.0005                               # 单边交易成本 0.05%


# ---------------- 第一步：下载数据 ----------------
def load_prices():
    """优先用 yfinance 逐只下载复权收盘价（带重试）；仍缺数据再用 Stooq。"""
    tickers = SECTORS + [BENCHMARK]
    frames = {}
    try:
        import yfinance as yf
        import time
        for t in tickers:
            # 一只一只下，失败就等几秒重试，最多 3 次（批量下容易超时）
            for attempt in range(3):
                d = yf.download(t, start=START, auto_adjust=True,
                                progress=False)
                if not d.empty:
                    frames[t] = d["Close"].squeeze()
                    break
                time.sleep(5)
    except Exception as e:
        print(f"yfinance 出错（{e}）")
    missing = [t for t in tickers if t not in frames]
    if not missing:
        print("数据来源：yfinance（11 只板块 + SPY 全部下载成功）")
        return pd.DataFrame(frames)
    # 兜底：用 Stooq 的免费日线 CSV 补缺（注意：Stooq 是未复权价）
    print(f"yfinance 缺 {missing}，改用 Stooq 免费 CSV 补齐")
    for t in missing:
        url = f"https://stooq.com/q/d/l/?s={t.lower()}.us&i=d"
        raw = urllib.request.urlopen(url, timeout=30).read().decode()
        d = pd.read_csv(io.StringIO(raw), parse_dates=["Date"])
        frames[t] = d.set_index("Date")["Close"]
    return pd.DataFrame(frames)


# ---------------- 第二步：生成调仓计划 ----------------
def build_schedule(prices):
    """
    在每个月末收盘时，用过去 LOOKBACK 天的涨幅给板块排名，
    选出前 TOP_N 名等权持有（只有历史满 LOOKBACK 天的板块才参与排名，
    例如 XLC 2018 年才上市，之前自动缺席）。
    返回：{调仓日期: [选中的板块代码]}
    """
    # 每个板块过去 126 天的涨幅（这就是"动量因子"）
    momentum = prices[SECTORS].pct_change(LOOKBACK)
    # 找出所有月末交易日
    month_ends = prices.resample("ME").last().index
    trading_days = prices.index
    schedule = {}
    for me in month_ends:
        # 月末当天若非交易日，取之前最近的一个交易日
        pos = trading_days.searchsorted(me, side="right") - 1
        if pos < 0:
            continue
        day = trading_days[pos]
        mom = momentum.loc[day].dropna()          # 去掉历史不够长的板块
        if len(mom) < TOP_N:
            continue                              # 数据还不够，先不调仓
        schedule[day] = mom.nlargest(TOP_N).index.tolist()
    return schedule


# ---------------- 第三步：逐日模拟组合净值 ----------------
def run_backtest(prices, schedule):
    """
    逐日往前推：调仓日之间权重不变；调仓日换成新组合，
    并按换手扣一次交易成本。
    """
    daily_ret = prices.pct_change()              # 每只 ETF 的日收益率
    dates = [d for d in prices.index if d > min(schedule.keys())]
    weights = {}                                   # 当前持仓权重 {代码: 权重}
    nav = 1.0
    nav_series = {}
    for day in dates:
        # 今天有调仓安排 → 先换仓、扣成本
        if day in schedule:
            new_w = {t: 1.0 / TOP_N for t in schedule[day]}
            all_names = set(weights) | set(new_w)
            turnover = sum(abs(new_w.get(t, 0) - weights.get(t, 0))
                           for t in all_names)
            nav *= (1 - turnover * COST_RATE)      # 扣交易成本
            weights = new_w
        # 用今天的涨跌更新净值
        r = sum(w * daily_ret.at[day, t] for t, w in weights.items()
                if pd.notna(daily_ret.at[day, t]))
        nav *= (1 + r)
        nav_series[day] = nav
    return pd.Series(nav_series, name="策略")


# ---------------- 第四步：算指标 ----------------
def calc_metrics(nav, bench_nav):
    """从净值曲线算：年化收益、年化波动、夏普、最大回撤、月胜率。"""
    ret = nav.pct_change().dropna()
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    ann_ret = nav.iloc[-1] ** (1 / years) - 1
    ann_vol = ret.std() * np.sqrt(252)
    sharpe = ann_ret / ann_vol                     # 无风险利率按 0 简化
    drawdown = nav / nav.cummax() - 1
    max_dd = drawdown.min()
    monthly = nav.resample("ME").last().pct_change().dropna()
    win_rate = (monthly > 0).mean()                # 月胜率：赚钱月份占比
    bench_monthly = bench_nav.resample("ME").last().pct_change().dropna()
    beat_rate = (monthly > bench_monthly.reindex(monthly.index)).mean()
    return {
        "年化收益": ann_ret, "年化波动": ann_vol, "夏普比率": sharpe,
        "最大回撤": max_dd, "月胜率": win_rate, "跑赢基准月份占比": beat_rate,
        "期末净值": nav.iloc[-1],
    }


def main():
    prices = load_prices().dropna(how="all")
    prices = prices[prices[BENCHMARK].notna()]     # 以 SPY 的交易日为准
    print(f"数据覆盖：{prices.index[0].date()} ~ {prices.index[-1].date()}"
          f"（{len(prices)} 个交易日）")

    schedule = build_schedule(prices)
    strat_nav = run_backtest(prices, schedule)

    # 基准：同期买入持有 SPY，净值对齐到策略起始日
    bench = prices[BENCHMARK].reindex(strat_nav.index)
    bench_nav = (bench / bench.iloc[0]).rename("SPY买入持有")

    m1 = calc_metrics(strat_nav, bench_nav)
    m2 = calc_metrics(bench_nav, bench_nav)
    table = pd.DataFrame({"板块轮动策略": m1, "SPY买入持有": m2})
    print(f"\n回测区间：{strat_nav.index[0].date()} ~ {strat_nav.index[-1].date()}"
          f"，共调仓 {len(schedule)} 次")
    print(table.to_string(float_format=lambda x: f"{x:.4f}"))

    # 画图：两条净值曲线对比
    plt.figure(figsize=(10, 5))
    plt.plot(strat_nav.index, strat_nav.values, label="Sector Rotation (Top3 Momentum)")
    plt.plot(bench_nav.index, bench_nav.values, label="SPY Buy & Hold")
    plt.title("US Sector Rotation vs SPY (NAV, start = 1)")
    plt.xlabel("Date")
    plt.ylabel("NAV")
    plt.legend()
    plt.grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig("chart.png", dpi=150)
    print("\n净值图已保存：chart.png")


if __name__ == "__main__":
    main()
