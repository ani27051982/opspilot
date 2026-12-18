# Author: Animesh Kumar Dubey
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_health():
    assert client.get("/health").json()["status"] == "ok"

def test_analysis_requires_approval():
    response = client.post("/v1/analyze", json={"incident_id":"INC-1", "logs":["timeout from checkout"]})
    assert response.status_code == 200
    assert response.json()["approval_required"] is True
