/**
 * services/cacheService.js
 * -------------------------
 * KEY FIX: Session now tracks collegesActive (all colleges mentioned so far).
 *          updateCollegesActive() merges new colleges into the running list.
 *          This list is sent to Python on every request as colleges_in_context.
 */

const NodeCache = require("node-cache");
const logger    = require("../utils/logger");

const sessionCache  = new NodeCache({ stdTTL: 1800, checkperiod: 300 });
const responseCache = new NodeCache({ stdTTL: 600,  checkperiod: 120 });


// ─── Session management ───────────────────────────────────────

function getSession(sessionId) {
  let session = sessionCache.get(sessionId);
  if (!session) {
    session = {
      id:              sessionId,
      lead:            { name: null, email: null, phone: null, city: null },
      leadSaved:       false,
      collegesActive:  [],   // ← running list of all colleges discussed in this session
      createdAt:       new Date().toISOString(),
      lastActive:      new Date().toISOString(),
    };
    sessionCache.set(sessionId, session);
    logger.info(`[Cache] New session: ${sessionId}`);
  }
  return session;
}

function saveSession(sessionId, session) {
  session.lastActive = new Date().toISOString();
  sessionCache.set(sessionId, session);
}

/**
 * Merge new colleges into the session's running collegesActive list.
 * Deduplicates automatically. Returns the updated list.
 */
function updateCollegesActive(sessionId, newColleges = []) {
  if (!newColleges || newColleges.length === 0) return getSession(sessionId).collegesActive;
  const session = getSession(sessionId);
  const merged  = [...new Set([...session.collegesActive, ...newColleges])];
  session.collegesActive = merged;
  saveSession(sessionId, session);
  logger.info(`[Cache] Colleges updated for ${sessionId}: [${merged.join(", ")}]`);
  return merged;
}

/**
 * Merge new lead fields into the session.
 * Only updates fields that were previously null.
 */
function updateSessionLead(sessionId, newLeadData = {}) {
  const session = getSession(sessionId);
  let updated   = false;
  for (const field of ["name", "email", "phone", "city"]) {
    if (newLeadData[field] && !session.lead[field]) {
      session.lead[field] = newLeadData[field];
      updated = true;
      logger.info(`[Cache] Lead field — ${field}: ${newLeadData[field]} (${sessionId})`);
    }
  }
  if (updated) saveSession(sessionId, session);
  return session.lead;
}

function addToHistory(sessionId, role, content) {
  const session = getSession(sessionId);
  if (!session.history) session.history = [];
  session.history.push({ role, content });
  if (session.history.length > 20) session.history = session.history.slice(-20);
  saveSession(sessionId, session);
}

function markLeadSaved(sessionId) {
  const session    = getSession(sessionId);
  session.leadSaved = true;
  saveSession(sessionId, session);
}

function deleteSession(sessionId) {
  sessionCache.del(sessionId);
  logger.info(`[Cache] Session deleted: ${sessionId}`);
}


// ─── Response cache ───────────────────────────────────────────

function getCachedResponse(key)        { return responseCache.get(key) || null; }
function setCachedResponse(key, value) { responseCache.set(key, value); }

function getCacheStats() {
  return {
    sessions:  sessionCache.getStats(),
    responses: responseCache.getStats(),
  };
}


module.exports = {
  getSession,
  saveSession,
  updateSessionLead,
  updateCollegesActive,
  addToHistory,
  markLeadSaved,
  deleteSession,
  getCachedResponse,
  setCachedResponse,
  getCacheStats,
};
