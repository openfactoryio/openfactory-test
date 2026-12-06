""" Deployment tests for OpenFactoryStreamlitApp. """

import os
import unittest
from operator import gt

import requests
from websocket import create_connection
from openfactory.assets import Asset
from openfactory.kafka import KSQLDBClient


BASE_URL = "http://demo-streamlit-app.openfactory.local"
WS_URL = BASE_URL.replace("http://", "ws://", 1)
ASSET_UUID = "DEMO-STREAMLIT-APP"
SENDER_UUID = "test-uuid"
TIMEOUT = 10


class TestStreamlitEndpoints(unittest.TestCase):
    """ Test HTTP access to the deployed Streamlit application. """

    def test_root_endpoint(self) -> None:
        """ The Streamlit frontend is served through OpenFactory routing. """
        response = requests.get(f"{BASE_URL}/", timeout=TIMEOUT, allow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers.get("Content-Type", ""))

    def test_health_endpoint(self) -> None:
        """ The embedded Streamlit runtime reports that it is healthy. """
        response = requests.get(f"{BASE_URL}/_stcore/health", timeout=TIMEOUT, allow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text.strip(), "ok")

    def test_websocket_connection(self) -> None:
        """ Traefik forwards Streamlit WebSockets and disconnects do not stop the app. """
        connection = create_connection(
            f"{WS_URL}/_stcore/stream",
            subprotocols=["streamlit"],
            timeout=TIMEOUT,
        )
        try:
            self.assertEqual(connection.getsubprotocol(), "streamlit")
        finally:
            connection.close()

        response = requests.get(f"{BASE_URL}/_stcore/health", timeout=TIMEOUT, allow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text.strip(), "ok")


class TestOpenFactoryStreamlitApp(unittest.TestCase):
    """ Test OpenFactory integration with a deployed Streamlit application. """

    @classmethod
    def setUpClass(cls) -> None:
        """ Connect to the deployed asset using the OpenFactory client. """
        cls.ksql = KSQLDBClient(os.getenv("KSQLDB_URL"))
        cls.addClassCleanup(cls.ksql.close)
        cls.app = Asset(
            ASSET_UUID,
            ksqlClient=cls.ksql,
            bootstrap_servers=os.getenv("KAFKA_BROKER"),
        )
        cls.addClassCleanup(cls.app.close)

    def test_availability_and_attributes(self) -> None:
        """ The Streamlit app registers and publishes its declarative attributes. """
        self.assertTrue(self.app.wait_until("avail", "AVAILABLE", timeout=TIMEOUT))
        expected = {
            "status", "temperature", "counter", "operating_temperature",
            "heating_rate", "cooling_rate",
        }
        self.assertTrue(expected.issubset(self.app.attributes()))

    def test_method_registration(self) -> None:
        """ OpenFactory discovers the exposed methods and their arguments. """
        methods = self.app.methods()
        expected = {
            "start_machine": [],
            "stop_machine": [],
            "reset_counter": [],
            "set_operating_temperature": ["temperature"],
            "set_heating_rate": ["rate"],
            "set_cooling_rate": ["rate"],
        }
        for name, arguments in expected.items():
            self.assertIn(name, methods)
            self.assertEqual(
                [argument["name"] for argument in methods[name]["arguments"]],
                arguments,
                msg=f"Unexpected method arguments for {name}",
            )

    def _stop_and_reset(self) -> None:
        """ Leave the dedicated test machine stopped with a reset counter. """
        self.app.stop_machine(sender_uuid=SENDER_UUID)
        self.assertTrue(
            self.app.wait_until("status", "STOPPED", timeout=TIMEOUT),
            "Machine did not stop",
        )
        self.app.reset_counter(sender_uuid=SENDER_UUID)
        self.assertTrue(
            self.app.wait_until("counter", 0, timeout=TIMEOUT),
            "Machine counter did not reset",
        )

    def test_remote_machine_control(self) -> None:
        """ Remote commands and background simulation work without a browser. """
        self.addCleanup(self._stop_and_reset)
        self._stop_and_reset()

        self.app.start_machine(sender_uuid=SENDER_UUID)
        self.assertTrue(
            self.app.wait_until("status", "RUNNING", timeout=TIMEOUT),
            "Machine did not start",
        )
        self.assertTrue(
            self.app.wait_until("counter", 0, gt, timeout=TIMEOUT),
            "Background simulation did not produce parts",
        )

        self.app.stop_machine(sender_uuid=SENDER_UUID)
        self.assertTrue(
            self.app.wait_until("status", "STOPPED", timeout=TIMEOUT),
            "Machine did not stop",
        )
        self.assertGreater(self.app.counter.value, 0)

        self.app.reset_counter(sender_uuid=SENDER_UUID)
        self.assertTrue(
            self.app.wait_until("counter", 0, timeout=TIMEOUT),
            "Remote reset did not reset the counter",
        )

    def _set_operating_temperature(self, temperature: float) -> None:
        """ Send a parameterized command and wait for its published result. """
        self.app.set_operating_temperature(
            sender_uuid=SENDER_UUID, temperature=str(temperature),
        )
        self.assertTrue(
            self.app.wait_until("operating_temperature", temperature, timeout=TIMEOUT),
            f"Operating temperature did not change to {temperature}",
        )

    def test_parameterized_command(self) -> None:
        """ A remote method accepts a floating-point argument and publishes it. """
        original = float(self.app.operating_temperature.value)
        target = 80.5 if original != 80.5 else 60.5
        self.addCleanup(self._set_operating_temperature, original)
        self._set_operating_temperature(target)
