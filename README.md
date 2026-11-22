<div align="center">

# 📈 Company Valuation Terminal (v0.5.0)
### 专业级上市公司全维智能估值终端

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Vue.js-3.4+-4FC08D?style=for-the-badge&logo=vue.js&logoColor=white)](https://vuejs.org/)
[![Vite](https://img.shields.io/badge/Vite-5.4+-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev/)
[![ECharts](https://img.shields.io/badge/ECharts-5.5+-AA344D?style=for-the-badge&logo=apacheecharts&logoColor=white)](https://echarts.apache.org/)
[![License](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](LICENSE)

<p align="center">
  <b>融合内生价值（DCF 现金流折现）、相对估值（可比公司四路行业倍数）、分部加总（SOTP）与二维敏感性决策矩阵</b><br>
  涵盖 <b>A股 (沪深北含 920)</b> · <b>港股 (HK)</b> · <b>美股 (US / ADR)</b> 财报策略化标准化清洗、真实五维勾稽核验与跨平台 PDF 研报一键导出
</p>

</div>

---

## 🌟 核心亮点与特色 (Key Highlights)

### 1. 🔍 全市场智能搜索与即时联想 (Universal Stock Search)
- **多维度智能解析**：支持输入股票代码（如 `601138`、`920001`、`00700`、`NVDA`）、公司全称、简称或**拼音缩写**（如 `tx` 查腾讯，`gyfl` 查工业富联，`ppmt` 查泡泡玛特）。
- **统一代码规范化**：
  - 自动识别并剥离市场前缀/后缀（如 `HK00100`、`601138.SS`、`002036.SZ`、`BJ920001`）；
  - 港股 1~4 位短代码自动补全为 5 位标准代码（如 `700` → `00700`）；
  - 全面兼容北交所 `43/83/87/88/920` 代码段路由，且跨格式同行去重（`00700` 与 `0700.HK` 自动去重）。

### 2. 🛡️ 多市场高可用数据接入、五维勾稽核验与手工补录 (Data Resilience & Audit)
- **三市场双源容错**：
  - **港股 (HK) / A 股 (CN)**：优先 AkShare / 东方财富 / 新浪财经，yfinance 自动兜底；
  - **美股 (US / ADR)**：优先 yfinance，遇到 Yahoo 429 限流立即快速失败并自动切换至 **东方财富美股三表 (`stock_financial_us_report_em`) + 新浪美股实时行情**，保障国内网络环境高可用。
- **策略化科目标准化**：`AccountMapper` 基于 `first_match / sum_slots / fallback_groups` 策略消除美股多同义行重复叠加膨胀，统一 `capex` 正值化，三表按报告期日期键严格对齐，A 股采用现金流量表当期 D&A 与经营 EBIT 还原。
- **真实定量五维核验（严禁伪造 PASSED）**：
  1. **资产负债表恒等式**：校验 `资产总计 = 负债合计 + 所有者权益合计`（≤1% 为 `PASSED`，1%~5% 为 `WARNING`，>5% 为 `FAILED` 并联动降级 DCF，缺项如实标示 `UNVERIFIED`）；
  2. **利润表三层勾稽**：核验营收 → 毛利 → EBIT → 净利润链条逻辑自洽；
  3. **现金流质量**：核验经营性现金流、D&A 与 CapEx 注入状态；
  4. **股本与跨币种/ADR 校准**：统一执行 `quote_currency → report_currency` 汇率桥及 ADR 换股比例换算；
  5. **核心估值输入完整度**：缺失总股本/营收或勾稽失败时，对应模型自动降级剔除，避免错误输入污染估值中枢。
- **前端手工补录**：在财务全景页可直接在线补录缺失科目（如 `da / capex / cash / debt / shares_diluted / price`），即时重新标准化并恢复降级模型。

### 3. 📊 五大投行级估值模型与全局情景联动 (Valuation Models)
- **纯数学零 IO 估值引擎 (`app/engine/`)**：经 AST 测试门禁强制约束，零网络/文件/数据库依赖，`/api/recalculate` 单次重算 p95 延迟 < 10ms。
- **DCF 永续增长法 (Gordon)** & **DCF 退出乘数法 (Exit)**：支持 Bottom-up 明细驱动（含 `other_opex_ratio` 显式承接研发与其他经营净费用）与直接 EBIT 利润率双模式切换，动态居中 WACC × g 敏感性热力图；
- **可比公司四路倍数 (Comps)**：支持 P/E、EV/EBITDA、EV/EBIT、EV/Sales，自动剔除亏损/零分母异常样本，支持在线按代码拉取/手工增删编辑同行；
- **SOTP 分部加总法**：后端单一事实来源行业预设模板 + 自动二维倍数敏感性热力图 + 少数股东权益穿透扣除；
- **全局 Bear / Base / Bull 情景切换 & 模型权重滑块**：顶部一键切换基准情景，汇总页实时调整权重并展示归一化有效权重与足球场图 (Football Field)。

### 4. 📄 跨平台投行级 PDF 研报 & 本地快照持久化
- 顶部 **「📄 导出当前PDF」** 即时生成研报，自动识别 `USD / HKD / CNY` 币种符号、完整输出四路 Comps 估值及真实五维核验结论；
- 跨平台自动检索 Windows / macOS / Linux 中文字体，并在精简无中文字体容器下优雅回退，避免崩溃；
- SQLite 本地项目库支持同时持久化参数方案与财报快照（`projects` + `snapshots`），重载历史项目完整恢复上下文，批量 ZIP 导出自动去重命名。

---

## 🏛️ 系统架构 (System Architecture)

```mermaid
flowchart TD
    subgraph Data["数据接入与清洗层 (app/data/)"]
        A1["AkShare / 东方财富 / 新浪 (HK & CN & US 兜底)"]
        A2["yfinance (US 优先 / 实时市场上下文 / 429 快速回退)"]
        A3["策略化 AccountMapper & 汇率/ADR 桥"]
        A4["真实五维定量勾稽 (audit.py)"]
    end

    subgraph Engine["纯数学零 IO 估值引擎 (app/engine/)"]
        C1["WACC (含国家风险/规模溢价)"]
        C2["5年 FCFF 预测 (Bottom-up / 直接 EBIT)"]
        C3["DCF (Gordon + Exit + 统一 EV→Equity 桥)"]
        C4["Comps (四路倍数 + 异常剔除)"]
        C5["SOTP (多分部 + 二维敏感性)"]
        C6["Summary (自降级 + 有效权重归一化)"]
    end

    subgraph API["服务与呈现层 (app/api/ + frontend/)"]
        D1["统一 create_app 工厂 (Web & 桌面端共用安全基线)"]
        D2["services.py 并发编排 + routes.py 瘦路由 + schemas.py"]
        D3["Vue 3 + 按需 Tree-shaken ECharts 终端"]
        D4["跨平台 PDF 导出 & SQLite 快照存储"]
    end

    A1 --> A3
    A2 --> A3
    A3 --> A4
    A4 --> D2
    D2 --> C1 --> C2 --> C3 --> C6
    D2 --> C4 --> C6
    D2 --> C5 --> C6
    C6 --> D1 --> D3
    D1 --> D4
```

---

## 📂 项目目录结构 (Directory Layout)

```text
company-valuation-terminal/
├── .github/workflows/ci.yml        # 后端离线 pytest + 前端单测与构建 CI
├── desktop_app.py                  # Windows Edge App 模式本地桌面启动器（复用 create_app）
├── backend/                        # 后端服务 (Python / FastAPI)
│   ├── app/
│   │   ├── api/
│   │   │   ├── main.py             # 统一 create_app 工厂、CORS/Origin 防护与安全静态托管
│   │   │   ├── routes.py           # 瘦 REST 路由层
│   │   │   ├── services.py         # 并发行情/财报编排与分析业务服务层
│   │   │   ├── schemas.py          # Pydantic v2 强类型请求契约
│   │   │   ├── orchestrator.py     # 纯引擎调度与 NaN/Inf 清洗
│   │   │   ├── pdf_export.py       # 跨平台 PDF 研报生成器
│   │   │   └── store.py            # SQLite 项目与快照存取
│   │   ├── data/
│   │   │   ├── pipeline.py         # 财报流水线、手工补录 overrides 与纯引擎输入组装
│   │   │   ├── mapper.py           # 策略化会计科目映射引擎
│   │   │   ├── audit.py            # 真实五维财报勾稽核验引擎
│   │   │   ├── quality.py          # 数据质量完整性评估
│   │   │   ├── stock_lookup.py     # 智能代码/拼音解析（含北交所 920）
│   │   │   ├── accounts.py / models.py
│   │   │   └── providers/          # AkShare / yfinance / MarketDataProvider (带磁盘日缓存)
│   │   ├── engine/                 # 零 IO 纯数值估值引擎
│   │   │   ├── wacc.py / forecast.py / autoforecast.py
│   │   │   ├── dcf.py / comps.py / sotp.py / summary.py / errors.py
│   │   └── config/                 # mapper_{hk,us,cn}.yaml / wacc_params.yaml / sotp_presets.py
│   ├── scripts/archive/            # 历史一次性验证脚本归档
│   ├── tests/                      # 151 项离线自动化测试（安全/AST 零 IO/12 公司多市场基准）
│   ├── pytest.ini
│   └── requirements.txt
│
├── frontend/                       # 前端终端 (Vue 3 / Vite / Tree-shaken ECharts)
│   ├── src/
│   │   ├── App.vue                 # 顶栏全局情景切换、侧边栏与异步视图加载
│   │   ├── api.js / store.js       # 80ms 防抖 + 单调序号防竞态重算
│   │   ├── charts/                 # FootballField / Heatmap / DcfBridge / BoxPlot 等 7 图表
│   │   ├── components/             # 7 核心视图 + HeroSearchHub / ProjectModal / DisclaimerModal
│   │   └── utils/                  # echarts.js (按需导入) / financials.js / stockDictionary.js
│   ├── tests/                      # Node 内置单元测试 (node --test)
│   ├── package.json
│   └── vite.config.js              # 代码分包配置（首屏 entry ~50 KB）
└── README.md
```

---

## ⚡ 快速开始 (Quick Start)

### 1. 环境准备
- **Python**: 3.11+
- **Node.js**: 20+
- **操作系统**: Windows / Linux / macOS

### 2. 后端启动与离线测试
```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install -r requirements.txt

# 运行全部离线单元测试（零外网依赖）
python -m pytest tests -v

# 启动后端 API 服务（端口 8000）
uvicorn app.api.main:app --host 127.0.0.1 --port 8000 --reload
```

> API 文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

### 3. 前端启动、单测与生产构建
```bash
cd frontend
npm install

# 运行前端单元测试
npm test

# 开发模式（端口 5173，自动代理 /api 至 8000）
npm run dev

# 生产构建（输出至 frontend/dist）
npm run build
```

### 4. 本地桌面端运行与便携版打包（Windows）
完成前端 `npm run build` 后，可直接运行桌面启动器（自动绑定随机本地端口、启用严格 Origin 白名单并以 Edge App 窗口打开）：
```bash
python desktop_app.py
```

如需构建独立免安装便携包（打包时自动剔除 `data/*.db` / `*.sqlite` / `*.log` 等运行期数据，首次运行在可执行文件同级 `data/` 目录自动初始化新库）：
```bash
cd frontend && npm run build && cd ..
python -m PyInstaller --clean --noconfirm 万能估值终端.spec
```

---

## ✅ 质量门禁与实测基线 (v0.5.0)

| 验证维度 | 实测结果 |
|---|---|
| 后端离线自动化测试 (`pytest`) | **151 / 151 通过**（约 7s，零外网调用） |
| 泡泡玛特范例 5 模型还原精度 | **0.0014% 偏差**（门禁 ≤ 0.1%） |
| `/api/recalculate` 单次重算延迟 | **p50 = 4.06 ms · p95 = 4.87 ms** |
| 前端单元测试 & 生产分包构建 | **4 / 4 通过** · 首屏 entry **50.64 KB**（0 警告） |
| 三市场端到端联调 | 港股 `09992` · 美股 `AAPL` · A 股 `600519` 全通过（0 JS 报错、资产负债表 0.000% 平衡） |
| 持续集成 | `.github/workflows/ci.yml`（后端离线测试 + 前端单测 + Vite 构建） |

---

## 🧮 核心估值方法论公式 (Methodology)

### 1. 无杠杆自由现金流 (UFCF)
$$\text{UFCF}_t = \text{EBIT}_t \times (1 - T) + \text{D\&A}_t - \Delta\text{NWC}_t - \text{CapEx}_t$$

### 2. 加权平均资本成本 (WACC)
$$\text{WACC} = W_e \times K_e + W_d \times K_d \times (1 - T)$$
其中股权成本：
$$K_e = R_f + \beta \times \text{ERP} + \text{CRP} + \text{Size Premium}$$

### 3. DCF 终值 (Terminal Value)
- **Gordon 永续增长法**：$\text{TV}_{\text{gordon}} = \dfrac{\text{UFCF}_5 \times (1 + g)}{\text{WACC} - g}$
- **Exit 退出乘数法**：$\text{TV}_{\text{exit}} = \text{EBITDA}_5 \times \text{Exit Multiple}$

### 4. 统一企业价值到股权价值桥接 (EV-to-Equity Bridge)
$$\text{Equity Value} = \text{Enterprise Value} + \text{Cash} - \text{Total Debt} - \text{Minority Interest}$$
$$\text{Implied Price} = \frac{\text{Equity Value}}{\text{Diluted Shares}}$$

---

## 🔒 免责声明 (Disclaimer)

本系统为上市公司估值计算与辅助研究工具：
1. 计算结果基于公开披露的历史财报及用户设定的假设参数；
2. 输出的所有公允价值、敏感性矩阵与估值评级**不构成任何形式的投资建议、投资要约或买卖推荐**；
3. 投资决策请结合公司最新经营基本面与专业独立尽职调查审慎作出。
