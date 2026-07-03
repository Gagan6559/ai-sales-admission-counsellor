/**
 * server.js
 * ----------
 * HTTP server entry point. Starts Express and logs startup info.
 */

require("dotenv").config({ path: require("path").join(__dirname, "../.env") });

const app = require("./app");
const logger = require("./utils/logger");

const PORT = parseInt(process.env.NODE_PORT || "4000");
const HOST = process.env.NODE_HOST || "0.0.0.0";

const server = app.listen(PORT, HOST, () => {
  logger.info("═══════════════════════════════════════════════════");
  logger.info("  🎓 AI Admission Assistant – Node.js Gateway");
  logger.info("═══════════════════════════════════════════════════");
  logger.info(`  Server  : http://${HOST === "0.0.0.0" ? "localhost" : HOST}:${PORT}`);
  logger.info(`  Health  : http://localhost:${PORT}/health`);
  logger.info(`  Chat    : POST http://localhost:${PORT}/api/chat`);
  logger.info(`  Leads   : GET  http://localhost:${PORT}/api/leads`);
  logger.info(`  Env     : ${process.env.NODE_ENV || "development"}`);
  logger.info("═══════════════════════════════════════════════════");
});

// Graceful shutdown
process.on("SIGTERM", () => {
  logger.info("SIGTERM received – shutting down gracefully…");
  server.close(() => {
    logger.info("Server closed.");
    process.exit(0);
  });
});

process.on("SIGINT", () => {
  logger.info("SIGINT received – shutting down gracefully…");
  server.close(() => process.exit(0));
});

process.on("unhandledRejection", (reason, promise) => {
  logger.error(`Unhandled rejection at ${promise}: ${reason}`);
});


module.exports = server;
