"""API handler persistence checks for the two deterministic plan scenarios."""

import pytest
from app.db.base import Base
from app.planning.service import PlanRequest
from app.seed import seed_master_data
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.mark.parametrize("scenario, expected_sessions", [("BASELINE", 0), ("CHARGING_REQUIRED", 1)])
def test_planning_run_handlers_persist_and_return_routes(
    monkeypatch: pytest.MonkeyPatch, scenario: str, expected_sessions: int
) -> None:
    from app.api.v1 import operations

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        seed_master_data(session)
    monkeypatch.setattr(operations, "SessionFactory", factory)

    try:
        stations = operations.charging_infrastructure()
        assert len(stations) == 6
        assert all("latitude" in item and "longitude" in item for item in stations)
        fleet = operations.vehicles()
        assert len(fleet) == 20
        assert all(item["current_location"] is not None for item in fleet)
        created = operations.create_planning_run(PlanRequest(scenario=scenario))
        assert created.status == "FEASIBLE"
        run = operations.get_planning_run(created.id)
        assert run.status == "FEASIBLE"
        assert run.result is not None
        assert len(run.result["assignments"]) == 50
        assert run.result["validation"]["status"] == "PASSED"
        assert sum(len(route["legs"]) for route in run.result["routes"]) > 0
        assert len(run.result["charging_sessions"]) == expected_sessions
        diagnostics = operations.get_planning_diagnostics(created.id)
        assert diagnostics["status"] == "FEASIBLE"
    finally:
        engine.dispose()
