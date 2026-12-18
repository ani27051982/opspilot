# Author: Animesh Kumar Dubey
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_analysis_requires_approval():
    response = client.post("/v1/analyze", json={"incident_id": "INC-1", "logs": ["timeout from checkout"]})
    assert response.status_code == 200
    assert response.json()["approval_required"] is True


def test_analysis_summarizes_all_evidence_and_keeps_actions_empty():
    response = client.post(
        "/v1/analyze",
        json={"incident_id": "INC-2", "logs": ["timeout", "retry exhausted"]},
    )
    assert response.status_code == 200
    assert response.json() == {
        "incident_id": "INC-2",
        "summary": "Received 2 log entries for analysis.",
        "evidence": [],
        "proposed_actions": [],
        "approval_required": True,
    }


def test_analysis_rejects_empty_logs():
    response = client.post("/v1/analyze", json={"incident_id": "INC-3", "logs": []})
    assert response.status_code == 422
