<template>
  <div ref="el" style="width:100%;height:380px"></div>
</template>

<script setup>
import { ref, watch, onMounted, onUnmounted } from 'vue'
import echarts from '../utils/echarts.js'
import { state, activeCurrencySymbol } from '../store.js'

const props = defineProps({ data: Object })
const el = ref(null)
let chart = null

function getThemeColor(varName, fallback = '#0d9488') {
  return getComputedStyle(document.documentElement).getPropertyValue(varName).trim() || fallback
}

function render() {
  if (!chart || !props.data || !props.data.models?.length) {
    chart?.clear()
    return
  }
  const { models, currentPrice, fairValue } = props.data
  const sym = activeCurrencySymbol()
  const cats = models.map(m => m.name)
  const ranges = models.map(m => [m.low, m.high])

  const allVals = [...ranges.flat(), currentPrice, fairValue].filter(v => v != null && Number.isFinite(v))
  if (!allVals.length) {
    chart.clear()
    return
  }
  const rawMin = Math.min(...allVals)
  const rawMax = Math.max(...allVals)
  const span = Math.max(1, rawMax - rawMin)
  const min = Math.max(0, rawMin - span * 0.12)
  const max = rawMax + span * 0.12

  const textColor = getThemeColor('--text-1', '#cbd5e1')
  const textColorDim = getThemeColor('--text-2', '#94a3b8')
  const splitColor = getThemeColor('--border', 'rgba(255,255,255,0.08)')
  const accentColor = getThemeColor('--accent', '#0d9488')
  const accentDimColor = getThemeColor('--accent-dim', 'rgba(13,148,136,0.18)')
  const dangerColor = getThemeColor('--danger', '#ef4444')

  // 关键修复：横轴 xAxis 是价格数值轴，参考虚线必须挂在 xAxis（而非类目轴 yAxis）
  const markLineData = []
  if (currentPrice && currentPrice > 0) {
    markLineData.push({
      xAxis: currentPrice,
      name: '现价',
      lineStyle: { color: dangerColor, type: 'dashed', width: 2 },
      label: { formatter: `现价 ${sym}${currentPrice.toFixed(2)}`, color: dangerColor, position: 'insideEndTop', fontSize: 11, fontWeight: 600 },
    })
  }
  if (fairValue && fairValue > 0) {
    markLineData.push({
      xAxis: fairValue,
      name: '中枢',
      lineStyle: { color: accentColor, type: 'dashed', width: 2 },
      label: { formatter: `中枢 ${sym}${fairValue.toFixed(2)}`, color: accentColor, position: 'insideStartTop', fontSize: 11, fontWeight: 600 },
    })
  }

  chart.setOption({
    tooltip: {
      trigger: 'item',
      formatter: p => {
        if (p.componentSubType === 'custom' && Array.isArray(p.value)) {
          return `<div style="font-size:12px">
            <b>${cats[p.value[0]]}</b><br/>
            估值区间: <b>${sym}${Number(p.value[1]).toFixed(2)} ~ ${sym}${Number(p.value[2]).toFixed(2)}</b><br/>
            中枢目标价: <b>${sym}${Number(p.value[3]).toFixed(2)}</b>
          </div>`
        }
        return `${p.name}: ${sym}${Number(p.value).toFixed(2)}`
      },
    },
    grid: { left: 160, right: 40, top: 36, bottom: 36 },
    xAxis: {
      type: 'value',
      min: Number(min.toFixed(2)),
      max: Number(max.toFixed(2)),
      axisLabel: { color: textColorDim, fontSize: 11, formatter: v => `${sym}${Number(v).toFixed(0)}` },
      splitLine: { lineStyle: { color: splitColor, type: 'dashed' } },
    },
    yAxis: {
      type: 'category',
      data: cats,
      axisLabel: { color: textColor, fontSize: 12, fontWeight: 500 },
      splitLine: { show: false },
    },
    series: [{
      type: 'custom',
      renderItem: (_params, api) => {
        const cat = api.value(0)
        const low = api.coord([api.value(1), cat])
        const high = api.coord([api.value(2), cat])
        const mid = api.coord([api.value(3), cat])
        const barWidth = Math.max(4, high[0] - low[0])
        return {
          type: 'group',
          children: [
            {
              type: 'rect',
              shape: { x: low[0], y: low[1] - 10, width: barWidth, height: 20, r: 4 },
              style: { fill: accentDimColor, stroke: accentColor, lineWidth: 1.5 },
            },
            {
              type: 'circle',
              shape: { cx: mid[0], cy: low[1], r: 5 },
              style: { fill: accentColor },
            },
          ],
        }
      },
      data: models.map((m, i) => [i, m.low, m.high, m.price]),
      markLine: {
        symbol: 'none',
        animation: false,
        data: markLineData,
      },
    }],
  }, true)
}

function handleResize() {
  chart?.resize()
}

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
