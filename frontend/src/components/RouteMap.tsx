import { useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'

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
export type MapStation = Point & { id: string; name: string; status: string; shared_power_limit_kw: number }
export type MapVehicle = {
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

export function RouteMap({ routes, stations = [], vehicles = [], chargingSessions = [] }: { routes: Route[]; stations?: MapStation[]; vehicles?: MapVehicle[]; chargingSessions?: Charge[] }) {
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
