"""The /pointpilot prefix: /health and the docs are served under it, like the resource routes."""

from fastapi.testclient import TestClient


def test_health_is_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/pointpilot/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_schema_is_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/pointpilot/openapi.json")

    assert response.status_code == 200
    assert "/pointpilot/programs" in response.json()["paths"]


def test_docs_are_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/pointpilot/docs")

    assert response.status_code == 200
    # The docs page loads the schema from this URL, so it must point under the prefix too.
    assert "/pointpilot/openapi.json" in response.text


def test_docs_oauth2_redirect_is_served_under_the_prefix(client: TestClient) -> None:
    docs = client.get("/pointpilot/docs")

    redirect = client.get("/pointpilot/docs/oauth2-redirect")

    assert "/pointpilot/docs/oauth2-redirect" in docs.text
    assert redirect.status_code == 200

