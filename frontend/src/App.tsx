import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { api, latestRun } from './api'
import { ErrorState, LoadingState } from './components/feedback'
import { RouteMap } from './components/RouteMap'
import type { MapStation, MapVehicle } from './components/RouteMap'
import { EmptyState, Icon, MetricCard, PageHeader, Panel, PanelHeading, SearchField, SocBar, StatusBadge } from './components/Ui'
import type { Delivery, FleetSummary, PlanResult, PlanningRun, Station, Vehicle } from './types'

const navigation = [
  { label: 'Overview', path: '/', icon: 'overview' as const },
  { label: 'Fleet', path: '/fleet', icon: 'fleet' as const },
  { label: 'Deliveries', path: '/deliveries', icon: 'deliveries' as const },
  { label: 'Routes', path: '/routes', icon: 'routes' as const },
  { label: 'Planning', path: '/planning', icon: 'planning' as const },
  { label: 'Charging', path: '/charging', icon: 'charging' as const },
  { label: 'Validation', path: '/validation', icon: 'validation' as const },
]

const pageTitles: Record<string, string> = {
  '/': 'Operations overview', '/fleet': 'Fleet', '/deliveries': 'Deliveries',
  '/routes': 'Routes', '/planning': 'Planning', '/charging': 'Charging infrastructure',
  '/validation': 'Validation',
}

function AppShell({ children }: { children: ReactNode }) {
  const location = useLocation()
  return <div className="app-shell">
    <aside className="sidebar">
      <Link className="brand-lockup" to="/" aria-label="EVOLVE operations overview">
        <span className="brand-mark" aria-hidden="true">E</span>
        <span><strong>EVOLVE</strong><small>Fleet operations</small></span>
      </Link>
      <div className="sidebar-section-label">WORKSPACE</div>
      <nav className="nav-list" aria-label="Primary navigation">
        {navigation.map(item => <NavLink key={item.path} to={item.path} end={item.path === '/'} className={({ isActive }) => isActive ? 'nav-link active' : 'nav-link'}>
          <Icon name={item.icon} size={17} /><span>{item.label}</span>
        </NavLink>)}
      </nav>
      <div className="sidebar-footer"><StatusBadge value="Synthetic demo" /><p>Decision support · one-day horizon</p></div>
    </aside>
    <div className="main-column">
      <header className="topbar">
        <div className="breadcrumb"><span>EVOLVE</span><span aria-hidden="true">/</span><strong>{pageTitles[location.pathname] ?? 'Operations'}</strong></div>
        <div className="topbar-meta"><span className="environment-badge"><i /> Demo environment</span><span className="today-label">Planning date · 15 Jan 2026</span></div>
      </header>
      <main className="content">{children}</main>
    </div>
  </div>
}

function useLoad<T>(loader: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try { setData(await loader()) }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not load this data.') }
    finally { setLoading(false) }
  }, [loader])
  useEffect(() => { void load() }, [load])
  return { data, loading, error, reload: load }
}

