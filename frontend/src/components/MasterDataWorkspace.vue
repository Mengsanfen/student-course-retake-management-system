<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { request } from '../api'
import type { Page, Role } from '../types'
import { formatTime, roleNames } from '../types'

type Resource = 'users' | 'departments' | 'courses' | 'terms'
interface RecordRow { id: number; version: number; isEnabled: boolean; name?: string; code?: string; credits?: string; weekCount?: number; username?: string; displayName?: string; role?: Role; departmentId?: number }
interface AuditRow { id: number; resource: Resource; recordId: number; action: string; beforeValues: Record<string, unknown> | null; afterValues: Record<string, unknown>; reason: string; operatorId: number; createdAt: string }
const names: Record<Resource, string> = { users: '用户账号', departments: '院系', courses: '课程', terms: '学期' }
const resource = ref<Resource>('users')
const tab = ref('records')
const keyword = ref('')
const enabled = ref('all')
const rows = ref<RecordRow[]>([])
const departments = ref<RecordRow[]>([])
const audits = ref<AuditRow[]>([])
const page = ref(1)
const total = ref(0)
const busy = ref(false)
const error = ref('')
const opened = ref(false)
const passwordOpened = ref(false)
const editing = ref<RecordRow | null>(null)
const saving = ref(false)
const formError = ref('')
const form = reactive({ name: '', code: '', credits: '3.0', weekCount: 20, username: '', displayName: '', role: 'STUDENT' as Role, departmentId: undefined as number | undefined, isEnabled: true, password: '', reason: '' })
const reset = reactive({ password: '', reason: '' })
let loadId = 0
const label = computed(() => names[resource.value])
const departmentName = (id?: number) => departments.value.find(d => d.id === id)?.name ?? `院系 #${id}`
async function loadDepartments() {
  const result: RecordRow[] = []
  let next = 1
  while (true) {
    const value = await request<Page<RecordRow>>(`/admin/departments?page=${next}&size=100`)
    result.push(...value.items)
    if (result.length >= value.total) break
    next++
  }
  departments.value = result
}
async function load() {
  const currentId = ++loadId
  busy.value = true; error.value = ''
  try {
    if (tab.value === 'audit') { const value = await request<Page<AuditRow>>(`/admin/master-audits?page=${page.value}&size=20`); if (currentId !== loadId) return; audits.value = value.items; total.value = value.total }
    else { const params = new URLSearchParams({ page: String(page.value), size: '20', keyword: keyword.value }); if (enabled.value !== 'all') params.set('enabled', enabled.value); const value = await request<Page<RecordRow>>(`/admin/${resource.value}?${params}`); if (currentId !== loadId) return; rows.value = value.items; total.value = value.total }
  } catch (e) { if (currentId !== loadId) return; rows.value = []; audits.value = []; total.value = 0; error.value = e instanceof Error ? e.message : '资料加载失败' }
  finally { if (currentId === loadId) busy.value = false }
}
function search() { page.value = 1; void load() }
watch([resource, tab], () => { keyword.value = ''; page.value = 1; enabled.value = 'all'; void load() })
function open(row: RecordRow | null = null) {
  editing.value = row; formError.value = ''
  Object.assign(form, { name: row?.name ?? '', code: row?.code ?? '', credits: String(row?.credits ?? '3.0'), weekCount: row?.weekCount ?? 20, username: row?.username ?? '', displayName: row?.displayName ?? '', role: row?.role ?? 'STUDENT', departmentId: row?.departmentId, isEnabled: row?.isEnabled ?? true, password: '', reason: '' })
  opened.value = true
}
function password(row: RecordRow) { editing.value = row; formError.value = ''; reset.password = ''; reset.reason = ''; passwordOpened.value = true }
async function save(isPassword = false) {
  const reason = (isPassword ? reset.reason : form.reason).trim()
  if (reason.length < 2) { formError.value = '请填写至少2字的修改原因'; return }
  saving.value = true; formError.value = ''
  try {
    if (isPassword) {
      await request(`/admin/users/${editing.value!.id}/password`, { method: 'POST', body: JSON.stringify({ expectedVersion: editing.value!.version, reason, password: reset.password }) })
      passwordOpened.value = false; reset.password = ''
    } else {
      const body: Record<string, unknown> = { reason, isEnabled: form.isEnabled }
      if (editing.value) body.expectedVersion = editing.value.version
      if (resource.value === 'users') Object.assign(body, { username: form.username.trim(), displayName: form.displayName.trim(), role: form.role, departmentId: form.departmentId, ...(!editing.value ? { password: form.password } : {}) })
      else { body.name = form.name.trim(); if (resource.value === 'courses') Object.assign(body, { code: form.code.trim(), credits: form.credits }); if (resource.value === 'terms') body.weekCount = form.weekCount }
      await request(`/admin/${resource.value}${editing.value ? `/${editing.value.id}` : ''}`, { method: editing.value ? 'PUT' : 'POST', body: JSON.stringify(body) })
      opened.value = false; form.password = ''
    }
    ElMessage.success(isPassword ? '密码已重置，旧会话已失效' : '资料已保存，操作记录已保留')
    await loadDepartments(); await load()
  } catch (e) { formError.value = e instanceof Error ? e.message : '保存失败' }
  finally { saving.value = false }
}
onMounted(async () => { try { await loadDepartments(); await load() } catch (e) { error.value = e instanceof Error ? e.message : '院系选项加载失败' } })
</script>

