<template>
  <div class="page">
    <header class="hero">
      <h2>新建 / 试跑 8D</h2>
      <p>
        输入料号与异常原因。系统从 zr MES 库拉取客诉与工序数据，再经 LangGraph 多轮生成与评估。
        完整生成约 1–3 分钟，请耐心等待。
      </p>
    </header>

    <el-card class="form-card" shadow="never">
      <div class="samples">
        <span>快速填入：</span>
        <el-button
          v-for="s in samples"
          :key="s.part_no"
          size="small"
          @click="fillSample(s)"
        >
          {{ s.part_no }}
        </el-button>
      </div>

      <el-form label-width="100px" @submit.prevent>
        <el-form-item label="料号" required>
          <el-input
            v-model="form.part_no"
            placeholder="例如 PCB-2024-A"
            clearable
            @blur="previewData"
          />
        </el-form-item>
        <el-form-item label="异常原因" required>
          <el-input
            v-model="form.abnormal_reason"
            type="textarea"
            :rows="3"
            placeholder="例如：线路缺口，疑似油墨粘度异常"
            @blur="previewData"
          />
        </el-form-item>
        <el-form-item label="最大轮次">
          <el-input-number v-model="form.max_rounds" :min="1" :max="5" />
          <span class="field-hint">仅「试跑」生效；正式生成用服务端 MAX_AGENT_ROUNDS</span>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" size="large" :loading="loadingGenerate" @click="submitGenerate">
            一键生成并保存
          </el-button>
          <el-button size="large" :loading="loadingPreview" @click="submitPreview">
            试跑（不落库）
          </el-button>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="loadingGenerate || loadingPreview"
        type="info"
        :closable="false"
        show-icon
        class="progress-alert"
        title="智能体正在多轮生成与评估中，请勿关闭页面…"
      />
    </el-card>

    <el-card v-if="previewResult" class="bundle-card result-card" shadow="never">
      <template #header>
        <div class="card-head">
          <span>试跑结果</span>
          <el-tag :type="previewResult.ok ? 'success' : 'danger'" effect="dark">
            {{ previewResult.qualified || (previewResult.ok ? '合格' : '不合格') }}
          </el-tag>
        </div>
      </template>
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="总分">{{ previewResult.total_score || '—' }}</el-descriptions-item>
        <el-descriptions-item label="迭代轮次">{{ previewResult.agent_iterations || '—' }}</el-descriptions-item>
        <el-descriptions-item label="耗时">{{ formatElapsed(previewResult.elapsed_s) }}</el-descriptions-item>
        <el-descriptions-item label="引擎">{{ previewResult.engine || 'langgraph' }}</el-descriptions-item>
        <el-descriptions-item label="说明" :span="2">{{ previewResult.message || '—' }}</el-descriptions-item>
      </el-descriptions>

      <div v-if="previewResult.round_logs?.length" class="history">
        <div class="sub-title">执行日志（最近步骤）</div>
        <el-table :data="previewResult.round_logs.slice(-12)" size="small" max-height="260">
          <el-table-column prop="step" label="步骤" width="140" />
          <el-table-column prop="round" label="轮次" width="70" />
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag size="small" :type="row.ok === false ? 'danger' : 'success'">
                {{ row.ok === false ? '失败' : 'OK' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="详情" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.message || row.error || row.mode || row.total_score || '—' }}
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-card>

    <el-card v-if="d1Team" class="bundle-card d1-card" shadow="never">
      <template #header>
        <span>D1 成立团队预览</span>
      </template>
      <p class="sources">数据源：{{ d1Team.data_sources?.join('、') || '—' }}</p>
      <pre class="d1-preview">{{ d1Team.content }}</pre>
      <el-table :data="d1Team.members" size="small" class="member-table">
        <el-table-column prop="process" label="工序" width="120" />
        <el-table-column prop="name" label="负责人" width="100" />
        <el-table-column prop="role" label="岗位" />
      </el-table>
    </el-card>

    <el-card v-if="dataBundle" class="bundle-card" shadow="never">
      <template #header>
        <span>MES 数据支撑预览</span>
      </template>
      <p class="sources">数据源：{{ dataBundle.data_sources?.join('、') || '—' }}</p>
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
import { agentRunPreview, getPartDataBundle, quickGenerateReport } from '../api'

