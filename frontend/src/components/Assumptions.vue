<template>
  <div class="page">
    <div class="page-header">
      <div class="title-wrap">
        <h2 class="page-title">估值模型核心假设参数</h2>
        <div class="page-sub">修改任何参数 80ms 内自动重算全模型（支持明细毛利费用驱动与直接 EBIT 利润率双模式切换）</div>
      </div>
      <div class="header-badges">
        <div class="preset-group">
          <span class="preset-label">全局情境:</span>
          <button class="btn btn-xs" :class="{ 'btn-primary': state.scenario === 'bull' }" @click="applyGlobalScenario('bull')">🚀 乐观 (Bull)</button>
          <button class="btn btn-xs" :class="{ 'btn-primary': state.scenario === 'base' }" @click="applyGlobalScenario('base')">⚖️ 基准 (Base)</button>
          <button class="btn btn-xs" :class="{ 'btn-primary': state.scenario === 'bear' }" @click="applyGlobalScenario('bear')">🛡️ 保守 (Bear)</button>
        </div>
        <span class="recalc-pill" v-if="state.recalcTime">
          ⚡ 重算 {{ state.recalcTime.toFixed(0) }}ms
        </span>
      </div>
    </div>

    <!-- 前端即时范围校验提示（提前拦截 g >= WACC 等发散组合） -->
    <div v-if="validationWarning" class="warn-banner">
      ⚠ {{ validationWarning }}
    </div>

    <!-- WACC 与 核心折现参数 -->
    <div class="grid-2">
      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">WACC 加权平均资本成本参数</div>
          <span class="card-hint">Ke = Rf + β×ERP + CRP + 规模溢价</span>
        </div>
        <div class="param-grid">
          <label v-for="f in waccFields" :key="f.key" class="param-box">
            <span class="param-label">
              {{ f.label }}
              <span v-if="f.isPct" class="pct-pill">{{ pct(wacc[f.key], 2) }}</span>
            </span>
            <input class="field mono" type="number" :step="f.step || 0.005" v-model.number="wacc[f.key]" @input="onWaccInput(f.key)" />
            <span class="param-hint">{{ f.hint }}</span>
          </label>
        </div>

        <div class="wacc-summary-box" v-if="state.result?.wacc">
          <div class="wacc-metric">
            <span class="w-label">权益资本成本 (Ke)</span>
            <span class="w-val mono">{{ pct(state.result.wacc.cost_of_equity) }}</span>
          </div>
          <div class="wacc-metric">
            <span class="w-label">税后债务成本 (Kd*(1-t))</span>
            <span class="w-val mono">{{ pct(state.result.wacc.after_tax_cost_of_debt) }}</span>
          </div>
          <div class="wacc-metric highlight">
            <span class="w-label">综合折现率 (WACC)</span>
            <span class="w-val mono accent font-bold">{{ pct(state.result.wacc.wacc) }}</span>
          </div>
        </div>
      </div>

      <!-- DCF 终值与宏观参数 -->
      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">DCF 终值与长期稳态假设</div>
          <span class="card-hint">Gordon 永续模型 & Exit 退出乘数</span>
        </div>
        <div class="param-grid">
          <label class="param-box">
            <span class="param-label">永续增长率 g <span class="pct-pill">{{ pct(dcf.g, 2) }}</span></span>
            <input class="field mono" type="number" step="0.002" v-model.number="dcf.g" @input="recalc" />
            <span class="param-hint">必须严格小于 WACC（通常 2% ~ 3.5%）</span>
          </label>
          <label class="param-box">
            <span class="param-label">退出乘数 (Exit EV/EBITDA)</span>
            <input class="field mono" type="number" step="0.5" v-model.number="dcf.exit_multiple" @input="recalc" />
            <span class="param-hint">默认取可比中位数，可按行业周期微调</span>
          </label>
          <label class="param-box">
            <span class="param-label">预测基准期营业收入 (百万 {{ currencyCode }})</span>
            <input class="field mono" type="number" v-model.number="forecast.base_revenue" @input="recalc" />
            <span class="param-hint">起始推演的最新完整年度营收</span>
          </label>
          <label class="param-box">
            <span class="param-label">有效所得税率 (与 WACC 同步) <span class="pct-pill">{{ pct(forecast.tax_rate, 1) }}</span></span>
            <input class="field mono" type="number" step="0.01" v-model.number="forecast.tax_rate" @input="onForecastTaxInput" />
            <span class="param-hint">历史有效税率 / 法定税率（支持 0%~99%）</span>
          </label>
          <label class="param-box full-span">
            <span class="param-label">营运资金增量比率 (ΔNWC % of ΔRev) <span class="pct-pill">{{ pct(forecast.nwc_pct_of_rev_delta, 1) }}</span></span>
            <input class="field mono" type="number" step="0.01" v-model.number="forecast.nwc_pct_of_rev_delta" @input="recalc" />
            <span class="param-hint">每增加 1 单位营收所需占用的净营运资金比率</span>
          </label>
        </div>
      </div>
    </div>

    <!-- 5年详细财务预测矩阵 -->
    <div class="card" style="margin-top:20px">
      <div class="card-header-clean">
        <div>
          <div class="card-title">未来 5 年财务明细假设预测 (Forecast Schedule)</div>
          <div class="driver-hint">
            当前 EBIT 驱动模式：
            <b class="accent">{{ useDirectEbit ? '直接 EBIT 利润率模式' : '自底向上明细模式 (毛利 - 销售 - 管理 - 其他费用)' }}</b>
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:8px">
          <button class="btn btn-xs" @click="toggleEbitDriver">
            {{ useDirectEbit ? '切换为毛利/费用明细驱动' : '切换为直接 EBIT 利润率驱动' }}
          </button>
        </div>
      </div>
      <div class="table-scroll" style="height:340px">
        <table class="data-table">
          <thead>
            <tr>
              <th style="min-width:210px">核心预测驱动因子</th>
              <th v-for="i in 5" :key="i">Year {{ i }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in visibleForecastRows" :key="row.key" :class="{ 'muted-row': row.muted }">
              <td class="font-semibold">
                {{ row.label }}
                <span class="row-hint">{{ row.muted ? '(参考展示)' : '(小数)' }}</span>
              </td>
              <td v-for="i in 5" :key="i">
                <div class="cell-input-wrap">
                  <input
                    class="field table-input mono"
                    type="number"
                    step="0.01"
                    v-model.number="forecast[row.key][i - 1]"
                    @input="onForecastCellEdit(row.key)"
                  />
                  <span class="cell-pct">{{ pct(forecast[row.key]?.[i - 1], 1) }}</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- SOTP 分部加总快捷入口 -->
    <div class="card" style="margin-top:20px">
      <div class="card-header-clean">
        <div class="card-title">🧩 SOTP 分部加总参数 (Sum of the Parts)</div>
        <span class="card-hint">适用于具有多元业务板块的控股集团</span>
      </div>
      <div class="sotp-summary-row">
        <div class="sotp-status-info">
          <div class="sotp-badge-row">
            <span class="sotp-status-badge" :class="sotpSegmentCount > 0 ? 'active' : 'inactive'">
              {{ sotpSegmentCount > 0 ? `已激活: ${sotpSegmentCount} 个业务分部` : '暂未配置业务分部 (处于自降级状态)' }}
            </span>
            <span class="sotp-price-metric" v-if="state.result?.sotp?.base?.implied_price">
              基准估值中枢: <b class="mono accent">{{ sym }}{{ state.result.sotp.base.implied_price.toFixed(2) }}</b>
            </span>
          </div>
          <span class="sotp-desc">
            {{ sotpSegmentCount > 0
              ? '当前标的已通过分部模型拆解估值，可前往 SOTP 工作台调整分部 EBIT、倍数与过桥参数。'
              : '可前往 SOTP 工作台套用行业/集团预设模板或手动新增自定义业务分部。' }}
          </span>
        </div>
        <button class="btn btn-sm btn-primary" @click="emit('navigate', 'sotp')">
          前往 SOTP 交互工作台 ➔
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, watch, computed } from 'vue'
import { state, scheduleRecalculate, applyGlobalScenario, activeCurrency, activeCurrencySymbol } from '../store.js'
import { formatPercent } from '../utils/financials.js'

