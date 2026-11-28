import React, { useEffect, useState, useCallback } from 'react'
import ChatWorkbench from './pages/ChatWorkbench'
import MainBoard from './pages/MainBoard'
import SettingsModal from './pages/Settings'
import { getModelStatus, listConversations, updateConversation, deleteConversation } from './lib/api'
import {
  IconSidebar, IconGrid, IconEdit, IconArchive, IconTrash, IconGear, IconChevronDown,
} from './components/Icons'

export default function App() {
  const [tab, setTab] = useState('chat')
  const [model, setModel] = useState('')
  const [mode, setMode] = useState('mock')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [convs, setConvs] = useState([])
  const [convId, setConvId] = useState(null)
  const [chatKey, setChatKey] = useState(0)  // 切换会话时强制重建对话页
  const [confirmDel, setConfirmDel] = useState(null)  // 待删除的会话 id

  const refreshModel = useCallback(() => {
    getModelStatus().then((s) => { setModel(s.model); setMode(s.mode) }).catch(() => {})
  }, [])

  const refreshConvs = useCallback(() => {
    listConversations().then((r) => setConvs(r.conversations)).catch(() => {})
  }, [])

  useEffect(() => { refreshModel(); refreshConvs() }, [refreshModel, refreshConvs])

  function newChat() {
    setConvId(null)
    setTab('chat')
    setChatKey((k) => k + 1)
  }

  function openConv(c) {
    setConvId(c.id)
    setTab('chat')
    setChatKey((k) => k + 1)
  }

  async function archiveConv(e, id) {
    e.stopPropagation()
    try { await updateConversation(id, { archived: true }); refreshConvs() } catch {}
  }

  function askDelete(e, id) {
    e.stopPropagation()
    setConfirmDel(id)
  }

  async function doDelete() {
    if (!confirmDel) return
    try {
      await deleteConversation(confirmDel)
      if (confirmDel === convId) newChat()
      refreshConvs()
    } catch {}
    setConfirmDel(null)
  }

  // 会话有新消息/标题后由 ChatWorkbench 回调刷新侧栏
  const onSessionUpdate = useCallback(() => { refreshConvs() }, [refreshConvs])

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="side-logo">
          <span className="logo-dot">析</span>
          <span className="side-text">小析 · AI 数据看板</span>
          <span className="side-caret"><IconChevronDown size={14} /></span>
        </div>
        <button className="side-new" onClick={newChat}>
          <IconEdit size={16} /><span className="side-text">新对话</span>
        </button>
        <nav className="side-nav">
          <button className={`side-item ${tab === 'chat' ? 'active' : ''}`} onClick={() => setTab('chat')}>
            <IconSidebar size={15} /><span className="side-text">对话工作台</span>
          </button>
          <button className={`side-item ${tab === 'board' ? 'active' : ''}`} onClick={() => setTab('board')}>
            <IconGrid size={15} /><span className="side-text">主看板</span>
          </button>
        </nav>
        <div className="conv-section">
          <div className="conv-label">对话</div>
          <div className="conv-list">
            {convs.length === 0 && <div className="conv-empty">暂无历史对话</div>}
            {convs.map((c) => (
              <button key={c.id} className={`conv-item ${c.id === convId ? 'active' : ''}`} onClick={() => openConv(c)}>
                <span className="conv-title">{c.title || '新对话'}</span>
                <span className="conv-actions">
                  <span className="conv-action-btn" title="归档" onClick={(e) => archiveConv(e, c.id)}><IconArchive size={14} /></span>
                  <span className="conv-action-btn" title="删除" onClick={(e) => askDelete(e, c.id)}><IconTrash size={14} /></span>
                </span>
              </button>
            ))}
          </div>
        </div>
        <div className="side-foot">
          <span className="side-model">
            <span className={mode === 'real' ? 'dot-live' : 'dot-mock'} />
            <span className="side-text">{model || '模型未配置'}</span>
          </span>
          <button className="side-settings" onClick={() => setSettingsOpen(true)}>
            <IconGear size={16} /><span className="side-text">设置</span>
          </button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div>
            <div className="topbar-title">{tab === 'chat' ? '对话工作台' : '核心指标主看板'}</div>
            <div className="topbar-sub">模型 {model || '未配置'} · {mode === 'real' ? '真实模型在线' : '未配置 Key'}</div>
          </div>
          <div className="topbar-avatar">析</div>
        </header>
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          {tab === 'chat' && <ChatWorkbench key={chatKey} convId={convId} onSessionUpdate={onSessionUpdate} />}
          {tab === 'board' && <MainBoard />}
        </div>
      </main>

      {settingsOpen && (
        <SettingsModal
          onClose={() => { setSettingsOpen(false); refreshModel() }}
          onDanger={() => { refreshConvs(); newChat() }}
        />
      )}

      {confirmDel && (
        <div className="confirm-box" onClick={() => setConfirmDel(null)}>
          <div className="confirm-card" onClick={(e) => e.stopPropagation()}>
            <h3>删除这条对话？</h3>
            <p>删除后该对话的全部消息将无法恢复。</p>
            <div className="confirm-btns">
              <button className="btn-sm" onClick={() => setConfirmDel(null)}>取消</button>
              <button className="btn-sm danger" onClick={doDelete}>删除</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
