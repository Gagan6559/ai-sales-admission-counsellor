/**
 * tests/api.test.js
 * ------------------
 * Basic integration tests using Node's built-in fetch (Node 18+).
 * Run: node tests/api.test.js
 */

const BASE_URL = process.env.TEST_BASE_URL || "http://localhost:4000";
let SESSION_ID = null;

const results = { pass: 0, fail: 0, errors: [] };

function assert(label, condition, detail = "") {
  if (condition) {
    console.log(`  ✅ ${label}`);
    results.pass++;
  } else {
    console.error(`  ❌ ${label}${detail ? " — " + detail : ""}`);
    results.fail++;
    results.errors.push(label);
  }
}

async function request(method, path, body) {
  const res = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await res.json();
  return { status: res.status, json };
}

// ─── Tests ────────────────────────────────────────────────────

async function testHealth() {
  console.log("\n📋 [1] Health Check");
  const { status, json } = await request("GET", "/health");
  assert("Status 200", status === 200);
  assert("Service is node-gateway", json.service === "node-gateway");
  assert("Has python_ai_service field", "python_ai_service" in json);
}

async function testChatGreeting() {
  console.log("\n📋 [2] Chat — Greeting");
  const { status, json } = await request("POST", "/api/chat", {
    message: "Hi! I want to take admission in an MBA program.",
  });
  assert("Status 200", status === 200);
  assert("success=true", json.success === true);
  assert("Has sessionId", typeof json.sessionId === "string");
  assert("Has message", typeof json.message === "string" && json.message.length > 0);
  assert("Has intent", typeof json.intent === "string");
  SESSION_ID = json.sessionId;
  console.log(`     Session ID: ${SESSION_ID}`);
}

async function testChatWithContext() {
  console.log("\n📋 [3] Chat — College Query (with session)");
  const { status, json } = await request("POST", "/api/chat", {
    message: "Tell me about NMIMS MBA fees and placements.",
    sessionId: SESSION_ID,
  });
  assert("Status 200", status === 200);
  assert("success=true", json.success === true);
  assert("Response mentions NMIMS", json.message.toLowerCase().includes("nmims") || json.meta?.collegesMentioned?.includes("nmims"));
}

async function testLeadCapture() {
  console.log("\n📋 [4] Chat — Lead Capture");
  const { status, json } = await request("POST", "/api/chat", {
    message: "My name is Rahul Sharma. Please send details to rahul.sharma@gmail.com, phone 9876543210.",
    sessionId: SESSION_ID,
  });
  assert("Status 200", status === 200);
  assert("Has lead.name", json.lead?.name !== null);
}

async function testManualLeadSubmit() {
  console.log("\n📋 [5] Leads — Manual Form Submit");
  const { status, json } = await request("POST", "/api/leads", {
    name: "Priya Patel",
    email: "priya.patel@example.com",
    phone: "9123456789",
    colleges: ["nmims", "symbiosis"],
    message: "Interested in MBA Finance",
    sessionId: SESSION_ID || "test-session",
  });
  assert("Status 201", status === 201);
  assert("success=true", json.success === true);
  assert("Has id", typeof json.id === "number");
}

async function testGetLeads() {
  console.log("\n📋 [6] Leads — GET All");
  const { status, json } = await request("GET", "/api/leads?limit=5");
  assert("Status 200", status === 200);
  assert("Has leads array", Array.isArray(json.leads));
  assert("Has total count", typeof json.total === "number");
}

async function testLeadStats() {
  console.log("\n📋 [7] Leads — Stats");
  const { status, json } = await request("GET", "/api/leads/stats");
  assert("Status 200", status === 200);
  assert("Has stats.total", typeof json.stats?.total === "number");
  assert("Has stats.today", typeof json.stats?.today === "number");
}

async function testGetSession() {
  console.log("\n📋 [8] Session — GET");
  if (!SESSION_ID) { console.log("  ⏭  Skipped (no session)"); return; }
  const { status, json } = await request("GET", `/api/chat/session/${SESSION_ID}`);
  assert("Status 200", status === 200);
  assert("Has session.id", json.session?.id === SESSION_ID);
}

async function testInvalidChat() {
  console.log("\n📋 [9] Validation — Empty Message");
  const { status, json } = await request("POST", "/api/chat", { message: "" });
  assert("Status 400", status === 400);
  assert("success=false", json.success === false);
}

// ─── Runner ───────────────────────────────────────────────────

async function runAll() {
  console.log("═══════════════════════════════════════════════");
  console.log("  🧪 AI Admission Assistant — API Tests");
  console.log(`  Target: ${BASE_URL}`);
  console.log("═══════════════════════════════════════════════");

  try {
    await testHealth();
    await testChatGreeting();
    await testChatWithContext();
    await testLeadCapture();
    await testManualLeadSubmit();
    await testGetLeads();
    await testLeadStats();
    await testGetSession();
    await testInvalidChat();
  } catch (err) {
    console.error("\n💥 Test runner crashed:", err.message);
    results.fail++;
  }

  console.log("\n═══════════════════════════════════════════════");
  console.log(`  Results: ${results.pass} passed, ${results.fail} failed`);
  if (results.errors.length) {
    console.error("  Failed tests:", results.errors.join(", "));
  }
  console.log("═══════════════════════════════════════════════");

  process.exit(results.fail > 0 ? 1 : 0);
}

runAll();
