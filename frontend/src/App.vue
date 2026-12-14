<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import type { Component } from 'vue'
import { ElMessage } from 'element-plus'
import { Bell, DataAnalysis, Document, House, Notebook, Plus, Reading, Refresh, School, Search, SwitchButton, Tickets, User } from '@element-plus/icons-vue'
import LoginView from './components/LoginView.vue'
import ApplicationForm from './components/ApplicationForm.vue'
import ApplicationDetail from './components/ApplicationDetail.vue'
import { ApiError, logout, request } from './api'
import { formatTime, roleNames, roleStages, statusNames } from './types'
import type { Actor, Application, Course, Detail, Notice, Page, Status } from './types'

const ManagementWorkspace = defineAsyncComponent(() => import('./components/ManagementWorkspace.vue'))
const MasterDataWorkspace = defineAsyncComponent(() => import('./components/MasterDataWorkspace.vue'))
const OutcomeWorkspace = defineAsyncComponent(() => import('./components/OutcomeWorkspace.vue'))
const RetakeWorkspace = defineAsyncComponent(() => import('./components/RetakeWorkspace.vue'))
const StatisticsPanel = defineAsyncComponent(() => import('./components/StatisticsPanel.vue'))
const DetailReports = defineAsyncComponent(() => import('./components/DetailReports.vue'))

type View = 'home' | 'applications' | 'new' | 'courses' | 'notifications' | 'retakes' | 'outcomes' | 'management' | 'master' | 'statistics' | 'roster'
interface NavigationGroup { label: string; items: { key: View; label: string; icon: Component }[] }
interface Overview { deferralTotal: number; deferralPending: number; retakeTotal: number; retakePending: number; unread: number }
const actor = ref<Actor | null>(null)
const initializing = ref(true)
const demoMode = ref(false)
const view = ref<View>('home')
const overview = ref<Overview | null>(null)
const overviewError = ref('')
const recent = ref<Application[]>([])
const applications = ref<Application[]>([])
const courses = ref<Course[]>([])
const notifications = ref<Notice[]>([])
const applicationTotal = ref(0)
const noticeTotal = ref(0)
const page = ref(1)
const noticePage = ref(1)
const pendingOnly = ref(false)
const keyword = ref('')
const status = ref<Status | ''>('')
const applied = ref({ keyword: '', status: '' as Status | '', pending: false })
const noticeCategory = ref('')
const onlyUnread = ref(false)
const busy = ref(false)
const loadError = ref('')
const detail = ref<Detail | null>(null)
const detailBusy = ref(false)
const drawerOpen = ref(false)
const retakeFocusId = ref<number | null>(null)
const retakePending = ref(false)
const noticeBusy = ref<number | null>(null)
let screenRequest: AbortController | undefined
let detailRequest: AbortController | undefined
let overviewVersion = 0

const isStudent = computed(() => actor.value?.role === 'STUDENT')
const canReport = computed(() => actor.value?.role === 'SCHOOL_ADMIN' || actor.value?.role === 'DEPARTMENT_ADMIN')
const canReviewRetake = computed(() => canReport.value)
const navigation = computed<NavigationGroup[]>(() => [
  { label: '日常办理', items: [
    { key: 'home' as const, label: '工作台', icon: House },
    { key: 'applications' as const, label: isStudent.value ? '我的缓考申请' : '缓考申请审核', icon: Tickets },
    { key: 'retakes' as const, label: '重修服务', icon: Notebook },
    { key: 'outcomes' as const, label: '考试与成绩', icon: Document },
    ...(isStudent.value ? [{ key: 'courses' as const, label: '我的课程', icon: Reading }] : []),
  ] },
  { label: '查询与管理', items: [
    ...(canReport.value ? [
      { key: 'statistics' as const, label: '学情统计', icon: DataAnalysis },
      { key: 'roster' as const, label: '逐人名单', icon: User },
    ] : []),
    ...(actor.value?.role === 'SCHOOL_ADMIN' ? [{ key: 'master' as const, label: '基础资料管理', icon: School }] : []),
    { key: 'management' as const, label: canReport.value ? '办事与规则' : '办事助手', icon: Reading },
    { key: 'notifications' as const, label: '消息中心', icon: Bell },
  ] },
])
const title = computed(() => view.value === 'new'
  ? '新建缓考申请'
  : navigation.value.flatMap(group => group.items).find(item => item.key === view.value)?.label ?? '工作台')
