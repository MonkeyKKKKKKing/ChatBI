import React, { useState } from 'react'
import MainBoard from './pages/MainBoard'
import ChatWorkbench from './pages/ChatWorkbench'

export default function App() {
  const [tab, setTab] = useState('chat')
  return (
    <div className="app">
      <header className="topbar">
        <div className="logo">📊 AI 数据看板</div>
        <nav>
          <button className={tab==='chat'?'active':''} onClick={()=>setTab('chat')}>对话工作台</button>
          <button className={tab==='board'?'active':''} onClick={()=>setTab('board')}>主看板</button>
        </nav>
        <span className="version">v1.0 · 全功能完成 · GLM-4-Flash</span>
      </header>
      <main>
        {tab === 'chat' ? <ChatWorkbench /> : <MainBoard />}
      </main>
    </div>
  )
}
