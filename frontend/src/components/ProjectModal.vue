<template>
  <div v-if="visible" class="modal-overlay" @click.self="$emit('close')">
    <div class="modal">
      <div class="modal-title">已保存估值项目库</div>
      <div v-if="projects.length === 0" class="modal-empty">暂无保存的项目</div>
      <div v-if="projects.length > 0" class="export-all-bar">
        <button class="btn btn-primary btn-xs" @click="$emit('export-all-pdf')">一键全部导出 (PDF ZIP)</button>
        <button class="btn btn-xs" @click="$emit('export-selected', selectedIds)" :disabled="selectedIds.length === 0">
          导出选中 ({{ selectedIds.length }})
        </button>
        <button class="btn btn-xs" @click="$emit('export-all-json')">全部导出 (JSON)</button>
      </div>
      <div v-for="p in projects" :key="p.id" class="project-row">
        <input type="checkbox" :value="p.id" v-model="selectedIds" class="proj-checkbox" />
        <div class="project-info">
          <div class="project-name">{{ p.name }}</div>
          <div class="project-meta">{{ p.ticker }} · {{ p.market }} · {{ String(p.updated_at || '').slice(0, 10) }}</div>
        </div>
        <button class="btn btn-xs btn-primary" @click="$emit('load', p.id)">载入</button>
        <button class="btn btn-xs" @click="$emit('export-json', p.id)">JSON</button>
        <button class="btn btn-xs" @click="$emit('export-pdf', p.id)">PDF</button>
        <button class="btn btn-xs btn-danger" @click="$emit('delete', p.id)">删除</button>
      </div>
      <div style="text-align:right;margin-top:16px">
        <button class="btn btn-sm" @click="$emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  visible: Boolean,
  projects: { type: Array, default: () => [] },
})
defineEmits(['close', 'load', 'delete', 'export-json', 'export-pdf', 'export-all-json', 'export-all-pdf', 'export-selected'])

const selectedIds = ref([])
watch(() => props.visible, (v) => { if (!v) selectedIds.value = [] })
</script>

<style scoped>
.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.6); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--bg-1); border: 1px solid var(--border-strong); border-radius: 10px; padding: 24px; max-width: 560px; width: 92%; max-height: 80vh; overflow-y: auto; }
.modal-title { font-size: 16px; font-weight: 700; margin-bottom: 14px; color: var(--text-0); }
.modal-empty { color: var(--text-3); text-align: center; padding: 24px; }
.export-all-bar { margin-bottom: 12px; display: flex; gap: 6px; flex-wrap: wrap; }
.proj-checkbox { margin-right: 6px; accent-color: var(--accent); }
.project-row { display: flex; align-items: center; gap: 6px; padding: 10px 0; border-bottom: 1px solid var(--border); }
.project-info { flex: 1; min-width: 0; }
.project-name { font-size: 13px; color: var(--text-0); font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.project-meta { font-size: 11px; color: var(--text-3); font-family: var(--font-mono); }
.btn-xs { padding: 3px 8px; font-size: 11px; }
.btn-sm { padding: 6px 12px; font-size: 12px; }
.btn-danger { color: var(--danger); }
.btn-danger:hover { border-color: var(--danger); }
</style>
