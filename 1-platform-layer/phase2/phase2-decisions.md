# CollabDocs Phase 2 — Architecture Decisions

Phase 2 adds the three off-the-shelf capabilities CollabDocs cannot launch without:
identity, real-time coordination, and operational visibility. Each one is a deliberate
build-vs-buy decision, made against a committed market (Decision 1) and the
quality-attribute ranking.

## Requirements referenced

| ID | Requirement |
|---|---|
| FR1 | Users can register, log in, and log out. All document operations require valid credentials |
| FR2 | Each user can access only their own documents (cross-user sharing is Phase 4) |
| FR3 | Edits in one session propagate to other sessions viewing the same document in near real time, without page refresh |
| FR4 | Application errors and operational signals are observable without reading raw container logs |
| NFR1 | Login latency: p95 < 200 ms at MVP scale |
| NFR2 | Edit-to-peer-visible latency: p95 < 500 ms |
| NFR3 | 5xx spike detection: an error rate of ≥ 1% over 1 minute is detectable within 5 minutes |
| NFR4 | Scale headroom: supports 10× MVP load without re-architecture (re-tuning is fine) |
| NFR5 | Combined SLA: end-to-end availability meets the target for the chosen market (Decision 5) |

Quality-attribute ranking: Performance > Resilience > Scalability > Consistency > Maintainability.

Load figures carried over from Phase 1:

```
MVP          = 1,000 concurrent users     (~333 req/s, 150 writes/s avg, 300 peak)
10× MVP      = 10,000 concurrent users
Year 1 goal  = 100,000 concurrent users
```

---

## 1. Market hypothesis

### Decision

**B2C** — individual users.

### Justification

CollabDocs targets individuals, so the price point is free or a low personal subscription,
the deal size is a single user, and there is no sales cycle: users sign up themselves.
Deployment is a single hosted service; there are no on-premise or per-customer installations.
There is no regulated data and no enterprise compliance posture, so email and password
are an acceptable credential and Single Sign-On (SSO) is not needed.
The B2C availability target (~99.5%) is reachable with the Phase 1 architecture plus
self-hosted components (see Decision 5), while B2B (~99.9%) and B2G (~99.95%+) are not.

**Explicitly not optimizing for:** enterprise requirements — SSO/SAML, directory sync,
audit compliance, and contractual SLAs.

### Effect on other decisions

| Decision | Effect of B2C |
|---|---|
| 2. Authentication | No SSO needed, so a purpose-built SSO provider adds cost without benefit |
| 4. Monitoring | Basic alerting on error rate is enough; no 24/7 on-call contract |
| 5. SLA | Target ~99.5% |

---

## 2. Authentication

### Year-1 MAU assumption

MAU (monthly active users) is the number of distinct users who log in at least once in a month.
Assumption: about 10% of monthly active users are online at the peak moment.

```
Year-1 peak concurrent = 100,000
Year-1 MAU             = 100,000 ÷ 10%   = 1,000,000
```

### 1-year cost at 1,000,000 MAU

| Option | Calculation | 1-year cost |
|---|---|---|
| Auth0 | (1,000,000 − 7,500 free) × $0.02–0.03 = $19,850–29,775 per month; × 12 | **≈ $238,000–357,000** |
| WorkOS | Free up to 1M users | **≈ $0** (paid features and growth beyond 1M not included) |
| Custom JWT + bcrypt | $0 license; ~8 hours to build | **$0** + ~8 hours of work |

### Decision

**Custom JWT + bcrypt.**

- Passwords are stored as bcrypt hashes (cost factor 9).
- Login returns a signed JWT; every document request and the real-time connection send it.
- Each document gets an owner; a user can list, read, and edit only documents they own (FR2).

### Justification

- **Decision 1:** B2C needs email and password, not SSO. Auth0's and WorkOS's main value is SSO,
  so buying one pays for features the market does not need.
- **Cost:** $0, versus up to ~$357,000 per year for Auth0 at year-1 scale.
- **NFR1:** login is verified inside our app, with no network call to an external provider.
  bcrypt at cost 9 takes ~30 ms (measured). Cost 10 (~60 ms) was tried first and pushed login p95
  to ~240 ms under the load test, so the cost was lowered to 9. Login volume is small
  (~1,000 concurrent users, about one login per session of ~1 hour ≈ 0.3 logins/s at MVP).
- **NFR4:** a JWT is verified locally on any instance with no shared session store,
  so adding instances needs no change.
- **NFR5:** authentication runs inside the app, so it adds no separate factor to the
  availability product (Decision 5).

### Alternatives rejected

