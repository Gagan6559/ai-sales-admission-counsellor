/**
 * components/MessageBubble.jsx
 * --------------------------------
 * Clean streaming display — no JSON detection needed anymore.
 * Streaming now receives plain text tokens directly.
 */

import React, { memo } from "react";
import ReactMarkdown from "react-markdown";

const ARIA_AVATAR = (
  <div style={{
    width: "34px", height: "34px", borderRadius: "50%",
    background: "linear-gradient(135deg, var(--gold-500), #b8860b)",
    display: "flex", alignItems: "center", justifyContent: "center",
    fontSize: "16px", flexShrink: 0,
    boxShadow: "0 0 12px rgba(212,168,67,0.4)",
    border: "1.5px solid rgba(212,168,67,0.5)",
  }}>
    🎓
  </div>
);

function formatTime(date) {
  return new Intl.DateTimeFormat("en-IN", {
    hour: "2-digit", minute: "2-digit", hour12: true,
  }).format(new Date(date));
}

// ── Blinking cursor shown while streaming ─────────────────────
const StreamingCursor = () => (
  <>
    <style>{`
      @keyframes blink-cursor {
        0%, 100% { opacity: 1; }
        50%       { opacity: 0; }
      }
    `}</style>
    <span style={{
      display: "inline-block",
      width: "2px", height: "14px",
      background: "var(--gold-400)",
      marginLeft: "2px",
      verticalAlign: "middle",
      borderRadius: "1px",
      animation: "blink-cursor 0.8s ease-in-out infinite",
    }} />
  </>
);

// ── User message ──────────────────────────────────────────────
function UserBubble({ message }) {
  return (
    <div style={{
      display: "flex", justifyContent: "flex-end",
      animation: "slide-in-right 0.3s var(--ease-out)",
      gap: "10px", alignItems: "flex-end",
    }}>
      <div style={{ maxWidth: "72%", display: "flex", flexDirection: "column", alignItems: "flex-end", gap: "4px" }}>
        <div style={{
          padding: "11px 16px",
          borderRadius: "18px 18px 4px 18px",
          background: "linear-gradient(135deg, var(--navy-500), var(--navy-600))",
          border: "1px solid rgba(61,107,196,0.4)",
          color: "var(--text-primary)",
          fontSize: "14px", lineHeight: "1.55",
          boxShadow: "0 2px 12px rgba(0,0,0,0.3)",
        }}>
          {message.content}
        </div>
        <span style={{ fontSize: "10px", color: "var(--text-muted)", paddingRight: "4px" }}>
          {formatTime(message.timestamp)}
        </span>
      </div>
      <div style={{
        width: "30px", height: "30px", borderRadius: "50%",
        background: "var(--navy-600)",
        border: "1.5px solid rgba(255,255,255,0.12)",
        display: "flex", alignItems: "center", justifyContent: "center",
        fontSize: "14px", flexShrink: 0,
      }}>
        👤
      </div>
    </div>
  );
}

// ── Assistant message ─────────────────────────────────────────
function AssistantBubble({ message }) {
  const isError     = message.isError;
  const isStreaming = message.streaming;

  return (
    <div style={{
      display: "flex", justifyContent: "flex-start",
      animation: "slide-in-left 0.35s var(--ease-out)",
      gap: "10px", alignItems: "flex-start",
    }}>
      {ARIA_AVATAR}
      <div style={{ maxWidth: "78%", display: "flex", flexDirection: "column", gap: "4px" }}>
        <div style={{
          padding: "12px 16px",
          borderRadius: "4px 18px 18px 18px",
          background: isError ? "rgba(244,63,94,0.1)" : "rgba(15,32,64,0.85)",
          border: isError
            ? "1px solid rgba(244,63,94,0.3)"
            : "1px solid rgba(255,255,255,0.08)",
          backdropFilter: "blur(10px)",
          fontSize: "14px", lineHeight: "1.6",
          color: isError ? "#fda4af" : "var(--text-primary)",
          boxShadow: "0 2px 16px rgba(0,0,0,0.3)",
          minHeight: isStreaming && !message.content ? "44px" : "auto",
        }}>
          {/* Show cursor alone while waiting for first token */}
          {isStreaming && !message.content ? (
            <span style={{ display: "flex", alignItems: "center" }}>
              <StreamingCursor />
            </span>
          ) : (
            <div className="md-content">
              {/* Plain text streams directly — no JSON parsing needed */}
              <ReactMarkdown>{message.content}</ReactMarkdown>
              {isStreaming && <StreamingCursor />}
            </div>
          )}
        </div>

        {/* Metadata row */}
        <div style={{ display: "flex", alignItems: "center", gap: "8px", paddingLeft: "4px" }}>
          <span style={{ fontSize: "10px", color: "var(--text-muted)" }}>
            Aria · {formatTime(message.timestamp)}
          </span>
          {isStreaming && (
            <span style={{
              fontSize: "10px", padding: "2px 8px", borderRadius: "99px",
              background: "rgba(212,168,67,0.1)", color: "var(--gold-500)",
              border: "1px solid rgba(212,168,67,0.2)", fontWeight: 500,
            }}>
              typing…
            </span>
          )}
          {!isStreaming && message.intent && message.intent !== "general" && (
            <span style={{
              fontSize: "10px", padding: "2px 8px", borderRadius: "99px",
              background: "rgba(212,168,67,0.1)", color: "var(--gold-500)",
              border: "1px solid rgba(212,168,67,0.2)", fontWeight: 500,
            }}>
              {message.intent.replace(/_/g, " ")}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Typing dots (fallback / non-streaming) ────────────────────
export function TypingIndicator() {
  return (
    <div style={{
      display: "flex", justifyContent: "flex-start",
      animation: "fadeIn 0.2s ease",
      gap: "10px", alignItems: "flex-start",
    }}>
      {ARIA_AVATAR}
      <div style={{
        padding: "14px 18px",
        borderRadius: "4px 18px 18px 18px",
        background: "rgba(15,32,64,0.85)",
        border: "1px solid rgba(255,255,255,0.08)",
        display: "flex", alignItems: "center", gap: "5px",
        boxShadow: "0 2px 16px rgba(0,0,0,0.3)",
      }}>
        {[0, 1, 2].map(i => (
          <div key={i} style={{
            width: "7px", height: "7px", borderRadius: "50%",
            background: "var(--gold-500)",
            animation: `typing-dot 1.2s ease-in-out ${i * 0.2}s infinite`,
          }} />
        ))}
      </div>
    </div>
  );
}

const MessageBubble = memo(function MessageBubble({ message, isTyping }) {
  if (isTyping)                return <TypingIndicator />;
  if (message.role === "user") return <UserBubble    message={message} />;
  return                              <AssistantBubble message={message} />;
});

export default MessageBubble;
