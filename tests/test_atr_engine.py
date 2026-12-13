# tests/test_atr_engine.py
import numpy as np
import pandas as pd
import pytest

from src.backtest_engine import run_swing_backtest
from src.screener_engine import compute_atr_matrix


def _make_synthetic_matrices(n_days: int = 80, daily_range_pct: float = 0.02):
    """Membuat data OHLCV sintetis dengan tren naik sehat dan rentang harian terkontrol."""
    dates = pd.bdate_range("2025-01-01", periods=n_days)
    # Harga naik pelan agar Close > MA-20 & Close > MA-50
    base = np.linspace(1000.0, 1200.0, n_days)
    open_p = base * 0.995
    close_p = base
    high_p = base * (1.0 + daily_range_pct / 2.0)
    low_p = base * (1.0 - daily_range_pct / 2.0)
    volume = np.full(n_days, 1_000_000.0)
    # Pemicu lonjakan volume di hari ke-60
    volume[60] = 3_000_000.0

    def _df(arr):
        return pd.DataFrame({"TEST.JK": arr}, index=dates)

    return {
        "open": _df(open_p),
        "high": _df(high_p),
        "low": _df(low_p),
        "close": _df(close_p),
        "adj_close": _df(close_p),
        "volume": _df(volume),
    }


def test_atr_calculation_accuracy():
    """Memastikan True Range dan ATR 14 hari terhitung eksak."""
    dates = pd.bdate_range("2025-01-01", periods=20)
    # Harga datar di 1000, High=1020, Low=980 -> True Range selalu persis 40
    matrices = {
        "high": pd.DataFrame({"A.JK": [1020.0] * 20}, index=dates),
        "low": pd.DataFrame({"A.JK": [980.0] * 20}, index=dates),
        "close": pd.DataFrame({"A.JK": [1000.0] * 20}, index=dates),
    }
    res = compute_atr_matrix(matrices, atr_window=14)
    assert res["atr"].iloc[-1, 0] == pytest.approx(40.0, rel=1e-6)
    assert res["atr_pct"].iloc[-1, 0] == pytest.approx(0.04, rel=1e-6)


def test_atr_stop_loss_uses_signal_day_atr():
    """Memastikan mode v3 (ATR) menggunakan ATR hari T (sinyal) untuk SL/TP entry hari T+1."""
    mat = _make_synthetic_matrices(n_days=80, daily_range_pct=0.04)
    dates = mat["close"].index
    bench = pd.Series(np.linspace(7000, 7500, 80), index=dates, name="^JKSE")

    params = {
        "initial_capital": 100_000_000,
        "max_positions": 1,
        "sl_mode": "atr",
        "atr_window": 14,
        "atr_sl_mult": 2.0,
        "atr_tp_mult": 4.0,
        "max_holding_days": 5,
        "require_above_ma50": True,
        "require_ihsg_uptrend": True,
    }
    _, trades = run_swing_backtest(mat, params, benchmark_series=bench)

    assert len(trades) >= 1
    first_trade = trades.iloc[0]
    # Entry harus di hari ke-61 (T+1 setelah sinyal hari ke-60)
    assert first_trade["entry_date"] == dates[61]

    # Cek SL & TP eksak dari ATR hari ke-60
    atr_day_60 = compute_atr_matrix(mat, atr_window=14)["atr"].iloc[60, 0]
    expected_sl = round(first_trade["entry_price"] - 2.0 * atr_day_60, 2)
    expected_tp = round(first_trade["entry_price"] + 4.0 * atr_day_60, 2)

    assert first_trade["sl_price"] == pytest.approx(expected_sl, abs=0.05)
    assert first_trade["tp_price"] == pytest.approx(expected_tp, abs=0.05)


def test_max_atr_pct_filter_blocks_volatile_stock():
    """Memastikan filter max_atr_pct memblokir saham dengan volatilitas harian ekstrem."""
    # Rentang harian 10% (jauh di atas batas 4%)
    mat = _make_synthetic_matrices(n_days=80, daily_range_pct=0.10)
    dates = mat["close"].index
    bench = pd.Series(np.linspace(7000, 7500, 80), index=dates, name="^JKSE")

    params = {
        "sl_mode": "atr",
        "atr_window": 14,
        "max_atr_pct": 0.04,  # Maksimal ATR 4% per hari
        "require_above_ma50": True,
        "require_ihsg_uptrend": True,
    }
    _, trades = run_swing_backtest(mat, params, benchmark_series=bench)
    assert len(trades) == 0