# ADR 0004 — B2C market hypothesis and a 99.5% availability target

- **Status:** Accepted
- **Phase:** 2
- **Related:** [0005](0005-custom-jwt-auth.md), [0003](0003-observability.md), [0009](0009-document-aggregate-and-permissions.md)

## Context

Phase 2 required choosing a market before choosing auth, monitoring and an SLA, because each market
implies different needs. There was no real customer yet; this is a hypothesis.

## Decision

- **B2C:** individual users, self sign-up, free or low price.
- **Not optimizing for:** SSO or SAML, directory sync, compliance audits, contractual SLAs.
- **Availability target: 99.5%.** The architecture computes to **99.75%**
  (app 99.9% × DB 99.95% × real-time 99.9%), or **99.65%** counting Redis as its own factor.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| B2B (teams, companies) | Higher revenue per customer, but needs SSO, admin roles and ~99.9%, which this architecture does not reach |
| B2G (government) | Strictest compliance and ~99.95%+; far beyond a one-developer project |

## Consequences

- **Positive:** it justifies cheap, self-built choices: custom JWT instead of Auth0
  ([0005](0005-custom-jwt-auth.md)), self-hosted monitoring ([0003](0003-observability.md)), and
  three simple access levels ([0009](0009-document-aggregate-and-permissions.md)).
- **Positive:** the target is met with margin, with no new infrastructure.
- **Negative:** moving to B2B later touches auth (SSO), permissions (admin level) and availability
  (removing single points of failure) at once.
- **Revisit when:** we decide to sell to companies, or a component's availability changes.
