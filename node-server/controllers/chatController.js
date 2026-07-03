/**
 * controllers/chatController.js
 * KEY FIX: Reads session.collegesActive and sends as colleges_in_context to Python.
 *          After response, updates collegesActive in session cache.
 */

const { v4: uuidv4 } = require("uuid");
const { body, validationResult } = require("express-validator");
const axios = require("axios");

const logger         = require("../utils/logger");
const pythonService  = require("../services/pythonService");
const cacheService   = require("../services/cacheService");
const historyService = require("../services/historyService");
const leadController = require("./leadController");

const PYTHON_BASE_URL = process.env.PYTHON_SERVICE_URL || "http://localhost:8000";

// ─── Validation ───────────────────────────────────────────────

const validateChat = [
  body("message")
    .trim()
    .notEmpty().withMessage("Message cannot be empty")
    .isLength({ max: 2000 }).withMessage("Message too long (max 2000 chars)"),
  body("sessionId")
    .optional({ nullable: true })
    .isString()
    .isLength({ max: 64 }),
];


// ─── Sanitise lead fields ─────────────────────────────────────

function sanitiseLead(raw = {}) {
  const clean = {};
  for (const key of ["name", "email", "phone", "city"]) {
    const val = raw[key];
    if (!val || val === "undefined" || val === "null") {
      clean[key] = null;
    } else {
      clean[key] = String(val).trim() || null;
    }
  }
  return clean;
}


// ─── Auto-save lead ───────────────────────────────────────────

async function tryAutoSaveLead(sessionId, intent, collegesMentioned) {
  const session = cacheService.getSession(sessionId);
  const lead    = session.lead;
  const hasMin  = lead.name && (lead.email || lead.phone);

  if (hasMin && !session.leadSaved) {
    try {
      await leadController.saveLead({
        name:               lead.name  || null,
        email:              lead.email || null,
        phone:              lead.phone || null,
        city:               lead.city  || null,
        sessionId,
        intent,
        collegesInterested: collegesMentioned || [],
        source:             "chat",
      });
      cacheService.markLeadSaved(sessionId);
      logger.info(`[Chat] Lead auto-saved — session ${sessionId}`);
    } catch (err) {
      logger.error(`[Chat] Lead save failed: ${err.message}`);
    }
  }
}


// ─── POST /api/chat  (standard JSON) ─────────────────────────

async function handleChat(req, res) {
  const errors = validationResult(req);
  if (!errors.isEmpty()) {
    return res.status(400).json({ success: false, errors: errors.array() });
  }

  const { message } = req.body;
  const sessionId   = req.body.sessionId || uuidv4();

  logger.info(`[Chat] sessionId=${sessionId} | "${message.slice(0, 80)}"`);

  try {
    const [session, history] = await Promise.all([
      Promise.resolve(cacheService.getSession(sessionId)),
      historyService.getHistory(sessionId),
    ]);

    await historyService.appendHistory(sessionId, "user", message);

    const aiResponse = await pythonService.sendChat({
      message,
      conversation_history: history.slice(-10),
      session_lead:         session.lead,
      session_id:           sessionId,
      colleges_in_context:  session.collegesActive || [],  // ← send to Python
    });

    await historyService.appendHistory(sessionId, "assistant", aiResponse.message);

    const cleanLead     = sanitiseLead(aiResponse.lead_data);
    const updatedLead   = cacheService.updateSessionLead(sessionId, cleanLead);

    // Update colleges active in this session
    const updatedColleges = cacheService.updateCollegesActive(
      sessionId,
      aiResponse.colleges_mentioned || [],
    );

    await tryAutoSaveLead(sessionId, aiResponse.intent, updatedColleges);

    return res.json({
      success:   true,
      sessionId,
      message:   aiResponse.message,
      intent:    aiResponse.intent,
      lead:      updatedLead,
      meta: {
        contextUsed:       aiResponse.context_used,
        collegesMentioned: updatedColleges,
        modelUsed:         aiResponse.model_used || "gpt-4o",
        historyLength:     history.length + 1,
      },
    });

  } catch (err) {
    logger.error(`[Chat] Error session=${sessionId}: ${err.message}`, err);
    return res.status(502).json({
      success:   false,
      sessionId,
      message:   "I'm experiencing a technical issue right now. Please try again in a moment!",
      error:     process.env.NODE_ENV === "development" ? err.message : "AI service unavailable",
    });
  }
}


// ─── POST /api/chat/stream  (SSE streaming) ───────────────────

