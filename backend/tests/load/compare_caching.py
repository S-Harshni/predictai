"""Run the Locust scenario twice against a seeded NON-production database, with the Redis read cache off and on,
and write a comparison of p50/p95 latency, throughput and error rate.

    python backend/tests/load/compare_caching.py --users 30 --duration 60

Each run starts its own API process (uvicorn, one worker) with CACHE_ENABLED set accordingly and rate limiting
disabled (so the limiter is not what is measured). Results go to reports/benchmarks/.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "benchmarks"
VENV_BIN = Path(sys.executable).parent


def dotenv() -> dict[str, str]:
    path = ROOT / ".env"
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs}


def start_api(env: dict[str, str], port: int) -> subprocess.Popen:
    proc = subprocess.Popen([str(VENV_BIN / "uvicorn"), "app.main:app", "--port", str(port), "--log-level", "warning"],
                            cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(60):
        try:
            if requests.get(f"http://localhost:{port}/api/v1/health/live", timeout=1).ok:
                return proc
        except requests.RequestException:
            pass
        time.sleep(0.5)
    proc.kill()
    raise RuntimeError("API did not start: " + (proc.stderr.read().decode() if proc.stderr else ""))


def run(label: str, cache: bool, args: argparse.Namespace, base_env: dict[str, str]) -> dict[str, object]:
    env = {**base_env, "CACHE_ENABLED": str(cache).lower(), "RATE_LIMIT_ENABLED": "false", "LOG_LEVEL": "WARNING"}
    api = start_api(env, args.port)
    prefix = OUT / f"locust_{label}"
    try:
        subprocess.run(
            [str(VENV_BIN / "locust"), "-f", str(Path(__file__).with_name("locustfile.py")), "--headless", "--host", f"http://localhost:{args.port}",
             "-u", str(args.users), "-r", str(args.spawn_rate), "-t", f"{args.duration}s", "--csv", str(prefix), "--only-summary"],
            check=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    finally:
        api.terminate()
        api.wait(timeout=20)
    rows = list(csv.DictReader(open(f"{prefix}_stats.csv")))
    stats = {}
    for r in rows:
        stats[r["Name"]] = {
            "requests": int(r["Request Count"]), "failures": int(r["Failure Count"]),
            "p50_ms": float(r["50%"] or 0), "p95_ms": float(r["95%"] or 0), "rps": round(float(r["Requests/s"]), 2),
            "error_rate": round(int(r["Failure Count"]) / max(int(r["Request Count"]), 1), 4),
        }
    return {"label": label, "cache_enabled": cache, "stats": stats}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--users", type=int, default=30)
    p.add_argument("--spawn-rate", type=int, default=10)
    p.add_argument("--duration", type=int, default=60)
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--database-url", default=None, help="defaults to TEST_DATABASE_URL (seeded by the test suite or scripts/seed.py)")
    args = p.parse_args()
    env_file = dotenv()
    db_url = args.database_url or os.environ.get("TEST_DATABASE_URL") or env_file.get("TEST_DATABASE_URL")
    if not db_url:
        sys.exit("set --database-url or TEST_DATABASE_URL to a seeded, non-production database")
    base_env = {**os.environ, **env_file, "DATABASE_URL": db_url, "ENVIRONMENT": "benchmark"}
    OUT.mkdir(parents=True, exist_ok=True)

    results = [run("cache_off", False, args, base_env), run("cache_on", True, args, base_env)]
    meta = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "users": args.users, "duration_s": args.duration,
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}", "api_workers": 1,
        "note": "Local single-machine run (API, PostgreSQL, Redis and Locust on one host). Absolute numbers depend on hardware; the comparison is the point.",
    }
    (OUT / "caching_comparison.json").write_text(json.dumps({"meta": meta, "runs": results}, indent=2))

    off, on = results[0]["stats"], results[1]["stats"]
    lines = [
        "# Load test: Redis read cache off vs on", "",
        f"Generated {meta['generated_at']} with `python backend/tests/load/compare_caching.py --users {args.users} --duration {args.duration}`.",
        f"{meta['machine']}; one uvicorn worker; rate limiting disabled for the run. {meta['note']}", "",
        "| Endpoint | p50 off → on (ms) | p95 off → on (ms) | req/s off → on | errors off / on |",
        "|---|---|---|---|---|",
    ]
    for name in [n for n in off if n != "Aggregated"] + ["Aggregated"]:
        a, b = off[name], on.get(name, {})
        if not b:
            continue
        lines.append(f"| {name} | {a['p50_ms']:.0f} → {b['p50_ms']:.0f} | {a['p95_ms']:.0f} → {b['p95_ms']:.0f} | {a['rps']} → {b['rps']} | {a['error_rate']:.2%} / {b['error_rate']:.2%} |")
    lines += ["", "Only `/analytics/overview` and `/analytics/downtime` are cached (per user scope, 30 s TTL, invalidated on writes); the uncached rows are a control: their differences between the two runs are run-to-run noise at this load, not a caching effect."]
    (OUT / "caching_comparison.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
