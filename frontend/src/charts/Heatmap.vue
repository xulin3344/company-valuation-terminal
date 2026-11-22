<template>
  <div ref="el" style="width:100%;height:380px"></div>
</template>

<script setup>
import { ref, watch, onMounted, onUnmounted } from 'vue'
import echarts from '../utils/echarts.js'
import { state, activeCurrencySymbol } from '../store.js'

const props = defineProps({
  data: Object,
  xName: { type: String, default: '永续增长率 g' },
  yName: { type: String, default: '折现率 WACC' },
})
const el = ref(null)
let chart = null

function getThemeColor(varName, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(varName).trim() || fallback
}

function render() {
  if (!chart || !props.data || !props.data.matrix?.length) {
    chart?.clear()
    return
  }
  const { xLabels, yLabels, matrix } = props.data
  const sym = activeCurrencySymbol()
  const data = []
  let min = Infinity
  let max = -Infinity

  for (let i = 0; i < matrix.length; i++) {
    for (let j = 0; j < matrix[i].length; j++) {
      const val = matrix[i][j]
      if (val == null || !Number.isFinite(val)) {
        data.push([j, i, '-'])
      } else {
        data.push([j, i, val])
        if (val < min) min = val
        if (val > max) max = val
      }
    }
  }
  if (!Number.isFinite(min) || !Number.isFinite(max)) {
    min = 0
    max = 100
  }
  if (min === max) max = min + 1

  const textColor = getThemeColor('--text-1', '#cbd5e1')
  const textColorMuted = getThemeColor('--text-3', '#94a3b8')
  const borderColor = getThemeColor('--border', 'rgba(255,255,255,0.08)')
  const currentPrice = state.assumptions?.summary?.current_price ?? state.analyzeResult?.standard_financials?.price ?? 0

  chart.setOption({
    tooltip: {
      formatter: p => {
        const rawVal = p.value[2]
        if (rawVal === '-' || rawVal == null) {
          return `<div style="font-size:12px;padding:4px">
            <div>${props.xName}: <b>${xLabels[p.value[0]]}</b></div>
            <div>${props.yName}: <b>${yLabels[p.value[1]]}</b></div>
            <div style="color:var(--warn)">该组合发散 (g ≥ WACC)，无有效终值</div>
          </div>`
        }
        const priceVal = Number(rawVal)
        const diffPct = currentPrice > 0 ? (((priceVal - currentPrice) / currentPrice) * 100).toFixed(1) : null
        return `<div style="font-size:12px;padding:4px">
          <div>${props.xName}: <b>${xLabels[p.value[0]]}</b></div>
          <div>${props.yName}: <b>${yLabels[p.value[1]]}</b></div>
          <div style="margin-top:4px;font-size:14px;font-weight:bold;color:var(--accent)">推导每股: ${sym}${priceVal.toFixed(2)}</div>
          ${diffPct != null ? `<div style="color:${Number(diffPct) >= 0 ? 'var(--good)' : 'var(--danger)'}">较现价: ${Number(diffPct) >= 0 ? '+' : ''}${diffPct}%</div>` : ''}
        </div>`
      },
    },
    grid: { left: 82, right: 30, top: 32, bottom: 56 },
    xAxis: {
      type: 'category',
      name: props.xName,
      nameLocation: 'middle',
      nameGap: 28,
      nameTextStyle: { color: textColorMuted, fontSize: 11 },
      data: xLabels,
      axisLabel: { color: textColor, fontSize: 11 },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'category',
      name: props.yName,
      nameTextStyle: { color: textColorMuted, fontSize: 11 },
      data: yLabels,
      axisLabel: { color: textColor, fontSize: 11 },
      splitLine: { show: false },
    },
    visualMap: {
      min,
      max,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      textStyle: { color: textColorMuted, fontSize: 11 },
      inRange: { color: ['#ef4444', '#f59e0b', '#10b981', '#06b6d4'] },
    },
    series: [{
      type: 'heatmap',
      data,
      label: {
        show: true,
        formatter: p => (p.value[2] === '-' || p.value[2] == null ? 'N/A' : `${sym}${Number(p.value[2]).toFixed(1)}`),
        color: '#ffffff',
        fontSize: 11,
        fontWeight: 600,
        textShadowColor: 'rgba(0,0,0,0.5)',
        textShadowBlur: 2,
      },
      itemStyle: {
        borderColor: borderColor,
        borderWidth: 1,
      },
    }],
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
watch(() => props.data, render, { deep: true })

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  chart?.dispose()
})
</script>
