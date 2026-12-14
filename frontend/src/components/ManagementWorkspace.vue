<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { request } from '../api'
import type { Actor, Page } from '../types'
import { examTime } from '../outcome-types'
import type { AssistantAnswer, AssistanceLog, ReminderEvent, ReminderPage, ReminderRun, WorkerState } from '../management-types'
import RulesPanel from './RulesPanel.vue'
import ValidationAuditPanel from './ValidationAuditPanel.vue'

const RetakeAdvisor = defineAsyncComponent(() => import('./RetakeAdvisor.vue'))

const props = defineProps<{ actor: Actor }>()
const emit = defineEmits<{ changed: []; openApplication: [source: 'DEFERRAL' | 'RETAKE', id: number] }>()
const tab = ref('assistant')
const question = ref('')
const answer = ref<AssistantAnswer | null>(null)
const asking = ref(false)
const questionError = ref('')
const busy = ref(false)
const error = ref('')
const pending = ref<ReminderPage | null>(null)
const pendingPage = ref(1)
const events = ref<ReminderEvent[]>([])
const eventPage = ref(1)
const eventTotal = ref(0)
const lastRun = ref<ReminderRun | null>(null)
const auditTab = ref('runs')
const auditPage = ref(1)
const auditTotal = ref(0)
const runs = ref<ReminderRun[]>([])
const logs = ref<AssistanceLog[]>([])
const worker = ref<WorkerState | null>(null)
const isSchool = computed(() => props.actor.role === 'SCHOOL_ADMIN')
const canStats = computed(() => ['SCHOOL_ADMIN', 'DEPARTMENT_ADMIN'].includes(props.actor.role))
const examples = ['缓考申请需要什么材料？', '重修选课冲突怎么办？', '重修成绩什么时候公布？', '超时提醒依据是什么？']
const outcomes: Record<string, string> = { ANSWERED: '已回答', NO_MATCH: '无足够依据', DISABLED: '辅助暂停', UNAVAILABLE: '暂不可用' }
async function ask(value?: string) {
  if (value) question.value = value
  questionError.value = ''; answer.value = null
  if (question.value.trim().length < 2) { questionError.value = '请填写至少2字的办事问题'; return }
  asking.value = true
  try { answer.value = await request<AssistantAnswer>('/assistance/questions', { method: 'POST', body: JSON.stringify({ question: question.value.trim() }) }) }
  catch (e) { questionError.value = e instanceof Error ? e.message : '辅助暂不可用，请查看办事文档' }
  finally { asking.value = false }
}
async function loadPending() { pending.value = await request<ReminderPage>(`/reminders?page=${pendingPage.value}&size=20`) }
async function loadEvents() { const data = await request<Page<ReminderEvent>>(`/reminder-events?page=${eventPage.value}&size=10`); events.value = data.items; eventTotal.value = data.total }
async function loadAudit() {
  if (auditTab.value === 'runs') { const data = await request<Page<ReminderRun> & { worker: WorkerState }>(`/reminder-runs?page=${auditPage.value}&size=20`); runs.value = data.items; auditTotal.value = data.total; worker.value = data.worker }
  else { const data = await request<Page<AssistanceLog>>(`/assistance/logs?page=${auditPage.value}&size=20`); logs.value = data.items; auditTotal.value = data.total }
}
async function refresh() {
  if (!['assistant', 'reminders', 'audit'].includes(tab.value)) { error.value = ''; return }
  busy.value = true; error.value = ''
  try {
    if (tab.value === 'reminders') await Promise.all([loadPending(), loadEvents()])
    else if (tab.value === 'audit') await loadAudit()
    else await loadPending()
  }
  catch (e) { error.value = e instanceof Error ? e.message : '管理数据加载失败' }
  finally { busy.value = false }
}
async function scan() {
  busy.value = true; error.value = ''
  try { lastRun.value = await request<ReminderRun>('/reminder-runs', { method: 'POST' }); await loadPending(); await loadEvents(); emit('changed'); ElMessage.success(`巡检完成：发送${lastRun.value.sent}条，去重${lastRun.value.suppressed}条`) }
  catch (e) { error.value = e instanceof Error ? e.message : '巡检失败' }
  finally { busy.value = false }
}
async function changeAudit() { auditPage.value = 1; await refresh() }
async function eventChanged() { try { await loadEvents() } catch (e) { error.value = e instanceof Error ? e.message : '发送记录加载失败' } }
onMounted(refresh)
watch(tab, refresh)
</script>
<template>
  <div class="management-workspace">
    <section class="panel"><el-tabs v-model="tab"><el-tab-pane label="办事助手" name="assistant" /><el-tab-pane v-if="actor.role === 'STUDENT'" label="智能选课顾问" name="advisor" /><el-tab-pane label="我的待办提醒" name="reminders" /><el-tab-pane v-if="canStats" label="校验审计" name="validation" /><el-tab-pane v-if="isSchool" label="规则配置" name="rules" /><el-tab-pane v-if="isSchool" label="运行记录" name="audit" /></el-tabs><p v-if="error" class="form-error" role="alert">{{ error }} <el-button link @click="refresh">重新加载</el-button></p>
      <RetakeAdvisor v-if="tab === 'advisor' && actor.role === 'STUDENT'" @open-application="(source, id) => emit('openApplication', source, id)" /><div v-else-if="tab === 'assistant'" class="assistant-layout"><div><h3>办事指南查询</h3><p class="muted">依据本项目演示指南查询。正式制度以学校文件为准。</p><div class="assistant-examples"><button v-for="item in examples" :key="item" :disabled="asking" @click="ask(item)">{{ item }}</button></div><form @submit.prevent="ask()"><label for="assistant-question">办事问题</label><el-input id="assistant-question" v-model="question" type="textarea" :rows="3" maxlength="300" show-word-limit placeholder="例如：成绩归档后还可以更正吗？" /><p v-if="questionError" class="form-error" role="alert">{{ questionError }}</p><div class="form-actions"><el-button native-type="submit" type="primary" :loading="asking">查询指南依据</el-button></div></form>
        <section v-if="answer" class="assistant-answer" aria-live="polite"><el-tag :type="answer.outcome === 'ANSWERED' ? 'success' : 'info'">{{ outcomes[answer.outcome] }}</el-tag><p>{{ answer.answer }}</p><div v-if="answer.citations.length" class="assistant-citations"><h4>回答依据</h4><article v-for="item in answer.citations" :key="item.id"><b>{{ item.id }} · {{ item.title }}</b><span>{{ item.section }}</span><small>{{ item.source }} · {{ item.version }}</small></article></div><small>{{ answer.notice }}<template v-if="answer.ruleVersion"> 当前规则 v{{ answer.ruleVersion }}。</template></small></section></div>
        <aside class="management-guide"><h3>当前职责待办</h3><strong>{{ pending?.total ?? '—' }} <small>项超过演示阈值</small></strong><p>查看待办节点、等待时长与提醒依据。</p><el-button plain @click="tab = 'reminders'">查看我的待办</el-button></aside></div>
      <div v-else-if="tab === 'reminders'" v-loading="busy"><div class="panel-title"><div><h3>按职责分配的超时待办 <span class="count-label">{{ pending?.total ?? 0 }}</span></h3><p class="muted">{{ pending?.basis }} 当前规则 v{{ pending?.ruleVersion }} · {{ pending?.enabled ? '提醒启用' : '提醒暂停，仅供查询' }}</p></div><div class="table-controls"><el-button :icon="Refresh" @click="refresh">刷新</el-button><el-button v-if="isSchool" type="primary" :disabled="busy" @click="scan">执行巡检并发送提醒</el-button></div></div><el-alert v-if="lastRun" :title="`最近手动巡检：超阈值接收待办${lastRun.examined}项，发送${lastRun.sent}条，重复抑制${lastRun.suppressed}条${lastRun.enabled ? '' : '（提醒已暂停）'}`" type="success" :closable="false" show-icon />
        <el-table :data="pending?.items ?? []" empty-text="当前没有分配给你的超阈值待办"><el-table-column label="申请" min-width="160"><template #default="{ row }">{{ row.source === 'DEFERRAL' ? '缓考' : '重修' }} #{{ row.applicationId }}<p class="muted">{{ row.courseName }} · {{ row.studentName }}</p></template></el-table-column><el-table-column label="预警级别" width="155"><template #default="{ row }"><el-tag :type="row.warningLevel === 3 ? 'danger' : row.warningLevel === 2 ? 'warning' : 'info'">{{ ['', '一级提醒', '二级预警', '三级严重'][row.warningLevel] }}</el-tag><p v-if="row.isEscalated" class="muted">升级抄送</p></template></el-table-column><el-table-column prop="stageLabel" label="待办节点" width="130" /><el-table-column label="已等待 / 阈值" width="170"><template #default="{ row }">{{ row.ageHours }} / {{ row.thresholdHours }} 小时</template></el-table-column><el-table-column label="节点开始（北京时间）" width="185"><template #default="{ row }">{{ examTime(row.stageStartedAt) }}</template></el-table-column><el-table-column label="下一步" width="115"><template #default="{ row }"><el-button link type="primary" @click="emit('openApplication', row.source, row.applicationId)">核对并处理</el-button></template></el-table-column></el-table><div class="pagination"><el-pagination v-model:current-page="pendingPage" :page-size="20" :total="pending?.total ?? 0" layout="total, prev, pager, next" @current-change="refresh" /></div>
        <h3 class="timeline-title">发送证据{{ isSchool ? '（全校）' : '（本人）' }}</h3><el-table :data="events" empty-text="暂无提醒发送记录"><el-table-column label="申请" width="140"><template #default="{ row }">{{ row.source === 'DEFERRAL' ? '缓考' : '重修' }} #{{ row.applicationId }}</template></el-table-column><el-table-column label="级别 / 路由" width="150"><template #default="{ row }">{{ row.warningLevel }}级 · {{ row.isEscalated ? '升级抄送' : '责任人' }}</template></el-table-column><el-table-column prop="recipientName" label="接收人" width="120" /><el-table-column label="等待 / 阈值" min-width="150"><template #default="{ row }">{{ row.ageHours }} / {{ row.thresholdHours }} 小时</template></el-table-column><el-table-column label="规则版本" width="110"><template #default="{ row }">v{{ row.ruleVersion }}</template></el-table-column><el-table-column label="发送时间（北京时间）" width="190"><template #default="{ row }">{{ examTime(row.createdAt) }}</template></el-table-column></el-table><div class="pagination"><el-pagination v-model:current-page="eventPage" :page-size="10" :total="eventTotal" layout="total, prev, pager, next" @current-change="eventChanged" /></div></div>
      <ValidationAuditPanel v-else-if="tab === 'validation' && canStats" />
      <RulesPanel v-else-if="tab === 'rules' && isSchool" />
      <div v-else-if="tab === 'audit' && isSchool" v-loading="busy"><div class="panel-title"><el-radio-group v-model="auditTab" @change="changeAudit"><el-radio-button value="runs">提醒巡检</el-radio-button><el-radio-button value="assistance">辅助运行</el-radio-button></el-radio-group><el-button :icon="Refresh" @click="refresh">刷新记录</el-button></div><template v-if="auditTab === 'runs'"><el-alert v-if="worker" :title="`自动巡检${worker.running ? '运行中' : '未启用'}${worker.intervalSeconds ? ` · 周期${worker.intervalSeconds}秒` : ''}；最近成功：${worker.lastSuccess ? examTime(worker.lastSuccess) : '暂无'}`" :type="worker.lastError ? 'warning' : 'info'" :closable="false" show-icon /><p v-if="worker?.lastError" class="form-error">{{ worker.lastError }}</p><el-table :data="runs" empty-text="暂无巡检记录"><el-table-column prop="id" label="编号" width="85" /><el-table-column label="触发方式" width="110"><template #default="{ row }">{{ row.trigger === 'AUTO' ? '自动' : '手动' }}</template></el-table-column><el-table-column label="规则" width="90"><template #default="{ row }">v{{ row.ruleVersion }}</template></el-table-column><el-table-column prop="examined" label="超阈值接收待办" width="150" /><el-table-column prop="sent" label="发送" width="85" /><el-table-column prop="suppressed" label="重复抑制" width="110" /><el-table-column label="时间（北京时间）" min-width="185"><template #default="{ row }">{{ examTime(row.createdAt) }}</template></el-table-column></el-table></template><template v-else><p class="muted">只记录主题、结果、版本和操作账号ID，不保存原问题、回答或证明内容。</p><el-table :data="logs" empty-text="暂无辅助运行记录"><el-table-column prop="actorId" label="账号ID" width="90" /><el-table-column prop="topic" label="主题" min-width="130" /><el-table-column label="结果" width="130"><template #default="{ row }">{{ outcomes[row.outcome] ?? row.outcome }}</template></el-table-column><el-table-column prop="knowledgeVersion" label="知识版本" min-width="200" /><el-table-column label="规则" width="85"><template #default="{ row }">{{ row.ruleVersion ? `v${row.ruleVersion}` : '—' }}</template></el-table-column><el-table-column label="时间（北京时间）" min-width="185"><template #default="{ row }">{{ examTime(row.createdAt) }}</template></el-table-column></el-table></template><div class="pagination"><el-pagination v-model:current-page="auditPage" :page-size="20" :total="auditTotal" layout="total, prev, pager, next" @current-change="refresh" /></div></div>
    </section>
  </div>
</template>
