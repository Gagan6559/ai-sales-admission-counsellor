/**
 * utils/api.js
 * API client for the Node.js gateway.
 */

const BASE_URL = import.meta.env.VITE_API_URL || "/api";

export async function sendMessage({ message, sessionId, onError }) {
  try {
    // Don't send sessionId if null/undefined — it fails server validation
    const body = { message };
    if (sessionId) body.sessionId = sessionId;

    const res = await fetch(`${BASE_URL}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.message || `Server error ${res.status}`);
    }

    return await res.json();
  } catch (err) {
    onError?.(err.message);
    throw err;
  }
}

export async function submitLead(leadData) {
  const res = await fetch(`${BASE_URL}/leads`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(leadData),
  });
  return res.json();
}