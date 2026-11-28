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
export const getLatest = () => api('/api/data/latest')
export const getMetrics = (day) => api(`/api/metrics?day=${day}`)
export const getModelStatus = () => api('/api/chat/model-status')
export const exportBoard = (payload) => api('/api/board/export', { method: 'POST', body: JSON.stringify(payload) })
export const pinCards = (payload) => api('/api/board/pin', { method: 'POST', body: JSON.stringify(payload) })
