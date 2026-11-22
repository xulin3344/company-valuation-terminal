<template>
  <div class="page">
    <div class="page-header">
      <div class="title-wrap">
        <h2 class="page-title">可比公司相对估值 (Comps)</h2>
        <div class="page-sub">同币种校准同行乘数分布（已剔除非正值与异常离群值），支持实时增删/编辑同行并重算</div>
      </div>
      <div class="header-badges">
        <span class="badge badge-consensus" v-if="comps">综合目标价: {{ sym }}{{ fmt(comps.consensus_price) }}</span>
        <span class="badge">同行样本数: {{ peersList.length }} 家</span>
        <span class="badge">口径: {{ peersSourceLabel }}</span>
      </div>
    </div>

    <!-- 四路相对估值结果矩阵 + 箱线图 -->
    <div class="grid-2" v-if="comps">
      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">四路倍数推导每股估值（已扣除少数股东权益）</div>
          <span class="card-hint">单位: {{ currencyCode }}</span>
        </div>
        <table class="data-table" v-if="comps?.methods">
          <thead>
            <tr>
              <th>估值方法</th>
              <th>有效样本</th>
              <th>中位倍数</th>
              <th>推导 EV</th>
              <th>每股价值</th>
              <th>25th~75th 区间</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(m, k) in comps.methods"
              :key="k"
              class="method-row"
              :class="{ 'row-focused': isMethodFocused(k) }"
            >
              <td class="font-semibold">
                {{ methodLabel[k] }}
                <span v-if="isMethodFocused(k)" class="focus-pill">● 当前选中</span>
              </td>
              <td class="mono">{{ m.valid_peer_count ?? '—' }} 家</td>
              <td class="mono">{{ m.multiple_used ? fmt(m.multiple_used, 2) + 'x' : '—' }}</td>
              <td class="mono">{{ m.implied_ev ? sym + fmt(m.implied_ev) + ' M' : '—' }}</td>
              <td class="mono accent font-bold">{{ m.implied_price > 0 ? sym + fmt(m.implied_price) : '不可用' }}</td>
              <td class="mono text-muted">
                {{ m.implied_price > 0 ? `${sym}${fmt(m.low_price)} ~ ${sym}${fmt(m.high_price)}` : '—' }}
              </td>
            </tr>
          </tbody>
        </table>
        <div class="consensus-box" v-if="comps">
          <div class="consensus-title">可比公司四路有效均价</div>
          <div class="consensus-price">{{ sym }}{{ fmt(comps.consensus_price) }}</div>
          <div class="consensus-sub">动态同行数据为 TTM 口径，目标公司基准为最新年度财报</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header-clean">
          <div class="card-title">行业估值乘数分位数统计</div>
          <span class="card-hint">Min / P25 / Median / Mean / P75 / Max</span>
        </div>
        <div class="table-scroll" style="height:200px">
          <table class="data-table" v-if="comps?.multiples">
            <thead>
              <tr>
                <th>乘数类型</th>
                <th>Min</th>
                <th>P25</th>
                <th>中位数</th>
                <th>均值</th>
                <th>P75</th>
                <th>Max</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(s, k) in comps.multiples" :key="k">
                <td class="font-semibold">{{ multLabel[k] }}</td>
                <td class="mono text-muted">{{ fmt(s.minimum, 2) }}</td>
                <td class="mono">{{ fmt(s.p25, 2) }}</td>
                <td class="mono accent font-bold">{{ fmt(s.median, 2) }}</td>
                <td class="mono">{{ fmt(s.mean, 2) }}</td>
                <td class="mono">{{ fmt(s.p75, 2) }}</td>
                <td class="mono text-muted">{{ fmt(s.maximum, 2) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div style="margin-top:14px">
          <BoxPlot :data="boxplotData" />
        </div>
      </div>
    </div>

    <!-- 交互式可比公司池编辑表（修复 comps_params -> comps 并支持实时增删） -->
    <div class="card" style="margin-top:20px">
      <div class="card-header-clean">
        <div>
          <div class="card-title">同行对标样本公司互动编辑器 ({{ peersList.length }} 家)</div>
          <span class="card-hint">有效同行少于 3 家时综合汇总将自动降级可比模型 · 可拖拽底部调高</span>
        </div>
        <div class="peer-toolbar">
          <input
            v-model="newPeerTicker"
            class="field peer-ticker-input mono"
            placeholder="输入同行代码 (如 MSFT / 0700.HK)"
            @keyup.enter="addPeerByTicker"
          />
          <button class="btn btn-primary btn-xs" @click="addPeerByTicker" :disabled="fetchingPeer">
            {{ fetchingPeer ? '拉取中...' : '🔍 拉取并添加同行' }}
          </button>
          <button class="btn btn-xs" @click="addManualPeer">➕ 手动新增空行</button>
        </div>
      </div>

      <div v-if="peerError" class="peer-err">{{ peerError }}</div>

      <div class="table-scroll" style="height:340px" v-if="peersList.length > 0">
        <table class="data-table">
          <thead>
            <tr>
              <th style="text-align:left;min-width:140px">可比标的名称</th>
              <th>代码</th>
              <th>总市值 (M)</th>
              <th>净负债 (M)</th>
              <th>营收 (M)</th>
              <th>EBITDA (M)</th>
              <th>EBIT (M)</th>
              <th>净利润 (M)</th>
              <th>P/E</th>
              <th>EV/EBITDA</th>
              <th style="text-align:center">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(p, idx) in peersList" :key="idx">
              <td><input class="field cell-input" v-model="p.name" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" style="width:80px" v-model="p.ticker" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" type="number" v-model.number="p.market_cap" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" type="number" v-model.number="p.net_debt" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" type="number" v-model.number="p.revenue" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" type="number" v-model.number="p.ebitda" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" type="number" v-model.number="p.ebit" @input="onPeersEdited" /></td>
              <td><input class="field cell-input mono" type="number" v-model.number="p.net_income" @input="onPeersEdited" /></td>
              <td class="mono accent font-semibold">{{ calcPe(p) }}</td>
              <td class="mono font-semibold">{{ calcEvEbitda(p) }}</td>
              <td style="text-align:center">
                <button class="btn-icon-del" title="移除同行" @click="removePeer(idx)">✕</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="empty-text">
        暂无可比公司（已自动降级可比模型）。可在上方输入同行代码拉取，或点击「手动新增空行」添加。
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { state, scheduleRecalculate, recalculateNow, activeCurrency, activeCurrencySymbol } from '../store.js'
import { fetchSinglePeer } from '../api.js'
import BoxPlot from '../charts/BoxPlot.vue'
import { formatNumber } from '../utils/financials.js'

const props = defineProps({ focusMultiple: { type: String, default: '' } })

const comps = computed(() => state.result?.comps)
const currencyCode = computed(() => activeCurrency())
const sym = computed(() => activeCurrencySymbol())

// 核心修复：读取 assumptions.comps.peers（而非不存在的 comps_params）
const peersList = computed(() => state.assumptions?.comps?.peers || [])

const peersSourceLabel = computed(() => {
  const src = state.assumptions?.comps?.peers_source
  if (src === 'dynamic') return '动态同行业实时池 (TTM)'
  if (src === 'custom') return '用户自定义编辑池'
  if (src && src.startsWith('static')) return `行业预设池 (${src})`
  return '空池 / 未配置'
})

const newPeerTicker = ref('')
const fetchingPeer = ref(false)
const peerError = ref('')

function ensureCompsObj() {
  if (!state.assumptions) return null
  if (!state.assumptions.comps) {
    const sf = state.analyzeResult?.standard_financials
    const dcf = state.assumptions.dcf_params || {}
    state.assumptions.comps = {
      peers: [],
      peers_source: 'custom',
      target: {
        revenue: sf?.income?.revenue?.slice(-1)[0] || 0,
        ebitda: sf?.income?.ebitda?.slice(-1)[0] || 0,
        ebit: sf?.income?.ebit?.slice(-1)[0] || 0,
        net_income: sf?.income?.net_income?.slice(-1)[0] || 0,
        net_debt: (dcf.debt || 0) - (dcf.cash || 0),
        minority_interest: dcf.minority_interest || 0,
      },
      shares: dcf.shares || 1,
    }
  }
  return state.assumptions.comps
}

async function addPeerByTicker() {
  const q = newPeerTicker.value.trim()
  if (!q) return
  peerError.value = ''
  fetchingPeer.value = true
  try {
    const peer = await fetchSinglePeer(q)
    const c = ensureCompsObj()
    if (c && peer) {
      c.peers.push(peer)
      c.peers_source = 'custom'
      newPeerTicker.value = ''
      await recalculateNow()
    }
  } catch (e) {
    peerError.value = `无法拉取 ${q}：${e.response?.data?.detail || e.message}（可使用右侧“手动新增空行”自行填入）`
  } finally {
    fetchingPeer.value = false
  }
}

function addManualPeer() {
  const c = ensureCompsObj()
  if (!c) return
  c.peers.push({
    name: `自定义同行 ${c.peers.length + 1}`,
    ticker: '',
    market_cap: 50000,
    net_debt: 0,
    revenue: 10000,
    ebitda: 3000,
    ebit: 2500,
    net_income: 2000,
  })
  c.peers_source = 'custom'
  recalculateNow()
}

function removePeer(idx) {
  const c = state.assumptions?.comps
  if (!c) return
  c.peers.splice(idx, 1)
  c.peers_source = 'custom'
  recalculateNow()
}

function onPeersEdited() {
  if (state.assumptions?.comps) {
    state.assumptions.comps.peers_source = 'custom'
  }
  scheduleRecalculate()
}

function isMethodFocused(k) {
  if (props.focusMultiple === 'comps_pe' && k === 'pe') return true
  if (props.focusMultiple === 'comps_ev_ebitda' && k === 'ev_ebitda') return true
  return false
}

const methodLabel = {
  pe: 'P/E (市盈率法)',
  ev_ebitda: 'EV/EBITDA (企业价值倍数法)',
  ev_ebit: 'EV/EBIT (息税前利润法)',
  ev_sales: 'EV/Sales (市销率法)',
}
const multLabel = { pe: 'P/E', ev_ebitda: 'EV/EBITDA', ev_ebit: 'EV/EBIT', ev_sales: 'EV/Sales' }

const boxplotData = computed(() => {
  const m = comps.value?.multiples
  if (!m) return []
  return Object.entries(m)
    .filter(([, s]) => s && s.maximum > 0)
    .map(([k, s]) => ({ name: multLabel[k] || k, ...s }))
})

function calcPe(p) {
  if (!p.net_income || p.net_income <= 0 || !p.market_cap || p.market_cap <= 0) return '剔除'
  return (p.market_cap / p.net_income).toFixed(1) + 'x'
}

function calcEvEbitda(p) {
  if (!p.ebitda || p.ebitda <= 0) return '剔除'
  const ev = (Number(p.market_cap) || 0) + (Number(p.net_debt) || 0)
  if (ev <= 0) return '剔除'
  return (ev / p.ebitda).toFixed(1) + 'x'
}

function fmt(v, d = 2) { return formatNumber(v, d) }
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }
.title-wrap { display: flex; flex-direction: column; gap: 4px; }
.page-title { font-size: 20px; font-weight: 700; color: var(--text-0); }
.page-sub { font-size: 12px; color: var(--text-3); }
.header-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.badge { padding: 4px 10px; background: var(--bg-2); border-radius: 6px; font-size: 12px; font-weight: 600; color: var(--text-2); border: 1px solid var(--border); font-family: var(--font-mono); }
.badge-consensus { background: var(--accent-dim); color: var(--accent); border-color: var(--accent); }

.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.card-header-clean { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; border-bottom: 1px solid var(--border); padding-bottom: 8px; flex-wrap: wrap; gap: 10px; }
.card-hint { font-size: 11px; color: var(--text-3); font-family: var(--font-mono); }

.peer-toolbar { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.peer-ticker-input { width: 190px !important; padding: 4px 8px !important; font-size: 11px !important; }
.peer-err { margin-bottom: 10px; padding: 8px 10px; border-radius: 6px; background: rgba(239, 68, 68, 0.1); color: var(--danger); font-size: 12px; }

.cell-input { padding: 4px 6px !important; font-size: 11px !important; min-width: 72px; }
.btn-xs { padding: 4px 10px; font-size: 11px; }
.btn-icon-del { background: none; border: none; color: var(--danger); cursor: pointer; font-size: 14px; padding: 2px 6px; border-radius: 4px; }
.btn-icon-del:hover { background: rgba(248, 113, 113, 0.15); }

.font-semibold { font-weight: 600; }
.font-bold { font-weight: 700; }
.text-muted { color: var(--text-3); }
.accent { color: var(--accent); }
.row-focused { background: var(--accent-dim) !important; }
.row-focused td { color: var(--accent) !important; }
.focus-pill { font-size: 9px; background: var(--accent); color: #ffffff; padding: 1px 5px; border-radius: 4px; margin-left: 6px; font-family: var(--font-sans); font-weight: 600; }

.consensus-box { margin-top: 16px; padding: 14px; background: var(--bg-2); border-radius: 8px; border: 1px solid var(--border); text-align: center; }
.consensus-title { font-size: 11px; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 4px; }
.consensus-price { font-size: 26px; font-weight: 800; font-family: var(--font-mono); color: var(--accent); }
.consensus-sub { font-size: 11px; color: var(--text-2); }
.empty-text { text-align: center; padding: 30px; color: var(--text-3); font-size: 13px; }

@media (max-width: 900px) { .grid-2 { grid-template-columns: 1fr; } }
</style>
