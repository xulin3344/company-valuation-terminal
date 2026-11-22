<template>
  <div class="page">
    <div class="page-header">
      <div class="title-wrap">
        <h2 class="page-title">公司基本状况与专业估值适配指引</h2>
        <div class="page-sub">真实五维财报勾稽核验、参数注入确认与行业估值方法建议</div>
      </div>
      <div class="header-badges">
        <span class="verification-badge" :class="overallBadgeClass">{{ overallBadgeText }}</span>
        <span class="badge badge-market">{{ profile.market }} 市场</span>
        <span class="badge badge-type">{{ profile.typeTag }}</span>
      </div>
    </div>

    <!-- 第一部分：公司上市基本状况卡片 -->
    <div class="card verification-card">
      <div class="verify-header">
        <div class="company-brand">
          <div class="company-logo">{{ (profile.name || state.ticker).slice(0, 1) }}</div>
          <div class="company-titles">
            <div class="company-main-name">
              {{ profile.name }}
              <span class="ticker-pill mono">{{ profile.ticker }}.{{ profile.market }}</span>
              <span class="curated-tag" v-if="profile.isCurated">内置名录参考</span>
            </div>
            <div class="company-full-name">{{ profile.fullName }}</div>
          </div>
        </div>
        <div class="company-quick-data">
          <div class="qd-item">
            <span class="qd-label">折算现价 ({{ currencyCode }})</span>
            <span class="qd-val mono accent">{{ currentPrice > 0 ? `${sym}${fmt(currentPrice)}` : '缺失' }}</span>
          </div>
          <div class="qd-item">
            <span class="qd-label">稀释股本 (M股)</span>
            <span class="qd-val mono">{{ shares > 0 ? fmt(shares) : '缺失' }}</span>
          </div>
          <div class="qd-item">
            <span class="qd-label">参考市值</span>
            <span class="qd-val mono font-bold">{{ marketCap > 0 ? `${sym}${fmt(marketCap)} M` : '—' }}</span>
          </div>
        </div>
      </div>

      <div class="verify-divider"></div>

      <div class="profile-grid">
        <div class="p-item"><span class="p-label">挂牌交易所</span><span class="p-val font-semibold">{{ profile.exchange }}</span></div>
        <div class="p-item"><span class="p-label">所属赛道</span><span class="p-val font-semibold text-accent">{{ profile.sector }}</span></div>
        <div class="p-item"><span class="p-label">上市信息</span><span class="p-val mono">{{ profile.ipoYear || '已上市' }}</span></div>
        <div class="p-item"><span class="p-label">财报主币种</span><span class="p-val mono">{{ currencyCode || '未知' }}</span></div>
      </div>

      <div class="business-box">
        <div class="b-title">业务模式概要 (仅供参考，请结合最新年报核实)</div>
        <div class="b-desc">{{ profile.businessModel }}</div>
      </div>

      <div class="traits-wrap" v-if="profile.financialTraits?.length">
        <span class="traits-title">关键基本面特征:</span>
        <div class="trait-tags">
          <span v-for="t in profile.financialTraits" :key="t" class="trait-tag">{{ t }}</span>
        </div>
      </div>
    </div>

    <!-- 第二部分：真实五维财报勾稽核验卡片（绝不伪造 PASSED） -->
    <div class="card audit-card" :class="auditCardClass" style="margin-top:20px">
      <div class="audit-header">
        <div class="audit-badge-wrap">
          <span class="audit-status-badge" :class="overallBadgeClass">{{ overallBadgeText }}</span>
          <span class="audit-time mono">{{ verification?.verified_at || '无实时核验记录' }}</span>
        </div>
        <h3 class="audit-title">五维财报数据勾稽核验报告</h3>
        <div class="audit-sub">所有结论均基于量化数学检验：缺失科目如实标为 UNVERIFIED，严重偏离标为 FAILED 并自动降级相关模型</div>
      </div>

      <div class="audit-summary-bar" :class="overallBadgeClass">
        <div class="as-icon">{{ verification?.status === 'VERIFIED' ? '🛡️' : (verification?.status === 'FAILED' ? '🚨' : '⚠️') }}</div>
        <div class="as-content">
          <div class="as-main">{{ verification?.summary_text || '当前为历史项目载入模式，未附带在线五维勾稽核验记录。' }}</div>
          <div class="as-tags">
            <span class="as-tag">数据源: <b>{{ verification?.data_source || state.analyzeResult?.source || '未知' }}</b></span>
            <span class="as-tag">会计期数: <b>{{ verification?.periods_count ?? '—' }} 期</b></span>
            <span class="as-tag">最新报表期: <b>{{ verification?.latest_period || '—' }}</b></span>
            <span class="as-tag">计价币种: <b>{{ currencyCode || '未识别' }}</b></span>
          </div>
        </div>
      </div>

      <div class="audit-checks-section" v-if="auditChecks.length">
        <div class="section-micro-title">📑 五维量化核验明细：</div>
        <div class="checks-grid">
          <div
            v-for="(c, idx) in auditChecks"
            :key="idx"
            class="check-item"
            :class="'check-' + String(c.status || 'unverified').toLowerCase()"
          >
            <div class="check-top">
              <span class="check-status-icon" :class="'st-' + String(c.status || 'unverified').toLowerCase()">
                {{ statusIcon(c.status) }}
              </span>
              <span class="check-title">{{ c.title }}</span>
              <span class="check-tag">{{ c.status }}</span>
            </div>
            <div class="check-detail">{{ c.detail }}</div>
          </div>
        </div>
      </div>

      <div class="engine-linkage-section" v-if="verification?.injected_modules?.length">
        <div class="section-micro-title">⚡ 模型参数注入状态：</div>
        <div class="linkage-grid">
          <div v-for="(m, idx) in verification.injected_modules" :key="idx" class="linkage-card">
            <div class="lc-header">
              <span class="lc-status-dot" :class="m.status === 'DEGRADED' ? 'dot-danger' : 'dot-good'"></span>
              <span class="lc-model">{{ m.model }}</span>
              <span class="lc-target">{{ m.target }}</span>
            </div>
            <div class="lc-desc">{{ m.desc }}</div>
            <div class="lc-footer">
              <span :class="m.status === 'DEGRADED' ? 'lc-degraded' : 'lc-confirmed'">
                {{ m.status === 'DEGRADED' ? '● 已触发自降级保护' : '● 参数已生效' }}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 第三部分：估值适配指引 -->
    <div class="card advisory-card" style="margin-top:20px" v-if="profile.advice">
      <div class="card-header-clean">
        <div class="advisory-title-wrap">
          <div class="card-title">专业估值方法适配参考</div>
          <div class="advisory-sub">公司类型参考: <b class="accent">{{ profile.companyType }}</b></div>
        </div>
        <span class="card-hint">参考 Damodaran 估值框架</span>
      </div>

      <div class="advice-matrix">
        <div class="advice-row primary-row" v-if="profile.advice?.primary">
          <div class="advice-rank">
            <span class="rank-badge rank-primary">首选参考</span>
            <span class="weight-rec">参考权重: <b>{{ profile.advice.primary.weight }}</b></span>
          </div>
          <div class="advice-content">
            <div class="method-title-wrap">
              <span class="method-name">{{ profile.advice.primary.name }}</span>
              <button class="btn btn-xs btn-primary" @click="emit('navigate', profile.advice.primary.method)">前往模型 ➔</button>
            </div>
            <div class="method-reason">{{ profile.advice.primary.reason }}</div>
          </div>
        </div>
        <div class="advice-row" v-if="profile.advice?.secondary">
          <div class="advice-rank">
            <span class="rank-badge rank-secondary">重要参考</span>
            <span class="weight-rec">参考权重: <b>{{ profile.advice.secondary.weight }}</b></span>
          </div>
          <div class="advice-content">
            <div class="method-title-wrap">
              <span class="method-name">{{ profile.advice.secondary.name }}</span>
              <button class="btn btn-xs" @click="emit('navigate', profile.advice.secondary.method)">前往查看 ➔</button>
            </div>
            <div class="method-reason">{{ profile.advice.secondary.reason }}</div>
          </div>
        </div>
        <div class="advice-row caution-row" v-if="profile.advice?.caution">
          <div class="advice-rank"><span class="rank-badge rank-caution">⚠ 风险提示</span></div>
          <div class="advice-content">
            <div class="method-name text-warn">{{ profile.advice.caution.name }}</div>
            <div class="method-reason">{{ profile.advice.caution.note }}</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { state, activeCurrency, activeCurrencySymbol } from '../store.js'
