"""All metrics: the Phase 1 JSON counters and the Prometheus metrics.

The only file that imports prometheus_client (monitoring is not abstracted, see Decision 1).
"""
import threading
import time
from collections import deque

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

# Phase 1 metrics (JSON /metrics), kept in memory and shared by all threads
_lock = threading.Lock()
_started_at = time.time()
_requests_total = 0
_errors_5xx_total = 0
_conflicts_409_total = 0
_latencies_ms = deque(maxlen=1000)

# Prometheus metrics (/prometheus)
HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "status"])
HTTP_DURATION = Histogram("http_request_duration_seconds", "HTTP request duration", ["method"])
APP_EXCEPTIONS = Counter("app_exceptions_total", "Unhandled exceptions", ["exception"])
REALTIME_CONNECTIONS = Gauge("realtime_connections", "Open real-time connections")


# Counts one finished request in both the JSON and Prometheus metrics
def record_request(method, status, duration_seconds):
    global _requests_total, _errors_5xx_total, _conflicts_409_total
    # Update the JSON counters
    with _lock:
        _requests_total += 1
        _latencies_ms.append(round(duration_seconds * 1000))
        if status >= 500:
            _errors_5xx_total += 1
        if status == 409:
            _conflicts_409_total += 1
    # Update the Prometheus metrics
    HTTP_REQUESTS.labels(method, str(status)).inc()
    HTTP_DURATION.labels(method).observe(duration_seconds)


# Counts one unhandled exception by type
def count_exception(name):
    APP_EXCEPTIONS.labels(name).inc()


# One more open real-time connection
def connection_opened():
    REALTIME_CONNECTIONS.inc()


# One less open real-time connection
def connection_closed():
    REALTIME_CONNECTIONS.dec()


# Builds the JSON /metrics body
def json_metrics(instance_name):
    # Copy the counters under the lock
    with _lock:
        latencies = sorted(_latencies_ms)
        data = {
            "instance": instance_name,
            "uptime_seconds": round(time.time() - _started_at),
            "requests_total": _requests_total,
            "errors_5xx_total": _errors_5xx_total,
            "conflicts_409_total": _conflicts_409_total,
        }

    # Latency at the given percentile, from the sorted samples
    def percentile(p):
        if not latencies:
            return 0
        return latencies[min(len(latencies) - 1, int(len(latencies) * p / 100))]

    # Add p50 and p95 latency
    data["latency_ms"] = {"p50": percentile(50), "p95": percentile(95)}
    return data


def prometheus_output():
    """Returns (body, content type) in the Prometheus text format."""
    return generate_latest(), CONTENT_TYPE_LATEST
