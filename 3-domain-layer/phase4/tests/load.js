// Phase 1 acceptance 5 (updated with credentials) and Phase 2 NFR1 (login latency).
// k6 exits with an error if any threshold fails.
import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://nginx";
const headers = { "Content-Type": "application/json" };
const PASSWORD = "password123";

export const options = {
  scenarios: {
    // Phase 1: 100 users, 1 write per second each, 60 seconds
    edits: { executor: "constant-vus", vus: 100, duration: "60s", exec: "edits" },
    // Phase 2 NFR1: 10 users logging in once per second each, 60 seconds
    logins: { executor: "constant-vus", vus: 10, duration: "60s", exec: "logins" },
  },
  thresholds: {
    http_req_failed: ["rate==0"],                       // no errors
    "http_req_duration{scenario:edits}": ["p(95)<200"],  // Phase 1 NFR1
    "http_req_duration{name:login}": ["p(95)<200"],      // Phase 2 NFR1
  },
};

function register(prefix) {
  const email = `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2)}@example.com`;
  const res = http.post(`${BASE}/api/auth/register`, JSON.stringify({ email, password: PASSWORD }), { headers });
  check(res, { registered: (r) => r.status === 201 });
  return { email, token: res.json("token") };
}

// One account shared by the login scenario
export function setup() {
  return { loginEmail: register("load-login").email };
}

// Each virtual user has its own account and its own document, so saves never conflict
let auth = null;
let doc = null;

export function edits() {
  if (auth === null) {
    const user = register("load");
    auth = { ...headers, Authorization: `Bearer ${user.token}` };
    const res = http.post(`${BASE}/api/documents`, JSON.stringify({ title: `Load test ${__VU}` }), { headers: auth });
    check(res, { created: (r) => r.status === 201 });
    doc = res.json();
  }

  const res = http.put(
    `${BASE}/api/documents/${doc.id}`,
    JSON.stringify({ content: `iteration ${__ITER}`, version: doc.version }),
    { headers: auth },
  );
  check(res, { saved: (r) => r.status === 200 });
  if (res.status === 200) {
    doc = res.json();
  }

  sleep(1);
}

export function logins(data) {
  const res = http.post(
    `${BASE}/api/auth/login`,
    JSON.stringify({ email: data.loginEmail, password: PASSWORD }),
    { headers, tags: { name: "login" } },
  );
  check(res, { "logged in": (r) => r.status === 200 });
  sleep(1);
}
