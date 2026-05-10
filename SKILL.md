---
name: china-stock-data-fetcher
description: Fetches Chinese stock market data (A-shares, ETFs, HK stocks, US stocks) from multiple free data sources with automatic failover. Use this skill whenever the user needs to get stock price data, realtime quotes, MA/MACD/KDJ/RSI technical indicators, market statistics, sector rankings, chip distribution, or any Chinese/global stock market data. Supports daily K-line history with MA5/10/20/60, MACD(DIF/DEA/柱线), KDJ(K/D/J), RSI6/12/24. Triggers on: stock data, 股票数据, 行情, K线, 实时行情, A股, 港股, ETF, stock prices, market data, 筹码分布, MACD, 均线, KDJ, RSI.
compatibility: Requires Python 3.8+ with pip access to install dependencies (efinance, akshare, yfinance, tushare, baostock, pytdx)
---

# China Stock Data Fetcher

A comprehensive stock data CLI for Chinese and global markets. One command gets you realtime quotes + 3 months of MA/MACD/KDJ/RSI data from 5+ sources with auto-failover.

## Primary Command: `analyze` (one-stop)

This is the **main command** — use it whenever the user asks for stock data, technical indicators, or price history. It fetches realtime quote + 250 days of history (for accurate EMA/MACD convergence) and displays the last 3 months of daily MA/MACD data.

```bash
python scripts/fetch_data.py analyze 600519           # Full analysis (realtime + 3mo MA/MACD)
python scripts/fetch_data.py analyze 002202 --json    # JSON output
```

**Output includes:**
- **Realtime**: price, change%, volume, turnover, amplitude, PE, PB, market cap, volume ratio
- **Latest indicators**: MA5, MA10, MA20, MA60, MACD (DIF/DEA/柱线), KDJ (K/D/J), RSI6/12/24
- **3-month table** (60 trading days): date, close, pct_chg, volume, ma5, ma10, ma20, ma60, dif, dea, macd

Why 250 days of history? EMA12 needs ~24 periods and EMA26 needs ~52 periods to converge. Using 250 days ensures MACD values match 通达信/同花顺 exactly.

## Other Commands

### `daily <stock_code>` - Historical K-line
```
python scripts/fetch_data.py daily <code> [-d DAYS] [--json]
```
Default 250 days. Returns standardized OHLCV + all indicators (MA5/10/20/60, MACD, KDJ, RSI6/12/24, volume_ratio).

### `realtime <stock_code>` - Realtime Quote
```
python scripts/fetch_data.py realtime <code> [--json]
```
Price, change%, volume, turnover, PE, PB, market cap, etc.

### `market` / `sectors` / `indices` / `chip`
```
python scripts/fetch_data.py market [--json]
python scripts/fetch_data.py sectors [-n N] [--json]
python scripts/fetch_data.py indices [--json]
python scripts/fetch_data.py chip <code> [--json]
```

Stock code formats: `600519` (A-share SH), `000001` / `002202` (A-share SZ), `hk00700` (HK), `512880` (ETF), `AAPL` (US).

## Data Sources (Auto-Failover)

| Priority | Source | Requires | Covers |
|----------|--------|----------|--------|
| 0 | **Efinance** | Free | A-shares, ETFs, realtime quotes |
| 1 | **AKShare** | Free | A-shares, ETFs, HK, US, indices, sectors |
| 2 | **Tushare Pro** | `TUSHARE_TOKEN` env | A-shares (premium) |
| 3 | **Baostock** | Free | A-shares historical data |
| 4 | **Yahoo Finance** | Free | Global/US stocks |

## Install Dependencies

```bash
python scripts/install_deps.py
```

## JSON Output

Add `--json` to any command for machine-readable JSON output.

## Technical Indicator Formulas

- **MACD (12,26,9)**: DIF=EMA12-EMA26, DEA=EMA(DIF,9), 柱线=2*(DIF-DEA). EMA seeded with first close, uses recursive EMA thereafter (matching 通达信 convention).
- **KDJ (9,3,3)**: RSV based on 9-day high/low range, K/D recursively smoothed.
- **RSI (6,12,24)**: Wilder's smoothing method.
- **MA5/10/20/60**: Simple moving averages.
