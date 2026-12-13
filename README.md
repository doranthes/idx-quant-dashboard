\# IDX Quant Dashboard — Live Multi-Factor Screener \& Swing v3 (ATR) Lab



An interactive web application built with \*\*Streamlit\*\*, \*\*Plotly\*\*, and \*\*PostgreSQL (Neon Serverless)\*\* for Indonesia Stock Exchange (IDX / LQ45) quantitative research. This is \*\*Project #3\*\* in a decoupled 3-part Quant Developer portfolio:



1\. \*\*Project #1 (\[idx-lq45-quant-etl](https://github.com/doranthes/idx-lq45-quant-etl)):\*\* Automated cloud ETL pipeline (GitHub Actions → Neon PostgreSQL).

2\. \*\*Project #2 (\[idx-quant-backtester](https://github.com/doranthes/idx-quant-backtester)):\*\* Multi-Factor Screener \& Swing v2 Backtesting Engine (CLI).

3\. \*\*Project #3 (`idx-quant-dashboard`):\*\* Interactive Web App + \*\*Swing v3 (ATR Dynamic Stop-Loss)\*\* upgrade.



> 🔗 \*\*Live Demo:\*\* \*(tempel URL Streamlit Cloud Anda di sini setelah Fase 5 selesai)\*



\## Architecture



```text

Neon Serverless PostgreSQL (Read-Only from Project #1)

├── fact\_daily\_ohlcv   (3-Year OHLCV + ^JKSE Benchmark)

├── fact\_fundamentals  (Valuation \& Profitability Snapshots)

└── etl\_audit\_logs     (Daily Pipeline Health \& QA Logs)

&#x20;                        │

&#x20;                        ▼ (@st.cache\_data \& @st.cache\_resource)

&#x20;        \[Streamlit Cloud Web App: app.py]

&#x20;        ├── Tab 1: Live Multi-Factor Screener (Dynamic 4-Factor Sliders + ATR%)

&#x20;        ├── Tab 2: Swing Backtest Lab (v2 Fixed SL vs v3 ATR Dynamic SL + Plotly)

&#x20;        └── Tab 3: Pipeline Health Monitor (Real-time ETL Audit Logs)

