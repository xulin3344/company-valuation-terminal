<template>
  <div class="app-layout" @mousemove="onDrag" @mouseup="stopDrag" @mouseleave="stopDrag">
    <!-- 侧边栏 -->
    <aside class="sidebar" :style="{ width: sidebarWidth + 'px' }">
      <div class="sidebar-header" @click="tab = 'home'" title="返回首页">
        <div class="logo">V</div>
        <div class="header-info">
          <div class="logo-text">万能估值终端</div>
          <div class="logo-sub">Universal Valuation v0.5</div>
        </div>
      </div>

      <!-- 侧边栏快捷搜索 -->
      <div class="search-section" @click.stop>
        <div class="search-input-wrap">
          <div class="search-bar">
            <input
              v-model="tickerInput"
              class="field search-field"
              placeholder="代码/名称/简拼 (00700/AAPL)"
              @input="onSearchInput"
              @focus="onSearchFocus"
              @keyup.enter="handleEnterKey"
              @keydown.down.prevent="navigateResults(1)"
              @keydown.up.prevent="navigateResults(-1)"
              @keydown.esc="showSuggestions = false"
            />
            <select v-model="marketInput" class="field market-select">
              <option value="HK">HK</option>
              <option value="US">US</option>
              <option value="CN">CN</option>
            </select>
            <button class="btn btn-primary analyze-btn" @click="handleEnterKey" :disabled="state.loading">
              {{ state.loading ? '...' : '分析' }}
            </button>
          </div>
          <div class="search-dropdown" v-if="showSuggestions && suggestions.length > 0">
            <div
              v-for="(s, idx) in suggestions"
              :key="s.ticker + s.market"
              class="dropdown-item"
              :class="{ active: selectedIndex === idx }"
              @click="chooseSuggestion(s)"
            >
              <div class="item-main">
                <span class="item-name">{{ s.name }}</span>
                <span class="item-ticker mono">{{ s.ticker }}</span>
              </div>
              <span class="item-badge" :class="'market-' + s.market.toLowerCase()">{{ s.market }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 导航菜单 -->
      <nav class="nav">
        <button class="nav-item" :class="{ active: tab === 'profile' }" @click="tab = 'profile'">
          <span class="nav-num">01</span><span class="nav-icon">🏢</span><span class="nav-label">公司概况与核验</span>
        </button>
        <button class="nav-item" :class="{ active: tab === 'overview' }" @click="tab = 'overview'">
          <span class="nav-num">02</span><span class="nav-icon">📊</span><span class="nav-label">财务全景总览</span>
        </button>
        <button class="nav-item" :class="{ active: tab === 'assumptions' }" @click="tab = 'assumptions'">
          <span class="nav-num">03</span><span class="nav-icon">⚙️</span><span class="nav-label">模型假设参数</span>
        </button>

        <div class="nav-group" :class="{ 'group-active': isValuationTabActive }">
          <div class="nav-item nav-group-header" :class="{ active: isValuationTabActive }" @click="toggleModelsMenu">
            <span class="nav-num">04</span><span class="nav-icon">🏛️</span><span class="nav-label">核心估值模型</span>
            <span class="group-caret">{{ modelsMenuOpen ? '▼' : '▶' }}</span>
          </div>
          <div class="sub-nav" v-show="modelsMenuOpen">
            <button
              v-for="m in valuationSubModels"
              :key="m.id"
              class="sub-nav-item"
              :class="{ active: tab === m.id }"
              @click="tab = m.id"
            >
              <span class="sub-dot"></span>
              <span class="sub-label">{{ m.label }}</span>
            </button>
          </div>
        </div>

        <button class="nav-item" :class="{ active: tab === 'summary' }" @click="tab = 'summary'">
          <span class="nav-num">05</span><span class="nav-icon">🎯</span><span class="nav-label">综合决策看板</span>
        </button>
      </nav>

      <!-- 侧边栏底部：外观定制 + 数据源状态 + 项目库 -->
      <div class="sidebar-footer">
        <div class="personalization-panel" v-if="showSettings">
          <div class="theme-toggles">
            <button class="theme-btn" :class="{ active: state.theme === 'light' }" @click="state.theme = 'light'">🌞 亮色</button>
            <button class="theme-btn" :class="{ active: state.theme === 'dark' }" @click="state.theme = 'dark'">🌙 暗色</button>
          </div>
          <div class="accent-toggles">
            <span class="accent-label">强调色:</span>
            <div class="dots-wrap">
              <button
                v-for="color in ['teal', 'blue', 'purple', 'rose']"
                :key="color"
                class="color-dot"
                :class="{ active: state.accent === color }"
                :style="`--dot-color: var(--${color})`"
                @click="state.accent = color"
              ></button>
            </div>
          </div>
        </div>

        <div class="data-source-card" v-if="state.analyzeResult || state.ticker">
          <div class="ds-row">
            <span class="ds-key">标的 / 币种:</span>
            <span class="ds-val mono accent">{{ state.ticker }} · {{ currencyCode }}</span>
          </div>
          <div class="ds-row" v-if="state.analyzeResult">
            <span class="ds-key">数据源 / 耗时:</span>
            <span class="ds-val mono">{{ state.analyzeResult.source }} · {{ state.analyzeResult.elapsed_seconds }}s</span>
          </div>
          <div class="ds-row" v-if="state.recalcTime">
            <span class="ds-key">最近重算耗时:</span>
            <span class="ds-val mono good">{{ state.recalcTime.toFixed(0) }} ms</span>
          </div>
        </div>

        <div class="project-actions">
          <button class="btn btn-sm" @click="saveCurrent" :disabled="!state.assumptions">💾 保存</button>
          <button class="btn btn-sm" @click="openProjects">📂 项目库</button>
          <button class="btn btn-sm icon-btn" @click="showSettings = !showSettings" title="外观主题">⚙️</button>
        </div>
      </div>
    </aside>

    <div class="resizer" @mousedown.prevent="startDrag"></div>

    <!-- 主工作区 -->
    <main class="content">
      <!-- 顶部全局状态栏 + 全局三情境切换器 -->
      <div class="top-nav" v-if="state.ticker && state.result && tab !== 'home'">
        <div class="breadcrumbs">
          <span class="bc-home" @click="tab = 'home'">首页</span>
          <span class="bc-slash">/</span>
          <span>{{ state.market }}</span>
          <span class="bc-slash">/</span>
          <span class="bc-ticker accent">{{ state.companyName || state.ticker }} ({{ state.ticker }})</span>
          <span class="bc-price" v-if="displayPrice > 0">
            现价: <b>{{ sym }}{{ displayPrice.toFixed(2) }}</b>
          </span>
        </div>

        <div class="top-actions">
          <div class="global-scenario-group">
            <span class="gs-label">情境:</span>
            <button class="btn btn-xs" :class="{ 'btn-primary': state.scenario === 'bear' }" @click="applyGlobalScenario('bear')">Bear</button>
            <button class="btn btn-xs" :class="{ 'btn-primary': state.scenario === 'base' }" @click="applyGlobalScenario('base')">Base</button>
            <button class="btn btn-xs" :class="{ 'btn-primary': state.scenario === 'bull' }" @click="applyGlobalScenario('bull')">Bull</button>
          </div>
          <button class="btn btn-sm" @click="exportCurrentPDF">📄 导出 PDF</button>
        </div>
      </div>

      <div v-if="state.error" class="error-banner">
        <div class="error-title">数据加载或估值计算异常</div>
        <div class="error-desc">{{ state.error }}</div>
      </div>

      <div v-if="state.loading" class="loading-state">
        <div class="spinner"></div>
        <div class="loading-title">正在并发抓取财报与市场数据...</div>
        <div class="loading-desc">策略化科目清洗 · 汇率统一 · 五维财务勾稽核验 · 五模型联动计算</div>
      </div>

      <template v-else-if="state.result && tab !== 'home'">
        <div class="view-transition">
          <CompanyProfileView v-if="tab === 'profile'" @navigate="handleModelNavigation" />
          <Overview v-else-if="tab === 'overview'" />
          <Assumptions v-else-if="tab === 'assumptions'" @navigate="handleModelNavigation" />
          <DCFView v-else-if="tab === 'dcf_gordon' || tab === 'dcf_exit' || tab === 'dcf'" :focusMethod="tab" />
          <CompsView v-else-if="tab === 'comps_pe' || tab === 'comps_ev_ebitda' || tab === 'comps'" :focusMultiple="tab" />
          <SOTPView v-else-if="tab === 'sotp'" />
          <SummaryView v-else-if="tab === 'summary'" />
        </div>
      </template>

      <HeroSearchHub
        v-else
        :loading="state.loading"
        :hasExistingResult="!!state.result"
        :currentTicker="state.ticker"
        @select="selectQuick"
        @resume="tab = 'profile'"
      />

      <!-- PRD §5 固定可见免责声明栏 -->
      <footer class="fixed-disclaimer-bar" @click="showDisclaimer = true">
        ⚠ 免责声明：本终端全部估值输出为模型推演，非投资建议（点击查看完整条款与数据说明）
      </footer>
    </main>

    <ProjectModal
      :visible="showProjects"
      :projects="projects"
      @close="showProjects = false"
      @load="loadProj"
      @delete="delProj"
      @export-json="exportProj"
      @export-pdf="exportPDF"
      @export-all-json="exportAll"
      @export-all-pdf="exportAllPDF"
      @export-selected="exportSelected"
    />

    <DisclaimerModal :visible="showDisclaimer" @close="showDisclaimer = false" />
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, computed, defineAsyncComponent } from 'vue'
import {
  state,
  runAnalyze,
  recalculateNow,
  applyGlobalScenario,
  activeCurrency,
  activeCurrencySymbol,
} from './store.js'
import {
  saveProject, listProjects, loadProject, deleteProject,
  exportProject, exportProjectPDF, exportAllProjects, exportAllProjectsPDF, exportSelectedProjects,
  exportDirectPDF, searchStocks,
} from './api.js'
import HeroSearchHub from './components/HeroSearchHub.vue'
import ProjectModal from './components/ProjectModal.vue'
import DisclaimerModal from './components/DisclaimerModal.vue'
import { fuzzySearchStocks } from './utils/stockDictionary.js'

