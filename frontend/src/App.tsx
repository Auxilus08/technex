import type { ReactNode } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { appConfig } from './config'
import { EmptyState, ErrorState, LoadingState } from './components/feedback'

const navigation = [
  { label: 'Planning overview', path: '/' },
  { label: 'Fleet', path: '/fleet' },
  { label: 'Deliveries', path: '/deliveries' },
  { label: 'Charging', path: '/charging' },
]

function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="brand-lockup">
          <div className="brand-mark" aria-hidden="true">V</div>
          <div>
            <p className="brand-name">VoltRoute</p>
            <p className="brand-caption">Fleet planning</p>
          </div>
        </div>
        <nav className="nav-list">
          <p className="nav-label">Workspace</p>
          {navigation.map((item) => (
            <NavLink key={item.path} to={item.path} end={item.path === '/'} className={({ isActive }) => isActive ? 'nav-link active' : 'nav-link'}>
              <span className="nav-dot" aria-hidden="true" />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-footer">
          <span className="status-dot" aria-hidden="true" />
          <span>Fixture mode</span>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div>
            <p className="eyebrow">Operations workspace</p>
            <h1>Fleet command center</h1>
          </div>
          <div className="topbar-actions">
            <span className="environment-badge">Prototype</span>
            <button className="avatar-button" type="button" aria-label="Open user menu">FM</button>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  )
}

function PlanningOverview() {
  return (
    <div className="page-stack">
      <section className="hero-panel">
        <div>
          <p className="eyebrow accent">Daily planning</p>
          <h2>Make every charge count.</h2>
          <p className="hero-copy">Prepare a fleet plan that balances delivery commitments, battery range, and charging capacity.</p>
        </div>
        <div className="hero-meta">
          <span className="meta-label">Planning horizon</span>
          <strong>One operating day</strong>
          <span className="meta-note">No plan has been generated</span>
        </div>
      </section>

      <section className="metric-grid" aria-label="Planning data status">
        <div className="metric-card"><span className="metric-label">Fleet records</span><strong>—</strong><span className="metric-note">Awaiting data connection</span></div>
        <div className="metric-card"><span className="metric-label">Delivery demand</span><strong>—</strong><span className="metric-note">Awaiting data connection</span></div>
        <div className="metric-card"><span className="metric-label">Charging capacity</span><strong>—</strong><span className="metric-note">Awaiting data connection</span></div>
        <div className="metric-card"><span className="metric-label">Latest plan</span><strong>Not run</strong><span className="metric-note">Recommendations will appear here</span></div>
      </section>

      <section className="content-card planning-card" aria-labelledby="planning-status-title">
        <div className="card-heading">
          <div>
            <p className="eyebrow">Planning workspace</p>
            <h3 id="planning-status-title">Ready for operational data</h3>
          </div>
          <span className="status-pill neutral">Not started</span>
        </div>
        <EmptyState title="No planning run yet" description="Connect fleet and delivery data to begin generating an explainable vehicle, route, and charging recommendation." actionLabel="View setup requirements" />
      </section>

      <div className="notice" role="note">
        <span className="notice-icon" aria-hidden="true">i</span>
        <p><strong>Planning data is not connected.</strong> This dashboard intentionally shows no operational metrics or optimization results until a validated planning run is available.</p>
      </div>
      <p className="api-hint">API endpoint configured at <code>{appConfig.apiBaseUrl}</code></p>
    </div>
  )
}

function PlaceholderPage({ title, description }: { title: string; description: string }) {
  return <section className="content-card placeholder-page"><p className="eyebrow">Workspace module</p><h2>{title}</h2><EmptyState title="Module foundation ready" description={description} /></section>
}

function StateShowcase() {
  return <section className="content-card"><p className="eyebrow">System states</p><h2>Accessible feedback primitives</h2><div className="state-stack"><LoadingState label="Loading planning data" /><ErrorState title="Data is unavailable" description="Try again when the API is connected." /><EmptyState title="Nothing to display" description="Validated data will appear here." /></div></section>
}

export default function App() {
  return <AppShell><Routes><Route path="/" element={<PlanningOverview />} /><Route path="/fleet" element={<PlaceholderPage title="Fleet" description="Vehicle and battery records will be managed here." />} /><Route path="/deliveries" element={<PlaceholderPage title="Deliveries" description="Delivery requests, priorities, and service windows will be managed here." />} /><Route path="/charging" element={<PlaceholderPage title="Charging" description="Station and connector availability will be managed here." />} /><Route path="/states" element={<StateShowcase />} /><Route path="*" element={<Navigate to="/" replace />} /></Routes></AppShell>
}
