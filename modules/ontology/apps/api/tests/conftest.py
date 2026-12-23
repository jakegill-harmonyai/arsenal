"""Provision compute independently of the behavior being tested."""

import os
from pathlib import Path
from typing import NamedTuple

import pytest

from ontology.model import DuckDB, Runtimes


class ReplayProfiles(NamedTuple):
    inventory: Runtimes
    target: str
    home: Path
    catalog: str
    preseeded: bool


def pytest_addoption(parser):
    parser.addoption(
        "--live-runtimes", action="store_true", help="Run runtime replay checks against two real engines and a pre-seeded shared test catalog"
    )


@pytest.fixture
def runtime_inventory():
    # The regular suite owns two inexpensive profiles with no external endpoints.
    # The default is deliberately neither the first entry nor named "local".
    return Runtimes(default="batch", installed={"audit": DuckDB(threads=1), "batch": DuckDB(threads=2)})


@pytest.fixture
def replay_profiles(runtime_inventory, tmp_path, pytestconfig):
    """Exercise the same contract against a supplied, pre-seeded catalog on explicit request."""
    home = None
    if pytestconfig.getoption("--live-runtimes"):
        home = os.getenv("ONTOLOGY_TEST_HOME") or os.getenv("ONTOLOGY_SPARK_TEST_HOME")
        if not home:
            pytest.fail("--live-runtimes requires ONTOLOGY_TEST_HOME for a pre-seeded test catalog")
        examples = Path(__file__).resolve().parents[1] / "examples"
        inventory = Runtimes.load(Path(os.getenv("ONTOLOGY_TEST_RUNTIMES", examples / "runtimes.yaml")))
        catalog = os.getenv("ONTOLOGY_TEST_CATALOG", "local")
    else:
        inventory = runtime_inventory
        catalog = "local"
    primary = inventory.selection()
    replay = os.getenv("ONTOLOGY_TEST_REPLAY_RUNTIME") if home else None
    alternatives = inventory.installed.keys() - {primary}
    if replay is None and len(alternatives) == 1:
        replay = next(iter(alternatives))
    if replay not in alternatives:
        pytest.fail("Set ONTOLOGY_TEST_REPLAY_RUNTIME to a distinct installed profile")
    if home and inventory.installed[primary].engine == inventory.installed[replay].engine:
        pytest.fail("Live cross-engine verification requires two different engines")
    return ReplayProfiles(inventory, replay, Path(home) if home else tmp_path, catalog, bool(home))
