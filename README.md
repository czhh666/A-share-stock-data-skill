# 🚀 A-Share Stock Data Fetcher

> 一行命令获取 A 股全维度数据：实时行情 · K线 · MACD/KDJ/RSI · 龙虎榜 · 北向资金 · 资金流向 · 筹码分布

[![Stars](https://img.shields.io/github/stars/czhh666/A-share-stock-data-skill?style=social)](https://github.com/czhh666/A-share-stock-data-skill)
[![License](https://img.shields.io/github/license/czhh666/A-share-stock-data-skill)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8+-blue)](https://www.python.org/)

**6 个数据源自动切换，12 条命令覆盖全场景。每天帮你省下 30 分钟查数据的时间。**

---

## ⚡ 3 分钟上手

```bash
# 1. 克隆
git clone https://github.com/czhh666/A-share-stock-data-skill.git
cd A-share-stock-data-skill

# 2. 安装依赖
pip install -r requirements.txt

# 3. 开始使用
python scripts/fetch_data.py analyze 600519
```

输出：**实时行情 + 3 个月 MA5/10/20/60 + MACD(K线表) + KDJ + RSI + 量比**

---

## 🎯 核心功能

### 📊 综合分析（一键全出）
```bash
python scripts/fetch_data.py analyze 600519    # 贵州茅台
python scripts/fetch_data.py analyze 002202    # 金风科技
python scripts/fetch_data.py analyze AAPL      # 苹果
```
> 实时价 → 均线排列 → MACD/KDJ/RSI → 3个月K线表 → 全部一次输出

### 📈 技术指标
```bash
python scripts/fetch_data.py daily 002202 -d 250    # 250天K线+所有指标
```
> MA5/10/20/60 + MACD(DIF/DEA/柱线) + KDJ(K/D/J) + RSI6/12/24 + 量比，**对齐通达信/同花顺**

### ⚡ 实时行情
```bash
python scripts/fetch_data.py realtime 600519         # mootdx TCP优先
```
> 6数据源自动切换，mootdx 秒级延迟，不封IP

### 🐉 龙虎榜 & 资金
```bash
python scripts/fetch_data.py dragontiger             # 全市场龙虎榜Top20
python scripts/fetch_data.py dragontiger 002475      # 个股上榜记录
python scripts/fetch_data.py fundflow 600776         # 主力资金流向近10日
python scripts/fetch_data.py northbound              # 北向资金净流入
```

### 🔓 解禁 & 板块
```bash
python scripts/fetch_data.py lockup 002475           # 限售解禁预警
python scripts/fetch_data.py concept                 # 概念板块涨幅Top10
```

### 📋 市场全景
```bash
python scripts/fetch_data.py market                  # 涨跌统计
python scripts/fetch_data.py sectors -n 10           # 行业板块排名
python scripts/fetch_data.py indices                 # 六大指数
python scripts/fetch_data.py chip 600519             # 筹码分布
```

**所有命令支持 `--json` 输出，方便集成到自动化流程。**

---

## 🏗️ 数据源架构

```
优先级从高到低，失败自动切换:

-1  mootdx      ← TCP直连通达信 (延迟最低, 不封IP)
 0  Efinance    ← 东方财富 (免费, 无Token)
 1  AKShare     ← 多源整合 (东方财富/新浪/腾讯/同花顺)
 2  Tushare     ← 专业API (需Token, 自动提优先级)
 3  Baostock    ← 证券宝 (免费)
 4  Yahoo Finance ← 美股/全球
```

| 数据 | mootdx | Efinance | AKShare | 其他 |
|------|:--:|:--:|:--:|:--:|
| K线 | ✅ | ✅ | ✅ | ✅ |
| 实时报价 | ✅ | ✅ | ✅ | ✅ |
| 五档盘口 | ✅ | ❌ | ❌ | ❌ |
| MA/MACD/KDJ/RSI | ✅ | ✅ | ✅ | ✅ |
| 龙虎榜 | ❌ | ❌ | ✅ | ❌ |
| 北向资金 | ❌ | ❌ | ✅ | ❌ |
| 资金流向 | ❌ | ❌ | ✅ | ❌ |
| 概念板块 | ❌ | ❌ | ✅ | ❌ |
| 解禁 | ❌ | ❌ | ✅ | ❌ |
| 筹码分布 | ❌ | ❌ | ✅ | ❌ |
| 美股 | ❌ | ❌ | ✅ | ✅ |

---

## 🧠 智能缓存

历史 K 线自动缓存到本地 JSON，重复查询秒出：

```
cache/
├── 600519.json  (贵州茅台)
├── 002202.json  (金风科技)
└── 600776.json  (东方通信)
```

---

## 📊 真实输出示例

```bash
$ python scripts/fetch_data.py analyze 300661

============================================================
#  300661 — Full Analysis
============================================================

--- Realtime Quote ---
  Name:     圣邦股份
  Source:   mootdx
  Price:    103.38  +5.06%

--- Latest Indicators ---
  MA5: 93.64 | MA10: 91.49 | MA20: 84.74 | MA60: 75.03
  MACD: DIF=6.04 DEA=4.645 柱=2.79
  KDJ:  K=78.33 D=73.31 J=88.37
  RSI:  RSI6=83.86 RSI12=78.16 RSI24=70.95

--- Recent 3 Months (60 days) — close/MA/MACD ---
 date   close  pct_chg  ma5    ma10   ma20   ma60   dif     dea     macd
...
05-11   98.40  +11.31  91.31  89.84  83.55  74.50  5.208   4.296   1.824
05-12  103.38   +5.06  93.64  91.49  84.74  75.03  6.040   4.645   2.790
```

---

## 🆚 与其他工具对比

| | A-Share Skill | AKShare | Tushare | mootdx | a-stock-data |
|--|:--:|:--:|:--:|:--:|:--:|
| 数据源数 | **6 源自动切换** | 1 | 1 | 1 | 8 (手动调) |
| CLI 命令 | **12 条** | 无 | 无 | 无 | 无 |
| 技术指标 | **MA/MACD/KDJ/RSI** | ❌ | ❌ | ❌ | ❌ |
| 龙虎榜 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 北向资金 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 本地缓存 | ✅ | ❌ | ❌ | ❌ | ❌ |
| JSON输出 | ✅ | ❌ | ❌ | ❌ | ❌ |
| 五档盘口 | ✅ | ❌ | ❌ | ✅ | ✅ |
| 多市场 | A股+港股+美股 | A股+港+美 | A股 | A股 | A股 |

---

## 🔧 配置

| 环境变量 | 作用 |
|----------|------|
| `TUSHARE_TOKEN` | 设置后 Tushare 升至最高优先级 |
| `MOOTDX_PRIORITY` | 调整通达信优先级 |
| `EFINANCE_PRIORITY` | 调整东方财富优先级 |

---

## 📦 依赖

```txt
mootdx>=1.0.0       # 通达信 TCP 行情
efinance>=0.5.5     # 东方财富
akshare>=1.12.0     # 多源金融数据
yfinance>=0.2.0     # Yahoo Finance
tushare>=1.4.0      # Tushare Pro
baostock>=0.8.0     # 证券宝
pandas>=2.0.0
numpy>=1.24.0
requests>=2.31.0
```

---

## 🌟 Star History

如果这个工具帮你省了时间，点个 Star ⭐ 支持一下！

[![Star History Chart](https://api.star-history.com/svg?repos=czhh666/A-share-stock-data-skill&type=Date)](https://star-history.com/#czhh666/A-share-stock-data-skill&Date)

---

## 🤝 贡献 & 反馈

- 发现 bug？[提 Issue](https://github.com/czhh666/A-share-stock-data-skill/issues)
- 想要新功能？[提 Issue](https://github.com/czhh666/A-share-stock-data-skill/issues)
- 觉得好用？给个 Star ⭐

---

## 📄 License

MIT © [czhh666](https://github.com/czhh666)