const router = useRouter()
const loadingGenerate = ref(false)
const loadingPreview = ref(false)
const dataBundle = ref(null)
const d1Team = ref(null)
const previewResult = ref(null)

const samples = [
  { part_no: 'PCB-2024-A', abnormal_reason: '铝基板线路缺口，疑似油墨粘度异常导致蚀刻不良' },
  { part_no: 'IC-STM32F407', abnormal_reason: '芯片引脚氧化，回流焊后虚焊' },
  { part_no: 'CONN-USB-C', abnormal_reason: 'USB-C 连接器插拔力异常，壳体偏位' },
]

const form = reactive({
  part_no: 'PCB-2024-A',
  abnormal_reason: '铝基板线路缺口，疑似油墨粘度异常导致蚀刻不良',
  max_rounds: 3,
})

function fillSample(s) {
  form.part_no = s.part_no
  form.abnormal_reason = s.abnormal_reason
  previewResult.value = null
  previewData()
}

function formatElapsed(s) {
  if (s == null || s === '') return '—'
  const n = Number(s)
  if (Number.isNaN(n)) return String(s)
  return `${n.toFixed(1)} 秒`
}

function errDetail(e) {
  const d = e?.response?.data?.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d)) return d.map((x) => x.msg || JSON.stringify(x)).join('; ')
  return e?.message || '请求失败'
}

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

async function submitGenerate() {
  const part_no = form.part_no.trim()
  const abnormal_reason = form.abnormal_reason.trim()
  if (!part_no) return ElMessage.warning('请输入料号')
  if (!abnormal_reason) return ElMessage.warning('请输入异常原因')

  loadingGenerate.value = true
  previewResult.value = null
  try {
    const report = await quickGenerateReport(part_no, abnormal_reason)
    ElMessage.success('8D 报告已生成并保存')
    router.push(`/reports/${report.id}`)
  } catch (e) {
    ElMessage.error(errDetail(e))
  } finally {
    loadingGenerate.value = false
  }
}

async function submitPreview() {
  const part_no = form.part_no.trim()
  const abnormal_reason = form.abnormal_reason.trim()
  if (!part_no) return ElMessage.warning('请输入料号')
  if (!abnormal_reason) return ElMessage.warning('请输入异常原因')

  loadingPreview.value = true
  previewResult.value = null
  try {
    const result = await agentRunPreview(part_no, abnormal_reason, form.max_rounds)
    previewResult.value = result
    if (result.ok) {
      ElMessage.success(`试跑合格，总分 ${result.total_score}`)
    } else {
      ElMessage.warning(result.message || '试跑未合格')
    }
  } catch (e) {
    ElMessage.error(errDetail(e))
  } finally {
    loadingPreview.value = false
  }
}

previewData()
</script>

<style scoped>
.page { max-width: 880px; margin: 0 auto; }
.hero h2 { margin: 0 0 8px; font-size: 22px; }
.hero p { color: #8b949e; margin: 0 0 20px; line-height: 1.6; }
.form-card, .bundle-card {
  margin-bottom: 16px;
  background: #161b22;
  border: 1px solid #30363d;
}
.samples {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 16px;
  color: #8b949e;
  font-size: 13px;
}
.field-hint {
  margin-left: 12px;
  color: #8b949e;
  font-size: 12px;
}
.progress-alert { margin-top: 4px; }
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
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
:deep(.el-descriptions) {
  --el-descriptions-table-border: 1px solid #30363d;
  --el-fill-color-blank: #0f1419;
}
</style>
