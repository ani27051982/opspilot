# Author: Animesh Kumar Dubey
"""The Pinecone store against Pinecone's own local server. Runs where PINECONE_LOCAL_URL names one, as in
CI: docker run -p 5081:5081 -e PORT=5081 -e INDEX_TYPE=serverless -e VECTOR_TYPE=dense -e DIMENSION=384
-e METRIC=cosine ghcr.io/pinecone-io/pinecone-index"""

from __future__ import annotations

import os

import pytest

from app.knowledge import SHARED, Document, PineconeKnowledge, seeds
from tests.conftest import reachable

URL = os.getenv("PINECONE_LOCAL_URL", "")


@pytest.mark.skipif(not URL, reason="PINECONE_LOCAL_URL is not set")
def test_pinecone_answers_like_the_database_does():
    store = PineconeKnowledge(URL, "local")
    own = Document(
        id="c-1",
        tenant="northwind",
        kind="incident",
        title="Checkout is slow after a deployment",
        body="It was right.",
        outcome="RELEASED",
    )
    other = Document(
        id="c-2",
        tenant="contoso",
        kind="incident",
        title="Checkout is slow after a deployment",
        body="Not yours.",
        outcome="REJECTED",
    )
    reachable(lambda: store.add([*seeds(), own, other]))
    # The local server shows new vectors after a moment.
    reachable(lambda: found_one(store, own))
    found = store.search("northwind", "checkout slow deployment", ["incident"], 5)
    assert [f.document for f in found] == [own]
    assert 0 < found[0].similarity <= 1.001
    shared = store.search("northwind", "more traffic than the service can take", ["runbook"], 3)
    assert shared and all(f.document.tenant == SHARED for f in shared)


def found_one(store: PineconeKnowledge, document: Document) -> None:
    assert document in [f.document for f in store.search(document.tenant, document.title, ["incident"], 5)]
