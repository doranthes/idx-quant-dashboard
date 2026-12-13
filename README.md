# IDX Quant Dashboard — Live Multi-Factor Screener & Swing v3 (ATR) Lab

> **Live Demo:** [Buka IDX Quant Dashboard](https://idx-quant-dashboard-raqmz4n6at6yizv4begd68.streamlit.app/)

An interactive web application built with **Streamlit**, **Plotly**, and **PostgreSQL (Neon Serverless)** for Indonesia Stock Exchange (IDX / LQ45) quantitative research. This is **Project #3** in a decoupled 3-part Quant Developer portfolio:

1. **Project #1 ([idx-lq45-quant-etl](https://github.com/doranthes/idx-lq45-quant-etl)):** Automated cloud ETL pipeline (GitHub Actions -> Neon PostgreSQL).
2. **Project #2 ([idx-quant-backtester](https://github.com/doranthes/idx-quant-backtester)):** Multi-Factor Screener & Swing v2 Backtesting Engine (CLI).
3. **Project #3 (`idx-quant-dashboard`):** Interactive Web App + **Swing v3 (ATR Dynamic Stop-Loss)** upgrade.

> **Live Demo:** *(tempel URL Streamlit Cloud Anda di sini setelah deploy selesai)*

## Architecture

```text
Neon Serverless PostgreSQL (Read-Only from Project #1)
├── fact_daily_ohlcv   (3-Year OHLCV + ^JKSE Benchmark)
├── fact_fundamentals  (Valuation & Profitability Snapshots)
└── etl_audit_logs     (Daily Pipeline Health & QA Logs)
                         │
                         ▼ (@st.cache_data & @st.cache_resource)
         [Streamlit Cloud Web App: app.py]
         ├── Tab 1: Live Multi-Factor Screener (Dynamic 4-Factor Sliders + ATR%)
         ├── Tab 2: Swing Backtest Lab (v2 Fixed SL vs v3 ATR Dynamic SL + Plotly)
         └── Tab 3: Pipeline Health Monitor (Real-time ETL Audit Logs)
```

## Strategy Upgrade: Swing v2 (Fixed SL) vs. Swing v3 (ATR Dynamic SL)

In Project #2, auditing Swing v2 revealed that a rigid `-5%` Stop-Loss prematurely stopped out volatile stocks within 1–2 days. **Swing v3** introduces an **Average True Range (14-day ATR)** dynamic Stop-Loss/Take-Profit computed strictly on signal day T (zero look-ahead bias) plus a daily volatility cap (`Max ATR <= 4%`):

| Metric (3-Year LQ45) | IHSG (`^JKSE`) | Swing v2 (Fixed SL -5% / TP +10%) | Swing v3 (ATR 2.5x SL / 4.5x TP + Cap 4%) |
| :--- | :---: | :---: | :---: |
| **Total Return** | -26.77% | -18.70% | **-0.49%** |
| **Max Drawdown** | -46.31% | -27.16% | **-15.24%** |
| **Total Trades** | Buy & Hold | 194 | **156** |
| **Win Rate** | — | 36.6% | **42.9%** |
| **Profit Factor** | — | 0.83 | **0.99** |

*Result: Swing v3 outperformed IHSG by **+26.28%** during a severe bear market while cutting maximum drawdown to one-third of the benchmark.*

## Quickstart (Local)

```bash
# 1. Clone & activate virtual environment
git clone [https://github.com/doranthes/idx-quant-dashboard.git](https://github.com/doranthes/idx-quant-dashboard.git)
cd idx-quant-dashboard
python -m venv .venv
.venv\Scripts\activate      # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure Streamlit secrets (create .streamlit/secrets.toml)
# DATABASE_URL = "postgresql://user:password@your-neon-host/neondb?sslmode=require"

# 4. Run QA unit tests
python -m pytest -v

# 5. Launch interactive dashboard
streamlit run app.py
```