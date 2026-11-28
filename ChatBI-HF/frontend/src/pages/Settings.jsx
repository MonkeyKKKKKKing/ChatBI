import React, { useState, useEffect } from 'react'
import { getSettings, saveSettings, getPrompts,
         listConversations, updateConversation, deleteConversation, deleteAllConversations, archiveAllConversations,
         listMemory, addMemory, updateMemory, deleteMemory, clearMemory,
         listMcp, addMcp, deleteMcp, testMcp, testMcpUrl } from '../lib/api'
import {
  IconGear, IconProfile, IconApps, IconUser, IconDanger, IconClose,
} from '../components/Icons'

const TABS = [
  { id: 'general', icon: IconGear, label: '通用' },
  { id: 'model', icon: IconProfile, label: '模型与密钥' },
  { id: 'mcp', icon: IconApps, label: 'MCP 服务' },
  { id: 'memory', icon: IconUser, label: '长期记忆' },
  { id: 'danger', icon: IconDanger, label: '危险区', warn: true },
]

export default function SettingsModal({ onClose, onDanger }) {
  const [tab, setTab] = useState('general')
  const [toast, setToast] = useState('')

  function notify(msg) {
    setToast(msg)
    setTimeout(() => setToast(''), 3000)
  }

  return (
    <div className="modal-mask" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} style={{ position: 'relative' }}>
        <button className="modal-close" onClick={onClose}><IconClose size={16} /></button>
        <div className="modal-side">
          <h2>Settings</h2>
          {TABS.map((t) => {
            const TabIcon = t.icon
            return (
              <button key={t.id} className={`modal-tab ${tab === t.id ? 'active' : ''}`} onClick={() => setTab(t.id)}>
                <TabIcon size={15} style={t.warn ? { color: '#dc2626' } : {}} />
                <span style={t.warn ? { color: '#dc2626' } : {}}>{t.label}</span>
              </button>
            )
          })}
        </div>
        <div className="modal-body">
          {tab === 'general' && <GeneralTab notify={notify} />}
          {tab === 'model' && <ModelTab notify={notify} />}
          {tab === 'mcp' && <McpTab notify={notify} />}
          {tab === 'memory' && <MemoryTab notify={notify} />}
          {tab === 'danger' && <DangerTab notify={notify} onDanger={onDanger} />}
        </div>
      </div>
      {toast && <div className="toast">{toast}</div>}
    </div>
  )
}

/* ===== 通用：归档对话管理 ===== */
function GeneralTab({ notify }) {
  const [archived, setArchived] = useState([])
  const [confirm, setConfirm] = useState(null)  // {title, desc, action}

  function load() {
    listConversations(true).then((r) => setArchived(r.conversations)).catch(() => {})
  }
  useEffect(load, [])

  async function unarchive(id) {
    await updateConversation(id, { archived: false })
    notify('已恢复到对话列表')
    load()
  }
  async function remove(id) {
    await deleteConversation(id)
    notify('已彻底删除')
    load()
  }

  return (
    <div>
      <h3 style={{ fontSize: 15, marginBottom: 6 }}>归档对话</h3>
      <p className="hint" style={{ marginBottom: 10 }}>在左侧会话列表悬停可归档对话；归档后不显示在列表，可在此恢复或彻底删除。</p>
      {archived.length === 0 && <p className="hint">暂无归档对话</p>}
      <div className="m-list">
        {archived.map((c) => (
          <div className="m-item" key={c.id}>
            <span className="m-content">{c.title || '新对话'}</span>
            <span className="m-source">{c.messages} 条消息</span>
            <span className="m-actions">
              <button onClick={() => unarchive(c.id)}>恢复</button>
              <button className="del" onClick={() => remove(c.id)}>删除</button>
            </span>
          </div>
        ))}
      </div>
      {archived.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <button className="btn-sm" onClick={() => setConfirm({
            title: '归档全部对话？', desc: '当前所有对话都会从左侧列表隐藏，可在本页恢复。',
            action: async () => { await archiveAllConversations(); load(); onOk() },
          })}>归档全部对话</button>
        </div>
      )}
      {confirm && (
        <ConfirmBox title={confirm.title} desc={confirm.desc}
          onCancel={() => setConfirm(null)}
          onOk={async () => { await confirm.action(); setConfirm(null) }} />
      )}
    </div>
  )
  function onOk() { notify('已归档全部对话') }
}

