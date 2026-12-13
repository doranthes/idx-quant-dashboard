# src/backtest_engine.py
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from src.screener_engine import compute_atr_matrix


def compute_swing_signals(
    matrices: Dict[str, pd.DataFrame],
    params: Dict,
    benchmark_series: Optional[pd.Series] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Menghitung sinyal Swing (MA-20 + Volume + MA-50 + Regime IHSG + ATR Filter)
    secara vectorized dan 100% bebas look-ahead bias.
    """
    close = matrices["close"]
    open_p = matrices["open"]
    volume = matrices["volume"]

    ma_window = params.get("ma_window", 20)
    vol_window = params.get("vol_window", 20)
    min_dist = params.get("min_dist_ma_pct", -0.02)
    max_dist = params.get("max_dist_ma_pct", 0.05)
    min_vol_ratio = params.get("min_vol_ratio", 1.2)
    require_green = params.get("require_green_candle", True)
    require_ma50 = params.get("require_above_ma50", True)
    require_ihsg = params.get("require_ihsg_uptrend", True)
    atr_window = params.get("atr_window", 14)
    max_atr_pct = params.get("max_atr_pct", None)  # Opsional, misal 0.05 (5%)

    ma20 = close.rolling(window=ma_window, min_periods=ma_window).mean()
    ma50 = close.rolling(window=50, min_periods=50).mean()
    dist_ma20 = (close / ma20) - 1.0

    avg_vol20 = volume.rolling(window=vol_window, min_periods=vol_window).mean()
    vol_ratio = volume / avg_vol20.replace(0, np.nan)
    is_green = close > open_p

    atr_dict = compute_atr_matrix(matrices, atr_window=atr_window)
    atr = atr_dict["atr"]
    atr_pct = atr_dict["atr_pct"]

    signal = (
        (dist_ma20 >= min_dist)
        & (dist_ma20 <= max_dist)
        & (vol_ratio >= min_vol_ratio)
    )
    if require_green:
        signal = signal & is_green
    if require_ma50:
        signal = signal & (close > ma50)
    if max_atr_pct is not None and max_atr_pct > 0:
        signal = signal & (atr_pct <= max_atr_pct)

    # Filter Regime Pasar IHSG (^JKSE > MA-50)
    if require_ihsg and benchmark_series is not None and not benchmark_series.empty:
        bench_aligned = benchmark_series.reindex(close.index).ffill()
        bench_ma50 = bench_aligned.rolling(window=50, min_periods=50).mean()
        ihsg_healthy = (bench_aligned > bench_ma50).fillna(False)
        signal = signal.mul(ihsg_healthy, axis=0)

    return {
        "vol_ratio": vol_ratio,
        "atr": atr,
        "atr_pct": atr_pct,
        "swing_signal": signal.fillna(False),
    }


def run_swing_backtest(
    matrices: Dict[str, pd.DataFrame],
    params: Dict,
    benchmark_series: Optional[pd.Series] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Mesin simulasi Swing Trading BEI (mendukung v2 Fixed SL dan v3 ATR Dynamic SL).
    Aturan ketat:
    1. Sinyal hari T dieksekusi di Open hari T+1 (no look-ahead bias).
    2. Nilai ATR pada mode v3 diambil dari penutupan hari T (hari sinyal).
    3. Biaya transaksi BEI: beli 0.15%, jual 0.25%.
    4. Prioritas exit konservatif: Stop-Loss -> Take-Profit -> Time-Stop.
    """
    initial_capital = float(params.get("initial_capital", 100_000_000))
    max_positions = int(params.get("max_positions", 5))
    buy_fee = float(params.get("buy_fee_pct", 0.0015))
    sell_fee = float(params.get("sell_fee_pct", 0.0025))

    sl_mode = params.get("sl_mode", "fixed")  # "fixed" (v2) atau "atr" (v3)
    tp_pct = float(params.get("take_profit_pct", 0.10))
    sl_pct = float(params.get("stop_loss_pct", 0.05))
    atr_sl_mult = float(params.get("atr_sl_mult", 2.0))
    atr_tp_mult = float(params.get("atr_tp_mult", 4.0))
    max_hold = int(params.get("max_holding_days", 15))

    indicators = compute_swing_signals(matrices, params, benchmark_series=benchmark_series)
    signals = indicators["swing_signal"]
    vol_ratio = indicators["vol_ratio"]
    atr_mat = indicators["atr"]

    open_p = matrices["open"]
    high_p = matrices["high"]
    low_p = matrices["low"]
    close_p = matrices["close"]
    dates = close_p.index

    cash = initial_capital
    positions: Dict[str, Dict] = {}
    equity_records = []
    trade_logs = []

    for i, date in enumerate(dates):
        # 1. ENTRY: Eksekusi sinyal dari hari T-1 pada harga Open hari T
        if i > 0:
            prev_date = dates[i - 1]
            prev_sigs = signals.loc[prev_date]
            candidates = prev_sigs[prev_sigs].index.tolist()

            if candidates and len(positions) < max_positions:
                # Urutkan kandidat berdasarkan lonjakan volume tertinggi di hari sinyal
                cand_vols = vol_ratio.loc[prev_date, candidates].dropna()
                sorted_cands = cand_vols.sort_values(ascending=False).index.tolist()

                for ticker in sorted_cands:
                    if len(positions) >= max_positions:
                        break
                    if ticker in positions:
                        continue

                    entry_px = open_p.loc[date, ticker]
                    if pd.isna(entry_px) or entry_px <= 0:
                        continue

                    # Hitung batas SL & TP
                    if sl_mode == "atr":
                        prev_atr = atr_mat.loc[prev_date, ticker]
                        if pd.isna(prev_atr) or prev_atr <= 0:
                            continue
                        sl_price = max(entry_px - (atr_sl_mult * prev_atr), 1.0)
                        tp_price = entry_px + (atr_tp_mult * prev_atr)
                    else:
                        sl_price = entry_px * (1.0 - sl_pct)
                        tp_price = entry_px * (1.0 + tp_pct)

                    # Alokasi modal per slot
                    open_slots = max_positions - len(positions)
                    slot_budget = cash / open_slots
                    if slot_budget <= 0:
                        break

                    # Potong fee beli 0.15%
                    investable = slot_budget / (1.0 + buy_fee)
                    shares = investable / entry_px
                    cost = shares * entry_px * (1.0 + buy_fee)
                    cash -= cost

                    positions[ticker] = {
                        "entry_date": date,
                        "entry_price": float(entry_px),
                        "shares": float(shares),
                        "cost_basis": float(cost),
                        "sl_price": float(sl_price),
                        "tp_price": float(tp_price),
                        "days_held": 0,
                    }

        # 2. EXIT: Cek posisi aktif (prioritas konservatif: SL -> TP -> Time-Stop)
        closed_tickers = []
        for ticker, pos in positions.items():
            pos["days_held"] += 1
            o = open_p.loc[date, ticker]
            h = high_p.loc[date, ticker]
            l = low_p.loc[date, ticker]
            c = close_p.loc[date, ticker]

            if pd.isna(c) or pd.isna(l) or pd.isna(h):
                continue

            exit_reason = None
            exit_px = None

            # Cek Stop-Loss dulu
            if o <= pos["sl_price"]:
                exit_reason = "STOP_LOSS"
                exit_px = float(o)
            elif l <= pos["sl_price"]:
                exit_reason = "STOP_LOSS"
                exit_px = pos["sl_price"]
            # Cek Take-Profit
            elif o >= pos["tp_price"]:
                exit_reason = "TAKE_PROFIT"
                exit_px = float(o)
            elif h >= pos["tp_price"]:
                exit_reason = "TAKE_PROFIT"
                exit_px = pos["tp_price"]
            # Cek Time-Stop
            elif pos["days_held"] >= max_hold:
                exit_reason = "TIME_STOP"
                exit_px = float(c)

            if exit_reason is not None:
                gross_proceeds = pos["shares"] * exit_px
                net_proceeds = gross_proceeds * (1.0 - sell_fee)
                cash += net_proceeds

                net_pnl = net_proceeds - pos["cost_basis"]
                net_ret_pct = (net_pnl / pos["cost_basis"]) * 100.0

                trade_logs.append({
                    "ticker": ticker,
                    "entry_date": pos["entry_date"],
                    "entry_price": round(pos["entry_price"], 2),
                    "sl_price": round(pos["sl_price"], 2),
                    "tp_price": round(pos["tp_price"], 2),
                    "exit_date": date,
                    "exit_price": round(exit_px, 2),
                    "days_held": pos["days_held"],
                    "exit_reason": exit_reason,
                    "net_pnl": round(net_pnl, 2),
                    "net_return_pct": round(net_ret_pct, 2),
                })
                closed_tickers.append(ticker)

        for t in closed_tickers:
            del positions[t]

        # 3. MARK-TO-MARKET HARIAN
        market_val = 0.0
        for ticker, pos in positions.items():
            px = close_p.loc[date, ticker]
            if pd.isna(px):
                px = pos["entry_price"]
            market_val += pos["shares"] * float(px)

        equity_records.append({
            "trade_date": date,
            "cash": cash,
            "market_value": market_val,
            "total_equity": cash + market_val,
            "active_positions": len(positions),
        })

    equity_df = pd.DataFrame(equity_records).set_index("trade_date")
    trades_df = pd.DataFrame(trade_logs)
    return equity_df, trades_df


def compute_performance_metrics(
    equity_df: pd.DataFrame,
    trades_df: pd.DataFrame,
    benchmark_series: pd.Series,
    risk_free_rate: float = 0.06,
) -> Dict[str, float]:
    """Menghitung metrik rapor kuantitatif lengkap dibandingkan dengan IHSG (^JKSE)."""
    eq = equity_df["total_equity"]
    start_eq = eq.iloc[0]
    end_eq = eq.iloc[-1]
    total_return = (end_eq / start_eq) - 1.0

    n_days = len(eq)
    years = max(n_days / 252.0, 1e-6)
    cagr = (end_eq / start_eq) ** (1.0 / years) - 1.0

    daily_ret = eq.pct_change().dropna()
    ann_vol = float(daily_ret.std() * np.sqrt(252)) if len(daily_ret) > 1 else 0.0
    sharpe = (cagr - risk_free_rate) / ann_vol if ann_vol > 0 else 0.0

    running_max = eq.cummax()
    drawdown = (eq / running_max) - 1.0
    max_dd = float(drawdown.min())
    calmar = cagr / abs(max_dd) if max_dd < 0 else 0.0

    # Benchmark alignment
    bench_aligned = benchmark_series.reindex(eq.index).ffill().bfill()
    bench_ret_total = (bench_aligned.iloc[-1] / bench_aligned.iloc[0]) - 1.0
    bench_cagr = (bench_aligned.iloc[-1] / bench_aligned.iloc[0]) ** (1.0 / years) - 1.0
    bench_dd = float(((bench_aligned / bench_aligned.cummax()) - 1.0).min())

    bench_daily = bench_aligned.pct_change().dropna()
    common_idx = daily_ret.index.intersection(bench_daily.index)
    if len(common_idx) > 2 and bench_daily.loc[common_idx].var() > 0:
        cov = np.cov(daily_ret.loc[common_idx], bench_daily.loc[common_idx])[0, 1]
        beta = float(cov / bench_daily.loc[common_idx].var())
    else:
        beta = 0.0

    # Trade stats
    total_trades = len(trades_df)
    if total_trades > 0:
        wins = trades_df[trades_df["net_pnl"] > 0]
        losses = trades_df[trades_df["net_pnl"] <= 0]
        win_rate = len(wins) / total_trades
        gross_profit = float(wins["net_pnl"].sum())
        gross_loss = abs(float(losses["net_pnl"].sum()))
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")
        avg_hold = float(trades_df["days_held"].mean())
    else:
        win_rate = 0.0
        profit_factor = 0.0
        avg_hold = 0.0

    return {
        "final_equity": float(end_eq),
        "total_return_pct": total_return * 100.0,
        "cagr_pct": cagr * 100.0,
        "max_drawdown_pct": max_dd * 100.0,
        "ann_volatility_pct": ann_vol * 100.0,
        "sharpe_ratio": sharpe,
        "calmar_ratio": calmar,
        "beta": beta,
        "bench_total_return_pct": bench_ret_total * 100.0,
        "bench_cagr_pct": bench_cagr * 100.0,
        "bench_max_drawdown_pct": bench_dd * 100.0,
        "total_trades": total_trades,
        "win_rate_pct": win_rate * 100.0,
        "profit_factor": profit_factor,
        "avg_holding_days": avg_hold,
    }