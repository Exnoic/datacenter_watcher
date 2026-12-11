"""Request bodies are strictly typed: no coercion between JSON types, no unknown fields."""

import pytest

from tests.test_api_routes import client  # noqa: F401  (fixture)

SETTINGS = {
    "default_temp_threshold": 30.0, "temperature_enabled": True, "airflow_enabled": True,
    "airflow_rise_delta": 5.0, "temp_clear_margin": 1.0,
}


@pytest.mark.parametrize(("method", "url", "body"), [
    ("patch", "/api/servers/S1", {"rack": "2"}),             # string for an int
    ("patch", "/api/servers/S1", {"rack": 2.0}),             # float for an int
    ("patch", "/api/servers/S1", {"rack": True}),            # bool for an int
    ("patch", "/api/servers/S1", {"name": 5}),               # int for a string
    ("patch", "/api/servers/S1", {"colour": "red"}),         # unknown field
    ("patch", "/api/sensors/T1", {"position": "1"}),
    ("put", "/api/servers/temp-threshold", {"ids": ["S1"], "threshold": "30"}),
    ("put", "/api/sensors/temp-threshold", {"ids": ["T1"], "threshold": True}),
    ("put", "/api/settings", {**SETTINGS, "temperature_enabled": "true"}),
    ("put", "/api/settings", {**SETTINGS, "default_temp_threshold": "30"}),
    ("put", "/api/settings", {**SETTINGS, "extra": 1}),
])
def test_wrong_types_and_unknown_fields_are_rejected(client, method, url, body):  # noqa: F811
    assert getattr(client, method)(url, json=body).status_code == 422


def test_real_json_types_are_still_accepted(client):  # noqa: F811
    moved = {"name": "renamed", "rack": 2, "position": 1, "zone": 0}
    assert client.patch("/api/servers/S1", json=moved).status_code == 200
    assert client.patch("/api/sensors/T1", json={"location": "bottom", "zone": 1}).status_code == 200
    # a JSON integer is a valid float
    assert client.put("/api/settings", json={**SETTINGS, "default_temp_threshold": 30}).status_code == 200
    assert client.put("/api/servers/temp-threshold", json={"ids": ["S1"], "threshold": 31}).status_code == 200
    assert client.put("/api/servers/temp-threshold", json={"ids": ["S1"], "threshold": None}).status_code == 200


def test_config_bodies_are_strict(client):  # noqa: F811
    assert client.post("/api/credentials/generate-password", json={"length": "20"}).status_code == 422
    assert client.post("/api/credentials/generate-password", json={"symbols": "yes"}).status_code == 422
    assert client.post("/api/credentials/generate-password", json={"length": 20, "symbols": False}).status_code == 200
    bad_job = {"server_serials": ["S1"], "credential": {"credential_id": "1"}, "ad_template_id": 1}
    assert client.post("/api/config-jobs", json=bad_job).status_code == 422
    bad_role = {"name": "t", "groups": [{"name": "g", "role": "Root"}]}
    assert client.post("/api/ad-templates", json=bad_role).status_code == 422