/* ===== 模型与密钥 ===== */
function ModelTab({ notify }) {
  const [settings, setSettings] = useState(null)
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [saving, setSaving] = useState(false)
  const [prompts, setPrompts] = useState([])
  const [openPrompt, setOpenPrompt] = useState(null)

  useEffect(() => {
    getSettings().then((s) => { setSettings(s); setModel(s.llm_model || ''); setBaseUrl(s.llm_base_url || '') }).catch(() => {})
    getPrompts().then((r) => setPrompts(r.prompts)).catch(() => {})
  }, [])

  async function handleSave() {
    setSaving(true)
    try {
      const payload = { llm_model: model, llm_base_url: baseUrl }
      if (apiKey.trim() && !apiKey.includes('****')) payload.llm_api_key = apiKey.trim()
      const r = await saveSettings(payload)
      notify(`已保存（当前模型: ${r.llm_model}）`)
      setApiKey('')
      setSettings(await getSettings())
    } catch (e) { notify(`保存失败: ${e.message}`) }
    finally { setSaving(false) }
  }

  return (
    <div>
      <h3 style={{ fontSize: 15, marginBottom: 10 }}>模型与密钥</h3>
      <div className="settings-status">
        模式：{settings?.has_api_key ? <span className="tag-ok">● 真实模型在线</span> : <span className="tag-warn">● 未配置 Key（mock 模式）</span>}
        <span className="field-note-inline">　当前 Key：{settings?.api_key_masked || '未设置'}</span>
      </div>
      <div className="settings-field">
        <label>模型</label>
        <select value={model} onChange={(e) => setModel(e.target.value)}>
          {(settings?.available_models || [{ id: model, name: model }]).map((m) => (
            <option key={m.id} value={m.id}>{m.name}{m.free ? '（免费）' : '（计费）'} — {m.note}</option>
          ))}
        </select>
      </div>
      <div className="settings-field">
        <label>API Key（智谱）</label>
        <input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)}
               placeholder={settings?.has_api_key ? '已配置（输入新值可覆盖）' : '粘贴你的智谱 API Key'} />
      </div>
      <div className="settings-field">
        <label>Base URL</label>
        <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://open.bigmodel.cn/api/paas/v4" />
      </div>
      <button className="btn-primary" onClick={handleSave} disabled={saving}>{saving ? '保存中…' : '保存'}</button>
      <p className="field-note">Key 只写不回读，界面仅显示脱敏掩码；修改立即生效，无需重启。</p>

      <h3 style={{ fontSize: 15, margin: '22px 0 4px' }}>内置提示词（只读）</h3>
      <div className="prompt-list">
        {prompts.map((p) => (
          <div className="prompt-item" key={p.file}>
            <button className="prompt-toggle" onClick={() => setOpenPrompt(openPrompt === p.file ? null : p.file)}>
              <b>{p.name}</b>
              <span className="tag-version">{p.version}</span>
              <span className="prompt-scene">{p.scene}</span>
              <span className="prompt-arrow">{openPrompt === p.file ? '收起 ▲' : '展开 ▼'}</span>
            </button>
            {openPrompt === p.file && <pre className="prompt-content">{p.content}</pre>}
          </div>
        ))}
      </div>
    </div>
  )
}

/* ===== MCP 服务 ===== */
function McpTab({ notify }) {
  const [servers, setServers] = useState([])
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [testing, setTesting] = useState(null)  // 正在测试的 server id 或 'new'
  const [tools, setTools] = useState({})        // id -> tools

  function load() { listMcp().then((r) => setServers(r.servers)).catch(() => {}) }
  useEffect(load, [])

  async function handleAdd() {
    if (!name.trim() || !url.trim()) { notify('名称和 URL 都必填'); return }
    setTesting('new')
    try {
      const r = await testMcpUrl({ name, url })
      if (!r.ok) { notify(`连接失败：${r.error}（仍可保存配置）`) }
      else notify(`连接成功，发现 ${r.tools.length} 个工具`)
      await addMcp({ name, url })
      setName(''); setUrl(''); load()
    } catch (e) { notify(e.message) }
    finally { setTesting(null) }
  }

  async function handleTest(id) {
    setTesting(id)
    try {
      const r = await testMcp(id)
      if (r.ok) { setTools((t) => ({ ...t, [id]: r.tools })); notify(`连接成功，${r.tools.length} 个工具`) }
      else notify(`连接失败：${r.error}`)
      load()
    } catch (e) { notify(e.message) }
    finally { setTesting(null) }
  }

  async function handleRemove(id) {
    await deleteMcp(id); load(); notify('已删除')
  }

  return (
    <div>
      <h3 style={{ fontSize: 15, marginBottom: 6 }}>MCP 服务</h3>
      <p className="hint" style={{ marginBottom: 12 }}>接入外部 MCP 工具服务器（JSON-RPC over HTTP / streamable-http）。添加时自动测试连接并列出工具。</p>
      <div className="inline-form">
        <input placeholder="名称，如：天气工具" value={name} onChange={(e) => setName(e.target.value)} />
        <input placeholder="URL，如：https://example.com/mcp" value={url} onChange={(e) => setUrl(e.target.value)} />
        <button className="btn-sm dark" onClick={handleAdd} disabled={testing === 'new'}>
          {testing === 'new' ? '测试中…' : '添加'}
        </button>
      </div>
      {servers.length === 0 && <p className="hint">还没有配置 MCP 服务</p>}
      <div className="m-list">
        {servers.map((s) => (
          <div className="m-item" key={s.id} style={{ alignItems: 'flex-start', flexWrap: 'wrap' }}>
            <span className="m-content">
              <b>{s.name}</b>
              <div className="tools-note">{s.url}</div>
              {tools[s.id]?.length > 0 && (
                <div className="tools-note">工具：{tools[s.id].map((t) => t.name).join('、')}</div>
              )}
              {!tools[s.id] && s.tools?.length > 0 && (
                <div className="tools-note">工具：{s.tools.map((t) => t.name).join('、')}</div>
              )}
            </span>
            <span className={`status-chip ${s.status}`}>{s.status === 'ok' ? '在线' : s.status === 'error' ? '连接失败' : '未测试'}</span>
            <span className="m-actions">
              <button onClick={() => handleTest(s.id)}>{testing === s.id ? '测试中…' : '测试连接'}</button>
              <button className="del" onClick={() => handleRemove(s.id)}>删除</button>
            </span>
          </div>
        ))}
      </div>
      <p className="field-note">当前支持 HTTP 传输（JSON-RPC 2.0）。stdio 本地进程类型暂不支持；工具调用编排将在后续版本接入对话链路。</p>
    </div>
  )
}

