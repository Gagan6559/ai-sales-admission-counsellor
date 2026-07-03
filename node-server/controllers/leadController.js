/**
 * controllers/leadController.js — Updated with city field
 */
const sqlite3 = require("sqlite3").verbose();
const path = require("path");
const fs = require("fs");
const { body, validationResult } = require("express-validator");
const logger = require("../utils/logger");

const DB_PATH = process.env.LEAD_DB_PATH || path.join(__dirname, "../../shared-data/leads.db");
const dbDir = path.dirname(DB_PATH);
if (!fs.existsSync(dbDir)) fs.mkdirSync(dbDir, { recursive: true });

const db = new sqlite3.Database(DB_PATH, (err) => {
  if (err) { logger.error(`[LeadDB] Failed to open: ${err.message}`); }
  else { logger.info(`[LeadDB] Connected at ${DB_PATH}`); initDB(); }
});

function initDB() {
  // Create table with all columns including city
  db.serialize(() => {
    db.run(`
      CREATE TABLE IF NOT EXISTS leads (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        name                TEXT,
        email               TEXT,
        phone               TEXT,
        city                TEXT,
        session_id          TEXT,
        intent              TEXT DEFAULT 'general',
        colleges_interested TEXT DEFAULT '[]',
        source              TEXT DEFAULT 'chat',
        status              TEXT DEFAULT 'new',
        notes               TEXT,
        created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at          DATETIME DEFAULT CURRENT_TIMESTAMP
      )
    `, (err) => {
      if (err) logger.error(`[LeadDB] CREATE TABLE error: ${err.message}`);
      else logger.info("[LeadDB] Table 'leads' ready");
    });

    // Always attempt to add city column — silently ignored if it already exists
    db.run(`ALTER TABLE leads ADD COLUMN city TEXT`, (err) => {
      if (err && !err.message.includes("duplicate column")) {
        logger.warn(`[LeadDB] ALTER city: ${err.message}`);
      }
    });

    db.run(`CREATE INDEX IF NOT EXISTS idx_email ON leads(email)`);
    db.run(`CREATE INDEX IF NOT EXISTS idx_phone ON leads(phone)`);
    db.run(`CREATE INDEX IF NOT EXISTS idx_session ON leads(session_id)`);
    db.run(`CREATE INDEX IF NOT EXISTS idx_status ON leads(status)`);
  });
}

function dbRun(sql, params = []) {
  return new Promise((resolve, reject) => {
    db.run(sql, params, function (err) {
      if (err) reject(err); else resolve({ lastID: this.lastID, changes: this.changes });
    });
  });
}
function dbGet(sql, params = []) {
  return new Promise((resolve, reject) => {
    db.get(sql, params, (err, row) => { if (err) reject(err); else resolve(row); });
  });
}
function dbAll(sql, params = []) {
  return new Promise((resolve, reject) => {
    db.all(sql, params, (err, rows) => { if (err) reject(err); else resolve(rows); });
  });
}

