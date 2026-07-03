/**
 * components/CollegeSidebar.jsx
 * --------------------------------
 * Left sidebar showing all 6 partner colleges.
 * Active colleges (mentioned in last AI response) glow.
 */

import React, { useState } from "react";

const COLLEGES = [
  {
    id: "amity",
    name: "Amity University",
    tag: "NAAC A+",
    icon: "🏛️",
    location: "Noida + 9 campuses",
    topCourse: "MBA, BBA, ...",
    color: "#e85d26",
    established: 2005,
  },
  {
    id: "manipal",
    name: "Manipal",
    tag: "Institute of Eminence",
    icon: "🔬",
    location: "Manipal, Karnataka",
    topCourse: "MBA, BBA, ...",
    color: "#2563eb",
    established: 1953,
  },
  {
    id: "symbiosis",
    name: "Symbiosis (SIU)",
    tag: "NAAC A",
    icon: "🌍",
    location: "Pune + 6 campuses",
    topCourse: "PGDM, ...",
    color: "#7c3aed",
    established: 2002,
  },
  {
    id: "nmims",
    name: "NMIMS",
    tag: "AACSB Accredited",
    icon: "💼",
    location: "Mumbai + 7 campuses",
    topCourse: "MBA, BBA, ...",
    color: "#0891b2",
    established: 1981,
  },
  {
    id: "dpu",
    name: "DPU Pune",
    tag: "NAAC A+",
    icon: "🏥",
    location: "Pimpri, Pune",
    topCourse: "MBA, BBA, ...",
    color: "#059669",
    established: 2003,
  },
  {
    id: "lpu",
    name: "LPU",
    tag: "India's Largest Campus",
    icon: "🏫",
    location: "Phagwara, Punjab",
    topCourse: "MBA, BBA, ...",
    color: "#d97706",
    established: 2005,
  },
];

function CollegeCard({ college, isActive, onClick }) {
  const [hovered, setHovered] = useState(false);
  const highlight = isActive || hovered;

  return (
    <div
      onClick={() => onClick(college)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        padding: "12px 14px",
        borderRadius: "var(--radius-md)",
        border: isActive
          ? `1px solid ${college.color}60`
          : "1px solid rgba(255,255,255,0.06)",
        background: isActive
          ? `linear-gradient(135deg, ${college.color}18, rgba(10,22,40,0.8))`
          : hovered
          ? "rgba(255,255,255,0.04)"
          : "rgba(255,255,255,0.02)",
        cursor: "pointer",
        transition: "all 0.3s var(--ease-out)",
        position: "relative",
        overflow: "hidden",
        boxShadow: isActive ? `0 0 20px ${college.color}25` : "none",
        animation: isActive ? "glow-pulse 2s ease-in-out infinite" : "none",
      }}
    >
      {/* Active pulse dot */}
      {isActive && (
        <div
          style={{
            position: "absolute",
            top: "10px",
            right: "10px",
            width: "7px",
            height: "7px",
            borderRadius: "50%",
            background: college.color,
            boxShadow: `0 0 6px ${college.color}`,
          }}
        />
      )}

      <div style={{ display: "flex", alignItems: "flex-start", gap: "10px" }}>
        <div
          style={{
            fontSize: "22px",
            lineHeight: 1,
            padding: "6px",
            borderRadius: "8px",
            background: `${college.color}18`,
            flexShrink: 0,
          }}
        >
          {college.icon}
        </div>
        <div style={{ minWidth: 0 }}>
          <div
            style={{
              fontSize: "13px",
              fontWeight: 600,
              color: highlight ? "var(--text-primary)" : "var(--text-secondary)",
              transition: "color 0.3s",
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
          >
            {college.name}
          </div>
          <div
            style={{
              fontSize: "11px",
              color: highlight ? college.color : "var(--text-muted)",
              fontWeight: 500,
              marginTop: "2px",
              transition: "color 0.3s",
            }}
          >
            {college.tag}
          </div>
          <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "4px" }}>
            {college.topCourse}
          </div>
        </div>
      </div>
    </div>
  );
}

export default function CollegeSidebar({ activeColleges = [], onAskAbout }) {
  return (
    <aside
      style={{
        width: "220px",
        flexShrink: 0,
        display: "flex",
        flexDirection: "column",
        background: "rgba(5,12,26,0.6)",
        borderRight: "1px solid rgba(255,255,255,0.06)",
        overflow: "hidden",
      }}
    >
      {/* Header */}
      <div
        style={{
          padding: "20px 16px 14px",
          borderBottom: "1px solid rgba(255,255,255,0.06)",
        }}
      >
        <div
          style={{
            fontSize: "10px",
            fontWeight: 700,
            letterSpacing: "0.1em",
            textTransform: "uppercase",
            color: "var(--gold-500)",
            marginBottom: "4px",
          }}
        >
          Partner Colleges
        </div>
        <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
          Click to ask about any college
        </div>
      </div>

      {/* College Cards */}
      <div
        style={{
          flex: 1,
          overflowY: "auto",
          padding: "12px 12px",
          display: "flex",
          flexDirection: "column",
          gap: "8px",
        }}
      >
        {COLLEGES.map((college, i) => (
          <div
            key={college.id}
            style={{
              animation: `fadeUp 0.4s var(--ease-out) ${i * 60}ms both`,
            }}
          >
            <CollegeCard
              college={college}
              isActive={activeColleges.some(
                (a) => a && college.id.toLowerCase().includes(a.toLowerCase())
              )}
              onClick={(c) => onAskAbout(`Tell me more about ${c.name} — fees, courses, and placements.`)}
            />
          </div>
        ))}
      </div>

      {/* Footer CTA */}
      <div
        style={{
          padding: "14px 12px",
          borderTop: "1px solid rgba(255,255,255,0.06)",
        }}
      >
        <button
          onClick={() => onAskAbout("Can you compare all 6 colleges for MBA?")}
          style={{
            width: "100%",
            padding: "10px",
            borderRadius: "var(--radius-sm)",
            background: "linear-gradient(135deg, rgba(212,168,67,0.2), rgba(212,168,67,0.08))",
            border: "1px solid rgba(212,168,67,0.3)",
            color: "var(--gold-300)",
            fontSize: "12px",
            fontWeight: 600,
            cursor: "pointer",
            fontFamily: "var(--font-body)",
            letterSpacing: "0.02em",
            transition: "all 0.2s ease",
          }}
          onMouseEnter={(e) => {
            e.target.style.background = "linear-gradient(135deg, rgba(212,168,67,0.3), rgba(212,168,67,0.12))";
            e.target.style.boxShadow = "var(--glow-gold)";
          }}
          onMouseLeave={(e) => {
            e.target.style.background = "linear-gradient(135deg, rgba(212,168,67,0.2), rgba(212,168,67,0.08))";
            e.target.style.boxShadow = "none";
          }}
        >
          ✦ Compare All Colleges
        </button>
      </div>
    </aside>
  );
}