type OverviewData = { summary: FleetSummary; vehicles: Vehicle[]; deliveries: Delivery[]; stations: Station[]; latest: PlanningRun | null }
function OverviewPage() {
  const loader = useCallback(async (): Promise<OverviewData> => {
    const [summary, vehicles, deliveries, stations, latest] = await Promise.all([
      api<FleetSummary>('/fleet/summary'), api<Vehicle[]>('/vehicles'), api<Delivery[]>('/deliveries'),
      api<Station[]>('/charging/infrastructure'), latestRun(),
    ])
    return { summary, vehicles, deliveries, stations, latest }
  }, [])
  const { data, loading, error, reload } = useLoad(loader)
  const lowSoc = data?.vehicles.filter(vehicle => vehicle.current_soc_pct !== null && vehicle.current_soc_pct < vehicle.reserve_pct) ?? []
  const available = data?.vehicles.filter(vehicle => vehicle.status === 'active' && vehicle.operational_status === 'available').length ?? 0
  const buckets = data ? [0, 0, 0, 0, 0] : []
  data?.vehicles.forEach(vehicle => {
    if (vehicle.current_soc_pct === null) return
    const bucket = Math.min(4, Math.floor(vehicle.current_soc_pct / 20))
    buckets[bucket] += 1
  })
  const assignments = data?.latest?.result?.assignments ?? []
  const assignmentByDelivery = new Map(assignments.map(item => [item.delivery_id, item.fleet_code]))
  const urgentDeliveries = [...(data?.deliveries ?? [])]
    .filter(delivery => delivery.status === 'pending')
    .sort((left, right) => left.window_end.localeCompare(right.window_end))
    .slice(0, 5)
  const plannedSessions = data?.latest?.result?.charging_sessions ?? []
  const usedConnectors = new Set(plannedSessions.map(item => item.connector_id)).size

  if (loading && !data) return <LoadingState label="Loading fleet readiness and latest plan" />
  if (error && !data) return <ErrorState title="Overview unavailable" description={error} onRetry={() => void reload()} />

  return <div className="page-stack">
    <PageHeader eyebrow="OPERATIONS · SYNTHETIC SEED DATA" title="Operations overview" description="Fleet readiness, delivery demand, and the latest proposed schedule." actions={<Link className="button primary" to="/planning">Create plan <Icon name="arrow" size={16} /></Link>} />
    {error && <ErrorState title="Some overview data could not refresh" description={error} onRetry={() => void reload()} />}
    <section className="metric-grid" aria-label="Fleet readiness metrics">
      <MetricCard label="Available vehicles" value={`${available} / ${data?.summary.vehicles ?? 0}`} detail="Active and currently available" tone={available < (data?.summary.active_vehicles ?? 0) ? 'warning' : 'success'} />
      <MetricCard label="Below reserve" value={lowSoc.length} detail="Latest recorded SOC below vehicle reserve" tone={lowSoc.length ? 'danger' : 'success'} />
      <MetricCard label="Pending deliveries" value={data?.summary.pending_deliveries ?? 0} detail={`${assignments.length} covered in latest proposal`} />
      <MetricCard label="Available connectors" value={`${data?.summary.available_connectors ?? 0} / ${data?.summary.connectors ?? 0}`} detail={`${usedConnectors} assigned by latest proposal`} />
    </section>

    <RouteMap routes={data?.latest?.result?.routes ?? []} vehicles={data?.vehicles ?? []} stations={data?.stations ?? []} chargingSessions={data?.latest?.result?.charging_sessions ?? []} />

    <div className="overview-grid">
      <Panel>
        <PanelHeading title="Fleet state of charge" description="Latest stored seed-state samples · SOC percent of usable battery" />
        <div className="soc-distribution" role="img" aria-label={`SOC distribution: ${buckets.map((count, index) => `${count} vehicles from ${index * 20} to ${(index + 1) * 20} percent`).join(', ')}`}>
          {buckets.map((count, index) => <span key={index} className={`soc-band band-${index}`} style={{ flexGrow: Math.max(count, 0.12) }} />)}
        </div>
        <div className="distribution-legend">{buckets.map((count, index) => <div key={index}><i className={`band-${index}`} /><span>{index * 20}–{(index + 1) * 20}%</span><strong>{count}</strong></div>)}</div>
        {lowSoc.length > 0 && <div className="inline-alert danger"><strong>{lowSoc.length} vehicle{lowSoc.length === 1 ? '' : 's'} below reserve</strong><span>{lowSoc.map(vehicle => vehicle.fleet_code).join(', ')} · review before dispatch</span></div>}
        <p className="data-caveat">Values are the latest stored samples, not live telemetry.</p>
      </Panel>
      <Panel>
        <PanelHeading title="Latest planning run" description="Proposal status and evidence summary" action={<Link className="text-link" to="/validation">Review validation <Icon name="arrow" size={14} /></Link>} />
        {data?.latest?.result ? <div className="latest-run-summary">
          <div className="run-title-row"><strong>{data.latest.result.scenario.replaceAll('_', ' ')}</strong><StatusBadge value={data.latest.status} /></div>
          <dl className="definition-grid"><div><dt>Solver</dt><dd>{String(data.latest.result.optimizer.status ?? 'Unknown')}</dd></div><div><dt>Independent validation</dt><dd><StatusBadge value={data.latest.result.validation.status} /></dd></div><div><dt>Deliveries covered</dt><dd>{data.latest.result.summary.deliveries_assigned} / {data?.summary.deliveries}</dd></div><div><dt>Optimality proven</dt><dd>{String(data.latest.result.optimizer.optimality_proven)}</dd></div></dl>
          <Link className="button secondary small" to="/planning">Open plan results <Icon name="arrow" size={14} /></Link>
        </div> : <EmptyState title="No plan has been generated" description="Run the demo planner to see assignments, routes, energy and charging feasibility." action={<Link className="button secondary small" to="/planning">Open planning</Link>} />}
      </Panel>
    </div>

    <Panel>
      <PanelHeading title="Delivery deadlines" description="Five pending deliveries with the earliest window end" action={<Link className="text-link" to="/deliveries">All deliveries <Icon name="arrow" size={14} /></Link>} />
      <div className="table-wrap"><table><thead><tr><th>Delivery</th><th>Deadline</th><th>Priority</th><th>Obligation</th><th>Latest plan</th></tr></thead><tbody>
        {urgentDeliveries.map(delivery => <tr key={delivery.id}><td><strong>{delivery.reference}</strong></td><td>{dateTime(delivery.window_end)}</td><td><Priority value={delivery.priority} /></td><td>{delivery.mandatory ? 'Mandatory' : 'Optional'}</td><td>{assignmentByDelivery.get(delivery.id) ?? 'Unassigned'}</td></tr>)}
        {!urgentDeliveries.length && <tr><td colSpan={5}><EmptyState title="No pending deliveries" description="There are no pending delivery records in this data set." /></td></tr>}
      </tbody></table></div>
    </Panel>
    <p className="dataset-note">Dataset: deterministic synthetic fixture · one operating day · values are decision-support estimates.</p>
  </div>
}

