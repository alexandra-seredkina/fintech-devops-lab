#!/usr/bin/env bash
set -euo pipefail

API_URL="${API_URL:-http://localhost:8000}"
BANK_URL="${BANK_URL:-http://localhost:8002}"

cmd="${1:-help}"

case "$cmd" in
  load)
    python3 tests/load_test.py --api-url "$API_URL" --mode load --requests "${2:-200}" --concurrency "${3:-15}"
    ;;
  double-spend)
    python3 tests/load_test.py --api-url "$API_URL" --mode double-spend --concurrency "${2:-10}"
    ;;
  break-bank)
    echo ">>> Breaking external mock-bank at $BANK_URL..."
    curl -sS -X POST "$BANK_URL/admin/break" | python3 -m json.tool
    echo ">>> Sending 25 payments while bank is DOWN..."
    python3 tests/load_test.py --api-url "$API_URL" --mode load --requests 25 --concurrency 5
    echo ">>> Check Kafka UI (payments.retry) & Grafana Consumer Lag!"
    ;;
  fix-bank)
    echo ">>> Fixing external mock-bank at $BANK_URL..."
    curl -sS -X POST "$BANK_URL/admin/fix" | python3 -m json.tool
    echo ">>> Waiting 6s for Kafka workers to drain pending payments..."
    sleep 6
    curl -sS "$API_URL/payments?limit=10" | python3 -m json.tool
    ;;
  status)
    echo "=== payment-api /ready ==="
    curl -sS "$API_URL/ready" | python3 -m json.tool
    echo "=== mock-bank /admin/status ==="
    curl -sS "$BANK_URL/admin/status" | python3 -m json.tool
    ;;
  *)
    echo "Usage: $0 {load [requests] [concurrency] | double-spend | break-bank | fix-bank | status}"
    ;;
esac