<template>
  <div class="master-workspace">
    <section class="panel" v-loading="busy">
      <el-tabs v-model="tab"><el-tab-pane label="资料维护" name="records" /><el-tab-pane label="操作审计" name="audit" /></el-tabs>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <template v-if="tab === 'records'">
        <div class="master-toolbar"><el-radio-group v-model="resource" aria-label="资料类别"><el-radio-button v-for="(text, key) in names" :key="key" :value="key">{{ text }}</el-radio-button></el-radio-group><el-button type="primary" :icon="Plus" @click="open()">新增{{ label }}</el-button></div>
        <form class="master-search" @submit.prevent="search"><div><label for="master-keyword">名称 / 账号 / 代码</label><input id="master-keyword" v-model="keyword" maxlength="100" placeholder="输入关键词" /></div><div><label for="master-enabled">启用状态</label><select id="master-enabled" v-model="enabled"><option value="all">全部状态</option><option value="true">启用</option><option value="false">停用</option></select></div><el-button native-type="submit" :icon="Refresh">查询 / 刷新</el-button></form>
        <el-table :data="rows" empty-text="当前条件暂无资料"><el-table-column prop="id" label="ID" width="70" /><template v-if="resource === 'users'"><el-table-column prop="username" label="账号" min-width="130" /><el-table-column prop="displayName" label="姓名" min-width="120" /><el-table-column label="角色" width="120"><template #default="{ row }">{{ roleNames[row.role as Role] }}</template></el-table-column><el-table-column label="所属院系" min-width="200"><template #default="{ row }">{{ departmentName(row.departmentId) }}</template></el-table-column></template><template v-else><el-table-column v-if="resource === 'courses'" prop="code" label="代码" width="120" /><el-table-column prop="name" :label="`${label}名称`" min-width="220" /><el-table-column v-if="resource === 'courses'" prop="credits" label="学分" width="90" /><el-table-column v-if="resource === 'terms'" prop="weekCount" label="教学周数" width="110" /></template><el-table-column label="状态" width="90"><template #default="{ row }"><el-tag :type="row.isEnabled ? 'success' : 'info'">{{ row.isEnabled ? '启用' : '停用' }}</el-tag></template></el-table-column><el-table-column label="版本" width="80"><template #default="{ row }">v{{ row.version }}</template></el-table-column><el-table-column label="操作" :width="resource === 'users' ? 190 : 90" fixed="right"><template #default="{ row }"><el-button link type="primary" @click="open(row)">编辑</el-button><el-button v-if="resource === 'users'" link type="primary" @click="password(row)">重置密码</el-button></template></el-table-column></el-table>
        <p class="muted master-note">停用会保留资料和业务历史。账号身份字段及已引用学期受保护；教师已有课程职责时需先完成后续职责移交方案，当前不能停用。</p>
      </template>
      <template v-else><p class="muted">只向校教务开放；密码及密码哈希不进入记录。展开一行可核对前后值。</p><el-button :icon="Refresh" @click="load">刷新审计</el-button><el-table :data="audits" empty-text="暂无资料变更"><el-table-column type="expand"><template #default="{ row }"><div class="master-audit-values"><section><b>修改前</b><pre>{{ JSON.stringify(row.beforeValues, null, 2) }}</pre></section><section><b>修改后</b><pre>{{ JSON.stringify(row.afterValues, null, 2) }}</pre></section></div></template></el-table-column><el-table-column label="类别 / ID" width="170"><template #default="{ row }">{{ names[row.resource as Resource] }} #{{ row.recordId }}</template></el-table-column><el-table-column label="操作" width="110"><template #default="{ row }">{{ row.action === 'CREATE' ? '新增' : row.action === 'RESET_PASSWORD' ? '重置密码' : '修改' }}</template></el-table-column><el-table-column prop="reason" label="原因" min-width="220" /><el-table-column prop="operatorId" label="操作账号ID" width="110" /><el-table-column label="时间（北京时间）" width="190"><template #default="{ row }">{{ formatTime(row.createdAt) }}</template></el-table-column></el-table></template>
      <div class="pagination"><el-pagination v-model:current-page="page" :page-size="20" :total="total" layout="total, prev, pager, next" @current-change="load" /></div>
    </section>
    <el-dialog v-model="opened" :title="`${editing ? '编辑' : '新增'}${label}${editing ? ` · v${editing.version}` : ''}`" width="min(600px, 94vw)" :close-on-click-modal="false" @closed="form.password = ''">
      <form class="master-form" @submit.prevent="save()">
        <template v-if="resource === 'users'"><div><label for="master-username">登录账号</label><input id="master-username" v-model="form.username" required minlength="2" maxlength="50" :disabled="!!editing" autocomplete="off" /></div><div><label for="master-display">姓名</label><input id="master-display" v-model="form.displayName" required minlength="2" maxlength="50" /></div><div><label for="master-role">角色（创建后固定）</label><select id="master-role" v-model="form.role" :disabled="!!editing"><option v-for="(text, key) in roleNames" :key="key" :value="key">{{ text }}</option></select></div><div><label for="master-dept">所属院系（创建后固定）</label><select id="master-dept" v-model="form.departmentId" required :disabled="!!editing"><option :value="undefined" disabled>请选择院系</option><option v-for="item in departments" :key="item.id" :value="item.id" :disabled="!item.isEnabled">{{ item.name }}{{ item.isEnabled ? '' : '（停用）' }}</option></select></div><div v-if="!editing"><label for="master-password">初始密码（8–72个UTF-8字节）</label><input id="master-password" v-model="form.password" type="password" required autocomplete="new-password" /></div></template>
        <template v-else><div><label for="master-name">{{ label }}名称</label><input id="master-name" v-model="form.name" required minlength="2" :maxlength="resource === 'terms' ? 30 : 100" /></div><template v-if="resource === 'courses'"><div><label for="master-code">课程代码（创建后固定）</label><input id="master-code" v-model="form.code" required maxlength="30" :disabled="!!editing" /></div><div><label for="master-credits">学分（已引用时固定）</label><input id="master-credits" v-model="form.credits" type="number" required min="0.1" max="30" step="0.1" /></div></template><div v-if="resource === 'terms'"><label for="master-weeks">教学周数（已引用时固定）</label><input id="master-weeks" v-model.number="form.weekCount" type="number" required min="1" max="30" step="1" /></div></template>
        <label class="master-checkbox"><input v-model="form.isEnabled" type="checkbox" />启用此资料</label><div><label for="master-reason">新增 / 修改原因</label><textarea id="master-reason" v-model="form.reason" required minlength="2" maxlength="500" rows="3" /></div><p v-if="formError" class="form-error" role="alert">{{ formError }}。若版本冲突，请取消并刷新列表后重新编辑。</p><div class="form-actions"><el-button :disabled="saving" @click="opened = false">取消</el-button><el-button native-type="submit" type="primary" :loading="saving">保存并记录</el-button></div>
      </form>
    </el-dialog>
    <el-dialog v-model="passwordOpened" :title="`重置密码 · ${editing?.username ?? ''}`" width="min(520px, 94vw)" :close-on-click-modal="false" @closed="reset.password = ''"><form class="master-form" @submit.prevent="save(true)"><p class="muted">保存后该账号所有旧会话失效；初始密码需通过你认可的方式交给账号使用者。</p><div><label for="reset-password">新密码（8–72个UTF-8字节）</label><input id="reset-password" v-model="reset.password" type="password" required autocomplete="new-password" /></div><div><label for="reset-reason">重置原因</label><textarea id="reset-reason" v-model="reset.reason" required minlength="2" maxlength="500" rows="3" /></div><p v-if="formError" class="form-error" role="alert">{{ formError }}</p><div class="form-actions"><el-button :disabled="saving" @click="passwordOpened = false">取消</el-button><el-button native-type="submit" type="primary" :loading="saving">确认重置并使旧会话失效</el-button></div></form></el-dialog>
  </div>
</template>