function Priority({ value }: { value: number }) {
  return <span className={`priority priority-${value}`}>{value}<span className="visually-hidden"> of 5</span></span>
}

function SortHeader({ label, active, descending, onClick }: { label: string; active: boolean; descending: boolean; onClick: () => void }) {
  return <th aria-sort={active ? descending ? 'descending' : 'ascending' : 'none'}><button className="sort-button" type="button" onClick={onClick}>{label}<span aria-hidden="true">{active ? descending ? ' ↓' : ' ↑' : ' ↕'}</span></button></th>
}

function FleetPage() {
  const loader = useCallback(() => api<Vehicle[]>('/vehicles'), [])
  const { data, loading, error, reload } = useLoad(loader)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')
  const [sort, setSort] = useState({ field: 'fleet_code', descending: false })
  const [selected, setSelected] = useState<Vehicle | null>(null)
  const filteredRows = (data ?? []).filter(vehicle => {
    const textMatch = `${vehicle.fleet_code} ${vehicle.vehicle_type} ${vehicle.battery}`.toLowerCase().includes(search.toLowerCase())
    const low = vehicle.current_soc_pct !== null && vehicle.current_soc_pct < vehicle.reserve_pct
    const stateMatch = filter === 'all' || (filter === 'low' ? low : filter === 'available' ? vehicle.status === 'active' && vehicle.operational_status === 'available' : vehicle.status !== 'active' || vehicle.operational_status !== 'available')
    return textMatch && stateMatch
  })
  const rows = [...filteredRows].sort((left, right) => {
    const a = sort.field === 'soc' ? left.current_soc_pct ?? -1 : sort.field === 'capacity' ? left.usable_capacity_kwh : sort.field === 'payload' ? left.payload_capacity_kg : left.fleet_code
    const b = sort.field === 'soc' ? right.current_soc_pct ?? -1 : sort.field === 'capacity' ? right.usable_capacity_kwh : sort.field === 'payload' ? right.payload_capacity_kg : right.fleet_code
    const comparison = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b))
    return sort.descending ? -comparison : comparison
  })
  const toggleSort = (field: string) => setSort(current => ({ field, descending: current.field === field ? !current.descending : false }))
  if (loading && !data) return <LoadingState label="Loading fleet inventory" />
  if (error && !data) return <ErrorState title="Fleet data unavailable" description={error} onRetry={() => void reload()} />
  return <div className="page-stack">
    <PageHeader eyebrow="ASSETS · 20 VEHICLES" title="Fleet" description="Battery state, payload limits, and operational availability from the latest stored vehicle samples." />
    <Panel>
      <div className="toolbar"><SearchField value={search} onChange={setSearch} placeholder="Search fleet code, type, or battery" /><label className="filter-select">Show<select value={filter} onChange={event => setFilter(event.target.value)}><option value="all">All vehicles</option><option value="available">Available</option><option value="low">Below reserve</option><option value="unavailable">Unavailable</option></select></label><span className="row-count">{rows.length} of {data?.length ?? 0}</span></div>
      {error && <ErrorState title="Fleet refresh failed" description={error} onRetry={() => void reload()} />}
      <div className="table-wrap"><table><thead><tr><SortHeader label="Vehicle" active={sort.field === 'fleet_code'} descending={sort.descending} onClick={() => toggleSort('fleet_code')} /><th>Type / battery</th><SortHeader label="State of charge" active={sort.field === 'soc'} descending={sort.descending} onClick={() => toggleSort('soc')} /><SortHeader label="Usable capacity" active={sort.field === 'capacity'} descending={sort.descending} onClick={() => toggleSort('capacity')} /><SortHeader label="Payload limit" active={sort.field === 'payload'} descending={sort.descending} onClick={() => toggleSort('payload')} /><th>Availability</th><th>Status</th></tr></thead><tbody>
        {rows.map(vehicle => <tr key={vehicle.id} className={selected?.id === vehicle.id ? 'selected-row' : ''}>
          <td><button className="table-link" type="button" onClick={() => setSelected(selected?.id === vehicle.id ? null : vehicle)} aria-expanded={selected?.id === vehicle.id}>{vehicle.fleet_code}</button></td>
          <td><strong>{vehicle.vehicle_type}</strong><small className="cell-subtitle">{vehicle.battery}</small></td>
          <td><SocBar value={vehicle.current_soc_pct} reserve={vehicle.reserve_pct} label={`${vehicle.fleet_code} state of charge`} /></td>
          <td>{vehicle.usable_capacity_kwh.toFixed(1)} kWh</td><td>{vehicle.payload_capacity_kg.toLocaleString()} kg</td>
          <td>{vehicle.availability_windows.some(window => window.status === 'available') ? 'Window available' : 'No available window'}</td>
          <td><StatusBadge value={vehicle.current_soc_pct !== null && vehicle.current_soc_pct < vehicle.reserve_pct ? 'Below reserve' : vehicle.operational_status} /></td>
        </tr>)}
        {!rows.length && <tr><td colSpan={7}><EmptyState title="No vehicles match" description="Change the search or availability filter." action={<button className="button secondary small" type="button" onClick={() => { setSearch(''); setFilter('all') }}>Clear filters</button>} /></td></tr>}
      </tbody></table></div>
    </Panel>
    {selected && <Panel className="detail-panel"><PanelHeading title={`${selected.fleet_code} · vehicle details`} description={`${selected.vehicle_type} · ${selected.battery}`} action={<button className="button secondary small" type="button" onClick={() => setSelected(null)}>Close details</button>} />
      <div className="detail-grid"><div><span>Latest SOC</span><strong>{selected.current_soc_pct === null ? 'Unavailable' : `${selected.current_soc_pct.toFixed(1)}%`}</strong></div><div><span>Reserve threshold</span><strong>{selected.reserve_pct.toFixed(1)}%</strong></div><div><span>Usable battery</span><strong>{selected.usable_capacity_kwh.toFixed(1)} kWh</strong></div><div><span>Payload capacity</span><strong>{selected.payload_capacity_kg.toLocaleString()} kg</strong></div><div><span>Operational state</span><strong>{selected.operational_status}</strong></div><div><span>Availability window</span><strong>{selected.availability_windows[0] ? `${dateTime(selected.availability_windows[0].starts_at)}–${dateTime(selected.availability_windows[0].ends_at)}` : 'Not supplied'}</strong></div></div>
      <p className="data-caveat">Connector compatibility is not present in the current vehicle API contract.</p>
    </Panel>}
  </div>
}

