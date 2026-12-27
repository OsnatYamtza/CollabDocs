# ADR 0003 — Observability: JSON logs, health check, metrics, Prometheus and Grafana

- **Status:** Accepted
- **Phase:** 1 (baseline); 2 (Prometheus and Grafana); 3 (moved into middleware)
- **Related:** [0004](0004-b2c-market-and-sla.md), [0008](0008-middleware-pipeline-and-di.md)

## Context

With two instances, "is it up?" could no longer be answered by looking at one terminal (FR4). Phase 2
added a detection target: an error-rate problem must raise an alert within 5 minutes (NFR3).

The team is one developer, so nobody watches dashboards all day. The B2C market
([0004](0004-b2c-market-and-sla.md)) is price-sensitive, and the user chose a no-cost option.

## Decision

- **JSON logs to stdout**, one line per request, with the request ID, user, method, path, status and duration.
- **`/healthz`** checks the database (`HealthService` in `health_service.py`).
- **`/metrics`** (JSON, per instance) and a Prometheus-format endpoint (`metrics.py`).
- **Prometheus + Grafana, self-hosted in Compose.** Prometheus scrapes every instance every 15 s.
  The alert fires when 5xx responses are at least 1% of requests for 1 minute. Grafana shows error
  rate, latency, request rate and open real-time connections.
- Since Phase 5, an **audit line** is logged for every domain event (`audit_handler` in `event_handlers.py`).

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Logs and `/metrics` only | $0, but no history and no alerts; NFR3 not met |
| Sentry | Groups errors well, but does not count all requests, so it cannot compute an error rate or show latency |
| Datadog | Meets every need, at about $180–360/year; rejected on cost |
| A log aggregator (ELK, Loki) | Would give a unified log view; one more heavy component, not required in Phase 2 |

## Consequences

- **Positive:** an error-rate problem is detected in about 2.5 minutes in the worst case.
  `tests/monitoring.sh` fires the alert end to end.
- **Positive:** monitoring is outside the request path. If it fails, the product keeps working, so it is
  not a factor in the SLA.
- **Negative:** two more containers to maintain; dashboards and rules are set up by hand.
- **Negative:** logs are still per container. There is no search across instances and no distributed tracing.
- **Revisit when:** the team grows, or error grouping and tracing are needed.
