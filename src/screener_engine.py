# src/screener_engine.py
from typing import Dict, Optional

import numpy as np
import pandas as pd


def _pct_rank(series: pd.Series, higher_is_better: bool = True) -> pd.Series:
    """Mengubah metrik mentah menjadi skor persentil 0-100 antar saham (cross-sectional)."""
    ranked = series.rank(pct=True, ascending=higher_is_better) * 100.0
    return ranked.fillna(50.0)


def compute_atr_matrix(
    matrices: Dict[str, pd.DataFrame],
    atr_window: int = 14,
) -> Dict[str, pd.DataFrame]:
    """
    Menghitung True Range (TR), Average True Range (ATR), dan ATR% (ATR / Close)
    secara vectorized untuk seluruh ticker.
    """
    high = matrices["high"]
    low = matrices["low"]
    close = matrices["close"]
    prev_close = close.shift(1)

    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()

    # np.fmax mengabaikan NaN pada baris pertama saat prev_close belum tersedia
    tr_values = np.fmax(np.fmax(tr1.values, tr2.values), tr3.values)
    tr = pd.DataFrame(tr_values, index=close.index, columns=close.columns)

    atr = tr.rolling(window=atr_window, min_periods=atr_window).mean()
    atr_pct = atr / close.replace(0, np.nan)

    return {"tr": tr, "atr": atr, "atr_pct": atr_pct}


def run_dynamic_screener(
    matrices: Dict[str, pd.DataFrame],
    fundamentals_df: pd.DataFrame,
    weights: Dict[str, float],
    ma_window: int = 20,
    min_dist_ma: float = -0.02,
    max_dist_ma: float = 0.05,
    min_vol_ratio: float = 1.2,
    atr_window: int = 14,
) -> pd.DataFrame:
    """
    Menghasilkan tabel rapor Multi-Factor (0-100) dengan bobot dinamis dari slider UI,
    dilengkapi sinyal Swing MA-20 + Volume dan metrik ATR 14 hari.
    """
    if fundamentals_df.empty or matrices["close"].empty:
        return pd.DataFrame()

    # Normalisasi bobot agar total selalu = 1.0 meskipun slider digeser bebas
    total_w = sum(weights.values())
    if total_w <= 0:
        norm_w = {"value": 0.25, "quality": 0.25, "momentum": 0.25, "low_volatility": 0.25}
    else:
        norm_w = {k: v / total_w for k, v in weights.items()}

    adj_close = matrices["adj_close"]
    close = matrices["close"]
    open_p = matrices["open"]
    volume = matrices["volume"]

    # 1. Faktor harga (Momentum 1M/3M/6M & Volatilitas 60D)
    ret_1m = adj_close.pct_change(21).iloc[-1]
    ret_3m = adj_close.pct_change(63).iloc[-1]
    ret_6m = adj_close.pct_change(126).iloc[-1]
    vol_60d = adj_close.pct_change().tail(60).std() * np.sqrt(252)

    # 2. Indikator Swing & ATR terbaru
    ma20 = close.rolling(window=ma_window, min_periods=ma_window).mean()
    ma50 = close.rolling(window=50, min_periods=50).mean()
    dist_ma20 = (close / ma20) - 1.0
    avg_vol20 = volume.rolling(window=20, min_periods=20).mean()
    vol_ratio = volume / avg_vol20.replace(0, np.nan)
    is_green = close > open_p
    above_ma50 = close > ma50

    atr_data = compute_atr_matrix(matrices, atr_window=atr_window)
    latest_atr_pct = atr_data["atr_pct"].iloc[-1] * 100.0

    swing_sig = (
        (dist_ma20.iloc[-1] >= min_dist_ma)
        & (dist_ma20.iloc[-1] <= max_dist_ma)
        & (vol_ratio.iloc[-1] >= min_vol_ratio)
        & is_green.iloc[-1]
        & above_ma50.iloc[-1]
    ).fillna(False)

    price_df = pd.DataFrame({
        "ticker": close.columns,
        "last_close": close.iloc[-1].values,
        "ret_1m": ret_1m.values,
        "ret_3m": ret_3m.values,
        "ret_6m": ret_6m.values,
        "vol_60d": vol_60d.values,
        "atr_14_pct": latest_atr_pct.values.round(2),
        "dist_ma20_pct": (dist_ma20.iloc[-1].values * 100.0).round(2),
        "vol_ratio": vol_ratio.iloc[-1].values.round(2),
        "above_ma50": above_ma50.iloc[-1].fillna(False).values,
        "swing_signal": swing_sig.values,
    })

    df = fundamentals_df.merge(price_df, on="ticker", how="inner")

    # 3. Skor 4 Faktor (Cross-Sectional Percentile 0-100)
    pe_score = _pct_rank(df["trailing_pe"], higher_is_better=False)
    pbv_score = _pct_rank(df["price_to_book"], higher_is_better=False)
    df["value_score"] = ((pe_score + pbv_score) / 2.0).round(1)

    roe_score = _pct_rank(df["return_on_equity"], higher_is_better=True)
    de_score = _pct_rank(df["debt_to_equity"], higher_is_better=False)
    df["quality_score"] = ((roe_score + de_score) / 2.0).round(1)

    m1 = _pct_rank(df["ret_1m"], higher_is_better=True)
    m3 = _pct_rank(df["ret_3m"], higher_is_better=True)
    m6 = _pct_rank(df["ret_6m"], higher_is_better=True)
    df["momentum_score"] = ((m1 + m3 + m6) / 3.0).round(1)

    df["low_vol_score"] = _pct_rank(df["vol_60d"], higher_is_better=False).round(1)

    # 4. Composite Score sesuai bobot dinamis
    df["composite_score"] = (
        df["value_score"] * norm_w["value"]
        + df["quality_score"] * norm_w["quality"]
        + df["momentum_score"] * norm_w["momentum"]
        + df["low_vol_score"] * norm_w["low_volatility"]
    ).round(2)

    df = df.sort_values(by="composite_score", ascending=False).reset_index(drop=True)
    df.insert(0, "rank", df.index + 1)

    return df