<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { request } from '../api'
import type { Actor } from '../types'
import type { ExamDetail } from '../outcome-types'
import { beijingInput, examTime } from '../outcome-types'

const props = defineProps<{ actor: Actor; detail: ExamDetail }>()
const emit = defineEmits<{ updated: [detail: ExamDetail]; reload: [] }>()
const startsAt = ref('')
const duration = ref(120)
const room = ref('')
const reason = ref('')
const busy = ref(false)
const error = ref('')
const canEdit = computed(() => props.actor.role === 'SCHOOL_ADMIN' && (!props.detail.arrangement || new Date(props.detail.arrangement.startsAt).getTime() > Date.now()))
watch(() => props.detail, value => {
  const current = value.arrangement
  startsAt.value = current ? beijingInput(current.startsAt) : ''
  duration.value = current ? (new Date(current.endsAt).getTime() - new Date(current.startsAt).getTime()) / 60000 : 120
  room.value = current?.room ?? ''; reason.value = ''; error.value = ''
}, { immediate: true })
async function save() {
  error.value = ''
  if (!startsAt.value || !room.value.trim() || reason.value.trim().length < 2) { error.value = '请填写考试时间、教室及至少2字的安排说明'; return }
  busy.value = true
  try {
    const result = await request<ExamDetail>(`/deferral-arrangements/${props.detail.application.id}`, { method: 'POST', body: JSON.stringify({ startsAt: `${startsAt.value}:00+08:00`, durationMinutes: duration.value, room: room.value.trim(), reason: reason.value.trim(), expectedVersion: props.detail.arrangement?.version ?? 0 }) })
    emit('updated', result); ElMessage.success('缓考安排已发布，已通知学生和任课教师')
  } catch (e) { error.value = e instanceof Error ? e.message : '安排保存失败' }
  finally { busy.value = false }
}
</script>
<template>
  <div class="detail-content">
    <div class="detail-heading"><span class="eyebrow">缓考安排 · #{{ detail.application.id }}</span><h2>{{ detail.application.courseName }}</h2><el-tag :type="detail.arrangement ? 'success' : 'warning'">{{ detail.arrangement ? `已发布 · v${detail.arrangement.version}` : '待安排' }}</el-tag></div>
    <dl class="detail-meta"><div><dt>学生</dt><dd>{{ detail.application.studentName }} · {{ detail.application.studentNumber }}</dd></div><div><dt>任课教师</dt><dd>{{ detail.teacherName }}</dd></div><div><dt>学期</dt><dd>{{ detail.application.term }}</dd></div><div><dt>原考试（北京时间）</dt><dd>{{ examTime(detail.originalExamAt) }}</dd></div></dl>
    <section v-if="detail.arrangement" class="outcome-summary"><span class="eyebrow">最新考试安排 · 北京时间</span><h3>{{ examTime(detail.arrangement.startsAt) }}</h3><p>至 {{ examTime(detail.arrangement.endsAt) }} · {{ detail.arrangement.room }}</p><p>{{ detail.arrangement.operatorName }} 发布 · 请以此处最新版本为准</p></section>
    <el-alert v-else title="申请已通过，等待校教务发布考试时间和地点。" type="info" :closable="false" show-icon />
    <form v-if="canEdit" class="review-form" @submit.prevent="save"><h3>{{ detail.arrangement ? '调整考试安排' : '发布考试安排' }}</h3><p class="muted">校验学生、任课教师和教室的考试冲突。原考试按120分钟计算。</p><label for="exam-start">考试开始时间（北京时间）</label><input id="exam-start" v-model="startsAt" class="outcome-date" type="datetime-local" required /><div class="outcome-form-grid"><div><label for="exam-duration">考试时长（分钟）</label><el-input-number id="exam-duration" v-model="duration" :min="30" :max="240" :step="30" /></div><div><label for="exam-room">考试教室</label><el-input id="exam-room" v-model="room" maxlength="60" placeholder="例如 C301" /></div></div><label for="exam-reason">安排或调整说明</label><el-input id="exam-reason" v-model="reason" type="textarea" :rows="3" maxlength="500" show-word-limit placeholder="记录安排依据；调整时请说明变更原因" /><p v-if="error" class="form-error" role="alert">{{ error }} <el-button link @click="emit('reload')">重新加载详情</el-button></p><div class="form-actions"><el-button type="primary" native-type="submit" :loading="busy">{{ detail.arrangement ? '发布调整并通知' : '发布安排并通知' }}</el-button></div></form>
    <h3 v-if="detail.revisions.length" class="timeline-title">安排历史</h3><el-timeline><el-timeline-item v-for="item in detail.revisions" :key="item.version" :timestamp="examTime(item.createdAt)" placement="top"><b>版本 {{ item.version }} · {{ item.operatorName }}</b><p>{{ examTime(item.startsAt) }} — {{ examTime(item.endsAt) }} · {{ item.room }}</p><p class="review-comment">{{ item.reason }}</p></el-timeline-item></el-timeline>
  </div>
</template>
