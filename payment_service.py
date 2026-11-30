import logging
import os
import threading
import time

from flask import Flask, jsonify, request

SERVICE = "payment"

app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.ERROR)
logging.basicConfig(
    level=logging.INFO,
    format="timestamp=%(asctime)s.%(msecs)03d level=%(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
log = logging.getLogger(SERVICE)

delay_seconds = float(os.environ.get("PAYMENT_DELAY_SECONDS", "0"))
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


@app.post("/pay")
def pay():
    start = time.perf_counter()
    trace_id = request.headers.get("X-Trace-Id", "none")
    data = request.get_json(silent=True) or {}
    order_id = data.get("order_id")
    delay = delay_seconds
    log.info(f"service={SERVICE} trace_id={trace_id} endpoint=/pay event=payment_started order_id={order_id} delay_s={delay}")

    if delay > 0:
        time.sleep(delay)

    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    record(True, latency_ms)
    log.info(f"service={SERVICE} trace_id={trace_id} endpoint=/pay status=200 latency_ms={latency_ms} result=success order_id={order_id}")
    return jsonify({"status": "paid", "order_id": order_id}), 200


@app.post("/admin/delay")
def set_delay():
    global delay_seconds
    data = request.get_json(silent=True) or {}
    try:
        delay_seconds = float(data.get("seconds", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "seconds must be a number"}), 400
    log.info(f"service={SERVICE} trace_id=none endpoint=/admin/delay event=delay_set delay_s={delay_seconds}")
    return jsonify({"delay_seconds": delay_seconds}), 200


@app.get("/metrics")
def metrics():
    with lock:
        items = list(history)
    return jsonify({
        "service": SERVICE,
        "current_delay_seconds": delay_seconds,
        "all": summarize(items),
        "last_10": summarize(items[-10:]),
    })


@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": SERVICE}), 200


if __name__ == "__main__":
    log.info(f"service={SERVICE} event=starting port=8001 delay_s={delay_seconds}")
    app.run(host="127.0.0.1", port=8001, threaded=True)
