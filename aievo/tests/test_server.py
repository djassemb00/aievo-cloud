"""Tests for the FastAPI server layer."""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(isolated_base, monkeypatch):
    """A TestClient wired to a fresh core in an isolated base dir."""
    import cloud_server

    # Re-create the core against the isolated base before building the client.
    monkeypatch.setattr(
        cloud_server, "core",
        __import__("singularity_core", fromlist=["create_core"]).create_core(isolated_base),
    )
    return TestClient(cloud_server.app)


def test_root_and_health(client):
    assert client.get("/").json()["status"] == "online"
    assert client.get("/health").json()["status"] == "ok"


def test_status_and_brain(client):
    status = client.get("/status").json()
    assert status["brain_provider"] == "simulation"
    brain = client.get("/brain").json()
    assert brain["provider"] in {"simulation", "ollama", "openai", "gemini"}


def test_think_endpoint_is_grounded(client):
    client.post("/import", json={"payload": {"memory": [], "corrections": [], "skills": []}})
    client.post("/correct", json={"original": "x", "corrected": "y", "reason": "test"})
    response = client.post("/think", json={"prompt": "ما هي حالة النظام؟", "use_memory": True})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "simulation"
    assert "grounded" in data


def test_memory_endpoints(client):
    assert client.get("/memory").json()["stats"]["backend"] == "sqlite-fts5"
    assert client.get("/skills").json()["count"] == 0


def test_export_endpoint(client):
    data = client.get("/export").json()
    assert "version" in data
    assert "memory" in data
    assert "skills" in data


def test_api_token_guard(isolated_base, monkeypatch):
    import cloud_server
    from singularity_core import create_core

    monkeypatch.setattr(cloud_server, "core", create_core(isolated_base))
    monkeypatch.setenv("AIEVO_API_TOKEN", "secret")
    client = TestClient(cloud_server.app)

    assert client.post("/think", json={"prompt": "x"}).status_code == 401
    ok = client.post("/think", json={"prompt": "x"}, headers={"X-AIEVO-Token": "secret"})
    assert ok.status_code == 200