import { getCompanyProfile } from '../utils/stockDictionary.js'
import { formatNumber } from '../utils/financials.js'

const emit = defineEmits(['navigate'])
const currencyCode = computed(() => activeCurrency())
const sym = computed(() => activeCurrencySymbol())

const currentPrice = computed(() => state.assumptions?.summary?.current_price ?? state.analyzeResult?.standard_financials?.price ?? 0)
const shares = computed(() => state.assumptions?.dcf_params?.shares ?? state.analyzeResult?.standard_financials?.balance?.shares_diluted ?? 0)
const marketCap = computed(() => (currentPrice.value > 0 && shares.value > 0 ? currentPrice.value * shares.value : 0))

const profile = computed(() => getCompanyProfile(
  state.ticker,
  state.market,
  state.analyzeResult?.standard_financials,
  state.analyzeResult,
))

const verification = computed(() => state.dataVerification || state.analyzeResult?.data_verification)
const auditChecks = computed(() => verification.value?.audit_checks || [])

const overallBadgeClass = computed(() => {
  const st = verification.value?.status
  if (st === 'VERIFIED') return 'st-good'
  if (st === 'FAILED') return 'st-danger'
  return 'st-warn'
})

const auditCardClass = computed(() => {
  const st = verification.value?.status
  if (st === 'VERIFIED') return 'audit-good'
  if (st === 'FAILED') return 'audit-danger'
  return 'audit-warn'
})

