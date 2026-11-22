import test from 'node:test'
import assert from 'node:assert/strict'

import {
  getAccountName,
  getModelName,
  getCurrencySymbol,
  formatNumber,
  formatPercent,
  formatMoney,
} from '../src/utils/financials.js'
import {
  STOCK_DATABASE,
  fuzzySearchStocks,
  getCompanyProfile,
} from '../src/utils/stockDictionary.js'

test('getCurrencySymbol resolves multi-market currencies without hardcoding ¥', () => {
  assert.equal(getCurrencySymbol('USD'), '$')
  assert.equal(getCurrencySymbol('HKD'), 'HK$')
  assert.equal(getCurrencySymbol('CNY'), '¥')
  assert.equal(getCurrencySymbol('EUR'), '€')
  assert.equal(getCurrencySymbol('', 'US'), '$')
  assert.equal(getCurrencySymbol('', 'HK'), 'HK$')
  assert.equal(getCurrencySymbol('', 'CN'), '¥')
})

test('formatNumber / formatPercent / formatMoney handle valid & nullish inputs', () => {
  assert.equal(formatNumber(null), '—')
  assert.equal(formatNumber(undefined), '—')
  assert.equal(formatNumber(NaN), '—')
  assert.equal(formatNumber(1234.567, 2), '1,234.57')

  assert.equal(formatPercent(0.2346, 1), '23.5%')
  assert.equal(formatPercent(null), '—')

  assert.equal(formatMoney(228.5, 'USD', 2), '$228.5')
  assert.equal(formatMoney(143.0, 'HKD', 2), 'HK$143')
  assert.equal(formatMoney(null, 'USD'), '—')
})

test('getAccountName & getModelName map known keys and fall back gracefully', () => {
  assert.match(getAccountName('total_assets'), /资产总计/)
  assert.match(getAccountName('minority_equity'), /少数股东权益/)
  assert.equal(getAccountName('custom_metric'), 'custom_metric')

  assert.match(getModelName('dcf_gordon'), /DCF/)
  assert.match(getModelName('comps_ev_ebitda'), /EV\/EBITDA/)
  assert.equal(getModelName('unknown_model'), 'unknown_model')
})

test('fuzzySearchStocks & getCompanyProfile integrity (incl. MiniMax, USD fallback & Pop Mart)', () => {
  const pm = fuzzySearchStocks('ppmt', 'HK')
  assert.ok(pm.some(s => s.ticker === '09992'))

  const aapl = getCompanyProfile('AAPL', 'US', null, null)
  assert.ok(aapl && aapl.market === 'US')

  const customUs = getCompanyProfile(
    'NEWCO',
    'US',
    { income: { revenue: [1000], net_income: [-50] }, balance: { cash: 200, debt: 50 } },
    { currency: 'USD', company_name: 'NewCo Inc.' }
  )
  assert.equal(customUs.advice.primary.method, 'comps')
  assert.ok(customUs.financialTraits.some(t => t.includes('$1,000 M')))

  const mm = STOCK_DATABASE.find(s => s.ticker === '00100')
  assert.ok(mm)
  assert.notEqual(mm.ipoYear, '2025年')
  assert.equal(mm.advice.primary.method, 'comps')

  const zp = STOCK_DATABASE.find(s => s.ticker === '02513')
  assert.ok(zp)
  assert.equal(zp.advice.primary.method, 'comps')
})
