"""Master-data and one-day demo planning API."""

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.db.session import make_session_factory
from app.models import ChargingConnector, ChargingStation, Delivery, PlanningRun, Vehicle
from app.planning.service import PlanningResult, PlanRequest, create_demo_plan

router = APIRouter(tags=["operations"])
SessionFactory = make_session_factory()


class RunCreated(BaseModel):
    id: str
    status: str
    profile: str


class RunView(BaseModel):
    id: str
    status: str
    profile: str
    created_at: str
    result: dict[str, Any] | None = None
    error: str | None = None


@router.get("/fleet/summary")
def fleet_summary() -> dict[str, int | str]:
    with SessionFactory() as session:
        return {
            "vehicles": session.scalar(select(func.count()).select_from(Vehicle)) or 0,
            "active_vehicles": session.scalar(
                select(func.count()).select_from(Vehicle).where(Vehicle.status == "active")
            )
            or 0,
            "deliveries": session.scalar(select(func.count()).select_from(Delivery)) or 0,
            "pending_deliveries": session.scalar(
                select(func.count()).select_from(Delivery).where(Delivery.status == "pending")
            )
            or 0,
            "stations": session.scalar(select(func.count()).select_from(ChargingStation)) or 0,
            "connectors": session.scalar(select(func.count()).select_from(ChargingConnector)) or 0,
            "available_connectors": session.scalar(
                select(func.count())
                .select_from(ChargingConnector)
                .where(ChargingConnector.status == "available")
            )
            or 0,
            "dataset": "synthetic",
        }


@router.get("/vehicles")
def vehicles() -> list[dict[str, Any]]:
    with SessionFactory() as session:
        items = (
            session.scalars(
                select(Vehicle)
                .options(
                    joinedload(Vehicle.state_samples),
                    joinedload(Vehicle.availability_windows),
                )
                .order_by(Vehicle.fleet_code)
            )
            .unique()
            .all()
        )

        def serialize(item: Vehicle) -> dict[str, Any]:
            latest = max(item.state_samples, key=lambda state: state.observed_at, default=None)
            location = (
                {"latitude": float(latest.latitude), "longitude": float(latest.longitude)}
                if latest is not None
                and latest.latitude is not None
                and latest.longitude is not None
                else None
            )
            return {
                "id": item.id,
                "fleet_code": item.fleet_code,
                "vehicle_type": item.vehicle_type,
                "status": item.status,
                "payload_capacity_kg": float(item.payload_capacity_kg),
                "battery": item.battery_spec.name,
                "usable_capacity_kwh": float(item.battery_spec.usable_capacity_kwh),
                "reserve_pct": float(item.battery_spec.min_reserve_pct),
                "current_soc_pct": float(latest.soc_pct) if latest is not None else None,
                "current_location": location,
                "operational_status": latest.operational_status
                if latest is not None
                else "unknown",
                "availability_windows": [
                    {
                        "starts_at": item.starts_at.isoformat(),
                        "ends_at": item.ends_at.isoformat(),
                        "status": item.availability_status,
                    }
                    for item in sorted(item.availability_windows, key=lambda row: row.starts_at)
                ],
            }

        return [serialize(item) for item in items]


@router.get("/deliveries")
def deliveries() -> list[dict[str, Any]]:
    with SessionFactory() as session:
        items = session.scalars(select(Delivery).order_by(Delivery.external_reference)).all()
        return [
            {
                "id": item.id,
                "reference": item.external_reference,
                "destination": {
                    "latitude": float(item.destination_latitude),
                    "longitude": float(item.destination_longitude),
                },
                "load_kg": float(item.load_kg),
                "service_minutes": item.service_duration_minutes,
                "window_start": item.window_start.isoformat(),
                "window_end": item.window_end.isoformat(),
                "mandatory": item.window_is_hard,
                "priority": item.priority,
                "status": item.status,
            }
            for item in items
        ]


@router.get("/charging/infrastructure")
def charging_infrastructure() -> list[dict[str, Any]]:
    with SessionFactory() as session:
        stations = session.scalars(
            select(ChargingStation).options().order_by(ChargingStation.name)
        ).all()
        return [
            {
                "id": station.id,
                "name": station.name,
                "latitude": float(station.latitude),
                "longitude": float(station.longitude),
                "status": station.status,
                "shared_power_limit_kw": float(station.shared_power_limit_kw),
                "shared_power_basis": station.shared_power_basis,
                "connectors": [
                    {
                        "id": connector.id,
                        "code": connector.connector_code,
                        "type": connector.connector_type,
                        "power_kw": float(connector.power_kw),
                        "status": connector.status,
                    }
                    for connector in station.connectors
                ],
            }
            for station in stations
        ]


@router.post("/planning-runs", response_model=RunCreated, status_code=status.HTTP_201_CREATED)
def create_planning_run(request: PlanRequest) -> RunCreated:
    run = PlanningRun(
        status="RUNNING",
        profile=request.profile,
        request_snapshot=request.model_dump(mode="json"),
    )
    with SessionFactory() as session:
        session.add(run)
        session.commit()
        session.refresh(run)
        try:
            result: PlanningResult = create_demo_plan(session, request)
            run.status = result.status
            run.result_snapshot = result.model_dump(mode="json")
            session.commit()
        except ValueError as exc:
            run.status = "FAILED"
            run.error_detail = str(exc)
            session.commit()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            run.status = "FAILED"
            run.error_detail = str(exc)
            session.commit()
            raise HTTPException(status_code=500, detail=f"planning run failed: {exc}") from exc
        return RunCreated(id=run.id, status=run.status, profile=run.profile)


@router.get("/planning-runs/latest", response_model=RunView)
def latest_planning_run() -> RunView:
    with SessionFactory() as session:
        run = session.scalar(select(PlanningRun).order_by(PlanningRun.created_at.desc()).limit(1))
        if run is None:
            raise HTTPException(status_code=404, detail="no planning run exists")
        return RunView(
            id=run.id,
            status=run.status,
            profile=run.profile,
            created_at=run.created_at.isoformat(),
            result=run.result_snapshot,
            error=run.error_detail,
        )


@router.get("/planning-runs/{run_id}", response_model=RunView)
def get_planning_run(run_id: str) -> RunView:
    with SessionFactory() as session:
        run = session.get(PlanningRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="planning run not found")
        return RunView(
            id=run.id,
            status=run.status,
            profile=run.profile,
            created_at=run.created_at.isoformat(),
            result=run.result_snapshot,
            error=run.error_detail,
        )


@router.get("/planning-runs/{run_id}/diagnostics")
def get_planning_diagnostics(run_id: str) -> dict[str, Any]:
    run = get_planning_run(run_id)
    if run.result is None:
        return {"status": run.status, "error": run.error, "diagnostics": []}
    return {
        "status": run.status,
        "diagnostics": run.result.get("diagnostics", []),
        "provenance": run.result.get("provenance", {}),
        "optimizer": run.result.get("optimizer", {}),
    }