async function saveLead({ name, email, phone, city, sessionId, intent, collegesInterested = [], source = "chat", notes }) {
  const collegesJson = JSON.stringify(collegesInterested);

  let existing = null;
  if (email) existing = await dbGet("SELECT * FROM leads WHERE email = ?", [email]);
  if (!existing && phone) existing = await dbGet("SELECT * FROM leads WHERE phone = ?", [phone]);

  if (existing) {
    await dbRun(
      `UPDATE leads SET
        name = COALESCE(?, name), phone = COALESCE(?, phone),
        email = COALESCE(?, email), city = COALESCE(?, city),
        intent = ?, colleges_interested = ?, updated_at = CURRENT_TIMESTAMP
       WHERE id = ?`,
      [name || null, phone || null, email || null, city || null, intent, collegesJson, existing.id]
    );
    logger.info(`[LeadDB] Lead updated: id=${existing.id}`);
    return { action: "updated", id: existing.id };
  } else {
    const result = await dbRun(
      `INSERT INTO leads (name, email, phone, city, session_id, intent, colleges_interested, source, notes)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      [name || null, email || null, phone || null, city || null, sessionId || null, intent, collegesJson, source, notes || null]
    );
    logger.info(`[LeadDB] New lead: id=${result.lastID} name=${name} city=${city}`);
    return { action: "created", id: result.lastID };
  }
}

const validateLead = [
  body("name").optional().trim().isLength({ min: 2, max: 100 }),
  body("email").optional().isEmail().normalizeEmail(),
  body("phone").optional().matches(/^[6-9]\d{9}$/).withMessage("Invalid Indian phone number"),
  body("city").optional().trim().isLength({ max: 100 }),
  body("message").optional().isLength({ max: 1000 }),
];

async function createLead(req, res) {
  const errors = validationResult(req);
  if (!errors.isEmpty()) return res.status(400).json({ success: false, errors: errors.array() });

  const { name, email, phone, city, sessionId, message: notes, colleges } = req.body;
  if (!name && !email && !phone) {
    return res.status(400).json({ success: false, error: "At least one of name, email, or phone is required" });
  }

  try {
    const result = await saveLead({ name, email, phone, city, sessionId, intent: "manual_form", collegesInterested: colleges || [], source: "manual_form", notes });
    return res.status(201).json({ success: true, ...result });
  } catch (err) {
    logger.error(`[LeadDB] createLead error: ${err.message}`);
    return res.status(500).json({ success: false, error: "Failed to save lead" });
  }
}

async function getLeads(req, res) {
  try {
    const { status, city, limit = 50, offset = 0 } = req.query;
    let sql = "SELECT * FROM leads WHERE 1=1";
    const params = [];
    if (status) { sql += " AND status = ?"; params.push(status); }
    if (city) { sql += " AND city LIKE ?"; params.push(`%${city}%`); }
    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?";
    params.push(parseInt(limit), parseInt(offset));
    const leads = await dbAll(sql, params);
    const countRow = await dbGet("SELECT COUNT(*) as total FROM leads");
    return res.json({ success: true, total: countRow.total, leads });
  } catch (err) {
    return res.status(500).json({ success: false, error: "Failed to fetch leads" });
  }
}

async function updateLeadStatus(req, res) {
  const { id } = req.params;
  const { status, notes } = req.body;
  const validStatuses = ["new", "contacted", "qualified", "enrolled", "lost"];
  if (!validStatuses.includes(status)) {
    return res.status(400).json({ success: false, error: `Status must be: ${validStatuses.join(", ")}` });
  }
  try {
    await dbRun(
      "UPDATE leads SET status = ?, notes = COALESCE(?, notes), updated_at = CURRENT_TIMESTAMP WHERE id = ?",
      [status, notes || null, id]
    );
    return res.json({ success: true, message: `Lead ${id} status → '${status}'` });
  } catch (err) {
    return res.status(500).json({ success: false, error: "Failed to update" });
  }
}

async function getLeadStats(req, res) {
  try {
    const total = await dbGet("SELECT COUNT(*) as count FROM leads");
    const byStatus = await dbAll("SELECT status, COUNT(*) as count FROM leads GROUP BY status");
    const today = await dbGet("SELECT COUNT(*) as count FROM leads WHERE DATE(created_at) = DATE('now')");
    const byCity = await dbAll("SELECT city, COUNT(*) as count FROM leads WHERE city IS NOT NULL GROUP BY city ORDER BY count DESC LIMIT 10");
    const withEmail = await dbGet("SELECT COUNT(*) as count FROM leads WHERE email IS NOT NULL");
    const withPhone = await dbGet("SELECT COUNT(*) as count FROM leads WHERE phone IS NOT NULL");
    const withCity = await dbGet("SELECT COUNT(*) as count FROM leads WHERE city IS NOT NULL");

    return res.json({
      success: true,
      stats: {
        total: total.count, today: today.count,
        withEmail: withEmail.count, withPhone: withPhone.count, withCity: withCity.count,
        byStatus: byStatus.reduce((acc, r) => ({ ...acc, [r.status]: r.count }), {}),
        topCities: byCity,
      },
    });
  } catch (err) {
    return res.status(500).json({ success: false, error: "Failed to fetch stats" });
  }
}

module.exports = { saveLead, createLead, getLeads, updateLeadStatus, getLeadStats, validateLead };