const CompanyProfileView = defineAsyncComponent(() => import('./components/CompanyProfileView.vue'))
const Overview = defineAsyncComponent(() => import('./components/Overview.vue'))
const Assumptions = defineAsyncComponent(() => import('./components/Assumptions.vue'))
const DCFView = defineAsyncComponent(() => import('./components/DCFView.vue'))
const CompsView = defineAsyncComponent(() => import('./components/CompsView.vue'))
const SOTPView = defineAsyncComponent(() => import('./components/SOTPView.vue'))
const SummaryView = defineAsyncComponent(() => import('./components/SummaryView.vue'))

const tickerInput = ref('09992')
const marketInput = ref('HK')
const tab = ref('home')
const showDisclaimer = ref(false)
const showProjects = ref(false)
const showSettings = ref(false)
const projects = ref([])

const currencyCode = computed(() => activeCurrency())
const sym = computed(() => activeCurrencySymbol())
const displayPrice = computed(() => state.assumptions?.summary?.current_price ?? state.analyzeResult?.standard_financials?.price ?? 0)

// 侧边栏搜索联想
const showSuggestions = ref(false)
const suggestions = ref([])
const selectedIndex = ref(-1)
let searchTimer = null

function onSearchInput() {
  selectedIndex.value = -1
  const raw = (tickerInput.value || '').trim()
  if (!raw) {
    suggestions.value = []
    showSuggestions.value = false
    return
  }
  if (/^HK\d+/i.test(raw) || /\.HK$/i.test(raw) || /^\d{5}$/.test(raw)) marketInput.value = 'HK'
  else if (/^(SH|SZ|BJ)\d+/i.test(raw) || /\.(SS|SZ|BJ)$/i.test(raw) || /^\d{6}$/.test(raw)) marketInput.value = 'CN'

  suggestions.value = fuzzySearchStocks(raw, marketInput.value)
  showSuggestions.value = suggestions.value.length > 0

  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(async () => {
    try {
      const remote = await searchStocks(raw, marketInput.value)
      if (remote?.length) {
        const map = new Map()
        suggestions.value.forEach(item => map.set(`${item.market}:${item.ticker}`, item))
        remote.forEach(item => {
          const k = `${item.market}:${item.ticker}`
          if (!map.has(k)) map.set(k, item)
        })
        suggestions.value = Array.from(map.values()).slice(0, 10)
        showSuggestions.value = suggestions.value.length > 0
      }
    } catch (e) {}
  }, 220)
}

