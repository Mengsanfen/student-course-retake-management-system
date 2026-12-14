<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { request } from '../api'
import type { Actor } from '../types'
import type { StatisticsMeta, StatisticsReport } from '../management-types'
import { examTime } from '../outcome-types'
import DetailReports from './DetailReports.vue'
import ReportDownload from './ReportDownload.vue'
const props = defineProps<{ actor: Actor }>()
const emit = defineEmits<{ openRoster: [] }>()
const section = ref<'summary' | 'rates'>('summary')
const meta = ref<StatisticsMeta>({ departments: [], courses: [], terms: [] })
const report = ref<StatisticsReport | null>(null)
const department = ref<number>()
const course = ref<number>()
const term = ref('')
const dimension = ref('department')
const from = ref('')
const to = ref('')
const appliedQuery = ref('')
const busy = ref(false)
const error = ref('')
const maxBand = computed(() => Math.max(1, ...(report.value?.scoreBands.map(b => b.count) ?? [])))
function query() { const params = new URLSearchParams({ dimension: dimension.value }); if (department.value) params.set('departmentId', String(department.value)); if (course.value) params.set('courseId', String(course.value)); if (term.value) params.set('term', term.value); if (from.value) params.set('createdFrom', `${from.value}T00:00:00+08:00`); if (to.value) { const end = new Date(`${to.value}T00:00:00+08:00`); end.setTime(end.getTime() + 86400000); params.set('createdTo', end.toISOString()) }; return params.toString() }
async function load() { busy.value = true; error.value = ''; try { const params = query(); report.value = await request<StatisticsReport>(`/statistics?${params}`); appliedQuery.value = params } catch (e) { report.value = null; error.value = e instanceof Error ? e.message : '统计加载失败' } finally { busy.value = false } }
onMounted(async () => { try { meta.value = await request<StatisticsMeta>('/statistics/meta'); if (props.actor.role === 'DEPARTMENT_ADMIN') department.value = props.actor.departmentId; await load() } catch (e) { error.value = e instanceof Error ? e.message : '统计筛选加载失败' } })
</script>
<template>
  <div class="report-navigation">
    <el-radio-group v-model="section" aria-label="学情统计类型">
      <el-radio-button value="summary">申请与成绩</el-radio-button>
      <el-radio-button value="rates">修读率与课程标记</el-radio-button>
    </el-radio-group>
    <el-button type="primary" plain @click="emit('openRoster')">查看逐人名单</el-button>
  </div>
  <template v-if="section === 'rates'">
    <DetailReports :actor="actor" :meta="meta" mode="rates" />
  </template>
  <template v-else>
  <div v-loading="busy"><form class="statistics-filters" @submit.prevent="load"><div><label for="stats-department">学生院系</label><el-select id="stats-department" v-model="department" :disabled="actor.role === 'DEPARTMENT_ADMIN'" clearable placeholder="全校"><el-option v-for="item in meta.departments" :key="item.id" :value="item.id" :label="item.name" /></el-select></div><div><label for="stats-course">课程</label><el-select id="stats-course" v-model="course" clearable placeholder="全部课程"><el-option v-for="item in meta.courses" :key="item.id" :value="item.id" :label="`${item.code} · ${item.name}`" /></el-select></div><div><label for="stats-term">学期</label><el-select id="stats-term" v-model="term" clearable placeholder="全部学期"><el-option v-for="item in meta.terms" :key="item" :value="item" :label="item" /></el-select></div><div><label for="stats-dimension">分组维度</label><el-select id="stats-dimension" v-model="dimension"><el-option label="院系" value="department" /><el-option label="课程" value="course" /><el-option label="学期" value="term" /></el-select></div><div><label for="stats-from">申请提交开始日（北京时间）</label><input id="stats-from" v-model="from" type="date" /></div><div><label for="stats-to">申请提交结束日（含当天）</label><input id="stats-to" v-model="to" type="date" /></div><el-button native-type="submit" type="primary">应用筛选</el-button></form><p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <template v-if="report"><div class="management-rule-meta"><b>已加载范围：{{ report.scope }}</b><span>{{ examTime(report.generatedAt) }} 生成</span><ReportDownload :path="'/statistics/export?' + appliedQuery" filename="retake-statistics.csv" label="导出 CSV" /><ReportDownload :path="'/statistics/export.xlsx?' + appliedQuery" filename="retake-statistics.xlsx" label="导出 XLSX" /></div><section class="management-brief"><span class="eyebrow">统计简报 · 本地模板</span><p>{{ report.summary }}</p><small>数值来自同一统计结果，无外部模型生成。</small></section>
      <div class="management-metrics"><section><span>缓考申请</span><strong>{{ report.total.deferrals }}</strong><small>通过 {{ report.total.deferralsApproved }} 份</small></section><section><span>重修申请</span><strong>{{ report.total.retakes }}</strong><small>已选课 {{ report.total.retakesEnrolled }} 份</small></section><section><span>待审核</span><strong>{{ report.total.pendingReview }}</strong><small>申请记录数</small></section><section><span>已归档重修成绩</span><strong>{{ report.total.archived }}</strong><small>及格 {{ report.total.passed }} 份</small></section><section><span>归档通过率</span><strong>{{ report.total.passRate !== null ? `${report.total.passRate}%` : '—' }}</strong><small>分母 {{ report.total.archived }} 份归档</small></section><section><span>归档均分</span><strong>{{ report.total.averageScore ?? '—' }}</strong><small>不含待确认分数</small></section></div>
      <h3 class="timeline-title">分组明细</h3><el-table class="report-wide" :data="report.groups" empty-text="当前筛选暂无申请记录"><el-table-column prop="label" label="分组" min-width="220" /><el-table-column prop="deferrals" label="缓考" width="80" /><el-table-column prop="retakes" label="重修" width="80" /><el-table-column prop="pendingReview" label="待审核" width="90" /><el-table-column prop="archived" label="归档" width="80" /><el-table-column label="通过率 / 归档分母" width="180"><template #default="{ row }">{{ row.passRate !== null ? `${row.passRate}%` : '—' }} / {{ row.archived }}</template></el-table-column><el-table-column label="归档均分" width="110"><template #default="{ row }">{{ row.averageScore ?? '—' }}</template></el-table-column></el-table>
      <ul v-if="report.groups.length" class="report-narrow" aria-label="申请统计分组">
        <li v-for="group in report.groups" :key="group.key" class="report-card">
          <strong>{{ group.label }}</strong>
          <span class="report-secondary">缓考 {{ group.deferrals }} · 重修 {{ group.retakes }} · 待审 {{ group.pendingReview }}</span>
          <span class="report-secondary">归档 {{ group.archived }} · 及格率 {{ group.passRate === null ? '—' : `${group.passRate}%` }} · 均分 {{ group.averageScore ?? '—' }}</span>
        </li>
      </ul>
      <p v-else class="report-narrow report-empty">当前筛选暂无申请记录</p>
      <section class="statistics-distribution"><h3>归档成绩分布 · {{ report.total.archived }} 份</h3><div v-for="band in report.scoreBands" :key="band.label"><span>{{ band.label }} 分</span><div class="statistics-track"><i :style="{ width: `${band.count / maxBand * 100}%` }"></i></div><b>{{ band.count }}</b></div></section><section class="management-basis"><h3>统计口径</h3><ul><li v-for="item in report.basis" :key="item">{{ item }}</li></ul><p>CSV和XLSX使用已加载筛选参数；XLSX含统计汇总、成绩分布与筛选口径，均为静态快照。导出时重新查询，若期间业务有变化，数值以导出时为准。</p></section>
    </template>
  </div>
  </template>
</template>
