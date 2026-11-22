<template>
  <div class="page">
    <div class="page-header">
      <div class="title-wrap">
        <h2 class="page-title">综合估值汇总决策看板</h2>
        <div class="page-sub">多模型交叉加权决断，支持拖动权重滑杆自动归一化并毫秒级重算</div>
      </div>
      <div class="header-badges" v-if="summary">
        <span class="badge badge-rating" :class="ratingClass">{{ summary.rating }}</span>
        <span v-if="summary.upside != null" class="badge badge-upside" :class="upsideClass">
          {{ summary.upside >= 0 ? '+' : '' }}{{ pct(summary.upside) }} 空间
        </span>
      </div>
    </div>

    <!-- 顶部核心决策大卡片 -->
    <div class="grid-summary">
      <div class="card summary-main-card">
        <div class="center-tag">综合合理价值中枢 ({{ currencyCode }})</div>
        <div class="center-price-wrap" v-if="summary?.fair_value != null">
          <span class="currency-sym">{{ sym }}</span>
          <span class="center-price accent">{{ fmt(summary.fair_value) }}</span>
          <span class="center-unit">{{ currencyCode }} / 股</span>
        </div>
        <div v-else class="unavailable-banner">
          ⚠ 当前全部估值模型均因数据缺失或亏损而自动降级，请前往「财务全景总览」补录数据或调整假设。
        </div>

        <div class="price-contrast-bar">
          <div class="contrast-item">
            <span class="c-label">当前市场价格 ({{ currencyCode }})</span>
            <span class="c-val mono">{{ currentPrice > 0 ? `${sym}${fmt(currentPrice)}` : '缺失' }}</span>
          </div>
          <div class="contrast-arrow">➔</div>
          <div class="contrast-item">
            <span class="c-label">潜在空间 (Upside)</span>
            <span class="c-val mono" :class="upsideClass">
              {{ summary?.upside != null ? `${summary.upside >= 0 ? '+' : ''}${pct(summary.upside)}` : '无法计算' }}
            </span>
          </div>
          <div class="contrast-divider"></div>
          <div class="contrast-item">
            <span class="c-label">综合评级</span>
            <span class="c-val font-bold" :class="ratingClass">{{ summary?.rating || '—' }}</span>
          </div>
        </div>

        <div class="range-boxes">
          <div class="range-box">
            <span class="r-title">核心加权区间 (Weighted Range)</span>
            <span class="r-val mono">
              {{ summary?.weighted_low != null ? `${sym}${fmt(summary.weighted_low)} ~ ${sym}${fmt(summary.weighted_high)}` : '—' }}
            </span>
          </div>
          <div class="range-box">
            <span class="r-title">全模型包络区间 (Envelope Range)</span>
            <span class="r-val mono">
              {{ summary?.full_low != null ? `${sym}${fmt(summary.full_low)} ~ ${sym}${fmt(summary.full_high)}` : '—' }}
            </span>
          </div>
        </div>
      </div>

      <!-- 参与计算的模型明细 + 交互式权重滑杆（自动归一化） -->
      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">估值模型明细与互动权重滑杆</div>
          <button class="btn btn-xs" @click="resetEqualWeights">均等权重重置</button>
        </div>
        <div class="table-scroll" style="height:280px">
          <table class="data-table" v-if="summary">
            <thead>
              <tr>
                <th>模型名称</th>
                <th>测算每股</th>
                <th>合理区间</th>
                <th style="min-width:150px">权重调节 / 有效占比</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in summary.models" :key="m.key" :class="{ disabled: !m.available }">
                <td class="font-semibold">
                  <span class="status-dot" :class="m.available ? 'dot-active' : 'dot-inactive'"></span>
                  {{ m.label }}
                </td>
                <td class="mono" :class="m.available ? 'accent font-bold' : 'text-muted'">
                  {{ m.available ? sym + fmt(m.price) : '—' }}
                </td>
                <td class="mono font-sm">
                  {{ m.available ? `${sym}${fmt(m.low)} ~ ${sym}${fmt(m.high)}` : (`排除: ${m.exclude_reason}`) }}
                </td>
                <td>
                  <div class="slider-cell" v-if="m.available">
                    <input
                      type="range"
                      min="0"
                      max="100"
                      step="5"
                      :value="Math.round((getRawWeight(m.key)) * 100)"
                      @input="onWeightSlide(m.key, $event.target.value)"
                      class="weight-slider"
                    />
                    <span class="mono eff-weight" title="自动归一化后的实际参与权重">
                      {{ pct(m.effective_weight ?? m.weight, 1) }}
                    </span>
                  </div>
                  <span v-else class="text-muted font-sm">已降级</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 经典足球场图（参考线已修复至 xAxis） -->
    <div class="card" style="margin-top:20px" v-if="footballData && footballData.models.length">
      <div class="card-header-clean">
        <div class="card-title">估值区间足球场图 (Football Field Range Chart)</div>
        <span class="card-hint">红色垂直虚线: 当前市价 · 主题色垂直虚线: 加权中枢</span>
      </div>
      <div style="padding: 10px 0">
        <FootballField :data="footballData" />
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { state, scheduleRecalculate, recalculateNow, activeCurrency, activeCurrencySymbol } from '../store.js'
import FootballField from '../charts/FootballField.vue'
import { formatNumber, formatPercent } from '../utils/financials.js'

const summary = computed(() => state.result?.summary)
const currencyCode = computed(() => activeCurrency())
const sym = computed(() => activeCurrencySymbol())

