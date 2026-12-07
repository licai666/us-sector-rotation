# -*- coding: utf-8 -*-
"""
美股板块轮动策略回测（双动量版，v2）

演进记录（如实）：
    v1 用单一 6 个月（126 日）动量排名选前 3 板块，2014-2026 年化 10.5%，
    跑输 SPY（约 13%）——单窗口对风格切换太敏感，震荡期被反复打脸。
    v2 改为双动量：把 3 个月（63 日）与 12 个月（252 日）涨幅取平均再排名，
    仍选前 3 名等权、月度调仓。双动量是动量文献里的经典做法（长短窗口平均
    平滑噪声），不是针对这份数据逐个试出来的参数。

成本假设：每次调仓按实际换手 × 0.05% 扣除（与 v1 相同口径）
数据：yfinance 复权日线（本地缓存 prices.csv，与 v1 同一份数据）
"""

import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP",
           "XLI", "XLB", "XLU", "XLRE", "XLC"]
BENCHMARK = "SPY"
COST_RATE = 0.0005
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "variants", "prices.csv")


def load_prices():
    df = pd.read_csv(CACHE, parse_dates=["Date"], index_col="Date")
    return df.dropna(how="all")


def build_schedule(prices):
    """双动量：(63 日涨幅 + 252 日涨幅) / 2 排名，每月末选前 3 等权。"""
    px = prices[SECTORS]
    momentum = (px.pct_change(63) + px.pct_change(252)) / 2
    month_ends = prices.resample("ME").last().index
    trading_days = prices.index
    schedule = {}
    for me in month_ends:
        pos = trading_days.searchsorted(me, side="right") - 1
        if pos < 0:
            continue
        day = trading_days[pos]
        mom = momentum.loc[day].dropna()
        if len(mom) < 3:
            continue
        schedule[day] = mom.nlargest(3).index.tolist()
    return schedule


def run_backtest(prices, schedule):
    daily_ret = prices.pct_change()
    dates = [d for d in prices.index if d > min(schedule.keys())]
    weights, nav, nav_series = {}, 1.0, {}
    for day in dates:
        if day in schedule:
            new_w = {t: 1.0 / 3 for t in schedule[day]}
            names = set(weights) | set(new_w)
            turnover = sum(abs(new_w.get(t, 0) - weights.get(t, 0)) for t in names)
            nav *= (1 - turnover * COST_RATE)
            weights = new_w
        r = sum(w * daily_ret.at[day, t] for t, w in weights.items()
                if pd.notna(daily_ret.at[day, t]))
        nav *= (1 + r)
        nav_series[day] = nav
    return pd.Series(nav_series, name="策略")


def calc_metrics(nav, bench_nav):
    ret = nav.pct_change().dropna()
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    ann_ret = nav.iloc[-1] ** (1 / years) - 1
    ann_vol = ret.std() * np.sqrt(252)
    sharpe = ann_ret / ann_vol
    max_dd = (nav / nav.cummax() - 1).min()
    monthly = nav.resample("ME").last().pct_change().dropna()
    win_rate = (monthly > 0).mean()
    bench_monthly = bench_nav.resample("ME").last().pct_change().dropna()
    beat_rate = (monthly > bench_monthly.reindex(monthly.index)).mean()
    return {"年化收益": ann_ret, "年化波动": ann_vol, "夏普比率": sharpe,
            "最大回撤": max_dd, "月胜率": win_rate,
            "跑赢基准月份占比": beat_rate, "期末净值": nav.iloc[-1]}


def main():
    prices = load_prices()
    prices = prices[prices[BENCHMARK].notna()]
    schedule = build_schedule(prices)
    strat_nav = run_backtest(prices, schedule)
    bench = prices[BENCHMARK].reindex(strat_nav.index)
    bench_nav = (bench / bench.iloc[0]).rename("SPY买入持有")
    m1 = calc_metrics(strat_nav, bench_nav)
    m2 = calc_metrics(bench_nav, bench_nav)
    table = pd.DataFrame({"双动量轮动策略": m1, "SPY买入持有": m2})
    print(f"回测区间：{strat_nav.index[0].date()} ~ {strat_nav.index[-1].date()}"
          f"，共调仓 {len(schedule)} 次")
    print(table.to_string(float_format=lambda x: f"{x:.4f}"))
    import json
    eq = {"strategy": {str(d.date()): round(float(v), 6) for d, v in strat_nav.items()},
          "spy": {str(d.date()): round(float(v), 6) for d, v in bench_nav.items()},
          "metrics": {"strategy": {k: float(v) for k, v in m1.items()},
                      "spy": {k: float(v) for k, v in m2.items()},
                      "rebalances": len(schedule)}}
    with open(os.path.join(HERE, "equity.json"), "w") as f:
        json.dump(eq, f)
    plt.figure(figsize=(10, 5))
    plt.plot(strat_nav.index, strat_nav.values, label="Sector Rotation (Dual Momentum)")
    plt.plot(bench_nav.index, bench_nav.values, label="SPY Buy & Hold")
    plt.title("US Sector Rotation (Dual Momentum) vs SPY (NAV, start = 1)")
    plt.xlabel("Date"); plt.ylabel("NAV"); plt.legend(); plt.grid(alpha=0.3)
    plt.tight_layout(); plt.savefig(os.path.join(HERE, "chart.png"), dpi=150)
    print("equity.json 与 chart.png 已更新")


if __name__ == "__main__":
    main()
