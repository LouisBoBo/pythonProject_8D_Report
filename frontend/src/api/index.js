import axios from 'axios'

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 300000,
})

export const checkHealth = () =>
  axios.get('/health', { timeout: 5000 }).then((r) => r.data)

export const listReports = () => api.get('/reports').then((r) => r.data)
export const getReport = (id) => api.get(`/reports/${id}`).then((r) => r.data)
export const createReport = (mesComplaintId) =>
  api.post('/reports', { mes_complaint_id: mesComplaintId }).then((r) => r.data)

export const quickGenerateReport = (partNo, abnormalReason) =>
  api
    .post('/reports/quick-generate', {
      part_no: partNo,
      abnormal_reason: abnormalReason,
    })
    .then((r) => r.data)

/** LangGraph 试跑：不落库，返回评分与 round_logs */
export const agentRunPreview = (partNo, abnormalReason, maxAgentRounds = null) =>
  api
    .post('/reports/agent-run-preview', {
      part_no: partNo,
      abnormal_reason: abnormalReason,
      ...(maxAgentRounds != null ? { max_agent_rounds: maxAgentRounds } : {}),
    })
    .then((r) => r.data)

export const updateReport = (id, content) =>
  api.patch(`/reports/${id}`, { content }).then((r) => r.data)
export const generateReport = (id, payload) =>
  api.post(`/reports/${id}/generate`, payload).then((r) => r.data)
export const exportDocx = (id) =>
  api.get(`/reports/${id}/export/docx`, { responseType: 'blob' })

export const getPartDataBundle = (partNo, abnormalReason = '') =>
  api
    .get('/mes/data-bundle', {
      params: { part_no: partNo, abnormal_reason: abnormalReason },
    })
    .then((r) => r.data)

export const listComplaints = (params) =>
  api.get('/mes/complaints', { params }).then((r) => r.data)

export default api
