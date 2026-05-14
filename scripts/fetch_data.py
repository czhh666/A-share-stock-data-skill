#!/usr/bin/env python3
"""
China Stock Data Fetcher - Unified CLI for multiple stock data sources.

Supports: A-shares, ETFs, HK stocks, US stocks
Data sources: Efinance, AKShare, Tushare, PyTDX, Baostock, Yahoo Finance
Features: Auto-failover, rate limiting, circuit breaker, standardized output

Usage:
    python fetch_data.py daily 600519 -d 30
    python fetch_data.py realtime 600519 --json
    python fetch_data.py market --json
    python fetch_data.py sectors -n 10
    python fetch_data.py indices
    python fetch_data.py chip 600519
"""

import argparse
import json
import logging
import math
import os
import random
import re
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# ──────────────────────────────────────────────────────────────
# Logging setup
# ──────────────────────────────────────────────────────────────
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt="%H:%M:%S")
logger = logging.getLogger("stock_fetcher")

# ──────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────
STANDARD_COLUMNS = ["date", "open", "high", "low", "close", "volume", "amount", "pct_chg"]

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

# Cache for realtime data (avoid repeated heavy API calls)
_realtime_cache: Dict[str, Any] = {"data": None, "timestamp": 0, "ttl": 300}
_etf_realtime_cache: Dict[str, Any] = {"data": None, "timestamp": 0, "ttl": 300}
_stock_name_cache: Dict[str, str] = {}

# ──────────────────────────────────────────────────────────────
# Helper utilities
# ──────────────────────────────────────────────────────────────

def safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    """Safely convert value to float."""
    try:
        if val is None:
            return default
        if isinstance(val, str):
            val = val.strip()
            if val in ("", "-", "--"):
                return default
        try:
            if math.isnan(float(val)):
                return default
        except (ValueError, TypeError):
            pass
        return float(val)
    except (ValueError, TypeError):
        return default

def safe_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    """Safely convert value to int."""
    f_val = safe_float(val, default=None)
    if f_val is not None:
        return int(f_val)
    return default

def _is_etf_code(stock_code: str) -> bool:
    """Check if code is an ETF (51xxxx, 52xxxx, 56xxxx, 58xxxx, 15xxxx, 16xxxx, 18xxxx)."""
    etf_prefixes = ("51", "52", "56", "58", "15", "16", "18")
    return stock_code.startswith(etf_prefixes) and len(stock_code) == 6

def _is_us_code(stock_code: str) -> bool:
    """Check if code is a US stock symbol (e.g. AAPL, TSLA)."""
    code = stock_code.strip().upper()
    return bool(re.match(r'^[A-Z]{1,5}(\.[A-Z])?$', code))

def _is_hk_code(stock_code: str) -> bool:
    """Check if code is a Hong Kong stock."""
    code = stock_code.lower()
    return code.startswith("hk") or (len(code) == 5 and code.isdigit())

def random_sleep(min_s: float = 1.0, max_s: float = 3.0) -> None:
    """Random sleep to avoid rate limiting."""
    sleep_time = random.uniform(min_s, max_s)
    time.sleep(sleep_time)

# ──────────────────────────────────────────────────────────────
# Data types
# ──────────────────────────────────────────────────────────────

class RealtimeSource(Enum):
    MOOTDX = "mootdx"
    EFINANCE = "efinance"
    AKSHARE_EM = "akshare_em"
    AKSHARE_SINA = "akshare_sina"
    TENCENT = "tencent"
    TUSHARE = "tushare"
    FALLBACK = "fallback"

@dataclass
class UnifiedRealtimeQuote:
    """Unified realtime quote across all data sources."""
    code: str
    name: str = ""
    source: RealtimeSource = RealtimeSource.FALLBACK
    price: Optional[float] = None
    change_pct: Optional[float] = None
    change_amount: Optional[float] = None
    volume: Optional[int] = None
    amount: Optional[float] = None
    volume_ratio: Optional[float] = None
    turnover_rate: Optional[float] = None
    amplitude: Optional[float] = None
    open_price: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    pre_close: Optional[float] = None
    pe_ratio: Optional[float] = None
    pb_ratio: Optional[float] = None
    total_mv: Optional[float] = None
    circ_mv: Optional[float] = None
    change_60d: Optional[float] = None
    high_52w: Optional[float] = None
    low_52w: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        result = {"code": self.code, "name": self.name, "source": self.source.value}
        for f in ["price", "change_pct", "change_amount", "volume", "amount",
                  "volume_ratio", "turnover_rate", "amplitude", "open_price",
                  "high", "low", "pre_close", "pe_ratio", "pb_ratio",
                  "total_mv", "circ_mv", "change_60d", "high_52w", "low_52w"]:
            val = getattr(self, f, None)
            if val is not None:
                result[f] = val
        return result

@dataclass
class ChipDistribution:
    """Chip/cost distribution data."""
    code: str
    date: str = ""
    source: str = "akshare"
    profit_ratio: float = 0.0
    avg_cost: float = 0.0
    cost_90_low: float = 0.0
    cost_90_high: float = 0.0
    concentration_90: float = 0.0
    cost_70_low: float = 0.0
    cost_70_high: float = 0.0
    concentration_70: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code, "date": self.date, "source": self.source,
            "profit_ratio": self.profit_ratio, "avg_cost": self.avg_cost,
            "cost_90_low": self.cost_90_low, "cost_90_high": self.cost_90_high,
            "concentration_90": self.concentration_90,
            "cost_70_low": self.cost_70_low, "cost_70_high": self.cost_70_high,
            "concentration_70": self.concentration_70,
        }

    def get_chip_status(self, current_price: float) -> str:
        """Get chip status description."""
        parts = []
        if self.profit_ratio >= 0.9:
            parts.append("极度获利(>90%)")
        elif self.profit_ratio >= 0.7:
            parts.append("获利盘较高(70-90%)")
        elif self.profit_ratio >= 0.5:
            parts.append("获利盘中等(50-70%)")
        elif self.profit_ratio >= 0.3:
            parts.append("套牢盘较多(>30%)")
        else:
            parts.append("套牢盘极多(>70%)")

        if self.concentration_90 < 0.08:
            parts.append("筹码高度集中")
        elif self.concentration_90 < 0.15:
            parts.append("筹码较集中")
        elif self.concentration_90 < 0.25:
            parts.append("筹码分散中等")
        else:
            parts.append("筹码较分散")

        if current_price > 0 and self.avg_cost > 0:
            cost_diff = (current_price - self.avg_cost) / self.avg_cost * 100
            if cost_diff > 20:
                parts.append(f"股价高于成本{cost_diff:.1f}%")
            elif cost_diff > 5:
                parts.append(f"股价略高于成本{cost_diff:.1f}%")
            elif cost_diff > -5:
                parts.append("股价接近平均成本")
            else:
                parts.append(f"股价低于成本{abs(cost_diff):.1f}%")
        return " | ".join(parts)

# ──────────────────────────────────────────────────────────────
# Base Fetcher (Strategy Pattern)
# ──────────────────────────────────────────────────────────────

class DataFetchError(Exception):
    """Data fetch exception."""
    pass

class RateLimitError(DataFetchError):
    """API rate limit exception."""
    pass

