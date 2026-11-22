<template>
  <div v-if="visible" class="modal-overlay" @click.self="$emit('close')">
    <div class="modal">
      <div class="modal-title">免责声明与数据说明</div>
      <div class="disclaimer-text">
        <p><b>输出为模型推演，非投资建议。</b>本系统是上市公司多模型估值辅助计算与研究工具，计算结果基于公开财报与用户自定义假设。</p>
        <ul>
          <li>所有内在价值、目标价区间与评级均不构成任何证券买卖建议、要约或诱导。</li>
          <li>DCF、可比公司乘数与 SOTP 模型对折现率 (WACC)、永续增长率 (g) 及退出乘数高度敏感。</li>
          <li>公开数据源（AkShare / Yahoo Finance 等）可能存在披露延迟或口径差异，请结合官方年报独立核验。</li>
        </ul>
      </div>
      <div style="text-align:right;margin-top:16px">
        <button class="btn btn-primary" @click="$emit('close')">我已了解</button>
      </div>
    </div>
  </div>
</template>

<script setup>
defineProps({ visible: Boolean })
defineEmits(['close'])
</script>

<style scoped>
.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.6); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--bg-1); border: 1px solid var(--border-strong); border-radius: 10px; padding: 24px; max-width: 520px; width: 90%; }
.modal-title { font-size: 16px; font-weight: 700; margin-bottom: 12px; color: var(--text-0); }
.disclaimer-text { font-size: 13px; color: var(--text-1); line-height: 1.7; }
.disclaimer-text p { margin-bottom: 10px; }
.disclaimer-text ul { padding-left: 20px; }
.disclaimer-text li { margin-bottom: 6px; }
</style>
