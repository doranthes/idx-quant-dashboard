# src/data_loader.py
import os
from typing import Dict, List

import numpy as np
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

load_dotenv()


def _get_database_url() -> str:
    """
    Mengambil DATABASE_URL dari Streamlit secrets (.streamlit/secrets.toml atau Streamlit Cloud).
    Jika tidak tersedia (misalnya saat dijalankan via CLI/pytest), fallback ke .env.
    """
    db_url = None
    try:
        if "DATABASE_URL" in st.secrets:
            db_url = st.secrets["DATABASE_URL"]
    except Exception:
        # Normal terjadi jika file secrets.toml belum terbaca di luar runtime Streamlit
        pass

    if not db_url:
        db_url = os.getenv("DATABASE_URL")

    if not db_url:
        raise ValueError(
            "DATABASE_URL tidak ditemukan. Pastikan sudah diisi di .streamlit/secrets.toml atau .env"
        )

    # Normalisasi awalan agar memakai driver psycopg (v3)
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)

    return db_url


@st.cache_resource
def get_engine() -> Engine:
    """
    Membuat koneksi SQLAlchemy read-only ke Neon PostgreSQL.
    @st.cache_resource menjaga connection pool tetap hidup antar rerun Streamlit.
    """
    db_url = _get_database_url()
    return create_engine(
        db_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 30},
    )


@st.cache_data(ttl=3600, show_spinner=False)
def load_available_universes() -> List[str]:
    """Mengambil daftar universe aktif dari dim_universes (kecuali benchmark)."""
    engine = get_engine()
    query = text("""
        SELECT DISTINCT u.universe_name
        FROM dim_universes u
        JOIN map_ticker_universe m ON u.universe_id = m.universe_id
        WHERE m.is_active = TRUE
          AND u.universe_name != 'benchmark'
        ORDER BY u.universe_name ASC
    """)
    df = pd.read_sql(query, engine)
    universes = df["universe_name"].tolist()
    return ["all"] + universes


