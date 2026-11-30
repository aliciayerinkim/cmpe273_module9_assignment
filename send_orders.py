import sys
import time

import requests

CHECKOUT_URL = "http://127.0.0.1:8000/checkout"


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    success = 0
    failure = 0
    latencies = []

    for i in range(1, n + 1):
        order = {"order_id": f"order-{int(time.time())}-{i}", "amount": 10 * i}
        start = time.perf_counter()
        try:
            r = requests.post(CHECKOUT_URL, json=order, timeout=10)
            status = r.status_code
            trace_id = r.headers.get("X-Trace-Id", "-")
        except requests.exceptions.RequestException as e:
            status = "ERR"
            trace_id = "-"
            print(f"  request error: {type(e).__name__}")
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
        latencies.append(latency_ms)

        if status == 200:
            success += 1
        else:
            failure += 1
        print(f"#{i} trace_id={trace_id} status={status} latency_ms={latency_ms}")

    avg = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
    print(f"summary: sent={n} success={success} failure={failure} avg_latency_ms={avg}")


if __name__ == "__main__":
    main()