const emit = defineEmits(['navigate'])
const currencyCode = computed(() => activeCurrency())
const sym = computed(() => activeCurrencySymbol())

const sotpSegmentCount = computed(() => state.assumptions?.sotp?.segments?.length || 0)

const waccFields = [
  { key: 'rf', label: '无风险利率 (Rf)', hint: '10年期国债收益率', isPct: true, step: 0.002 },
  { key: 'beta', label: '股票 Beta (β)', hint: '相对基准波动敏感度', isPct: false, step: 0.05 },
  { key: 'erp', label: '股权风险溢价 (ERP)', hint: '成熟市场基准溢价', isPct: true, step: 0.002 },
  { key: 'country_risk_premium', label: '国家风险溢价 (CRP)', hint: '跨市场/新兴市场风险补偿', isPct: true, step: 0.002 },
  { key: 'size_premium', label: '规模溢价 (Size)', hint: '小盘股流动性/规模补偿', isPct: true, step: 0.002 },
  { key: 'kd', label: '债务融资成本 (Kd)', hint: '有息负债综合利率', isPct: true, step: 0.002 },
  { key: 'weight_equity', label: '股权资本权重 (We)', hint: 'E / (E + D)', isPct: true, step: 0.01 },
  { key: 'tax_rate', label: '利息抵税税率 (t)', hint: '与预测有效税率联动', isPct: true, step: 0.01 },
]

