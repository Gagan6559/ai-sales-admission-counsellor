/**
 * routes/chatRoutes.js
 */
const express = require("express");
const router  = express.Router();

const {
  handleChat,
  handleChatStream,
  validateChat,
  getSession,
  clearSession,
} = require("../controllers/chatController");

// POST /api/chat          — standard JSON response
router.post("/", validateChat, handleChat);

// POST /api/chat/stream   — SSE streaming response
router.post("/stream", validateChat, handleChatStream);

// GET  /api/chat/session/:sessionId
router.get("/session/:sessionId", getSession);

// DELETE /api/chat/session/:sessionId
router.delete("/session/:sessionId", clearSession);

module.exports = router;
