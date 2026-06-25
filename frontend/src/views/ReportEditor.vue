<template>
  <div class="page" v-loading="generating">
    <div class="toolbar">
      <h2>8D 报告编辑</h2>
      <div class="actions">
        <el-tag v-if="dirty" type="warning">未保存</el-tag>
        <el-select v-model="activeSection" placeholder="重生成章节" style="width: 140px">
          <el-option v-for="s in sections" :key="s.key" :label="s.label" :value="s.key" />
        </el-select>
        <el-button @click="regenerateSection" :disabled="generating">重新生成本节</el-button>
        <el-button type="success" @click="generateAll" :loading="generating">AI 生成全部</el-button>
        <el-button @click="save" :loading="saving">保存</el-button>
        <el-button type="primary" @click="exportFile">导出 Word</el-button>
      </div>
    </div>

    <el-card class="meta-card" shadow="never">
      <el-form label-width="80px">
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="料号">
              <el-input v-model="content.meta.part_no" @input="onEdit" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="客户">
              <el-input v-model="content.meta.customer" @input="onEdit" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="状态">
              <el-select v-model="content.meta.status" @change="onEdit" style="width: 100%">
                <el-option label="进行中" value="进行中" />
                <el-option label="待审核" value="待审核" />
                <el-option label="已关闭" value="已关闭" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="问题描述">
          <el-input v-model="content.meta.summary" type="textarea" :rows="2" @input="onEdit" />
        </el-form-item>
        <el-form-item label="异常原因">
          <el-input v-model="content.meta.abnormal_reason" type="textarea" :rows="2" @input="onEdit" />
        </el-form-item>
      </el-form>
    </el-card>

    <el-collapse v-model="openPanels" class="sections">
      <el-collapse-item title="D1 成立团队" name="d1">
        <el-input v-model="content.d1_team.content" type="textarea" :rows="5" @input="onEdit" />
      </el-collapse-item>

      <el-collapse-item title="D2 问题描述" name="d2">
        <el-form label-width="100px">
          <el-form-item label="【产品】">
            <el-input v-model="content.d2_problem.product" @input="onEdit" />
          </el-form-item>
          <el-form-item label="【现象】">
            <el-input v-model="content.d2_problem.phenomenon" @input="onEdit" />
          </el-form-item>
          <el-form-item label="【发现工序】">
            <el-input v-model="content.d2_problem.discovery_process" @input="onEdit" />
          </el-form-item>
          <el-form-item label="【影响数量】">
            <el-input v-model="content.d2_problem.affected_qty" @input="onEdit" />
          </el-form-item>
        </el-form>
      </el-collapse-item>

      <el-collapse-item title="D3 临时措施" name="d3">
        <div class="sub-title">【{{ content.d3_containment.title }}】</div>
        <div v-for="(item, i) in content.d3_containment.items" :key="'d3-'+i" class="list-row">
          <span class="idx">{{ i + 1 }}.</span>
          <el-input v-model="content.d3_containment.items[i]" @input="onEdit" />
          <el-button link type="danger" @click="removeItem('d3', i)">删除</el-button>
        </div>
        <el-button size="small" @click="addItem('d3')">添加措施</el-button>
      </el-collapse-item>

      <el-collapse-item title="D4 根本原因分析" name="d4">
        <el-form-item label="不良现象">
          <el-input v-model="content.d4_root_cause.defect_phenomenon" @input="onEdit" />
        </el-form-item>
        <div class="sub-title">【根本原因分析 (5Why)】</div>
        <div v-for="(step, i) in content.d4_root_cause.why_chain" :key="'d4-'+i" class="why-block">
          <div>↓ Why{{ i + 1 }}: <el-input v-model="step.why" @input="onEdit" /></div>
          <div>→ <el-input v-model="step.answer" type="textarea" :rows="2" @input="onEdit" /></div>
          <el-button link type="danger" @click="removeWhy(i)">删除</el-button>
        </div>
        <el-button size="small" @click="addWhy">添加 Why</el-button>
      </el-collapse-item>

      <el-collapse-item title="D5 永久纠正措施" name="d5">
        <div v-for="(item, i) in content.d5_corrective.items" :key="'d5-'+i" class="list-row">
          <span class="idx">{{ i + 1 }}.</span>
          <el-input v-model="content.d5_corrective.items[i]" @input="onEdit" />
          <el-button link type="danger" @click="removeItem('d5', i)">删除</el-button>
        </div>
        <el-button size="small" @click="addItem('d5')">添加对策</el-button>
      </el-collapse-item>

      <el-collapse-item title="D6 措施验证" name="d6">
        <div class="sub-title">【验收标准】</div>
        <div v-for="(item, i) in content.d6_verification.criteria" :key="'d6-'+i" class="list-row">
          <span class="idx">•</span>
          <el-input v-model="content.d6_verification.criteria[i]" @input="onEdit" />
          <el-button link type="danger" @click="removeItem('d6', i)">删除</el-button>
        </div>
        <el-button size="small" @click="addItem('d6')">添加标准</el-button>
      </el-collapse-item>

      <el-collapse-item title="D7 预防再发" name="d7">
        <div class="sub-title">【预防再发措施】</div>
        <div v-for="(item, i) in content.d7_prevention.items" :key="'d7-'+i" class="list-row">
          <span class="idx">{{ i + 1 }}.</span>
          <el-input v-model="content.d7_prevention.items[i]" @input="onEdit" />
          <el-button link type="danger" @click="removeItem('d7', i)">删除</el-button>
        </div>
        <el-button size="small" @click="addItem('d7')">添加措施</el-button>
      </el-collapse-item>

      <el-collapse-item title="D8 团队表彰与关闭" name="d8">
        <div class="sub-title">【团队成果确认】</div>
        <div v-for="(item, i) in content.d8_closure.confirmations" :key="'d8-'+i" class="list-row">
          <span class="idx">•</span>
          <el-input v-model="content.d8_closure.confirmations[i]" @input="onEdit" />
          <el-button link type="danger" @click="removeItem('d8', i)">删除</el-button>
        </div>
        <el-button size="small" @click="addItem('d8')">添加确认项</el-button>
      </el-collapse-item>
    </el-collapse>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { exportDocx, generateReport, getReport, updateReport } from '../api'

