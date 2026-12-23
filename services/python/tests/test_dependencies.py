# Author: Animesh Kumar Dubey
def service(name, *calls, revision=1, tier=2):
    return {"name": name, "team": "t", "tier": tier, "language": "Go", "dependsOn": list(calls), "revision": revision}


def test_the_map_knows_who_notices(graph, tenant):
    for one in (service("edge", "shop", "users", tier=1), service("shop", "stock", "db"), service("stock", "db"),
                service("users"), service("db", tier=1)):  # fmt: skip
        graph.put(tenant, one)
    about = graph.about(tenant, "shop")
    assert (sorted(about["calls"]), about["calledBy"], about["tier"]) == (["db", "stock"], ["edge"], 2)
    impact = graph.impact(tenant, "db")
    assert [(line["service"], line["distance"]) for line in impact] == [("shop", 1), ("stock", 1), ("edge", 2)]
    assert impact[2]["path"] == ["edge", "shop", "db"]
    drawn = graph.map(tenant)
    assert len(drawn["services"]) == 5 and {"from": "stock", "to": "db"} in drawn["calls"]


def test_another_company_has_its_own_map(graph, tenant):
    graph.put(tenant, service("edge", "shop"))
    assert graph.about("somebody-else", "edge") is None
    assert graph.impact("somebody-else", "shop") == []


def test_an_older_message_changes_nothing(graph, tenant):
    graph.put(tenant, service("edge", "shop", "users", revision=1))
    graph.put(tenant, service("edge", "shop", revision=3))
    graph.put(tenant, service("edge", "users", revision=2))
    assert graph.about(tenant, "edge")["calls"] == ["shop"]
    graph.put(tenant, service("edge", revision=4))
    assert graph.about(tenant, "edge")["calls"] == []
    assert graph.about(tenant, "shop")["team"] is None, "named by a caller, and not described yet"