// 修复：项目载入时回退读取 assumptions.summary.current_price
const currentPrice = computed(() => {
  const fromAssump = state.assumptions?.summary?.current_price
  if (fromAssump != null && fromAssump > 0) return fromAssump
  return state.analyzeResult?.standard_financials?.price || 0
})

function getRawWeight(key) {
  const item = state.assumptions?.summary?.models?.find(m => m.key === key)
  return item ? item.weight : 0.2
}

function onWeightSlide(key, valStr) {
  const models = state.assumptions?.summary?.models
  if (!models) return
  const item = models.find(m => m.key === key)
  if (!item) return
  item.weight = Number(valStr) / 100
  scheduleRecalculate(50)
}

function resetEqualWeights() {
  const models = state.assumptions?.summary?.models
  if (!models) return
  models.forEach(m => { m.weight = 0.2 })
  recalculateNow()
}

const footballData = computed(() => {
  if (!summary.value || summary.value.unavailable_all) return null
  return {
    models: summary.value.models
      .filter(m => m.available)
      .map(m => ({ name: m.label, low: m.low, high: m.high, price: m.price })),
    currentPrice: currentPrice.value,
    fairValue: summary.value.fair_value,
  }
})

const upsideClass = computed(() => {
  const u = summary.value?.upside
  if (u == null) return 'text-muted'
  if (u > 0.15) return 'good'
  if (u < -0.1) return 'danger'
  return 'warn'
})

const ratingClass = computed(() => {
  const r = summary.value?.rating || ''
  if (r.includes('无法')) return 'warn'
  if (r.includes('显著低估') || r.includes('低估')) return 'good'
  if (r.includes('高估')) return 'danger'
  return 'accent'
})

function fmt(v, d = 2) { return formatNumber(v, d) }
function pct(v, d = 1) { return formatPercent(v, d) }
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }
.title-wrap { display: flex; flex-direction: column; gap: 4px; }
.page-title { font-size: 20px; font-weight: 700; color: var(--text-0); }
.page-sub { font-size: 12px; color: var(--text-3); }
.header-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.badge { padding: 5px 12px; border-radius: 6px; font-size: 13px; font-weight: 700; border: 1px solid var(--border); font-family: var(--font-mono); }
.badge-rating.good { background: rgba(74, 222, 128, 0.15); color: var(--good); border-color: var(--good); }
.badge-rating.danger { background: rgba(248, 113, 113, 0.15); color: var(--danger); border-color: var(--danger); }
.badge-rating.warn { background: rgba(251, 191, 36, 0.15); color: var(--warn); border-color: var(--warn); }
.badge-rating.accent { background: var(--accent-dim); color: var(--accent); border-color: var(--accent); }
.badge-upside { background: var(--bg-2); }

.grid-summary { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.summary-main-card { display: flex; flex-direction: column; justify-content: space-between; padding: 24px; background: linear-gradient(135deg, var(--bg-1) 0%, var(--bg-2) 100%); border: 1px solid var(--border-strong); }
.center-tag { font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-3); font-weight: 600; margin-bottom: 6px; }
.center-price-wrap { display: flex; align-items: baseline; gap: 4px; margin-bottom: 18px; }
.currency-sym { font-size: 24px; font-weight: 700; color: var(--accent); }
.center-price { font-size: 46px; font-weight: 900; font-family: var(--font-mono); line-height: 1; }
.center-unit { font-size: 13px; color: var(--text-3); margin-left: 4px; }
.unavailable-banner { padding: 14px; margin-bottom: 16px; border-radius: 8px; background: rgba(251, 191, 36, 0.12); color: var(--warn); font-size: 13px; font-weight: 600; }

.price-contrast-bar { display: flex; align-items: center; gap: 14px; padding: 12px 16px; background: var(--bg-1); border-radius: 8px; border: 1px solid var(--border); margin-bottom: 18px; flex-wrap: wrap; }
.contrast-item { display: flex; flex-direction: column; gap: 2px; }
.contrast-arrow { color: var(--text-3); font-size: 14px; }
.contrast-divider { width: 1px; height: 28px; background: var(--border); margin: 0 4px; }
.c-label { font-size: 11px; color: var(--text-3); }
.c-val { font-size: 14px; font-weight: 600; }

.range-boxes { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.range-box { padding: 10px 12px; background: var(--bg-1); border-radius: 6px; border: 1px solid var(--border); display: flex; flex-direction: column; gap: 4px; }
.r-title { font-size: 10px; color: var(--text-3); text-transform: uppercase; }
.r-val { font-size: 13px; font-weight: 600; color: var(--text-0); }

.card-header-clean { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; border-bottom: 1px solid var(--border); padding-bottom: 8px; }
.card-hint { font-size: 11px; color: var(--text-3); font-family: var(--font-mono); }
.btn-xs { padding: 3px 8px; font-size: 11px; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 6px; }
.dot-active { background: var(--accent); box-shadow: 0 0 6px var(--accent); }
.dot-inactive { background: var(--text-3); }

.slider-cell { display: flex; align-items: center; gap: 8px; justify-content: flex-end; }
.weight-slider { width: 88px; accent-color: var(--accent); cursor: pointer; }
.eff-weight { min-width: 44px; text-align: right; font-weight: 600; color: var(--accent); }

.disabled { opacity: 0.45; }
.font-semibold { font-weight: 600; }
.font-bold { font-weight: 700; }
.font-sm { font-size: 11px; }
.good { color: var(--good); }
.warn { color: var(--warn); }
.danger { color: var(--danger); }
.accent { color: var(--accent); }
.text-muted { color: var(--text-3); }

@media (max-width: 900px) { .grid-summary { grid-template-columns: 1fr; } }
</style>
