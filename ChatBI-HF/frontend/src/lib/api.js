// API 客户端：Base URL 来自环境变量，令牌不存 localStorage
const BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000'

export async function api(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(data.detail || data.message || `请求失败 ${res.status}`)
  }
  return res.json()
}

export const getMainBoard = () => api('/api/board/main')
export const getDistribution = (metric = 'M11') => api(`/api/metrics/distribution?metric=${metric}`)
export const getLatest = () => api('/api/data/latest')
export const getMetrics = (day) => api(`/api/metrics?day=${day}`)
export const getModelStatus = () => api('/api/chat/model-status')
export const exportBoard = (payload) => api('/api/board/export', { method: 'POST', body: JSON.stringify(payload) })
export const pinCards = (payload) => api('/api/board/pin', { method: 'POST', body: JSON.stringify(payload) })
// V2 设置页
export const getSettings = () => api('/api/settings')
export const saveSettings = (payload) => api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) })
export const getPrompts = () => api('/api/settings/prompts')

// ===== V4 会话管理 =====
export const listConversations = (archived = false) => api(`/api/conversations?archived=${archived}`)
export const createConversation = () => api('/api/conversations', { method: 'POST' })
export const updateConversation = (id, payload) => api(`/api/conversations/${id}`, { method: 'PATCH', body: JSON.stringify(payload) })
export const deleteConversation = (id) => api(`/api/conversations/${id}`, { method: 'DELETE' })
export const deleteAllConversations = () => api('/api/conversations/delete-all', { method: 'POST' })
export const archiveAllConversations = () => api('/api/conversations/archive-all', { method: 'POST' })
export const getConversationMessages = (id) => api(`/api/chat/history/${id}`)

// ===== V4 长期记忆 =====
export const listMemory = () => api('/api/memory')
export const addMemory = (content) => api('/api/memory', { method: 'POST', body: JSON.stringify({ content }) })
export const updateMemory = (id, payload) => api(`/api/memory/${id}`, { method: 'PUT', body: JSON.stringify(payload) })
export const deleteMemory = (id) => api(`/api/memory/${id}`, { method: 'DELETE' })
export const clearMemory = () => api('/api/memory/clear', { method: 'POST' })

// ===== V4 MCP 服务 =====
export const listMcp = () => api('/api/mcp/servers')
export const addMcp = (p) => api('/api/mcp/servers', { method: 'POST', body: JSON.stringify(p) })
export const updateMcp = (id, p) => api(`/api/mcp/servers/${id}`, { method: 'PUT', body: JSON.stringify(p) })
export const deleteMcp = (id) => api(`/api/mcp/servers/${id}`, { method: 'DELETE' })
export const testMcp = (id) => api(`/api/mcp/servers/${id}/test`, { method: 'POST' })
export const testMcpUrl = (p) => api('/api/mcp/test', { method: 'POST', body: JSON.stringify(p) })

// ===== V4 反馈 / 上传 =====
export const submitFeedback = (p) => api('/api/feedback/submit', { method: 'POST', body: JSON.stringify(p) })
export const uploadFile = async (file) => {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(`${BASE}/api/upload`, { method: 'POST', body: fd })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(data.detail || `上传失败 ${res.status}`)
  }
  return res.json()
}