function onSearchFocus() {
  const raw = (tickerInput.value || '').trim()
  if (raw) {
    suggestions.value = fuzzySearchStocks(raw, marketInput.value)
    showSuggestions.value = suggestions.value.length > 0
  }
}

function chooseSuggestion(s) {
  tickerInput.value = s.ticker
  marketInput.value = s.market
  showSuggestions.value = false
  doAnalyze()
}

function navigateResults(dir) {
  if (!showSuggestions.value || !suggestions.value.length) return
  selectedIndex.value = (selectedIndex.value + dir + suggestions.value.length) % suggestions.value.length
}

function handleEnterKey() {
  if (showSuggestions.value && selectedIndex.value >= 0 && suggestions.value[selectedIndex.value]) {
    chooseSuggestion(suggestions.value[selectedIndex.value])
    return
  }
  showSuggestions.value = false
  doAnalyze()
}

// 侧边栏调宽
const sidebarWidth = ref(260)
const isDragging = ref(false)
function startDrag() { isDragging.value = true; document.body.style.cursor = 'col-resize' }
function onDrag(e) { if (isDragging.value) sidebarWidth.value = Math.min(480, Math.max(210, e.clientX)) }
function stopDrag() {
  if (isDragging.value) {
    isDragging.value = false
    document.body.style.cursor = ''
    window.dispatchEvent(new Event('resize'))
  }
}

