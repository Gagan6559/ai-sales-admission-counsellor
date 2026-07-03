/**
 * components/QuickReplies.jsx
 * --------------------------------
 * Animated suggestion chips that update based on conversation intent.
 */

import React from "react";

export default function QuickReplies({ replies, onSelect, disabled }) {
  if (!replies || replies.length === 0) return null;

  return (
    <div
      style={{
        display: "flex",
        flexWrap: "wrap",
        gap: "7px",
        padding: "6px 20px 10px",
      }}
    >
      {replies.map((reply, i) => (
        <button
          key={reply}
          onClick={() => !disabled && onSelect(reply)}
          disabled={disabled}
          style={{
            padding: "7px 14px",
            borderRadius: "99px",
            border: "1px solid rgba(212,168,67,0.25)",
            background: "rgba(212,168,67,0.07)",
            color: disabled ? "var(--text-muted)" : "var(--gold-300)",
            fontSize: "12.5px",
            fontWeight: 500,
            cursor: disabled ? "not-allowed" : "pointer",
            fontFamily: "var(--font-body)",
            letterSpacing: "0.01em",
            transition: "all 0.2s ease",
            opacity: disabled ? 0.5 : 1,
            animation: `fadeUp 0.3s var(--ease-out) ${i * 50}ms both`,
            whiteSpace: "nowrap",
          }}
          onMouseEnter={(e) => {
            if (!disabled) {
              e.target.style.background = "rgba(212,168,67,0.15)";
              e.target.style.borderColor = "rgba(212,168,67,0.5)";
              e.target.style.transform = "translateY(-1px)";
              e.target.style.boxShadow = "0 4px 12px rgba(212,168,67,0.15)";
            }
          }}
          onMouseLeave={(e) => {
            e.target.style.background = "rgba(212,168,67,0.07)";
            e.target.style.borderColor = "rgba(212,168,67,0.25)";
            e.target.style.transform = "translateY(0)";
            e.target.style.boxShadow = "none";
          }}
        >
          {reply}
        </button>
      ))}
    </div>
  );
}
