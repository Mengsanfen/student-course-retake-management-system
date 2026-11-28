<script setup lang="ts">
import { ref, watch } from 'vue'
import { request } from '../api'
import type { ExamDetail, ResultDetail } from '../outcome-types'
import { examTime } from '../outcome-types'
const props = defineProps<{ kind: 'exam' | 'grade'; applicationId: number; status: string }>()
const exam = ref<ExamDetail | null>(null)
const result = ref<ResultDetail | null>(null)
const error = ref('')
watch(() => [props.kind, props.applicationId, props.status], async (_, __, onCleanup) => {
  let active = true; onCleanup(() => { active = false }); error.value = ''; exam.value = null; result.value = null
  try {
    if (props.kind === 'exam') { const data = await request<ExamDetail>(`/deferral-arrangements/${props.applicationId}`); if (active) exam.value = data }
    else { const data = await request<ResultDetail>(`/retake-results/${props.applicationId}`); if (active) result.value = data }
  } catch (e) { if (active) error.value = e instanceof Error ? e.message : '结果加载失败' }
}, { immediate: true })
</script>
<template>
  <section class="outcome-summary"><h3>{{ kind === 'exam' ? '最新缓考安排' : '重修成绩与归档' }}</h3><p v-if="error" role="alert">{{ error }}</p><template v-else-if="exam"><template v-if="exam.arrangement"><b>{{ examTime(exam.arrangement.startsAt) }} — {{ examTime(exam.arrangement.endsAt) }}</b><p>北京时间 · {{ exam.arrangement.room }} · v{{ exam.arrangement.version }}</p></template><p v-else>待校教务安排，发布后将收到站内通知。</p></template><template v-else-if="result"><p>重修成绩：<b>{{ result.score ?? '尚未公布' }}{{ result.score !== null ? ' 分' : '' }}</b> · {{ result.archive ? '已归档' : result.application.status === 'GRADED' ? '待确认归档' : '待录入' }}</p><p v-if="result.archive">归档编号 #{{ result.archive.id }} · {{ result.archive.archiverName }} · {{ examTime(result.archive.archivedAt) }}</p></template><p v-else>正在加载…</p><p class="muted">进入左侧“考试与成绩”可查看完整详情和历史记录。</p></section>
</template>
