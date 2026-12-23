# Author: Animesh Kumar Dubey
"""A stand-in for a language model, so that everything runs without a key or an account.

It speaks the OpenAI protocol behind the AI gateway and answers the agents by fixed rules. It follows
the facts and understands nothing: use it to try the platform and to test it. ``POST /control/{model}``
makes one model fail, answer slowly or answer nonsense, which the failure tests use.

    python -m app.reference
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.evidence import SIGNS, Evidence

HURT = {"ERRORS_UP", "SLOWER"}


def _triage(q: dict[str, Any]) -> dict[str, Any]:
    service, codes = q["incident"]["service"], {fact["code"] for fact in q["facts"]}
    tier = (q["service"] or {}).get("tier") or 2
    severity = "SEV3" if not codes & (HURT | {"LAG_GROWING"}) else "SEV1" if tier == 1 else "SEV2"
    kinds = {"ERRORS_UP": "ERRORS", "SLOWER": "LATENCY", "LAG_GROWING": "BACKLOG", "CPU_HIGH": "SATURATION",
             "MEMORY_HIGH": "SATURATION", "POOL_FULL": "SATURATION"}  # fmt: skip
    kind = next((kinds[code] for code in kinds if code in codes), "UNCLEAR")
    first = next((f["text"] for f in q["facts"] if f["kind"] == "signal" and f["code"] != "REPLICAS"), None)
    summary = f"{first}." if first else f"Nothing unusual can be seen at {service} at this moment."
    return {"severity": severity, "kind": kind, "summary": summary, "evidence": [f["id"] for f in q["facts"]][:10]}


def _supervisor(q: dict[str, Any]) -> dict[str, Any]:
    best = q["hypotheses"][0]["confidence"]
    return {"next": q["allowed"][0], "why": f"The best explanation is only {best:.0%} sure, so look back further"}


def _correlation(q: dict[str, Any]) -> dict[str, Any]:
    places = {place["service"]: place for place in q["candidates"]}

    def has_unwell_callee(place: dict) -> bool:
        return any(places.get(called, {}).get("unwell") for called in place["calls"])

    unwell = [place for place in q["candidates"] if place["unwell"]]
    # Trouble travels upwards, so the root is an unwell service that calls nothing unwell.
    root = next((p["service"] for p in unwell if not has_unwell_callee(p)), q["incident"]["service"])
    own = [fact for fact in q["facts"] if fact["service"] == root and fact["code"] not in ("REPLICAS", "IMPACT")]
    own.sort(key=lambda fact: fact["at"] or "~")
    told = "; ".join(fact["text"].rstrip(".") for fact in own[:3]) or "no sign of trouble was found"
    story = f"It begins at {root}: {told}."[:600]
    return {"root_service": root, "story": story, "evidence": [f["id"] for f in own][:15] or [q["facts"][0]["id"]]}


def _hypothesis(q: dict[str, Any]) -> dict[str, Any]:
    facts, root = Evidence(q["facts"]), q["rootService"]
    ideas = []
    for cause in SIGNS:
        support, behind = facts.support(cause, root)
        if support:
            texts = [fact.text for fact in facts.facts if fact.id in behind[:2]]
            ideas.append({"cause": cause, "explanation": "; ".join(texts)[:500], "confidence": support,
                          "evidence": behind[:15]})  # fmt: skip
    ideas.sort(key=lambda idea: -idea["confidence"])
    nothing = {"cause": "UNKNOWN", "explanation": "The facts fit none of the known causes.", "confidence": 0.1,
               "evidence": []}  # fmt: skip
    return {"hypotheses": ideas[:3] or [nothing]}


BOOKS = {
    "BAD_DEPLOY": "RB-01", "BAD_CONFIG": "RB-02", "MEMORY_LEAK": "RB-03", "TRAFFIC_SPIKE": "RB-04",
    "CONSUMER_LAG": "RB-05", "DEPENDENCY_DOWN": "RB-06",
}  # fmt: skip


def _runbook(q: dict[str, Any]) -> dict[str, Any]:
    book = BOOKS.get(q["hypothesis"]["cause"], "none")
    fitting = [section for section in q["sections"] if section["id"].startswith(book)]
    first = max(fitting, key=lambda s: "Use " in s["text"], default=None)
    advice = first["text"].split(". ")[0] + "." if first else "No runbook covers this."
    return {"sections": [section["id"] for section in fitting], "advice": advice}


def _planner(q: dict[str, Any]) -> dict[str, Any]:
    root, cause, facts = q["rootService"], q["hypothesis"]["cause"], Evidence(q["facts"])
    own = {fact.code: fact for fact in facts.facts if fact.service == root}

    def number(code: str, pattern: str) -> int | None:
        found = re.search(pattern, own[code].text) if code in own else None
        return int(found.group(1)) if found else None

    replicas = number("REPLICAS", r"with (\d+) replicas") or 2
    before = number("CONFIG_CHANGED", r"DB_POOL_SIZE changed from (\d+)")
    action, parameters = "NONE", {}
    if cause == "BAD_DEPLOY" or cause == "MEMORY_LEAK" and "DEPLOYED" in own:
        action = "ROLLBACK"
    elif cause == "MEMORY_LEAK":
        action = "RESTART"
    elif cause == "BAD_CONFIG" and before:
        action, parameters = "SET_CONFIG", {"name": "DB_POOL_SIZE", "value": before}
    elif cause == "TRAFFIC_SPIKE":
        busy = number("CPU_HIGH", r"(\d+)% busy") or 90
        # The processors cannot be busier than 100%, so the traffic says how much is really missing.
        more = re.search(r"([\d.]+) times", own["TRAFFIC_UP"].text) if "TRAFFIC_UP" in own else None
        times = max(busy / 50, float(more.group(1)) if more else 1.0)
        action, parameters = "SCALE", {"replicas": min(max(round(replicas * times), replicas + 1), 20)}
    elif cause == "CONSUMER_LAG":
        action, parameters = "SCALE", {"replicas": min(replicas * 2, 20)}
    sections = [section["id"] for section in q["runbooks"]]
    expected = (
        "Nothing changes by itself" if action == "NONE" else f"The signals of {root} return to their usual values"
    )
    return {
        "action": action, "parameters": parameters, "risk": "MEDIUM" if action == "RESTART" else "LOW",
        "reason": f"{q['hypothesis']['title']}: {q['advice']}"[:500], "expected": expected,
        "evidence": q["hypothesis"]["evidence"][:15], "runbook": sections[0] if sections else None,
    }  # fmt: skip


RULES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "Triage": _triage, "NextStep": _supervisor, "Correlation": _correlation, "Hypotheses": _hypothesis,
    "RunbookChoice": _runbook, "Plan": _planner,
}  # fmt: skip


def answer(system: str, question: str) -> str:
    # The instructions end with the JSON schema of the wanted answer, which carries its name.
    kind = re.findall(r'"title": "(\w+)", "type": "object"}$', system)
    if not kind or kind[0] not in RULES:
        raise KeyError("This stand-in only knows the questions of the agents")
    return json.dumps(RULES[kind[0]](json.loads(question)))


class Behaviour(BaseModel):
    status: int = Field(default=200, ge=200, le=599)
    delay_seconds: float = Field(default=0.0, ge=0, le=120)
    nonsense: bool = False


class ChatRequest(BaseModel):
    model: str
    messages: list[dict[str, Any]] = Field(min_length=2)


def create_app(delay_seconds: float = 0.0) -> FastAPI:
    app = FastAPI(title="Stand-in for a language model")
    told: dict[str, Behaviour] = {}
    calls: Counter[str] = Counter()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/calls")
    def count() -> dict[str, int]:
        return dict(calls)

    @app.post("/control/{model}")
    def control(model: str, body: Behaviour) -> Behaviour:
        told[model] = body
        return body

    @app.post("/v1/chat/completions")
    async def chat(body: ChatRequest) -> dict[str, Any]:
        calls[body.model] += 1
        behaviour = told.get(body.model, Behaviour(delay_seconds=delay_seconds))
        await asyncio.sleep(behaviour.delay_seconds)
        if behaviour.status != 200:
            raise HTTPException(behaviour.status, "told to fail")
        system, question = (str(message["content"]) for message in body.messages[:2])
        try:
            text = "I would rather talk about the weather." if behaviour.nonsense else answer(system, question)
        except KeyError as error:
            raise HTTPException(400, str(error)) from error
        used = {"prompt_tokens": len(system + question) // 4, "completion_tokens": len(text) // 4}
        return {
            "id": f"reference-{calls.total()}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.model,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
            "usage": used | {"total_tokens": sum(used.values())},
        }

    return app


def main() -> None:
    app = create_app(float(os.getenv("REFERENCE_DELAY_SECONDS", "0")))
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
