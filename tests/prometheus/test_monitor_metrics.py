""" Deployment smoke tests for the released OpenFactory Monitor. """

import os
from collections.abc import Callable
from time import monotonic, sleep

import requests

from openfactory import OpenFactory
from openfactory.kafka import KSQLDBClient


ASSET_UUID = "OPENFACTORY-MONITOR"
PROMETHEUS_URL = "http://localhost:9090"
TIMEOUT = 10
# Allow time for startup, service discovery (30 s) and scraping (15 s).
STARTUP_TIMEOUT = 65
PREFIX = "openfactory_monitor_"
EXPECTED_METRICS = {
    f"{PREFIX}{name}" for name in (
        "build_info",
        "deployed_assets",
        "available_assets",
        "unavailable_assets",
        "asset_attribute_end_to_end_latency_seconds",
        "asset_attribute_ingestion_latency_seconds",
        "ksqldb_latency_seconds",
        "kafka_latency_seconds",
        "fan_out_layer_latency_seconds",
        "opcua_end_to_end_latency_seconds",
        "opcua_gateway_latency_seconds",
        "opcua_kafka_latency_seconds",
        "shdr_end_to_end_latency_seconds",
        "shdr_gateway_latency_seconds",
        "shdr_kafka_latency_seconds",
    )
}


def wait_for(predicate: Callable[[], bool]) -> bool:
    """ Wait for an asynchronous deployment or scrape condition. """
    deadline = monotonic() + STARTUP_TIMEOUT
    while True:
        if predicate():
            return True
        if monotonic() >= deadline:
            return False
        sleep(1)


def test_monitor_available() -> None:
    """ The released Monitor registers as an available OpenFactory asset. """
    ksql = KSQLDBClient(os.getenv("KSQLDB_URL"))
    try:
        ofa = OpenFactory(ksqlClient=ksql, asset_url=os.getenv("ASSET_ROUTER_URL"))
        assert wait_for(lambda: ASSET_UUID in ofa.available_assets_uuid()), (
            f"{ASSET_UUID} did not become available"
        )
    finally:
        ksql.close()


def test_monitor_metrics_are_scraped() -> None:
    """ Prometheus collects all expected metrics from the deployed Monitor. """
    query = '{__name__=~"openfactory_monitor_.*",job="openfactory",instance="openfactory-monitor:4000"}'
    samples: dict[str, float] = {}

    def metrics_available() -> bool:
        response = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query", params={"query": query}, timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        assert payload["status"] == "success", payload
        assert payload["data"]["resultType"] == "vector"
        samples.clear()
        samples.update({
            series["metric"]["__name__"]: float(series["value"][1])
            for series in payload["data"]["result"]
        })
        return EXPECTED_METRICS <= samples.keys() and samples[f"{PREFIX}deployed_assets"] > 0

    assert wait_for(metrics_available), (
        f"Missing Monitor metrics: {sorted(EXPECTED_METRICS - samples.keys())}; "
        f"deployed_assets: {samples.get(f'{PREFIX}deployed_assets')}"
    )
