/**
 * app.js
 * -------
 * Express application setup: middleware, routes, error handling.
 */

const express = require("express");
const cors = require("cors");
const helmet = require("helmet");
const morgan = require("morgan");
const compression = require("compression");
const rateLimit = require("express-rate-limit");

const logger = require("./utils/logger");
const chatRoutes = require("./routes/chatRoutes");
const leadRoutes = require("./routes/leadRoutes");
const { checkHealth } = require("./services/pythonService");
const { getCacheStats } = require("./services/cacheService");
const { processQueue } = require("./services/queueService");
const { sendChat } = require("./services/pythonService");

const app = express();

// ─── Security & Compression ───────────────────────────────────
app.use(helmet());
app.use(compression());

// ─── CORS ─────────────────────────────────────────────────────
const allowedOrigins = (process.env.ALLOWED_ORIGINS || "http://localhost:3000").split(",");
app.use(cors({
  origin: (origin, callback) => {
    if (!origin || allowedOrigins.includes(origin) || allowedOrigins.includes("*")) {
      callback(null, true);
    } else {
      callback(new Error(`CORS policy does not allow origin: ${origin}`));
    }
  },
  credentials: true,
}));

// ─── Body Parsing ─────────────────────────────────────────────
app.use(express.json({ limit: "1mb" }));
app.use(express.urlencoded({ extended: true }));

// ─── Request Logging ──────────────────────────────────────────
app.use(morgan("dev", {
  stream: { write: (msg) => logger.http(msg.trim()) },
}));

// ─── Rate Limiting ────────────────────────────────────────────
const chatLimiter = rateLimit({
  windowMs: 60 * 1000,       // 1 minute
  max: parseInt(process.env.CHAT_RATE_LIMIT || "30"),
  message: { success: false, error: "Too many messages. Please slow down." },
  standardHeaders: true,
  legacyHeaders: false,
});

const apiLimiter = rateLimit({
  windowMs: 15 * 60 * 1000,  // 15 minutes
  max: 200,
  message: { success: false, error: "Too many requests." },
});

processQueue(async (payload) => {
  return sendChat(payload);      // still hits Python over HTTP
});

app.use("/api/", apiLimiter);
app.use("/api/chat", chatLimiter);

// ─── Routes ───────────────────────────────────────────────────
app.use("/api/chat", chatRoutes);
app.use("/api/leads", leadRoutes);

// ─── Health Check ─────────────────────────────────────────────
app.get("/health", async (req, res) => {
  const pythonHealth = await checkHealth();
  const cacheStats = getCacheStats();

  res.json({
    status: "ok",
    service: "node-gateway",
    timestamp: new Date().toISOString(),
    python_ai_service: pythonHealth,
    cache: cacheStats,
  });
});

// ─── 404 Handler ──────────────────────────────────────────────
app.use((req, res) => {
  res.status(404).json({ success: false, error: `Route not found: ${req.method} ${req.path}` });
});

// ─── Global Error Handler ─────────────────────────────────────
app.use((err, req, res, next) => {
  logger.error(`Unhandled error: ${err.message}`, err);
  res.status(err.status || 500).json({
    success: false,
    error: process.env.NODE_ENV === "production" ? "Internal server error" : err.message,
  });
});

module.exports = app;
