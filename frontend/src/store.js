import { reactive, watch } from 'vue'
import { analyze as apiAnalyze, recalculate } from './api.js'
import { getCurrencySymbol } from './utils/financials.js'

export const state = reactive({
  ticker: '',
  companyName: '',
  market: 'HK',
  loading: false,
  error: null,
  analyzeResult: null,
  dataVerification: null,
  assumptions: null,
  baseAssumptionsSnapshot: null,
  scenario: 'base', // 'bear' | 'base' | 'bull'
  result: null,
  recalcTime: 0,
  updateTime: 0,
  theme: localStorage.getItem('valuation-theme') || 'dark',
  accent: localStorage.getItem('valuation-accent') || 'teal',
})

watch(() => state.theme, (val) => {
  document.documentElement.setAttribute('data-theme', val)
  localStorage.setItem('valuation-theme', val)
}, { immediate: true })

watch(() => state.accent, (val) => {
  document.documentElement.setAttribute('data-accent', val)
  localStorage.setItem('valuation-accent', val)
}, { immediate: true })

export function activeCurrency() {
  return state.analyzeResult?.currency || state.assumptions?.currency || (state.market === 'US' ? 'USD' : (state.market === 'HK' ? 'HKD' : 'CNY'))
}

export function activeCurrencySymbol() {
  return getCurrencySymbol(activeCurrency(), state.market)
}

export async function runAnalyze(ticker, market, overrides = null) {
  state.loading = true
  state.error = null
  try {
    const data = await apiAnalyze(ticker, market, overrides)
    state.ticker = data.ticker
    state.companyName = data.company_name || data.ticker
    state.market = data.market
    state.analyzeResult = data
    state.dataVerification = data.data_verification
    state.assumptions = data.assumptions
    state.baseAssumptionsSnapshot = JSON.parse(JSON.stringify(data.assumptions))
    state.scenario = 'base'
    state.result = data.result
    state.updateTime = Date.now()
  } catch (e) {
    state.error = e.response?.data?.detail || e.message
  } finally {
    state.loading = false
  }
}

// 80ms 防抖 + 请求递增序号防竞态，保证本机全链路重算稳定 <200ms
let recalcTimer = null
let recalcSeq = 0

export function scheduleRecalculate(delayMs = 80) {
  if (recalcTimer) clearTimeout(recalcTimer)
  recalcTimer = setTimeout(() => {
    recalculateNow()
  }, delayMs)
}

export async function recalculateNow() {
  if (!state.assumptions) return null
  if (recalcTimer) {
    clearTimeout(recalcTimer)
    recalcTimer = null
  }
  const mySeq = ++recalcSeq
  const t0 = performance.now()
  try {
    const res = await recalculate(state.assumptions)
    if (mySeq !== recalcSeq) return null // 丢弃过期响应
    state.result = res
    state.error = null // 重算成功后清除历史报错横幅
    state.recalcTime = performance.now() - t0
    return res
  } catch (e) {
    if (mySeq === recalcSeq) {
      state.error = e.response?.data?.detail || e.message
    }
    return null
  }
}

export async function applyGlobalScenario(type) {
  if (!state.baseAssumptionsSnapshot || !state.assumptions) return
  const base = JSON.parse(JSON.stringify(state.baseAssumptionsSnapshot))
  state.scenario = type

  if (type === 'base') {
    state.assumptions.wacc_inputs = base.wacc_inputs
    state.assumptions.forecast_assumptions = base.forecast_assumptions
    if (state.assumptions.dcf_params && base.dcf_params) {
      state.assumptions.dcf_params.g = base.dcf_params.g
      state.assumptions.dcf_params.exit_multiple = base.dcf_params.exit_multiple
    }
  } else if (type === 'bull') {
    state.assumptions.forecast_assumptions = {
      ...base.forecast_assumptions,
      ebit_margin: null, // 确保乐观毛利/增速调整 100% 传导至 EBIT/DCF
      growth: (base.forecast_assumptions.growth || []).map(g => Number((g * 1.2 + 0.02).toFixed(4))),
      gross_margin: (base.forecast_assumptions.gross_margin || []).map(m => Number(Math.min(0.95, m * 1.05).toFixed(4))),
    }
    state.assumptions.wacc_inputs = {
      ...base.wacc_inputs,
      rf: Math.max(0.015, Number(((base.wacc_inputs.rf ?? 0.04) - 0.005).toFixed(4))),
    }
    if (state.assumptions.dcf_params && base.dcf_params) {
      state.assumptions.dcf_params.g = Number(((base.dcf_params.g ?? 0.03) + 0.005).toFixed(4))
      state.assumptions.dcf_params.exit_multiple = Number(((base.dcf_params.exit_multiple ?? 14) * 1.15).toFixed(1))
    }
  } else if (type === 'bear') {
    state.assumptions.forecast_assumptions = {
      ...base.forecast_assumptions,
      ebit_margin: null,
      growth: (base.forecast_assumptions.growth || []).map(g => Number((g * 0.7 - 0.02).toFixed(4))),
      gross_margin: (base.forecast_assumptions.gross_margin || []).map(m => Number(Math.max(0.05, m * 0.95).toFixed(4))),
    }
    state.assumptions.wacc_inputs = {
      ...base.wacc_inputs,
      rf: Number(((base.wacc_inputs.rf ?? 0.04) + 0.005).toFixed(4)),
    }
    if (state.assumptions.dcf_params && base.dcf_params) {
      state.assumptions.dcf_params.g = Math.max(0.005, Number(((base.dcf_params.g ?? 0.03) - 0.008).toFixed(4)))
      state.assumptions.dcf_params.exit_multiple = Math.max(5.0, Number(((base.dcf_params.exit_multiple ?? 14) * 0.8).toFixed(1)))
    }
  }

  await recalculateNow()
}
