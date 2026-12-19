"""Fixture routing contract regression checks."""

from app.planning.routing import DeterministicFixtureRoutingProvider, Location


def test_fixture_routing_provider_is_deterministic_and_discloses_synthetic_source() -> None:
    provider = DeterministicFixtureRoutingProvider()
    depot = Location(latitude=21.1458, longitude=79.0882)
    destination = Location(latitude=21.178, longitude=79.085)

    first = provider.leg(depot, destination)
    second = provider.leg(depot, destination)

    assert first == second
    assert first[0] > 0
    assert first[1] > 0
    assert first[2] == "synthetic_fixture_geodesic_x1.25_v1"
