"""Deterministic offline routing contracts for the synthetic planning fixture.

The fixture provider deliberately labels its geographic line and road factor as
synthetic. It does not represent an observed or live road network.
"""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class Location(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class RouteLeg(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    origin: Location
    destination: Location
    distance_km: float = Field(ge=0)
    travel_minutes: int = Field(ge=0)
    provenance: str
    energy_kwh: float = Field(ge=0)
    soc_before_pct: float = Field(ge=0, le=100)
    soc_after_pct: float = Field(ge=0, le=100)


class RouteStop(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    sequence: int = Field(ge=0)
    stop_type: Literal["DEPOT", "DELIVERY", "CHARGING", "RETURN_TO_DEPOT"]
    location: Location
    arrival: str
    departure: str
    service_minutes: int = Field(ge=0)
    payload_before_kg: float = Field(ge=0)
    payload_after_kg: float = Field(ge=0)
    soc_before_pct: float = Field(ge=0, le=100)
    soc_after_pct: float = Field(ge=0, le=100)
    delivery_id: str | None = None
    charging_session_id: str | None = None


class VehicleRoute(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    route_id: str
    vehicle_id: str
    fleet_code: str
    stops: tuple[RouteStop, ...]
    legs: tuple[RouteLeg, ...]
    distance_km: float = Field(ge=0)
    travel_minutes: int = Field(ge=0)
    modeled_battery_energy_kwh: float = Field(ge=0)
    initial_soc_pct: float = Field(ge=0, le=100)
    final_soc_pct: float = Field(ge=0, le=100)
    minimum_soc_pct: float = Field(ge=0, le=100)
    reserve_soc_pct: float = Field(ge=0, le=100)
    provenance: str


class RoutingProvider(Protocol):
    name: str

    def leg(self, origin: Location, destination: Location) -> tuple[float, int, str]: ...


class DeterministicFixtureRoutingProvider:
    """Offline fixture route: deterministic geodesic distance times 1.25."""

    name = "synthetic_fixture_geodesic_x1.25_v1"

    def leg(self, origin: Location, destination: Location) -> tuple[float, int, str]:
        lat_a, lon_a = radians(origin.latitude), radians(origin.longitude)
        lat_b, lon_b = radians(destination.latitude), radians(destination.longitude)
        d_lat, d_lon = lat_b - lat_a, lon_b - lon_a
        a = sin(d_lat / 2) ** 2 + cos(lat_a) * cos(lat_b) * sin(d_lon / 2) ** 2
        km = 2 * 6371.0088 * asin(sqrt(a)) * 1.25
        minutes = int((km * 1000 / 10.0 + 59.999) // 60)
        return km, minutes, self.name