class BaseFetcher(ABC):
    """Abstract base for all data source fetchers."""
    name: str = "BaseFetcher"
    priority: int = 99

    @abstractmethod
    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        """Fetch raw data from specific source."""
        pass

    @abstractmethod
    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        """Normalize to standard format: date, open, high, low, close, volume, amount, pct_chg."""
        pass

    def get_daily_data(self, stock_code: str, start_date: Optional[str] = None,
                       end_date: Optional[str] = None, days: int = 30) -> pd.DataFrame:
        """Get daily K-line data with indicators."""
        if end_date is None:
            end_date = datetime.now().strftime("%Y-%m-%d")
        if start_date is None:
            start_dt = datetime.strptime(end_date, "%Y-%m-%d") - timedelta(days=days * 2)
            start_date = start_dt.strftime("%Y-%m-%d")

        logger.info(f"[{self.name}] Fetching {stock_code}: {start_date} ~ {end_date}")

        raw_df = self._fetch_raw_data(stock_code, start_date, end_date)
        if raw_df is None or raw_df.empty:
            raise DataFetchError(f"[{self.name}] No data for {stock_code}")

        df = self._normalize_data(raw_df, stock_code)
        df = self._clean_data(df)
        df = self._calculate_indicators(df)

        logger.info(f"[{self.name}] {stock_code} success: {len(df)} rows")
        return df

    def _clean_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """Clean and validate data."""
        df = df.copy()
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"])
        for col in ["open", "high", "low", "close", "volume", "amount", "pct_chg"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.dropna(subset=["close", "volume"])
        df = df.sort_values("date", ascending=True).reset_index(drop=True)
        return df

    def _ema(self, series: pd.Series, period: int) -> pd.Series:
        """EMA with SMA seeding (通达信/同花顺 convention)."""
        s = series.copy()
        result = pd.Series(np.nan, index=s.index)
        # Use SMA as first EMA seed
        seed_idx = s.first_valid_index()
        if seed_idx is None:
            return result
        seed_pos = s.index.get_loc(seed_idx)
        k = 2.0 / (period + 1)
        # Fill EMA before enough data: use SMA, then EMA
        sma = s.rolling(window=period, min_periods=1).mean()
        prev_ema = None
        for i in range(len(s)):
            val = s.iloc[i]
            if pd.isna(val):
                continue
            if prev_ema is None:
                prev_ema = val
                result.iloc[i] = prev_ema
            else:
                prev_ema = val * k + prev_ema * (1 - k)
                result.iloc[i] = prev_ema
        return result

    def _calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculate technical indicators: MA, volume_ratio, MACD, KDJ, RSI."""
        close = df["close"]

        # Moving averages
        df["ma5"] = close.rolling(window=5, min_periods=1).mean().round(2)
        df["ma10"] = close.rolling(window=10, min_periods=1).mean().round(2)
        df["ma20"] = close.rolling(window=20, min_periods=1).mean().round(2)
        df["ma60"] = close.rolling(window=60, min_periods=1).mean().round(2)

        # Volume ratio: today_vol / avg_vol_5
        avg_vol_5 = df["volume"].rolling(window=5, min_periods=1).mean()
        df["volume_ratio"] = (df["volume"] / avg_vol_5.shift(1)).fillna(1.0).round(2)

        # ── MACD (12, 26, 9) ──
        # Use SMA as initial EMA seed (matching 通达信/同花顺 convention)
        df["dif"] = (self._ema(close, 12) - self._ema(close, 26)).round(3)
        df["dea"] = self._ema(df["dif"], 9).round(3)
        df["macd"] = (2 * (df["dif"] - df["dea"])).round(3)

        # ── KDJ (9, 3, 3) ──
        low_n = df["low"].rolling(window=9, min_periods=1).min()
        high_n = df["high"].rolling(window=9, min_periods=1).max()
        rsv = ((close - low_n) / (high_n - low_n + 1e-10) * 100).fillna(50)
        # Recursive EMA for K and D
        k_values = [50.0]
        d_values = [50.0]
        for i in range(1, len(df)):
            k_values.append(2/3 * k_values[i-1] + 1/3 * rsv.iloc[i])
            d_values.append(2/3 * d_values[i-1] + 1/3 * k_values[i])
        df["k"] = [round(v, 2) for v in k_values]
        df["d"] = [round(v, 2) for v in d_values]
        df["j"] = [round(3*k - 2*d, 2) for k, d in zip(k_values, d_values)]

        # ── RSI (6, 12, 24) ──
        delta = close.diff()
        for period in [6, 12, 24]:
            gain = delta.clip(lower=0)
            loss = (-delta).clip(lower=0)
            avg_gain = gain.ewm(alpha=1/period, adjust=False).mean()
            avg_loss = loss.ewm(alpha=1/period, adjust=False).mean()
            rs = avg_gain / (avg_loss + 1e-10)
            df[f"rsi{period}"] = (100 - 100 / (1 + rs)).round(2)

        return df

# ──────────────────────────────────────────────────────────────
# Fetcher 1: Efinance (Priority 0, free, no token)
# ──────────────────────────────────────────────────────────────

class EfinanceFetcher(BaseFetcher):
    name = "EfinanceFetcher"
    priority = int(os.getenv("EFINANCE_PRIORITY", "0"))

    def __init__(self):
        self._last_request_time: Optional[float] = None

    def _enforce_rate_limit(self):
        if self._last_request_time is not None:
            elapsed = time.time() - self._last_request_time
            if elapsed < 1.5:
                time.sleep(1.5 - elapsed)
        random_sleep(1.5, 3.0)
        self._last_request_time = time.time()

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        if _is_us_code(stock_code):
            raise DataFetchError(f"Efinance does not support US stock {stock_code}")

        import efinance as ef
        self._enforce_rate_limit()
        beg = start_date.replace("-", "")
        end = end_date.replace("-", "")

        if _is_etf_code(stock_code):
            logger.info(f"Efinance ETF: ef.fund.get_quote_history({stock_code})")
            df = ef.fund.get_quote_history(fund_code=stock_code)
            if df is not None and not df.empty and "日期" in df.columns:
                mask = (df["日期"] >= start_date) & (df["日期"] <= end_date)
                df = df[mask].copy()
            return df
        else:
            logger.info(f"Efinance stock: ef.stock.get_quote_history({stock_code}, {beg}, {end})")
            return ef.stock.get_quote_history(stock_codes=stock_code, beg=beg, end=end, klt=101, fqt=1)

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        df = df.copy()
        column_mapping = {
            "日期": "date", "开盘": "open", "收盘": "close",
            "最高": "high", "最低": "low", "成交量": "volume",
            "成交额": "amount", "涨跌幅": "pct_chg",
            "股票代码": "code", "股票名称": "name",
            "基金代码": "code", "基金名称": "name", "单位净值": "close",
        }
        df = df.rename(columns=column_mapping)

        # ETF data may only have close/unit NAV
        if "close" in df.columns and "open" not in df.columns:
            df["open"] = df["close"]
            df["high"] = df["close"]
            df["low"] = df["close"]

        if "volume" not in df.columns:
            df["volume"] = 0
        if "amount" not in df.columns:
            df["amount"] = 0
        if "code" not in df.columns:
            df["code"] = stock_code

        keep_cols = ["code"] + STANDARD_COLUMNS
        existing = [c for c in keep_cols if c in df.columns]
        return df[existing]

    def get_realtime_quote(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        if _is_us_code(stock_code):
            return None
        import efinance as ef

        current_time = time.time()
        global _realtime_cache
        if _realtime_cache["data"] is not None and current_time - _realtime_cache["timestamp"] < _realtime_cache["ttl"]:
            df = _realtime_cache["data"]
        else:
            self._enforce_rate_limit()
            logger.info("ef.stock.get_realtime_quotes()")
            df = ef.stock.get_realtime_quotes()
            _realtime_cache["data"] = df
            _realtime_cache["timestamp"] = current_time

        if df is None or df.empty:
            return None

        code_col = "股票代码" if "股票代码" in df.columns else "code"
        row = df[df[code_col] == stock_code]
        if row.empty:
            return None
        row = row.iloc[0]

        name_col = "股票名称" if "股票名称" in df.columns else "name"
        price_col = "最新价" if "最新价" in df.columns else "price"
        pct_col = "涨跌幅" if "涨跌幅" in df.columns else "pct_chg"
        chg_col = "涨跌额" if "涨跌额" in df.columns else "change"
        vol_col = "成交量" if "成交量" in df.columns else "volume"
        amt_col = "成交额" if "成交额" in df.columns else "amount"
        turn_col = "换手率" if "换手率" in df.columns else "turnover_rate"
        amp_col = "振幅" if "振幅" in df.columns else "amplitude"
        high_col = "最高" if "最高" in df.columns else "high"
        low_col = "最低" if "最低" in df.columns else "low"
        open_col = "今开" if "今开" in df.columns else "open"
        vr_col = "量比" if "量比" in df.columns else "volume_ratio"
        pe_col = "市盈率" if "市盈率" in df.columns else "pe_ratio"
        mv_col = "总市值" if "总市值" in df.columns else "total_mv"
        cmv_col = "流通市值" if "流通市值" in df.columns else "circ_mv"

        return UnifiedRealtimeQuote(
            code=stock_code, name=str(row.get(name_col, "")),
            source=RealtimeSource.EFINANCE,
            price=safe_float(row.get(price_col)),
            change_pct=safe_float(row.get(pct_col)),
            change_amount=safe_float(row.get(chg_col)),
            volume=safe_int(row.get(vol_col)),
            amount=safe_float(row.get(amt_col)),
            turnover_rate=safe_float(row.get(turn_col)),
            amplitude=safe_float(row.get(amp_col)),
            high=safe_float(row.get(high_col)),
            low=safe_float(row.get(low_col)),
            open_price=safe_float(row.get(open_col)),
            volume_ratio=safe_float(row.get(vr_col)),
            pe_ratio=safe_float(row.get(pe_col)),
            total_mv=safe_float(row.get(mv_col)),
            circ_mv=safe_float(row.get(cmv_col)),
        )

# ──────────────────────────────────────────────────────────────
# Fetcher 2: AKShare (Priority 1, free, most comprehensive)
# ──────────────────────────────────────────────────────────────

class AkshareFetcher(BaseFetcher):
    name = "AkshareFetcher"
    priority = int(os.getenv("AKSHARE_PRIORITY", "1"))

    def __init__(self):
        self._last_request_time: Optional[float] = None

    def _enforce_rate_limit(self):
        if self._last_request_time is not None:
            elapsed = time.time() - self._last_request_time
            if elapsed < 1.0:
                time.sleep(1.0 - elapsed)
        random_sleep(1.0, 2.5)
        self._last_request_time = time.time()

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        self._enforce_rate_limit()
        if _is_us_code(stock_code):
            return self._fetch_us_data(stock_code, start_date, end_date)
        elif _is_hk_code(stock_code):
            return self._fetch_hk_data(stock_code, start_date, end_date)
        elif _is_etf_code(stock_code):
            return self._fetch_etf_data(stock_code, start_date, end_date)
        else:
            return self._fetch_stock_data(stock_code, start_date, end_date)

    def _fetch_stock_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        import akshare as ak
        logger.info(f"ak.stock_zh_a_hist(symbol={stock_code}, period=daily, adjust=qfq)")
        df = ak.stock_zh_a_hist(
            symbol=stock_code, period="daily",
            start_date=start_date.replace("-", ""),
            end_date=end_date.replace("-", ""),
            adjust="qfq"
        )
        return df

    def _fetch_etf_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        import akshare as ak
        logger.info(f"ak.fund_etf_hist_em(symbol={stock_code})")
        df = ak.fund_etf_hist_em(symbol=stock_code, period="daily",
                                  start_date=start_date.replace("-", ""),
                                  end_date=end_date.replace("-", ""), adjust="qfq")
        return df

    def _fetch_us_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        import akshare as ak
        symbol = stock_code.strip().upper()
        logger.info(f"ak.stock_us_daily(symbol={symbol}, adjust=qfq)")
        df = ak.stock_us_daily(symbol=symbol, adjust="qfq")
        if df is not None and not df.empty:
            df["date"] = pd.to_datetime(df["date"])
            start_dt = pd.to_datetime(start_date)
            end_dt = pd.to_datetime(end_date)
            df = df[(df["date"] >= start_dt) & (df["date"] <= end_dt)]
            # Rename for normalize
            rename_map = {"date": "日期", "open": "开盘", "high": "最高",
                          "low": "最低", "close": "收盘", "volume": "成交量"}
            df = df.rename(columns=rename_map)
            if "收盘" in df.columns:
                df["涨跌幅"] = df["收盘"].pct_change() * 100
                df["涨跌幅"] = df["涨跌幅"].fillna(0)
            df["成交额"] = df.get("成交量", 0) * df.get("收盘", 0)
        return df

    def _fetch_hk_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        import akshare as ak
        code = stock_code.lower().replace("hk", "").zfill(5)
        logger.info(f"ak.stock_hk_hist(symbol={code})")
        df = ak.stock_hk_hist(symbol=code, period="daily",
                               start_date=start_date.replace("-", ""),
                               end_date=end_date.replace("-", ""), adjust="qfq")
        return df

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        df = df.copy()
        column_mapping = {
            "日期": "date", "开盘": "open", "收盘": "close",
            "最高": "high", "最低": "low", "成交量": "volume",
            "成交额": "amount", "涨跌幅": "pct_chg",
        }
        df = df.rename(columns=column_mapping)
        df["code"] = stock_code
        keep_cols = ["code"] + STANDARD_COLUMNS
        existing = [c for c in keep_cols if c in df.columns]
        return df[existing]

    def get_realtime_quote(self, stock_code: str, source: str = "em") -> Optional[UnifiedRealtimeQuote]:
        if _is_us_code(stock_code):
            return None
        if source == "sina":
            return self._get_stock_realtime_sina(stock_code)
        elif source == "tencent":
            return self._get_stock_realtime_tencent(stock_code)
        else:
            return self._get_stock_realtime_em(stock_code)

    def _get_stock_realtime_em(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        import akshare as ak
        global _realtime_cache
        current_time = time.time()
        if _realtime_cache["data"] is not None and current_time - _realtime_cache["timestamp"] < _realtime_cache["ttl"]:
            df = _realtime_cache["data"]
        else:
            self._enforce_rate_limit()
            logger.info("ak.stock_zh_a_spot_em()")
            df = ak.stock_zh_a_spot_em()
            _realtime_cache["data"] = df
            _realtime_cache["timestamp"] = current_time

        if df is None or df.empty:
            return None
        row = df[df["代码"] == stock_code]
        if row.empty:
            return None
        row = row.iloc[0]

        return UnifiedRealtimeQuote(
            code=stock_code, name=str(row.get("名称", "")),
            source=RealtimeSource.AKSHARE_EM,
            price=safe_float(row.get("最新价")),
            change_pct=safe_float(row.get("涨跌幅")),
            change_amount=safe_float(row.get("涨跌额")),
            volume=safe_int(row.get("成交量")),
            amount=safe_float(row.get("成交额")),
            volume_ratio=safe_float(row.get("量比")),
            turnover_rate=safe_float(row.get("换手率")),
            amplitude=safe_float(row.get("振幅")),
            open_price=safe_float(row.get("今开")),
            high=safe_float(row.get("最高")),
            low=safe_float(row.get("最低")),
            pe_ratio=safe_float(row.get("市盈率-动态")),
            pb_ratio=safe_float(row.get("市净率")),
            total_mv=safe_float(row.get("总市值")),
            circ_mv=safe_float(row.get("流通市值")),
            change_60d=safe_float(row.get("60日涨跌幅")),
            high_52w=safe_float(row.get("52周最高")),
            low_52w=safe_float(row.get("52周最低")),
        )

    def _get_stock_realtime_sina(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        import requests
        prefix = "sh" if stock_code.startswith(("6", "5", "9")) else "sz"
        symbol = f"{prefix}{stock_code}"
        url = f"http://hq.sinajs.cn/list={symbol}"
        headers = {"Referer": "http://finance.sina.com.cn", "User-Agent": random.choice(USER_AGENTS)}
        self._enforce_rate_limit()
        resp = requests.get(url, headers=headers, timeout=10)
        resp.encoding = "gbk"
        if resp.status_code != 200:
            return None
        content = resp.text.strip()
        if '=""' in content or not content:
            return None
        data_start = content.find('"')
        data_end = content.rfind('"')
        if data_start == -1 or data_end == -1:
            return None
        fields = content[data_start+1:data_end].split(",")
        if len(fields) < 32:
            return None

        price = safe_float(fields[3])
        pre_close = safe_float(fields[2])
        change_pct = None
        change_amount = None
        if price and pre_close and pre_close > 0:
            change_amount = price - pre_close
            change_pct = (change_amount / pre_close) * 100

        return UnifiedRealtimeQuote(
            code=stock_code, name=fields[0], source=RealtimeSource.AKSHARE_SINA,
            price=price, change_pct=change_pct, change_amount=change_amount,
            volume=safe_int(fields[8]), amount=safe_float(fields[9]),
            open_price=safe_float(fields[1]), high=safe_float(fields[4]),
            low=safe_float(fields[5]), pre_close=pre_close,
        )

    def _get_stock_realtime_tencent(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        import requests
        prefix = "sh" if stock_code.startswith(("6", "5", "9")) else "sz"
        symbol = f"{prefix}{stock_code}"
        url = f"http://qt.gtimg.cn/q={symbol}"
        headers = {"Referer": "http://finance.qq.com", "User-Agent": random.choice(USER_AGENTS)}
        self._enforce_rate_limit()
        resp = requests.get(url, headers=headers, timeout=10)
        resp.encoding = "gbk"
        if resp.status_code != 200:
            return None
        content = resp.text.strip()
        if '=""' in content or not content:
            return None
        data_start = content.find('"')
        data_end = content.rfind('"')
        if data_start == -1 or data_end == -1:
            return None
        fields = content[data_start+1:data_end].split("~")
        if len(fields) < 45:
            return None

        return UnifiedRealtimeQuote(
            code=stock_code, name=fields[1] if len(fields) > 1 else "",
            source=RealtimeSource.TENCENT,
            price=safe_float(fields[3]), change_pct=safe_float(fields[32]),
            change_amount=safe_float(fields[31]) if len(fields) > 31 else None,
            volume=safe_int(fields[6]) * 100 if fields[6] else None,
            open_price=safe_float(fields[5]),
            high=safe_float(fields[34]) if len(fields) > 34 else None,
            pre_close=safe_float(fields[4]),
            turnover_rate=safe_float(fields[38]) if len(fields) > 38 else None,
            amplitude=safe_float(fields[43]) if len(fields) > 43 else None,
            volume_ratio=safe_float(fields[49]) if len(fields) > 49 else None,
            pe_ratio=safe_float(fields[39]) if len(fields) > 39 else None,
            pb_ratio=safe_float(fields[46]) if len(fields) > 46 else None,
            circ_mv=safe_float(fields[44]) * 1e8 if len(fields) > 44 and fields[44] else None,
            total_mv=safe_float(fields[45]) * 1e8 if len(fields) > 45 and fields[45] else None,
        )

    def get_chip_distribution(self, stock_code: str) -> Optional[ChipDistribution]:
        if _is_us_code(stock_code) or _is_etf_code(stock_code):
            return None
        import akshare as ak
        try:
            self._enforce_rate_limit()
            logger.info(f"ak.stock_cyq_em(symbol={stock_code})")
            df = ak.stock_cyq_em(symbol=stock_code)
            if df.empty:
                return None
            latest = df.iloc[-1]
            return ChipDistribution(
                code=stock_code, date=str(latest.get("日期", "")),
                profit_ratio=safe_float(latest.get("获利比例")) or 0.0,
                avg_cost=safe_float(latest.get("平均成本")) or 0.0,
                cost_90_low=safe_float(latest.get("90成本-低")) or 0.0,
                cost_90_high=safe_float(latest.get("90成本-高")) or 0.0,
                concentration_90=safe_float(latest.get("90集中度")) or 0.0,
                cost_70_low=safe_float(latest.get("70成本-低")) or 0.0,
                cost_70_high=safe_float(latest.get("70成本-高")) or 0.0,
                concentration_70=safe_float(latest.get("70集中度")) or 0.0,
            )
        except Exception as e:
            logger.error(f"Chip distribution fetch failed: {e}")
            return None

    def get_main_indices(self) -> Optional[List[Dict[str, Any]]]:
        import akshare as ak
        try:
            self._enforce_rate_limit()
            df = ak.stock_zh_index_spot_sina()
            indices_map = {
                "sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指",
                "sh000688": "科创50", "sh000016": "上证50", "sh000300": "沪深300",
            }
            results = []
            for code, name in indices_map.items():
                row = df[df["代码"] == code]
                if row.empty:
                    continue
                row = row.iloc[0]
                current = safe_float(row.get("最新价", 0))
                prev_close = safe_float(row.get("昨收", 0))
                high = safe_float(row.get("最高", 0))
                low = safe_float(row.get("最低", 0))
                amp = ((high - low) / prev_close * 100) if prev_close > 0 else 0.0
                results.append({
                    "code": code, "name": name, "current": current,
                    "change": safe_float(row.get("涨跌额", 0)),
                    "change_pct": safe_float(row.get("涨跌幅", 0)),
                    "open": safe_float(row.get("今开", 0)),
                    "high": high, "low": low, "prev_close": prev_close,
                    "volume": safe_float(row.get("成交量", 0)),
                    "amount": safe_float(row.get("成交额", 0)), "amplitude": amp,
                })
            return results
        except Exception as e:
            logger.error(f"Index fetch failed: {e}")
            return None

    def get_market_stats(self) -> Optional[Dict[str, Any]]:
        import akshare as ak
        try:
            self._enforce_rate_limit()
            df = ak.stock_zh_a_spot_em()
            if df is None or df.empty:
                return None
            change_col = "涨跌幅"
            if change_col in df.columns:
                df[change_col] = pd.to_numeric(df[change_col], errors="coerce")
                stats = {
                    "up_count": int(len(df[df[change_col] > 0])),
                    "down_count": int(len(df[df[change_col] < 0])),
                    "flat_count": int(len(df[df[change_col] == 0])),
                    "limit_up_count": int(len(df[df[change_col] >= 9.9])),
                    "limit_down_count": int(len(df[df[change_col] <= -9.9])),
                    "total_amount": 0.0,
                }
                amt_col = "成交额"
                if amt_col in df.columns:
                    df[amt_col] = pd.to_numeric(df[amt_col], errors="coerce")
                    stats["total_amount"] = float(df[amt_col].sum() / 1e8)
                return stats
            return None
        except Exception as e:
            logger.error(f"Market stats fetch failed: {e}")
            return None

    def get_sector_rankings(self, n: int = 5) -> Optional[Tuple[List[Dict], List[Dict]]]:
        import akshare as ak
        try:
            self._enforce_rate_limit()
            df = ak.stock_board_industry_name_em()
            if df is None or df.empty:
                return None
            change_col = "涨跌幅"
            if change_col in df.columns:
                df[change_col] = pd.to_numeric(df[change_col], errors="coerce")
                df = df.dropna(subset=[change_col])
                top = df.nlargest(n, change_col)
                bottom = df.nsmallest(n, change_col)
                top_sectors = [{"name": row["板块名称"], "change_pct": float(row[change_col])}
                               for _, row in top.iterrows()]
                bottom_sectors = [{"name": row["板块名称"], "change_pct": float(row[change_col])}
                                  for _, row in bottom.iterrows()]
                return top_sectors, bottom_sectors
            return None
        except Exception as e:
            logger.error(f"Sector rankings fetch failed: {e}")
            return None

# ──────────────────────────────────────────────────────────────
# Fetcher 3: Tushare Pro (Priority 2, needs token)
# ──────────────────────────────────────────────────────────────

class TushareFetcher(BaseFetcher):
    name = "TushareFetcher"
    priority = int(os.getenv("TUSHARE_PRIORITY", "2"))

    def __init__(self):
        self._api = None
        self._call_count = 0
        self._minute_start: Optional[float] = None
        self._init_api()
        if os.getenv("TUSHARE_TOKEN") and self._api is not None:
            self.priority = -1

    def _init_api(self):
        token = os.getenv("TUSHARE_TOKEN", "")
        if not token:
            logger.debug("Tushare token not set, skipping")
            return
        try:
            import tushare as ts
            ts.set_token(token)
            self._api = ts.pro_api()
            logger.info("Tushare API initialized")
        except Exception as e:
            logger.warning(f"Tushare API init failed: {e}")
            self._api = None

    def is_available(self) -> bool:
        return self._api is not None

    def _check_rate_limit(self):
        if not self.is_available():
            raise DataFetchError("Tushare not available")
        current_time = time.time()
        if self._minute_start is None:
            self._minute_start = current_time
            self._call_count = 0
        elif current_time - self._minute_start >= 60:
            self._minute_start = current_time
            self._call_count = 0
        if self._call_count >= 80:
            elapsed = current_time - self._minute_start
            sleep_time = max(0, 60 - elapsed) + 1
            logger.warning(f"Tushare rate limit, waiting {sleep_time:.1f}s")
            time.sleep(sleep_time)
            self._minute_start = time.time()
            self._call_count = 0
        self._call_count += 1

    def _convert_code(self, stock_code: str) -> str:
        code = stock_code.strip()
        if "." in code:
            return code.upper()
        if code.startswith(("600", "601", "603", "688")):
            return f"{code}.SH"
        elif code.startswith(("000", "002", "300")):
            return f"{code}.SZ"
        return f"{code}.SZ"

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        if not self.is_available():
            raise DataFetchError("Tushare not initialized")
        if _is_us_code(stock_code):
            raise DataFetchError(f"Tushare does not support US stock {stock_code}")

        self._check_rate_limit()
        ts_code = self._convert_code(stock_code)
        ts_start = start_date.replace("-", "")
        ts_end = end_date.replace("-", "")
        logger.info(f"tushare daily({ts_code}, {ts_start}, {ts_end})")
        return self._api.daily(ts_code=ts_code, start_date=ts_start, end_date=ts_end)

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        df = df.copy()
        df = df.rename(columns={"trade_date": "date", "vol": "volume"})
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
        if "volume" in df.columns:
            df["volume"] = df["volume"] * 100  # lots -> shares
        if "amount" in df.columns:
            df["amount"] = df["amount"] * 1000  # thousand -> yuan
        df["code"] = stock_code
        keep_cols = ["code"] + STANDARD_COLUMNS
        existing = [c for c in keep_cols if c in df.columns]
        return df[existing]

# ──────────────────────────────────────────────────────────────
# Fetcher 4: Baostock (Priority 3, free)
# ──────────────────────────────────────────────────────────────

class BaostockFetcher(BaseFetcher):
    name = "BaostockFetcher"
    priority = int(os.getenv("BAOSTOCK_PRIORITY", "3"))

    def _convert_code(self, stock_code: str) -> str:
        code = stock_code.strip()
        if code.startswith(("600", "601", "603", "688")):
            return f"sh.{code}"
        elif code.startswith(("000", "002", "300")):
            return f"sz.{code}"
        return f"sz.{code}"

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        if _is_us_code(stock_code):
            raise DataFetchError(f"Baostock does not support US stock {stock_code}")
        import baostock as bs
        bs.login()
        try:
            bs_code = self._convert_code(stock_code)
            logger.info(f"baostock query_history_k_data_plus({bs_code})")
            rs = bs.query_history_k_data_plus(
                bs_code,
                "date,open,high,low,close,volume,amount,pctChg",
                start_date=start_date.replace("-", ""),
                end_date=end_date.replace("-", ""),
                frequency="d", adjustflag="2"
            )
            data_list = []
            while (rs.error_code == "0") & rs.next():
                data_list.append(rs.get_row_data())
            df = pd.DataFrame(data_list, columns=rs.fields)
            if df.empty:
                return df
            return df.rename(columns={"pctChg": "pct_chg"})
        finally:
            bs.logout()

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        df = df.copy()
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"])
        df["code"] = stock_code
        keep_cols = ["code"] + STANDARD_COLUMNS
        existing = [c for c in keep_cols if c in df.columns]
        return df[existing]

# ──────────────────────────────────────────────────────────────
# Fetcher 5: Yahoo Finance (Priority 4, free, global)
# ──────────────────────────────────────────────────────────────

class YfinanceFetcher(BaseFetcher):
    name = "YfinanceFetcher"
    priority = int(os.getenv("YFINANCE_PRIORITY", "4"))

    def _convert_code(self, stock_code: str) -> str:
        code = stock_code.strip().upper()
        if re.match(r'^[A-Z]{1,5}(\.[A-Z])?$', code):
            return code
        if code.startswith("HK"):
            hk_code = code[2:].lstrip("0") or "0"
            return f"{hk_code.zfill(4)}.HK"
        if ".SS" in code or ".SZ" in code or ".HK" in code:
            return code
        code = code.replace(".SH", "")
        if code.startswith(("600", "601", "603", "688")):
            return f"{code}.SS"
        elif code.startswith(("000", "002", "300")):
            return f"{code}.SZ"
        return f"{code}.SZ"

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        import yfinance as yf
        yf_code = self._convert_code(stock_code)
        logger.info(f"yfinance.download({yf_code}, {start_date}, {end_date})")
        df = yf.download(tickers=yf_code, start=start_date, end=end_date,
                         progress=False, auto_adjust=True)
        if df.empty:
            raise DataFetchError(f"Yahoo Finance no data for {stock_code}")
        return df

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        df = df.copy()
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.reset_index()
        df = df.rename(columns={"Date": "date", "Open": "open", "High": "high",
                                 "Low": "low", "Close": "close", "Volume": "volume"})
        if "close" in df.columns:
            df["pct_chg"] = df["close"].pct_change() * 100
            df["pct_chg"] = df["pct_chg"].fillna(0).round(2)
        if "volume" in df.columns and "close" in df.columns:
            df["amount"] = df["volume"] * df["close"]
        else:
            df["amount"] = 0
        df["code"] = stock_code
        keep_cols = ["code"] + STANDARD_COLUMNS
        existing = [c for c in keep_cols if c in df.columns]
        return df[existing]

    def get_realtime_quote(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        if not _is_us_code(stock_code):
            return None
        import yfinance as yf
        try:
            symbol = stock_code.strip().upper()
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="2d")
            if hist.empty:
                return None
            today = hist.iloc[-1]
            prev = hist.iloc[-2] if len(hist) > 1 else today
            price = float(today["Close"])
            prev_close = float(prev["Close"])
            change_pct = ((price - prev_close) / prev_close * 100) if prev_close > 0 else 0
            name = symbol
            try:
                name = ticker.info.get("shortName", symbol)
            except Exception:
                pass
            return UnifiedRealtimeQuote(
                code=symbol, name=name, source=RealtimeSource.FALLBACK,
                price=price, change_pct=round(change_pct, 2),
                change_amount=round(price - prev_close, 4),
                volume=int(today["Volume"]),
                open_price=float(today["Open"]),
                high=float(today["High"]), low=float(today["Low"]),
                pre_close=prev_close,
            )
        except Exception as e:
            logger.warning(f"Yfinance realtime failed for {stock_code}: {e}")
            return None


# ──────────────────────────────────────────────────────────────
# Fetcher 6: mootdx (Priority -1, TCP直连通达信, 最高优先级)
# ──────────────────────────────────────────────────────────────

class MootdxFetcher(BaseFetcher):
    """mootdx 通达信 TCP 行情数据源 — 延迟最低, 不封 IP, 五档盘口+逐笔成交."""
    name = "MootdxFetcher"
    priority = int(os.getenv("MOOTDX_PRIORITY", "-1"))

    def _convert_code(self, stock_code: str) -> tuple:
        code = stock_code.strip()
        if code.startswith(("600", "601", "603", "688")):
            return 1, code
        elif code.startswith(("000", "002", "300", "301")):
            return 0, code
        return 0, code

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        if _is_us_code(stock_code) or _is_hk_code(stock_code):
            raise DataFetchError(f"mootdx 不支持美股/港股 {stock_code}")
        try:
            from mootdx.quotes import Quotes
            client = Quotes.factory(market="std")
            market, code = self._convert_code(stock_code)
            df = client.bars(symbol=code, frequency=9, start=0, offset=300)
            if df is None or df.empty:
                raise DataFetchError(f"mootdx 无 {stock_code} K线数据")
            df = df.rename(columns={"open": "开盘", "high": "最高", "low": "最低",
                                     "close": "收盘", "volume": "成交量", "amount": "成交额"})
            df["日期"] = df.index.astype(str)
            # Filter date range
            df = df[(df["日期"] >= start_date) & (df["日期"] <= end_date)]
            if "涨跌幅" not in df.columns and "收盘" in df.columns:
                df["涨跌幅"] = df["收盘"].pct_change() * 100
                df["涨跌幅"] = df["涨跌幅"].fillna(0)
            return df
        except ImportError:
            raise DataFetchError("mootdx 未安装, pip install mootdx")

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        df = df.copy()
        df = df.rename(columns={"日期": "date", "开盘": "open", "收盘": "close",
                                 "最高": "high", "最低": "low", "成交量": "volume",
                                 "成交额": "amount", "涨跌幅": "pct_chg"})
        if "amount" not in df.columns:
            df["amount"] = 0
        df["code"] = stock_code
        keep_cols = ["code"] + STANDARD_COLUMNS
        existing = [c for c in keep_cols if c in df.columns]
        return df[existing]

    def get_realtime_quote(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        if _is_us_code(stock_code):
            return None
        try:
            from mootdx.quotes import Quotes
            client = Quotes.factory(market="std")
            data = client.quotes(symbol=stock_code)
            if data is None or (hasattr(data, 'empty') and data.empty) or len(data) == 0:
                return None
            row = data[0] if isinstance(data, list) else data.iloc[0] if hasattr(data, 'iloc') else data
            price = safe_float(row.get("price", row.get("last_close", 0)))
            pre_close = safe_float(row.get("last_close", safe_float(row.get("昨收", 0))))
            chg_pct = None
            chg_amt = None
            if price and pre_close and pre_close > 0:
                chg_amt = price - pre_close
                chg_pct = (chg_amt / pre_close) * 100
            return UnifiedRealtimeQuote(
                code=stock_code,
                name=str(row.get("name", row.get("股票名称", ""))),
                source=RealtimeSource.MOOTDX,
                price=price, change_pct=round(chg_pct, 2) if chg_pct else None,
                change_amount=round(chg_amt, 2) if chg_amt else None,
                volume=safe_int(row.get("vol", row.get("成交量"))),
                amount=safe_float(row.get("amount", row.get("成交额"))),
                high=safe_float(row.get("high", row.get("最高"))),
                low=safe_float(row.get("low", row.get("最低"))),
                open_price=safe_float(row.get("open", row.get("今开"))),
                pre_close=pre_close,
            )
        except ImportError:
            return None
        except Exception as e:
            logger.warning(f"mootdx realtime failed: {e}")
            return None


# ──────────────────────────────────────────────────────────────
# Data Fetcher Manager (Auto-failover)
# ──────────────────────────────────────────────────────────────

class CacheManager:
    """JSON file-based cache for daily K-line data.

    Stores in ./cache/ relative to this script. Raw OHLCV data only.
    Indicators are recalculated fresh from the full merged dataset.
    """

    def __init__(self, cache_dir: Optional[str] = None):
        if cache_dir:
            self._dir = Path(cache_dir)
        else:
            self._dir = Path(__file__).parent.parent / "cache"
        self._dir.mkdir(parents=True, exist_ok=True)
        self._memory: Dict[str, Dict[str, Any]] = {}
        logger.info(f"Cache dir: {self._dir}")

    def _file_path(self, stock_code: str) -> Path:
        safe = stock_code.replace("/", "_").replace("\\", "_")
        return self._dir / f"{safe}.json"

    def load(self, stock_code: str) -> Optional[Dict[str, Any]]:
        if stock_code in self._memory:
            return self._memory[stock_code]
        path = self._file_path(stock_code)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._memory[stock_code] = data
            return data
        except (json.JSONDecodeError, IOError) as e:
            logger.warning(f"Cache read error {stock_code}: {e}")
            return None

    def save(self, stock_code: str, source: str, df: pd.DataFrame):
        cached = self.load(stock_code) or {}
        days = cached.get("days", {})
        skip = {"ma5", "ma10", "ma20", "ma60", "volume_ratio",
                "dif", "dea", "macd", "k", "d", "j",
                "rsi6", "rsi12", "rsi24"}
        for _, row in df.iterrows():
            d = row.to_dict()
            ds = str(d.get("date", ""))[:10]
            if ds:
                clean = {}
                for k, v in d.items():
                    if k in skip:
                        continue
                    if isinstance(v, (pd.Timestamp, datetime)):
                        v = str(v)[:10]
                    elif isinstance(v, np.integer):
                        v = int(v)
                    elif isinstance(v, np.floating):
                        if np.isnan(v):
                            continue
                        v = float(v)
                    if v is None:
                        continue
                    clean[k] = v
                days[ds] = clean
        cached["days"] = days
        cached["code"] = stock_code
        cached["source"] = source
        cached["last_updated"] = datetime.now().isoformat()
        self._file_path(stock_code).write_text(
            json.dumps(cached, ensure_ascii=False, indent=1), encoding="utf-8")
        self._memory[stock_code] = cached
        logger.info(f"Cache saved: {stock_code} ({len(days)} days)")

    def get_cached_df(self, stock_code: str, start_date: str,
                      end_date: str) -> Optional[pd.DataFrame]:
        data = self.load(stock_code)
        if not data or "days" not in data:
            return None
        days = data["days"]
        start_dt = pd.to_datetime(start_date)
        end_dt = pd.to_datetime(end_date)
        rows = [row for d, row in days.items()
                if start_dt <= pd.to_datetime(d) <= end_dt]
        if not rows:
            return None
        df = pd.DataFrame(rows)
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"])
        return df

    def get_cached_source(self, stock_code: str) -> Optional[str]:
        data = self.load(stock_code)
        return data.get("source") if data else None

    def count_cached(self, stock_code: str) -> int:
        data = self.load(stock_code)
        return len(data.get("days", {})) if data else 0


_global_cache: Optional[CacheManager] = None

def get_cache() -> CacheManager:
    global _global_cache
    if _global_cache is None:
        _global_cache = CacheManager()
    return _global_cache


class DataFetcherManager:
    """Manages multiple data sources with automatic failover and caching."""

    def __init__(self):
        self._fetchers: List[BaseFetcher] = []
        self._init_fetchers()

    def _init_fetchers(self):
        """Initialize all fetchers sorted by priority."""
        fetchers = [
            MootdxFetcher(),
            EfinanceFetcher(),
            AkshareFetcher(),
            TushareFetcher(),
            BaostockFetcher(),
            YfinanceFetcher(),
        ]
        # Filter out unavailable ones (e.g. Tushare without token still in list
        # but will fail fast when used; keep all for failover)
        self._fetchers = sorted(fetchers, key=lambda f: f.priority)
        names = ", ".join(f"{f.name}(P{f.priority})" for f in self._fetchers)
        logger.info(f"Initialized {len(self._fetchers)} data sources: {names}")

    def get_daily_data(self, stock_code: str, start_date: Optional[str] = None,
                       end_date: Optional[str] = None, days: int = 30) -> Tuple[pd.DataFrame, str]:
        """Get daily K-line data with caching and auto-failover.

        Flow:
        1. If we have enough cached data covering the range, return it (no network).
        2. Otherwise, try to use the cached source first (faster).
        3. Fall back to auto-failover across all sources.
        4. Merge fresh data with cache and save.
        Indicators are always recalculated from the full dataset.
        """
        cache = get_cache()

        # Determine date range
        if end_date is None:
            end_date = datetime.now().strftime("%Y-%m-%d")
        if start_date is None:
            start_dt = datetime.strptime(end_date, "%Y-%m-%d") - timedelta(days=days * 2)
            start_date = start_dt.strftime("%Y-%m-%d")

        # Check cache first: if we have ~90%+ of the needed days, use cache + fetch delta
        cached_df = cache.get_cached_df(stock_code, start_date, end_date)
        cached_count = len(cached_df) if cached_df is not None else 0
        needed_min = max(int(days * 0.7), 20)
        if cached_count >= needed_min:
            logger.info(f"Cache hit: {stock_code} has {cached_count} days, "
                        f"need ~{days}. Fetching only missing days...")
            # Find the latest date in cache, fetch from there to today
            latest_cached = str(cached_df["date"].max())[:10] if "date" in cached_df.columns else start_date
            latest_dt = pd.to_datetime(latest_cached)
            end_dt = pd.to_datetime(end_date)
            if (end_dt - latest_dt).days <= 1:
                # Cache is fresh enough, just recalculate indicators
                df = cached_df.copy()
                df["code"] = stock_code
                df = self._fetchers[0]._clean_data(df)
                df = self._fetchers[0]._calculate_indicators(df)
                return df, cache.get_cached_source(stock_code) or "cache"

        # Need to fetch from source — prefer previously cached source
        errors = []
        cached_source = cache.get_cached_source(stock_code)
        fetchers = list(self._fetchers)
        if cached_source:
            # Try cached source first
            fetchers = [f for f in fetchers if f.name == cached_source] + \
                       [f for f in fetchers if f.name != cached_source]

        for fetcher in fetchers:
            try:
                logger.info(f"Trying [{fetcher.name}] for {stock_code}...")
                df = fetcher.get_daily_data(stock_code=stock_code,
                                            start_date=start_date, end_date=end_date, days=days)
                if df is not None and not df.empty:
                    logger.info(f"[{fetcher.name}] success for {stock_code}")
                    # Save to cache (raw data, before indicators)
                    raw_df = df[["date", "open", "high", "low", "close", "volume", "amount", "pct_chg"]].copy()
                    cache.save(stock_code, fetcher.name, raw_df)
                    return df, fetcher.name
            except Exception as e:
                msg = f"[{fetcher.name}] failed: {e}"
                logger.warning(msg)
                errors.append(msg)
                continue
        raise DataFetchError(f"All sources failed for {stock_code}:\n" + "\n".join(errors))

    def get_realtime_quote(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        """Get realtime quote with auto-failover."""
        # US stocks: only yfinance
        if _is_us_code(stock_code):
            for f in self._fetchers:
                if isinstance(f, YfinanceFetcher):
                    return f.get_realtime_quote(stock_code)
            return None

        # A-shares/HK/ETF: try mootdx -> efinance -> akshare em -> akshare sina -> akshare tencent
        for fetcher in self._fetchers:
            if isinstance(fetcher, MootdxFetcher):
                try:
                    quote = fetcher.get_realtime_quote(stock_code)
                    if quote is not None:
                        logger.info(f"mootdx 实时行情获取成功")
                        return quote
                except Exception as e:
                    logger.warning(f"mootdx realtime failed: {e}")
            elif isinstance(fetcher, EfinanceFetcher):
                try:
                    quote = fetcher.get_realtime_quote(stock_code)
                    if quote is not None:
                        return quote
                except Exception as e:
                    logger.warning(f"Efinance realtime failed: {e}")
            elif isinstance(fetcher, AkshareFetcher):
                for src in ["em", "sina", "tencent"]:
                    try:
                        quote = fetcher.get_realtime_quote(stock_code, source=src)
                        if quote is not None:
                            return quote
                    except Exception as e:
                        logger.warning(f"Akshare({src}) realtime failed: {e}")
        return None

    def get_chip_distribution(self, stock_code: str) -> Optional[ChipDistribution]:
        """Get chip distribution (only AKShare supports this)."""
        for fetcher in self._fetchers:
            if isinstance(fetcher, AkshareFetcher):
                return fetcher.get_chip_distribution(stock_code)
        return None

    def get_main_indices(self) -> List[Dict[str, Any]]:
        """Get main index data."""
        for fetcher in self._fetchers:
            if isinstance(fetcher, AkshareFetcher):
                result = fetcher.get_main_indices()
                if result:
                    return result
        return []

    def get_market_stats(self) -> Dict[str, Any]:
        """Get market-wide statistics."""
        for fetcher in self._fetchers:
            if isinstance(fetcher, AkshareFetcher):
                result = fetcher.get_market_stats()
                if result:
                    return result
        return {}

    def get_sector_rankings(self, n: int = 5) -> Tuple[List[Dict], List[Dict]]:
        """Get sector rankings."""
        for fetcher in self._fetchers:
            if isinstance(fetcher, AkshareFetcher):
                result = fetcher.get_sector_rankings(n)
                if result:
                    return result
        return [], []

# ──────────────────────────────────────────────────────────────
# CLI Interface
# ──────────────────────────────────────────────────────────────

def print_table(df: pd.DataFrame, title: str = ""):
    """Print a DataFrame as a formatted table."""
    if title:
        print(f"\n{'='*60}")
        print(f"  {title}")
        print(f"{'='*60}")
    print(df.to_string(index=False))

def cmd_daily(args):
    """Handle 'daily' subcommand."""
    manager = DataFetcherManager()
    df, source = manager.get_daily_data(
        stock_code=args.code,
        start_date=args.start,
        end_date=args.end,
        days=args.days
    )
    if args.json:
        print(json.dumps(df.to_dict(orient="records"), indent=2, default=str, ensure_ascii=False))
    else:
        last = df.iloc[-1]
        print(f"Source: {source} | Total Rows: {len(df)}")
        print(f"\n{'='*65}")
        print(f"  Latest: {last.get('date', 'N/A')} | Close: {last.get('close', '-')} | "
              f"Chg: {last.get('pct_chg', '-')}% | Vol: {last.get('volume', '-')}")
        print(f"  MA5: {last.get('ma5', '-')} | MA10: {last.get('ma10', '-')} | "
              f"MA20: {last.get('ma20', '-')} | MA60: {last.get('ma60', '-')}")
        print(f"  MACD: DIF={last.get('dif', '-')} DEA={last.get('dea', '-')} "
              f"MACD柱={last.get('macd', '-')}")
        print(f"  KDJ:  K={last.get('k', '-')} D={last.get('d', '-')} J={last.get('j', '-')}")
        print(f"  RSI:  RSI6={last.get('rsi6', '-')} RSI12={last.get('rsi12', '-')} "
              f"RSI24={last.get('rsi24', '-')}")
        print(f"{'='*65}")

        # Show last ~60 trading days (3 months) table
        recent = df.tail(60).copy()
        recent["date"] = recent["date"].dt.strftime("%m-%d")
        cols = ["date", "close", "pct_chg", "volume", "ma5", "ma10", "ma20", "ma60",
                "dif", "dea", "macd"]
        available = [c for c in cols if c in recent.columns]
        print(f"\n  Recent 3 Months ({len(recent)} days) — close/MA/MACD")
        print(recent[available].to_string(index=False))

def cmd_analyze(args):
    """Combined analysis: realtime quote + 3-month MA/MACD data."""
    manager = DataFetcherManager()
    code = args.code

    # Step 1: Realtime quote
    print(f"\n{'#'*60}")
    print(f"#  {code} — Full Analysis")
    print(f"{'#'*60}")
    print(f"\n--- Realtime Quote ---")
    quote = manager.get_realtime_quote(code)
    if quote:
        if args.json:
            rt = quote.to_dict()
        else:
            rt = {}
            print(f"  Name:     {quote.name}")
            print(f"  Source:   {quote.source.value}")
            if quote.price:
                sign = "+" if (quote.change_pct or 0) >= 0 else ""
                print(f"  Price:    {quote.price:.2f}  {sign}{quote.change_pct:.2f}%")
            if quote.volume:
                print(f"  Volume:   {quote.volume:,}")
            if quote.amount:
                print(f"  Amount:   {quote.amount/1e8:.2f} 亿")
            if quote.volume_ratio:
                print(f"  VolRatio: {quote.volume_ratio:.2f}")
            if quote.turnover_rate:
                print(f"  Turnover: {quote.turnover_rate:.2f}%")
            if quote.amplitude:
                print(f"  Amplitude:{quote.amplitude:.2f}%")
            if quote.pe_ratio:
                print(f"  PE(TTM):  {quote.pe_ratio:.2f}")
            if quote.pb_ratio:
                print(f"  PB:       {quote.pb_ratio:.2f}")
            if quote.total_mv:
                mv = quote.total_mv / 1e8
                unit = "亿"
                if mv > 10000:
                    mv /= 10000; unit = "万亿"
                print(f"  MarketCap:{mv:.2f} {unit}")
    else:
        print("  (no realtime data available)")

    # Step 2: Daily K-line with MA/MACD/KDJ/RSI (250 days for EMA convergence)
    print(f"\n--- Daily K-line + Indicators (history: {args.days} days) ---")
    try:
        df, source = manager.get_daily_data(stock_code=code, days=args.days)
    except Exception as e:
        print(f"  ERROR: {e}")
        df = None

    if df is not None and not df.empty:
        if args.json:
            result = {
                "realtime": rt if quote else None,
                "daily": json.loads(df.to_json(orient="records", date_format="iso")),
                "source": source,
            }
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            last = df.iloc[-1]
            print(f"  Source: {source} | Rows: {len(df)}")
            print(f"\n  --- Latest Indicators ---")
            print(f"  Date:  {last.get('date', 'N/A')}")
            print(f"  Close: {last.get('close', '-')} | Chg: {last.get('pct_chg', '-')}% | "
                  f"Vol: {last.get('volume', '-')}")
            print(f"  MA5:   {last.get('ma5', '-')} | MA10: {last.get('ma10', '-')} | "
                  f"MA20: {last.get('ma20', '-')} | MA60: {last.get('ma60', '-')}")
            print(f"  MACD:  DIF={last.get('dif', '-')} DEA={last.get('dea', '-')} "
                  f"柱={last.get('macd', '-')}")
            print(f"  KDJ:   K={last.get('k', '-')} D={last.get('d', '-')} J={last.get('j', '-')}")
            print(f"  RSI:   RSI6={last.get('rsi6', '-')} RSI12={last.get('rsi12', '-')} "
                  f"RSI24={last.get('rsi24', '-')}")

            # 3-month table
            recent = df.tail(60).copy()
            recent["date"] = recent["date"].dt.strftime("%m-%d")
            cols = ["date", "close", "pct_chg", "volume", "ma5", "ma10", "ma20", "ma60",
                    "dif", "dea", "macd"]
            available_cols = [c for c in cols if c in recent.columns]
            print(f"\n  --- Recent 3 Months ({len(recent)} days) — close/MA/MACD ---")
            print(recent[available_cols].to_string(index=False))

def cmd_realtime(args):
    """Handle 'realtime' subcommand."""
    manager = DataFetcherManager()
    quote = manager.get_realtime_quote(args.code)
    if quote is None:
        print(json.dumps({"error": f"No realtime data for {args.code}"}, ensure_ascii=False))
        sys.exit(1)

    if args.json:
        print(json.dumps(quote.to_dict(), indent=2, default=str, ensure_ascii=False))
    else:
        print(f"\n{'='*50}")
        print(f"  {quote.name} ({quote.code})")
        print(f"  Source: {quote.source.value}")
        print(f"{'='*50}")
        if quote.price:
            sign = "+" if (quote.change_pct or 0) >= 0 else ""
            arrow = "↑" if (quote.change_pct or 0) > 0 else "↓" if (quote.change_pct or 0) < 0 else ""
            print(f"  Price:  {quote.price:.2f}  {arrow} {sign}{quote.change_pct:.2f}%")
        if quote.volume:
            print(f"  Volume: {quote.volume:,}")
        if quote.amount:
            amt = quote.amount / 1e8
            print(f"  Amount: {amt:.2f} 亿")
        if quote.volume_ratio:
            print(f"  Volume Ratio: {quote.volume_ratio:.2f}")
        if quote.turnover_rate:
            print(f"  Turnover: {quote.turnover_rate:.2f}%")
        if quote.amplitude:
            print(f"  Amplitude: {quote.amplitude:.2f}%")
        if quote.pe_ratio:
            print(f"  PE(TTM): {quote.pe_ratio:.2f}")
        if quote.pb_ratio:
            print(f"  PB: {quote.pb_ratio:.2f}")
        if quote.total_mv:
            mv = quote.total_mv / 1e8
            unit = "亿"
            if mv > 10000:
                mv /= 10000
                unit = "万亿"
            print(f"  Market Cap: {mv:.2f} {unit}")

def cmd_northbound(args):
    """北向资金流向."""
    import akshare as ak
    try:
        df = ak.stock_hsgt_north_net_flow_in_em(symbol="北上")
        if args.json:
            print(df.tail(10).to_json(orient="records", force_ascii=False))
        else:
            print(f"\n=== 北向资金近10日 (亿元) ===")
            recent = df.tail(10)
            for _, r in recent.iterrows():
                d = str(r.get("date", r.iloc[0]))[:10]
                v = safe_float(r.get("value", r.get("净流入", r.iloc[-1])))
                sign = "+" if v >= 0 else ""
                print(f"  {d}  {sign}{v:.2f}" if v else f"  {d}  N/A")
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))

def cmd_dragontiger(args):
    """龙虎榜数据."""
    import akshare as ak
    try:
        if args.code:
            df = ak.stock_lhb_detail_em(date=datetime.now().strftime("%Y%m%d"))
            row = df[df["代码"] == args.code] if "代码" in df.columns else None
            if row is not None and not row.empty:
                if args.json:
                    print(row.to_json(orient="records", force_ascii=False))
                else:
                    print(f"\n=== {args.code} 龙虎榜 ===")
                    print(row.to_string(index=False))
            else:
                print(f"{args.code} 今日未上龙虎榜")
        else:
            df = ak.stock_lhb_stock_statistic_em()
            if args.json:
                print(df.head(20).to_json(orient="records", force_ascii=False))
            else:
                print(f"\n=== 全市场龙虎榜 Top20 ===")
                print(df.head(20).to_string(index=False))
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))

def cmd_concept(args):
    """概念板块."""
    import akshare as ak
    try:
        if args.code:
            df_board = ak.stock_board_concept_name_em()
            all_concepts = set()
            for _, r in df_board.iterrows():
                name = r.get("板块名称", "")
                if name:
                    all_concepts.add(name)
            print(f"\n=== {args.code} 概念板块 ===")
            print(f"  今日共 {len(all_concepts)} 个概念板块")
            print("  (个股-概念映射需通过东财个股页面获取，此处展示全量列表)")
        else:
            df = ak.stock_board_concept_name_em()
            top = df.nlargest(10, "涨跌幅") if "涨跌幅" in df.columns else df.head(10)
            if args.json:
                print(top.to_json(orient="records", force_ascii=False))
            else:
                print(f"\n=== 概念板块涨幅 Top10 ===")
                for _, r in top.iterrows():
                    n = r.get("板块名称", "")
                    c = safe_float(r.get("涨跌幅", 0))
                    print(f"  {n:<16} {c:+.2f}%")
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))

def cmd_fundflow(args):
    """资金流向."""
    import akshare as ak
    try:
        df = ak.stock_individual_fund_flow(stock=args.code, market="sz" if args.code.startswith(("0","3")) else "sh")
        if args.json:
            print(df.tail(10).to_json(orient="records", force_ascii=False))
        else:
            print(f"\n=== {args.code} 资金流向近10日 ===")
            recent = df.tail(10)
            for _, r in recent.iterrows():
                d = str(r.get("日期", r.iloc[0]))[:10]
                main = safe_float(r.get("主力净流入-净额", safe_float(r.get("主力净流入", 0)))) / 1e4
                print(f"  {d}  主力净流入: {main:+.2f}万")
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))

def cmd_lockup(args):
    """限售解禁."""
    import akshare as ak
    try:
        if args.code:
            df = ak.stock_restricted_release_queue_em(symbol=args.code)
            if args.json:
                print(df.head(20).to_json(orient="records", force_ascii=False))
            else:
                print(f"\n=== {args.code} 解禁预告 ===")
                print(df.head(20).to_string(index=False))
        else:
            df = ak.stock_restricted_release_summary_em(date=datetime.now().strftime("%Y%m%d"))
            if args.json:
                print(df.head(20).to_json(orient="records", force_ascii=False))
            else:
                print(f"\n=== 今日解禁汇总 Top20 ===")
                print(df.head(20).to_string(index=False))
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))

def cmd_market(args):
    """Handle 'market' subcommand."""
    manager = DataFetcherManager()
    stats = manager.get_market_stats()
    if args.json:
        print(json.dumps(stats, indent=2, ensure_ascii=False))
    else:
        if not stats:
            print("No market data available")
            return
        print(f"\n{'='*50}")
        print(f"  Market Statistics")
        print(f"{'='*50}")
        print(f"  Up:     {stats.get('up_count', 0):>5}")
        print(f"  Down:   {stats.get('down_count', 0):>5}")
        print(f"  Flat:   {stats.get('flat_count', 0):>5}")
        print(f"  Limit Up:   {stats.get('limit_up_count', 0):>5}")
        print(f"  Limit Down: {stats.get('limit_down_count', 0):>5}")
        if stats.get("total_amount"):
            print(f"  Total Turnover: {stats['total_amount']:.2f} 亿")

def cmd_sectors(args):
    """Handle 'sectors' subcommand."""
    manager = DataFetcherManager()
    top, bottom = manager.get_sector_rankings(n=args.n)
    if args.json:
        print(json.dumps({"top": top, "bottom": bottom}, indent=2, ensure_ascii=False))
    else:
        print(f"\n{'='*50}")
        print(f"  Top {args.n} Sectors")
        print(f"{'='*50}")
        for i, s in enumerate(top, 1):
            sign = "+" if s["change_pct"] >= 0 else ""
            print(f"  {i:>2}. {s['name']:<12} {sign}{s['change_pct']:.2f}%")
        print(f"\n  Bottom {args.n} Sectors")
        print(f"{'='*50}")
        for i, s in enumerate(bottom, 1):
            sign = "+" if s["change_pct"] >= 0 else ""
            print(f"  {i:>2}. {s['name']:<12} {sign}{s['change_pct']:.2f}%")

def cmd_indices(args):
    """Handle 'indices' subcommand."""
    manager = DataFetcherManager()
    indices = manager.get_main_indices()
    if args.json:
        print(json.dumps(indices, indent=2, ensure_ascii=False))
    else:
        if not indices:
            print("No index data available")
            return
        print(f"\n{'='*60}")
        print(f"  {'Name':<12} {'Price':>10} {'Change%':>10} {'Volume':>15}")
        print(f"{'='*60}")
        for idx in indices:
            sign = "+" if (idx.get("change_pct") or 0) >= 0 else ""
            print(f"  {idx['name']:<12} {idx.get('current', 0):>10.2f} "
                  f"{sign}{idx.get('change_pct', 0):>9.2f}% {idx.get('volume', 0):>15,.0f}")

def cmd_chip(args):
    """Handle 'chip' subcommand."""
    manager = DataFetcherManager()
    chip = manager.get_chip_distribution(args.code)
    if chip is None:
        print(json.dumps({"error": f"No chip distribution data for {args.code}"}, ensure_ascii=False))
        sys.exit(1)

    if args.json:
        print(json.dumps(chip.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"\n{'='*50}")
        print(f"  Chip Distribution: {args.code}")
        print(f"  Date: {chip.date}")
        print(f"{'='*50}")
        print(f"  Profit Ratio:    {chip.profit_ratio*100:.1f}%")
        print(f"  Average Cost:    {chip.avg_cost:.2f}")
        print(f"  Cost 90% Range:  {chip.cost_90_low:.2f} ~ {chip.cost_90_high:.2f}")
        print(f"  Concentration 90%: {chip.concentration_90*100:.1f}%")
        print(f"  Cost 70% Range:  {chip.cost_70_low:.2f} ~ {chip.cost_70_high:.2f}")
        print(f"  Concentration 70%: {chip.concentration_70*100:.1f}%")

        # Also get realtime for context
        try:
            quote = manager.get_realtime_quote(args.code)
            if quote and quote.price:
                status = chip.get_chip_status(quote.price)
                print(f"\n  Status: {status}")
        except Exception:
            pass

def main():
    parser = argparse.ArgumentParser(
        description="China Stock Data Fetcher - Multi-source stock data CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python fetch_data.py analyze 600519        # Full analysis: realtime + 3 months K-line/MACD
  python fetch_data.py daily 600519          # Daily K-line with MA/MACD/KDJ/RSI
  python fetch_data.py realtime 600519       # Realtime quote (mootdx优先)
  python fetch_data.py northbound            # 北向资金流向
  python fetch_data.py dragontiger 002475    # 龙虎榜
  python fetch_data.py fundflow 002475       # 资金流向
  python fetch_data.py concept               # 概念板块涨幅
  python fetch_data.py lockup 002475         # 限售解禁
  python fetch_data.py market --json         # Market statistics
  python fetch_data.py sectors -n 10         # Sector rankings
  python fetch_data.py indices               # Main index data
  python fetch_data.py chip 600519           # Chip distribution
        """
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress info messages")

    subparsers = parser.add_subparsers(dest="command", help="Subcommands")

    # analyze (combined: realtime + daily with 3-month MA/MACD)
    p_analyze = subparsers.add_parser("analyze", help="Full analysis: realtime + 3mo K-line/MACD")
    p_analyze.add_argument("code", help="Stock code (e.g. 600519, 002202, AAPL)")
    p_analyze.add_argument("--json", action="store_true", help="Output as JSON")
    p_analyze.add_argument("-d", "--days", type=int, default=250, help="History days for MACD convergence (default: 250)")

    # daily
    p_daily = subparsers.add_parser("daily", help="Get daily K-line data")
    p_daily.add_argument("code", help="Stock code (e.g. 600519, AAPL, hk00700)")
    p_daily.add_argument("-d", "--days", type=int, default=250, help="Number of days (default: 250)")
    p_daily.add_argument("--start", help="Start date YYYY-MM-DD")
    p_daily.add_argument("--end", help="End date YYYY-MM-DD")
    p_daily.add_argument("--json", action="store_true", help="Output as JSON")

    # realtime
    p_rt = subparsers.add_parser("realtime", help="Get realtime quote")
    p_rt.add_argument("code", help="Stock code")
    p_rt.add_argument("--json", action="store_true", help="Output as JSON")

    # market
    p_market = subparsers.add_parser("market", help="Get market statistics")
    p_market.add_argument("--json", action="store_true", help="Output as JSON")

    # sectors
    p_sectors = subparsers.add_parser("sectors", help="Get sector rankings")
    p_sectors.add_argument("-n", type=int, default=5, help="Top/Bottom N (default: 5)")
    p_sectors.add_argument("--json", action="store_true", help="Output as JSON")

    # indices
    p_idx = subparsers.add_parser("indices", help="Get main index data")
    p_idx.add_argument("--json", action="store_true", help="Output as JSON")

    # chip
    p_chip = subparsers.add_parser("chip", help="Get chip distribution")
    p_chip.add_argument("code", help="Stock code")
    p_chip.add_argument("--json", action="store_true", help="Output as JSON")

    # northbound
    p_nb = subparsers.add_parser("northbound", help="北向资金流向")
    p_nb.add_argument("--json", action="store_true", help="Output as JSON")

    # dragontiger
    p_dt = subparsers.add_parser("dragontiger", help="龙虎榜")
    p_dt.add_argument("code", nargs="?", help="Stock code (optional, shows full market if omitted)")
    p_dt.add_argument("--json", action="store_true", help="Output as JSON")

    # concept
    p_conc = subparsers.add_parser("concept", help="概念板块")
    p_conc.add_argument("code", nargs="?", help="Stock code (optional)")
    p_conc.add_argument("--json", action="store_true", help="Output as JSON")

    # fundflow
    p_ff = subparsers.add_parser("fundflow", help="资金流向")
    p_ff.add_argument("code", help="Stock code")
    p_ff.add_argument("--json", action="store_true", help="Output as JSON")

    # lockup
    p_lu = subparsers.add_parser("lockup", help="限售解禁")
    p_lu.add_argument("code", nargs="?", help="Stock code (optional)")
    p_lu.add_argument("--json", action="store_true", help="Output as JSON")

    args = parser.parse_args()

    if args.quiet:
        logging.getLogger().setLevel(logging.WARNING)

    if args.command == "analyze":
        cmd_analyze(args)
    elif args.command == "daily":
        cmd_daily(args)
    elif args.command == "realtime":
        cmd_realtime(args)
    elif args.command == "northbound":
        cmd_northbound(args)
    elif args.command == "dragontiger":
        cmd_dragontiger(args)
    elif args.command == "concept":
        cmd_concept(args)
    elif args.command == "fundflow":
        cmd_fundflow(args)
    elif args.command == "lockup":
        cmd_lockup(args)
    elif args.command == "market":
        cmd_market(args)
    elif args.command == "sectors":
        cmd_sectors(args)
    elif args.command == "indices":
        cmd_indices(args)
    elif args.command == "chip":
        cmd_chip(args)
    else:
        parser.print_help()
        sys.exit(1)

if __name__ == "__main__":
    main()
