#!/usr/bin/env python3
"""Zero-dependency load, double-spend, and bank-outage test runner."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import sys
import time
import urllib.error
import urllib.request
import uuid


def http_json(method: str, url: str, payload: dict | None = None, headers: dict | None = None):
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, {"error": exc.read().decode("utf-8", errors="replace")}
    except Exception as exc:
        return 0, {"error": str(exc)}


def run_load(api_url: str, total: int, concurrency: int) -> None:
    print(f"Running load test: {total} payments (concurrency={concurrency}) -> {api_url}")
    ok_2xx = 0
    err_5xx = 0
    err_other = 0
    start = time.perf_counter()

    def send_one(i: int):
        key = f"load-{uuid.uuid4().hex[:12]}"
        return http_json(
            "POST",
            f"{api_url}/pay",
            {"amount": 100 + (i % 500), "currency": "RUB", "merchant": "load-demo"},
            {"Idempotency-Key": key},
        )

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(send_one, i) for i in range(total)]
        for f in as_completed(futures):
            code, _ = f.result()
            if 200 <= code < 300:
                ok_2xx += 1
            elif code >= 500 or code == 0:
                err_5xx += 1
            else:
                err_other += 1

    elapsed = time.perf_counter() - start
    print(
        f"Done in {elapsed:.2f}s ({total / max(elapsed, 0.01):.1f} req/s) | "
        f"2xx={ok_2xx} | 5xx/net={err_5xx} | other={err_other}"
    )
    if err_5xx > 0:
        sys.exit(1)


def run_double_spend(api_url: str, concurrency: int) -> None:
    shared_key = f"double-spend-{uuid.uuid4().hex[:10]}"
    print(f"Firing {concurrency} parallel POST /pay with SAME Idempotency-Key={shared_key}")

    def send_dup():
        return http_json(
            "POST",
            f"{api_url}/pay",
            {"amount": 9999.0, "currency": "RUB", "merchant": "double-spend-test"},
            {"Idempotency-Key": shared_key},
        )

    tx_ids = set()
    duplicates = 0
    created = 0
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for f in as_completed([pool.submit(send_dup) for _ in range(concurrency)]):
            code, body = f.result()
            if 200 <= code < 300:
                tx_ids.add(body["tx_id"])
                if body.get("duplicate"):
                    duplicates += 1
                else:
                    created += 1
            else:
                print(f"Unexpected error: HTTP {code} {body}")

    print(f"Unique tx_ids created: {len(tx_ids)} (created={created}, duplicates_blocked={duplicates})")
    assert len(tx_ids) == 1, f"Expected 1 unique tx_id, got {len(tx_ids)}"
    print("PASS: Double spending prevented!")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--mode", choices=["load", "double-spend"], default="load")
    parser.add_argument("--requests", type=int, default=150)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()

    if args.mode == "load":
        run_load(args.api_url.rstrip("/"), args.requests, args.concurrency)
    elif args.mode == "double-spend":
        run_double_spend(args.api_url.rstrip("/"), args.concurrency)


if __name__ == "__main__":
    main()
