""" Deployment tests for the OpenFactory Monitor and its probes. """

import os
from time import monotonic, sleep

import pytest
from openfactory import OpenFactory
from openfactory.kafka import KSQLDBClient


EXPECTED_ASSETS = ("OPENFACTORY-MONITOR", "OPCUA-PROBE", "SHDR-PROBE")
STARTUP_TIMEOUT = 65


@pytest.mark.parametrize("asset_uuid", EXPECTED_ASSETS)
def test_monitor_asset_available(asset_uuid: str) -> None:
    """ The Monitor and its automatically deployed probes are available. """
    ksql = KSQLDBClient(os.getenv("KSQLDB_URL"))
    try:
        ofa = OpenFactory(ksqlClient=ksql, asset_url=os.getenv("ASSET_ROUTER_URL"))
        deadline = monotonic() + STARTUP_TIMEOUT
        while asset_uuid not in ofa.available_assets_uuid():
            if monotonic() >= deadline:
                pytest.fail(f"{asset_uuid} did not become available")
            sleep(1)
    finally:
        ksql.close()
