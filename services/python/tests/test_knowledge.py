# Author: Animesh Kumar Dubey
import json

import httpx
import pytest

from app.config import Settings
from app.knowledge import (
    SHARED,
    Document,
    PgKnowledge,
    PineconeKnowledge,
    closed_incident,
    embed,
    open_store,
    runbook,
    save_runbook,
    seeds,
)

# How people describe trouble, and the runbook that covers it.
DESCRIPTIONS = {
    "A deployment made it worse. errors began right after the new version was deployed": "RB-01",
    "All database connections are in use and requests time out waiting for a connection": "RB-02",
    "Memory fills up and the pods restart again and again": "RB-03",
    "Far more traffic than usual, processors are full and the queue of requests grows": "RB-04",
    "The consumers fall behind and the number of waiting messages grows": "RB-05",
    "Calls to one database fail, every caller of it has the same trouble": "RB-06",
}


@pytest.fixture
def known(pool):
    store = PgKnowledge(pool)
    store.add(seeds())
    return store


@pytest.mark.parametrize("text, book", DESCRIPTIONS.items())
def test_a_description_finds_its_runbook(known, text, book):
    found = known.search("northwind", text, ["runbook"], 4)
    assert found[0].document.id.startswith(book)
    assert found[0].similarity >= found[1].similarity


def test_a_company_sees_its_own_and_the_shared_ones(known):
    book = {"id": "RB-90", "title": "Purple alarm", "sections": [{"title": "Bell", "text": "Ring the purple bell."}]}
    known.add(runbook("northwind", book))
    ids = [f.document.id for f in known.search("northwind", "purple bell alarm", ["runbook"], 1)]
    assert ids == ["northwind/RB-90#1"]
    assert known.search("contoso", "purple bell alarm", ["runbook"], 1)[0].document.tenant == SHARED


def test_closed_incidents_are_remembered_and_saved_once(known):
    incident = {"number": "INC-7", "service": "shop", "title": "HighErrorRate", "outcome": "FIXED",
                "rootCause": "BAD_DEPLOY", "fix": "Roll back shop", "note": "The price code was wrong."}  # fmt: skip
    known.add([closed_incident("northwind", incident)])
    known.add([closed_incident("northwind", incident)])
    found = known.search("northwind", "shop deploy price", ["incident"], 5)
    assert [(f.document.id, f.document.outcome) for f in found] == [("northwind/INC-7", "FIXED")]
    assert found[0].document.body == "BAD_DEPLOY Fixed by: Roll back shop. The price code was wrong."
    bare = closed_incident("n", {"number": "INC-8", "service": "shop", "title": "x", "outcome": "WENT_AWAY"})
    assert bare.body == "The cause was not found."


def test_an_empty_text_has_a_vector_too():
    assert embed("") == [0.0] * 384


def test_pinecone_gets_the_same_questions():
    asked = []

    def answer(request):
        asked.append((request.url.path, json.loads(request.content), request.headers["Api-Key"]))
        about = {"tenant": SHARED, "kind": "runbook", "title": "t", "body": "b"}
        return httpx.Response(200, json={"matches": [{"id": "RB-01#1", "score": 0.91234, "metadata": about}]})

    store = PineconeKnowledge("https://index/", "key", httpx.Client(transport=httpx.MockTransport(answer)))
    store.add([Document("a", "n", "runbook", "t", "b")])
    found = store.search("n", "text", ["runbook"], 3)
    assert (found[0].document.id, found[0].similarity) == ("RB-01#1", 0.912)
    (path, body, key), (question, search, _) = asked
    assert (path, key, body["vectors"][0]["metadata"]) == (
        "/vectors/upsert", "key", {"tenant": "n", "kind": "runbook", "title": "t", "body": "b"})  # fmt: skip
    assert question == "/query"
    assert search["filter"] == {"tenant": {"$in": ["n", SHARED]}, "kind": {"$in": ["runbook"]}}


def test_pinecone_forgets_the_sections_that_a_new_version_does_not_have():
    asked = []

    def answer(request):
        asked.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    store = PineconeKnowledge("https://index", "key", httpx.Client(transport=httpx.MockTransport(answer)))
    book = {"id": "RB-90", "title": "Purple", "sections": [{"title": "Bell", "text": "Ring it."}]}
    assert [d.id for d in save_runbook(store, "n", book)] == ["n/RB-90#1"]
    assert [path for path, _ in asked] == ["/vectors/upsert", "/vectors/delete"]
    assert asked[1][1] == {"ids": [f"n/RB-90#{number}" for number in range(2, 21)]}


def test_the_setting_chooses_the_store(pool):
    assert isinstance(open_store(Settings.read({}), pool), PgKnowledge)
    chosen = Settings.read({"VECTOR_STORE": "pinecone", "PINECONE_INDEX": "https://i", "PINECONE_API_KEY": "k"})
    assert isinstance(open_store(chosen, pool), PineconeKnowledge)
