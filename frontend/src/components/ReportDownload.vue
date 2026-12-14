<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import { downloadReport } from '../api'

const props = defineProps<{ path: string; filename: string; label: string }>()
const busy = ref(false)

async function download() {
  if (busy.value) return
  busy.value = true
  try {
    await downloadReport(props.path, props.filename)
    ElMessage.success('报表已生成，请在浏览器下载列表中查看')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '报表导出失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-button :icon="Download" :loading="busy" @click="download">{{ label }}</el-button>
</template>
