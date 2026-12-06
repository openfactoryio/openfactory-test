""" Deployment tests for OpenFactoryStreamlitApp Prometheus metrics. """

import os
from collections.abc import Callable
from time import monotonic, sleep
from urllib.parse import urlsplit

import pytest
import requests
from prometheus_client.parser import text_string_to_metric_families

from openfactory.assets import Asset
from openfactory.kafka import KSQLDBClient


PROMETHEUS_URL = "http://localhost:9090"
BASE_DOMAIN = "openfactory.local"
APP = "demo-streamlit-app"
METRICS_PATH = "/metrics"
TIMEOUT = 10
# SDK discovery refresh: 30 s; scrape interval: 15 s. Allow both plus margin.
SCRAPE_TIMEOUT = 65
SENDER_UUID = "test-uuid"
COUNTER = "demo_machine_parts_produced_total"
TEMPERATURE = "demo_machine_temperature_celsius"
RUNNING = "demo_machine_running"
MACHINE_METRICS = (COUNTER, TEMPERATURE, RUNNING)


def metrics_url(path: str = METRICS_PATH, routing: str = "hostname") -> str:
    """ Return the URL of an endpoint through the requested Traefik route. """
    if routing == "hostname":
        return f"http://{APP}.{BASE_DOMAIN}{path}"
    return f"http://localhost/{APP}{path}"


def read_metrics(url: str) -> dict[str, float]:
    """ Retrieve and parse the OpenFactory Prometheus exposition. """
    response = requests.get(url, timeout=TIMEOUT, allow_redirects=False)
    assert response.status_code == 200, f"{url}: {response.status_code}"
    assert "text/plain" in response.headers.get("Content-Type", ""), url
    return {
        sample.name: sample.value
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    }


def prometheus_data(endpoint: str, params: dict[str, str] | None = None) -> dict:
    """ Retrieve data from the Prometheus HTTP API. """
    response = requests.get(f"{PROMETHEUS_URL}/api/v1/{endpoint}", params=params, timeout=TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    assert payload["status"] == "success", payload
    return payload["data"]


def query_metric(metric: str) -> float | None:
    """ Query the sample for one deployed machine, or None before its first scrape. """
    query = f'{metric}{{job="openfactory",instance="{APP}:4000"}}'
    data = prometheus_data("query", {"query": query})
    assert data["resultType"] == "vector"
    samples = data["result"]
    if not samples:
        return None
    assert len(samples) == 1, f"Expected one series for {query}: {samples}"
    return float(samples[0]["value"][1])


def wait_for(predicate: Callable[[], bool], timeout: int, message: str) -> None:
    """ Poll an asynchronous condition until it succeeds or the deadline expires. """
    deadline = monotonic() + timeout
    while True:
        if predicate():
            return
        if monotonic() >= deadline:
            pytest.fail(message)
        sleep(1)


@pytest.mark.parametrize("routing", ("hostname", "path"))
class TestStreamlitMetricsEndpoints:
    """ Check metrics exposition through both Traefik routes. """

    def test_openfactory_metrics(self, routing: str) -> None:
        """ Standard and application metrics are exposed in Prometheus format. """
        samples = read_metrics(metrics_url(routing=routing))
        assert samples["python_info"] == 1
        assert {"process_cpu_seconds_total", "process_resident_memory_bytes", *MACHINE_METRICS} <= samples.keys()
        assert samples[COUNTER] >= 0
        assert samples[TEMPERATURE] >= 20
        assert samples[RUNNING] in (0, 1)

    def test_native_metrics(self, routing: str) -> None:
        """ Native Streamlit metrics remain available; do not test their internals. """
        response = requests.get(metrics_url("/_stcore/metrics", routing), timeout=TIMEOUT, allow_redirects=False)
        assert response.status_code == 200
        assert "application/openmetrics-text" in response.headers.get("Content-Type", "")
        assert response.content


def test_routing_exposes_same_registry() -> None:
    """ Both routes reach the same process without comparing changing samples. """
    hostname_samples = read_metrics(metrics_url())
    path_samples = read_metrics(metrics_url(routing="path"))
    assert hostname_samples["process_start_time_seconds"] == path_samples["process_start_time_seconds"]
    assert set(MACHINE_METRICS) <= hostname_samples.keys() & path_samples.keys()


def test_prometheus_discovery_and_scraping() -> None:
    """ The registered endpoint is discovered, healthy and actually scraped. """
    def target_is_up() -> bool:
        targets = prometheus_data("targets")["activeTargets"]
        for target in targets:
            labels = target["labels"]
            if labels.get("job") == "openfactory" and labels.get("instance") == f"{APP}:4000":
                url = urlsplit(target["scrapeUrl"])
                return url.netloc == f"{APP}:4000" and url.path == METRICS_PATH and target["health"] == "up"
        return False

    wait_for(target_is_up, SCRAPE_TIMEOUT, f"No healthy Prometheus target for {APP}:4000{METRICS_PATH}")
    for metric in MACHINE_METRICS:
        wait_for(lambda: query_metric(metric) is not None, SCRAPE_TIMEOUT, f"{metric} not scraped for {APP}")


def test_production_counter_is_scraped() -> None:
    """ Remote production changes the HTTP counter and reaches Prometheus. """
    ksql = KSQLDBClient(os.getenv("KSQLDB_URL"))
    try:
        app = Asset(APP.upper(), ksqlClient=ksql, bootstrap_servers=os.getenv("KAFKA_BROKER"))
        try:
            app.stop_machine(sender_uuid=SENDER_UUID)
            assert app.wait_until("status", "STOPPED", timeout=TIMEOUT)
            url = metrics_url()
            baseline = read_metrics(url)[COUNTER]

            app.start_machine(sender_uuid=SENDER_UUID)
            assert app.wait_until("status", "RUNNING", timeout=TIMEOUT)
            wait_for(lambda: read_metrics(url)[COUNTER] > baseline, TIMEOUT, "Production counter did not increase")

            def counter_was_scraped() -> bool:
                value = query_metric(COUNTER)
                return value is not None and value > baseline

            wait_for(counter_was_scraped, SCRAPE_TIMEOUT, "Prometheus did not scrape the increased production counter")
        finally:
            try:
                app.stop_machine(sender_uuid=SENDER_UUID)
                assert app.wait_until("status", "STOPPED", timeout=TIMEOUT)
                app.reset_counter(sender_uuid=SENDER_UUID)
                assert app.wait_until("counter", 0, timeout=TIMEOUT)
            finally:
                app.close()
    finally:
        ksql.close()
