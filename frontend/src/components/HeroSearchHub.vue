<template>
  <div class="welcome-hub">
    <div class="welcome-header">
      <div class="welcome-icon">📈</div>
      <h1 class="welcome-title">专业级上市公司智能估值终端</h1>
      <p class="welcome-sub">
        融合内生价值（DCF 现金流折现）、相对估值（可比公司行业倍数）、分部加总（SOTP）与真实五维财报核验
      </p>
      <div v-if="hasExistingResult" style="margin-top:14px">
        <button class="btn btn-primary" @click="$emit('resume')">
          ➔ 继续查看当前标的 ({{ currentTicker }})
        </button>
      </div>
    </div>

    <div class="hero-search-container">
      <div class="hero-market-tabs">
        <button v-for="m in marketTabs" :key="m.id" class="hero-tab-btn" :class="{ active: heroMarket === m.id }" @click="setHeroMarket(m.id)">
          {{ m.label }}
        </button>
      </div>

      <div class="hero-search-bar-wrap">
        <span class="hero-search-icon">🔍</span>
        <input
          v-model="heroSearchInput"
          class="hero-search-input"
          type="text"
          placeholder="输入代码、公司名或简拼 (如 00700 / 腾讯 / 泡泡玛特 / AAPL / NVDA / 601138)"
          @input="onHeroSearchInput"
          @focus="onHeroSearchFocus"
          @keyup.enter="handleHeroEnterKey"
          @keydown.down.prevent="navigateHeroResults(1)"
          @keydown.up.prevent="navigateHeroResults(-1)"
          @keydown.esc="showHeroSuggestions = false"
        />
        <button v-if="heroSearchInput" class="hero-clear-btn" @click="clearHeroInput">✕</button>
        <button class="hero-submit-btn" @click="handleHeroEnterKey" :disabled="loading">
          {{ loading ? '估值分析中...' : '⚡ 开始深度估值' }}
        </button>

        <div class="hero-search-dropdown" v-if="showHeroSuggestions && heroSuggestions.length > 0">
          <div class="hero-dropdown-header">
            <span>智能联想上市公司 ({{ heroSuggestions.length }})</span>
            <span class="hero-dropdown-tip">↑↓ 选择 · 回车直达</span>
          </div>
          <div
            v-for="(s, index) in heroSuggestions"
            :key="s.ticker + s.market"
            class="hero-dropdown-item"
            :class="{ active: heroSelectedIndex === index }"
            @click="chooseHeroSuggestion(s)"
          >
            <div class="hero-item-main">
              <span class="hero-item-name">{{ s.name }}</span>
              <span class="hero-item-ticker mono">{{ s.ticker }}</span>
            </div>
            <div class="hero-item-meta">
              <span class="hero-item-sector">{{ s.sector }}</span>
              <span class="hero-item-badge" :class="'market-' + s.market.toLowerCase()">{{ s.market }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="hero-hot-tags">
        <span class="hero-hot-label">🔥 热门标的:</span>
        <button v-for="h in hotStocks" :key="h.ticker + h.market" class="hero-hot-tag" @click="$emit('select', h)">
          <span :class="'hot-badge-' + h.market.toLowerCase()">{{ h.market }}</span> {{ h.ticker }} {{ h.name }}
        </button>
      </div>
    </div>

    <div class="welcome-cards">
      <div class="welcome-card" @click="$emit('select', { name: '泡泡玛特', ticker: '09992', market: 'HK' })">
        <div class="wc-badge">港股基准范例</div>
        <div class="wc-name">泡泡玛特 (09992.HK)</div>
        <div class="wc-desc">投行级五模型对标基准，体验 DCF、可比与 SOTP 全链路</div>
        <div class="wc-action">一键分析 ➔</div>
      </div>
      <div class="welcome-card" @click="$emit('select', { name: '腾讯控股', ticker: '00700', market: 'HK' })">
        <div class="wc-badge">港股互联网巨头</div>
        <div class="wc-name">腾讯控股 (00700.HK)</div>
        <div class="wc-desc">成熟多元业务生态，体验 SOTP 分部拆分与同市场同行对标</div>
        <div class="wc-action">一键分析 ➔</div>
      </div>
      <div class="welcome-card" @click="$emit('select', { name: '苹果公司', ticker: 'AAPL', market: 'US' })">
        <div class="wc-badge">美股硬科技龙头</div>
        <div class="wc-name">苹果公司 (AAPL.US)</div>
        <div class="wc-desc">US GAAP 防重精准映射，体验动态 WACC 与自由现金流折现</div>
        <div class="wc-action">一键分析 ➔</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { searchStocks } from '../api.js'
import { fuzzySearchStocks } from '../utils/stockDictionary.js'

defineProps({
  loading: Boolean,
  hasExistingResult: Boolean,
  currentTicker: String,
})
const emit = defineEmits(['select', 'resume'])

const marketTabs = [
  { id: 'ALL', label: '🌐 全市场' },
  { id: 'HK', label: '🇭🇰 港股' },
  { id: 'US', label: '🇺🇸 美股' },
  { id: 'CN', label: '🇨🇳 A股' },
]

const hotStocks = [
  { name: '腾讯控股', ticker: '00700', market: 'HK' },
  { name: '泡泡玛特', ticker: '09992', market: 'HK' },
  { name: '小米集团', ticker: '01810', market: 'HK' },
  { name: '苹果', ticker: 'AAPL', market: 'US' },
  { name: '英伟达', ticker: 'NVDA', market: 'US' },
  { name: '工业富联', ticker: '601138', market: 'CN' },
  { name: '贵州茅台', ticker: '600519', market: 'CN' },
]

const heroSearchInput = ref('')
const heroMarket = ref('ALL')
const heroSuggestions = ref([])
const showHeroSuggestions = ref(false)
const heroSelectedIndex = ref(-1)
let heroSearchTimer = null

function setHeroMarket(m) {
  heroMarket.value = m
  if (heroSearchInput.value.trim()) onHeroSearchInput()
}

function clearHeroInput() {
  heroSearchInput.value = ''
  heroSuggestions.value = []
  showHeroSuggestions.value = false
  heroSelectedIndex.value = -1
}

function onHeroSearchInput() {
  heroSelectedIndex.value = -1
  const raw = (heroSearchInput.value || '').trim()
  if (!raw) {
    heroSuggestions.value = []
    showHeroSuggestions.value = false
    return
  }
  if (/^HK\d+/i.test(raw) || /\.HK$/i.test(raw) || /^\d{5}$/.test(raw)) heroMarket.value = 'HK'
  else if (/^(SH|SZ|BJ)\d+/i.test(raw) || /\.(SS|SZ|BJ)$/i.test(raw) || /^\d{6}$/.test(raw)) heroMarket.value = 'CN'

  const queryMarket = heroMarket.value === 'ALL' ? undefined : heroMarket.value
  const local = fuzzySearchStocks(raw, queryMarket)
  heroSuggestions.value = local
  showHeroSuggestions.value = local.length > 0

  if (heroSearchTimer) clearTimeout(heroSearchTimer)
  heroSearchTimer = setTimeout(async () => {
    try {
      const remote = await searchStocks(raw, queryMarket)
      if (remote?.length) {
        const map = new Map()
        heroSuggestions.value.forEach(item => map.set(`${item.market}:${item.ticker}`, item))
        remote.forEach(item => {
          const k = `${item.market}:${item.ticker}`
          if (!map.has(k)) map.set(k, item)
        })
        heroSuggestions.value = Array.from(map.values()).slice(0, 10)
        showHeroSuggestions.value = heroSuggestions.value.length > 0
      }
    } catch (e) {}
  }, 220)
}

function onHeroSearchFocus() {
  const raw = (heroSearchInput.value || '').trim()
  if (raw) {
    const queryMarket = heroMarket.value === 'ALL' ? undefined : heroMarket.value
    heroSuggestions.value = fuzzySearchStocks(raw, queryMarket)
    showHeroSuggestions.value = heroSuggestions.value.length > 0
  }
}

function chooseHeroSuggestion(s) {
  heroSearchInput.value = `${s.ticker} ${s.name}`
  showHeroSuggestions.value = false
  emit('select', s)
}

function navigateHeroResults(direction) {
  if (!showHeroSuggestions.value || !heroSuggestions.value.length) return
  heroSelectedIndex.value = (heroSelectedIndex.value + direction + heroSuggestions.value.length) % heroSuggestions.value.length
}

function handleHeroEnterKey() {
  const raw = (heroSearchInput.value || '').trim()
  if (!raw) return
  if (showHeroSuggestions.value && heroSelectedIndex.value >= 0 && heroSuggestions.value[heroSelectedIndex.value]) {
    chooseHeroSuggestion(heroSuggestions.value[heroSelectedIndex.value])
    return
  }
  showHeroSuggestions.value = false
  let targetMarket = heroMarket.value === 'ALL' ? 'HK' : heroMarket.value
  if (/^HK\d+/i.test(raw) || /\.HK$/i.test(raw) || /^\d{5}$/.test(raw)) targetMarket = 'HK'
  else if (/^(SH|SZ|BJ)\d+/i.test(raw) || /\.(SS|SZ|BJ)$/i.test(raw) || /^\d{6}$/.test(raw)) targetMarket = 'CN'
  else if (/^[A-Z]{1,5}$/i.test(raw)) targetMarket = 'US'
  emit('select', { ticker: raw, market: targetMarket, name: raw })
}
</script>

<style scoped>
.welcome-hub { display: flex; flex-direction: column; align-items: center; justify-content: center; flex: 1; padding: 36px 24px; text-align: center; }
.welcome-header { max-width: 640px; margin-bottom: 28px; }
.welcome-icon { font-size: 46px; margin-bottom: 10px; }
.welcome-title { font-size: 26px; font-weight: 800; color: var(--text-0); margin-bottom: 8px; }
.welcome-sub { font-size: 14px; color: var(--text-2); line-height: 1.6; }

.hero-search-container { max-width: 820px; width: 100%; margin: 0 auto 30px; display: flex; flex-direction: column; align-items: center; gap: 14px; }
.hero-market-tabs { display: flex; background: var(--bg-1); padding: 4px; border-radius: 24px; border: 1px solid var(--border); gap: 4px; }
.hero-tab-btn { background: transparent; border: none; color: var(--text-2); padding: 6px 14px; border-radius: 20px; font-size: 13px; cursor: pointer; }
.hero-tab-btn.active { background: var(--accent); color: #fff; font-weight: 600; }

.hero-search-bar-wrap { position: relative; width: 100%; display: flex; align-items: center; background: var(--bg-1); border: 2px solid var(--border-strong); border-radius: 32px; padding: 6px 8px 6px 20px; box-shadow: var(--shadow-md); }
.hero-search-bar-wrap:focus-within { border-color: var(--accent); }
.hero-search-icon { font-size: 18px; margin-right: 10px; }
.hero-search-input { flex: 1; background: transparent; border: none; outline: none; font-size: 14px; color: var(--text-0); }
.hero-clear-btn { background: transparent; border: none; color: var(--text-3); cursor: pointer; padding: 6px 10px; }
.hero-submit-btn { background: var(--accent); color: #fff; border: none; border-radius: 24px; padding: 10px 20px; font-size: 13px; font-weight: 600; cursor: pointer; white-space: nowrap; }

.hero-search-dropdown { position: absolute; top: calc(100% + 8px); left: 0; right: 0; background: var(--bg-1); border: 1px solid var(--border-strong); border-radius: 12px; box-shadow: var(--shadow-md); max-height: 340px; overflow-y: auto; z-index: 50; text-align: left; }
.hero-dropdown-header { display: flex; justify-content: space-between; padding: 8px 14px; background: var(--bg-2); border-bottom: 1px solid var(--border); font-size: 11px; color: var(--text-2); }
.hero-dropdown-item { display: flex; justify-content: space-between; align-items: center; padding: 9px 14px; border-bottom: 1px solid var(--border); cursor: pointer; }
.hero-dropdown-item:hover, .hero-dropdown-item.active { background: var(--accent-dim); }
.hero-item-main { display: flex; gap: 8px; align-items: center; }
.hero-item-name { font-weight: 600; color: var(--text-0); }
.hero-item-ticker { font-size: 12px; color: var(--accent); }
.hero-item-meta { display: flex; gap: 8px; align-items: center; }
.hero-item-sector { font-size: 11px; color: var(--text-3); }
.hero-item-badge { font-size: 10px; padding: 1px 6px; border-radius: 4px; font-family: var(--font-mono); font-weight: 600; background: var(--bg-2); color: var(--text-1); }

.hero-hot-tags { display: flex; flex-wrap: wrap; justify-content: center; align-items: center; gap: 8px; }
.hero-hot-label { font-size: 12px; color: var(--text-3); }
.hero-hot-tag { background: var(--bg-1); border: 1px solid var(--border); border-radius: 16px; padding: 4px 10px; font-size: 12px; color: var(--text-1); cursor: pointer; display: inline-flex; align-items: center; gap: 5px; }
.hero-hot-tag:hover { border-color: var(--accent); color: var(--accent); }
.hot-badge-hk { color: #3b82f6; font-weight: 700; font-size: 10px; }
.hot-badge-us { color: #10b981; font-weight: 700; font-size: 10px; }
.hot-badge-cn { color: #f59e0b; font-weight: 700; font-size: 10px; }

.welcome-cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; max-width: 860px; width: 100%; }
.welcome-card { background: var(--bg-1); border: 1px solid var(--border); border-radius: 12px; padding: 18px; text-align: left; cursor: pointer; display: flex; flex-direction: column; gap: 6px; transition: all 0.2s; }
.welcome-card:hover { border-color: var(--accent); transform: translateY(-2px); box-shadow: var(--shadow-md); }
.wc-badge { font-size: 10px; color: var(--accent); font-weight: 700; }
.wc-name { font-size: 15px; font-weight: 700; color: var(--text-0); }
.wc-desc { font-size: 12px; color: var(--text-2); line-height: 1.5; flex: 1; }
.wc-action { font-size: 12px; color: var(--accent); font-weight: 600; margin-top: 6px; }

@media (max-width: 800px) { .welcome-cards { grid-template-columns: 1fr; } }
</style>