function DeliveriesPage() {
  const loader = useCallback(async () => {
    const [deliveries, latest] = await Promise.all([api<Delivery[]>('/deliveries'), latestRun()])
    return { deliveries, latest }
  }, [])
  const { data, loading, error, reload } = useLoad(loader)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [sort, setSort] = useState({ field: 'deadline', descending: false })
  const assignments = new Map((data?.latest?.result?.assignments ?? []).map(item => [item.delivery_id, item.fleet_code]))
  const filteredRows = (data?.deliveries ?? []).filter(delivery => {
    const assigned = assignments.has(delivery.id)
    const matched = `${delivery.reference} ${delivery.destination.latitude} ${delivery.destination.longitude}`.toLowerCase().includes(search.toLowerCase())
    const statusMatched = statusFilter === 'all' || (statusFilter === 'assigned' ? assigned : statusFilter === 'unassigned' ? !assigned : delivery.mandatory)
    return matched && statusMatched
  })
  const rows = [...filteredRows].sort((left, right) => {
    const a = sort.field === 'reference' ? left.reference : sort.field === 'priority' ? left.priority : sort.field === 'payload' ? left.load_kg : left.window_end
    const b = sort.field === 'reference' ? right.reference : sort.field === 'priority' ? right.priority : sort.field === 'payload' ? right.load_kg : right.window_end
    const comparison = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b))
    return sort.descending ? -comparison : comparison
  })
  const toggleSort = (field: string) => setSort(current => ({ field, descending: current.field === field ? !current.descending : false }))
  if (loading && !data) return <LoadingState label="Loading delivery demand" />
  if (error && !data) return <ErrorState title="Delivery data unavailable" description={error} onRetry={() => void reload()} />
  return <div className="page-stack">
    <PageHeader eyebrow={`DEMAND · ${data?.deliveries.length ?? 0} RECORDS`} title="Deliveries" description="Time windows, mandatory obligations, payloads, and assignments from the latest proposed plan." />
    <Panel>
      <div className="toolbar"><SearchField value={search} onChange={setSearch} placeholder="Search reference or coordinates" /><label className="filter-select">Filter<select value={statusFilter} onChange={event => setStatusFilter(event.target.value)}><option value="all">All deliveries</option><option value="assigned">Assigned in latest plan</option><option value="unassigned">Not assigned in latest plan</option><option value="mandatory">Mandatory only</option></select></label><span className="row-count">{rows.length} results</span></div>
      {error && <ErrorState title="Delivery refresh failed" description={error} onRetry={() => void reload()} />}
      <div className="table-wrap"><table><thead><tr><SortHeader label="Delivery" active={sort.field === 'reference'} descending={sort.descending} onClick={() => toggleSort('reference')} /><th>Destination (fixture)</th><SortHeader label="Payload" active={sort.field === 'payload'} descending={sort.descending} onClick={() => toggleSort('payload')} /><th>Service</th><SortHeader label="Window" active={sort.field === 'deadline'} descending={sort.descending} onClick={() => toggleSort('deadline')} /><SortHeader label="Priority" active={sort.field === 'priority'} descending={sort.descending} onClick={() => toggleSort('priority')} /><th>Obligation</th><th>Vehicle / status</th></tr></thead><tbody>
        {rows.map(delivery => { const vehicle = assignments.get(delivery.id); return <tr key={delivery.id}><td><strong>{delivery.reference}</strong></td><td className="mono">{delivery.destination.latitude.toFixed(4)}, {delivery.destination.longitude.toFixed(4)}</td><td>{delivery.load_kg.toLocaleString()} kg</td><td>{delivery.service_minutes} min</td><td>{dateTime(delivery.window_start)}–{dateTime(delivery.window_end)}</td><td><Priority value={delivery.priority} /></td><td><StatusBadge value={delivery.mandatory ? 'Mandatory' : 'Optional'} /></td><td>{vehicle ? <><strong>{vehicle}</strong><small className="cell-subtitle">Proposed</small></> : <StatusBadge value="Unassigned" />}</td></tr> })}
        {!rows.length && <tr><td colSpan={8}><EmptyState title="No deliveries match" description="Adjust the search or clear the filters." action={<button className="button secondary small" type="button" onClick={() => { setSearch(''); setStatusFilter('all') }}>Clear filters</button>} /></td></tr>}
      </tbody></table></div>
      <p className="table-footnote">Assignment status reflects the latest plan proposal; it does not update delivery records or indicate completion.</p>
    </Panel>
  </div>
}

