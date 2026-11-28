<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { request } from '../api'
import type { Actor } from '../types'
import { retakeStatusNames } from '../retake-types'
import type { ResultDetail } from '../outcome-types'
import { examTime } from '../outcome-types'

const props = defineProps<{ actor: Actor; detail: ResultDetail }>()
const emit = defineEmits<{ updated: [detail: ResultDetail]; reload: [] }>()
const score = ref<number | string | undefined>()
const reason = ref('')
const comment = ref('')
const confirmed = ref(false)
const busy = ref(false)
const error = ref('')
const canRecord = computed(() => props.actor.role === 'TEACHER' && props.detail.application.status !== 'ARCHIVED')
const canArchive = computed(() => props.actor.role === 'SCHOOL_ADMIN' && props.detail.application.status === 'GRADED')
watch(() => props.detail, value => { score.value = value.score ?? undefined; reason.value = ''; comment.value = ''; confirmed.value = false; error.value = '' }, { immediate: true })
async function save(archive = false) {
  error.value = ''
  if (archive ? !confirmed.value || comment.value.trim().length < 2 : score.value === undefined || score.value === '' || !Number.isFinite(Number(score.value)) || reason.value.trim().length < 2) { error.value = archive ? '请填写至少2字归档意见，并确认已核对当前成绩' : '请输入0–100分成绩及至少2字的录入或更正说明'; return }
  busy.value = true
  try {
    const result = await request<ResultDetail>(`/retake-results/${props.detail.application.id}/${archive ? 'archive' : 'grades'}`, { method: 'POST', body: JSON.stringify(archive ? { expectedVersion: props.detail.version, comment: comment.value.trim(), confirm: confirmed.value } : { score: Number(score.value), expectedVersion: props.detail.version, reason: reason.value.trim() }) })
    emit('updated', result); ElMessage.success(archive ? '成绩已确认归档，已通知学生和授课教师' : '成绩已保存，等待校教务核对归档')
  } catch (e) { error.value = e instanceof Error ? e.message : '成绩操作失败' }
  finally { busy.value = false }
}
</script>
<template>
  <div class="detail-content">
    <div class="detail-heading"><span class="eyebrow">重修成绩 · 申请 #{{ detail.application.id }}</span><h2>{{ detail.application.courseName }}</h2><el-tag :type="detail.archive ? 'success' : 'warning'">{{ retakeStatusNames[detail.application.status] }}</el-tag></div>
    <dl class="detail-meta"><div><dt>学生</dt><dd>{{ detail.application.studentName }} · {{ detail.application.studentNumber }}</dd></div><div><dt>重修班级</dt><dd>{{ detail.application.className }}</dd></div><div><dt>任课教师</dt><dd>{{ detail.teacherName }}</dd></div><div><dt>重修学期</dt><dd>{{ detail.application.term }}</dd></div></dl>
    <section class="grade-scorecard"><div><span>原课程成绩</span><strong>{{ detail.application.score }}<small>分</small></strong></div><div><span>{{ detail.archive ? '归档重修成绩' : '重修成绩' }}</span><strong :class="{ 'score-failed': detail.score !== null && detail.score < 60 }">{{ detail.score ?? '—' }}<small v-if="detail.score !== null">分</small></strong><p>{{ detail.archive ? `归档编号 #${detail.archive.id}` : detail.application.status === 'GRADED' ? '待教务确认归档' : '待授课教师录入' }}</p></div></section>
    <p v-if="actor.role === 'STUDENT' && !detail.archive" class="muted">成绩经校教务确认归档后公布。原课程成绩与重修成绩分别保留。</p>
    <section v-if="detail.archive" class="outcome-summary"><span class="eyebrow">归档快照 · 已锁定</span><h3>{{ detail.archive.courseCode }} · {{ detail.archive.courseName }}</h3><p>{{ detail.archive.studentName }} · {{ detail.archive.studentNumber }} · {{ detail.archive.className }}</p><p>{{ detail.archive.term }} · 授课教师 {{ detail.archive.teacherName }}</p><p>成绩版本 v{{ detail.archive.gradeVersion }} · {{ detail.archive.archiverName }} · {{ examTime(detail.archive.archivedAt) }}</p><p class="review-comment">{{ detail.archive.comment }}</p></section>
    <form v-if="canRecord" class="review-form" @submit.prevent="save()"><h3>{{ detail.version ? '更正待归档成绩' : '录入重修成绩' }}</h3><p class="muted">当前版本 {{ detail.version ? `v${detail.version}` : '尚未录入' }}。每次更正保留原值和说明，归档后锁定。</p><label for="retake-score">重修成绩（0–100分，最多2位小数）</label><input id="retake-score" v-model.number="score" class="outcome-score-input" type="number" min="0" max="100" step="0.01" required /><label for="grade-reason">录入或更正说明</label><el-input id="grade-reason" v-model="reason" type="textarea" :rows="3" maxlength="500" show-word-limit /><div class="form-actions"><el-button native-type="submit" type="primary" :loading="busy">保存成绩并送交归档</el-button></div></form>
    <form v-if="canArchive" class="review-form" @submit.prevent="save(true)"><h3>核对并确认归档</h3><p>当前成绩 <b>{{ detail.score }} 分</b> · 版本 <b>v{{ detail.version }}</b> · 录入人 {{ detail.operatorName }}</p><label for="archive-comment">归档意见</label><el-input id="archive-comment" v-model="comment" type="textarea" :rows="3" maxlength="500" show-word-limit /><el-checkbox v-model="confirmed" class="archive-confirm">已核对学生、班级与当前成绩，确认归档后锁定</el-checkbox><div class="form-actions"><el-button native-type="submit" type="primary" :disabled="!confirmed" :loading="busy">确认归档</el-button></div></form>
    <p v-if="error" class="form-error" role="alert">{{ error }} <el-button link @click="emit('reload')">重新加载最新成绩</el-button></p>
    <h3 v-if="detail.revisions.length" class="timeline-title">成绩修改历史</h3><el-timeline><el-timeline-item v-for="item in detail.revisions" :key="item.version" :timestamp="examTime(item.createdAt)" placement="top"><b>v{{ item.version }} · {{ item.oldScore ?? '首次录入' }} → {{ item.score }} 分</b><p>{{ item.operatorName }} · {{ item.reason }}</p></el-timeline-item></el-timeline>
  </div>
</template>