const noticeNames: Record<string, string> = { NORMAL: '普通通知', TODO: '待办提醒', ALERT: '超时预警' }
const workItems = computed(() => [
  { label: isStudent.value ? '我的缓考申请' : '待我审核 · 缓考', value: isStudent.value ? overview.value?.deferralTotal : overview.value?.deferralPending, view: 'applications' as const },
  { label: isStudent.value ? '我的重修申请' : canReviewRetake.value ? '待我审核 · 重修' : '本班重修记录',
    value: canReviewRetake.value ? overview.value?.retakePending : overview.value?.retakeTotal, view: 'retakes' as const },
  { label: '未读消息', value: overview.value?.unread, view: 'notifications' as const },
])

function clearSession() {
  screenRequest?.abort()
  detailRequest?.abort()
  overviewVersion += 1
  actor.value = null
  overview.value = null
  overviewError.value = ''
  recent.value = []
  applications.value = []
  notifications.value = []
  courses.value = []
  drawerOpen.value = false
  detail.value = null
  resetApplications()
  noticePage.value = 1
  noticeCategory.value = ''
  onlyUnread.value = false
}

function expiredSession() {
  if (!actor.value) return
  clearSession()
  ElMessage.info('会话已过期，请重新登录')
}

async function loadOverview() {
  if (!actor.value) return
  const version = ++overviewVersion
  overviewError.value = ''
  try {
    const data = await request<Overview>('/workspace/overview')
    if (overviewVersion === version) overview.value = data
  } catch (error) {
    if (overviewVersion === version) overviewError.value = error instanceof Error ? error.message : '工作台计数加载失败'
  }
}

async function loadScreen() {
  screenRequest?.abort()
  if (!actor.value) return
  const target = view.value
  const controller = new AbortController()
  screenRequest = controller
  const options = { signal: controller.signal }
  busy.value = ['home', 'applications', 'courses', 'new', 'notifications'].includes(target)
  loadError.value = ''
  try {
    if (target === 'home') {
      const data = await request<Page<Application>>('/deferrals?size=5', options)
      if (!controller.signal.aborted) recent.value = data.items
    } else if (target === 'applications') {
      const params = new URLSearchParams({ page: String(page.value), size: '20' })
      if (applied.value.pending) params.set('pendingOnly', 'true')
      if (applied.value.keyword) params.set('q', applied.value.keyword)
      if (applied.value.status) params.set('status', applied.value.status)
      const data = await request<Page<Application>>(`/deferrals?${params}`, options)
      if (!controller.signal.aborted) { applications.value = data.items; applicationTotal.value = data.total }
    } else if (target === 'notifications') {
      const params = new URLSearchParams({ page: String(noticePage.value), size: '20' })
      if (noticeCategory.value) params.set('category', noticeCategory.value)
      if (onlyUnread.value) params.set('unreadOnly', 'true')
      const data = await request<Page<Notice>>(`/notifications?${params}`, options)
      if (!controller.signal.aborted) { notifications.value = data.items; noticeTotal.value = data.total }
    } else if (isStudent.value && (target === 'new' || target === 'courses')) {
      const data = await request<Course[]>('/courses', options)
      if (!controller.signal.aborted) courses.value = data
    }
  } catch (error) {
    if (!controller.signal.aborted) loadError.value = error instanceof Error ? error.message : '页面加载失败'
  } finally {
    if (screenRequest === controller) busy.value = false
  }
}

function reload() { void loadOverview(); void loadScreen() }

async function authenticated() {
  try {
    const signedIn = await request<Actor>('/auth/me')
    actor.value = signedIn
    view.value = 'home'
    reload()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '身份加载失败')
  }
}

async function signOut() {
  try { await logout(); clearSession() }
  catch (error) {
    if (error instanceof ApiError && error.status === 401) clearSession()
    else ElMessage.error(error instanceof Error ? error.message : '退出失败')
  }
}

