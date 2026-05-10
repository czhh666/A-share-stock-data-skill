# A股数据获取 Skill

一个基于 Python 的 A 股/港股/美股数据获取工具，支持 **6 个数据源自动切换**，提供实时行情、历史 K 线、MACD/KDJ/RSI 技术指标、筹码分布等。

## 数据源（自动故障转移）

按优先级依次尝试，一个挂了自动切下一个：

| 优先级 | 数据源 | 需要配置 | 覆盖范围 |
|--------|--------|----------|----------|
| 0 | **Efinance** (东方财富) | 免费 | A股、ETF、实时行情 |
| 1 | **AKShare** (东方财富/新浪/腾讯) | 免费 | A股、ETF、港股、美股、指数、板块 |
| 2 | **Tushare Pro** | `TUSHARE_TOKEN` 环境变量 | A股（高质量数据） |
| 3 | **Baostock** (证券宝) | 免费 | A股历史数据 |
| 4 | **Yahoo Finance** | 免费 | 全球/美股 |

## 功能特性

- **一键分析** — 实时行情 + 3个月 MA/MACD/KDJ/RSI 数据
- **智能缓存** — 历史数据本地存储，重复查询秒出结果
- **MACD 精确对齐** — 使用 250 天历史数据确保 EMA 收敛，与通达信/同花顺一致
- **多市场** — A股、ETF、港股、美股
- **JSON 输出** — 支持 `--json` 输出机器可读格式

## 快速开始

```bash
# 1. 安装依赖（仅首次）
python scripts/install_deps.py

# 2. 一键获取股票完整分析
python scripts/fetch_data.py analyze 600519   # 贵州茅台
python scripts/fetch_data.py analyze 002202   # 金风科技
python scripts/fetch_data.py analyze AAPL     # 苹果
```

### 输出示例

```
############################################################
#  002202 — Full Analysis
############################################################

--- Realtime Quote ---
  Name:     金风科技
  Price:    28.49  +0.11%
  Volume:   2,366,480
  Turnover: 7.04%
  PE(TTM):  15.23
  MarketCap:1203.36 亿

--- Latest Indicators ---
  MA5:   27.63 | MA10: 26.76 | MA20: 25.85 | MA60: 26.86
  MACD:  DIF=0.386 DEA=-0.047 柱=0.866
  KDJ:   K=81.62 D=72.82 J=99.24
  RSI:   RSI6=76.30 RSI12=64.23 RSI24=56.62

--- Recent 3 Months (60 days) — close/MA/MACD ---
 date  close  pct_chg   ma5   ma10   ma20   ma60    dif    dea   macd
04-17  25.39    1.60  24.97  24.37  25.76  27.03 -0.808 -0.836  0.056  ← 金叉
04-30  27.55    7.07  26.16  26.08  25.16  26.79 -0.072 -0.344  0.544
05-08  28.49    0.11  27.63  26.76  25.85  26.86  0.386 -0.047  0.866
```

## 全部命令

```bash
python scripts/fetch_data.py analyze <code>     # 完整分析（实时+3个月指标）
python scripts/fetch_data.py daily <code>       # 历史K线+所有技术指标
python scripts/fetch_data.py realtime <code>    # 实时行情
python scripts/fetch_data.py market             # 市场统计（涨跌家数）
python scripts/fetch_data.py sectors -n 10      # 板块排名
python scripts/fetch_data.py indices            # 主要指数
python scripts/fetch_data.py chip <code>        # 筹码分布
```

所有命令均支持 `--json` 输出。

## 股票代码格式

| 类型 | 示例 |
|------|------|
| 沪市A股 | `600519` (贵州茅台) |
| 深市A股 | `000001` / `002202` |
| ETF | `512880` (证券ETF) |
| 港股 | `hk00700` (腾讯) |
| 美股 | `AAPL` / `TSLA` |

## 技术指标说明

| 指标 | 参数 | 说明 |
|------|------|------|
| **MACD** | (12, 26, 9) | DIF/DEA/柱线，EMA 种子采用 SMA 初始化，对齐通达信 |
| **KDJ** | (9, 3, 3) | RSV 基于 9 日高低范围，递归平滑 |
| **RSI** | (6, 12, 24) | Wilder 平滑，三个周期 |
| **MA** | MA5/10/20/60 | 简单移动平均 |
| **量比** | 5 日 | 当日成交量 / 5 日均量 |

## 缓存机制

历史 K 线数据缓存在 `cache/` 目录，以 JSON 文件存储。重复查询同一股票时直接读缓存，不再发起网络请求。

```bash
cache/
├── 002202.json    # 金风科技 327 天数据 (~64KB)
└── 600519.json    # 贵州茅台数据
```

`.gitignore` 已排除 `cache/` 和 `__pycache__/`。

## 环境变量

| 变量 | 说明 |
|------|------|
| `TUSHARE_TOKEN` | Tushare Pro 令牌（可选，设置后 Tushare 升至最高优先级） |

## 依赖

```
efinance>=0.5.5
akshare>=1.12.0
yfinance>=0.2.0
tushare>=1.4.0
baostock>=0.8.0
pandas>=2.0.0
numpy>=1.24.0
requests>=2.31.0
```

## 数据源鸣谢

- [efinance](https://github.com/Micro-sheep/efinance) — 东方财富数据封装
- [AKShare](https://github.com/akfamily/akshare) — 开源金融数据接口
- [Tushare](https://tushare.pro/) — 专业金融数据平台
- [yfinance](https://github.com/ranaroussi/yfinance) — Yahoo Finance 接口
- [Baostock](http://baostock.com/) — 证券宝

## License

MIT
