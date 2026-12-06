""" Deployment tests for OpenFactoryFlaskApp Prometheus metrics. """

from collections.abc import Callable
from time import monotonic, sleep
from urllib.parse import urlsplit

import pytest
import requests
from prometheus_client.parser import text_string_to_metric_families


PROMETHEUS_URL = "http://localhost:9090"
APP = "demo-flask-app"
INSTANCE = f"{APP}:5000"
METRICS_PATH = "/metrics"
METRICS_URLS = (
    f"http://{APP}.openfactory.local{METRICS_PATH}",
    f"http://localhost/{APP}{METRICS_PATH}",
)
COUNTER = "demo_flask_cycles_total"
TIMEOUT = 10
# SDK discovery refresh: 30 s; scrape interval: 15 s. Allow both plus margin.
SCRAPE_TIMEOUT = 65


def read_metrics(url: str) -> dict[str, float]:
    """ Retrieve and parse metrics from the deployed Flask application. """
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


def query_counter() -> float | None:
    """ Retrieve the Flask counter from Prometheus, if already scraped. """
    query = f'{COUNTER}{{job="openfactory",instance="{INSTANCE}"}}'
    data = prometheus_data("query", {"query": query})
    assert data["resultType"] == "vector"
    samples = data["result"]
    if not samples:
        return None
    assert len(samples) == 1, f"Expected one series for {query}: {samples}"
    return float(samples[0]["value"][1])


def wait_for(predicate: Callable[[], bool], timeout: int, message: str) -> None:
    """ Poll a condition with a bounded deadline. """
    deadline = monotonic() + timeout
    while True:
        if predicate():
            return
        if monotonic() >= deadline:
            pytest.fail(message)
        sleep(1)


@pytest.mark.parametrize("url", METRICS_URLS, ids=("hostname", "path"))
def test_flask_metrics_endpoint(url: str) -> None:
    """ Standard and application metrics are exposed through Traefik. """
    samples = read_metrics(url)
    assert samples["python_info"] == 1
    assert {"process_cpu_seconds_total", "process_resident_memory_bytes", COUNTER} <= samples.keys()
    assert samples[COUNTER] >= 0


def test_flask_metrics_discovery_and_scraping() -> None:
    """ Prometheus discovers the correct Flask endpoint and collects its counter. """
    def target_is_up() -> bool:
        for target in prometheus_data("targets")["activeTargets"]:
            labels = target["labels"]
            if labels.get("job") == "openfactory" and labels.get("instance") == INSTANCE:
                url = urlsplit(target["scrapeUrl"])
                return url.netloc == INSTANCE and url.path == METRICS_PATH and target["health"] == "up"
        return False

    wait_for(target_is_up, SCRAPE_TIMEOUT, f"No healthy Prometheus target for {INSTANCE}{METRICS_PATH}")
    wait_for(lambda: query_counter() is not None, SCRAPE_TIMEOUT, f"{COUNTER} not scraped for {INSTANCE}")


def test_flask_background_counter_is_scraped() -> None:
    """ Background application activity changes the exported and scraped counter. """
    baseline = read_metrics(METRICS_URLS[0])[COUNTER]
    wait_for(lambda: read_metrics(METRICS_URLS[0])[COUNTER] > baseline, TIMEOUT, "Flask counter did not increase")

    def counter_was_scraped() -> bool:
        value = query_counter()
        return value is not None and value > baseline

    wait_for(counter_was_scraped, SCRAPE_TIMEOUT, "Prometheus did not scrape the increased Flask counter")
