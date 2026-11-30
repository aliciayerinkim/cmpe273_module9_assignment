# CMPE 273 Module 9 - Observability with Logs, Traces, and Metrics

This project has two small Flask services. The checkout service calls the payment service to finish an order. I added logs, a trace ID, and a simple /metrics endpoint so I can see what happens when payment gets slow and then recovers.

## How to run

I used Windows with Git Bash. Create one venv at the repo root and install the packages:

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt
```

Terminal 1, start the payment service (port 8001). Logs go to the screen and to payment.log:

```bash
source .venv/Scripts/activate
python -u payment_service.py 2>&1 | tee payment.log
```

Terminal 2, start the checkout service (port 8000):

```bash
source .venv/Scripts/activate
python -u checkout_service.py 2>&1 | tee checkout.log
```

Terminal 3, send orders and use curl:

```bash
source .venv/Scripts/activate

# send 5 checkout requests
python send_orders.py 5

# make payment slow (5 seconds)
curl -s -X POST http://127.0.0.1:8001/admin/delay -H "Content-Type: application/json" -d '{"seconds": 5}'

# remove the delay
curl -s -X POST http://127.0.0.1:8001/admin/delay -H "Content-Type: application/json" -d '{"seconds": 0}'

# see metrics and health
curl -s http://127.0.0.1:8000/metrics | python -m json.tool
curl -s http://127.0.0.1:8001/metrics | python -m json.tool
curl -i http://127.0.0.1:8000/health

# follow one request across both services
grep <trace_id> checkout.log payment.log
```

You can also start payment with a delay using the env var: `PAYMENT_DELAY_SECONDS=5 python payment_service.py`.

## Architecture

```mermaid
flowchart LR
    C["Client<br/>send_orders.py"] -->|"POST /checkout"| K["Checkout Service<br/>:8000"]
    K -->|"POST /pay<br/>X-Trace-Id header<br/>2s timeout"| P["Payment Service<br/>:8001"]
    K --> KL["checkout.log<br/>GET /metrics"]
    P --> PL["payment.log<br/>GET /metrics"]
```

Checkout makes a short trace ID (or uses the one it gets) and sends it to payment in the `X-Trace-Id` header. Both services put that trace ID in every log line.

## What I record

- **Logs:** one key=value line per request with timestamp, service, trace_id, endpoint, status, latency_ms, and result. Errors are logged at ERROR level.
- **Latency:** how long each request took in milliseconds.
- **Success and failure counts:** shown in `/metrics`, with the error rate and average latency. It also shows the same numbers for only the last 10 requests, so recovery is easy to see.
- **Trace ID:** the same ID shows up in checkout and payment logs, so I can follow one request across both services.

## Evidence: successful request (Step 1)

```
$ python send_orders.py 5
#1 trace_id=2bc87450 status=200 latency_ms=66.6
#2 trace_id=557ddfe0 status=200 latency_ms=39.4
#3 trace_id=301a7bea status=200 latency_ms=33.5
#4 trace_id=0585d024 status=200 latency_ms=46.6
#5 trace_id=820abc32 status=200 latency_ms=48.7
summary: sent=5 success=5 failure=0 avg_latency_ms=47.0
```

One trace ID in both services:

```
$ grep 2bc87450 checkout.log payment.log
checkout.log:timestamp=2026-11-30T08:31:57.052 level=INFO service=checkout trace_id=2bc87450 endpoint=/checkout event=calling_payment url=http://127.0.0.1:8001/pay timeout_s=2
checkout.log:timestamp=2026-11-30T08:31:57.082 level=INFO service=checkout trace_id=2bc87450 endpoint=/checkout status=200 latency_ms=33.3 result=success
payment.log:timestamp=2026-11-30T08:31:57.082 level=INFO service=payment trace_id=2bc87450 endpoint=/pay event=payment_started order_id=order-1796056317-1 delay_s=0.0
payment.log:timestamp=2026-11-30T08:31:57.082 level=INFO service=payment trace_id=2bc87450 endpoint=/pay status=200 latency_ms=0.4 result=success order_id=order-1796056317-1
```

Checkout metrics:

```
$ curl -s http://127.0.0.1:8000/metrics | python -m json.tool
{
    "all": {
        "avg_latency_ms": 21.2,
        "error_rate": 0.0,
        "failure_count": 0,
        "success_count": 5,
        "total_requests": 5
    },
    "last_10": {
        "avg_latency_ms": 21.2,
        "error_rate": 0.0,
        "failure_count": 0,
        "success_count": 5,
        "total_requests": 5
    },
    "service": "checkout"
}
```

## Evidence: timeout failure (Step 2)

I set the payment delay to 5 seconds. That is longer than the 2 second timeout in checkout.

```
$ curl -s -X POST http://127.0.0.1:8001/admin/delay -H "Content-Type: application/json" -d '{"seconds": 5}'
{"delay_seconds":5.0}