const valuationSubModels = [
  { id: 'dcf_gordon', label: '3.1 DCF 永续增长法' },
  { id: 'dcf_exit', label: '3.2 DCF 退出乘数法' },
  { id: 'comps_pe', label: '3.3 可比 P/E 市盈率法' },
  { id: 'comps_ev_ebitda', label: '3.4 可比 EV/EBITDA' },
  { id: 'sotp', label: '3.5 SOTP 分部加总' },
]
const modelsMenuOpen = ref(true)
const isValuationTabActive = computed(() => ['dcf_gordon', 'dcf_exit', 'dcf', 'comps_pe', 'comps_ev_ebitda', 'comps', 'sotp'].includes(tab.value))
function toggleModelsMenu() { modelsMenuOpen.value = !modelsMenuOpen.value }
function handleModelNavigation(methodKey) { tab.value = methodKey; modelsMenuOpen.value = true }

async function doAnalyze() {
  if (!tickerInput.value) return
  await runAnalyze(tickerInput.value.trim(), marketInput.value)
  if (state.ticker) tickerInput.value = state.ticker
  if (state.market) marketInput.value = state.market
  if (state.result) tab.value = 'profile'
}

function selectQuick(q) {
  tickerInput.value = q.ticker
  marketInput.value = q.market
  doAnalyze()
}

async function saveCurrent() {
  if (!state.assumptions) return
  const name = `${state.companyName || state.ticker} (${state.ticker}.${state.market}) ${new Date().toLocaleDateString('zh-CN')}`
  const snapshot = state.analyzeResult
    ? {
        company_name: state.companyName,
        currency: state.analyzeResult.currency,
        source: state.analyzeResult.source,
        health: state.analyzeResult.health,
        quality: state.analyzeResult.quality,
        standard_financials: state.analyzeResult.standard_financials,
        data_verification: state.dataVerification,
        elapsed_seconds: state.analyzeResult.elapsed_seconds,
      }
    : null
  await saveProject(name, state.ticker, state.market, state.assumptions, null, snapshot)
  projects.value = (await listProjects()).projects
  showProjects.value = true
}

async function openProjects() {
  try { projects.value = (await listProjects()).projects } catch (e) {}
  showProjects.value = true
}

// 关键修复：载入项目后恢复数据快照并立即触发 recalculateNow() 刷新全站视图
async function loadProj(id) {
  const p = await loadProject(id)
  state.ticker = p.ticker
  state.market = p.market
  state.companyName = p.snapshot?.company_name || p.name || p.ticker
  state.assumptions = p.payload
  state.baseAssumptionsSnapshot = JSON.parse(JSON.stringify(p.payload))
  state.scenario = 'base'
  state.analyzeResult = p.snapshot
    ? { ticker: p.ticker, market: p.market, ...p.snapshot }
    : { ticker: p.ticker, market: p.market, currency: p.payload?.currency || '', standard_financials: { price: p.payload?.summary?.current_price } }
  state.dataVerification = p.snapshot?.data_verification || null
  state.updateTime = Date.now()
  showProjects.value = false
  await recalculateNow()
  tab.value = 'summary'
}

async function delProj(id) {
  await deleteProject(id)
  projects.value = (await listProjects()).projects
}

