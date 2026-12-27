# Author: Animesh Kumar Dubey
from datetime import UTC, datetime, timedelta

import pytest

from app.anomaly import FEATURES, AnomalyModel, Watch
from app.ingest import Ingest, change_row
from app.observations import without_secrets
from tests.conftest import event, observe

NOW = datetime.now(UTC).replace(microsecond=0)
HOUR_AGO = NOW - timedelta(hours=1)


def nanos(at):
    return str(int(at.timestamp() * 1e9))


def resource(tenant, service, version="v1"):
    about = {"service.name": service, "service.version": version, "opspilot.tenant": tenant}
    return {"attributes": [{"key": key, "value": {"stringValue": value}} for key, value in about.items()]}


def log_message(tenant, service, *lines):
    records = [
        {"timeUnixNano": nanos(NOW), "severityText": level, "body": {"stringValue": body}} for level, body in lines
    ]
    return {"resourceLogs": [{"resource": resource(tenant, service), "scopeLogs": [{"logRecords": records}]}]}


def span(tenant, service, span_id, parent="", failed=False, trace="t1", ms=20):
    content = {
        "traceId": trace, "spanId": span_id, "parentSpanId": parent, "startTimeUnixNano": nanos(NOW),
        "endTimeUnixNano": str(int(nanos(NOW)) + ms * 1_000_000), "status": {"code": 2 if failed else 1},
    }  # fmt: skip
    return {"resource": resource(tenant, service), "scopeSpans": [{"spans": [content]}]}


def test_metrics_become_rows_and_unknown_ones_are_left_out(store, tenant):
    metrics = [
        {"name": "cpu", "gauge": {"dataPoints": [{"timeUnixNano": nanos(NOW), "asDouble": 0.5}]}},
        {"name": "restarts", "gauge": {"dataPoints": [{"timeUnixNano": nanos(NOW), "asInt": "2"}]}},
        {"name": "weather", "gauge": {"dataPoints": [{"timeUnixNano": nanos(NOW), "asDouble": 21}]}},
    ]
    Ingest(store)(
        [{"resourceMetrics": [{"resource": resource(tenant, "shop"), "scopeMetrics": [{"metrics": metrics}]}]}]
    )
    found = store.series(tenant, "shop", ["cpu", "restarts", "weather"], HOUR_AGO, NOW + timedelta(seconds=9), 10)
    assert [value for _, value in found["cpu"]] == [0.5]
    assert [value for _, value in found["restarts"]] == [2]
    assert found["weather"] == []
    assert (tenant, "shop") in store.services(HOUR_AGO)
    assert store.series("another", "shop", ["cpu"], HOUR_AGO, NOW + timedelta(seconds=9), 10) == {"cpu": []}


def test_complaints_are_counted_by_their_shape_and_secrets_are_removed(store, tenant):
    lines = [("ERROR", f"timeout after {n} ms") for n in range(5)]
    lines += [("WARN", "slow"), ("INFO", "served 3 requests"), ("ERROR", "login failed password=hunter2 for joe")]
    Ingest(store)([log_message(tenant, "shop", *lines)])
    found = store.complaints(tenant, "shop", HOUR_AGO)
    assert [(line["level"], line["times"]) for line in found] == [("ERROR", 5), ("ERROR", 1), ("WARN", 1)]
    assert found[1]["line"] == "login failed password=[removed] for joe"
    assert [line["body"] for line in store.search(tenant, None, "SLOW", HOUR_AGO, 10)] == ["slow"]
    assert store.search(tenant, "other", "slow", HOUR_AGO, 10) == []


@pytest.mark.parametrize("line, clean", [
    ("Authorization: Bearer abc.def", "Authorization: [removed]"),
    ("api_key = 12345, retry", "api_key = [removed] retry"),
    ("no tokens here", "no tokens here"),
    ("max_tokens=4096 tokens: 12", "max_tokens=4096 tokens: 12"),
    ("DB_PASSWORD=hunter2 for joe", "DB_PASSWORD=[removed] for joe"),
    ("access_token=abc accessToken: abc", "access_token=[removed] accessToken: [removed]"),
    ("AWS_SECRET_ACCESS_KEY=abc", "AWS_SECRET_ACCESS_KEY=[removed]"),
    ("Authorization: Basic am9lOng=", "Authorization: [removed]"),
    ('{"password": "my secret", "user":"joe"}', '{"password": [removed], "user":"joe"}'),
    ("{'token': 'abc'}", "{'token': [removed]}"),
    ("a" * 1_000_000, "a" * 1_000_000),
])  # fmt: skip
def test_secrets_in_log_lines(line, clean):
    assert without_secrets(line) == clean


def test_traces_say_which_calls_fail(store, tenant):
    parts = [
        span(tenant, "edge", "a"),
        span(tenant, "shop", "b", "a", failed=True, ms=900),
        span(tenant, "users", "c", "a"),
        span(tenant, "edge", "a", trace="t2"),
        span(tenant, "shop", "b", "a", trace="t2"),
    ]
    Ingest(store)([{"resourceSpans": parts}])
    found = store.calls(tenant, "edge", HOUR_AGO)
    assert [(call["service"], call["calls"], call["failing"]) for call in found] == [("shop", 2, 0.5), ("users", 1, 0)]


def test_what_is_not_telemetry_is_an_error(store):
    with pytest.raises(ValueError, match="not telemetry"):
        Ingest(store)([{"hello": 1}])


def test_changes_come_newest_first_and_count_once(store, tenant):
    def change(number, service, minutes):
        at = (NOW - timedelta(minutes=minutes)).isoformat()
        data = {"service": service, "kind": "CONFIG", "at": at, "summary": f"change {number}", "by": "sam"}
        return change_row(event("service.changed", data, number, tenant))

    store.add("change", [change(1, "shop", 30), change(2, "shop", 5), change(3, "users", 10)])
    store.add("change", [change(1, "shop", 30)])
    store.add("change", [])
    assert [c["summary"] for c in store.changes(tenant, [], HOUR_AGO)] == ["change 2", "change 3", "change 1"]
    assert [c["summary"] for c in store.changes(tenant, ["shop"], HOUR_AGO)] == ["change 2", "change 1"]


def test_the_summary_compares_with_the_usual(store, tenant):
    now = observe(store, tenant, "shop", {"error_rate": 0.2, "latency_p95_ms": 400})
    lines = {line["name"]: line for line in store.summary(tenant, "shop", now)}
    assert lines["error_rate"]["now"] == pytest.approx(0.2, rel=0.1)
    assert lines["error_rate"]["usual"] == pytest.approx(0.002, rel=0.1)
    assert lines["cpu"]["now"] == pytest.approx(lines["cpu"]["usual"], rel=0.1)
    observe(store, tenant, "new", before=2)
    assert {line["usual"] for line in store.summary(tenant, "new", now)} == {None}


def test_the_model_judges_what_was_observed(store, tenant):
    watch = Watch(store, AnomalyModel.load())
    now = observe(store, tenant, "calm")
    observe(store, tenant, "shop", {"error_rate": 0.2, "latency_p95_ms": 400})
    observe(store, tenant, "new", before=8)
    calm, shop = watch.look(tenant, "calm", now), watch.look(tenant, "shop", now)
    assert not calm.unusual
    assert shop.unusual and "failing requests" in shop.reasons
    assert watch.look(tenant, "new", now) is None, "nobody knows yet what is usual there"
    assert len(FEATURES) == 7