/* ===== 长期记忆 ===== */
function MemoryTab({ notify }) {
  const [items, setItems] = useState([])
  const [draft, setDraft] = useState('')

  function load() { listMemory().then((r) => setItems(r.memories)).catch(() => {}) }
  useEffect(load, [])

  async function handleAdd() {
    if (!draft.trim()) return
    const r = await addMemory(draft.trim())
    if (!r.ok) { notify(r.message); return }
    setDraft(''); load(); notify('已添加')
  }
  async function toggle(m) { await updateMemory(m.id, { active: !m.active }); load() }
  async function remove(m) { await deleteMemory(m.id); load() }

  return (
    <div>
      <h3 style={{ fontSize: 15, marginBottom: 6 }}>长期记忆</h3>
      <p className="hint" style={{ marginBottom: 12 }}>
        AI 在每轮对话后自动提炼你的习惯与偏好（关注指标、分析偏好、角色场景等），存在这里，并在之后所有对话中生效。你也可以手动添加或停用某条。
      </p>
      <div className="inline-form">
        <input placeholder="手动添加一条记忆，如：习惯看 7 日窗口" value={draft}
               onChange={(e) => setDraft(e.target.value)}
               onKeyDown={(e) => e.key === 'Enter' && handleAdd()} />
        <button className="btn-sm dark" onClick={handleAdd}>添加</button>
      </div>
      {items.length === 0 && <p className="hint">暂无记忆——多聊几轮，AI 会自动提炼。</p>}
      <div className="m-list">
        {items.map((m) => (
          <div className="m-item" key={m.id}>
            <span className="m-content" style={{ opacity: m.active ? 1 : 0.45, textDecoration: m.active ? 'none' : 'line-through' }}>
              {m.content}
            </span>
            <span className="m-source">{m.source === 'ai' ? 'AI 提炼' : '手动'}</span>
            <span className="m-actions">
              <button onClick={() => toggle(m)}>{m.active ? '停用' : '启用'}</button>
              <button className="del" onClick={() => remove(m)}>删除</button>
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

/* ===== 危险区 ===== */
function DangerTab({ notify, onDanger }) {
  const [confirm, setConfirm] = useState(null)

  return (
    <div>
      <h3 style={{ fontSize: 15, marginBottom: 6, color: '#dc2626' }}>危险区</h3>
      <p className="hint" style={{ marginBottom: 12 }}>以下操作不可恢复，执行前会二次确认。</p>
      <div className="row-item">
        <span className="row-label">删除全部对话<span className="row-desc">清空所有会话消息与历史列表</span></span>
        <button className="btn-sm danger" onClick={() => setConfirm({
          title: '删除全部对话？', desc: '所有会话与消息将被彻底删除，无法恢复。',
          action: async () => { await deleteAllConversations(); onDanger?.(); notify('已删除全部对话') },
        })}>删除全部</button>
      </div>
      <div className="row-item">
        <span className="row-label">清空长期记忆<span className="row-desc">删除全部用户习惯记忆，AI 将重新学习</span></span>
        <button className="btn-sm danger" onClick={() => setConfirm({
          title: '清空长期记忆？', desc: '全部记忆（含 AI 提炼）将被删除。',
          action: async () => { await clearMemory(); notify('已清空长期记忆') },
        })}>清空</button>
      </div>
      {confirm && (
        <ConfirmBox title={confirm.title} desc={confirm.desc}
          onCancel={() => setConfirm(null)}
          onOk={async () => { await confirm.action(); setConfirm(null) }} />
      )}
    </div>
  )
}

function ConfirmBox({ title, desc, onOk, onCancel }) {
  return (
    <div className="confirm-box" onClick={onCancel}>
      <div className="confirm-card" onClick={(e) => e.stopPropagation()}>
        <h3>{title}</h3>
        <p>{desc}</p>
        <div className="confirm-btns">
          <button className="btn-sm" onClick={onCancel}>取消</button>
          <button className="btn-sm dark" onClick={onOk}>确认</button>
        </div>
      </div>
    </div>
  )
}