| Option | Why not |
|---|---|
| Auth0 | ~$238,000–357,000 per year at 1M MAU; its value is SSO, which B2C does not need; adds an external dependency to the availability product |
| WorkOS | Free at our scale, but built for enterprise SSO; adds an external dependency and a network round trip to every login |

### Given up

1. **Security maintenance is ours:** brute-force protection, password reset, and security updates.
2. **No ready-made features:** no social login (e.g. "Sign in with Google") and no multi-factor authentication.

---

## 3. Real-time mechanism and conflict semantics

### Year-1 peak concurrent assumption

```
MVP      = 1,000 concurrent connections
10× MVP  = 10,000 concurrent connections
Year 1   = 100,000 concurrent connections
```

Each viewer of a document holds one open real-time connection.

### 3a. Mechanism

**Decision: Socket.IO, with Redis pub/sub between instances.**

| Option | Assessment |
|---|---|
| **Socket.IO** | Free; handles reconnects and fallbacks; per-document "rooms"; runs inside Compose |
| Pusher / Ably | ~$49+/month at low scale; managed, but an external dependency in the availability product; vendor lock-in |
| Raw WebSocket | Free, but ~40 hours to build, and reconnects and edge cases are ours |

- **FR3:** a saved edit is broadcast to every session in that document's room, with no refresh.
- **NFR2:** a broadcast takes milliseconds, far below 500 ms.
- **NFR4:** with two instances, Redis pub/sub delivers each broadcast to viewers connected to the other instance.
- **Performance** (ranked first): messages stay inside our network; no round trip to an external service.

### 3b. Conflict resolution

**Decision: keep Phase 1 optimistic locking (`version` + 409).**

| Option | Assessment |
|---|---|
| **version + 409** | Already built; never loses content silently; Phase 1 tests keep passing |
| LWW (last write wins) | Simplest, but silently loses content on collision and breaks the Phase 1 409 test (acceptance criterion 8) |
| OT (Google Docs approach) | Character-level merge; very complex |
| CRDT (Figma approach) | Character-level merge and distributable; very complex |

- **Acceptance criterion 8:** the Phase 1 test "two simultaneous saves: one 200, one 409" keeps passing.
- **QA ranking:** Consistency is ranked fourth, so the cost of OT or CRDT is not justified in this phase.
- Real-time updates show each user the other's changes, so conflicts become rare.

### 3c. Save cadence

**Decision: debounced — save after 2 seconds without typing.**

Assumption: 30% of users are typing at a given moment, about 5 keystrokes per second.

```
Every keystroke:  1,000 × 0.3 × 5        = 1,500 writes/s at MVP,  15,000 at 10×
Debounced (2 s):  1,000 × 0.3 × (1 ÷ 2)  =   150 writes/s at MVP,   1,500 at 10×
```

- **NFR4:** debounced writes match the Phase 1 estimate that PostgreSQL was sized for.
  Writing on every keystroke would be 10× higher and would also multiply 409 conflicts.
- **NFR2:** measured from the moment an edit is saved to the moment a peer sees it.

### 3d. Channel authentication

**Decision: the JWT from Decision 2 is sent in the Socket.IO handshake.**

| Option | Assessment |
|---|---|
| **Token on handshake** | Same token as the REST API; checked on connect; stateless |
| Session cookie | Needs server-side session storage, which contradicts stateless JWT (Decision 2) and needs a shared store across instances |

- **Acceptance criterion 3:** a connection without a valid token is rejected on connect.
- **FR2:** a user can join only the room of a document they own.

### Scaling to 10× MVP (sketch, not implemented)

At 10,000 concurrent connections we add more app instances behind nginx, each holding a share
of the connections. nginx routes each client to the same instance for the life of its connection
(sticky sessions), which Socket.IO needs when more than one instance runs.
Redis pub/sub forwards each document's broadcasts to every instance with viewers of that document,
so rooms stay isolated per document. This is re-tuning (more instances, a larger Redis), not re-architecture.

---

## 4. Monitoring

### Decision

**Prometheus + Grafana, self-hosted in Compose.** JSON logs and `/metrics` from Phase 1 stay.

- Prometheus scrapes request and 5xx counters from every app instance every 15 seconds,
  from a Prometheus-format endpoint. The Phase 1 JSON `/metrics` stays unchanged, so its test keeps passing.
- Prometheus evaluates the alert rule below; Grafana shows dashboards (error rate, latency,
  request rate, open real-time connections) and the firing alerts.
- Application exceptions are counted as errors and shown on the dashboard.

### NFR3 detection math

Alert rule: 5xx requests ÷ all requests ≥ 1% over the last 1 minute, sustained for 1 minute.

