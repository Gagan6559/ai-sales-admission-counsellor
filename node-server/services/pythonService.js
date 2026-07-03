/**
 * services/pythonService.js
 * --------------------------
 * HTTP client for the Python AI service.
 * Handles retries, timeouts, and error normalisation.
 */

const axios = require("axios");
const logger = require("../utils/logger");

const PYTHON_BASE_URL = process.env.PYTHON_SERVICE_URL || "http://localhost:8000";
const TIMEOUT_MS = parseInt(process.env.PYTHON_TIMEOUT_MS || "30000");
const MAX_RETRIES = parseInt(process.env.PYTHON_MAX_RETRIES || "2");

const pythonClient = axios.create({
  baseURL: PYTHON_BASE_URL,
  timeout: TIMEOUT_MS,
  headers: {
    "Content-Type": "application/json",
    "X-Service": "node-gateway",
  },
});

// ─── Request / Response Interceptors ─────────────────────────

pythonClient.interceptors.request.use((config) => {
  logger.debug(`[PythonService] → ${config.method?.toUpperCase()} ${config.url}`);
  return config;
});

pythonClient.interceptors.response.use(
  (response) => {
    logger.debug(`[PythonService] ← ${response.status} ${response.config.url}`);
    return response;
  },
  (error) => {
    const status = error.response?.status;
    const url = error.config?.url;
    logger.error(`[PythonService] Error ${status || "TIMEOUT"} on ${url}: ${error.message}`);
    return Promise.reject(error);
  }
);


// ─── Retry Helper ─────────────────────────────────────────────

async function withRetry(fn, retries = MAX_RETRIES) {
  for (let attempt = 1; attempt <= retries + 1; attempt++) {
    try {
      return await fn();
    } catch (err) {
      const isLast = attempt === retries + 1;
      if (isLast) throw err;

      const delay = attempt * 1000;
      logger.warn(`[PythonService] Retry ${attempt}/${retries} in ${delay}ms…`);
      await new Promise((r) => setTimeout(r, delay));
    }
  }
}


// ─── API Methods ──────────────────────────────────────────────

/**
 * Send a chat message to the Python RAG service.
 * @param {object} payload - { message, conversation_history, session_lead, session_id }
 * @returns {object} - { message, lead_data, colleges_mentioned, intent, context_used }
 */
async function sendChat(payload) {
  return withRetry(async () => {
    const response = await pythonClient.post("/api/v1/chat", payload);
    return response.data;
  });
}

/**
 * Health check against the Python service.
 */
async function checkHealth() {
  try {
    const response = await pythonClient.get("/api/v1/health", { timeout: 5000 });
    return { healthy: true, data: response.data };
  } catch (err) {
    return { healthy: false, error: err.message };
  }
}

module.exports = { sendChat, checkHealth };
