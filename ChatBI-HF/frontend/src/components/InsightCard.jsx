import React from 'react'
import { IconLogo, IconInfo } from './Icons'

/* AI 解读 v2 卡片（交接文档 §6.3）：
   headline 置顶 → why 归因列表（强度点）→ watch_risks → actions（优先级标签）。
   旧 v1 结构（layers）自动兜底渲染，保证 API 兼容期不空窗。 */

const STRENGTH_DOT = { strong: '#1f2329', medium: '#9aa0a6', weak: 'transparent' }
const PRIORITY_LABEL = { high: '高', medium: '中', low: '低' }
const PRIORITY_CLASS = { high: 'p-high', medium: 'p-medium', low: 'p-low' }

function Dot({ level }) {
  return <span className="strength-dot" style={{ borderColor: '#1f2329', background: STRENGTH_DOT[level] || '#9aa0a6' }} />
}

function WhyList({ items }) {
  if (!items?.length) return null
  return (
    <ul className="why-list">
      {items.map((w, i) => (
        <li key={i}>
          <div className="why-claim"><Dot level={w.strength} />{w.claim}</div>
          {w.evidence && <div className="why-evidence">{w.evidence}</div>}
        </li>
      ))}
    </ul>
  )
}

export default function InsightCard({ insight, compact = false }) {
  const it = insight?.interpretation
  if (!it) return null
  const isV2 = typeof it.headline === 'string' && it.headline.trim().length > 0
  if (!isV2) {
    // v1 兼容
    const L = it.layers || {}
    return (
      <div className="insight-result">
        {L.overall && <p><b>整体：</b>{L.overall}</p>}
        {L.hidden_risk && <p><b>风险：</b>{L.hidden_risk}</p>}
        {L.actions && <p><b>建议：</b>{L.actions}</p>}
      </div>
    )
  }
  return (
    <div className={`insight-v2 ${compact ? 'compact' : ''}`}>
      <p className="v2-headline">{it.headline}</p>
      {it.why?.length > 0 && (
        <div className="v2-section">
          <div className="v2-label">为什么</div>
          <WhyList items={it.why} />
        </div>
      )}
      {it.watch_risks?.length > 0 && (
        <div className="v2-section">
          <div className="v2-label">需要警惕</div>
          <WhyList items={it.watch_risks.map(r => ({ claim: r.risk, evidence: r.evidence, strength: r.strength }))} />
        </div>
      )}
      {it.actions?.length > 0 && (
        <div className="v2-section">
          <div className="v2-label">接下来做什么</div>
          <ul className="action-list">
            {it.actions.map((a, i) => (
              <li key={i}>
                <span className={`priority-tag ${PRIORITY_CLASS[a.priority] || 'p-medium'}`}>{PRIORITY_LABEL[a.priority] || '中'}</span>
                <div className="action-body">
                  <div>{a.action}</div>
                  {a.based_on && <div className="action-based">依据：{a.based_on}</div>}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
      {!compact && insight.evidence?.length > 0 && (
        <details className="trace-panel">
          <summary>溯源（{insight.evidence.length} 条证据{insight.attribution?.length ? ` + ${insight.attribution.length} 条归因依据` : ''}）</summary>
          <ul>{insight.evidence.map(e => <li key={e.metric_id}>{e.name}: {typeof e.value === 'object' ? '分布' : e.value}（口径 {e.caliber_tag}）</li>)}</ul>
          {insight.attribution?.length > 0 && (
            <ul className="attr-refs">{insight.attribution.map(f => <li key={f.id}><b>{f.label}</b>：{f.text}</li>)}</ul>
          )}
        </details>
      )}
      {!compact && insight.display?.notice && <p className="insight-notice"><IconInfo size={12} /> {insight.display.notice}</p>}
    </div>
  )
}

export function InsightHeader({ insight, icon = true }) {
  if (!insight?.display?.badge) return null
  return (
    <span className={`confidence-badge ${insight.display.badge_color}`} title={`置信度：${insight.display.badge}`}>
      {icon && <IconLogo size={13} />}{insight.display.badge}
    </span>
  )
}
