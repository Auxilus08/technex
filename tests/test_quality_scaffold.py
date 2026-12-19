"""Smoke tests for the project-level test harness.

These tests validate only the development foundation. Feature and domain tests
belong beside the implementation introduced in later phases.
"""

import sys

import pytest


@pytest.mark.unit
def test_supported_python_runtime() -> None:
    """The project requires Python 3.12 or newer within the supported range."""

    assert sys.version_info >= (3, 12)


@pytest.mark.unit
def test_deterministic_seed_fixture(deterministic_seed: int) -> None:
    """Synthetic-data tests have a stable default seed available."""

    assert deterministic_seed == 20261219
