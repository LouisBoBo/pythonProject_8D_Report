<template>
  <div class="page">
    <h2>新建 8D 报告</h2>
    <p class="hint">
      输入料号与异常原因，系统将自动从 MES/数据库拉取该料号的历史客诉、产品信息、不良统计等数据支撑，一键生成 D1–D8 预填内容。
    </p>

    <el-card class="form-card" shadow="never">
      <el-form label-width="100px" @submit.prevent="submit">
        <el-form-item label="料号" required>
          <el-input
            v-model="form.part_no"
            placeholder="例如 B60P02L18423A0"
            clearable
            @blur="previewData"
          />
        </el-form-item>
        <el-form-item label="异常原因" required>
          <el-input
            v-model="form.abnormal_reason"
            type="textarea"
            :rows="3"
            placeholder="描述品质异常现象，例如：线路缺口，疑似油墨粘度异常"
            @blur="previewData"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" size="large" :loading="loading" @click="submit">
            一键生成 8D 报告
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card v-if="d1Team" class="bundle-card d1-card" shadow="never">
      <template #header>
        <span>D1 成立团队预览（按料号查询）</span>
      </template>
      <p class="sources">
        数据源：{{ d1Team.data_sources?.join('、') || 'Mock' }}
      </p>
      <pre class="d1-preview">{{ d1Team.content }}</pre>
      <el-table :data="d1Team.members" size="small" class="member-table">
        <el-table-column prop="process" label="工序" width="120" />
        <el-table-column prop="name" label="负责人" width="100" />
        <el-table-column prop="role" label="岗位" />
      </el-table>
    </el-card>

    <el-card v-if="dataBundle" class="bundle-card" shadow="never">
      <template #header>
        <span>数据支撑预览（来自 MES / 数据库）</span>
      </template>
      <p class="sources">
        数据源：{{ dataBundle.data_sources?.join('、') || '—' }}
      </p>
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="历史客诉数">
          {{ dataBundle.defect_stats?.complaint_count ?? 0 }}
        </el-descriptions-item>
        <el-descriptions-item label="平均不良率">
          {{ dataBundle.defect_stats?.avg_defect_rate || '—' }}
        </el-descriptions-item>
        <el-descriptions-item label="发现工序">
          {{ dataBundle.defect_stats?.recent_process || '—' }}
        </el-descriptions-item>
        <el-descriptions-item label="客户">
          {{ dataBundle.item_info?.customer_name || dataBundle.primary_complaint?.customer_name || '—' }}
        </el-descriptions-item>
      </el-descriptions>
      <div v-if="dataBundle.historical_complaints?.length" class="history">
        <div class="sub-title">历史客诉参考</div>
        <el-table :data="dataBundle.historical_complaints" size="small" max-height="200">
          <el-table-column prop="c8d_number" label="8D编号" width="120" />
          <el-table-column prop="problem_desc" label="问题描述" show-overflow-tooltip />
          <el-table-column prop="occurrence_process" label="工序" width="100" />
        </el-table>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getPartDataBundle, quickGenerateReport } from '../api'

const router = useRouter()
const loading = ref(false)
const dataBundle = ref(null)
const d1Team = ref(null)
const form = reactive({
  part_no: '',
  abnormal_reason: '',
})

async function previewData() {
  const partNo = form.part_no.trim()
  if (!partNo) {
    dataBundle.value = null
    d1Team.value = null
    return
  }
  try {
    const bundle = await getPartDataBundle(partNo, form.abnormal_reason.trim())
    dataBundle.value = bundle
    d1Team.value = bundle.d1_team || null
  } catch {
    dataBundle.value = null
    d1Team.value = null
  }
}

async function submit() {
  const part_no = form.part_no.trim()
  const abnormal_reason = form.abnormal_reason.trim()
  if (!part_no) {
    ElMessage.warning('请输入料号')
    return
  }
  if (!abnormal_reason) {
    ElMessage.warning('请输入异常原因')
    return
  }
  loading.value = true
  try {
    const report = await quickGenerateReport(part_no, abnormal_reason)
    ElMessage.success('8D 报告已生成')
    router.push(`/reports/${report.id}`)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '生成失败')
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.page { max-width: 800px; margin: 0 auto; }
.hint { color: #8b949e; margin-bottom: 16px; line-height: 1.6; }
.form-card, .bundle-card { margin-bottom: 16px; background: #161b22; border: 1px solid #30363d; }
.sources { color: #8b949e; font-size: 13px; margin-bottom: 12px; }
.sub-title { color: #8b949e; margin: 12px 0 8px; font-size: 13px; }
.d1-preview {
  white-space: pre-wrap;
  line-height: 1.8;
  margin: 0 0 12px;
  padding: 12px;
  background: #0f1419;
  border: 1px solid #30363d;
  border-radius: 6px;
  font-family: inherit;
  color: #e6edf3;
}
.member-table { margin-top: 8px; }
:deep(.el-card) { --el-card-bg-color: #161b22; }
</style>