```
Window to compute the rate     1 min
Sustained before alerting      1 min
Scrape + evaluation interval   ≤ 30 s
Worst-case detection          ≈ 2.5 min   (limit: 5 min)
```

### Justification

- **NFR3:** the error *rate* (errors divided by all requests) is computed and alerted on automatically,
  within ~2.5 minutes.
- **FR4:** errors, latency, and load are visible in dashboards, without reading container logs.
- **Decision 1:** B2C is price-sensitive; this costs $0.
- **Team size (1 developer):** no one watches dashboards all day, so automatic alerts are required;
  setup is two containers and one alert rule.
- **NFR5:** monitoring is outside the request path; if it fails, the product keeps working,
  so it is not a factor in the availability product.

### Alternatives rejected

| Option | Why not |
|---|---|
| Build basic only (JSON logs + `/metrics`) | $0, but no history and no alerts; someone must read it manually, so NFR3 is not met |
| Sentry (free 5K events/month; $26/month for 50K) | Errors only: it does not count all requests, so it cannot compute the error rate (NFR3) and does not show latency or load (FR4); the free quota is used up within minutes of an incident |
| Datadog (~$15–30/host/month) | Meets NFR3 and FR4, but costs ~$180–360/year; the user chose a no-cost option |

### Given up

1. **Two more containers to run and maintain** (Prometheus, Grafana) for a team of one.
2. **Dashboards and alert rules are configured by hand**, and there is no error grouping or stack-trace view as in Sentry.

---

## 5. Combined SLA

### Calculation

End-to-end availability is the product of the components a request depends on.

| Component | Choice | Availability |
|---|---|---|
| App | Flask instances | 99.9% |
| DB | PostgreSQL (managed baseline) | 99.95% |
| Auth | Custom JWT inside the app (Decision 2) | no separate factor |
| Real-time | Socket.IO, bounded by the app | 99.9% |

```
App × DB × Real-time = 0.999 × 0.9995 × 0.999 ≈ 99.75%
```

Conservative case, counting Redis (Decision 3) as a separate 99.9% component:

```
0.999 × 0.9995 × 0.999 × 0.999 ≈ 99.65%
```

### Conclusion

The B2C target is **99.5%**. Both results (99.75% and 99.65%) **meet the target**,
so no architectural change is required.

| Market | Target | CollabDocs (99.65–99.75%) |
|---|---|---|
| **B2C** | 99.5% | **Meets** |
| B2B | 99.9% | Does not meet |
| B2G | 99.95%+ | Does not meet |

What keeps it above target:

- Authentication is built inside the app, so no external provider is multiplied in (Decision 2).
- Monitoring is outside the request path, so it is not a factor (Decision 4).
- If Redis fails, saving still works; only cross-instance broadcasts degrade.

---

## Decisions Made

| # | Decision | Choice | Rationale | Trade-off | Revisit when |
|---|---|---|---|---|---|
| 1 | Market hypothesis | B2C (individual users) | Free or low price, self sign-up, no SSO or compliance needs; 99.5% target is reachable | Not optimizing for enterprise needs (SSO, compliance, contractual SLA) | We decide to sell to companies (B2B) |
| 2 | Authentication | Custom JWT + bcrypt; one owner per document | $0 vs ~$238–357K/year for Auth0 at 1M MAU; ~30 ms bcrypt (cost 9), local login (NFR1); stateless across instances (NFR4); no external factor in the SLA | Security maintenance is ours; no social login or MFA | Users ask for social login or MFA, or we move to B2B (SSO) |
| 3 | Real-time and conflicts | Socket.IO + Redis pub/sub; version + 409; 2 s debounced save; JWT on handshake | Free and in-network (FR3, NFR2 in milliseconds); keeps Phase 1 409 test; 150 writes/s at MVP vs 1,500 per keystroke (NFR4) | No character-level merge; Redis is one more component; sticky sessions needed with several instances | Users edit the same document at the same time often (then OT/CRDT) |
| 4 | Monitoring | Prometheus + Grafana, self-hosted; alert on 5xx rate ≥ 1% for 1 min | $0 (Decision 1); error rate detected in ~2.5 min (NFR3); dashboards without logs (FR4); outside the request path | Two more containers to maintain; dashboards and alerts set up by hand; no error grouping | Team grows, or we need error grouping and tracing (then Sentry or Datadog) |
| 5 | Combined SLA | 99.75% (99.65% counting Redis) vs B2C target 99.5% | App × DB × Real-time; auth and monitoring add no factor | B2B (99.9%) is not met | We move to B2B, or a component's availability changes |