const wacc = reactive({
  rf: 0.04,
  beta: 1.0,
  erp: 0.055,
  country_risk_premium: 0.0,
  size_premium: 0.0,
  kd: 0.035,
  weight_equity: 0.95,
  tax_rate: 0.21,
})

const forecast = reactive({
  growth: [0.1, 0.08, 0.06, 0.05, 0.04],
  gross_margin: [0.4, 0.4, 0.4, 0.4, 0.4],
  selling_ratio: [0.15, 0.15, 0.15, 0.15, 0.15],
  admin_ratio: [0.08, 0.08, 0.08, 0.08, 0.08],
  other_opex_ratio: [0, 0, 0, 0, 0],
  ebit_margin: null,
  da_pct: [0.045, 0.045, 0.045, 0.045, 0.045],
  capex_pct: [0.05, 0.05, 0.05, 0.05, 0.05],
  base_revenue: 0,
  tax_rate: 0.21,
  nwc_pct_of_rev_delta: 0.03,
})

const dcf = reactive({ g: 0.03, exit_multiple: 14.0 })

const useDirectEbit = computed(() => Array.isArray(forecast.ebit_margin) && forecast.ebit_margin.length === 5)

const visibleForecastRows = computed(() => {
  const rows = [
    { key: 'growth', label: '营业收入增长率', muted: false },
    { key: 'gross_margin', label: '综合毛利率', muted: useDirectEbit.value },
    { key: 'selling_ratio', label: '销售费用率', muted: useDirectEbit.value },
    { key: 'admin_ratio', label: '管理费用率', muted: useDirectEbit.value },
    { key: 'other_opex_ratio', label: '研发及其他经营费用率', muted: useDirectEbit.value },
  ]
  if (useDirectEbit.value) {
    rows.push({ key: 'ebit_margin', label: '★ 直接 EBIT 利润率 (生效中)', muted: false })
  }
  rows.push(
    { key: 'da_pct', label: '折旧与摊销 (D&A) 占比', muted: false },
    { key: 'capex_pct', label: '资本开支 (CapEx) 占比', muted: false },
  )
  return rows
})

