<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { request } from '../api'
import type { Page } from '../types'
import type { NumericRule, Rules, RuleView, RuleRevision } from '../management-types'
import { beijingInput, examTime } from '../outcome-types'

const current = ref<RuleView | null>(null)
const form = ref<Rules | null>(null)
const opens = ref('')
const closes = ref('')
const reason = ref('')
const error = ref('')
const busy = ref(false)
const revisions = ref<RuleRevision[]>([])
const page = ref(1)
const total = ref(0)
const fields: { key: NumericRule; label: string; min: number; max: number; unit: string }[] = [
  { key: 'deferralAdvanceHours', label: '缓考须提前申请', min: 0, max: 720, unit: '小时' },
  { key: 'reviewTimeoutHours', label: '待审核提醒', min: 1, max: 8760, unit: '小时' },
  { key: 'arrangementTimeoutHours', label: '待缓考安排提醒', min: 1, max: 8760, unit: '小时' },
  { key: 'selectionTimeoutHours', label: '待重修选课提醒', min: 1, max: 8760, unit: '小时' },
  { key: 'gradeTimeoutDays', label: '选课后待录分提醒', min: 1, max: 365, unit: '天' },
  { key: 'archiveTimeoutHours', label: '待成绩归档提醒', min: 1, max: 8760, unit: '小时' },
  { key: 'warningMultiplier', label: '二级预警阈值倍数', min: 2, max: 24, unit: '倍' },
  { key: 'criticalMultiplier', label: '三级严重阈值倍数', min: 3, max: 48, unit: '倍' },
  { key: 'reminderRepeatHours', label: '同节点重复提醒间隔', min: 1, max: 168, unit: '小时' },
]
async function history() { const data = await request<Page<RuleRevision>>(`/rules/history?page=${page.value}&size=10`); revisions.value = data.items; total.value = data.total }
function adopt(value: RuleView) { current.value = value; form.value = structuredClone(value.rules); opens.value = value.rules.retakeOpensAt ? beijingInput(value.rules.retakeOpensAt) : ''; closes.value = value.rules.retakeClosesAt ? beijingInput(value.rules.retakeClosesAt) : ''; reason.value = '' }
async function load() {
  busy.value = true; error.value = ''
  try { adopt(await request<RuleView>('/rules')); await history() }
  catch (e) { error.value = e instanceof Error ? e.message : '规则加载失败' }
  finally { busy.value = false }
}
function serializeWindow(value: string, previous: string | null) { return !value ? null : previous && value === beijingInput(previous) ? previous : new Date(`${value}+08:00`).toISOString() }
async function save() {
  if (!form.value || !current.value) return
  error.value = ''
  if (reason.value.trim().length < 2 || Boolean(opens.value) !== Boolean(closes.value)) { error.value = '修改原因至少2字，重修窗口须同时填写起止时间或同时留空'; return }
  const rules = { ...form.value, retakeOpensAt: serializeWindow(opens.value, current.value.rules.retakeOpensAt), retakeClosesAt: serializeWindow(closes.value, current.value.rules.retakeClosesAt) }
  busy.value = true
  try { adopt(await request<RuleView>('/rules', { method: 'PUT', body: JSON.stringify({ expectedVersion: current.value.version, rules, reason: reason.value.trim() }) })); page.value = 1; await history(); ElMessage.success('规则新版本已生效，修改依据已记录') }
  catch (e) { error.value = e instanceof Error ? e.message : '规则保存失败' }
  finally { busy.value = false }
}
async function changePage() { try { await history() } catch (e) { error.value = e instanceof Error ? e.message : '历史加载失败' } }
onMounted(load)
</script>
<template>
  <div v-loading="busy"><el-alert title="以下为演示规则。修改影响后续申请和巡检，不回改历史审核与成绩。身份、资格、权限和归档锁定始终生效。" type="info" show-icon :closable="false" />
    <div v-if="current" class="management-rule-meta"><b>当前版本 v{{ current.version }}</b><span>{{ current.operatorName }} · {{ examTime(current.updatedAt) }}</span><el-button @click="load">重新加载</el-button></div>
    <form v-if="form" class="management-rule-form" @submit.prevent="save"><section><h3>申请期限</h3><p class="muted">缓考按原考试时间提前计算；重修窗口留空表示未限定，开始包含、结束不包含。</p><div class="management-fields"><div><label for="rule-deferralAdvanceHours">缓考须提前申请（小时）</label><input id="rule-deferralAdvanceHours" v-model.number="form.deferralAdvanceHours" type="number" min="0" max="720" step="1" required /></div><div><label for="rule-open">重修开始（北京时间）</label><input id="rule-open" v-model="opens" type="datetime-local" /></div><div><label for="rule-close">重修结束（北京时间）</label><input id="rule-close" v-model="closes" type="datetime-local" /></div></div></section>
      <section><h3>提醒阈值</h3><p class="muted">从当前节点更新时间起算；录分提醒从选课起算，尚未对接学校真实考试截止日。达到二级时抄送本院系教务，三级再抄送校教务；三级倍数须大于二级，升级不受重复间隔抑制。</p><div class="management-fields"><div v-for="field in fields.slice(1)" :key="field.key"><label :for="`rule-${field.key}`">{{ field.label }}（{{ field.unit }}）</label><input :id="`rule-${field.key}`" v-model.number="form[field.key]" type="number" :min="field.min" :max="field.max" step="1" required /></div></div></section>
      <section class="management-switches"><div><b>站内超时提醒</b><p class="muted">关闭后保留待办查询，暂停自动和手动发送。</p><el-switch v-model="form.remindersEnabled" aria-label="站内超时提醒" active-text="启用" inactive-text="暂停" /></div><div><b>本地知识辅助</b><p class="muted">关闭只影响问答，基础申请与审核继续使用。</p><el-switch v-model="form.assistanceEnabled" aria-label="本地知识辅助" active-text="启用" inactive-text="暂停" /></div></section>
      <label for="rule-reason">规则修改原因</label><el-input id="rule-reason" v-model="reason" type="textarea" :rows="2" maxlength="500" show-word-limit placeholder="说明演示制度、调整依据及影响" /><p v-if="error" class="form-error" role="alert">{{ error }}</p><div class="form-actions"><el-button native-type="submit" type="primary" :loading="busy">保存并发布新版本</el-button></div></form><p v-else-if="error" class="form-error" role="alert">{{ error }}</p>
    <h3 class="timeline-title">规则版本历史</h3><el-table :data="revisions" empty-text="暂无规则历史"><el-table-column type="expand"><template #default="{ row }"><div class="management-snapshot"><p v-for="field in fields" :key="field.key">{{ field.label }}：{{ row.rules[field.key] ?? (field.key === 'warningMultiplier' ? 2 : field.key === 'criticalMultiplier' ? 3 : '—') }} {{ field.unit }}</p><p>重修窗口：{{ row.rules.retakeOpensAt ? `${examTime(row.rules.retakeOpensAt)} 至 ${examTime(row.rules.retakeClosesAt)}` : '未限定' }}</p><p>提醒：{{ row.rules.remindersEnabled ? '启用' : '暂停' }} · 辅助：{{ row.rules.assistanceEnabled ? '启用' : '暂停' }}</p></div></template></el-table-column><el-table-column prop="version" label="版本" width="85" /><el-table-column prop="operatorName" label="修改人" width="125" /><el-table-column prop="reason" label="修改原因" min-width="220" /><el-table-column label="时间（北京时间）" width="180"><template #default="{ row }">{{ examTime(row.createdAt) }}</template></el-table-column></el-table><div class="pagination"><el-pagination v-model:current-page="page" :page-size="10" :total="total" layout="total, prev, pager, next" @current-change="changePage" /></div>
  </div>
</template>