function latestPlanLoader() { return latestRun() }
function RoutesPage() {
  const loader = useCallback(async () => {
    const [run, vehicles, stations] = await Promise.all([
      latestRun(), api<MapVehicle[]>('/vehicles'), api<MapStation[]>('/charging/infrastructure'),
    ])
    return { run, vehicles, stations }
  }, [])
  const { data, loading, error, reload } = useLoad(loader)
  if (loading) return <LoadingState label="Loading latest proposed routes" />
  if (error) return <ErrorState title="Route data unavailable" description={error} onRetry={() => void reload()} />
  if (!data?.run?.result) return <PageWithEmpty title="Routes" description="Vehicle-wise route sequences from a saved planning run." emptyTitle="No proposed routes" emptyDescription="Run a plan first; routes appear here after a result is persisted." />
  return <div className="page-stack"><PageHeader eyebrow={`LATEST PLAN · ${data.run.result.scenario}`} title="Routes" description="Select an EV to inspect its ordered delivery sorties, modeled energy, and SOC reserve." actions={<StatusBadge value={data.run.status} />} /><RouteMap routes={data.run.result.routes} vehicles={data.vehicles} stations={data.stations} chargingSessions={data.run.result.charging_sessions} /><p className="data-caveat">Route legs are deterministic fixture estimates. Each delivery sortie returns to the depot; geometry is not road-matched.</p></div>
}

