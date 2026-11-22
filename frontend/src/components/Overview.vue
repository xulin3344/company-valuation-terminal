<template>
  <div class="page">
    <div class="page-header">
      <div class="title-wrap">
        <h2 class="page-title">财务与数据全景总览</h2>
        <div class="page-sub">全面透视历史财报、关键财务比率、真实质量检查与缺失科目行内补录</div>
      </div>
      <div class="header-badges">
        <span class="badge badge-market">{{ state.market }} 市场</span>
        <span class="badge badge-accent">{{ state.ticker }}</span>
        <span class="badge badge-curr">{{ currencyCode || '未知币种' }}</span>
        <span class="tag" :class="healthTag">{{ healthLabel }}</span>
      </div>
    </div>

    <!-- 核心指标 KPI Grid -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">最新营业收入</div>
        <div class="kpi-value accent">{{ sym }}{{ fmt(latestRev) }} <span class="kpi-unit">M</span></div>
        <div class="kpi-sub">历史趋势见下方图表</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">最新净利润</div>
        <div class="kpi-value" :class="(latestNet || 0) >= 0 ? 'good' : 'danger'">
          {{ sym }}{{ fmt(latestNet) }} <span class="kpi-unit">M</span>
        </div>
        <div class="kpi-sub">净利率 {{ latestNetMargin }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">最新毛利率</div>
        <div class="kpi-value warn">{{ latestGrossMargin }}</div>
        <div class="kpi-sub">毛利润: {{ sym }}{{ fmt(latestGrossProfit) }} M</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">营业利润 (EBIT)</div>
        <div class="kpi-value info">{{ sym }}{{ fmt(latestEbit) }} <span class="kpi-unit">M</span></div>
        <div class="kpi-sub">EBIT 利润率 {{ latestEbitMargin }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">现金储备 (Cash)</div>
        <div class="kpi-value good">{{ sym }}{{ fmt(balance.cash) }} <span class="kpi-unit">M</span></div>
        <div class="kpi-sub">货币资金与高流动性资产</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">有息总负债 (Debt)</div>
        <div class="kpi-value" :class="(balance.debt || 0) > 0 ? 'danger' : 'good'">
          {{ sym }}{{ fmt(balance.debt) }} <span class="kpi-unit">M</span>
        </div>
        <div class="kpi-sub">含少数股东权益: {{ sym }}{{ fmt(balance.minority_equity || 0) }} M</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">净负债 (Net Debt)</div>
        <div class="kpi-value" :class="netDebt <= 0 ? 'good' : 'warn'">
          {{ sym }}{{ fmt(netDebt) }} <span class="kpi-unit">M</span>
        </div>
        <div class="kpi-sub">{{ netDebt <= 0 ? '净现金充裕 🛡️' : '存在净负债杠杆' }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">当前股价与总股本</div>
        <div class="kpi-value">{{ sym }}{{ fmt(sf?.price) }} <span class="kpi-unit">{{ currencyCode }}</span></div>
        <div class="kpi-sub">总股本: {{ fmt(balance.shares_diluted, 1) }} M 股</div>
      </div>
    </div>

    <!-- 核心图表行 -->
    <div class="grid-2" style="margin-top:20px">
      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">历年营收与净利趋势 (含毛利率/净利率)</div>
          <span class="card-hint">双轴对比 / 百万 {{ currencyCode }}</span>
        </div>
        <IncomeChart
          :periods="periods"
          :revenue="income.revenue"
          :netIncome="income.net_income"
          :grossProfit="income.gross_profit"
        />
      </div>

      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">最新期成本与费用结构占比</div>
          <span class="card-hint">COGS vs 运营费用 vs 营业利润</span>
        </div>
        <ExpenseBreakdownChart
          :cogs="latestCogs"
          :selling="latestSelling"
          :admin="latestAdmin"
          :rd="latestRd"
          :ebit="latestEbit"
        />
      </div>
    </div>

    <!-- 数据质量与缺失科目行内补录卡片（修复原版逻辑反转 Bug + 实现方案决策 ①） -->
    <div class="card" style="margin-top:20px" v-if="q">
      <div class="card-header-clean">
        <div class="card-title">财报数据质量检查与缺失科目行内补录</div>
        <div style="display:flex;align-items:center;gap:10px">
          <span class="card-hint">数据源: {{ state.analyzeResult?.source }} · 耗时: {{ state.analyzeResult?.elapsed_seconds }}s</span>
          <button class="btn btn-xs" @click="showOverridePanel = !showOverridePanel">
            {{ showOverridePanel ? '收起补录表单' : '✏️ 手工补录/修正科目' }}
          </button>
        </div>
      </div>

      <div class="quality-grid">
        <div v-if="missingByModel.length > 0" class="quality-item">
          <div class="quality-label">缺失科目（补录前对应关键模型将自动降级）</div>
          <div v-for="item in missingByModel" :key="item.model" class="missing-row">
            <span class="missing-model">{{ getModelName(item.model) }}:</span>
            <span v-for="acc in item.accounts" :key="acc" class="tag tag-warn">{{ getAccountName(acc) }}</span>
          </div>
        </div>

        <div v-if="q.degraded_models?.length" class="quality-item">
          <div class="quality-label">触发自降级的模型</div>
          <div class="tags">
            <span v-for="(d, idx) in q.degraded_models" :key="idx" class="tag tag-danger">
              {{ getModelName(Array.isArray(d) ? d[0] : d) }} ({{ Array.isArray(d) ? d[1] : '' }})
            </span>
          </div>
        </div>

        <div v-if="q.derived_accounts?.length" class="quality-item">
          <div class="quality-label">自动推导补全科目（基于会计勾稽）</div>
          <div class="tags">
            <span v-for="k in q.derived_accounts" :key="k" class="tag tag-good">{{ getAccountName(k) }}</span>
          </div>
        </div>

        <div v-if="q.warnings?.length" class="quality-item full-width">
          <div class="quality-label">数据质量预警</div>
          <div v-for="w in q.warnings" :key="w" class="warning-text">⚠ {{ w }}</div>
        </div>

        <div v-if="missingByModel.length === 0 && !q.warnings?.length && !q.degraded_models?.length" class="quality-success full-width">
          ✓ 必需核心科目完整，未检测到数据缺失或预警
        </div>
      </div>

      <!-- 行内手工补录区 -->
      <div v-if="showOverridePanel || missingUniqueAccounts.length > 0" class="override-box">
        <div class="override-title">
          🛠️ 手工补录 / 校准核心财务科目（单位：百万 {{ currencyCode }}；股价为每股）
        </div>
        <div class="override-grid">
          <label v-for="field in overrideFields" :key="field.key" class="override-field">
            <span class="override-label">
              {{ field.label }}
              <span v-if="missingUniqueAccounts.includes(field.key)" class="tag tag-warn" style="margin-left:4px;font-size:9px">缺失</span>
            </span>
            <input
              class="field mono"
              type="number"
              step="any"
              v-model="overrideDraft[field.key]"
              :placeholder="field.placeholder"
            />
          </label>
        </div>
        <div class="override-actions">
          <button class="btn btn-primary btn-sm" @click="submitOverrides" :disabled="state.loading">
            ✓ 应用补录并重新计算全模型
          </button>
          <button class="btn btn-sm" @click="resetOverrides">重置输入</button>
        </div>
      </div>
    </div>

    <!-- 损益表与资产负债表（支持垂直拖拽调高） -->
    <div class="grid-2" style="margin-top:20px">
      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">标准利润表 (百万, 历史周期)</div>
          <span class="card-hint">单位: {{ currencyCode || '原报表币种' }} · 可拖拽底部调高</span>
        </div>
        <div class="table-scroll" style="height:360px">
          <table class="data-table">
            <thead>
              <tr>
                <th style="min-width:140px">科目名称</th>
                <th v-for="(p, i) in periods" :key="i">{{ p }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="acc in incomeRows" :key="acc" :class="{ 'highlight-row': isImportantAccount(acc) }">
                <td class="acc-cell">
                  <span class="acc-name">{{ getAccountName(acc) }}</span>
                  <span class="acc-key">{{ acc }}</span>
                </td>
                <td v-for="(v, i) in income[acc]" :key="i" class="mono font-val">{{ fmt(v) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">资产负债表关键科目 (最新期)</div>
          <span class="card-hint">单位: {{ currencyCode || '原报表币种' }} · 可拖拽底部调高</span>
        </div>
        <div class="table-scroll" style="height:360px">
          <table class="data-table">
            <thead>
              <tr>
                <th>科目名称</th>
                <th>最新账面价值</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(v, k) in balance" :key="k" :class="{ 'highlight-row': isImportantAccount(k) }">
                <td class="acc-cell">
                  <span class="acc-name">{{ getAccountName(k) }}</span>
                  <span class="acc-key">{{ k }}</span>
                </td>
                <td class="mono font-val accent">
                  {{ k === 'shares_diluted' ? fmt(v) + ' M股' : sym + fmt(v) + ' M' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { state, runAnalyze, activeCurrency, activeCurrencySymbol } from '../store.js'
import IncomeChart from '../charts/IncomeChart.vue'
import ExpenseBreakdownChart from '../charts/ExpenseBreakdownChart.vue'
import { getAccountName, getModelName, formatNumber, formatPercent } from '../utils/financials.js'

const sf = computed(() => state.analyzeResult?.standard_financials)
const income = computed(() => sf.value?.income || {})
const balance = computed(() => sf.value?.balance || {})
const periods = computed(() => sf.value?.periods || [])
const q = computed(() => state.analyzeResult?.quality)
const currencyCode = computed(() => activeCurrency())
const sym = computed(() => activeCurrencySymbol())

const showOverridePanel = ref(false)
const overrideDraft = reactive({})

const overrideFields = [
  { key: 'revenue', label: '最新营业收入 (M)', placeholder: '留空保持原值' },
  { key: 'da', label: '折旧与摊销 D&A (M)', placeholder: '留空保持原值' },
  { key: 'capex', label: '资本开支 CapEx (M)', placeholder: '留空保持原值' },
  { key: 'cash', label: '现金及等价物 (M)', placeholder: '留空保持原值' },
  { key: 'debt', label: '有息总负债 (M)', placeholder: '留空保持原值' },
  { key: 'minority_equity', label: '少数股东权益 (M)', placeholder: '留空保持原值' },
  { key: 'shares_diluted', label: '稀释总股本 (M股)', placeholder: '留空保持原值' },
  { key: 'price', label: '当前股价 (每股)', placeholder: '留空保持原值' },
]

watch(() => state.ticker, () => {
  resetOverrides()
})

// 正确展平字典结构的 q.missing: { model: [missing_acc, ...] }
const missingByModel = computed(() => {
  const m = q.value?.missing
  if (!m || typeof m !== 'object') return []
  return Object.entries(m)
    .filter(([, accounts]) => Array.isArray(accounts) && accounts.length > 0)
    .map(([model, accounts]) => ({ model, accounts }))
})

const missingUniqueAccounts = computed(() => {
  const set = new Set()
  missingByModel.value.forEach(item => item.accounts.forEach(acc => set.add(acc)))
  return Array.from(set)
})

function resetOverrides() {
  Object.keys(overrideDraft).forEach(k => delete overrideDraft[k])
}

async function submitOverrides() {
  const payload = {}
  for (const [k, v] of Object.entries(overrideDraft)) {
    if (v !== '' && v != null && !Number.isNaN(Number(v))) {
      payload[k] = Number(v)
    }
  }
  if (Object.keys(payload).length === 0) return
  await runAnalyze(state.ticker, state.market, payload)
  showOverridePanel.value = false
  resetOverrides()
}

const incomeRows = computed(() => Object.keys(income.value).filter(k => Array.isArray(income.value[k])))

function getLastVal(arr) {
  if (!arr || !arr.length) return null
  for (let i = arr.length - 1; i >= 0; i--) {
    if (arr[i] != null) return arr[i]
  }
  return null
}

const latestRev = computed(() => getLastVal(income.value?.revenue))
const latestNet = computed(() => getLastVal(income.value?.net_income))
const latestGrossProfit = computed(() => getLastVal(income.value?.gross_profit))
const latestEbit = computed(() => getLastVal(income.value?.ebit))
const latestCogs = computed(() => getLastVal(income.value?.cogs))
const latestSelling = computed(() => getLastVal(income.value?.selling_expense))
const latestAdmin = computed(() => getLastVal(income.value?.admin_expense))
const latestRd = computed(() => getLastVal(income.value?.rd_expense))

const latestGrossMargin = computed(() => (latestRev.value && latestGrossProfit.value != null ? formatPercent(latestGrossProfit.value / latestRev.value) : '—'))
const latestNetMargin = computed(() => (latestRev.value && latestNet.value != null ? formatPercent(latestNet.value / latestRev.value) : '—'))
const latestEbitMargin = computed(() => (latestRev.value && latestEbit.value != null ? formatPercent(latestEbit.value / latestRev.value) : '—'))
const netDebt = computed(() => (balance.value?.debt || 0) - (balance.value?.cash || 0))

const healthTag = computed(() => {
  const h = state.analyzeResult?.health
  if (h === 'good') return 'tag-good'
  if (h === 'partial') return 'tag-warn'
  return 'tag-danger'
})
const healthLabel = computed(() => {
  const h = state.analyzeResult?.health
  if (h === 'good') return '数据健康'
  if (h === 'partial') return '部分缺失'
  return '关键缺失'
})

function isImportantAccount(acc) {
  return ['revenue', 'gross_profit', 'ebit', 'net_income', 'cash', 'debt', 'minority_equity', 'shares_diluted', 'total_assets'].includes(acc)
}
function fmt(v, d = 2) { return formatNumber(v, d) }
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }
.title-wrap { display: flex; flex-direction: column; gap: 4px; }
.page-title { font-size: 20px; font-weight: 700; color: var(--text-0); }
.page-sub { font-size: 12px; color: var(--text-3); }
.header-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.badge { padding: 4px 10px; background: var(--bg-2); border-radius: 6px; font-size: 12px; font-weight: 600; color: var(--text-1); border: 1px solid var(--border); }
.badge-market { color: var(--text-2); }
.badge-accent { background: var(--accent-dim); color: var(--accent); border-color: var(--accent); }
.badge-curr { font-family: var(--font-mono); color: var(--warn); }

.kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.kpi-card { background: var(--bg-1); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; }
.kpi-label { font-size: 11px; color: var(--text-3); font-weight: 500; text-transform: uppercase; letter-spacing: 0.04em; }
.kpi-value { font-size: 22px; font-weight: 700; font-family: var(--font-mono); color: var(--text-0); }
.kpi-unit { font-size: 12px; font-weight: normal; color: var(--text-3); margin-left: 2px; }
.kpi-sub { font-size: 11px; color: var(--text-2); margin-top: 2px; }
.kpi-value.accent { color: var(--accent); }
.kpi-value.good { color: var(--good); }
.kpi-value.warn { color: var(--warn); }
.kpi-value.danger { color: var(--danger); }
.kpi-value.info { color: #38bdf8; }

.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.card-header-clean { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; border-bottom: 1px solid var(--border); padding-bottom: 8px; flex-wrap: wrap; gap: 8px; }
.card-hint { font-size: 11px; color: var(--text-3); font-family: var(--font-mono); }

.quality-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.quality-item { display: flex; flex-direction: column; gap: 6px; }
.quality-item.full-width { grid-column: span 2; }
.quality-label { font-size: 11px; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
.missing-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; }
.missing-model { font-weight: 600; color: var(--text-1); }
.tags { display: flex; flex-wrap: wrap; gap: 6px; }
.warning-text { color: var(--warn); font-size: 12px; padding: 6px 10px; background: rgba(251, 191, 36, 0.1); border-radius: 4px; border-left: 3px solid var(--warn); }
.quality-success { color: var(--good); font-size: 13px; font-weight: 600; padding: 8px 0; }

.override-box { margin-top: 16px; padding: 14px; background: var(--bg-2); border: 1px dashed var(--accent); border-radius: 8px; }
.override-title { font-size: 12px; font-weight: 700; color: var(--text-0); margin-bottom: 10px; }
.override-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
.override-field { display: flex; flex-direction: column; gap: 4px; }
.override-label { font-size: 11px; color: var(--text-2); }
.override-actions { margin-top: 12px; display: flex; gap: 8px; }

.btn-xs { padding: 3px 8px; font-size: 11px; }
.btn-sm { padding: 6px 12px; font-size: 12px; }
.acc-cell { display: flex; flex-direction: column; gap: 2px; }
.acc-name { font-weight: 500; color: var(--text-0); }
.acc-key { font-size: 10px; color: var(--text-3); font-family: var(--font-mono); }
.font-val { font-size: 13px; }
.highlight-row { background: var(--bg-2); }
.highlight-row .acc-name { color: var(--accent); font-weight: 600; }

@media (max-width: 900px) {
  .grid-2, .quality-grid { grid-template-columns: 1fr; }
  .quality-item.full-width { grid-column: span 1; }
}
</style>
