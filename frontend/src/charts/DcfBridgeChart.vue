<template>
  <div ref="el" style="width:100%;height:320px"></div>
</template>

<script setup>
import { ref, watch, onMounted, onUnmounted } from 'vue'
import echarts from '../utils/echarts.js'
import { state, activeCurrencySymbol } from '../store.js'

const props = defineProps({
  pvUfcf: { type: Number, default: 0 },
  pvTerminal: { type: Number, default: 0 },
  cash: { type: Number, default: 0 },
  debt: { type: Number, default: 0 },
  minorityInterest: { type: Number, default: 0 },
  equityValue: { type: Number, default: 0 },
})

const el = ref(null)
let chart = null

function getThemeColor(varName, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(varName).trim() || fallback
}

function render() {
  if (!chart) return
  const sym = activeCurrencySymbol()
  const textColor = getThemeColor('--text-1', '#cbd5e1')
  const textColorMuted = getThemeColor('--text-3', '#94a3b8')
  const borderColor = getThemeColor('--border', 'rgba(255,255,255,0.08)')
  const accentColor = getThemeColor('--accent', '#0d9488')
  const goodColor = getThemeColor('--good', '#10b981')
  const dangerColor = getThemeColor('--danger', '#ef4444')
  const warnColor = getThemeColor('--warn', '#f59e0b')

  const pvUfcf = Number(props.pvUfcf) || 0
  const pvTerm = Number(props.pvTerminal) || 0
  const ev = pvUfcf + pvTerm
  const cash = Number(props.cash) || 0
  const debt = Number(props.debt) || 0
  const minority = Number(props.minorityInterest) || 0
  const equity = Number(props.equityValue) || (ev + cash - debt - minority)

  const categories = ['预测期FCF现值', '终值现值', '企业价值(EV)', '+现金', '-有息负债', '-少数股东权益', '股权价值(Equity)']

  // 真瀑布图：透明辅助柱 + 增量/减量可见柱
  const afterCash = ev + cash
  const afterDebt = afterCash - debt
  const afterMinority = afterDebt - minority

  const placeholders = [
    0,
    Math.max(0, pvUfcf),
    0,
    Math.max(0, ev),
    Math.max(0, afterDebt),
    Math.max(0, afterMinority),
    0,
  ]

  const bars = [
    { value: pvUfcf, raw: pvUfcf, itemStyle: { color: accentColor, borderRadius: [4, 4, 0, 0] } },
    { value: pvTerm, raw: pvTerm, itemStyle: { color: '#8b5cf6', borderRadius: [4, 4, 0, 0] } },
    { value: ev, raw: ev, itemStyle: { color: '#0ea5e9', borderRadius: [4, 4, 0, 0] } },
    { value: cash, raw: cash, itemStyle: { color: goodColor, borderRadius: [4, 4, 0, 0] } },
    { value: debt, raw: -debt, itemStyle: { color: dangerColor, borderRadius: [4, 4, 0, 0] } },
    { value: minority, raw: -minority, itemStyle: { color: warnColor, borderRadius: [4, 4, 0, 0] } },
    { value: equity, raw: equity, itemStyle: { color: '#eab308', borderRadius: [4, 4, 0, 0] } },
  ]

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const item = params.find(p => p.seriesName === '估值桥') || params[0]
        const raw = item?.data?.raw ?? item?.value ?? 0
        const sign = raw > 0 && item.name.startsWith('+') ? '+' : ''
        return `<b>${item.name}</b><br/>金额: <b>${sign}${sym}${Number(raw).toLocaleString()} M</b>`
      },
    },
    grid: { left: '3%', right: '4%', top: '15%', bottom: '12%', containLabel: true },
    xAxis: {
      type: 'category',
      data: categories,
      axisLabel: { color: textColor, fontSize: 11, interval: 0, rotate: 12 },
      axisLine: { lineStyle: { color: borderColor } },
    },
    yAxis: {
      type: 'value',
      name: `金额 (百万 ${sym})`,
      nameTextStyle: { color: textColorMuted, fontSize: 11 },
      axisLabel: { color: textColorMuted, fontSize: 11 },
      splitLine: { lineStyle: { color: borderColor, type: 'dashed' } },
    },
    series: [
      {
        name: '辅助基线',
        type: 'bar',
        stack: 'waterfall',
        silent: true,
        itemStyle: { borderColor: 'transparent', color: 'transparent' },
        emphasis: { itemStyle: { borderColor: 'transparent', color: 'transparent' } },
        data: placeholders,
      },
      {
        name: '估值桥',
        type: 'bar',
        stack: 'waterfall',
        barMaxWidth: 38,
        data: bars,
        label: {
          show: true,
          position: 'top',
          color: textColor,
          fontSize: 11,
          formatter: (p) => {
            const raw = p.data?.raw ?? p.value ?? 0
            return Math.round(raw).toLocaleString()
          },
        },
      },
    ],
  }, true)
}

function handleResize() { chart?.resize() }

onMounted(() => {
  chart = echarts.init(el.value)
  render()
  window.addEventListener('resize', handleResize)
})

watch(() => state.theme, () => {
  if (chart) {
    chart.dispose()
    chart = echarts.init(el.value)
    render()
  }
})
watch(() => state.accent, render)
watch(
  [() => props.pvUfcf, () => props.pvTerminal, () => props.cash, () => props.debt, () => props.minorityInterest, () => props.equityValue],
  render
)

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  chart?.dispose()
})
</script>
