<template>
  <div class="page">
    <div class="toolbar">
      <h2>8D 报告列表</h2>
      <el-button type="primary" @click="$router.push('/new')">新建报告</el-button>
    </div>
    <el-table :data="reports" v-loading="loading" stripe>
      <el-table-column prop="part_no" label="料号" min-width="160" />
      <el-table-column prop="customer" label="客户" min-width="120" />
      <el-table-column prop="c8d_number" label="8D编号" min-width="120" />
      <el-table-column prop="status" label="状态" width="100" />
      <el-table-column prop="summary" label="问题描述" min-width="240" show-overflow-tooltip />
      <el-table-column prop="updated_at" label="更新时间" width="180">
        <template #default="{ row }">{{ formatDate(row.updated_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="$router.push(`/reports/${row.id}`)">编辑</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { listReports } from '../api'

const reports = ref([])
const loading = ref(false)

function formatDate(v) {
  if (!v) return ''
  return new Date(v).toLocaleString('zh-CN')
}

onMounted(async () => {
  loading.value = true
  try {
    reports.value = await listReports()
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.page { max-width: 1200px; margin: 0 auto; }
.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
</style>
