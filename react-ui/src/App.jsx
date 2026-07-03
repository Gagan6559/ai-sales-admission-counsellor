/**
 * App.jsx
 * --------
 * Root component. Shows LeadGate first — user must submit name/email/phone.
 * After successful submission, unlocks the full AI chat interface.
 */

import React, { useState, useEffect } from "react";
import { useChat } from "./hooks/useChat";
import LeadGate from "./components/LeadGate";
import CollegeSidebar from "./components/CollegeSidebar";
import ChatWindow from "./components/ChatWindow";

// Session persistence — so refreshing doesn't re-show the gate
const STORAGE_KEY = "aria_gate_cleared";

function getStoredLead() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}
function storeLead(lead) {
  try { sessionStorage.setItem(STORAGE_KEY, JSON.stringify(lead)); } catch {}
}

// ─── Header ───────────────────────────────────────────────────
function Header({ lead, sessionId }) {
  return (
    <header
      style={{
        height: "60px",
        flexShrink: 0,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: "0 24px",
        background: "rgba(5,12,26,0.95)",
        borderBottom: "1px solid rgba(212,168,67,0.15)",
        backdropFilter: "blur(20px)",
        zIndex: 10,
        position: "relative",
      }}
    >
      {/* Brand */}
      <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
        <div style={{
          width: "36px", height: "36px", borderRadius: "10px",
          background: "linear-gradient(135deg, var(--gold-500), #8b6914)",
          display: "flex", alignItems: "center", justifyContent: "center",
          fontSize: "18px", boxShadow: "var(--glow-gold)",
        }}>
          🎓
        </div>
        <div>
          <div style={{
            fontFamily: "var(--font-display)",
            fontSize: "18px", fontWeight: 700,
            color: "var(--text-primary)", letterSpacing: "-0.02em", lineHeight: 1,
          }}>
            EduPath{" "}
            <span style={{
              background: "linear-gradient(90deg, var(--gold-500), var(--gold-300))",
              WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent",
            }}>AI</span>
          </div>
          <div style={{ fontSize: "10.5px", color: "var(--text-muted)", letterSpacing: "0.05em", textTransform: "uppercase" }}>
            Admission Counsellor
          </div>
        </div>
      </div>

      {/* Centre — college icons */}
      <div style={{
        position: "absolute", left: "50%", transform: "translateX(-50%)",
        display: "flex", alignItems: "center", gap: "6px",
      }}>
        {["🏛️", "🔬", "🌍", "💼", "🏥", "🏫"].map((icon, i) => (
          <div key={i}
            title={["Amity", "Manipal", "Symbiosis", "NMIMS", "DPU", "LPU"][i]}
            style={{
              width: "28px", height: "28px", borderRadius: "8px",
              background: "rgba(255,255,255,0.05)",
              border: "1px solid rgba(255,255,255,0.08)",
              display: "flex", alignItems: "center", justifyContent: "center",
              fontSize: "14px", transition: "all 0.2s ease",
            }}
            onMouseEnter={e => {
              e.currentTarget.style.background = "rgba(212,168,67,0.15)";
              e.currentTarget.style.transform = "translateY(-2px)";
            }}
            onMouseLeave={e => {
              e.currentTarget.style.background = "rgba(255,255,255,0.05)";
              e.currentTarget.style.transform = "translateY(0)";
            }}
          >{icon}</div>
        ))}
      </div>

      {/* Right — user + status */}
      <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
        {/* User pill */}
        {lead?.name && (
          <div style={{
            display: "flex", alignItems: "center", gap: "7px",
            padding: "4px 12px 4px 6px",
            borderRadius: "99px",
            background: "rgba(212,168,67,0.1)",
            border: "1px solid rgba(212,168,67,0.25)",
            animation: "fadeIn 0.4s ease",
          }}>
            <div style={{
              width: "22px", height: "22px", borderRadius: "50%",
              background: "linear-gradient(135deg, var(--gold-500), #8b6914)",
              display: "flex", alignItems: "center", justifyContent: "center",
              fontSize: "11px", color: "#0a1628", fontWeight: 700,
            }}>
              {lead.name.charAt(0).toUpperCase()}
            </div>
            <span style={{ fontSize: "12px", color: "var(--gold-300)", fontWeight: 500 }}>
              {lead.name.split(" ")[0]}
            </span>
          </div>
        )}

        {/* Live dot */}
        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <div style={{ position: "relative", width: "8px", height: "8px" }}>
            <div style={{
              position: "absolute", inset: 0, borderRadius: "50%",
              background: "var(--emerald)",
              animation: "pulse-ring 1.5s ease-out infinite",
            }} />
            <div style={{
              position: "relative", width: "8px", height: "8px",
              borderRadius: "50%", background: "var(--emerald)",
            }} />
          </div>
          <span style={{ fontSize: "11px", color: "var(--emerald)", fontWeight: 500 }}>
            Aria Online
          </span>
        </div>
      </div>
    </header>
  );
}