const props = defineProps({ id: String })

const content = ref(emptyContent())
const openPanels = ref(['d1', 'd2', 'd3', 'd4', 'd5', 'd6', 'd7', 'd8'])
const activeSection = ref('d4')
const saving = ref(false)
const generating = ref(false)
const dirty = ref(false)
let saveTimer = null

const sections = [
  { key: 'd1', label: 'D1 团队' },
  { key: 'd2', label: 'D2 问题' },
  { key: 'd3', label: 'D3 遏制' },
  { key: 'd4', label: 'D4 根因' },
  { key: 'd5', label: 'D5 对策' },
  { key: 'd6', label: 'D6 验证' },
  { key: 'd7', label: 'D7 预防' },
  { key: 'd8', label: 'D8 关闭' },
]

function emptyContent() {
  return {
    meta: { part_no: '', customer: '', status: '进行中', summary: '', abnormal_reason: '', c8d_number: '', mes_complaint_id: null },
    d1_team: { content: '' },
    d2_problem: { product: '', phenomenon: '', discovery_process: '', affected_qty: '见追溯报告' },
    d3_containment: { title: '紧急遏制措施（24h内执行）', items: [] },
    d4_root_cause: { defect_phenomenon: '待确认', why_chain: [] },
    d5_corrective: { items: [] },
    d6_verification: { criteria: [] },
    d7_prevention: { items: [] },
    d8_closure: { confirmations: [] },
  }
}

function onEdit() {
  dirty.value = true
  scheduleSave()
}

function scheduleSave() {
  clearTimeout(saveTimer)
  saveTimer = setTimeout(save, 3000)
}

async function load() {
  const data = await getReport(props.id)
  content.value = data.content
  dirty.value = false
}

async function save() {
  if (!dirty.value) return
  saving.value = true
  try {
    const data = await updateReport(props.id, content.value)
    content.value = data.content
    dirty.value = false
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function generateAll() {
  generating.value = true
  try {
    const data = await generateReport(props.id, { action: 'generate_all' })
    content.value = data.content
    dirty.value = false
    ElMessage.success('AI 生成完成')
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '生成失败')
  } finally {
    generating.value = false
  }
}

async function regenerateSection() {
  generating.value = true
  try {
    const data = await generateReport(props.id, {
      action: 'regenerate_section',
      section: activeSection.value,
    })
    content.value = data.content
    dirty.value = false
    ElMessage.success(`${activeSection.value.toUpperCase()} 已重新生成`)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '生成失败')
  } finally {
    generating.value = false
  }
}

async function exportFile() {
  try {
    const resp = await exportDocx(props.id)
    const url = URL.createObjectURL(resp.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `8D_${content.value.meta.part_no || props.id}.docx`
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error('导出失败')
  }
}

function addItem(section) {
  const map = {
    d3: () => content.value.d3_containment.items.push(''),
    d5: () => content.value.d5_corrective.items.push(''),
    d6: () => content.value.d6_verification.criteria.push(''),
    d7: () => content.value.d7_prevention.items.push(''),
    d8: () => content.value.d8_closure.confirmations.push(''),
  }
  map[section]?.()
  onEdit()
}

function removeItem(section, i) {
  const map = {
    d3: content.value.d3_containment.items,
    d5: content.value.d5_corrective.items,
    d6: content.value.d6_verification.criteria,
    d7: content.value.d7_prevention.items,
    d8: content.value.d8_closure.confirmations,
  }
  map[section]?.splice(i, 1)
  onEdit()
}

function addWhy() {
  content.value.d4_root_cause.why_chain.push({ why: '', answer: '' })
  onEdit()
}

function removeWhy(i) {
  content.value.d4_root_cause.why_chain.splice(i, 1)
  onEdit()
}

onMounted(load)
onUnmounted(() => clearTimeout(saveTimer))
</script>

<style scoped>
.page { max-width: 960px; margin: 0 auto; }
.toolbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
.actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.meta-card, .sections { margin-bottom: 16px; background: #161b22; border: 1px solid #30363d; }
.sub-title { color: #8b949e; margin: 8px 0 12px; font-size: 13px; }
.list-row { display: flex; gap: 8px; align-items: center; margin-bottom: 8px; }
.idx { width: 24px; color: #8b949e; }
.why-block { margin-bottom: 12px; padding: 8px; border: 1px solid #30363d; border-radius: 6px; }
:deep(.el-card) { --el-card-bg-color: #161b22; }
:deep(.el-collapse) { --el-collapse-header-bg-color: #161b22; --el-collapse-content-bg-color: #0f1419; border-color: #30363d; }
</style>
