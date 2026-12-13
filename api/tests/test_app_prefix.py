"""The /api/v1 prefix: /health and the docs are served under it, like the resource routes."""

from fastapi.testclient import TestClient


def test_health_is_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_schema_is_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/api/v1/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/programs" in response.json()["paths"]


def test_every_openapi_path_is_under_the_prefix(client: TestClient) -> None:
    response = client.get("/api/v1/openapi.json")

    paths = response.json()["paths"]
    assert [path for path in paths if not path.startswith("/api/v1/")] == []


def test_docs_are_not_served_at_the_root(client: TestClient) -> None:
    response = client.get("/docs")

    assert response.status_code == 404


def test_docs_are_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/api/v1/docs")

    assert response.status_code == 200
    # The docs page loads the schema from this URL, so it must point under the prefix too.
    assert "/api/v1/openapi.json" in response.text


def test_docs_page_points_its_oauth2_redirect_under_the_prefix(client: TestClient) -> None:
    response = client.get("/api/v1/docs")

    assert "/api/v1/docs/oauth2-redirect" in response.text


def test_docs_oauth2_redirect_is_served_under_the_prefix(client: TestClient) -> None:
    response = client.get("/api/v1/docs/oauth2-redirect")

    assert response.status_code == 200
