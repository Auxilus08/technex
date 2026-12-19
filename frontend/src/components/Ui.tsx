import type { ReactNode } from 'react'

type IconName = 'overview' | 'fleet' | 'deliveries' | 'routes' | 'planning' | 'charging' | 'validation' | 'refresh' | 'search' | 'arrow'

const paths: Record<IconName, ReactNode> = {
  overview: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
  fleet: <><path d="M3 7h12v11H3z" /><path d="M15 11h4l3 3v4h-7" /><circle cx="7" cy="19" r="2" /><circle cx="18" cy="19" r="2" /></>,
  deliveries: <><path d="M5 4h14v17l-7-4-7 4z" /><path d="M9 9h6M9 12h6" /></>,
  routes: <><circle cx="6" cy="18" r="2" /><circle cx="18" cy="6" r="2" /><path d="M8 18h4a4 4 0 0 0 4-4V10a4 4 0 0 1 4-4" /></>,
  planning: <><path d="M4 5h16M4 12h16M4 19h16" /><circle cx="8" cy="5" r="2" /><circle cx="16" cy="12" r="2" /><circle cx="10" cy="19" r="2" /></>,
  charging: <><path d="M13 2 4 14h7l-1 8 10-13h-7z" /></>,
  validation: <><path d="m5 12 4 4L19 6" /><circle cx="12" cy="12" r="10" /></>,
  refresh: <><path d="M20 7v5h-5M4 17v-5h5" /><path d="M5.6 9a7 7 0 0 1 11.6-2L20 12M4 12l2.8 5a7 7 0 0 0 11.6-2" /></>,
  search: <><circle cx="10.8" cy="10.8" r="6.8" /><path d="m16 16 5 5" /></>,
  arrow: <><path d="M5 12h14M13 6l6 6-6 6" /></>,
}

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: string; description?: string; actions?: ReactNode }) {
  return <header className="page-header"><div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p className="page-description">{description}</p>}</div>{actions && <div className="page-actions">{actions}</div>}</header>
}

export function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{children}</section>
}

export function PanelHeading({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <div className="panel-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>
}

export function StatusBadge({ value, label }: { value: string; label?: string }) {
  const normalized = value.toLowerCase()
  const tone = ['infeasible', 'failed', 'critical', 'error', 'maintenance', 'below reserve'].some(item => normalized.includes(item))
    ? 'danger'
    : ['warning', 'pending', 'low', 'held out'].some(item => normalized.includes(item))
      ? 'warning'
      : ['unavailable', 'not approved', 'not proven', 'not evaluated', 'unknown', 'unassigned'].some(item => normalized.includes(item))
        ? 'neutral'
        : ['feasible', 'passed', 'optimal', 'available', 'active', 'healthy'].some(item => normalized.includes(item))
          ? 'success'
          : ['running', 'proposed', 'info'].some(item => normalized.includes(item))
            ? 'info'
            : 'neutral'
  return <span className={`status-badge ${tone}`}><span className="status-indicator" aria-hidden="true" />{label ?? value.replaceAll('_', ' ')}</span>
}

export function MetricCard({ label, value, detail, tone = 'default' }: { label: string; value: string | number; detail: string; tone?: 'default' | 'warning' | 'danger' | 'success' }) {
  return <article className={`metric-card ${tone}`}><span className="metric-label">{label}</span><strong>{value}</strong><span className="metric-detail">{detail}</span></article>
}

export function SocBar({ value, reserve, label }: { value: number | null; reserve: number; label: string }) {
  if (value === null) return <div className="soc-unknown" aria-label={`${label}: SOC unavailable`}>Unavailable</div>
  const tone = value < reserve ? 'danger' : value < reserve + 10 ? 'warning' : 'success'
  return <div className="soc-cell"><div className="soc-line"><div className="soc-track" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)}><span className={`soc-fill ${tone}`} style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /><i className="soc-reserve-marker" style={{ left: `${reserve}%` }} /></div><strong>{value.toFixed(0)}%</strong></div><small>Reserve {reserve.toFixed(0)}%</small></div>
}

export function SearchField({ value, onChange, placeholder }: { value: string; onChange: (value: string) => void; placeholder: string }) {
  return <label className="search-field"><Icon name="search" size={16} /><span className="visually-hidden">Search</span><input type="search" value={value} onChange={event => onChange(event.target.value)} placeholder={placeholder} /></label>
}

export function EmptyState({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <div className="empty-state"><span className="empty-icon" aria-hidden="true">—</span><div><h3>{title}</h3><p>{description}</p>{action}</div></div>
}