const overallBadgeText = computed(() => {
  const st = verification.value?.status
  if (st === 'VERIFIED') return '✓ 5/5 财报勾稽校验通过'
  if (st === 'FAILED') return '✕ 关键核验未通过（已触发降级）'
  if (st === 'VERIFIED_WITH_WARNINGS') return '⚠ 核验完成（含预警或未披露项）'
  return '○ 未执行在线勾稽核验'
})

function statusIcon(st) {
  if (st === 'PASSED') return '✓'
  if (st === 'FAILED') return '✕'
  if (st === 'WARNING') return '⚠'
  return '○'
}

function fmt(v, d = 2) { return formatNumber(v, d) }
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }
.title-wrap { display: flex; flex-direction: column; gap: 4px; }
.page-title { font-size: 20px; font-weight: 700; color: var(--text-0); }
.page-sub { font-size: 12px; color: var(--text-3); }
.header-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }

.verification-badge, .audit-status-badge { padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: 700; border: 1px solid; }
.st-good { background: rgba(16, 185, 129, 0.14); color: var(--good); border-color: var(--good); }
.st-warn { background: rgba(245, 158, 11, 0.14); color: var(--warn); border-color: var(--warn); }
.st-danger { background: rgba(239, 68, 68, 0.14); color: var(--danger); border-color: var(--danger); }

.badge-market { padding: 4px 8px; background: var(--bg-2); border: 1px solid var(--border); border-radius: 6px; font-weight: 600; }
.badge-type { padding: 4px 8px; background: var(--accent-dim); color: var(--accent); border: 1px solid var(--accent); border-radius: 6px; font-weight: 600; }

