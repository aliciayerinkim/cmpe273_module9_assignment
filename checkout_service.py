import logging
import os
import threading
import time
import uuid

import requests
from flask import Flask, jsonify, request

SERVICE = "checkout"
PAYMENT_URL = os.environ.get("PAYMENT_URL", "http://127.0.0.1:8001")
PAYMENT_TIMEOUT = 2

app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.ERROR)
logging.basicConfig(
    level=logging.INFO,
    format="timestamp=%(asctime)s.%(msecs)03d level=%(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
log = logging.getLogger(SERVICE)

lock = threading.Lock()
history = []  # list of (ok, latency_ms)


def record(ok, latency_ms):
    with lock:
        history.append((ok, latency_ms))


def summarize(items):
    total = len(items)
    success = sum(1 for ok, _ in items if ok)
    failure = total - success
    return {
        "total_requests": total,
        "success_count": success,
        "failure_count": failure,
        "error_rate": round(failure / total, 3) if total else 0.0,
        "avg_latency_ms": round(sum(ms for _, ms in items) / total, 1) if total else 0.0,
    }


def finish(trace_id, start, status, body):
    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    ok = status == 200
    record(ok, latency_ms)
    line = (f"service={SERVICE} trace_id={trace_id} endpoint=/checkout status={status} "
            f"latency_ms={latency_ms} result={'success' if ok else 'failure'}")
    if ok:
        log.info(line)
    else:
        log.error(line + f" error=\"{body.get('error')}\"")
    body["trace_id"] = trace_id
    resp = jsonify(body)
    resp.status_code = status
    resp.headers["X-Trace-Id"] = trace_id
    return resp


@app.post("/checkout")
def checkout():
    start = time.perf_counter()
    trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex[:8]
    data = request.get_json(silent=True) or {}
    order = {"order_id": data.get("order_id"), "amount": data.get("amount")}

    log.info(f"service={SERVICE} trace_id={trace_id} endpoint=/checkout event=calling_payment url={PAYMENT_URL}/pay timeout_s={PAYMENT_TIMEOUT}")
    try:
        r = requests.post(f"{PAYMENT_URL}/pay", json=order,
                          headers={"X-Trace-Id": trace_id}, timeout=PAYMENT_TIMEOUT)
    except requests.exceptions.ConnectTimeout:
        # could not even connect, so payment is down (not slow)
        log.error(f"service={SERVICE} trace_id={trace_id} endpoint=/checkout event=payment_unavailable reason=connect_timeout")
        return finish(trace_id, start, 503, {"status": "failed", "error": "payment service unavailable"})
    except requests.exceptions.Timeout:
        waited = round((time.perf_counter() - start) * 1000, 1)
        log.error(f"service={SERVICE} trace_id={trace_id} endpoint=/checkout event=payment_timeout waited_ms={waited}")
        return finish(trace_id, start, 504, {"status": "failed", "error": "payment timeout"})
    except requests.exceptions.ConnectionError:
        log.error(f"service={SERVICE} trace_id={trace_id} endpoint=/checkout event=payment_unavailable")
        return finish(trace_id, start, 503, {"status": "failed", "error": "payment service unavailable"})

    if r.status_code != 200:
        return finish(trace_id, start, 502, {"status": "failed", "error": f"payment returned {r.status_code}"})
    return finish(trace_id, start, 200, {"status": "ok"})


@app.get("/metrics")
def metrics():
    with lock:
        items = list(history)
    return jsonify({
        "service": SERVICE,
        "all": summarize(items),
        "last_10": summarize(items[-10:]),
    })


@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": SERVICE}), 200


if __name__ == "__main__":
    log.info(f"service={SERVICE} event=starting port=8000 payment_url={PAYMENT_URL}")
    app.run(host="127.0.0.1", port=8000, threaded=True)
