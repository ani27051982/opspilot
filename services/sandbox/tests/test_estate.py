# Author: Animesh Kumar Dubey
import pytest

from app.actions import Action, EstateTarget, RefusedError
from app.estate import POOL, RETRIES, Estate
from app.faults import FAULTS, start

RIGHT = {
    "BAD_DEPLOY": Action("ROLLBACK", "checkout-api", {}),
    "POOL_EXHAUSTED": Action("SET_CONFIG", "inventory-api", {"name": POOL, "value": 40}),
    "MEMORY_LEAK": Action("ROLLBACK", "identity-edge", {}),
    "TRAFFIC_SPIKE": Action("SCALE", "catalog-api", {"replicas": 12}),
    "CONSUMER_LAG": Action("SCALE", "ledger-stream", {"replicas": 12}),
}


def broken(kind):
    estate = Estate()
    start(estate, kind)
    estate.advance(170)
    return estate


def test_everything_is_well_on_an_ordinary_day():
    estate = Estate()
    estate.advance(3600)
    assert all(map(estate.healthy, estate.services))


@pytest.mark.parametrize("kind", RIGHT)
def test_only_the_fix_that_fits_helps_and_the_twin_foretells_it(kind):
    right = RIGHT[kind]
    for other in {action.kind: action for action in RIGHT.values()}.values():
        estate = broken(kind)
        assert not estate.healthy(right.service)
        target = EstateTarget(estate)
        action = right if other.kind == right.kind else Action(other.kind, right.service, other.parameters)
        foretold = target.simulate(action)
        assert not estate.healthy(right.service), "a simulation changes nothing"
        assert foretold["helps"] == (action is right), action
        target.apply(action)
        estate.advance(90)
        seen = []
        for _ in range(18):  # long enough for a leak to come back
            estate.advance(15)
            seen.append(target.health(right.service)["healthy"])
        assert all(seen) == (action is right)


def test_a_fault_reaches_the_callers():
    estate = broken("DEPENDENCY_DOWN")
    assert [name for name in estate.services if not estate.healthy(name)] == ["web-edge", "identity-edge", "users-db"]
    assert estate.callers("orders-db")[:3] == ["checkout-api", "inventory-api", "ledger-stream"]


def test_a_leak_ends_in_a_restart_and_a_restart_only_buys_time():
    estate = broken("MEMORY_LEAK")
    estate.advance(60)
    assert estate.signals("identity-edge").restarts == 1
    estate.advance(170)
    foretold = EstateTarget(estate).simulate(Action("RESTART", "identity-edge", {}))
    assert not foretold["helps"]
    assert foretold["warnings"] == ["The memory would fill up again, so this only buys time"]


def test_the_twin_warns():
    estate = Estate()
    target = EstateTarget(estate)
    assert target.simulate(Action("SCALE", "web-edge", {"replicas": 9}))["warnings"] == [
        "The service is well without it"
    ]
    estate.services["orders-db"].replicas = 1
    harmful = target.simulate(Action("SCALE", "inventory-api", {"replicas": 1}))
    assert not harmful["helps"]
    assert "inventory-api would get worse" in harmful["warnings"]
    alone = target.simulate(Action("RESTART", "orders-db", {}))
    assert "There is one replica, so the service would be away for a moment" in alone["warnings"]
    target.apply(Action("RESTART", "orders-db", {}))
    assert estate.signals("orders-db").error_rate > 0.4


@pytest.mark.parametrize("action, why", [
    (Action("DELETE", "web-edge", {}), "DELETE is not an allowed action"),
    (Action("RESTART", "billing", {}), "billing is not a service"),
    (Action("RESTART", "web-edge", {"force": True}), "RESTART takes no parameters"),
    (Action("SCALE", "web-edge", {}), "SCALE takes replicas"),
    (Action("SCALE", "web-edge", {"replicas": 0}), "between 1 and 20"),
    (Action("SCALE", "web-edge", {"replicas": True}), "between 1 and 20"),
    (Action("SET_CONFIG", "web-edge", {"name": "ADMIN", "value": 1}), "Only DB_POOL_SIZE and RETRY_LIMIT"),
    (Action("SET_CONFIG", "web-edge", {"name": RETRIES, "value": 99}), "between 0 and 5"),
])  # fmt: skip
def test_what_is_not_on_the_list_is_refused(action, why):
    with pytest.raises(RefusedError, match=why):
        EstateTarget(Estate()).simulate(action)


@pytest.mark.parametrize("kind", RIGHT)
def test_every_action_can_be_taken_back(kind):
    estate = broken(kind)
    target, action = EstateTarget(estate), RIGHT[kind]
    before, after = target.apply(action)
    assert before != after
    assert target.restore(action, before) == before


def test_a_leak_is_back_when_its_version_is_back():
    estate = broken("MEMORY_LEAK")
    target, action = EstateTarget(estate), RIGHT["MEMORY_LEAK"]
    before, _ = target.apply(action)
    target.restore(action, before)
    seen = []
    for _ in range(18):
        estate.advance(15)
        seen.append(estate.healthy("identity-edge"))
    assert not all(seen)


def test_a_restart_has_nothing_to_take_back():
    target = EstateTarget(Estate())
    before, _ = target.apply(Action("RESTART", "web-edge", {}))
    target.apply(Action("SCALE", "web-edge", {"replicas": 9}))
    assert target.restore(Action("RESTART", "web-edge", {}), before)["replicas"] == 9


def test_every_fault_has_a_place():
    assert set(FAULTS) == {*RIGHT, "DEPENDENCY_DOWN"}