function PlanningPage() {
  const loader = useCallback(latestPlanLoader, [])
  const { data: latest, loading, error, reload } = useLoad(loader)
  const [run, setRun] = useState<PlanningRun | null>(null)
  const [scenario, setScenario] = useState('BASELINE')
  const [date, setDate] = useState('2026-01-15')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  useEffect(() => { if (latest) { setRun(latest); if (latest.result) setScenario(latest.result.scenario) } }, [latest])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (date !== '2026-01-15') { setSubmitError('The current synthetic fixture supports 15 January 2026 only.'); return }
    setSubmitting(true); setSubmitError(''); setRun(null)
    try {
      const created = await api<{ id: string; status: string; profile: string }>('/planning-runs', { method: 'POST', body: JSON.stringify({ planning_date: date, profile: 'DEMO_OPERATIONAL', scenario }) })
      const computed = await api<PlanningRun>(`/planning-runs/${created.id}`)
      setRun(computed)
    } catch (cause) { setSubmitError(cause instanceof Error ? cause.message : 'Planning run failed') }
    finally { setSubmitting(false) }
  }

  return <div className="page-stack">
    <PageHeader eyebrow="ONE-DAY HORIZON · SYNTHETIC SCENARIO" title="Planning" description="Validate the fixture scope, choose a scenario, and generate a proposed schedule." />
    {error && !latest && <ErrorState title="Latest plan unavailable" description={error} onRetry={() => void reload()} />}
    <Panel>
      <PanelHeading title="Configure planning run" description="Runs synchronously against the deterministic 20-vehicle, 50-delivery fixture." />
      <form className="planning-form" onSubmit={submit}>
        <label>Planning date<input type="date" value={date} min="2026-01-15" max="2026-01-15" onChange={event => setDate(event.target.value)} aria-describedby="date-support" /></label>
        <label>Optimization profile<select value="DEMO_OPERATIONAL" disabled><option value="DEMO_OPERATIONAL">Demo operational</option></select><small>G and W remain disabled without approved evidence.</small></label>
        <label>Scenario<select value={scenario} onChange={event => setScenario(event.target.value)}><option value="BASELINE">Baseline · no charging required</option><option value="CHARGING_REQUIRED">Charging required · EV-001 pre-shift</option></select></label>
        <button className="button primary" type="submit" disabled={submitting || loading || date !== '2026-01-15'}>{submitting ? <><span className="button-spinner" />Optimizing…</> : 'Generate proposed plan'}</button>
      </form>
      <p id="date-support" className="form-help">Supported fixture date: 15 January 2026. A generated plan is a proposal and requires operational review.</p>
      {submitError && <ErrorState title="Planning run failed" description={submitError} />}
    </Panel>
    {submitting && <Panel><LoadingState label="Validating inputs, simulating route energy, and solving the schedule" /></Panel>}
    {run?.result && <PlanSummary result={run.result} runId={run.id} />}
    {run?.error && <ErrorState title={`Run ${run.status.toLowerCase()}`} description={run.error} />}
    {!run?.result && !submitting && !loading && !error && <Panel><EmptyState title="No saved plan yet" description="Choose a demo scenario and generate a plan. The result will be saved to the local planning-run store." /></Panel>}
  </div>
}

