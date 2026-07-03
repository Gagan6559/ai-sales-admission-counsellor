/**
 * components/LeadProgressBar.jsx
 * --------------------------------
 * Shows real-time progress of captured lead fields.
 * Elegant indicator that appears once any lead data is known.
 */

import React from "react";

const FieldPill = ({ label, icon, filled, value }) => (
  <div
    style={{
      display: "flex",
      alignItems: "center",
      gap: "6px",
      padding: "5px 12px",
      borderRadius: "99px",
      fontSize: "12px",
      fontWeight: 500,
      letterSpacing: "0.02em",
      border: filled
        ? "1px solid rgba(212,168,67,0.5)"
        : "1px solid rgba(255,255,255,0.1)",
      background: filled
        ? "rgba(212,168,67,0.12)"
        : "rgba(255,255,255,0.04)",
      color: filled ? "var(--gold-300)" : "var(--text-muted)",
      transition: "all 0.4s var(--ease-out)",
      animation: filled ? "fadeIn 0.4s ease" : "none",
      maxWidth: "160px",
      overflow: "hidden",
      whiteSpace: "nowrap",
      textOverflow: "ellipsis",
    }}
    title={filled ? value : `${label} not yet captured`}
  >
    <span style={{ fontSize: "13px", flexShrink: 0 }}>{icon}</span>
    <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
      {filled ? value : label}
    </span>
    {filled && (
      <span style={{ color: "var(--emerald)", flexShrink: 0, fontSize: "11px" }}>✓</span>
    )}
  </div>
);

export default function LeadProgressBar({ lead }) {
  const hasAny = lead.name || lead.email || lead.phone;
  const filledCount = [lead.name, lead.email, lead.phone].filter(Boolean).length;

  if (!hasAny) return null;

  return (
    <div
      style={{
        padding: "10px 20px",
        background: "rgba(10,22,40,0.8)",
        borderBottom: "1px solid rgba(212,168,67,0.12)",
        backdropFilter: "blur(10px)",
        animation: "fadeUp 0.4s var(--ease-out)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
        {/* Progress label */}
        <div style={{ display: "flex", alignItems: "center", gap: "8px", marginRight: "4px" }}>
          <div style={{ position: "relative", width: "20px", height: "20px" }}>
            <svg viewBox="0 0 20 20" style={{ width: 20, height: 20, transform: "rotate(-90deg)" }}>
              <circle cx="10" cy="10" r="8" fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth="2.5" />
              <circle
                cx="10" cy="10" r="8" fill="none"
                stroke="var(--gold-500)" strokeWidth="2.5"
                strokeDasharray={`${(filledCount / 3) * 50.3} 50.3`}
                strokeLinecap="round"
                style={{ transition: "stroke-dasharray 0.5s var(--ease-out)" }}
              />
            </svg>
          </div>
          <span style={{ fontSize: "11px", color: "var(--text-muted)", fontWeight: 500, letterSpacing: "0.05em", textTransform: "uppercase" }}>
            Profile {filledCount}/3
          </span>
        </div>

        {/* Field pills */}
        <FieldPill label="Name"  icon="👤" filled={!!lead.name}  value={lead.name} />
        <FieldPill label="Email" icon="✉️" filled={!!lead.email} value={lead.email} />
        <FieldPill label="Phone" icon="📱" filled={!!lead.phone} value={lead.phone} />

        {/* Completion badge */}
        {filledCount === 3 && (
          <div
            style={{
              marginLeft: "auto",
              padding: "4px 12px",
              borderRadius: "99px",
              background: "rgba(16,185,129,0.15)",
              border: "1px solid rgba(16,185,129,0.4)",
              color: "var(--emerald)",
              fontSize: "11px",
              fontWeight: 600,
              letterSpacing: "0.04em",
              animation: "fadeIn 0.5s ease",
            }}
          >
            ✦ Lead Captured
          </div>
        )}
      </div>
    </div>
  );
}
