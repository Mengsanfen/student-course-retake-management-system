<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { request } from '../api'
import type { RetakeMeta, RetakeClass, ConflictItem } from '../retake-types'

interface Advice {
  outcome: string; mode?: string; modelStatus?: string; ruleVersion: number; algorithmVersion: string
  generatedAt?: string; courseName?: string; term?: string; canApply?: boolean; canSelect?: boolean
  existingApplication?: { id: number; status: string } | null; eligibilityReasons?: string[]
  nextStep?: string; preferences?: { preferredWeekdays: number[]; avoidPeriods: number[] }
  recommendedClassId: number | null; notice: string; basis?: string[]
  candidates: { class: RetakeClass; feasible: boolean; selectable: boolean; remainingSeats: number
    reasons: string[]; conflicts: ConflictItem[]; explanation: string }[]
}
const emit = defineEmits<{ openApplication: [source: 'RETAKE', id: number] }>()
const meta = ref<RetakeMeta | null>(null)
const enrollmentId = ref<number>()
const termId = ref<number>()
const weekdays = ref<number[]>([])
const periods = ref<number[]>([])
const question = ref('')
const useModel = ref(false)
const busy = ref(false)
const error = ref('')
const result = ref<Advice | null>(null)
const dayLabels = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const modelLabels: Record<string, string> = {
  NOT_REQUESTED: '规则分析 · 未使用模型', NOT_CONFIGURED: '未配置本地模型，已使用表单偏好',
  USED: '本地模型解析偏好 + 业务规则分析', FALLBACK: '模型暂不可用，已回退表单偏好',
}
async function load() {
  error.value = ''; busy.value = true
  try {
    meta.value = await request<RetakeMeta>('/retake-meta')
    enrollmentId.value ??= meta.value.eligibleCourses[0]?.id
    termId.value ??= meta.value.terms[0]?.id
  } catch (e) { error.value = e instanceof Error ? e.message : '资料加载失败' }
  finally { busy.value = false }
}
async function analyze() {
  error.value = ''; result.value = null
  if (!enrollmentId.value || !termId.value) { error.value = '请选择本人不及格课程和目标学期'; return }
  busy.value = true
  try {
    result.value = await request<Advice>('/assistance/retake-advice', { method: 'POST', body: JSON.stringify({
      enrollmentId: enrollmentId.value, termId: termId.value, preferredWeekdays: weekdays.value,
      avoidPeriods: periods.value, question: question.value.trim(), useModel: useModel.value,
    }) })
  } catch (e) { error.value = e instanceof Error ? e.message : '顾问暂不可用，请通过重修页面办理' }
  finally { busy.value = false }
}
onMounted(load)
</script>
<template>
  <section class="retake-advisor" aria-labelledby="advisor-title">
    <h3 id="advisor-title">重修选课方案</h3>
    <p class="muted">结合本人重修资格、在修课表和班级余量比较方案。模型可选，所有冲突和名额判断由业务规则计算。</p>
    <p v-if="error" class="form-error" role="alert">{{ error }} <el-button link :disabled="busy" @click="load">重新加载资料</el-button></p>
    <form @submit.prevent="analyze">
      <fieldset :disabled="busy"><legend>规划条件</legend>
        <div class="advisor-fields"><label>本人不及格课程<select v-model="enrollmentId" required><option v-for="c in meta?.eligibleCourses ?? []" :key="c.id" :value="c.id">{{ c.courseName }} · 原成绩 {{ c.score }}</option></select></label><label>目标学期<select v-model="termId" required><option v-for="t in meta?.terms ?? []" :key="t.id" :value="t.id">{{ t.name }}</option></select></label></div>
        <p v-if="meta && !meta.eligibleCourses.length" class="muted">当前没有可新增重修申请的不及格课程，请到重修页面查看已有申请。</p>
        <div class="advisor-preferences"><b>偏好星期（可多选，留空表示不限）</b><div><label v-for="(name, i) in dayLabels" :key="name"><input v-model="weekdays" type="checkbox" :value="i + 1" />{{ name }}</label></div></div>
        <div class="advisor-preferences"><b>尽量避开的节次</b><div><label v-for="p in 12" :key="p"><input v-model="periods" type="checkbox" :value="p" />第{{ p }}节</label></div></div>
        <label for="advisor-question">自然语言时间偏好（可选）</label><textarea id="advisor-question" v-model="question" rows="2" maxlength="200" placeholder="例如：尽量周日上课，避开第1和第2节。请勿填写个人证明或敏感信息。" />
        <label class="advisor-opt-in"><input v-model="useModel" type="checkbox" />使用本地模型理解以上文字；表单勾选优先，未配置或失败时使用表单条件。</label>
        <div class="form-actions"><el-button native-type="submit" type="primary" :loading="busy" :disabled="!meta?.eligibleCourses.length">分析可行方案</el-button></div>
      </fieldset>
    </form>
    <section v-if="result" class="advisor-result" aria-live="polite">
      <div class="panel-title"><h3>本次分析结果</h3><el-tag>{{ modelLabels[result.modelStatus ?? ''] ?? '辅助已暂停' }}</el-tag></div>
      <p>{{ result.notice }}</p>
      <template v-if="result.outcome !== 'DISABLED'">
        <p><b>{{ result.courseName }}</b> · {{ result.term }}</p>
        <p>新增申请：{{ result.canApply ? '当前符合' : '暂不可新增' }}；已有申请选课：{{ result.canSelect ? '待选课' : '暂不可选课' }}。</p>
        <ul v-if="result.eligibilityReasons?.length"><li v-for="reason in result.eligibilityReasons" :key="reason">{{ reason }}</li></ul>
        <p><b>下一步：</b>{{ result.nextStep }} <el-button v-if="result.existingApplication" link type="primary" @click="emit('openApplication', 'RETAKE', result.existingApplication.id)">查看现有申请 #{{ result.existingApplication.id }}</el-button></p>
        <p v-if="result.preferences">本次实际偏好：星期 {{ result.preferences.preferredWeekdays.map(d => dayLabels[d - 1]).join('、') || '不限' }}；避开节次 {{ result.preferences.avoidPeriods.join('、') || '不限' }}。请核对模型理解是否符合本意。</p>
        <p v-if="!result.recommendedClassId" class="form-error">当前没有无冲突且有余量的开放班级，请联系教务确认开班安排。</p>
        <article v-for="c in result.candidates" :key="c.class.id" class="advisor-candidate">
          <div class="panel-title"><h4>{{ c.class.name }}</h4><el-tag :type="c.feasible ? 'success' : 'warning'">{{ c.class.id === result.recommendedClassId ? '优先考虑' : c.feasible ? '可行备选' : '当前不可行' }}</el-tag></div>
          <p>{{ c.class.teacherName }} · {{ c.class.room }} · 余量 {{ c.remainingSeats }}/{{ c.class.capacity }}</p>
          <p v-for="(s, i) in c.class.slots" :key="i">第{{ s.startWeek }}–{{ s.endWeek }}周，{{ dayLabels[s.weekday - 1] }}第{{ s.startPeriod }}–{{ s.endPeriod }}节</p>
          <p>{{ c.explanation }}</p><ul v-if="c.reasons.length"><li v-for="r in c.reasons" :key="r">{{ r }}</li></ul>
          <p v-for="(conflict, i) in c.conflicts" :key="i" class="form-error">{{ conflict.explanation }}</p>
        </article>
        <details><summary>查看判断与排序依据</summary><ul><li v-for="b in result.basis" :key="b">{{ b }}</li></ul><p>规则 v{{ result.ruleVersion }} · {{ result.algorithmVersion }} · {{ result.generatedAt }}</p></details>
      </template>
    </section>
  </section>
</template>
<style scoped>
.retake-advisor { max-width: 1000px; }
fieldset { border: 1px solid var(--el-border-color); border-radius: 10px; padding: 20px; margin-top: 20px; min-width: 0; }
.advisor-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 16px; }
.advisor-fields label { display: grid; gap: 8px; }
select, textarea { width: 100%; padding: 10px; border: 1px solid var(--el-border-color); border-radius: 6px; font: inherit; background: white; color: inherit; box-sizing: border-box; }
.advisor-preferences { margin: 20px 0; }
.advisor-preferences div { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 10px; }
.advisor-preferences label, .advisor-opt-in { display: inline-flex; align-items: center; gap: 6px; }
.advisor-opt-in { margin-top: 12px; font-size: 13px; }
input[type=checkbox] { accent-color: #386451; }
.advisor-result { margin-top: 28px; }
.advisor-candidate { border: 1px solid var(--el-border-color); border-radius: 10px; padding: 18px; margin: 16px 0; }
.advisor-candidate .panel-title { flex-wrap: wrap; gap: 8px; }
h4 { margin: 0; }
details { margin: 24px 0; }
summary { cursor: pointer; }
</style>