function navigate(next: View) {
  if (next === 'retakes') { retakeFocusId.value = null; retakePending.value = false }
  if (view.value !== next) view.value = next
  window.scrollTo({ top: 0, behavior: 'instant' })
}

function resetApplications() {
  keyword.value = ''
  status.value = ''
  pendingOnly.value = false
  applied.value = { keyword: '', status: '', pending: false }
  page.value = 1
}

function searchApplications() {
  applied.value = { keyword: keyword.value.trim(), status: status.value, pending: pendingOnly.value }
  page.value = 1
  void loadScreen()
}

function openWorkItem(key: 'applications' | 'retakes' | 'notifications') {
  if (key === 'applications') {
    resetApplications()
    if (!isStudent.value) { pendingOnly.value = true; applied.value.pending = true }
  } else if (key === 'notifications') {
    noticeCategory.value = ''; onlyUnread.value = true; noticePage.value = 1
  }
  navigate(key)
  if (key === 'retakes') retakePending.value = canReviewRetake.value
}

async function openDetail(id: number) {
  detailRequest?.abort()
  const controller = new AbortController()
  detailRequest = controller
  detail.value = null
  drawerOpen.value = true
  detailBusy.value = true
  try {
    const data = await request<Detail>(`/deferrals/${id}`, { signal: controller.signal })
    if (!controller.signal.aborted) detail.value = data
  } catch (error) {
    if (!controller.signal.aborted) {
      drawerOpen.value = false
      ElMessage.error(error instanceof Error ? error.message : '详情加载失败')
    }
  } finally {
    if (detailRequest === controller) detailBusy.value = false
  }
}

function submitted(result: Detail) {
  resetApplications()
  navigate('applications')
  detail.value = result
  drawerOpen.value = true
  void loadOverview()
}

function reviewed(result: Detail) { detail.value = result; reload() }

async function openManagementApplication(source: 'DEFERRAL' | 'RETAKE', id: number) {
  if (source === 'DEFERRAL') await openDetail(id)
  else {
    navigate('retakes')
    await nextTick()
    retakeFocusId.value = id
  }
}

function noticeFilterChanged() { noticePage.value = 1; void loadScreen() }

async function readNotice(notice: Notice) {
  if (noticeBusy.value !== null) return
  noticeBusy.value = notice.id
  try {
    if (!notice.isRead) {
      await request(`/notifications/${notice.id}/read`, { method: 'POST' })
      notice.isRead = true
      void loadOverview()
      if (onlyUnread.value) {
        if (notifications.value.length === 1 && noticePage.value > 1) noticePage.value -= 1
        void loadScreen()
      }
    }
    if (notice.retakeApplicationId) await openManagementApplication('RETAKE', notice.retakeApplicationId)
    else if (notice.applicationId) await openDetail(notice.applicationId)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '消息处理失败')
  } finally {
    noticeBusy.value = null
  }
}

watch(view, loadScreen)
watch(drawerOpen, open => { if (!open) detailRequest?.abort() })
onMounted(async () => {
  window.addEventListener('campus-session-expired', expiredSession)
  void request<{ demoMode: boolean }>('/auth/options').then(data => { demoMode.value = data.demoMode }).catch(() => {})
  try { actor.value = await request<Actor>('/auth/me'); reload() }
  catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) ElMessage.error('无法连接教务服务，请重试登录')
  } finally { initializing.value = false }
})
onUnmounted(() => {
  window.removeEventListener('campus-session-expired', expiredSession)
  screenRequest?.abort()
  detailRequest?.abort()
})
</script>

