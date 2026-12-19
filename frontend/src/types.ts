export type FleetSummary = {
  vehicles: number
  active_vehicles: number
  deliveries: number
  pending_deliveries: number
  stations: number
  connectors: number
  available_connectors: number
  dataset: string
}

export type Vehicle = {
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

export type Delivery = {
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

export type Connector = { id: string; code: string; type: string; power_kw: number; status: string }
export type Station = {
  id: string
  name: string
  latitude: number
  longitude: number
  status: string
  shared_power_limit_kw: number
  shared_power_basis: string
  connectors: Connector[]
}

export type RoutePoint = { latitude: number; longitude: number }
export type RouteStop = {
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
export type RouteLeg = {
  origin: RoutePoint
  destination: RoutePoint
  distance_km: number
  travel_minutes: number
  energy_kwh: number
  soc_before_pct: number
  soc_after_pct: number
  provenance: string
}
export type VehicleRoute = {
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

export type ChargingSession = {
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

export type PlanResult = {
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

export type PlanningRun = {
  id: string
  status: string
  profile: string
  created_at?: string
  result?: PlanResult | null
  error?: string | null
}
