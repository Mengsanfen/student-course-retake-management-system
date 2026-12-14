<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { School, Lock, User } from '@element-plus/icons-vue'
import { login } from '../api'

const emit = defineEmits<{ authenticated: [] }>()
defineProps<{ demoMode: boolean }>()
const username = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')
async function submit() {
  if (busy.value) return
  if (!username.value.trim() || !password.value) { error.value = '请输入账号和密码'; return }
  busy.value = true
  error.value = ''
  try { await login(username.value.trim(), password.value); emit('authenticated') }
  catch (e) { error.value = e instanceof Error ? e.message : '登录失败，请稍后重试' }
  finally { busy.value = false }
}
function demo(value: string) { username.value = value; password.value = 'Demo@2026'; error.value = ''; ElMessage.info('已填入演示账号，请点击登录') }
</script>

<template>
  <main class="campus-login">
    <header class="campus-login-bar"><span class="campus-mark"><el-icon><School /></el-icon></span><b>知序教务</b><span class="campus-login-divider"></span><span>学生课程缓考与重修管理系统</span></header>
    <div class="campus-login-grid">
      <section class="campus-login-info">
        <h1>缓考与重修服务</h1>
        <dl>
          <div><dt>学生</dt><dd>提交申请、查看进度、选择重修班级。</dd></div>
          <div><dt>授课教师</dt><dd>审核缓考申请、查看班级名单、录入成绩。</dd></div>
          <div><dt>院系与校教务</dt><dd>处理审核、考试安排、成绩归档和报表。</dd></div>
        </dl>
      </section>
      <section class="campus-login-card" aria-labelledby="campus-login-title">
      <h2 id="campus-login-title">教务账号登录</h2>
        <form @submit.prevent="submit">
          <label for="username">账号</label><el-input id="username" v-model="username" :prefix-icon="User" autocomplete="username" placeholder="请输入学号 / 工号" size="large" maxlength="50" />
          <label for="password">密码</label><el-input id="password" v-model="password" :prefix-icon="Lock" type="password" autocomplete="current-password" placeholder="请输入密码" show-password size="large" />
          <p v-if="error" class="form-error" role="alert">{{ error }}</p>
          <el-button type="primary" native-type="submit" size="large" :loading="busy" class="login-button">登录</el-button>
        </form>
        <div v-if="demoMode" class="campus-demo-access"><b>演示账号</b><div class="demo-buttons"><el-button @click="demo('20240001')">学生</el-button><el-button @click="demo('teacher01')">教师</el-button><el-button @click="demo('dept01')">院系教务</el-button><el-button @click="demo('admin')">校教务</el-button></div></div>
        <p class="login-note">账号问题请联系学校教务人员。</p>
      </section>
    </div>
  </main>
</template>
