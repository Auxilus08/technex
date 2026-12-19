/*
 * EVOLVE one-file frontend bundle.
 * Contains the API client, shared data contracts, reusable UI, map, feedback
 * states, and all application pages. Keep styles.css loaded by the app entry.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent, PointerEvent, ReactNode } from 'react'
import { Link, NavLink, Navigate, Route as RouterRoute, Routes, useLocation } from 'react-router-dom'

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1'



type FleetSummary = {
  vehicles: number
  active_vehicles: number
  deliveries: number
  pending_deliveries: number
  stations: number
  connectors: number
  available_connectors: number
  dataset: string
}

type Vehicle = {
  id: string
  fleet_code: string
  vehicle_type: string
  status: string
  operational_status: string
  payload_capacity_kg: number
  battery: string
  usable_capacity_kwh: number
  reserve_pct: number
  current_soc_pct: number | null
  current_location: { latitude: number; longitude: number } | null
  availability_windows: Array<{ starts_at: string; ends_at: string; status: string }>
}

type Delivery = {
  id: string
  reference: string
  destination: { latitude: number; longitude: number }
  load_kg: number
  service_minutes: number
  window_start: string
  window_end: string
  mandatory: boolean
  priority: number
  status: string
}

type Connector = { id: string; code: string; type: string; power_kw: number; status: string }
type Station = {
  id: string
  name: string
  latitude: number
  longitude: number
  status: string
  shared_power_limit_kw: number
  shared_power_basis: string
  connectors: Connector[]
}

type RoutePoint = { latitude: number; longitude: number }
type RouteStop = {
  sequence: number
  stop_type: string
  location: RoutePoint
  arrival: string
  departure: string
  service_minutes: number
  payload_before_kg: number
  payload_after_kg: number
  soc_before_pct: number
  soc_after_pct: number
  delivery_id?: string | null
  charging_session_id?: string | null
}
type RouteLeg = {
  origin: RoutePoint
  destination: RoutePoint
  distance_km: number
  travel_minutes: number
  energy_kwh: number
  soc_before_pct: number
  soc_after_pct: number
  provenance: string
}
type VehicleRoute = {
  route_id: string
  vehicle_id: string
  fleet_code: string
  stops: RouteStop[]
  legs: RouteLeg[]
  distance_km: number
  travel_minutes: number
  modeled_battery_energy_kwh: number
  initial_soc_pct: number
  final_soc_pct: number
  minimum_soc_pct: number
  reserve_soc_pct: number
  provenance: string
}

type ChargingSession = {
  session_id: string
  vehicle_id: string
  fleet_code: string
  station_id: string
  station_name: string
  connector_id: string
  connector_code: string
  connector_type: string
  mode: string
  start: string
  end: string
  duration_minutes: number
  initial_soc_pct: number
  final_soc_pct: number
  battery_stored_energy_kwh: number
  station_delivered_energy_kwh: number
  charging_loss_kwh: number
  capacity_validated: boolean
  station_shared_power_limit_kw: number
}

type PlanResult = {
  planning_date: string
  status: string
  profile: string
  scenario: string
  objectives_included: string[]
  objectives_excluded: string[]
  optimizer: Record<string, unknown>
  assignments: Array<{
    vehicle_id: string
    delivery_id: string
    fleet_code: string
    reference: string
    route_distance_km: number
    energy_kwh: number
    initial_soc_pct: number
    final_soc_pct: number
    reserve_soc_pct: number
    payload_kg: number
    scheduled_start: string
    scheduled_end: string
  }>
  routes: VehicleRoute[]
  validation: { status: string; independent: boolean; validator: string; checks: string[]; findings: string[] }
  charging_sessions: ChargingSession[]
  summary: Record<string, string | number>
  diagnostics: string[]
  provenance: Record<string, string>
}

type PlanningRun = {
  id: string
  status: string
  profile: string
  created_at?: string
  result?: PlanResult | null
  error?: string | null
}



async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body) headers.set('content-type', 'application/json')
  let response: Response
  try {
    response = await fetch(`${apiBaseUrl}${path}`, { ...init, headers })
  } catch {
    throw new Error(`Cannot reach EVOLVE API at ${apiBaseUrl}. Check that the backend is running.`)
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const message = readErrorMessage(body)
    throw new Error(message || `Request failed (${response.status} ${response.statusText})`)
  }
  return response.json() as Promise<T>
}

function readErrorMessage(body: unknown): string | null {
  if (!body || typeof body !== 'object') return null
  const record = body as Record<string, unknown>
  if (typeof record.detail === 'string') return record.detail
  if (Array.isArray(record.detail)) {
    const details = record.detail.map(item => {
      if (!item || typeof item !== 'object') return null
      const cause = item as Record<string, unknown>
      const location = Array.isArray(cause.loc) ? cause.loc.filter(part => typeof part === 'string' || typeof part === 'number').join('.') : ''
      const message = typeof cause.msg === 'string' ? cause.msg : null
      return message ? `${location ? `${location}: ` : ''}${message}` : null
    }).filter((item): item is string => item !== null)
    if (details.length) return details.join('; ')
  }
  const error = record.error
  if (error && typeof error === 'object') {
    const details = error as Record<string, unknown>
    if (typeof details.message === 'string') {
      const causes = Array.isArray(details.details)
        ? details.details.map(item => {
            if (!item || typeof item !== 'object') return null
            const cause = item as Record<string, unknown>
            const field = typeof cause.field === 'string' ? cause.field : null
            const reason = typeof cause.reason === 'string' ? cause.reason : typeof cause.message === 'string' ? cause.message : null
            return field && reason ? `${field}: ${reason}` : reason
          }).filter((item): item is string => item !== null)
        : []
      return causes.length ? `${details.message} ${causes.join('; ')}` : details.message
    }
  }
  return null
}

async function latestRun(): Promise<PlanningRun | null> {
  try {
    return await api<PlanningRun>('/planning-runs/latest')
  } catch (error) {
    if (error instanceof Error && error.message.includes('404')) return null
    throw error
  }
}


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

function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: string; description?: string; actions?: ReactNode }) {
  return <header className="page-header"><div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p className="page-description">{description}</p>}</div>{actions && <div className="page-actions">{actions}</div>}</header>
}

function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{children}</section>
}

function PanelHeading({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <div className="panel-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>
}

function StatusBadge({ value, label }: { value: string; label?: string }) {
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

function MetricCard({ label, value, detail, tone = 'default' }: { label: string; value: string | number; detail: string; tone?: 'default' | 'warning' | 'danger' | 'success' }) {
  return <article className={`metric-card ${tone}`}><span className="metric-label">{label}</span><strong>{value}</strong><span className="metric-detail">{detail}</span></article>
}

function SocBar({ value, reserve, label }: { value: number | null; reserve: number; label: string }) {
  if (value === null) return <div className="soc-unknown" aria-label={`${label}: SOC unavailable`}>Unavailable</div>
  const tone = value < reserve ? 'danger' : value < reserve + 10 ? 'warning' : 'success'
  return <div className="soc-cell"><div className="soc-line"><div className="soc-track" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)}><span className={`soc-fill ${tone}`} style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /><i className="soc-reserve-marker" style={{ left: `${reserve}%` }} /></div><strong>{value.toFixed(0)}%</strong></div><small>Reserve {reserve.toFixed(0)}%</small></div>
}

function SearchField({ value, onChange, placeholder }: { value: string; onChange: (value: string) => void; placeholder: string }) {
  return <label className="search-field"><Icon name="search" size={16} /><span className="visually-hidden">Search</span><input type="search" value={value} onChange={event => onChange(event.target.value)} placeholder={placeholder} /></label>
}

function EmptyState({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <div className="empty-state"><span className="empty-icon" aria-hidden="true">—</span><div><h3>{title}</h3><p>{description}</p>{action}</div></div>
}


function LoadingState({ label = 'Loading' }: { label?: string }) {
  return <div className="feedback-state loading-state" role="status" aria-live="polite"><span className="spinner" aria-hidden="true" /><p>{label}</p></div>
}

function ErrorState({ title, description, onRetry }: { title: string; description: string; onRetry?: () => void }) {
  return <div className="feedback-state error-state" role="alert"><span className="error-mark" aria-hidden="true">!</span><div><h3>{title}</h3><p>{description}</p>{onRetry && <button className="button secondary small" type="button" onClick={onRetry}><Icon name="refresh" size={15} />Try again</button>}</div></div>
}


type Point = { latitude: number; longitude: number }
type Stop = {
  location: Point
  sequence: number
  stop_type: string
  arrival: string
  departure: string
  service_minutes: number
  delivery_id?: string | null
  charging_session_id?: string | null
}
type Route = {
  route_id: string
  fleet_code: string
  provenance: string
  distance_km: number
  travel_minutes: number
  modeled_battery_energy_kwh: number
  initial_soc_pct: number
  final_soc_pct: number
  minimum_soc_pct: number
  reserve_soc_pct: number
  stops: Stop[]
  legs: Array<{ origin: Point; destination: Point }>
}
type ScheduledPosition = { route: Route; location: Point; moving: boolean; nextStop: Stop | null }
type FleetPosition = { route: Route | null; vehicle: MapVehicle; location: Point; moving: boolean; nextStop: Stop | null; color: string }
type MapStation = Point & { id: string; name: string; status: string; shared_power_limit_kw: number }
type MapVehicle = {
  id: string
  fleet_code: string
  vehicle_type: string
  status: string
  operational_status: string
  current_location: Point | null
  payload_capacity_kg: number
  usable_capacity_kwh: number
  reserve_pct: number
  current_soc_pct: number | null
}
type Charge = { fleet_code: string; battery_stored_energy_kwh: number; charging_loss_kwh: number; duration_minutes: number }

const TILE_SIZE = 256
const TILE_URL = import.meta.env.VITE_MAP_TILE_URL || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const ROUTE_COLORS = ['#b8f36b', '#62c6ff', '#ffbd69', '#ce9cff', '#ff7b80', '#62e0bd', '#f1e26b']

function toWorld(point: Point, zoom: number): Point {
  const size = TILE_SIZE * 2 ** zoom
  const latitude = Math.max(-85.05112878, Math.min(85.05112878, point.latitude))
  const sin = Math.sin((latitude * Math.PI) / 180)
  return {
    longitude: ((point.longitude + 180) / 360) * size,
    latitude: ((0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * size),
  }
}

function fromWorld(point: Point, zoom: number): Point {
  const size = TILE_SIZE * 2 ** zoom
  const longitude = (point.longitude / size) * 360 - 180
  const n = Math.PI - (2 * Math.PI * point.latitude) / size
  const latitude = (180 / Math.PI) * Math.atan(Math.sinh(n))
  return { latitude, longitude }
}

function fitView(points: Point[], width: number, height: number): { center: Point; zoom: number } {
  if (!points.length) return { center: { latitude: 21.1458, longitude: 79.0882 }, zoom: 12 }
  for (let zoom = 17; zoom >= 4; zoom -= 1) {
    const projected = points.map(point => toWorld(point, zoom))
    const xs = projected.map(point => point.longitude)
    const ys = projected.map(point => point.latitude)
    const spanX = Math.max(...xs) - Math.min(...xs)
    const spanY = Math.max(...ys) - Math.min(...ys)
    if (spanX <= width - 96 && spanY <= height - 96) {
      return {
        zoom,
        center: fromWorld({
          longitude: (Math.min(...xs) + Math.max(...xs)) / 2,
          latitude: (Math.min(...ys) + Math.max(...ys)) / 2,
        }, zoom),
      }
    }
  }
  return { center: { latitude: 21.1458, longitude: 79.0882 }, zoom: 4 }
}

function timeLabel(value: string): string {
  return new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function positionAtScheduleTime(route: Route, timestamp: number): ScheduledPosition | null {
  const stops = [...route.stops].sort((left, right) => left.sequence - right.sequence)
  if (!stops.length) return null
  if (timestamp < new Date(stops[0].arrival).getTime()) {
    return { route, location: stops[0].location, moving: false, nextStop: null }
  }
  for (let index = 0; index < stops.length; index += 1) {
    const stop = stops[index]
    const arrival = new Date(stop.arrival).getTime()
    const departure = new Date(stop.departure).getTime()
    if (timestamp < arrival) {
      const previous = stops[index - 1]
      return { route, location: previous?.location ?? stop.location, moving: false, nextStop: null }
    }
    if (timestamp <= departure) return { route, location: stop.location, moving: false, nextStop: null }
    const nextStop = stops[index + 1]
    if (!nextStop) return { route, location: stop.location, moving: false, nextStop: null }
    const nextArrival = new Date(nextStop.arrival).getTime()
    if (timestamp < nextArrival) {
      const progress = Math.max(0, Math.min(1, (timestamp - departure) / Math.max(1, nextArrival - departure)))
      return {
        route,
        location: {
          latitude: stop.location.latitude + (nextStop.location.latitude - stop.location.latitude) * progress,
          longitude: stop.location.longitude + (nextStop.location.longitude - stop.location.longitude) * progress,
        },
        moving: true,
        nextStop,
      }
    }
  }
  const last = stops.at(-1)
  return last ? { route, location: last.location, moving: false, nextStop: null } : null
}

function RouteMap({ routes, stations = [], vehicles = [], chargingSessions = [] }: { routes: Route[]; stations?: MapStation[]; vehicles?: MapVehicle[]; chargingSessions?: Charge[] }) {
  const mapRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<{ pointerId: number; x: number; y: number } | null>(null)
  const [dimensions, setDimensions] = useState({ width: 900, height: 430 })
  const [center, setCenter] = useState<Point>({ latitude: 21.1458, longitude: 79.0882 })
  const [zoom, setZoom] = useState(12)
  const [selectedFleet, setSelectedFleet] = useState('')
  const [scheduleTime, setScheduleTime] = useState<number | null>(null)
  const [activeStop, setActiveStop] = useState<{ route: Route; stop: Stop } | null>(null)
  const [activeStation, setActiveStation] = useState<MapStation | null>(null)
  const [activeCluster, setActiveCluster] = useState<MapVehicle[] | null>(null)
  const [tilesUnavailable, setTilesUnavailable] = useState(false)

  const visibleRoutes = useMemo(
    () => selectedFleet ? routes.filter(route => route.fleet_code === selectedFleet) : [],
    [routes, selectedFleet],
  )
  const selectedVehicle = vehicles.find(vehicle => vehicle.fleet_code === selectedFleet)
  const selectedRoute = visibleRoutes[0]
  const selectedCharge = chargingSessions.find(charge => charge.fleet_code === selectedFleet)
  const scheduleBounds = routes.flatMap(route => route.stops.flatMap(stop => [new Date(stop.arrival).getTime(), new Date(stop.departure).getTime()]))
  const scheduleStart = scheduleBounds.length ? Math.min(...scheduleBounds) : 0
  const scheduleEnd = scheduleBounds.length ? Math.max(...scheduleBounds) : 0
  const replayTime = scheduleTime === null ? scheduleStart + (scheduleEnd - scheduleStart) / 2 : Math.max(scheduleStart, Math.min(scheduleEnd, scheduleTime))
  const fleetPositions: FleetPosition[] = vehicles.flatMap(vehicle => {
    const route = routes.find(item => item.fleet_code === vehicle.fleet_code) ?? null
    const scheduledPosition = route ? positionAtScheduleTime(route, replayTime) : null
    const location = scheduledPosition?.location ?? vehicle.current_location
    if (!location) return []
    const routeIndex = route ? routes.indexOf(route) : -1
    return [{
      route: scheduledPosition?.route ?? null,
      vehicle,
      location,
      moving: scheduledPosition?.moving ?? false,
      nextStop: scheduledPosition?.nextStop ?? null,
      color: routeIndex >= 0 ? ROUTE_COLORS[routeIndex % ROUTE_COLORS.length] : '#70818b',
    }]
  })
  const clusterMap = new Map<string, FleetPosition[]>()
  fleetPositions.forEach(position => {
    const { location } = position
    const key = `${location.latitude.toFixed(5)},${location.longitude.toFixed(5)}`
    clusterMap.set(key, [...(clusterMap.get(key) ?? []), position])
  })
  const fleetClusters = [...clusterMap.values()]
  const coordinates = useMemo(
    () => [
      ...(selectedFleet ? visibleRoutes : routes).flatMap(route => route.stops.map(stop => stop.location)),
      ...stations.map(station => ({ latitude: station.latitude, longitude: station.longitude })),
      ...(!selectedFleet ? vehicles.flatMap(vehicle => vehicle.current_location ? [vehicle.current_location] : []) : []),
    ],
    [visibleRoutes, routes, selectedFleet, stations, vehicles],
  )

  useEffect(() => {
    const element = mapRef.current
    if (!element) return
    const observer = new ResizeObserver(entries => {
      const rect = entries[0]?.contentRect
      if (rect) setDimensions({ width: rect.width, height: rect.height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!coordinates.length) return
    const view = fitView(coordinates, dimensions.width, dimensions.height)
    setCenter(view.center)
    setZoom(view.zoom)
    setActiveStop(null)
    setActiveStation(null)
  }, [routes, selectedFleet, dimensions.width, dimensions.height, coordinates])

  const worldCenter = toWorld(center, zoom)
  const tileCount = 2 ** zoom
  const firstTileX = Math.floor((worldCenter.longitude - dimensions.width / 2) / TILE_SIZE)
  const lastTileX = Math.floor((worldCenter.longitude + dimensions.width / 2) / TILE_SIZE)
  const firstTileY = Math.max(0, Math.floor((worldCenter.latitude - dimensions.height / 2) / TILE_SIZE))
  const lastTileY = Math.min(tileCount - 1, Math.floor((worldCenter.latitude + dimensions.height / 2) / TILE_SIZE))
  const tiles = []
  for (let y = firstTileY; y <= lastTileY; y += 1) {
    for (let rawX = firstTileX; rawX <= lastTileX; rawX += 1) {
      const x = ((rawX % tileCount) + tileCount) % tileCount
      tiles.push({ x, y, rawX })
    }
  }

  function screenPoint(point: Point): Point {
    const world = toWorld(point, zoom)
    return {
      longitude: world.longitude - worldCenter.longitude + dimensions.width / 2,
      latitude: world.latitude - worldCenter.latitude + dimensions.height / 2,
    }
  }

  function zoomBy(amount: number) {
    setZoom(current => Math.max(4, Math.min(19, current + amount)))
  }

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if ((event.target as HTMLElement).closest('button, select, a')) return
    dragRef.current = { pointerId: event.pointerId, x: event.clientX, y: event.clientY }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const dx = event.clientX - drag.x
    const dy = event.clientY - drag.y
    const world = toWorld(center, zoom)
    setCenter(fromWorld({ longitude: world.longitude - dx, latitude: world.latitude - dy }, zoom))
    dragRef.current = { ...drag, x: event.clientX, y: event.clientY }
  }

  function onPointerUp(event: PointerEvent<HTMLDivElement>) {
    if (dragRef.current?.pointerId === event.pointerId) dragRef.current = null
  }

  function onMapKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    // Marker controls own Enter/Space; map shortcuts should not move focus away
    // or pan the canvas while a screen-reader user operates a stop or station.
    if ((event.target as Element).closest('[role="button"]')) return
    const step = event.shiftKey ? 140 : 70
    if (event.key === '+' || event.key === '=') { event.preventDefault(); zoomBy(1) }
    else if (event.key === '-') { event.preventDefault(); zoomBy(-1) }
    else if (event.key.startsWith('Arrow')) {
      event.preventDefault()
      const world = toWorld(center, zoom)
      const dx = event.key === 'ArrowRight' ? step : event.key === 'ArrowLeft' ? -step : 0
      const dy = event.key === 'ArrowDown' ? step : event.key === 'ArrowUp' ? -step : 0
      setCenter(fromWorld({ longitude: world.longitude + dx, latitude: world.latitude + dy }, zoom))
    }
  }

  return <section className="live-map-card" aria-label="Proposed fleet route map">
    <div className="live-map-header">
      <div><p className="eyebrow">Proposed route map · synthetic schedule</p><h4>Fleet operations area</h4></div>
      <span className="map-selection-hint">Vehicle positions are estimated from the saved schedule, not live GPS.</span>
    </div>
    <div className="map-fleet-picker" aria-label="Select an electric vehicle">
      <button type="button" className={`map-fleet-option overview ${selectedFleet === '' ? 'selected' : ''}`} aria-pressed={selectedFleet === ''} onClick={() => { setSelectedFleet(''); setActiveStop(null); setActiveStation(null); setActiveCluster(null) }}>
        <strong>Fleet replay</strong><small>Vehicles · stations · route stops</small>
      </button>
      {vehicles.map(vehicle => {
        const route = routes.find(item => item.fleet_code === vehicle.fleet_code)
        const deliveryCount = route?.stops.filter(stop => stop.stop_type === 'DELIVERY').length ?? 0
        const noRouteLabel = vehicle.current_soc_pct !== null && vehicle.current_soc_pct < vehicle.reserve_pct
          ? 'below reserve · held out'
          : `${vehicle.operational_status} · no route`
        return <button
          type="button"
          key={vehicle.id}
          className={`map-fleet-option ${selectedFleet === vehicle.fleet_code ? 'selected' : ''} ${route ? '' : 'unassigned'}`}
          aria-pressed={selectedFleet === vehicle.fleet_code}
          onClick={() => { setSelectedFleet(vehicle.fleet_code); setActiveStop(null); setActiveStation(null); setActiveCluster(null) }}
        >
          <strong>{vehicle.fleet_code}</strong>
          <small>{route ? `${deliveryCount} deliveries · min SOC ${route.minimum_soc_pct.toFixed(1)}%` : noRouteLabel}</small>
        </button>
      })}
    </div>
    {!selectedFleet && scheduleBounds.length > 0 && <div className="schedule-replay">
      <label htmlFor="schedule-replay-time">Schedule replay</label>
      <input id="schedule-replay-time" type="range" min={scheduleStart} max={Math.max(scheduleStart + 1, scheduleEnd)} step={15 * 60 * 1000} value={replayTime} onChange={event => setScheduleTime(Number(event.target.value))} aria-valuetext={new Date(replayTime).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' })} />
      <output htmlFor="schedule-replay-time">{new Date(replayTime).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</output>
      <small>Fixture interpolation between scheduled stops; not telemetry.</small>
    </div>}
    {selectedVehicle && <section className="selected-vehicle-kpis" aria-live="polite">
      <div className="selected-vehicle-title"><strong>{selectedVehicle.fleet_code}</strong><span>{selectedRoute ? 'Proposed route' : selectedVehicle.current_soc_pct !== null && selectedVehicle.current_soc_pct < selectedVehicle.reserve_pct ? 'Held out: below battery reserve' : 'No route assigned in this plan'}</span><span>{selectedVehicle.vehicle_type} · {selectedVehicle.status} · {selectedVehicle.operational_status}</span></div>
      <div className="vehicle-kpi-grid">
        <div><small>Route</small><strong>{selectedRoute ? `${selectedRoute.distance_km.toFixed(2)} km` : '—'}</strong><span>{selectedRoute ? `${selectedRoute.travel_minutes} travel min` : 'No route generated'}</span></div>
        <div><small>Battery capacity</small><strong>{selectedVehicle.usable_capacity_kwh.toFixed(1)} kWh</strong><span>Reserve {selectedRoute?.reserve_soc_pct ?? selectedVehicle.reserve_pct}%</span></div>
        <div><small>Start SOC</small><strong>{(selectedRoute?.initial_soc_pct ?? selectedVehicle.current_soc_pct)?.toFixed(1) ?? '—'}%</strong><span>Latest fleet state / proposed route</span></div>
        <div><small>Minimum / final SOC</small><strong>{selectedRoute ? `${selectedRoute.minimum_soc_pct.toFixed(1)} / ${selectedRoute.final_soc_pct.toFixed(1)}%` : '—'}</strong><span>{selectedRoute ? `Reserve ${selectedRoute.reserve_soc_pct.toFixed(1)}%` : `Reserve ${selectedVehicle.reserve_pct.toFixed(1)}%`}</span></div>
        <div><small>Modeled battery energy</small><strong>{selectedRoute ? `${selectedRoute.modeled_battery_energy_kwh.toFixed(2)} kWh` : '—'}</strong><span>Route simulator output</span></div>
        <div><small>Deliveries / sorties</small><strong>{selectedRoute ? selectedRoute.stops.filter(stop => stop.stop_type === 'DELIVERY').length : '—'}</strong><span>{selectedRoute ? 'Depot-return trips in sequence' : 'No delivery assignment'}</span></div>
        <div><small>Charging</small><strong>{selectedCharge ? `${selectedCharge.battery_stored_energy_kwh.toFixed(2)} kWh stored` : 'None'}</strong><span>{selectedCharge ? `${selectedCharge.duration_minutes.toFixed(1)} min · ${selectedCharge.charging_loss_kwh.toFixed(3)} kWh loss` : 'No selected session'}</span></div>
        <div><small>Payload capacity</small><strong>{selectedVehicle.payload_capacity_kg.toFixed(0)} kg</strong><span>Vehicle limit</span></div>
      </div>
    </section>}
    <div
      className="live-map-canvas"
      ref={mapRef}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onKeyDown={onMapKeyDown}
      onWheel={event => { event.preventDefault(); zoomBy(event.deltaY < 0 ? 1 : -1) }}
      role="application"
      aria-label="Interactive OpenStreetMap with selected proposed vehicle route; drag to pan and use controls or scroll to zoom"
      tabIndex={0}
    >
      <div className="map-tiles" aria-hidden="true">
        {tiles.map(tile => <img
          key={`${tile.rawX}-${tile.y}-${zoom}`}
          src={TILE_URL.replace('{z}', String(zoom)).replace('{x}', String(tile.x)).replace('{y}', String(tile.y))}
          alt=""
          draggable={false}
          loading="lazy"
          decoding="async"
          onError={() => setTilesUnavailable(true)}
          style={{ left: tile.rawX * TILE_SIZE - worldCenter.longitude + dimensions.width / 2, top: tile.y * TILE_SIZE - worldCenter.latitude + dimensions.height / 2 }}
        />)}
      </div>
      <svg className="map-overlay" width={dimensions.width} height={dimensions.height} viewBox={`0 0 ${dimensions.width} ${dimensions.height}`} aria-label="Vehicle routes and stops">
        {fleetClusters.map(cluster => {
          const first = cluster[0]
          const point = screenPoint(first.location)
          if (cluster.length > 1) {
            const label = `${cluster.length} EVs share this recorded location; open the list to select a vehicle`
            return <g key={`cluster-${first.location.latitude}-${first.location.longitude}`} className="map-vehicle-marker" role="button" tabIndex={0} aria-label={label} onPointerDown={event => event.stopPropagation()} onClick={() => setActiveCluster(cluster.map(item => item.vehicle))} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setActiveCluster(cluster.map(item => item.vehicle)) } }}>
              <circle cx={point.longitude} cy={point.latitude} r={15} fill="#173244" stroke="#fff" strokeWidth={3} />
              <text className="map-cluster-count" x={point.longitude} y={point.latitude + 4}>{cluster.length}</text>
              <title>{label}</title>
            </g>
          }
          const { route, vehicle, moving, nextStop, color } = first
          const next = nextStop ? screenPoint(nextStop.location) : null
          const vehicleLabel = route
            ? `${vehicle.fleet_code}, scheduled ${moving ? `en route to ${nextStop?.stop_type.replaceAll('_', ' ')}` : 'at a route stop'} at ${new Date(replayTime).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
            : `${vehicle.fleet_code}, no route in this proposal, latest recorded location, ${vehicle.operational_status}`
          return <g key={`position-${vehicle.fleet_code}`} className="map-vehicle-marker" role="button" tabIndex={0} aria-label={`${vehicleLabel}; select for vehicle details`} onPointerDown={event => event.stopPropagation()} onClick={() => setSelectedFleet(vehicle.fleet_code)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelectedFleet(vehicle.fleet_code) } }}>
            {moving && next && <line x1={point.longitude} y1={point.latitude} x2={next.longitude} y2={next.latitude} stroke={color} strokeWidth={2.5} strokeOpacity={0.82} strokeLinecap="round" />}
            <circle cx={point.longitude} cy={point.latitude} r={7} fill={color} stroke="#172b3a" strokeWidth={2.5} />
            <text className="map-vehicle-label" x={point.longitude + 10} y={point.latitude - 8}>{vehicle.fleet_code}</text>
            <title>{vehicleLabel}</title>
          </g>
        })}
        {visibleRoutes.map((route, routeIndex) => {
          const color = ROUTE_COLORS[routeIndex % ROUTE_COLORS.length]
          return <g key={route.fleet_code}>
            {route.legs.map((leg, index) => {
              const start = screenPoint(leg.origin)
              const end = screenPoint(leg.destination)
              return <line key={`${route.fleet_code}-leg-${index}`} x1={start.longitude} y1={start.latitude} x2={end.longitude} y2={end.latitude} stroke={color} strokeWidth={3} strokeOpacity={0.92} strokeLinecap="round" />
            })}
            {route.stops.map(stop => {
              const point = screenPoint(stop.location)
              const isDepot = stop.stop_type === 'DEPOT' || stop.stop_type === 'RETURN_TO_DEPOT'
              const isCharging = stop.stop_type === 'CHARGING'
              return <g key={`${route.fleet_code}-stop-${stop.sequence}`} className="map-marker" transform={`translate(${point.longitude} ${point.latitude})`} role="button" tabIndex={0} aria-label={`${route.fleet_code} ${stop.stop_type.replaceAll('_', ' ')} at ${timeLabel(stop.arrival)}`} onPointerDown={event => event.stopPropagation()} onClick={() => setActiveStop({ route, stop })} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setActiveStop({ route, stop }) } }}>
                <title>{`${route.fleet_code} · ${stop.stop_type.replaceAll('_', ' ')} · ${timeLabel(stop.arrival)}`}</title>
                <circle r={isDepot ? 7 : isCharging ? 8 : 5.5} fill={isCharging ? '#62c6ff' : isDepot ? '#101d19' : color} stroke={isDepot ? color : '#101d19'} strokeWidth={2.5} />
                {isCharging && <path d="M-2 -5 L2 -1 L0 0 L3 5 L-3 0 L-1 -1 Z" fill="#101d19" />}
              </g>
            })}
          </g>
        })}
        {stations.map(station => {
          const point = screenPoint(station)
          return <g key={station.id} className="map-station-marker" transform={`translate(${point.longitude} ${point.latitude})`} role="button" tabIndex={0} aria-label={`${station.name}, station limit ${station.shared_power_limit_kw} kilowatts`} onPointerDown={event => event.stopPropagation()} onClick={() => { setActiveStop(null); setActiveStation(station) }} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setActiveStop(null); setActiveStation(station) } }}>
            <title>{`${station.name} · shared limit ${station.shared_power_limit_kw} kW · ${station.status}`}</title>
            <path d="M0 -10 L9 0 L0 10 L-9 0 Z" fill="#f5a73b" stroke="#18241f" strokeWidth="2" />
          </g>
        })}
      </svg>
      <div className="map-controls" aria-label="Map zoom controls"><button type="button" onClick={() => zoomBy(1)} aria-label="Zoom in">+</button><button type="button" onClick={() => zoomBy(-1)} aria-label="Zoom out">−</button><button type="button" onClick={() => { const view = fitView(coordinates, dimensions.width, dimensions.height); setCenter(view.center); setZoom(view.zoom) }} aria-label="Fit selected routes">⌖</button></div>
      {activeStop && <aside className="map-popup"><button type="button" onClick={() => setActiveStop(null)} aria-label="Close stop details">×</button><strong>{activeStop.route.fleet_code} · {activeStop.stop.stop_type.replaceAll('_', ' ')}</strong><span>{activeStop.stop.delivery_id ? `Delivery ${activeStop.stop.delivery_id}` : activeStop.stop.charging_session_id ? 'Charging stop' : 'Depot'}</span><span>{timeLabel(activeStop.stop.arrival)}–{timeLabel(activeStop.stop.departure)}</span><span>{activeStop.stop.location.latitude.toFixed(5)}, {activeStop.stop.location.longitude.toFixed(5)}</span></aside>}
      {activeStation && <aside className="map-popup"><button type="button" onClick={() => setActiveStation(null)} aria-label="Close station details">×</button><strong>{activeStation.name}</strong><span>Charging station · {activeStation.status}</span><span>Station limit: {activeStation.shared_power_limit_kw} kW</span><span>{activeStation.latitude.toFixed(5)}, {activeStation.longitude.toFixed(5)}</span></aside>}
      {activeCluster && <aside className="map-popup map-cluster-popup"><button type="button" onClick={() => setActiveCluster(null)} aria-label="Close vehicle list">×</button><strong>{activeCluster.length} EVs at this location</strong><span>Symbols are clustered because their recorded coordinates match.</span>{activeCluster.map(vehicle => <button className="cluster-vehicle-link" type="button" key={vehicle.id} onClick={() => { setSelectedFleet(vehicle.fleet_code); setActiveCluster(null) }}><strong>{vehicle.fleet_code}</strong><span>{vehicle.operational_status} · {vehicle.current_soc_pct === null ? 'SOC unavailable' : `${vehicle.current_soc_pct.toFixed(0)}% SOC`}</span></button>)}</aside>}
      {tilesUnavailable && <div className="map-tile-warning" role="status">Basemap tiles are unavailable; route overlays remain visible.</div>}
      <div className="map-attribution"><a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors</a></div>
      <div className="map-zoom-label">Zoom {zoom} · drag to pan · scroll to zoom</div>
    </div>
    <div className="map-legend"><span><i className="legend-vehicle" />EV</span><span><i className="legend-delivery" />Delivery</span><span><i className="legend-depot" />Depot</span><span><i className="legend-charge" />Charging stop</span><span><i className="legend-station" />Charging site</span><span className="map-data-disclosure">Fixture route segments and schedule positions are estimates, not live GPS. Co-located vehicles are clustered at their actual shared coordinate.</span></div>
    <small className="map-provenance">{selectedRoute ? `${selectedRoute.fleet_code} route shown · ${selectedRoute.stops.filter(stop => stop.stop_type === 'DELIVERY').length} delivery sorties include depot returns.` : `${fleetPositions.length} of ${vehicles.length} EVs shown · select an EV to inspect its route and battery.`} Map tiles load on demand from OpenStreetMap.</small>
  </section>
}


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
    <RouterRoute path="/" element={<OverviewPage />} />
    <RouterRoute path="/fleet" element={<FleetPage />} />
    <RouterRoute path="/deliveries" element={<DeliveriesPage />} />
    <RouterRoute path="/routes" element={<RoutesPage />} />
    <RouterRoute path="/planning" element={<PlanningPage />} />
    <RouterRoute path="/charging" element={<ChargingPage />} />
    <RouterRoute path="/validation" element={<ValidationPage />} />
    <RouterRoute path="*" element={<Navigate to="/" replace />} />
  </Routes></AppShell>
}