<template>
  <p v-if="initializing" class="boot-screen" role="status">正在加载教务服务…</p>
  <LoginView v-else-if="!actor" :demo-mode="demoMode" @authenticated="authenticated" />
  <div v-else class="app-shell">
    <a class="skip-link" href="#work-content">跳到工作区</a>
    <aside class="sidebar" aria-label="教务导航">
      <div class="campus-brand">
        <span class="campus-mark"><el-icon><School /></el-icon></span>
        <span><strong>知序教务</strong><small>缓考与重修管理</small></span>
      </div>
      <nav class="campus-nav" aria-label="主导航">
        <div v-for="group in navigation" :key="group.label" class="campus-nav-group">
          <p>{{ group.label }}</p>
          <button v-for="item in group.items" :key="item.key"
            :aria-current="view === item.key || (view === 'new' && item.key === 'applications') ? 'page' : undefined"
            @click="navigate(item.key)">
            <el-icon><component :is="item.icon" /></el-icon><span>{{ item.label }}</span>
            <b v-if="item.key === 'notifications' && overview?.unread" class="nav-count">{{ overview.unread }}</b>
          </button>
        </div>
      </nav>
      <div v-if="demoMode" class="campus-environment">演示环境 <span>v0.7</span></div>
    </aside>
    <div class="main-shell">
      <header class="topbar">
        <div class="breadcrumb">教务服务 <span>/</span> <b>{{ title }}</b></div>
        <div class="topbar-actions">
          <button class="bell-button" aria-label="打开消息中心" @click="navigate('notifications')">
            <el-icon><Bell /></el-icon><span v-if="overview?.unread" class="bell-dot"></span>
          </button>
          <div class="campus-account"><b>{{ actor.displayName }}</b><small>{{ actor.departmentName }} · {{ roleNames[actor.role] }}</small></div>
          <el-button text :icon="SwitchButton" @click="signOut">退出</el-button>
        </div>
      </header>
      <main id="work-content" class="workspace" tabindex="-1">
        <div class="campus-page-heading">
          <div><h1>{{ title }}</h1><p v-if="view === 'home'">{{ actor.departmentName }} · {{ roleNames[actor.role] }}工作台</p></div>
          <el-button v-if="isStudent && ['home','applications'].includes(view)" type="primary" :icon="Plus" @click="navigate('new')">新建缓考申请</el-button>
          <el-button v-else-if="['home','courses'].includes(view)" :icon="Refresh" @click="reload">刷新数据</el-button>
        </div>
        <el-alert v-if="loadError" :title="loadError" type="error" show-icon :closable="false" class="load-error">
          <el-button link type="primary" @click="loadScreen">重新加载</el-button>
        </el-alert>

        <template v-if="view === 'home'">
          <el-alert v-if="overviewError" :title="overviewError" type="error" show-icon :closable="false">
            <el-button link type="primary" @click="loadOverview">重新加载待办</el-button>
          </el-alert>
          <section class="campus-work-items" aria-label="工作台待办">
            <button v-for="item in workItems" :key="item.view" class="campus-work-item" @click="openWorkItem(item.view)">
              <span>{{ item.label }}</span><strong>{{ item.value ?? '—' }}</strong><span class="campus-item-link">查看 <span aria-hidden="true">→</span></span>
            </button>
          </section>
          <div class="campus-home-grid">
            <section class="panel campus-recent" v-loading="busy">
              <header class="panel-title"><h2>近期缓考申请</h2><el-button link type="primary" @click="resetApplications(); navigate('applications')">查看全部</el-button></header>
              <ul v-if="recent.length" class="campus-recent-list">
                <li v-for="item in recent" :key="item.id">
                  <button @click="openDetail(item.id)">
                    <span><strong>{{ item.courseName }}</strong><small>#{{ item.id }} · {{ isStudent ? formatTime(item.createdAt) : item.studentName }}</small></span>
                    <span class="status-pill" :class="item.status.toLowerCase()">{{ statusNames[item.status] }}</span>
                  </button>
                </li>
              </ul>
              <el-empty v-else-if="!busy && !loadError" description="暂无缓考申请" :image-size="58" />
            </section>
            <section class="panel campus-shortcuts">
              <header class="panel-title"><h2>常用业务</h2></header>
              <button v-if="isStudent" @click="navigate('courses')"><el-icon><Reading /></el-icon> 我的课程 <span aria-hidden="true">→</span></button>
              <button @click="navigate('outcomes')"><el-icon><Document /></el-icon> 考试与成绩 <span aria-hidden="true">→</span></button>
              <button v-if="canReport" @click="navigate('roster')"><el-icon><User /></el-icon> 查询和导出逐人名单 <span aria-hidden="true">→</span></button>
              <button v-if="canReport" @click="navigate('statistics')"><el-icon><DataAnalysis /></el-icon> 学情统计 <span aria-hidden="true">→</span></button>
              <button v-else @click="navigate('management')"><el-icon><Reading /></el-icon> 办事助手 <span aria-hidden="true">→</span></button>
            </section>
          </div>
        </template>

        <section v-else-if="view === 'applications'" class="panel campus-queue" v-loading="busy">
          <form class="campus-filters" @submit.prevent="searchApplications">
            <div><label for="deferral-keyword">关键词</label><el-input id="deferral-keyword" v-model="keyword" placeholder="申请编号、学号、姓名或课程" clearable maxlength="80" /></div>
            <div><label for="deferral-status">办理状态</label><el-select id="deferral-status" v-model="status" placeholder="全部状态"><el-option label="全部状态" value="" /><el-option v-for="(name, value) in statusNames" :key="value" :label="name" :value="value" /></el-select></div>
            <div class="campus-filter-actions">
              <el-checkbox v-if="!isStudent" v-model="pendingOnly" @change="searchApplications">仅待我审核</el-checkbox>
              <el-button type="primary" :icon="Search" native-type="submit">查询</el-button>
              <el-button @click="resetApplications(); loadScreen()">重置</el-button>
            </div>
          </form>
          <div v-if="!loadError" class="campus-table-caption" aria-live="polite">
            <span v-if="busy">正在查询缓考申请…</span>
            <template v-else>共 {{ applicationTotal }} 条<span v-if="applied.keyword"> · 关键词「{{ applied.keyword }}」</span></template>
          </div>
          <el-table v-if="!busy && !loadError" class="campus-wide" :data="applications" empty-text="没有符合条件的缓考申请">
            <el-table-column label="编号" width="95"><template #default="{ row }">#{{ row.id }}</template></el-table-column>
            <el-table-column label="课程" min-width="160"><template #default="{ row }"><b>{{ row.courseName }}</b><span class="campus-secondary">{{ row.courseCode }}</span></template></el-table-column>
            <el-table-column v-if="!isStudent" label="学生" min-width="120"><template #default="{ row }">{{ row.studentName }}<span class="campus-secondary">{{ row.studentNumber }}</span></template></el-table-column>
            <el-table-column prop="term" label="学期" min-width="166" />
            <el-table-column label="提交时间" width="116"><template #default="{ row }">{{ formatTime(row.createdAt) }}</template></el-table-column>
            <el-table-column label="状态" width="112"><template #default="{ row }"><span class="status-pill" :class="row.status.toLowerCase()">{{ statusNames[row.status as Status] }}</span></template></el-table-column>
            <el-table-column label="操作" width="105"><template #default="{ row }"><el-button link type="primary" @click="openDetail(row.id)">{{ roleStages[actor!.role] === row.status ? '处理审核' : '查看详情' }}</el-button></template></el-table-column>
          </el-table>
          <ul v-if="!busy && !loadError && applications.length" class="campus-narrow campus-queue-cards">
            <li v-for="item in applications" :key="item.id">
              <strong>{{ item.courseName }}</strong><span class="status-pill" :class="item.status.toLowerCase()">{{ statusNames[item.status] }}</span>
              <small>#{{ item.id }} · {{ isStudent ? formatTime(item.createdAt) : `${item.studentName} · ${item.studentNumber}` }}</small>
              <el-button type="primary" link @click="openDetail(item.id)">{{ roleStages[actor.role] === item.status ? '处理审核' : '查看详情' }}</el-button>
            </li>
          </ul>
          <p v-else-if="!busy && !loadError" class="campus-narrow campus-empty">没有符合条件的缓考申请</p>
          <div v-if="!loadError && applicationTotal > 20" class="pagination"><el-pagination v-model:current-page="page" :page-size="20" :total="applicationTotal" :pager-count="5" layout="prev, pager, next" @current-change="loadScreen" /></div>
        </section>

        <ApplicationForm v-else-if="view === 'new' && isStudent" :courses="courses" @submitted="submitted" @cancel="navigate('applications')" />
        <section v-else-if="view === 'courses' && isStudent" class="panel" v-loading="busy">
          <div class="panel-title"><h2>个人课程与成绩</h2><span>{{ courses.length }} 门课程</span></div>
          <el-table :data="courses" empty-text="暂无课程">
            <el-table-column prop="courseCode" label="代码" width="99" />
            <el-table-column prop="courseName" label="课程" min-width="155" />
            <el-table-column prop="credits" label="学分" width="72" />
            <el-table-column prop="teacherName" label="任课教师" width="104" />
            <el-table-column prop="term" label="学期" min-width="180" />
            <el-table-column label="考试时间" width="125"><template #default="{ row }">{{ formatTime(row.examAt) }}</template></el-table-column>
            <el-table-column label="成绩" width="88"><template #default="{ row }"><span :class="{ 'score-failed': row.score !== null && row.score < 60 }">{{ row.score ?? '未出分' }}</span></template></el-table-column>
          </el-table>
        </section>
        <MasterDataWorkspace v-else-if="view === 'master' && actor.role === 'SCHOOL_ADMIN'" />
        <ManagementWorkspace v-else-if="view === 'management'" :actor="actor" @changed="loadOverview" @open-application="openManagementApplication" />
        <section v-else-if="view === 'statistics' && canReport" class="panel campus-report-page">
          <StatisticsPanel :actor="actor" @open-roster="navigate('roster')" />
        </section>
        <section v-else-if="view === 'roster' && canReport" class="panel campus-report-page">
          <DetailReports :actor="actor" mode="roster" />
        </section>
        <OutcomeWorkspace v-else-if="view === 'outcomes'" :actor="actor" @changed="loadOverview" />
        <RetakeWorkspace v-else-if="view === 'retakes'" :actor="actor" :focus-id="retakeFocusId" :initial-pending="retakePending" @changed="loadOverview" />
        <section v-else-if="view === 'notifications'" class="panel campus-queue" v-loading="busy">
          <div class="campus-filters">
            <div><label for="notice-category">消息分类</label><el-select id="notice-category" v-model="noticeCategory" placeholder="全部消息" @change="noticeFilterChanged"><el-option label="全部消息" value="" /><el-option v-for="(name, value) in noticeNames" :key="value" :label="name" :value="value" /></el-select></div>
            <el-checkbox v-model="onlyUnread" @change="noticeFilterChanged">仅看未读</el-checkbox>
          </div>
          <div v-if="!loadError" class="campus-table-caption" aria-live="polite">{{ busy ? '正在读取消息…' : `共 ${noticeTotal} 条 · 按优先级排序` }}</div>
          <div v-if="!busy && !loadError && notifications.length" class="notification-list">
            <button v-for="notice in notifications" :key="notice.id" :class="{ unread: !notice.isRead }" :disabled="noticeBusy !== null" @click="readNotice(notice)">
              <el-icon><Bell /></el-icon>
              <span><b>{{ notice.title }} <el-tag size="small" :type="notice.priority >= 3 ? 'danger' : notice.priority === 2 ? 'warning' : 'info'">{{ notice.priority >= 3 ? '紧急' : noticeNames[notice.category] }}</el-tag> <small v-if="!notice.isRead">未读</small></b><p>{{ notice.content }}</p><time>{{ formatTime(notice.createdAt) }}</time></span>
              <span class="notice-action">{{ noticeBusy === notice.id ? '处理中…' : (notice.applicationId || notice.retakeApplicationId) ? '查看申请' : notice.isRead ? '已读' : '标为已读' }}</span>
            </button>
          </div>
          <el-empty v-else-if="!busy && !loadError" description="当前筛选无消息" :image-size="58" />
          <div v-if="!loadError && noticeTotal > 20" class="pagination"><el-pagination v-model:current-page="noticePage" :page-size="20" :total="noticeTotal" :pager-count="5" layout="prev, pager, next" @current-change="loadScreen" /></div>
        </section>
      </main>
    </div>
    <el-drawer v-model="drawerOpen" title="缓考申请详情" size="min(680px, 100vw)" destroy-on-close>
      <p v-if="detailBusy" role="status">正在读取申请详情…</p>
      <ApplicationDetail v-else-if="detail" :key="detail.application.id" :detail="detail" :actor="actor" @reviewed="reviewed" />
    </el-drawer>
  </div>
</template>