.verification-card { background: linear-gradient(180deg, var(--bg-1) 0%, var(--bg-2) 100%); border: 1px solid var(--border-strong); padding: 22px; }
.verify-header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 16px; }
.company-brand { display: flex; align-items: center; gap: 14px; }
.company-logo { width: 52px; height: 52px; background: var(--accent-dim); border: 2px solid var(--accent); border-radius: 12px; display: flex; align-items: center; justify-content: center; font-size: 24px; font-weight: 900; color: var(--accent); }
.company-titles { display: flex; flex-direction: column; gap: 3px; }
.company-main-name { font-size: 20px; font-weight: 800; color: var(--text-0); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ticker-pill { font-size: 12px; background: var(--bg-3); color: var(--accent); padding: 2px 6px; border-radius: 4px; font-weight: 600; }
.curated-tag { font-size: 10px; background: var(--bg-2); color: var(--text-2); border: 1px solid var(--border); padding: 1px 6px; border-radius: 10px; }
.company-full-name { font-size: 12px; color: var(--text-3); font-family: var(--font-mono); }

.company-quick-data { display: flex; gap: 20px; background: var(--bg-1); padding: 10px 16px; border-radius: 8px; border: 1px solid var(--border); }
.qd-item { display: flex; flex-direction: column; gap: 2px; }
.qd-label { font-size: 10px; color: var(--text-3); }
.qd-val { font-size: 15px; }
.verify-divider { height: 1px; background: var(--border); margin: 18px 0; }
.profile-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 16px; }
.p-item { display: flex; flex-direction: column; gap: 3px; }
.p-label { font-size: 11px; color: var(--text-3); }
.p-val { font-size: 13px; color: var(--text-0); }
.business-box { background: var(--bg-1); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; margin-bottom: 14px; }
.b-title { font-size: 11px; font-weight: 700; color: var(--text-2); margin-bottom: 4px; }
.b-desc { font-size: 13px; color: var(--text-1); line-height: 1.6; }
.traits-wrap { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.traits-title { font-size: 11px; color: var(--text-3); font-weight: 600; }
.trait-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.trait-tag { font-size: 11px; padding: 2px 8px; background: var(--bg-3); border-radius: 4px; color: var(--text-1); }

.audit-good { border-color: rgba(16, 185, 129, 0.35); }
.audit-warn { border-color: rgba(245, 158, 11, 0.35); }
.audit-danger { border-color: rgba(239, 68, 68, 0.45); }
.audit-header { margin-bottom: 14px; }
.audit-badge-wrap { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 8px; }
.audit-time { font-size: 11px; color: var(--text-3); }
.audit-title { font-size: 18px; font-weight: 700; color: var(--text-0); margin-bottom: 4px; }
.audit-sub { font-size: 12px; color: var(--text-2); }

.audit-summary-bar { display: flex; gap: 14px; align-items: flex-start; border-radius: 8px; padding: 14px 16px; margin-bottom: 20px; border: 1px solid; }
.as-icon { font-size: 24px; line-height: 1; }
.as-content { flex: 1; }
.as-main { font-size: 13px; font-weight: 600; color: var(--text-0); margin-bottom: 8px; }
.as-tags { display: flex; gap: 8px; flex-wrap: wrap; }
.as-tag { font-size: 11px; color: var(--text-2); background: var(--bg-1); border: 1px solid var(--border); padding: 2px 8px; border-radius: 4px; }
.as-tag b { color: var(--text-0); }

.section-micro-title { font-size: 13px; font-weight: 700; color: var(--text-1); margin-bottom: 12px; }
.checks-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; margin-bottom: 20px; }
.check-item { background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; }
.check-passed { border-left: 3px solid var(--good); }
.check-warning { border-left: 3px solid var(--warn); }
.check-failed { border-left: 3px solid var(--danger); }
.check-unverified { border-left: 3px solid var(--text-3); }
.check-top { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.check-status-icon { font-weight: 800; font-size: 13px; }
.st-passed { color: var(--good); }
.st-warning { color: var(--warn); }
.st-failed { color: var(--danger); }
.st-unverified { color: var(--text-3); }
.check-title { font-size: 13px; font-weight: 700; color: var(--text-0); flex: 1; }
.check-tag { font-size: 10px; color: var(--text-2); background: var(--bg-1); border: 1px solid var(--border); padding: 1px 6px; border-radius: 4px; font-family: var(--font-mono); }
.check-detail { font-size: 12px; color: var(--text-2); line-height: 1.5; }

.linkage-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }
.linkage-card { background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 6px; }
.lc-header { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.lc-status-dot { width: 7px; height: 7px; border-radius: 50%; }
.dot-good { background: var(--good); }
.dot-danger { background: var(--danger); }
.lc-model { font-size: 12px; font-weight: 700; color: var(--text-0); }
.lc-target { font-size: 10px; color: var(--accent); margin-left: auto; }
.lc-desc { font-size: 11px; color: var(--text-2); line-height: 1.4; }
.lc-footer { display: flex; justify-content: flex-end; }
.lc-confirmed { font-size: 10px; color: var(--good); font-weight: 600; }
.lc-degraded { font-size: 10px; color: var(--danger); font-weight: 600; }

.card-header-clean { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 14px; border-bottom: 1px solid var(--border); padding-bottom: 10px; }
.advice-matrix { display: flex; flex-direction: column; gap: 12px; }
.advice-row { display: flex; gap: 16px; padding: 14px 16px; background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; }
.primary-row { background: linear-gradient(90deg, var(--accent-dim) 0%, var(--bg-2) 100%); border-color: var(--accent); border-left: 4px solid var(--accent); }
.caution-row { border-left: 4px solid var(--warn); }
.advice-rank { display: flex; flex-direction: column; gap: 4px; width: 130px; flex-shrink: 0; }
.rank-badge { font-size: 11px; font-weight: 700; padding: 2px 6px; border-radius: 4px; width: fit-content; }
.rank-primary { background: var(--accent); color: #ffffff; }
.rank-secondary { background: rgba(59, 130, 246, 0.15); color: #3b82f6; }
.rank-caution { background: rgba(251, 191, 36, 0.15); color: var(--warn); }
.weight-rec { font-size: 11px; color: var(--text-3); }
.advice-content { flex: 1; display: flex; flex-direction: column; gap: 4px; }
.method-title-wrap { display: flex; justify-content: space-between; align-items: center; }
.method-name { font-size: 14px; font-weight: 700; color: var(--text-0); }
.method-reason { font-size: 12px; color: var(--text-2); line-height: 1.5; }
.font-semibold { font-weight: 600; }
.font-bold { font-weight: 700; }
.text-accent, .accent { color: var(--accent); }
.text-warn { color: var(--warn); }
.btn-xs { padding: 3px 8px; font-size: 11px; }

@media (max-width: 900px) {
  .profile-grid { grid-template-columns: 1fr 1fr; }
  .advice-row { flex-direction: column; }
}
</style>