function PlanSummary({ result, runId }: { result: PlanResult; runId: string }) {
  return <div className="page-stack">
    <Panel className="plan-status-panel">
      <div className="plan-status-main"><div><span className="eyebrow">SAVED PROPOSAL · {runId.slice(0, 8)}</span><h2>{result.scenario.replaceAll('_', ' ')} plan</h2><p>Generated for {new Date(`${result.planning_date}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })} · not approved for operations</p></div><StatusBadge value={result.status} /></div>
      <div className="status-sequence"><StatusBadge value="Input validation passed" /><span aria-hidden="true">→</span><StatusBadge value={String(result.optimizer.status ?? 'Unknown')} label={`Solver ${String(result.optimizer.status ?? 'unknown')}`} /><span aria-hidden="true">→</span><StatusBadge value={result.validation.status} label={`Independent validation ${result.validation.status.toLowerCase()}`} /><span aria-hidden="true">→</span><StatusBadge value="Not approved" /></div>
    </Panel>
    <section className="metric-grid results-metrics"><MetricCard label="Delivery coverage" value={`${result.summary.deliveries_assigned}`} detail="Assignments in proposed plan" /><MetricCard label="Vehicles used" value={result.summary.vehicles_used} detail={`${result.summary.active_vehicles} active in planning scope`} /><MetricCard label="Modeled battery energy" value={`${result.summary.total_route_energy_kwh} kWh`} detail="Route energy; not grid energy" /><MetricCard label="Charging sessions" value={result.summary.charging_sessions} detail={`${result.summary.charging_battery_stored_energy_kwh ?? 0} kWh stored in batteries`} /></section>
    <Panel><PanelHeading title="Objective policy" description="Actual DEMO_OPERATIONAL formulation and exclusions." />
      <ul className="objective-list">{result.objectives_included.map(item => <li key={item}><StatusBadge value="Included" />{item}</li>)}{result.objectives_excluded.map(item => <li key={item}><StatusBadge value="Excluded" />{item}</li>)}</ul>
      <div className="solver-details"><span>Solver status <strong>{String(result.optimizer.status)}</strong></span><span>Optimality proven <strong>{String(result.optimizer.optimality_proven)}</strong></span><span>Objective <strong>{String(result.optimizer.objective_name)}</strong></span></div>
    </Panel>
    {result.charging_sessions.length > 0 && <ChargingSessions sessions={result.charging_sessions} />}
    <Panel><PanelHeading title="Assigned deliveries" description="Assignment details are collapsed by default to keep plan status and route review easy to scan." action={<StatusBadge value={`${result.assignments.length} assigned`} />} />
      <details className="details-disclosure"><summary>View all {result.assignments.length} assignments</summary><div className="table-wrap"><table><thead><tr><th>Vehicle</th><th>Delivery</th><th>Service window</th><th>Distance</th><th>Battery energy</th><th>SOC</th><th>Payload</th></tr></thead><tbody>{result.assignments.map((item, index) => <tr key={`${item.delivery_id}-${index}`}><td>{item.fleet_code}</td><td>{item.reference}</td><td>{dateTime(item.scheduled_start)}–{dateTime(item.scheduled_end)}</td><td>{item.route_distance_km.toFixed(2)} km</td><td>{item.energy_kwh.toFixed(3)} kWh</td><td>{item.initial_soc_pct.toFixed(1)}→{item.final_soc_pct.toFixed(1)}% <small>reserve {item.reserve_soc_pct}%</small></td><td>{item.payload_kg.toLocaleString()} kg</td></tr>)}</tbody></table></div></details>
    </Panel>
    <p className="data-caveat">Run ID {runId} · Dataset: {result.provenance.dataset} · {result.provenance.energy_model} · {result.provenance.human_approval}</p>
  </div>
}

function ChargingSessions({ sessions }: { sessions: PlanResult['charging_sessions'] }) {
  return <Panel><PanelHeading title="Planned charging sessions" description="Session values preserve battery-stored and station-delivered energy boundaries." />
    <div className="table-wrap"><table><thead><tr><th>Vehicle</th><th>Station / connector</th><th>Session</th><th>Duration</th><th>Stored</th><th>Station delivered</th><th>Loss</th><th>Validation</th></tr></thead><tbody>{sessions.map(session => <tr key={session.session_id}><td>{session.fleet_code}</td><td>{session.station_name}<small className="cell-subtitle">{session.connector_code} · {session.connector_type} {session.mode}</small></td><td>{dateTime(session.start)}–{dateTime(session.end)}</td><td>{session.duration_minutes.toFixed(1)} min</td><td>{session.battery_stored_energy_kwh.toFixed(3)} kWh</td><td>{session.station_delivered_energy_kwh.toFixed(3)} kWh</td><td>{session.charging_loss_kwh.toFixed(3)} kWh</td><td><StatusBadge value={session.capacity_validated ? 'Validated' : 'Failed'} /></td></tr>)}</tbody></table></div>
  </Panel>
}

function ChargingPage() {
  const loader = useCallback(async () => {
    const [stations, latest] = await Promise.all([api<Station[]>('/charging/infrastructure'), latestRun()])
    return { stations, latest }
  }, [])
  const { data, loading, error, reload } = useLoad(loader)
  const [search, setSearch] = useState('')
  const sessions = data?.latest?.result?.charging_sessions ?? []
  const stations = (data?.stations ?? []).filter(station => station.name.toLowerCase().includes(search.toLowerCase()))
  if (loading && !data) return <LoadingState label="Loading charging infrastructure" />
  if (error && !data) return <ErrorState title="Charging infrastructure unavailable" description={error} onRetry={() => void reload()} />
  return <div className="page-stack">
    <PageHeader eyebrow={`INFRASTRUCTURE · ${data?.stations.length ?? 0} STATIONS`} title="Charging infrastructure" description="Connector inventory and the latest plan’s charging allocations. No live charger telemetry is connected." />
    <section className="metric-grid three-metrics"><MetricCard label="Stations" value={data?.stations.length ?? 0} detail="Seeded infrastructure" /><MetricCard label="Available connectors" value={`${data?.stations.flatMap(item => item.connectors).filter(item => item.status === 'available').length ?? 0}`} detail="Connector status in fixture" /><MetricCard label="Latest plan sessions" value={sessions.length} detail="Not current live utilization" /></section>
    <Panel><PanelHeading title="Stations and connectors" description="Shared station limits are separate from each connector’s rated power." />
      <div className="toolbar"><SearchField value={search} onChange={setSearch} placeholder="Search stations" /><span className="row-count">{stations.length} stations</span></div>
      <div className="station-grid">{stations.map(station => {
        const stationSessions = sessions.filter(session => session.station_id === station.id)
        return <article className="station-panel" key={station.id}>
          <div className="station-title"><div><h3>{station.name}</h3><p>{station.latitude.toFixed(4)}, {station.longitude.toFixed(4)}</p></div><StatusBadge value={station.status} /></div>
          <div className="station-limit"><span>Aggregate limit</span><strong>{station.shared_power_limit_kw} kW</strong><small>{station.shared_power_basis}</small></div>
          <div className="connector-list">{station.connectors.map(connector => <div className="connector-row" key={connector.id}><span className="connector-type">{connector.type}</span><span>{connector.code}</span><span>{connector.power_kw} kW</span><StatusBadge value={connector.status} /></div>)}</div>
          <div className="planned-use"><span>Latest plan</span><strong>{stationSessions.length} session{stationSessions.length === 1 ? '' : 's'}</strong><small>{stationSessions.map(item => item.fleet_code).join(', ') || 'No connector allocation in latest plan'}</small></div>
        </article>
      })}{!stations.length && <EmptyState title="No station matches" description="Try another station name." />}</div>
    </Panel>
    {sessions.length ? <ChargingSessions sessions={sessions} /> : <Panel><PanelHeading title="Latest plan schedule" description="Session times, connector allocations, and separate energy quantities." /><EmptyState title="No sessions in latest plan" description="This means no charging session was selected for that plan; it is not a measure of live station utilization." /></Panel>}
    {error && <ErrorState title="Charging data refresh failed" description={error} onRetry={() => void reload()} />}
  </div>
}

function ValidationPage() {
  const loader = useCallback(latestPlanLoader, [])
  const { data: run, loading, error, reload } = useLoad(loader)
  if (loading) return <LoadingState label="Loading latest validation results" />
  if (error) return <ErrorState title="Validation data unavailable" description={error} onRetry={() => void reload()} />
  if (!run?.result) return <PageWithEmpty title="Validation" description="Independent checks and solver proof for the latest saved plan." emptyTitle="No plan to validate" emptyDescription="Generate a plan first. Validation is only shown when a persisted result exists." />
  const result = run.result
  return <div className="page-stack">
    <PageHeader eyebrow={`LATEST RUN · ${run.id.slice(0, 8)}`} title="Plan validation" description="Solver outcome, independent route replay, and disclosed objective scope." actions={<StatusBadge value={result.validation.status} />} />
    <section className="metric-grid three-metrics"><MetricCard label="Plan feasibility" value={run.status} detail="Planning-run status" tone={run.status === 'FEASIBLE' ? 'success' : 'danger'} /><MetricCard label="Solver outcome" value={String(result.optimizer.status)} detail={`Optimality proven: ${String(result.optimizer.optimality_proven)}`} /><MetricCard label="Independent checks" value={result.validation.checks.length} detail={`${result.validation.validator} · ${result.validation.independent ? 'independent replay' : 'not independent'}`} tone={result.validation.status === 'PASSED' ? 'success' : 'danger'} /></section>
    <Panel><PanelHeading title="Validation checks" description="Checks persisted with this proposal." />
      <ul className="check-list">{result.validation.checks.map(check => <li key={check}><StatusBadge value={result.validation.status} /><span>{check}</span></li>)}</ul>
      {result.validation.findings.length > 0 ? <div className="alert-stack">{result.validation.findings.map(finding => <div className="inline-alert danger" key={finding}><strong>Finding</strong><span>{finding}</span></div>)}</div> : <div className="inline-alert success"><strong>No validation findings</strong><span>Independent validation passed for this saved proposal.</span></div>}
    </Panel>
    <Panel><PanelHeading title="Solver and objective evidence" description="Optimality only applies to the stated objective and proof status." />
      <div className="definition-grid"><div><dt>Profile</dt><dd>{result.profile}</dd></div><div><dt>Objective</dt><dd className="long-value">{String(result.optimizer.objective_name)}</dd></div><div><dt>Objective value</dt><dd>{String(result.optimizer.objective_value ?? 'Not supplied')}</dd></div><div><dt>Best bound</dt><dd>{String(result.optimizer.best_bound ?? 'Not supplied')}</dd></div></div>
      <h3 className="subsection-title">Diagnostics</h3><ul className="diagnostic-list">{result.diagnostics.map(item => <li key={item}>{item}</li>)}</ul>
      <p className="data-caveat">G (grid energy) and W (charging-start delay) are excluded; modeled battery energy is not used as a substitute for grid energy. No human approval is recorded.</p>
    </Panel>
  </div>
}

function PageWithEmpty({ title, description, emptyTitle, emptyDescription }: { title: string; description: string; emptyTitle: string; emptyDescription: string }) {
  return <div className="page-stack"><PageHeader title={title} description={description} /><Panel><EmptyState title={emptyTitle} description={emptyDescription} action={<Link className="button primary small" to="/planning">Open planning</Link>} /></Panel></div>
}

function dateTime(value: string): string {
  const date = new Date(value)
  return date.toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}

export default function App() {
  return <AppShell><Routes>
    <Route path="/" element={<OverviewPage />} />
    <Route path="/fleet" element={<FleetPage />} />
    <Route path="/deliveries" element={<DeliveriesPage />} />
    <Route path="/routes" element={<RoutesPage />} />
    <Route path="/planning" element={<PlanningPage />} />
    <Route path="/charging" element={<ChargingPage />} />
    <Route path="/validation" element={<ValidationPage />} />
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes></AppShell>
}
