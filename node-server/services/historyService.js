/**
 * services/historyService.js
 * ---------------------------
 * Redis-backed conversation history store.
 * FIXED: Single Redis instance created once at module load.
 *        Prevents MaxListenersExceededWarning from multiple client creations.
 */

const Redis  = require("ioredis");
const logger = require("../utils/logger");

const REDIS_URL = process.env.REDIS_URL || "redis://127.0.0.1:6379";
const TTL       = 60 * 60 * 2;   // 2 hours
const MAX_TURNS = 20;

// ── Single global instance — created once when module loads ───
const redis = new Redis(REDIS_URL, {
  retryStrategy:    (times) => Math.min(times * 200, 3000),
  lazyConnect:      false,
  enableReadyCheck: true,
  maxRetriesPerRequest: 3,
});

// Raise listener limit to avoid the MaxListeners warning
redis.setMaxListeners(20);

redis.on("connect", () => logger.info("[Redis/History] Connected"));
redis.on("ready",   () => logger.info("[Redis/History] Ready"));
redis.on("error",   (err) => logger.error(`[Redis/History] Error: ${err.message}`));
redis.on("close",   () => logger.warn("[Redis/History] Connection closed"));

// ─────────────────────────────────────────────────────────────

function historyKey(sessionId) {
  return `chat:history:${sessionId}`;
}

/**
 * Get full conversation history for a session.
 * Returns [] if session not found or Redis unavailable.
 */
async function getHistory(sessionId) {
  try {
    const raw = await redis.get(historyKey(sessionId));
    return raw ? JSON.parse(raw) : [];
  } catch (err) {
    logger.error(`[History] getHistory error: ${err.message}`);
    return [];
  }
}

/**
 * Append one turn and refresh TTL.
 * Automatically trims to MAX_TURNS.
 */
async function appendHistory(sessionId, role, content) {
  try {
    const history = await getHistory(sessionId);
    history.push({ role, content, ts: Date.now() });
    const trimmed = history.slice(-MAX_TURNS);
    await redis.setex(historyKey(sessionId), TTL, JSON.stringify(trimmed));
    return trimmed;
  } catch (err) {
    logger.error(`[History] appendHistory error: ${err.message}`);
    return [];
  }
}

/**
 * Delete a session's history (on explicit reset).
 */
async function clearHistory(sessionId) {
  try {
    await redis.del(historyKey(sessionId));
    logger.info(`[History] Cleared: ${sessionId}`);
  } catch (err) {
    logger.error(`[History] clearHistory error: ${err.message}`);
  }
}

module.exports = { getHistory, appendHistory, clearHistory };