// ─── Mobile college bar ────────────────────────────────────────
function MobileCollegeBar({ onAskAbout }) {
  const colleges = [
    { id: "amity", icon: "🏛️", name: "Amity" },
    { id: "manipal", icon: "🔬", name: "Manipal" },
    { id: "symbiosis", icon: "🌍", name: "Symbiosis" },
    { id: "nmims", icon: "💼", name: "NMIMS" },
    { id: "dpu", icon: "🏥", name: "DPU" },
    { id: "lpu", icon: "🏫", name: "LPU" },
  ];
  return (
    <div style={{
      display: "flex", gap: "8px", padding: "10px 16px",
      overflowX: "auto", borderBottom: "1px solid rgba(255,255,255,0.06)",
      background: "rgba(5,12,26,0.6)", flexShrink: 0,
    }}>
      {colleges.map(c => (
        <button key={c.id}
          onClick={() => onAskAbout(`Tell me about ${c.name} online programs — fees and courses.`)}
          style={{
            display: "flex", flexDirection: "column", alignItems: "center", gap: "3px",
            padding: "8px 12px", borderRadius: "10px",
            border: "1px solid rgba(255,255,255,0.08)",
            background: "rgba(255,255,255,0.03)",
            color: "var(--text-secondary)", cursor: "pointer",
            fontFamily: "var(--font-body)", fontSize: "11px",
            whiteSpace: "nowrap", flexShrink: 0, transition: "all 0.2s ease",
          }}
          onMouseEnter={e => { e.currentTarget.style.background = "rgba(212,168,67,0.1)"; e.currentTarget.style.color = "var(--gold-300)"; }}
          onMouseLeave={e => { e.currentTarget.style.background = "rgba(255,255,255,0.03)"; e.currentTarget.style.color = "var(--text-secondary)"; }}
        >
          <span style={{ fontSize: "18px" }}>{c.icon}</span>
          <span>{c.name}</span>
        </button>
      ))}
    </div>
  );
}

// ─── Root App ─────────────────────────────────────────────────
export default function App() {
  const [gateCleared, setGateCleared] = useState(() => !!getStoredLead());
  const [gateLead, setGateLead] = useState(() => getStoredLead());
  const [isMobile, setIsMobile] = useState(window.innerWidth < 768);
  const chat = useChat();

  useEffect(() => {
    const handler = () => setIsMobile(window.innerWidth < 768);
    window.addEventListener("resize", handler);
    return () => window.removeEventListener("resize", handler);
  }, []);

  // When gate is cleared, seed the chat session with the lead data
  const handleUnlock = (leadData) => {
    storeLead(leadData);
    setGateLead(leadData);
    setGateCleared(true);
    // Pre-fill chat session lead so Aria doesn't re-ask for name
    chat.seedLead(leadData);
  };

  // Show gate if not cleared
  if (!gateCleared) {
    return <LeadGate onUnlock={handleUnlock} />;
  }

  return (
    <div style={{
      height: "100vh", width: "100vw",
      display: "flex", flexDirection: "column",
      background: "var(--navy-950)", overflow: "hidden",
    }}>
      <Header lead={gateLead} sessionId={chat.sessionId} />

      <div style={{ flex: 1, display: "flex", overflow: "hidden" }}>
        {!isMobile && (
          <CollegeSidebar
            activeColleges={chat.collegesActive}
            onAskAbout={chat.send}
          />
        )}

        <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" }}>
          {isMobile && <MobileCollegeBar onAskAbout={chat.send} />}
          <ChatWindow
            messages={chat.messages}
            isTyping={chat.isTyping}
            input={chat.input}
            setInput={chat.setInput}
            onSend={chat.send}
            quickReplies={chat.quickReplies}
            lead={chat.lead}
            onReset={chat.reset}
            error={chat.error}
          />
        </div>
      </div>
    </div>
  );
}