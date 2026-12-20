#!/usr/bin/env bash
# Run the SQL portfolio against a seeded database and save the outputs to reports/sql/.
#   PSQL_URL=postgresql://predictai:...@localhost:5433/predictai database/run_portfolio.sh
# Without PSQL_URL it runs inside the docker compose Postgres container.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p reports/sql
run() {
  if [[ -n "${PSQL_URL:-}" ]]; then psql "$PSQL_URL" -X -v ON_ERROR_STOP=1 -P pager=off -f "$1"
  else docker compose exec -T postgres psql -U "${POSTGRES_USER:-predictai}" -d "${POSTGRES_DB:-predictai}" -X -v ON_ERROR_STOP=1 -P pager=off < "$1"; fi
}
{ echo "-- Generated $(date -u +%Y-%m-%dT%H:%MZ) from database/analytics/analytics_queries.sql on the seeded demo database."
  echo "-- Telemetry: NASA C-MAPSS FD001 (benchmark). Maintenance, failures, parts, costs: SYNTHETIC."; echo
  run database/analytics/analytics_queries.sql; } > reports/sql/analytics_results.txt
{ echo "-- Generated $(date -u +%Y-%m-%dT%H:%MZ) from database/analytics/kpis.sql (synthetic maintenance history)."; echo
  run database/analytics/kpis.sql; } > reports/sql/kpi_results.txt
echo "wrote reports/sql/analytics_results.txt and reports/sql/kpi_results.txt"
