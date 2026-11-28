<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { request } from '../api'
import type { Actor, Page } from '../types'
import { retakeStatusNames } from '../retake-types'
import type { ExamDetail, ResultDetail } from '../outcome-types'
import { examTime } from '../outcome-types'
import ExamArrangementDetail from './ExamArrangementDetail.vue'
import GradeResultDetail from './GradeResultDetail.vue'

const props = defineProps<{ actor: Actor }>()
const emit = defineEmits<{ changed: [] }>()
const tab = ref(props.actor.role === 'TEACHER' ? 'grades' : 'exams')
const status = ref('')
const page = ref(1)
const total = ref(0)
const exams = ref<ExamDetail[]>([])
const results = ref<ResultDetail[]>([])
const busy = ref(false)
const error = ref('')
const exam = ref<ExamDetail | null>(null)
const result = ref<ResultDetail | null>(null)
const drawer = ref(false)
async function refresh() {
  busy.value = true; error.value = ''
  try {
    if (tab.value === 'exams') {
      const data = await request<Page<ExamDetail>>(`/deferral-arrangements?page=${page.value}&size=20${status.value ? `&status=${status.value}` : ''}`)
      exams.value = data.items; total.value = data.total
    } else {
      const filter = tab.value === 'archives' ? 'ARCHIVED' : status.value
      const data = await request<Page<ResultDetail>>(`/retake-results?page=${page.value}&size=20${filter ? `&status=${filter}` : ''}`)
      results.value = data.items; total.value = data.total
    }
  } catch (e) { error.value = e instanceof Error ? e.message : '考试与成绩数据加载失败' }
  finally { busy.value = false }
}
async function switchTab() { status.value = ''; page.value = 1; drawer.value = false; await refresh() }
async function filterChanged() { page.value = 1; await refresh() }
async function openExam(id: number) {
  try { exam.value = await request<ExamDetail>(`/deferral-arrangements/${id}`); result.value = null; drawer.value = true }
  catch (e) { ElMessage.error(e instanceof Error ? e.message : '安排详情加载失败') }
}
async function openResult(id: number) {
  try { result.value = await request<ResultDetail>(`/retake-results/${id}`); exam.value = null; drawer.value = true }
  catch (e) { ElMessage.error(e instanceof Error ? e.message : '成绩详情加载失败') }
}
async function examUpdated(value: ExamDetail) { exam.value = value; await refresh(); emit('changed') }
async function resultUpdated(value: ResultDetail) { result.value = value; await refresh(); emit('changed') }
onMounted(refresh)
</script>
<template>
  <div class="outcome-workspace">
    <section class="outcome-intro"><div><span class="eyebrow">EXAMS & RECORDS</span><h2>安排有序，成绩有据。</h2><p>缓考时间及时通知，重修成绩核对后归档，每一次调整都有记录。</p></div><div class="outcome-flow"><span>教务安排</span><i>→</i><span>教师录分</span><i>→</i><span>确认归档</span></div></section>
    <section class="panel" v-loading="busy"><el-tabs v-model="tab" @tab-change="switchTab"><el-tab-pane label="缓考安排" name="exams" /><el-tab-pane :label="actor.role === 'TEACHER' ? '重修成绩录入' : '重修成绩'" name="grades" /><el-tab-pane label="成绩档案" name="archives" /></el-tabs>
      <div class="panel-title"><div><h3>{{ tab === 'exams' ? '缓考安排清单' : tab === 'archives' ? '已确认的成绩档案' : '重修成绩办理清单' }} <span class="count-label">{{ total }}</span></h3><p class="muted">{{ tab === 'exams' ? '仅显示审核通过的申请，考试时间均为北京时间。' : tab === 'archives' ? '原成绩与重修成绩分别保留，归档快照锁定。' : actor.role === 'STUDENT' ? '正式成绩将在校教务确认归档后公布。' : '教师保存成绩后，由校教务核对当前版本并确认归档。' }}</p></div><div class="table-controls"><el-select v-if="tab !== 'archives'" v-model="status" aria-label="办理状态" placeholder="全部状态" style="width:155px" @change="filterChanged"><el-option label="全部状态" value="" /><template v-if="tab === 'exams'"><el-option label="待安排" value="APPROVED" /><el-option label="已安排" value="SCHEDULED" /></template><template v-else><el-option label="待录入" value="ENROLLED" /><el-option label="待确认归档" value="GRADED" /><el-option label="已归档" value="ARCHIVED" /></template></el-select><el-button :icon="Refresh" @click="refresh">刷新</el-button></div></div>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="load-error" />
      <el-table v-if="tab === 'exams'" :data="exams" empty-text="暂无审核通过的缓考申请" @row-click="(row: ExamDetail) => openExam(row.application.id)"><el-table-column label="课程 / 申请" min-width="170"><template #default="{ row }"><b>{{ row.application.courseName }}</b><p class="muted">#{{ row.application.id }} · {{ row.application.courseCode }}</p></template></el-table-column><el-table-column v-if="actor.role !== 'STUDENT'" label="学生" width="120"><template #default="{ row }">{{ row.application.studentName }}<p class="muted">{{ row.application.studentNumber }}</p></template></el-table-column><el-table-column prop="teacherName" label="任课教师" width="110" /><el-table-column label="缓考时间（北京时间）" min-width="200"><template #default="{ row }"><template v-if="row.arrangement">{{ examTime(row.arrangement.startsAt) }}<p class="muted">至 {{ examTime(row.arrangement.endsAt) }}</p></template><span v-else class="muted">待校教务安排</span></template></el-table-column><el-table-column label="教室" width="110"><template #default="{ row }">{{ row.arrangement?.room ?? '—' }}</template></el-table-column><el-table-column label="状态" width="115"><template #default="{ row }"><el-tag :type="row.arrangement ? 'success' : 'warning'">{{ row.arrangement ? `已安排 v${row.arrangement.version}` : '待安排' }}</el-tag></template></el-table-column><el-table-column label="操作" width="110"><template #default="{ row }"><el-button link type="primary" @click.stop="openExam(row.application.id)">{{ actor.role === 'SCHOOL_ADMIN' ? row.arrangement ? '查看 / 调整' : '安排考试' : '查看安排' }}</el-button></template></el-table-column></el-table>
      <el-table v-else :data="results" empty-text="暂无符合条件的重修成绩记录" @row-click="(row: ResultDetail) => openResult(row.application.id)"><el-table-column label="课程 / 班级" min-width="200"><template #default="{ row }"><b>{{ row.application.courseName }}</b><p class="muted">{{ row.application.className }}</p></template></el-table-column><el-table-column v-if="actor.role !== 'STUDENT'" label="学生" width="120"><template #default="{ row }">{{ row.application.studentName }}<p class="muted">{{ row.application.studentNumber }}</p></template></el-table-column><el-table-column prop="teacherName" label="授课教师" width="110" /><el-table-column label="原成绩" width="90"><template #default="{ row }">{{ row.application.score }}</template></el-table-column><el-table-column label="重修成绩" width="100"><template #default="{ row }"><b :class="{ 'score-failed': row.score !== null && row.score < 60 }">{{ row.score ?? '—' }}</b></template></el-table-column><el-table-column label="状态" min-width="130"><template #default="{ row }"><el-tag :type="row.archive ? 'success' : 'warning'">{{ retakeStatusNames[row.application.status as keyof typeof retakeStatusNames] }}</el-tag><p v-if="row.version" class="muted">v{{ row.version }}{{ row.archive ? ` · 档案 #${row.archive.id}` : '' }}</p></template></el-table-column><el-table-column label="操作" width="115"><template #default="{ row }"><el-button link type="primary" @click.stop="openResult(row.application.id)">{{ actor.role === 'TEACHER' && !row.archive ? '录入 / 更正' : actor.role === 'SCHOOL_ADMIN' && row.application.status === 'GRADED' ? '核对归档' : '查看详情' }}</el-button></template></el-table-column></el-table>
      <div class="pagination"><el-pagination v-model:current-page="page" :page-size="20" :total="total" layout="total, prev, pager, next" @current-change="refresh" /></div>
    </section>
    <el-drawer v-model="drawer" :title="exam ? '缓考安排详情' : '重修成绩详情'" size="min(720px, 100vw)" destroy-on-close><ExamArrangementDetail v-if="exam" :actor="actor" :detail="exam" @updated="examUpdated" @reload="openExam(exam.application.id)" /><GradeResultDetail v-else-if="result" :actor="actor" :detail="result" @updated="resultUpdated" @reload="openResult(result.application.id)" /></el-drawer>
  </div>
</template>
