import React, { useState, useRef, useEffect } from 'react'
import { api, exportBoard, pinCards, createConversation, getConversationMessages,
         uploadFile, submitFeedback } from '../lib/api'
import BoardCard from '../components/BoardCard'
import InsightCard from '../components/InsightCard'
import {
  IconCopy, IconThumbUp, IconThumbDown, IconPaperclip, IconClose,
  IconStop, IconVoiceWave, IconGrid, IconLogo, IconDanger, IconInfo, IconRefresh,
} from '../components/Icons'

const STAGE_LABEL = {
  intent: '正在理解您的问题…',
  metrics_ready: '指标已确定，正在取数…',
  data_loading: '取数渲染中…',
  insight: 'AI 正在解读…',
}

const SUGGESTIONS = [
  '看看功能上线的效果',
  '大盘核心指标',
  '昨天为什么GMV涨了？',
  '有没有潜在的风险？',
]

export default function ChatWorkbench({ convId, onSessionUpdate }) {
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [stage, setStage] = useState('')
  const [toast, setToast] = useState('')
  const [attach, setAttach] = useState(null)   // 上传完成的附件 {name, file_id, preview}
  const [uploading, setUploading] = useState(false)
  const abortRef = useRef(null)
  const scrollRef = useRef(null)
  const fileRef = useRef(null)
  const streamingMsgRef = useRef(-1)
  const sessionRef = useRef(convId || null)    // 当前会话 id = conversation id
  const restoredRef = useRef(false)

  useEffect(() => {
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages, stage])

  // V4: 打开已有会话时恢复历史消息
  useEffect(() => {
    if (restoredRef.current) return
    restoredRef.current = true
    if (!convId) return
    getConversationMessages(convId).then((r) => {
      const restored = (r.messages || []).map((m) => {
        if (m.type === 'board') {
          try {
            const b = JSON.parse(m.content)
            return { role: 'ai', type: 'board', text: '', board: { title: b.board_title, cards: b.cards }, meta: {} }
          } catch { return null }
        }
        return { role: m.role === 'user' ? 'user' : 'ai', type: 'text', text: m.content }
      }).filter(Boolean)
      if (restored.length) setMessages(restored)
    }).catch(() => {})
  }, [convId])

  function notify(msg) {
    setToast(msg)
    setTimeout(() => setToast(''), 3500)
  }

  function patchMsg(idx, patch) {
    setMessages(prev => {
      const next = [...prev]
      if (next[idx]) next[idx] = { ...next[idx], ...patch }
      return next
    })
  }

  async function handleExport(msg) {
    if (!msg.board) return
    try {
      const r = await exportBoard({
        title: msg.board.title, snapshot: msg.meta?.snapshot || '',
        cards: msg.board.cards.filter(Boolean).map(c => ({ name: c.name, value: c.value })),
      })
      notify(`已导出: ${r.filename}`)
    } catch (e) { notify(`导出失败: ${e.message}`) }
  }

  async function handlePin(msg) {
    if (!msg.board) return
    try {
      const metricIds = msg.board.cards.filter(Boolean).map(c => c.metric_id).filter(Boolean)
      const r = await pinCards({ session_id: msg.meta?.session_id || sessionRef.current || '', metric_ids: metricIds, board_title: msg.board.title })
      notify(r.message)
    } catch (e) { notify(`沉淀失败: ${e.message}`) }
  }

  // 消息操作：复制 / 赞 / 踩 / 重新生成（V5.2：文字与看板消息均支持）
  async function act(msg, i, kind) {
    if (kind === 'copy') {
      let text = msg.text
      if (msg.type === 'board') {
        const cards = (msg.board.cards || []).filter(Boolean)
        text = `【${msg.board.title}】\n` + cards.map(c =>
          `· ${c.name || c.metric_id}: ${typeof c.value === 'number' ? c.value : '分布'}（基线 ${c.baseline ?? '—'}）`
        ).join('\n')
      }
      try {
        await navigator.clipboard.writeText(text)
        notify('已复制')
      } catch { notify('复制失败') }
      return
    }
    if (kind === 'regen') {
      // 找到该条 AI 消息之前最近的用户提问，重新发送
      for (let j = i - 1; j >= 0; j--) {
        if (messages[j]?.role === 'user') {
          // 移除该轮（这条 AI 回复及其对应提问）后重新生成
          setMessages(prev => prev.slice(0, j))
          setTimeout(() => send(messages[j].text), 50)
          return
        }
      }
      notify('没有找到原始提问')
      return
    }
    if (kind === 'up') {
      try {
        await submitFeedback({ target_type: 'insight', target_id: msg.meta?.trace_id || `msg-${i}`, rating: 'up' })
        notify('感谢反馈')
        patchMsg(i, { feedback: 'up' })
      } catch (e) { notify(`反馈失败: ${e.message}`) }
      return
    }
    if (kind === 'down') {
      const reason = window.prompt('负反馈需要填写理由（必填），便于定位问题：')
      if (!reason || !reason.trim()) { notify('已取消：负反馈必须填写理由'); return }
      try {
        await submitFeedback({ target_type: 'insight', target_id: msg.meta?.trace_id || `msg-${i}`, rating: 'down', reason: reason.trim() })
        notify('已收到反馈，感谢帮助改进')
        patchMsg(i, { feedback: 'down' })
      } catch (e) { notify(`反馈失败: ${e.message}`) }
    }
  }

  // V4: 附件上传
  async function handleFile(e) {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f) return
    setUploading(true)
    try {
      const r = await uploadFile(f)
      setAttach(r)
      const p = r.preview
      if (p?.shape) notify(`已上传 ${r.name}（${p.shape[0]} 行 × ${p.shape[1]} 列）`)
      else notify(`已上传 ${r.name}`)
    } catch (err) { notify(err.message) }
    finally { setUploading(false) }
  }

  async function send(text) {
    const q = (text ?? question).trim()
    if (!q && !attach) return
    if (loading) return
    setLoading(true)
    setStage('intent')

    // V4: 无会话则先创建（对话历史/标题挂靠）
    if (!sessionRef.current) {
      try {
        const c = await createConversation()
        sessionRef.current = c.id
        onSessionUpdate?.()
      } catch { /* 创建失败也可继续，后端 ensure 兜底 */ }
    }

    // 附件信息附加到问题里让 AI 感知
    let fullQ = q
    let attachInfo = null
    if (attach) {
      const p = attach.preview
      const shape = p?.shape ? `${p.shape[0]} 行 ${p.shape[1]} 列` : ''
      const cols = p?.columns ? `，列：${p.columns.join('/')}` : ''
      fullQ = `${q || '请分析我上传的文件'}\n\n（附件：${attach.name}${shape ? `，${shape}` : ''}${cols}）`
      attachInfo = { name: attach.name, shape }
      setAttach(null)
    }

    setQuestion('')
    setMessages(prev => [...prev, { role: 'user', type: 'text', text: q || '（见附件）', attach: attachInfo }])
    streamingMsgRef.current = -1

    const controller = new AbortController()
    abortRef.current = controller

    try {
      const res = await fetch(`${import.meta.env.VITE_API_BASE || 'http://localhost:8000'}/api/chat/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: fullQ, session_id: sessionRef.current || undefined }),
        signal: controller.signal,
      })
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      let eventName = ''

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
            if (eventName === 'intent') {
              if (data.session_id) sessionRef.current = data.session_id
              setStage('intent')
            } else if (eventName === 'chat_start') {
              setMessages(prev => [...prev, { role: 'ai', type: 'text', text: '' }])
            } else if (eventName === 'text_delta') {
              setStage('')
              setMessages(prev => {
                const next = [...prev]
                const i = next.length - 1
                if (next[i]?.role === 'ai' && next[i].type === 'text') {
                  next[i] = { ...next[i], text: next[i].text + data.delta }
                }
                return next
              })
            } else if (eventName === 'chat_done') {
              if (data.session_id) sessionRef.current = data.session_id
              onSessionUpdate?.()
            } else if (eventName === 'metrics_ready') {
              setStage('metrics_ready')
              setMessages(prev => {
                streamingMsgRef.current = prev.length
                return [...prev, {
                  role: 'ai', type: 'board', text: '',
                  board: { title: data.board_title, cards: [] },
                  meta: { trace_id: data.trace_id, degraded: data.degraded },
                }]
              })
            } else if (eventName === 'data_loading') {
              setStage('data_loading')
              setMessages(prev => {
                const idx = streamingMsgRef.current
                const next = [...prev]
                if (next[idx]?.type === 'board') {
                  const cards = [...(next[idx].board.cards || [])]
                  cards[data.index] = data.card
                  next[idx] = { ...next[idx], board: { ...next[idx].board, cards } }
                }
                return next
              })
            } else if (eventName === 'insight') {
              setStage('insight')
            } else if (eventName === 'done') {
              setStage('')
              if (data.session_id) sessionRef.current = data.session_id
              const idx = streamingMsgRef.current
              setMessages(prev => {
                const next = [...prev]
                if (next[idx]?.type === 'board') {
                  next[idx] = {
                    ...next[idx],
                    board: data.board,
                    meta: { ...next[idx].meta, ...data },
                  }
                }
                return next
              })
              api('/api/chat/interpret', {
                method: 'POST', body: JSON.stringify({ day: data.snapshot }),
              }).then(r => patchMsg(idx, { insight: r })).catch(() => {})
              onSessionUpdate?.()
            }
            eventName = ''
          }
        }
      }
    } catch (e) {
      if (e.name !== 'AbortError') {
        setMessages(prev => [...prev, { role: 'ai', type: 'text', text: `请求失败: ${e.message}` }])
      }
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

  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  return (
    <div className="chat-page">
      {toast && <div className="toast">{toast}</div>}
      <div className="chat-scroll" ref={scrollRef}>
        {messages.length === 0 && (
          <div className="welcome">
            <div className="welcome-logo">析</div>
            <h1>我能帮助你什么？</h1>
            <p>你的电商数据分析师。可以随便聊，也可以问数据——问到点子上我就给你出看板。</p>
            <div className="suggest-list">
              {SUGGESTIONS.map(s => (
                <button className="suggest-chip" key={s} onClick={() => send(s)}>{s}</button>
              ))}
            </div>
          </div>
        )}
        {messages.length > 0 && (
          <div className="chat-inner">
            {messages.map((m, i) => (
              m.role === 'user' ? (
                <div className="msg-row user" key={i}>
                  <div className="bubble-user">
                    {m.text}
                    {m.attach && (
                      <div className="attach-chip"><IconPaperclip size={12} /> {m.attach.name}{m.attach.shape ? `（${m.attach.shape}）` : ''}</div>
                    )}
                  </div>
                </div>
              ) : (
                <div className="msg-row" key={i}>
                  <div className="avatar ai">析</div>
                  <div className="ai-body">
                    {m.type === 'text' && m.text}
                    {m.type === 'text' && !m.text && loading && (
                      <div className="thinking"><span className="spinner" />思考中…</div>
                    )}
                    {m.type === 'board' && (
                      <div className="embed-board">
                        <div className="embed-board-head">
                          <h3><IconGrid size={15} /> {m.board.title}</h3>
                          {/* V5.2: 置信度徽章上提到看板标题行，一眼可见 */}
                          {m.insight?.display?.badge && (
                            <span className={`confidence-badge ${m.insight.display.badge_color}`} title={`置信度：${m.insight.display.badge}`}>
                              {m.insight.display.badge}
                            </span>
                          )}
                          {m.meta?.trace_id && <span className="hint">trace: {m.meta.trace_id.slice(0, 8)}</span>}
                        </div>
                        <div className="embed-grid">
                          {m.board.cards.filter(Boolean).map((c, j) => <BoardCard key={j} card={c} />)}
                        </div>
                        {m.insight?.display?.show_conclusion && (
                          <div style={{ marginTop: 12 }}>
                            <div className="ai-header">
                              <b><IconLogo size={15} /> AI 解读</b>
                              <span className={`confidence-badge ${m.insight.display.badge_color}`}>{m.insight.display.badge}</span>
                            </div>
                            {m.insight.display.notice && <p className="insight-notice"><IconInfo size={12} /> {m.insight.display.notice}</p>}
                            <InsightCard insight={m.insight} compact />
                            <details className="trace-panel">
                              <summary>溯源（{m.insight.evidence.length} 条证据）</summary>
                              <ul>{m.insight.evidence.map(e => <li key={e.metric_id}>{e.name}: {typeof e.value === 'object' ? '分布' : e.value}</li>)}</ul>
                            </details>
                          </div>
                        )}
                        {m.insight?.display?.show_conclusion === false && (
                          <div className="insight-low" style={{ marginTop: 12 }}>
                            <p><IconDanger size={13} style={{ color: '#d93025' }} /> {m.insight.display.warning}</p>
                          </div>
                        )}
                        <div className="embed-actions">
                          <button className="btn-ghost" onClick={() => handleExport(m)}>导出 HTML</button>
                          <button className="btn-ghost" onClick={() => handlePin(m)}>沉淀到主看板</button>
                        </div>
                      </div>
                    )}
                    {m.type === 'board' && loading && stage && (
                      <div className="thinking" style={{ marginTop: 8 }}>
                        <span className="spinner" />{STAGE_LABEL[stage] || '处理中…'}
                      </div>
                    )}
                    {/* V5.2: 统一操作行——文字/看板消息均有：复制 / 赞 / 踩 / 重新生成（Figma 原版图标） */}
                    {!loading && (m.type === 'text' ? m.text : true) && (
                      <div className="msg-actions">
                        <button className="action-icon" title="复制" onClick={() => act(m, i, 'copy')}><IconCopy size={14} /></button>
                        <button className={`action-icon ${m.feedback === 'up' ? 'done' : ''}`} title="赞" onClick={() => act(m, i, 'up')}><IconThumbUp size={14} /></button>
                        <button className={`action-icon ${m.feedback === 'down' ? 'done' : ''}`} title="踩（需填理由）" onClick={() => act(m, i, 'down')}><IconThumbDown size={14} /></button>
                        <button className="action-icon" title="重新生成" onClick={() => act(m, i, 'regen')}><IconRefresh size={14} /></button>
                      </div>
                    )}
                  </div>
                </div>
              )
            ))}
            {loading && stage === 'intent' && (
              <div className="msg-row">
                <div className="avatar ai">析</div>
                <div className="ai-body">
                  <div className="thinking"><span className="spinner" />{STAGE_LABEL.intent}</div>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      <div className="input-zone">
        {attach && (
          <div className="attach-draft">
            <div className="chip">
              <IconPaperclip size={12} /> {attach.name}
              <button onClick={() => setAttach(null)}><IconClose size={11} /> 移除</button>
            </div>
          </div>
        )}
        <div className="input-box">
          <button className="upload-btn" title="上传文件（csv/tsv/json/txt，≤5MB）"
                  onClick={() => fileRef.current?.click()} disabled={loading || uploading}>
            {uploading ? '…' : <IconPaperclip size={16} />}
          </button>
          <input ref={fileRef} type="file" accept=".csv,.tsv,.json,.txt" hidden onChange={handleFile} />
          <textarea
            rows={1}
            value={question}
            onChange={e => setQuestion(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="输入你的问题，Enter 发送，Shift+Enter 换行…"
            disabled={loading}
          />
          {loading
            ? <button className="send-btn stop" onClick={cancel} title="取消"><IconStop size={16} /></button>
            : <button className="send-btn" onClick={() => send()} title="发送" disabled={!question.trim() && !attach}><IconVoiceWave size={18} /></button>}
        </div>
        <p className="input-hint">小析可能会出错，重要数字请点「溯源」核对 · AI 只决定看什么，数值均由代码计算</p>
      </div>
    </div>
  )
}
