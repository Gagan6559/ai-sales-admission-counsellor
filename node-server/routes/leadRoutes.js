/**
 * routes/leadRoutes.js
 */
const express = require("express");
const router = express.Router();
const {
  createLead,
  getLeads,
  updateLeadStatus,
  getLeadStats,
  validateLead,
} = require("../controllers/leadController");

// POST /api/leads — Submit a lead (manual form)
router.post("/", validateLead, createLead);

// GET /api/leads — List all leads (add auth middleware for production)
router.get("/", getLeads);

// GET /api/leads/stats — Dashboard stats
router.get("/stats", getLeadStats);

// PATCH /api/leads/:id/status — Update status
router.patch("/:id/status", updateLeadStatus);

module.exports = router;
