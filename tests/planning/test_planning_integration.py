"""Integration checks for both deterministic planning scenarios."""

from collections.abc import Iterator

import pytest
from app.db.base import Base
from app.models import ChargingConnector
from app.planning.service import PlanRequest, create_demo_plan
from app.seed import seed_master_data
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@pytest.fixture
def planning_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_master_data(session)
        yield session
    engine.dispose()


def test_baseline_scenario_remains_a_valid_zero_charge_plan(planning_session: Session) -> None:
    result = create_demo_plan(planning_session, PlanRequest(scenario="BASELINE"))

    assert result.status == "FEASIBLE"
    assert result.scenario == "BASELINE"
    assert len(result.assignments) == 50
    assert result.charging_sessions == []
    assert result.summary["charging_sessions"] == 0
    assert result.validation["status"] == "PASSED"
    assert len(result.routes) == result.summary["vehicles_used"]
    route_stops = [stop for route in result.routes for stop in route.stops]
    assert sum(stop.stop_type == "DELIVERY" for stop in route_stops) == 50
    assert all(route.legs for route in result.routes)
    assert all(route.minimum_soc_pct >= route.reserve_soc_pct for route in result.routes)
    assert (
        result.optimizer["objective_name"]
        == "modeled_synthetic_depot_round_trip_battery_energy_wh_at_full_soc_then_stable_vehicle_rank"
    )
    assert result.optimizer["optimality_proven"] is True
    assert any("G:grid energy" in item for item in result.objectives_excluded)
    assert any("W:charging-start delay" in item for item in result.objectives_excluded)


def test_charging_required_scenario_runs_simulator_selector_and_capacity_validation(
    planning_session: Session,
) -> None:
    result = create_demo_plan(planning_session, PlanRequest(scenario="CHARGING_REQUIRED"))

    assert result.status == "FEASIBLE"
    assert result.scenario == "CHARGING_REQUIRED"
    assert len(result.assignments) == 50
    assert len(result.charging_sessions) == 1
    charge = result.charging_sessions[0]
    assert charge["fleet_code"] == "EV-001"
    assert charge["start"] < charge["end"]
    assert charge["connector_type"] == "CCS"
    assert charge["capacity_validated"] is True
    assert charge["capacity_validator_version"] == "charging-capacity-v1"
    assert charge["charging_model_version"] == "charging-session-v1"
    assert charge["charging_session_re_simulated"] is True
    assert charge["initial_soc_pct"] == 21.0
    assert charge["final_soc_pct"] == 40.0
    assert charge["battery_stored_energy_kwh"] == pytest.approx(8.55)
    assert charge["station_delivered_energy_kwh"] > charge["battery_stored_energy_kwh"]
    assert charge["charging_loss_kwh"] > 0
    assert charge["station_shared_power_limit_kw"] == 160

    forced = [
        item
        for item in result.assignments
        if item.fleet_code == "EV-001"
        and item.reference in {"DEL-20260115-003", "DEL-20260115-014"}
    ]
    assert len(forced) == 2
    precharge_available_kwh = (21.0 - 20.0) / 100 * 45.0
    assert sum(item.energy_kwh for item in forced) > precharge_available_kwh
    ev_assignments = sorted(
        (item for item in result.assignments if item.fleet_code == "EV-001"),
        key=lambda item: item.scheduled_start,
    )
    assert ev_assignments[0].initial_soc_pct >= charge["final_soc_pct"] - 1e-8
    assert ev_assignments[0].scheduled_start >= charge["end"]
    assert all(item.initial_soc_pct >= item.reserve_soc_pct for item in ev_assignments)
    average_station_power = charge["station_delivered_energy_kwh"] / (
        charge["duration_minutes"] / 60
    )
    assert average_station_power <= 150
    assert result.optimizer["stages"]["charging_candidate_selection"]["status"] == "OPTIMAL"
    assert result.optimizer["stages"]["charging_candidate_selection"]["optimality_proven"] is True
    assert result.optimizer["stages"]["fleet_assignment"]["status"] == "OPTIMAL"
    ev_route = next(route for route in result.routes if route.fleet_code == "EV-001")
    charging_stops = [stop for stop in ev_route.stops if stop.stop_type == "CHARGING"]
    assert len(charging_stops) == 1
    assert charging_stops[0].charging_session_id == charge["session_id"]
    assert ev_route.legs
    assert ev_route.minimum_soc_pct >= ev_route.reserve_soc_pct
    assert result.validation["status"] == "PASSED"


def test_infeasible_charge_connector_fails_with_actionable_diagnostic(
    planning_session: Session,
) -> None:
    connector = planning_session.query(ChargingConnector).filter_by(connector_code="S1-C1").one()
    connector.status = "unavailable"
    planning_session.query(ChargingConnector).filter_by(
        connector_code="S1-C2"
    ).one().status = "unavailable"
    planning_session.flush()

    with pytest.raises(ValueError, match="needs an available CCS connector"):
        create_demo_plan(planning_session, PlanRequest(scenario="CHARGING_REQUIRED"))