function triggerDownload(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

async function exportProj(id) {
  const data = await exportProject(id)
  triggerDownload(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }), `${data.project.ticker}_估值结果.json`)
}
async function exportPDF(id) { triggerDownload(await exportProjectPDF(id), `估值报告_${id.slice(0, 8)}.pdf`) }
async function exportCurrentPDF() {
  if (!state.assumptions) return
  try {
    const blob = await exportDirectPDF({
      name: state.companyName || state.ticker,
      ticker: state.ticker,
      market: state.market,
      currency: activeCurrency(),
      assumptions: state.assumptions,
      result: state.result,
      data_verification: state.dataVerification,
    })
    triggerDownload(blob, `${state.ticker}_估值研报_${new Date().toISOString().slice(0, 10)}.pdf`)
  } catch (e) {
    state.error = '导出 PDF 研报失败: ' + (e?.response?.data?.detail || e?.message || e)
  }
}
async function exportAll() {
  const data = await exportAllProjects()
  triggerDownload(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }), `全部项目_${new Date().toISOString().slice(0, 10)}.json`)
}
async function exportAllPDF() { triggerDownload(await exportAllProjectsPDF(), `全部估值报告_${new Date().toISOString().slice(0, 10)}.zip`) }
async function exportSelected(ids) {
  if (!ids.length) return
  triggerDownload(await exportSelectedProjects(ids), `选中估值报告_${new Date().toISOString().slice(0, 10)}.zip`)
}

function closeDropdown() { showSuggestions.value = false }
onMounted(async () => {
  try { projects.value = (await listProjects()).projects } catch (e) {}
  window.addEventListener('click', closeDropdown)
})
onUnmounted(() => { window.removeEventListener('click', closeDropdown) })
</script>

<style scoped>
.app-layout { display: flex; height: 100%; overflow: hidden; }
.sidebar { background: var(--bg-1); border-right: 1px solid var(--border); display: flex; flex-direction: column; flex-shrink: 0; overflow: hidden; }
.sidebar-header { display: flex; align-items: center; gap: 10px; padding: 16px; border-bottom: 1px solid var(--border); cursor: pointer; }
.logo { width: 34px; height: 34px; background: var(--accent-dim); border: 1px solid var(--accent); border-radius: 8px; display: flex; align-items: center; justify-content: center; color: var(--accent); font-weight: 800; font-size: 16px; }
.logo-text { font-size: 14px; font-weight: 700; color: var(--text-0); }
.logo-sub { font-size: 10px; color: var(--text-3); }

.search-section { padding: 12px 14px; border-bottom: 1px solid var(--border); }
.search-input-wrap { position: relative; }
.search-bar { display: flex; gap: 5px; }
.search-field { flex: 1; min-width: 0; }
.market-select { width: 58px !important; font-size: 11px; padding: 4px !important; }
.analyze-btn { flex-shrink: 0; padding: 6px 10px !important; }
.search-dropdown { position: absolute; top: calc(100% + 4px); left: 0; right: 0; background: var(--bg-1); border: 1px solid var(--border-strong); border-radius: 8px; box-shadow: var(--shadow-md); z-index: 80; max-height: 260px; overflow-y: auto; }
.dropdown-item { display: flex; justify-content: space-between; align-items: center; padding: 8px 10px; border-bottom: 1px solid var(--border); cursor: pointer; }
.dropdown-item:hover, .dropdown-item.active { background: var(--accent-dim); }
.item-main { display: flex; flex-direction: column; }
.item-name { font-size: 12px; font-weight: 600; color: var(--text-0); }
.item-ticker { font-size: 11px; color: var(--accent); }
.item-badge { font-size: 10px; padding: 1px 5px; border-radius: 4px; font-family: var(--font-mono); font-weight: 700; background: var(--bg-2); color: var(--text-2); }

.nav { flex: 1; padding: 10px; display: flex; flex-direction: column; gap: 4px; overflow-y: auto; }
.nav-item { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 10px; background: transparent; border: none; border-radius: 7px; color: var(--text-2); cursor: pointer; font-size: 13px; text-align: left; }
.nav-item:hover { background: var(--bg-2); color: var(--text-0); }
.nav-item.active { background: var(--accent-dim); color: var(--accent); font-weight: 600; }
.nav-num { font-family: var(--font-mono); font-size: 10px; color: var(--text-3); }
.nav-group-header .nav-label { flex: 1; }
.group-caret { font-size: 9px; color: var(--text-3); }
.sub-nav { display: flex; flex-direction: column; gap: 2px; padding-left: 14px; margin: 2px 0 4px 12px; border-left: 1px dashed var(--border-strong); }
.sub-nav-item { display: flex; align-items: center; gap: 6px; padding: 6px 8px; background: transparent; border: none; border-radius: 6px; color: var(--text-2); cursor: pointer; font-size: 12px; text-align: left; }
.sub-nav-item:hover { background: var(--bg-2); color: var(--text-0); }
.sub-nav-item.active { background: var(--accent-dim); color: var(--accent); font-weight: 600; }
.sub-dot { width: 4px; height: 4px; border-radius: 50%; background: var(--border-strong); }
.sub-nav-item.active .sub-dot { background: var(--accent); }

