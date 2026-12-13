# app.py
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from src.backtest_engine import compute_performance_metrics, run_swing_backtest
from src.data_loader import (
    build_price_matrices,
    load_audit_logs,
    load_available_universes,
    load_benchmark_data,
    load_latest_fundamentals,
    load_ohlcv_data,
)
from src.screener_engine import run_dynamic_screener

st.set_page_config(
    page_title="IDX Quant Dashboard | LQ45 Screener & Backtest Lab",
    page_icon="📈",
    layout="wide",
)

# ------------------------------------------------------------------
# HEADER
# ------------------------------------------------------------------
st.title("📈 IDX Quantitative Research & Backtest Dashboard")
st.caption(
    "Terhubung langsung (read-only) ke Neon Serverless PostgreSQL | "
    "Data Pipeline (Proyek #1) → Research Engine (Proyek #2) → Interactive Lab (Proyek #3)"
)

# ------------------------------------------------------------------
# SIDEBAR: PILIH UNIVERSE & PARAMETER
# ------------------------------------------------------------------
st.sidebar.header("⚙️ Kontrol Data & Strategi")
universes = load_available_universes()
default_idx = universes.index("lq45") if "lq45" in universes else 0
selected_universe = st.sidebar.selectbox("Pilih Universe Saham", universes, index=default_idx)

