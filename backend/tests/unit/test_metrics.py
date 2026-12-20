from app.core import metrics


def test_route_percentiles_and_server_errors():
    route = "GET /unit-test-route"
    for ms in range(1, 101):
        metrics.observe(route, 200, float(ms))
    metrics.observe(route, 503, 5.0)
    metrics.observe(route, 404, 5.0)  # client errors are not server errors
    snap = metrics.snapshot([10.0, 20.0, 30.0])
    r = snap["routes"][route]
    assert r["requests"] == 102 and r["server_errors"] == 1
    assert 48 <= r["p50"] <= 52 and 93 <= r["p95"] <= 97
    assert snap["model_latency_ms"]["p50"] == 20.0