async function handleChatStream(req, res) {
  const errors = validationResult(req);
  if (!errors.isEmpty()) {
    return res.status(400).json({ success: false, errors: errors.array() });
  }

  const { message } = req.body;
  const sessionId   = req.body.sessionId || uuidv4();

  logger.info(`[Chat/Stream] sessionId=${sessionId} | "${message.slice(0, 80)}"`);

  res.setHeader("Content-Type",      "text/event-stream");
  res.setHeader("Cache-Control",     "no-cache");
  res.setHeader("Connection",        "keep-alive");
  res.setHeader("X-Accel-Buffering", "no");
  res.flushHeaders();

  res.write(`data: ${JSON.stringify({ sessionId })}\n\n`);

  try {
    const [session, history] = await Promise.all([
      Promise.resolve(cacheService.getSession(sessionId)),
      historyService.getHistory(sessionId),
    ]);

    await historyService.appendHistory(sessionId, "user", message);

    logger.info(`[Chat/Stream] Sending colleges_in_context: [${(session.collegesActive || []).join(", ")}]`);

    const pythonResponse = await axios({
      method:       "POST",
      url:          `${PYTHON_BASE_URL}/api/v1/chat/stream`,
      data: {
        message,
        conversation_history: history.slice(-10),
        session_lead:         session.lead,
        session_id:           sessionId,
        colleges_in_context:  session.collegesActive || [],  // ← KEY: pass to Python
      },
      responseType: "stream",
      timeout:      60000,
      headers:      { "Content-Type": "application/json" },
    });

    let buffer    = "";
    let fullText  = "";
    let finalMeta = null;

    pythonResponse.data.on("data", (chunk) => {
      buffer += chunk.toString();
      const lines = buffer.split("\n");
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        try {
          const payload = JSON.parse(line.slice(6));

          if (payload.token) {
            fullText += payload.token;
            res.write(`data: ${JSON.stringify({ token: payload.token })}\n\n`);
          }

          if (payload.done && payload.meta) {
            finalMeta = payload.meta;
            res.write(`data: ${JSON.stringify({ done: true, sessionId })}\n\n`);
          }

          if (payload.error) {
            logger.error(`[Chat/Stream] Python error: ${payload.error}`);
            res.write(`data: ${JSON.stringify({ error: payload.error })}\n\n`);
          }
        } catch {
          // partial JSON — skip
        }
      }
    });

    pythonResponse.data.on("end", async () => {
      const messageText = finalMeta?.message || fullText;
      await historyService.appendHistory(sessionId, "assistant", messageText);

      if (finalMeta) {
        const cleanLead = sanitiseLead(finalMeta.lead_data || {});
        cacheService.updateSessionLead(sessionId, cleanLead);

        // Update and persist colleges for this session
        const updatedColleges = cacheService.updateCollegesActive(
          sessionId,
          finalMeta.colleges_mentioned || [],
        );

        await tryAutoSaveLead(sessionId, finalMeta.intent, updatedColleges);

        // Send updated college list to frontend for sidebar highlighting
        res.write(`data: ${JSON.stringify({
          meta: {
            ...finalMeta,
            colleges_mentioned: updatedColleges,
          }
        })}\n\n`);
      }

      res.end();
    });

    pythonResponse.data.on("error", (err) => {
      logger.error(`[Chat/Stream] Pipe error: ${err.message}`);
      res.write(`data: ${JSON.stringify({ error: "Stream connection lost" })}\n\n`);
      res.end();
    });

    req.on("close", () => {
      logger.info(`[Chat/Stream] Client disconnected: ${sessionId}`);
      pythonResponse.data.destroy();
    });

  } catch (err) {
    logger.error(`[Chat/Stream] Fatal: ${err.message}`, err);
    res.write(`data: ${JSON.stringify({ error: "Failed to connect to AI service" })}\n\n`);
    res.end();
  }
}


// ─── GET /api/chat/session/:sessionId ────────────────────────

async function getSession(req, res) {
  const { sessionId } = req.params;
  const session       = cacheService.getSession(sessionId);
  const history       = await historyService.getHistory(sessionId);

  return res.json({
    success: true,
    session: {
      id:              session.id,
      lead:            session.lead,
      leadSaved:       session.leadSaved,
      collegesActive:  session.collegesActive,
      historyLength:   history.length,
      createdAt:       session.createdAt,
      lastActive:      session.lastActive,
    },
  });
}


// ─── DELETE /api/chat/session/:sessionId ─────────────────────

async function clearSession(req, res) {
  const { sessionId } = req.params;
  cacheService.deleteSession(sessionId);
  await historyService.clearHistory(sessionId);
  return res.json({ success: true, message: "Session cleared" });
}


module.exports = {
  handleChat,
  handleChatStream,
  validateChat,
  getSession,
  clearSession,
};
