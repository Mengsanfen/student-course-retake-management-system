<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { request } from '../api'
import type { Actor, Page } from '../types'
import type { StatisticsMeta } from '../management-types'
import { examTime } from '../outcome-types'
import ReportDownload from './ReportDownload.vue'

const props = defineProps<{ actor: Actor; meta?: StatisticsMeta; mode: 'roster' | 'rates' }>()
const ownMeta = ref<StatisticsMeta>({ departments: [], courses: [], terms: [] })
const meta = computed(() => props.meta ?? ownMeta.value)
const metaError = ref('')
interface RosterRow { source: string; id: number; status: string; studentNumber: string; studentName: string; department: string; course: string; originalTerm: string; term: string; className: string | null; archivedScore: number | null; examStartsAt: string | null }
interface Rate { populationUnits: number; uniqueStudents: number; deferralUnits: number; retakeUnits: number; deferralRate: number | null; retakeRate: number | null }
interface ReportBasis { scope: string; generatedAt: string; basis: string[] }
interface RateGroup extends Rate { key: string; label: string }
type CourseFlag = 'HIGH' | 'LOW_SAMPLE' | 'NORMAL'
interface RateReport extends ReportBasis {
  total: Rate
  groups: RateGroup[]
  courseFlags: (RateGroup & { flag: CourseFlag })[]
  retakeFlagRule: { thresholdPercent: number; minimumUnits: number }
}
const department = ref(''), course = ref(''), term = ref(''), source = ref(''), status = ref(''), from = ref(''), to = ref('')
const className = ref(''), studentNumber = ref('')
const loadedSearch = ref<{ studentNumber: string; className: string }>({ studentNumber: '', className: '' })
const rateDepartment = ref(''), rateCourse = ref(''), originalTerm = ref(''), dimension = ref('department')
const roster = ref<(Page<RosterRow> & ReportBasis) | null>(null)
const rates = ref<RateReport | null>(null)
const rosterQuery = ref(''), ratesQuery = ref(''), page = ref(1)
const busy = ref(false), error = ref('')
const statuses: Record<string, string> = { TEACHER_REVIEW: '待教师审核', DEPARTMENT_REVIEW: '待院系审核', SCHOOL_REVIEW: '待校教务审核', APPROVED: '已通过', REJECTED: '已驳回', SCHEDULED: '已安排缓考', ENROLLED: '已选课', GRADED: '待归档', ARCHIVED: '已归档' }
const flagNames: Record<CourseFlag, string> = { HIGH: '高重修率', LOW_SAMPLE: '样本不足', NORMAL: '未达阈值' }
const percent = (value: number | null) => value === null ? '—' : `${value}%`
function parameters(values: Record<string, string>) { const q = new URLSearchParams(); for (const [k, v] of Object.entries(values)) if (v) q.set(k, v); return q }
async function loadRoster(newFilter = true) {
  busy.value = true; error.value = ''
  try {
    let q = rosterQuery.value
    if (newFilter) {
      const values = parameters({ departmentId: department.value, courseId: course.value, term: term.value, source: source.value, status: status.value, className: className.value.trim(), studentNumber: studentNumber.value.trim() })
      if (from.value) values.set('createdFrom', `${from.value}T00:00:00+08:00`)
      if (to.value) { const end = new Date(`${to.value}T00:00:00+08:00`); end.setTime(end.getTime() + 86400000); values.set('createdTo', end.toISOString()) }
      q = values.toString(); page.value = 1
    }
    const data = await request<Page<RosterRow> & ReportBasis>(`/statistics/roster?${q}&page=${page.value}&size=20`)
    roster.value = data; rosterQuery.value = q
    const applied = new URLSearchParams(q)
    loadedSearch.value = { studentNumber: applied.get('studentNumber') ?? '', className: applied.get('className') ?? '' }
  } catch (e) { roster.value = null; error.value = e instanceof Error ? e.message : '名单加载失败' }
  finally { busy.value = false }
}
async function loadRates() {
  busy.value = true; error.value = ''
  try { const q = parameters({ departmentId: rateDepartment.value, courseId: rateCourse.value, originalTerm: originalTerm.value, dimension: dimension.value }).toString(); rates.value = await request(`/statistics/rates?${q}`); ratesQuery.value = q }
  catch (e) { rates.value = null; error.value = e instanceof Error ? e.message : '修读率加载失败' }
  finally { busy.value = false }
}
function resetRoster() {
  department.value = ''; course.value = ''; term.value = ''; source.value = ''; status.value = ''
  className.value = ''; studentNumber.value = ''; from.value = ''; to.value = ''
  void loadRoster()
}
onMounted(() => {
  if (!props.meta) {
    void request<StatisticsMeta>('/statistics/meta').then(data => { ownMeta.value = data }).catch((e: unknown) => {
      metaError.value = e instanceof Error ? e.message : '筛选选项加载失败'
    })
  }
  void (props.mode === 'roster' ? loadRoster() : loadRates())
})
</script>
<template>
  <section class="detail-reports" v-loading="busy">
    <h3>{{ mode === 'roster' ? '缓考与重修逐人名单' : '缓考率与重修率' }}</h3>
    <p v-if="metaError" class="form-error" role="alert">{{ metaError }}</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <template v-if="mode === 'roster'">
      <form @submit.prevent="loadRoster()" class="management-rule-form">
        <div class="management-fields">
          <label for="report-student-number">学号<input id="report-student-number" v-model="studentNumber" type="search" maxlength="50" placeholder="输入完整学号" /></label>
          <label for="report-class-name">重修班级名称<input id="report-class-name" v-model="className" type="search" maxlength="80" placeholder="例如：周六班" /></label>
          <label v-if="actor.role === 'SCHOOL_ADMIN'" for="report-department">名单院系<select id="report-department" v-model="department"><option value="">全校</option><option v-for="d in meta.departments" :key="d.id" :value="String(d.id)">{{ d.name }}</option></select></label>
          <label for="report-course">名单课程<select id="report-course" v-model="course"><option value="">全部课程</option><option v-for="c in meta.courses" :key="c.id" :value="String(c.id)">{{ c.code }} · {{ c.name }}</option></select></label>
          <label for="report-term">名单办理学期<select id="report-term" v-model="term"><option value="">全部学期</option><option v-for="t in meta.terms" :key="t">{{ t }}</option></select></label>
          <label for="report-source">名单类别<select id="report-source" v-model="source"><option value="">全部</option><option value="DEFERRAL">缓考</option><option value="RETAKE">重修</option></select></label>
          <label for="report-status">名单状态<select id="report-status" v-model="status"><option value="">全部状态</option><option v-for="(label, key) in statuses" :key="key" :value="key">{{ label }}</option></select></label>
          <label for="report-from">名单提交开始日<input id="report-from" v-model="from" type="date" /></label><label for="report-to">名单提交结束日（含）<input id="report-to" v-model="to" type="date" /></label>
        </div>
        <p v-if="className.trim()" class="muted report-filter-note">按班级筛选仅返回已选课的重修申请。</p>
        <div class="report-actions"><el-button native-type="submit" type="primary" :loading="busy">查询名单</el-button><el-button :disabled="busy" @click="resetRoster">重置筛选</el-button></div>
      </form>
      <template v-if="roster">
        <div class="report-result">
          <div aria-live="polite">
            <strong>{{ roster.scope }} · {{ roster.total }} 行</strong>
            <p v-if="loadedSearch.studentNumber || loadedSearch.className" class="muted">
              {{ [loadedSearch.studentNumber && `学号 ${loadedSearch.studentNumber}`, loadedSearch.className && `班级包含「${loadedSearch.className}」`].filter(Boolean).join(' · ') }}
            </p>
          </div>
          <ReportDownload :path="'/statistics/roster.xlsx?' + rosterQuery" filename="individual-roster.xlsx" label="导出当前名单 XLSX" />
        </div>
        <el-table class="report-wide" :data="roster.items" empty-text="当前筛选无申请">
          <el-table-column label="学生" min-width="140"><template #default="{ row }"><b>{{ row.studentName }}</b><span class="report-secondary">{{ row.studentNumber }}</span></template></el-table-column>
          <el-table-column label="课程 / 班级" min-width="164"><template #default="{ row }">{{ row.course }}<span v-if="row.className" class="report-secondary">{{ row.className }}</span></template></el-table-column>
          <el-table-column label="申请 / 状态" min-width="122"><template #default="{ row }">{{ statuses[row.status] }}<span class="report-secondary">{{ row.source === 'DEFERRAL' ? '缓考' : '重修' }} #{{ row.id }}</span></template></el-table-column>
          <el-table-column label="学期" min-width="182"><template #default="{ row }">{{ row.term }}<span v-if="row.originalTerm !== row.term" class="report-secondary">原修读 {{ row.originalTerm }}</span></template></el-table-column>
          <el-table-column label="归档分数" min-width="90"><template #default="{ row }">{{ row.archivedScore ?? '—' }}</template></el-table-column>
        </el-table>
        <ul v-if="roster.items.length" class="report-narrow" aria-label="逐人名单">
          <li v-for="row in roster.items" :key="`${row.source}-${row.id}`" class="report-card">
            <div class="report-card-head"><div><strong>{{ row.studentName }}</strong><span class="report-secondary">{{ row.studentNumber }}</span></div><el-tag size="small">{{ statuses[row.status] }}</el-tag></div>
            <p>{{ row.course }}<span v-if="row.className" class="report-secondary">{{ row.className }}</span></p>
            <p class="report-secondary">{{ row.source === 'DEFERRAL' ? '缓考' : '重修' }} #{{ row.id }} · {{ row.term }}</p>
            <details><summary>学期与成绩</summary><dl><dt>原修读学期</dt><dd>{{ row.originalTerm }}</dd><dt>办理学期</dt><dd>{{ row.term }}</dd><dt>归档分数</dt><dd>{{ row.archivedScore ?? '—' }}</dd></dl></details>
          </li>
        </ul>
        <p v-else class="report-narrow report-empty">当前筛选无申请</p>
        <el-pagination v-if="roster.total > 20" v-model:current-page="page" :page-size="20" :pager-count="5" :total="roster.total" layout="prev, pager, next" @current-change="loadRoster(false)" />
        <ul class="management-basis"><li v-for="b in roster.basis" :key="b">{{ b }}</li><li>导出全部匹配行，最多10000条；使用已加载筛选，导出时重新查询。</li></ul>
      </template>
    </template>
    <template v-else>
      <p class="muted">按学生、课程和原修读学期去重统计，筛选范围独立于申请记录和逐人名单。</p>
      <form @submit.prevent="loadRates" class="management-rule-form"><div class="management-fields">
        <label for="report-rateDepartment">修读率院系<select id="report-rateDepartment" v-model="rateDepartment" :disabled="actor.role === 'DEPARTMENT_ADMIN'"><option value="">{{ actor.role === 'DEPARTMENT_ADMIN' ? actor.departmentName : '全校' }}</option><option v-for="d in meta.departments" :key="d.id" :value="String(d.id)">{{ d.name }}</option></select></label>
        <label for="report-rateCourse">修读率课程<select id="report-rateCourse" v-model="rateCourse"><option value="">全部课程</option><option v-for="c in meta.courses" :key="c.id" :value="String(c.id)">{{ c.code }} · {{ c.name }}</option></select></label>
        <label for="report-originalTerm">原修读学期<select id="report-originalTerm" v-model="originalTerm"><option value="">全部原学期</option><option v-for="t in meta.terms" :key="t">{{ t }}</option></select></label>
        <label for="report-dimension">修读率分组<select id="report-dimension" v-model="dimension"><option value="department">院系</option><option value="course">课程</option><option value="term">原修读学期</option></select></label>
      </div><el-button native-type="submit" type="primary">加载缓考率与重修率</el-button></form>
      <template v-if="rates"><div class="panel-title"><p>{{ rates.scope }} · {{ examTime(rates.generatedAt) }}</p><ReportDownload :path="'/statistics/rates.xlsx?' + ratesQuery" filename="population-rates.xlsx" label="导出修读率 XLSX" /></div>
        <div class="management-metrics"><section><span>修读单元（分母）</span><strong>{{ rates.total.populationUnits }}</strong><small>去重学生 {{ rates.total.uniqueStudents }} 人</small></section><section><span>缓考率</span><strong>{{ rates.total.deferralRate === null ? '—' : `${rates.total.deferralRate}%` }}</strong><small>{{ rates.total.deferralUnits }} / {{ rates.total.populationUnits }} 修读单元</small></section><section><span>重修率</span><strong>{{ rates.total.retakeRate === null ? '—' : `${rates.total.retakeRate}%` }}</strong><small>{{ rates.total.retakeUnits }} / {{ rates.total.populationUnits }} 修读单元</small></section></div>
        <details class="report-groups"><summary>查看分组明细</summary>
          <ul v-if="rates.groups.length" class="report-course-list">
            <li v-for="group in rates.groups" :key="group.key" class="report-card">
              <strong>{{ group.label }}</strong><span class="report-secondary">缓考 {{ group.deferralUnits }}/{{ group.populationUnits }} · {{ percent(group.deferralRate) }} ｜ 重修 {{ group.retakeUnits }}/{{ group.populationUnits }} · {{ percent(group.retakeRate) }}</span>
            </li>
          </ul>
          <p v-else class="report-empty">当前范围无修读记录</p>
        </details>
        <section class="report-flags" aria-labelledby="retake-flags-title">
          <h4 id="retake-flags-title">课程重修率标记</h4>
          <p class="muted">演示规则：至少 {{ rates.retakeFlagRule.minimumUnits }} 个修读单元，且重修率达到 {{ rates.retakeFlagRule.thresholdPercent }}% 时标记。高重修率课程优先显示。</p>
          <p v-if="rates.courseFlags.length && !rates.courseFlags.some(c => c.flag === 'HIGH')" class="report-empty">当前范围无达到标记条件的课程。</p>
          <ul v-if="rates.courseFlags.length" class="report-course-list">
            <li v-for="item in rates.courseFlags" :key="item.key" class="report-card" :class="{ 'report-card-high': item.flag === 'HIGH' }">
              <div class="report-card-head"><strong>{{ item.label }}</strong><el-tag size="small" :type="item.flag === 'HIGH' ? 'warning' : 'info'">{{ flagNames[item.flag] }}</el-tag></div>
              <span class="report-secondary">重修 {{ item.retakeUnits }}/{{ item.populationUnits }} 个修读单元 · {{ percent(item.retakeRate) }}</span>
            </li>
          </ul>
          <p v-else class="report-empty">当前范围无课程修读记录。</p>
        </section>
        <ul class="management-basis"><li v-for="b in rates.basis" :key="b">{{ b }}</li></ul>
      </template>
    </template>
  </section>
</template>
