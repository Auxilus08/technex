"""Shared pytest configuration for backend and domain tests."""

from collections.abc import Iterator

import pytest


@pytest.fixture
def deterministic_seed() -> Iterator[int]:
    """Provide a stable seed for synthetic fixtures and reproducible tests."""

    yield 20261219
