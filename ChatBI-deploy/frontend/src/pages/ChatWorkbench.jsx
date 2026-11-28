import React, { useState, useRef } from 'react'
import { api, getModelStatus, exportBoard, pinCards } from '../lib/api'
import BoardCard from '../components/BoardCard'

const STAGE_LABEL = {
  intent: '正在理解您的分析意图…',
  metrics_ready: '指标已确定，先给您看命中的指标',
  data_loading: '取数渲染中…',
  insight: 'AI 正在解读…',
  done: '完成',
}

export default function ChatWorkbench() {
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState([])
  const [stage, setStage] = useState('')
  const [board, setBoard] = useState(null)
  const [meta, setMeta] = useState(null)
  const [loading, setLoading] = useState(false)
  const [modelStatus, setModelStatus] = useState(null)
  const [insight, setInsight] = useState(null)
  const [toast, setToast] = useState('')
  const abortRef = useRef(null)

  function notify(msg) {
    setToast(msg)
    setTimeout(() => setToast(''), 3500)
  }

  async function handleExport() {
    if (!board) return
    try {
      const r = await exportBoard({
        title: board.title, snapshot: meta?.snapshot || '',
        cards: board.cards.filter(Boolean).map(c => ({ name: c.name, value: c.value })),
      })
      notify(`已导出: ${r.filename}`)
    } catch (e) { notify(`导出失败: ${e.message}`) }
  }

  async function handlePin() {
    if (!board) return
    try {
      const metricIds = meta?.metrics?.map(m => m.metric_id).filter(Boolean) || []
      const r = await pinCards({ session_id: meta?.session_id || '', metric_ids: metricIds, board_title: board.title })
      notify(r.message)
    } catch (e) { notify(`沉淀失败: ${e.message}`) }
  }

  React.useEffect(() => {
    getModelStatus().then(setModelStatus).catch(() => {})
  }, [])

  async function send() {
    if (!question.trim() || loading) return
    const q = question.trim()
    setMessages(prev => [...prev, { role: 'user', text: q }])
    setQuestion('')
    setLoading(true)
    setBoard(null)
    setInsight(null)
    setStage('intent')

    const controller = new AbortController()
    abortRef.current = controller

    try {
      const res = await fetch(`${import.meta.env.VITE_API_BASE || 'http://localhost:8000'}/api/chat/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: q }),
        signal: controller.signal,
      })
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      let eventName = ''
      const localCards = []

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop()
        for (const line of lines) {
          if (line.startsWith('event: ')) { eventName = line.slice(7).trim(); continue }
          if (line.startsWith('data: ') && eventName) {
            const data = JSON.parse(line.slice(6))
            setStage(eventName)
            if (eventName === 'metrics_ready') {
              setMeta({ title: data.board_title, metrics: data.cards, trace_id: data.trace_id, degraded: data.degraded })
            } else if (eventName === 'data_loading') {
              localCards[data.index] = data.card
              setBoard({ title: meta?.title || '数据看板', cards: [...localCards] })
            } else if (eventName === 'insight') {
              // 解读在临时看板中随生成自动完成，结果随 done 一起展示；此处只记 trace
              setMeta(prev => ({ ...prev, insight_trace: data.trace_id }))
              setStage('insight')
            } else if (eventName === 'done') {
              setBoard(data.board)
              setMeta(prev => ({ ...prev, ...data, metrics: data.board.cards }))
              // 临时看板：解读随生成自动完成（PRD 决议），异步拉取解读结果
              api('/api/chat/interpret', {
                method: 'POST', body: JSON.stringify({ day: data.snapshot }),
              }).then(r => setInsight(r)).catch(() => {})
            }
            eventName = ''
          }
        }
      }
    } catch (e) {
      if (e.name !== 'AbortError') setMessages(prev => [...prev, { role: 'ai', text: `请求失败: ${e.message}` }])
    } finally {
      setLoading(false)
      setStage('')
    }
  }

  function cancel() {
    abortRef.current?.abort()
    setLoading(false)
    setStage('')
  }

  return (
    <div className="chat-workbench">
      {toast && <div className="toast">{toast}</div>}
      <div className="chat-left">
        <div className="chat-meta">
          <span className="mode-badge">{modelStatus?.mode === 'real' ? `模型: ${modelStatus.model}` : 'MOCK 模式（无需 Key）'}</span>
          {meta?.degraded && <span className="tag-proxy">降级输出</span>}
        </div>
        <div className="chat-messages">
          {messages.length === 0 && (
            <div className="chat-empty">
              <h3>AI 数据看板工作台</h3>
              <p className="hint">试试问：看看功能上线的效果 / 大盘核心指标 / 用户维度分析</p>
            </div>
          )}
          {messages.map((m, i) => (
            <div className={`chat-msg ${m.role}`} key={i}>
              <span className="msg-role">{m.role === 'user' ? '你' : 'AI'}</span>
              <div className="msg-body">{m.text}</div>
            </div>
          ))}
          {loading && <div className="chat-stage"><span className="spinner" />{STAGE_LABEL[stage] || '处理中…'}</div>}
        </div>
        <div className="chat-input-row">
          <input value={question} onChange={e => setQuestion(e.target.value)}
                 onKeyDown={e => e.key === 'Enter' && send()} placeholder="输入你想看的数据…" disabled={loading} />
          {loading ? <button onClick={cancel}>取消</button> : <button onClick={send}>发送</button>}
        </div>
      </div>
      <div className="chat-right">
        <div className="preview-header">
          <h3>临时看板预览</h3>
          {meta?.trace_id && <span className="trace-id">trace: {meta.trace_id.slice(0, 8)}</span>}
        </div>
        {!board && <div className="preview-empty"><p className="hint">看板将在对话生成后在此实时呈现</p></div>}
        {board && (
          <div className="preview-board">
            <h2>{board.title}</h2>
            <div className="board-grid">
              {board.cards.filter(Boolean).map((c, i) => <BoardCard key={i} card={c} />)}
            </div>
            {insight?.display?.show_conclusion && (
              <div className="inline-insight">
                <div className="inline-insight-head">
                  <b>🤖 AI 解读</b>
                  <span className={`confidence-badge ${insight.display.badge_color}`}>{insight.display.badge}</span>
                </div>
                {insight.display.notice && <p className="insight-notice">ℹ️ {insight.display.notice}</p>}
                <p><b>整体：</b>{insight.interpretation.layers.overall}</p>
                <p><b>风险：</b>{insight.interpretation.layers.hidden_risk}</p>
                <details className="trace-panel"><summary>溯源（{insight.evidence.length} 条证据）</summary>
                  <ul>{insight.evidence.map(e => <li key={e.metric_id}>{e.name}: {typeof e.value === 'object' ? '分布' : e.value}</li>)}</ul>
                </details>
              </div>
            )}
            {insight?.display?.show_conclusion === false && (
              <div className="insight-low"><p>⚠️ {insight.display.warning}</p></div>
            )}
            <div className="preview-actions">
              <button className="btn-minor" onClick={handleExport}>导出 HTML</button>
              <button className="btn-minor" onClick={handlePin}>沉淀到主看板</button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
