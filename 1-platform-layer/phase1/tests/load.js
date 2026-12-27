// Acceptance 5 (NFR1, NFR2): 100 virtual users, 1 write per second each, for 60 seconds.
// k6 exits with an error if any threshold fails.
import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://nginx";
const headers = { "Content-Type": "application/json" };

export const options = {
  vus: 100,
  duration: "60s",
  thresholds: {
    http_req_failed: ["rate==0"],       // no errors
    http_req_duration: ["p(95)<200"],   // p95 under 200 ms
  },
};

// Each virtual user writes to its own document, so saves never conflict
let doc = null;

export default function () {
  if (doc === null) {
    const res = http.post(`${BASE}/api/documents`, JSON.stringify({ title: `Load test ${__VU}` }), { headers });
    check(res, { created: (r) => r.status === 201 });
    doc = res.json();
  }

  const res = http.put(
    `${BASE}/api/documents/${doc.id}`,
    JSON.stringify({ content: `iteration ${__ITER}`, version: doc.version }),
    { headers },
  );
  check(res, { saved: (r) => r.status === 200 });
  if (res.status === 200) {
    doc = res.json();
  }

  sleep(1);
}
