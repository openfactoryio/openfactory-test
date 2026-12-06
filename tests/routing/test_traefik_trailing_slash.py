""" Deployment regression tests for OpenFactory's Traefik root redirects. """

import pytest
import requests


BASE_URL = "http://localhost"
BASE_DOMAIN = "openfactory.local"
TIMEOUT = 10
APPS = ("demo-streamlit-app", "demo-flask-app", "demo-fastapi-app")
QUERY = "?x=1&y=2"


def assert_application_response(response: requests.Response, app: str) -> None:
    """ Verify that the expected application, not merely an HTTP server, responded. """
    assert response.status_code == 200, f"{response.url}: {response.status_code}"
    if app == "demo-fastapi-app":
        assert "status" in response.json()
    elif app == "demo-flask-app":
        assert "<title>OpenFactory Flask App</title>" in response.text
    else:
        assert "text/html" in response.headers.get("Content-Type", "")


@pytest.mark.parametrize("app", APPS)
class TestApplicationRootRouting:
    """ Verify identical root-routing behaviour for all application frameworks. """

    def test_root_redirect(self, app: str) -> None:
        """ An application root without a slash redirects to its slash URL. """
        url = f"{BASE_URL}/{app}"
        response = requests.get(url, timeout=TIMEOUT, allow_redirects=False)
        assert response.status_code == 302
        assert response.headers.get("Location") == f"{url}/"

    def test_root_redirect_preserves_query(self, app: str) -> None:
        """ Redirecting the application root preserves its query string. """
        url = f"{BASE_URL}/{app}"
        response = requests.get(f"{url}{QUERY}", timeout=TIMEOUT, allow_redirects=False)
        assert response.status_code == 302
        assert response.headers.get("Location") == f"{url}/{QUERY}"

    def test_root_with_slash(self, app: str) -> None:
        """ An application root with a slash is served without redirection. """
        response = requests.get(f"{BASE_URL}/{app}/", timeout=TIMEOUT, allow_redirects=False)
        assert_application_response(response, app)

    def test_root_with_slash_and_query(self, app: str) -> None:
        """ The middleware leaves already-correct root URLs with queries unchanged. """
        response = requests.get(f"{BASE_URL}/{app}/{QUERY}", timeout=TIMEOUT, allow_redirects=False)
        assert_application_response(response, app)

    def test_follow_root_redirect(self, app: str) -> None:
        """ Following the redirect reaches the working application in one hop. """
        url = f"{BASE_URL}/{app}"
        response = requests.get(url, timeout=TIMEOUT, allow_redirects=True)
        assert [item.status_code for item in response.history] == [302]
        assert response.url == f"{url}/"
        assert_application_response(response, app)

    def test_hostname_routing(self, app: str) -> None:
        """ Hostname-based routing remains unaffected by the path redirect. """
        response = requests.get(f"http://{app}.{BASE_DOMAIN}/", timeout=TIMEOUT, allow_redirects=False)
        assert_application_response(response, app)


class TestNestedEndpointRouting:
    """ Verify that nested endpoints remain accessible without redirection. """

    def test_streamlit_health(self) -> None:
        """ The native Streamlit health endpoint is not redirected. """
        response = requests.get(
            f"{BASE_URL}/demo-streamlit-app/_stcore/health", timeout=TIMEOUT, allow_redirects=False,
        )
        assert response.status_code == 200
        assert response.text.strip() == "ok"

    def test_flask_about(self) -> None:
        """ The Flask about endpoint is not redirected. """
        response = requests.get(
            f"{BASE_URL}/demo-flask-app/about", timeout=TIMEOUT, allow_redirects=False,
        )
        assert response.status_code == 200
        assert "About OpenFactory Flask App" in response.text

    def test_fastapi_openapi(self) -> None:
        """ The FastAPI OpenAPI endpoint is not redirected. """
        response = requests.get(
            f"{BASE_URL}/demo-fastapi-app/openapi.json", timeout=TIMEOUT, allow_redirects=False,
        )
        assert response.status_code == 200
        assert "openapi" in response.json()
        assert "/move" in response.json()["paths"]