const validationWarning = computed(() => {
  const curWacc = state.result?.wacc?.wacc
  if (curWacc != null && dcf.g >= curWacc) {
    return `永续增长率 g (${pct(dcf.g, 2)}) 必须严格小于 WACC (${pct(curWacc, 2)})，否则 Gordon 终值发散！`
  }
  if (wacc.weight_equity < 0 || wacc.weight_equity > 1) {
    return '股权资本权重 We 必须在 [0, 1] 范围内。'
  }
  if (forecast.tax_rate < 0 || forecast.tax_rate >= 1) {
    return '有效所得税率必须在 [0, 1) 范围内。'
  }
  return ''
})

watch(() => [state.assumptions, state.scenario, state.updateTime], () => {
  const a = state.assumptions
  if (!a) return
  Object.assign(wacc, {
    country_risk_premium: 0,
    size_premium: 0,
    ...(a.wacc_inputs || {}),
  })
  const fa = a.forecast_assumptions || {}
  Object.assign(forecast, {
    ...fa,
    growth: [...(fa.growth || [0.1, 0.08, 0.06, 0.05, 0.04])],
    gross_margin: [...(fa.gross_margin || [0.4, 0.4, 0.4, 0.4, 0.4])],
    selling_ratio: [...(fa.selling_ratio || [0.15, 0.15, 0.15, 0.15, 0.15])],
    admin_ratio: [...(fa.admin_ratio || [0.08, 0.08, 0.08, 0.08, 0.08])],
    other_opex_ratio: fa.other_opex_ratio ? [...fa.other_opex_ratio] : [0, 0, 0, 0, 0],
    ebit_margin: Array.isArray(fa.ebit_margin) ? [...fa.ebit_margin] : null,
    da_pct: [...(fa.da_pct || [0.045, 0.045, 0.045, 0.045, 0.045])],
    capex_pct: [...(fa.capex_pct || [0.05, 0.05, 0.05, 0.05, 0.05])],
  })
  if (a.dcf_params) {
    dcf.g = a.dcf_params.g
    dcf.exit_multiple = a.dcf_params.exit_multiple
  }
}, { immediate: true })

function onWaccInput(key) {
  if (key === 'tax_rate') {
    forecast.tax_rate = wacc.tax_rate
  }
  recalc()
}

function onForecastTaxInput() {
  wacc.tax_rate = forecast.tax_rate
  recalc()
}

function onForecastCellEdit(rowKey) {
  // 用户修改任何毛利率/费用率时，自动退出 ebit_margin 覆盖，确保改动 100% 传导至 EBIT 与 DCF
  if (['gross_margin', 'selling_ratio', 'admin_ratio', 'other_opex_ratio'].includes(rowKey)) {
    forecast.ebit_margin = null
  }
  recalc()
}

function toggleEbitDriver() {
  if (useDirectEbit.value) {
    forecast.ebit_margin = null
  } else {
    // 从当前自底向上结果平滑初始化 EBIT 利润率
    const rev = state.result?.forecast?.revenue || []
    const ebit = state.result?.forecast?.ebit || []
    if (rev.length === 5 && ebit.length === 5) {
      forecast.ebit_margin = rev.map((r, i) => (r > 0 ? Number((ebit[i] / r).toFixed(4)) : 0.15))
    } else {
      forecast.ebit_margin = [0.15, 0.15, 0.15, 0.15, 0.15]
    }
  }
  recalc()
}

function recalc() {
  if (!state.assumptions) return
  state.assumptions.wacc_inputs = { ...wacc }
  state.assumptions.forecast_assumptions = {
    ...forecast,
    growth: [...forecast.growth],
    gross_margin: [...forecast.gross_margin],
    selling_ratio: [...forecast.selling_ratio],
    admin_ratio: [...forecast.admin_ratio],
    other_opex_ratio: [...forecast.other_opex_ratio],
    ebit_margin: Array.isArray(forecast.ebit_margin) ? [...forecast.ebit_margin] : null,
    da_pct: [...forecast.da_pct],
    capex_pct: [...forecast.capex_pct],
  }
  if (state.assumptions.dcf_params) {
    state.assumptions.dcf_params.g = dcf.g
    state.assumptions.dcf_params.exit_multiple = dcf.exit_multiple
  }
  if (!validationWarning.value) {
    scheduleRecalculate()
  }
}

