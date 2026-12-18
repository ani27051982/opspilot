# Author: Animesh Kumar Dubey
from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="Incident AI Service", version="0.1.0")

class Incident(BaseModel):
    incident_id: str = Field(min_length=1, max_length=100)
    logs: list[str] = Field(min_length=1, max_length=500)

@app.get("/health")
def health():
    return {"status": "ok", "service": "incident-ai"}

@app.post("/v1/analyze")
def analyze(incident: Incident):
    # Demo adapter: replace with anomaly detection + cited runbook retrieval.
    return {"incident_id": incident.incident_id, "summary": f"Received {len(incident.logs)} log entries for analysis.", "evidence": [], "proposed_actions": [], "approval_required": True}
