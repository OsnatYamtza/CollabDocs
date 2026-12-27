# ADR 0005 — Custom JWT and bcrypt authentication, behind a facade

- **Status:** Accepted
- **Phase:** 2 (built); 3 (wrapped in `AuthService`)
- **Related:** [0004](0004-b2c-market-and-sla.md), [0007](0007-ports-and-in-memory-adapters.md)

## Context

Phase 2 added users and document ownership (FR2). The B2C market ([0004](0004-b2c-market-and-sla.md))
needs email and password, not SSO.

Year-1 scale was assumed at about 1M monthly active users, where Auth0 would cost about
$238,000–357,000 per year. Login must be fast (NFR1), and adding instances must need no shared session store (NFR4).

## Decision

- Passwords hashed with **bcrypt, cost 9**. Cost 10 (~60 ms) was tried first, and pushed login p95 to
  about 240 ms under the load test.
- Login returns a **JWT signed with HS256**, with a 24-hour expiry. It is sent on every API request and in the
  Socket.IO handshake.
- Since Phase 3, all of it sits behind one facade, **`AuthService`** (`auth_service.py`): `register`,
  `login`, `verify_token`, `current_user`. It is the only file that imports bcrypt and PyJWT, and it
  depends on the `UserRepository` interface.
- There is **no `Authenticate` interface**: the middleware calls `AuthService` directly. It has one
  implementation and no planned second one.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Auth0 | Social login and MFA out of the box, but about $238–357K/year at 1M MAU, and an external factor in the SLA |
| WorkOS | Free at our scale, but built for enterprise SSO; a network round trip on every login |
| Server-side sessions | Easy to revoke, but needs a shared store across instances, against NFR4 |
| An `Authenticate` interface with a JWT adapter | Would let a provider be swapped without touching the middleware; one more file for a swap nobody planned |

## Consequences

- **Positive:** $0, login checked locally (~30 ms of bcrypt), and stateless across any number of instances.
- **Positive:** replacing bcrypt or PyJWT touches one file.
- **Negative:** security maintenance is ours: brute-force protection, password reset, updates.
- **Negative:** a token cannot be revoked before its 24 hours are up; logout only deletes it in the browser.
- **Negative:** no social login and no MFA. Moving to an external provider means adding the missing interface first.
- **Revisit when:** users ask for social login or MFA, or the market moves to B2B (SSO).