$ python send_orders.py 5
#1 trace_id=84232821 status=504 latency_ms=2016.9
#2 trace_id=98f5ab7b status=504 latency_ms=2038.8
#3 trace_id=d4e9a44b status=504 latency_ms=2044.0
#4 trace_id=1ca16399 status=504 latency_ms=2019.9
#5 trace_id=26ee33ce status=504 latency_ms=2033.7
summary: sent=5 success=0 failure=5 avg_latency_ms=2030.7
```

Every request failed with 504 after about 2 seconds. Checkout did not crash. It is still healthy:

```
$ curl -i http://127.0.0.1:8000/health
HTTP/1.1 200 OK
Server: Werkzeug/3.1.9 Python/3.11.0
Date: Mon, 30 Nov 2026 16:32:08 GMT
Content-Type: application/json
Content-Length: 37
Connection: close

{"service":"checkout","status":"ok"}
```

## Logs and metrics showing the failure

I picked the first failed trace ID and searched both logs for it:

```
$ grep 84232821 checkout.log payment.log
checkout.log:timestamp=2026-11-30T08:31:58.022 level=INFO service=checkout trace_id=84232821 endpoint=/checkout event=calling_payment url=http://127.0.0.1:8001/pay timeout_s=2
checkout.log:timestamp=2026-11-30T08:32:00.038 level=ERROR service=checkout trace_id=84232821 endpoint=/checkout event=payment_timeout waited_ms=2010.0
checkout.log:timestamp=2026-11-30T08:32:00.039 level=ERROR service=checkout trace_id=84232821 endpoint=/checkout status=504 latency_ms=2010.3 result=failure error="payment timeout"
payment.log:timestamp=2026-11-30T08:31:58.022 level=INFO service=payment trace_id=84232821 endpoint=/pay event=payment_started order_id=order-1796056318-1 delay_s=5.0
payment.log:timestamp=2026-11-30T08:32:03.032 level=INFO service=payment trace_id=84232821 endpoint=/pay status=200 latency_ms=5000.8 result=success order_id=order-1796056318-1
```

Both services got the request at 08:31:58.022. Checkout gave up at 08:32:00.038, about 2 seconds later, and returned 504. Payment kept working and finished at 08:32:03.032, about 5 seconds after it started. It even logged a success.

Checkout metrics after the failures:

```
$ curl -s http://127.0.0.1:8000/metrics | python -m json.tool
{
    "all": {
        "avg_latency_ms": 1018.7,
        "error_rate": 0.5,
        "failure_count": 5,
        "success_count": 5,
        "total_requests": 10
    },
    "last_10": {
        "avg_latency_ms": 1018.7,
        "error_rate": 0.5,
        "failure_count": 5,
        "success_count": 5,
        "total_requests": 10
    },
    "service": "checkout"
}
```

The failure count went from 0 to 5. The error rate went from 0.0 to 0.5. The average latency went from 21.2 ms to 1018.7 ms.

## Evidence: recovery (Step 3)

I set the delay back to 0 and sent 10 more orders.

```
$ curl -s -X POST http://127.0.0.1:8001/admin/delay -H "Content-Type: application/json" -d '{"seconds": 0}'
{"delay_seconds":0.0}

$ python send_orders.py 10
#1 trace_id=41eabd76 status=200 latency_ms=20.4
#2 trace_id=13d19160 status=200 latency_ms=33.1
#3 trace_id=5466c172 status=200 latency_ms=29.1
#4 trace_id=aea6414c status=200 latency_ms=19.5
#5 trace_id=1ed7cb20 status=200 latency_ms=28.6
#6 trace_id=e2a2cf21 status=200 latency_ms=30.9
#7 trace_id=2dc011a1 status=200 latency_ms=22.7
#8 trace_id=00a5e2fb status=200 latency_ms=33.7
#9 trace_id=15423f0a status=200 latency_ms=32.0
#10 trace_id=d2c15ac6 status=200 latency_ms=64.0
summary: sent=10 success=10 failure=0 avg_latency_ms=31.4
```

```
$ curl -s http://127.0.0.1:8000/metrics | python -m json.tool
{
    "all": {
        "avg_latency_ms": 517.3,
        "error_rate": 0.25,
        "failure_count": 5,
        "success_count": 15,
        "total_requests": 20
    },
    "last_10": {
        "avg_latency_ms": 15.8,
        "error_rate": 0.0,
        "failure_count": 0,
        "success_count": 10,
        "total_requests": 10
    },
    "service": "checkout"
}
```

All 10 requests worked again. The "all" numbers still remember the 5 failures. But the "last_10" error rate is back to 0.0 and the last_10 average latency is back down to 15.8 ms.

## Note about the timeout

When checkout timed out, payment still finished the payment a few seconds later. So checkout told the client "failed", but the money was really paid, and checkout did not know the real result. A real system would need an idempotency key or a payment status check before retrying, so the customer is not charged twice.

## Reflection

Logs, traces, and metrics each show a different part of a failure. Metrics show that something is wrong, like when my error rate went from 0 to 0.5 and the average latency went from about 21 ms to over 1 second. Logs show what happened inside each service, like the timeout error in the checkout log. The trace ID connects the logs from both services, so I could follow one failed request and see that checkout gave up after 2 seconds while payment was still working. Without all three, it would be much harder to find which service caused the problem and why.
