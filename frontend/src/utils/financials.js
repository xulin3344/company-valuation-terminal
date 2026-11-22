// 财务科目中文对照、币种符号与格式化工具函数
export const ACCOUNT_NAMES = {
  revenue: '营业收入 (Revenue)',
  cogs: '营业成本 (COGS)',
  gross_profit: '毛利润 (Gross Profit)',
  selling_expense: '销售费用 (Selling Exp)',
  admin_expense: '管理费用 (Admin Exp)',
  rd_expense: '研发费用 (R&D Exp)',
  interest_expense: '利息/财务费用 (Interest Exp)',
  ebit: '息税前利润 (EBIT)',
  ebitda: '税息折旧摊销前利润 (EBITDA)',
  pretax_profit: '税前利润 (Pretax Profit)',
  tax_expense: '所得税费用 (Tax Expense)',
  net_income: '净利润 (Net Income)',
  minority_pnl: '少数股东损益 (Minority PnL)',
  da: '折旧与摊销 (D&A)',
  capex: '资本开支 (CapEx)',
  operating_cash_flow: '经营活动现金流 (OCF)',
  eps_diluted: '稀释每股收益 (EPS)',
  cash: '现金及等价物 (Cash)',
  debt: '有息总负债 (Total Debt)',
  minority_equity: '少数股东权益 (Minority Equity)',
  total_equity: '所有者权益合计 (Total Equity)',
  total_assets: '资产总计 (Total Assets)',
  total_liabilities: '负债合计 (Total Liabilities)',
  shares_diluted: '稀释总股本 (Shares)',
  price: '当前股价 (Price)',
}

export const MODEL_NAMES = {
  dcf: 'DCF 现金流折现',
  dcf_gordon: 'DCF 永续增长法',
  dcf_exit: 'DCF 退出乘数法',
  comps_pe: '可比公司 P/E 法',
  comps_ev_ebitda: '可比公司 EV/EBITDA 法',
  comps_ev_ebit: '可比公司 EV/EBIT 法',
  sotp: 'SOTP 分部加总法',
}

const CURRENCY_SYMBOLS = {
  CNY: '¥',
  RMB: '¥',
  HKD: 'HK$',
  USD: '$',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
}

export function getAccountName(key) {
  return ACCOUNT_NAMES[key] || key
}

export function getModelName(key) {
  return MODEL_NAMES[key] || key
}

export function getCurrencySymbol(currencyCode, market = '') {
  const code = String(currencyCode || '').trim().toUpperCase()
  if (code && CURRENCY_SYMBOLS[code]) return CURRENCY_SYMBOLS[code]
  if (code) return `${code} `
  const m = String(market || '').trim().toUpperCase()
  if (m === 'US') return '$'
  if (m === 'HK') return 'HK$'
  return '¥'
}

export function formatNumber(v, digits = 2) {
  if (v == null || Number.isNaN(Number(v))) return '—'
  return Number(v).toLocaleString('zh-CN', {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  })
}

export function formatPercent(v, digits = 1) {
  if (v == null || Number.isNaN(Number(v))) return '—'
  return (Number(v) * 100).toFixed(digits) + '%'
}

export function formatMoney(v, currencyCode = 'CNY', digits = 2, market = '') {
  if (v == null || Number.isNaN(Number(v))) return '—'
  return `${getCurrencySymbol(currencyCode, market)}${formatNumber(v, digits)}`
}
