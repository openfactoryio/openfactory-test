""" Deployment regression tests for FastAPI request-specific path prefixes. """

from urllib.parse import urlsplit

import pytest
import requests


TIMEOUT = 10
ROUTES = (
    pytest.param("http://localhost/demo-fastapi-app", id="path-based"),
    pytest.param("http://demo-fastapi-app.openfactory.local", id="hostname-based"),
)
MOVE_PARAMS = {"x": 1.5, "y": 2.5}


@pytest.mark.parametrize("base_url", ROUTES)
class TestFastAPITrailingSlash:
    """ Verify FastAPI redirects and API documentation through both routes. """

    def test_move_without_trailing_slash(self, base_url: str) -> None:
        """ The canonical nested endpoint works without a redirect. """
        response = requests.post(
            f"{base_url}/move", params=MOVE_PARAMS, timeout=TIMEOUT,
            allow_redirects=False,
        )
        assert response.status_code == 200
        assert response.json() == {"message": "moving"}

    def test_move_trailing_slash_redirect(self, base_url: str) -> None:
        """ FastAPI preserves the external URL and query in its 307 redirect. """
        response = requests.post(
            f"{base_url}/move/", params=MOVE_PARAMS, timeout=TIMEOUT,
            allow_redirects=False,
        )
        assert response.status_code == 307
        assert response.headers.get("Location") == f"{base_url}/move?x=1.5&y=2.5"

    def test_follow_move_redirect(self, base_url: str) -> None:
        """ Following the redirect preserves the POST method and arguments. """
        response = requests.post(
            f"{base_url}/move/", params=MOVE_PARAMS, timeout=TIMEOUT,
            allow_redirects=True,
        )
        assert [item.status_code for item in response.history] == [307]
        assert response.url == f"{base_url}/move?x=1.5&y=2.5"
        assert response.request.method == "POST"
        assert response.status_code == 200
        assert response.json() == {"message": "moving"}

    def test_swagger_ui(self, base_url: str) -> None:
        """ Swagger UI references the schema under the effective routing prefix. """
        response = requests.get(
            f"{base_url}/docs", timeout=TIMEOUT, allow_redirects=False,
        )
        assert response.status_code == 200
        assert "text/html" in response.headers.get("Content-Type", "")
        assert "SwaggerUIBundle" in response.text
        schema_path = f"{urlsplit(base_url).path}/openapi.json"
        assert f"url: '{schema_path}'" in response.text

    def test_openapi_schema(self, base_url: str) -> None:
        """ The schema is accessible and describes the actual API operation. """
        response = requests.get(
            f"{base_url}/openapi.json", timeout=TIMEOUT, allow_redirects=False,
        )
        assert response.status_code == 200
        schema = response.json()
        assert "openapi" in schema
        operation = schema["paths"]["/move"]["post"]
        assert {"x", "y"}.issubset(
            parameter["name"] for parameter in operation["parameters"]
            if parameter["in"] == "query"
        )