@st.cache_data(ttl=3600, show_spinner="Mengambil data historis OHLCV dari Neon...")
def load_ohlcv_data(
    universe_name: str = "lq45",
    exclude_imputed: bool = True,
) -> pd.DataFrame:
    """
    Menarik histori OHLCV 3 tahun dari fact_daily_ohlcv berdasarkan universe.
    Data di-cache 1 jam (3600 detik) agar slider dashboard tetap instan & hemat kuota Neon.
    """
    engine = get_engine()
    imputed_filter = "AND o.is_imputed = FALSE" if exclude_imputed else ""

    if universe_name == "all":
        query = text(f"""
            SELECT o.ticker, o.trade_date, o.open, o.high, o.low,
                   o.close, o.adj_close, o.volume, o.is_imputed, o.has_anomaly
            FROM fact_daily_ohlcv o
            JOIN dim_tickers t ON o.ticker = t.ticker
            WHERE t.is_benchmark = FALSE
              {imputed_filter}
            ORDER BY o.trade_date ASC, o.ticker ASC
        """)
        params = {}
    else:
        query = text(f"""
            SELECT o.ticker, o.trade_date, o.open, o.high, o.low,
                   o.close, o.adj_close, o.volume, o.is_imputed, o.has_anomaly
            FROM fact_daily_ohlcv o
            JOIN map_ticker_universe m ON o.ticker = m.ticker
            JOIN dim_universes u ON m.universe_id = u.universe_id
            WHERE u.universe_name = :universe_name
              AND m.is_active = TRUE
              {imputed_filter}
            ORDER BY o.trade_date ASC, o.ticker ASC
        """)
        params = {"universe_name": universe_name}

    df = pd.read_sql(query, engine, params=params)
    if df.empty:
        return df

    df["trade_date"] = pd.to_datetime(df["trade_date"])
    for col in ["open", "high", "low", "close", "adj_close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


@st.cache_data(ttl=3600, show_spinner=False)
def load_benchmark_data(benchmark_ticker: str = "^JKSE") -> pd.Series:
    """Menarik seri harga penutupan (adj_close) IHSG (^JKSE) sebagai benchmark."""
    engine = get_engine()
    query = text("""
        SELECT trade_date, adj_close
        FROM fact_daily_ohlcv
        WHERE ticker = :ticker
        ORDER BY trade_date ASC
    """)
    df = pd.read_sql(query, engine, params={"ticker": benchmark_ticker})
    if df.empty:
        return pd.Series(dtype=float, name=benchmark_ticker)

    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["adj_close"] = pd.to_numeric(df["adj_close"], errors="coerce")
    return df.set_index("trade_date")["adj_close"].rename(benchmark_ticker)


@st.cache_data(ttl=3600, show_spinner=False)
def load_latest_fundamentals(universe_name: str = "lq45") -> pd.DataFrame:
    """
    Menarik snapshot fundamental terbaru per emiten dari fact_fundamentals,
    dilengkapi defensive guard (P/BV > 100 -> NaN & P/E <= 0 -> NaN).
    """
    engine = get_engine()
    if universe_name == "all":
        query = text("""
            SELECT DISTINCT ON (f.ticker)
                   f.ticker, t.company_name, t.sector, f.as_of_date,
                   f.market_cap, f.trailing_pe, f.price_to_book,
                   f.return_on_equity, f.debt_to_equity, f.dividend_yield
            FROM fact_fundamentals f
            JOIN dim_tickers t ON f.ticker = t.ticker
            WHERE t.is_benchmark = FALSE
            ORDER BY f.ticker, f.as_of_date DESC
        """)
        params = {}
    else:
        query = text("""
            SELECT DISTINCT ON (f.ticker)
                   f.ticker, t.company_name, t.sector, f.as_of_date,
                   f.market_cap, f.trailing_pe, f.price_to_book,
                   f.return_on_equity, f.debt_to_equity, f.dividend_yield
            FROM fact_fundamentals f
            JOIN dim_tickers t ON f.ticker = t.ticker
            JOIN map_ticker_universe m ON f.ticker = m.ticker
            JOIN dim_universes u ON m.universe_id = u.universe_id
            WHERE u.universe_name = :universe_name
              AND m.is_active = TRUE
            ORDER BY f.ticker, f.as_of_date DESC
        """)
        params = {"universe_name": universe_name}

    df = pd.read_sql(query, engine, params=params)
    if df.empty:
        return df

    num_cols = [
        "market_cap", "trailing_pe", "price_to_book",
        "return_on_equity", "debt_to_equity", "dividend_yield",
    ]
    for col in num_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Defensive Guard: bersihkan anomali valuasi & USD/IDR mismatch
    df.loc[df["trailing_pe"] <= 0, "trailing_pe"] = np.nan
    df.loc[(df["price_to_book"] <= 0) | (df["price_to_book"] > 100), "price_to_book"] = np.nan

    return df


@st.cache_data(ttl=600, show_spinner=False)
def load_audit_logs(limit: int = 20) -> pd.DataFrame:
    """
    Menarik riwayat eksekusi pipeline ETL dari Proyek #1 (etl_audit_logs)
    untuk Tab 3: Pipeline Health Monitor. Di-cache 10 menit (600 detik).
    """
    engine = get_engine()
    query = text("""
        SELECT run_id, run_timestamp, run_mode, universe_scope,
               tickers_expected, tickers_loaded, rows_upserted,
               missing_values_imputed, anomalies_detected,
               sanity_check_passed, execution_time_sec, status, error_summary
        FROM etl_audit_logs
        ORDER BY run_id DESC
        LIMIT :limit
    """)
    df = pd.read_sql(query, engine, params={"limit": limit})
    if not df.empty:
        df["run_timestamp"] = pd.to_datetime(df["run_timestamp"])
    return df


def build_price_matrices(ohlcv_df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """
    Mengubah long-format OHLCV menjadi dictionary pivot matrix (index=trade_date, columns=ticker)
    untuk komputasi vektor (vectorized) di screener & backtest engine.
    """
    matrices = {}
    for col in ["open", "high", "low", "close", "adj_close", "volume"]:
        matrices[col] = ohlcv_df.pivot(index="trade_date", columns="ticker", values=col)
    return matrices