.sidebar-footer { border-top: 1px solid var(--border); padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; }
.personalization-panel { padding: 10px; background: var(--bg-2); border-radius: 8px; border: 1px solid var(--border); display: flex; flex-direction: column; gap: 8px; }
.theme-toggles { display: flex; gap: 6px; }
.theme-btn { flex: 1; padding: 4px; border-radius: 4px; border: 1px solid var(--border); background: var(--bg-1); color: var(--text-1); font-size: 11px; cursor: pointer; }
.theme-btn.active { border-color: var(--accent); color: var(--accent); background: var(--accent-dim); }
.accent-toggles { display: flex; justify-content: space-between; align-items: center; }
.accent-label { font-size: 11px; color: var(--text-3); }
.dots-wrap { display: flex; gap: 8px; }
.color-dot { width: 16px; height: 16px; border-radius: 50%; border: 2px solid transparent; background: var(--dot-color); cursor: pointer; }
.color-dot.active { border-color: var(--text-0); }

.data-source-card { background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; display: flex; flex-direction: column; gap: 3px; }
.ds-row { display: flex; justify-content: space-between; font-size: 10px; }
.ds-key { color: var(--text-3); }
.ds-val { color: var(--text-1); }
.ds-val.accent { color: var(--accent); font-weight: 600; }
.ds-val.good { color: var(--good); }
.project-actions { display: flex; gap: 6px; }
.project-actions .btn { flex: 1; }
.icon-btn { flex: 0 0 auto !important; padding: 6px 8px !important; }

.resizer { width: 4px; background: transparent; cursor: col-resize; flex-shrink: 0; }
.resizer:hover { background: var(--accent); }

.content { flex: 1; overflow-y: auto; display: flex; flex-direction: column; background: var(--bg-0); }
.top-nav { padding: 10px 24px; border-bottom: 1px solid var(--border); background: var(--bg-1); display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
.breadcrumbs { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--text-2); }
.bc-home { cursor: pointer; font-weight: 600; }
.bc-home:hover { color: var(--accent); }
.bc-ticker { font-weight: 700; }
.bc-price { margin-left: 8px; font-family: var(--font-mono); font-size: 12px; color: var(--text-0); background: var(--bg-2); padding: 2px 8px; border-radius: 4px; }
.top-actions { display: flex; align-items: center; gap: 10px; }
.global-scenario-group { display: flex; align-items: center; gap: 4px; background: var(--bg-2); padding: 3px 6px; border-radius: 6px; border: 1px solid var(--border); }
.gs-label { font-size: 11px; color: var(--text-3); margin-right: 2px; }
.btn-xs { padding: 3px 8px; font-size: 11px; }
.btn-sm { padding: 5px 10px; font-size: 12px; }

.view-transition { padding: 22px 26px; flex: 1; }
.error-banner { background: rgba(239, 68, 68, 0.1); border-left: 4px solid var(--danger); padding: 10px 14px; margin: 16px 26px 0; border-radius: 4px; }
.error-title { font-size: 12px; font-weight: 700; color: var(--danger); }
.error-desc { font-size: 12px; color: var(--text-1); }

.loading-state { display: flex; flex-direction: column; align-items: center; justify-content: center; flex: 1; gap: 12px; padding: 40px; }
.spinner { width: 40px; height: 40px; border: 3px solid var(--border-strong); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.loading-title { font-size: 15px; font-weight: 600; color: var(--text-0); }
.loading-desc { font-size: 12px; color: var(--text-3); }

.fixed-disclaimer-bar {
  margin-top: auto;
  padding: 7px 20px;
  border-top: 1px solid var(--border);
  background: var(--bg-1);
  color: var(--text-3);
  font-size: 11px;
  text-align: center;
  cursor: pointer;
}
.fixed-disclaimer-bar:hover { color: var(--warn); }
.accent { color: var(--accent); }
</style>