if st.sidebar.button("🔄 Refresh Data dari Neon", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

# Load data (ter-cache 1 jam)
ohlcv_df = load_ohlcv_data(universe_name=selected_universe)
bench_series = load_benchmark_data("^JKSE")
fund_df = load_latest_fundamentals(universe_name=selected_universe)

if ohlcv_df.empty:
    st.error(f"Data OHLCV untuk universe '{selected_universe}' kosong.")
    st.stop()

matrices = build_price_matrices(ohlcv_df)
latest_date = ohlcv_df["trade_date"].max().strftime("%Y-%m-%d")
st.sidebar.info(f"📅 Data terakhir: **{latest_date}**\n\n📊 Jumlah emiten: **{ohlcv_df['ticker'].nunique()}**")

# ------------------------------------------------------------------
# 3 TAB UTAMA
# ------------------------------------------------------------------
tab1, tab2, tab3 = st.tabs([
    "🎯 Live Multi-Factor Screener",
    "🧪 Swing Backtest Lab (v2 vs v3 ATR)",
    "🩺 Pipeline Health Monitor",
])

# ==================================================================
# TAB 1: LIVE MULTI-FACTOR SCREENER
# ==================================================================
with tab1:
    st.subheader(f"Rapor Multi-Factor ({selected_universe.upper()}) — Skor 0 s/d 100")
    st.caption("Geser bobot di bawah untuk mengubah prioritas penilaian (otomatis dinormalisasi ke 100%).")

    c1, c2, c3, c4 = st.columns(4)
    w_val = c1.slider("Value (P/E & P/BV)", 0, 100, 25, 5)
    w_qual = c2.slider("Quality (ROE & D/E)", 0, 100, 25, 5)
    w_mom = c3.slider("Momentum (1M/3M/6M)", 0, 100, 30, 5)
    w_vol = c4.slider("Low Volatility (60D)", 0, 100, 20, 5)

    weights = {
        "value": w_val,
        "quality": w_qual,
        "momentum": w_mom,
        "low_volatility": w_vol,
    }

    screen_df = run_dynamic_screener(matrices, fund_df, weights=weights)

    # Filter cepat
    f1, f2 = st.columns([1, 2])
    only_signal = f1.checkbox("Tampilkan hanya Sinyal Swing Aktif", value=False)
    sectors = ["Semua Sektor"] + sorted(screen_df["sector"].dropna().unique().tolist())
    chosen_sector = f2.selectbox("Filter Sektor", sectors)

    view_df = screen_df.copy()
    if only_signal:
        view_df = view_df[view_df["swing_signal"] == True]
    if chosen_sector != "Semua Sektor":
        view_df = view_df[view_df["sector"] == chosen_sector]

    # Ringkasan singkat
    m1, m2, m3 = st.columns(3)
    m1.metric("Total Saham Ditampilkan", len(view_df))
    m2.metric("Sinyal Swing Aktif Hari Ini", int(screen_df["swing_signal"].sum()))
    top_ticker = screen_df.iloc[0]["ticker"] if not screen_df.empty else "-"
    top_score = screen_df.iloc[0]["composite_score"] if not screen_df.empty else 0
    m3.metric("Peringkat #1 Saat Ini", f"{top_ticker} ({top_score:.1f})")

    display_cols = [
        "rank", "ticker", "company_name", "sector", "last_close",
        "composite_score", "value_score", "quality_score",
        "momentum_score", "low_vol_score", "atr_14_pct",
        "dist_ma20_pct", "vol_ratio", "swing_signal",
    ]
    st.dataframe(
        view_df[display_cols],
        use_container_width=True,
        hide_index=True,
        column_config={
            "rank": st.column_config.NumberColumn("#", format="%d"),
            "last_close": st.column_config.NumberColumn("Close (Rp)", format="Rp%,.0f"),
            "composite_score": st.column_config.ProgressColumn("Composite", min_value=0, max_value=100, format="%.1f"),
            "atr_14_pct": st.column_config.NumberColumn("ATR 14D (%)", format="%.2f%%"),
            "dist_ma20_pct": st.column_config.NumberColumn("Dist MA20 (%)", format="%.2f%%"),
            "vol_ratio": st.column_config.NumberColumn("Vol Ratio", format="%.2fx"),
            "swing_signal": st.column_config.CheckboxColumn("Swing Signal"),
        },
    )

# ==================================================================
# TAB 2: SWING BACKTEST LAB (v2 FIXED SL vs v3 ATR SL)
# ==================================================================
with tab2:
    st.subheader("Simulator 3 Tahun: Swing v2 (Fixed SL) vs Swing v3 (ATR Dynamic SL)")
    st.caption("Aturan ketat BEI: Eksekusi T+1 Open, Fee Beli 0,15%, Fee Jual 0,25%, Prioritas SL > TP > Time-Stop.")

    with st.expander("🛠️ Pengaturan Parameter Backtest", expanded=True):
        p1, p2, p3, p4 = st.columns(4)
        initial_cap = p1.number_input("Modal Awal (Rp)", min_value=10_000_000, max_value=1_000_000_000, value=100_000_000, step=10_000_000)
        max_pos = p2.slider("Maksimal Slot Saham", 2, 10, 5)
        max_hold = p3.slider("Max Holding Days", 5, 30, 15)
        req_ihsg = p4.checkbox("Filter Regime IHSG > MA-50", value=True)

        st.markdown("**Parameter v2 (Fixed %) vs v3 (ATR Dynamic)**")
        q1, q2, q3, q4, q5 = st.columns(5)
        v2_sl = q1.slider("v2 Stop-Loss (%)", 2.0, 12.0, 5.0, 0.5) / 100.0
        v2_tp = q2.slider("v2 Take-Profit (%)", 4.0, 20.0, 10.0, 1.0) / 100.0
        v3_sl_mult = q3.slider("v3 ATR SL Mult (x)", 1.0, 4.0, 2.5, 0.25)
        v3_tp_mult = q4.slider("v3 ATR TP Mult (x)", 2.0, 6.0, 4.5, 0.25)
        v3_max_atr = q5.slider("v3 Max ATR Harian (%)", 2.0, 10.0, 4.0, 0.5) / 100.0

    base_params = {
        "initial_capital": initial_cap,
        "max_positions": max_pos,
        "max_holding_days": max_hold,
        "require_above_ma50": True,
        "require_ihsg_uptrend": req_ihsg,
    }
    v2_params = {**base_params, "sl_mode": "fixed", "stop_loss_pct": v2_sl, "take_profit_pct": v2_tp}
    v3_params = {
        **base_params,
        "sl_mode": "atr",
        "atr_sl_mult": v3_sl_mult,
        "atr_tp_mult": v3_tp_mult,
        "max_atr_pct": v3_max_atr,
    }

    eq_v2, tr_v2 = run_swing_backtest(matrices, v2_params, benchmark_series=bench_series)
    m_v2 = compute_performance_metrics(eq_v2, tr_v2, bench_series)

    eq_v3, tr_v3 = run_swing_backtest(matrices, v3_params, benchmark_series=bench_series)
    m_v3 = compute_performance_metrics(eq_v3, tr_v3, bench_series)

    # Kartu Metrik Perbandingan
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Swing v3 (ATR) Return",
        f"{m_v3['total_return_pct']:+.2f}%",
        delta=f"{m_v3['total_return_pct'] - m_v2['total_return_pct']:+.2f}% vs v2",
    )
    k2.metric(
        "Swing v3 Max Drawdown",
        f"{m_v3['max_drawdown_pct']:.2f}%",
        delta=f"{m_v3['max_drawdown_pct'] - m_v2['max_drawdown_pct']:+.2f}% vs v2",
    )
    k3.metric(
        "Swing v3 Win Rate / PF",
        f"{m_v3['win_rate_pct']:.1f}% | PF {m_v3['profit_factor']:.2f}",
        delta=f"{m_v3['total_trades']} trades",
    )
    k4.metric(
        "Benchmark IHSG (^JKSE)",
        f"{m_v3['bench_total_return_pct']:+.2f}%",
        delta=f"MaxDD {m_v3['bench_max_drawdown_pct']:.2f}%",
        delta_color="off",
    )

    # Grafik Interaktif Plotly: Equity Curve & Drawdown
    bench_aligned = bench_series.reindex(eq_v3.index).ffill().bfill()
    bench_norm = (bench_aligned / bench_aligned.iloc[0]) * initial_cap

    dd_v2 = ((eq_v2["total_equity"] / eq_v2["total_equity"].cummax()) - 1.0) * 100.0
    dd_v3 = ((eq_v3["total_equity"] / eq_v3["total_equity"].cummax()) - 1.0) * 100.0
    dd_bench = ((bench_norm / bench_norm.cummax()) - 1.0) * 100.0

    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
        row_heights=[0.68, 0.32],
        subplot_titles=("Equity Curve (Rp Juta)", "Underwater Drawdown (%)"),
    )

    # Panel 1: Equity
    fig.add_trace(go.Scatter(
        x=eq_v3.index, y=eq_v3["total_equity"] / 1e6,
        name=f"Swing v3 ATR ({m_v3['total_return_pct']:+.1f}%)",
        line=dict(color="#16a34a", width=2.5),
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=eq_v2.index, y=eq_v2["total_equity"] / 1e6,
        name=f"Swing v2 Fixed SL ({m_v2['total_return_pct']:+.1f}%)",
        line=dict(color="#2563eb", width=1.8),
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=bench_norm.index, y=bench_norm / 1e6,
        name=f"IHSG ^JKSE ({m_v3['bench_total_return_pct']:+.1f}%)",
        line=dict(color="#64748b", width=1.6, dash="dash"),
    ), row=1, col=1)
    fig.add_hline(y=initial_cap / 1e6, line_dash="dot", line_color="#dc2626", opacity=0.6, row=1, col=1)

    # Panel 2: Drawdown
    fig.add_trace(go.Scatter(
        x=dd_v3.index, y=dd_v3, name="DD v3 ATR",
        line=dict(color="#16a34a", width=1.5), fill="tozeroy", fillcolor="rgba(22,163,74,0.12)",
    ), row=2, col=1)
    fig.add_trace(go.Scatter(
        x=dd_v2.index, y=dd_v2, name="DD v2 Fixed",
        line=dict(color="#2563eb", width=1.2),
    ), row=2, col=1)
    fig.add_trace(go.Scatter(
        x=dd_bench.index, y=dd_bench, name="DD IHSG",
        line=dict(color="#64748b", width=1.2, dash="dash"),
    ), row=2, col=1)

    fig.update_layout(height=620, hovermode="x unified", legend=dict(orientation="h", y=1.08))
    fig.update_yaxes(title_text="Rp Juta", row=1, col=1)
    fig.update_yaxes(title_text="Drawdown (%)", row=2, col=1)
    st.plotly_chart(fig, use_container_width=True)

    # Tabel Log Transaksi Swing v3
    st.markdown("#### 📋 Log Transaksi Swing v3 (ATR)")
    if not tr_v3.empty:
        st.dataframe(tr_v3.sort_values("exit_date", ascending=False), use_container_width=True, hide_index=True)
        csv_bytes = tr_v3.to_csv(index=False).encode("utf-8")
        st.download_button("⬇️ Download Log Transaksi v3 (CSV)", csv_bytes, "swing_v3_trades.csv", "text/csv")
    else:
        st.warning("Tidak ada transaksi pada kombinasi parameter ini.")

# ==================================================================
# TAB 3: PIPELINE HEALTH MONITOR (PROYEK #1 AUDIT LOGS)
# ==================================================================
with tab3:
    st.subheader("🩺 Pipeline Health Monitor (Proyek #1: `etl_audit_logs`)")
    st.caption("Memantau kesehatan pipeline ETL harian GitHub Actions → Neon PostgreSQL secara langsung.")

    logs_df = load_audit_logs(limit=20)
    if logs_df.empty:
        st.info("Belum ada catatan di tabel `etl_audit_logs`.")
    else:
        latest_run = logs_df.iloc[0]
        h1, h2, h3, h4 = st.columns(4)
        h1.metric("Status Terakhir", str(latest_run["status"]).upper())
        h2.metric("Run Mode", str(latest_run["run_mode"]))
        h3.metric("Tickers Loaded", f"{latest_run['tickers_loaded']} / {latest_run['tickers_expected']}")
        h4.metric("Durasi Eksekusi", f"{float(latest_run['execution_time_sec']):.1f} dtk")

        st.dataframe(logs_df, use_container_width=True, hide_index=True)