function pct(v, d = 2) { return formatPercent(v, d) }
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 18px; flex-wrap: wrap; gap: 12px; }
.title-wrap { display: flex; flex-direction: column; gap: 4px; }
.page-title { font-size: 20px; font-weight: 700; color: var(--text-0); }
.page-sub { font-size: 12px; color: var(--text-3); }
.header-badges { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }

.preset-group { display: flex; align-items: center; gap: 6px; background: var(--bg-2); padding: 4px 8px; border-radius: 6px; border: 1px solid var(--border); }
.preset-label { font-size: 11px; color: var(--text-3); }
.btn-xs { padding: 3px 8px; font-size: 11px; border-radius: 4px; }
.recalc-pill { font-size: 11px; color: var(--accent); font-family: var(--font-mono); background: var(--accent-dim); padding: 4px 8px; border-radius: 4px; border: 1px solid var(--accent); }

.warn-banner { margin-bottom: 16px; padding: 10px 14px; border-radius: 6px; background: rgba(245, 158, 11, 0.14); border: 1px solid var(--warn); color: var(--warn); font-size: 12px; font-weight: 600; }

.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.card-header-clean { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; border-bottom: 1px solid var(--border); padding-bottom: 8px; flex-wrap: wrap; gap: 8px; }
.card-hint { font-size: 11px; color: var(--text-3); font-family: var(--font-mono); }
.driver-hint { font-size: 11px; color: var(--text-2); margin-top: 2px; }

.param-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.param-box { display: flex; flex-direction: column; gap: 4px; }
.param-box.full-span { grid-column: span 2; }
.param-label { font-size: 11px; color: var(--text-2); font-weight: 500; display: flex; justify-content: space-between; align-items: center; }
.pct-pill { font-family: var(--font-mono); font-size: 10px; color: var(--accent); background: var(--accent-dim); padding: 0 5px; border-radius: 3px; }
.param-hint { font-size: 10px; color: var(--text-3); }

.wacc-summary-box { margin-top: 16px; padding: 12px 16px; background: var(--bg-2); border-radius: 8px; border: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
.wacc-metric { display: flex; flex-direction: column; gap: 2px; }
.wacc-metric.highlight { text-align: right; }
.w-label { font-size: 11px; color: var(--text-3); }
.w-val { font-size: 15px; font-weight: 600; color: var(--text-0); }
.w-val.accent { color: var(--accent); font-size: 18px; }

.cell-input-wrap { display: flex; flex-direction: column; gap: 2px; align-items: flex-end; }
.table-input { width: 100%; min-width: 78px; padding: 5px 8px; font-size: 12px; border-radius: 4px; }
.cell-pct { font-size: 10px; color: var(--text-3); font-family: var(--font-mono); }
.muted-row { opacity: 0.55; }
.row-hint { font-size: 10px; color: var(--text-3); font-weight: normal; margin-left: 4px; }
.font-semibold { font-weight: 600; }
.font-bold { font-weight: 700; }
.accent { color: var(--accent); }

.sotp-summary-row { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; background: var(--bg-2); border-radius: 8px; border: 1px solid var(--border); flex-wrap: wrap; gap: 16px; }
.sotp-status-info { display: flex; flex-direction: column; gap: 6px; }
.sotp-badge-row { display: flex; align-items: center; gap: 12px; }
.sotp-status-badge { padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }
.sotp-status-badge.active { background: var(--accent-dim); color: var(--accent); border: 1px solid var(--accent); }
.sotp-status-badge.inactive { background: var(--bg-3); color: var(--text-3); border: 1px solid var(--border); }
.sotp-price-metric { font-size: 13px; color: var(--text-1); }
.sotp-desc { font-size: 12px; color: var(--text-3); max-width: 600px; }

@media (max-width: 900px) {
  .grid-2, .param-grid { grid-template-columns: 1fr; }
  .param-box.full-span { grid-column: span 1; }
}
</style>
