/**
 * components/ChatWindow.jsx
 * --------------------------------
 * Main chat panel: message list, input bar, quick replies.
 */

import React, { useRef, useEffect, useState } from "react";
import MessageBubble, { TypingIndicator } from "./MessageBubble";
import QuickReplies from "./QuickReplies";
import LeadProgressBar from "./LeadProgressBar";

export default function ChatWindow({ messages, isTyping, input, setInput, onSend, quickReplies, lead, onReset, error }) {
  const bottomRef = useRef(null);
  const inputRef = useRef(null);
  const [inputFocused, setInputFocused] = useState(false);

  // Auto-scroll on new message
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isTyping]);

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSend();
    }
  };

  const charCount = input.length;
  const nearLimit = charCount > 1800;

  return (
    <div
      style={{
        flex: 1,
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        position: "relative",
      }}
    >
      {/* Lead Progress Bar */}
      <LeadProgressBar lead={lead} />

      {/* Messages Area */}
      <div
        style={{
          flex: 1,
          overflowY: "auto",
          padding: "20px 20px",
          display: "flex",
          flexDirection: "column",
          gap: "16px",
        }}
      >
        {/* Background grid decoration */}
        <div
          style={{
            position: "fixed",
            inset: 0,
            backgroundImage: `
              linear-gradient(rgba(212,168,67,0.025) 1px, transparent 1px),
              linear-gradient(90deg, rgba(212,168,67,0.025) 1px, transparent 1px)
            `,
            backgroundSize: "40px 40px",
            pointerEvents: "none",
            zIndex: 0,
          }}
        />

        <div style={{ position: "relative", zIndex: 1, display: "flex", flexDirection: "column", gap: "16px" }}>
          {messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} />
          ))}

          {isTyping && (
            <div style={{ animation: "fadeIn 0.2s ease" }}>
              <TypingIndicator />
            </div>
          )}

          {error && (
            <div
              style={{
                textAlign: "center",
                padding: "8px 16px",
                background: "rgba(244,63,94,0.1)",
                border: "1px solid rgba(244,63,94,0.2)",
                borderRadius: "8px",
                fontSize: "12px",
                color: "#fda4af",
                animation: "fadeIn 0.3s ease",
              }}
            >
              ⚠️ {error}
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </div>

      {/* Quick Replies */}
      <QuickReplies replies={quickReplies} onSelect={onSend} disabled={isTyping} />

      {/* Input Bar */}
      <div
        style={{
          padding: "12px 16px 16px",
          borderTop: "1px solid rgba(255,255,255,0.06)",
          background: "rgba(5,12,26,0.8)",
          backdropFilter: "blur(10px)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "flex-end",
            gap: "10px",
            padding: "10px 14px 10px 16px",
            borderRadius: "var(--radius-lg)",
            border: inputFocused
              ? "1px solid rgba(212,168,67,0.5)"
              : "1px solid rgba(255,255,255,0.1)",
            background: inputFocused
              ? "rgba(15,32,64,0.9)"
              : "rgba(10,22,40,0.8)",
            transition: "all 0.25s ease",
            boxShadow: inputFocused ? "var(--glow-gold)" : "none",
          }}
        >
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            onFocus={() => setInputFocused(true)}
            onBlur={() => setInputFocused(false)}
            placeholder="Ask about fees, courses, eligibility, placements…"
            maxLength={2000}
            rows={1}
            style={{
              flex: 1,
              background: "transparent",
              border: "none",
              outline: "none",
              color: "var(--text-primary)",
              fontSize: "14.5px",
              fontFamily: "var(--font-body)",
              lineHeight: "1.5",
              resize: "none",
              maxHeight: "120px",
              overflowY: "auto",
              caretColor: "var(--gold-400)",
            }}
            onInput={(e) => {
              e.target.style.height = "auto";
              e.target.style.height = Math.min(e.target.scrollHeight, 120) + "px";
            }}
          />

          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexShrink: 0 }}>
            {/* Char count */}
            {charCount > 1500 && (
              <span style={{ fontSize: "11px", color: nearLimit ? "var(--rose)" : "var(--text-muted)" }}>
                {2000 - charCount}
              </span>
            )}

            {/* Reset button */}
            <button
              onClick={onReset}
              title="Start new conversation"
              style={{
                width: "32px",
                height: "32px",
                borderRadius: "50%",
                border: "1px solid rgba(255,255,255,0.08)",
                background: "rgba(255,255,255,0.04)",
                color: "var(--text-muted)",
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: "14px",
                transition: "all 0.2s ease",
                flexShrink: 0,
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.background = "rgba(255,255,255,0.1)";
                e.currentTarget.style.color = "var(--text-primary)";
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.background = "rgba(255,255,255,0.04)";
                e.currentTarget.style.color = "var(--text-muted)";
              }}
            >
              ↺
            </button>

            {/* Send button */}
            <button
              onClick={() => onSend()}
              disabled={!input.trim() || isTyping}
              style={{
                width: "38px",
                height: "38px",
                borderRadius: "50%",
                border: "none",
                background:
                  !input.trim() || isTyping
                    ? "rgba(212,168,67,0.15)"
                    : "linear-gradient(135deg, var(--gold-500), #b8860b)",
                color: !input.trim() || isTyping ? "var(--text-muted)" : "#0a1628",
                cursor: !input.trim() || isTyping ? "not-allowed" : "pointer",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: "16px",
                transition: "all 0.25s var(--ease-spring)",
                boxShadow:
                  input.trim() && !isTyping ? "0 2px 12px rgba(212,168,67,0.4)" : "none",
                transform: input.trim() && !isTyping ? "scale(1.05)" : "scale(1)",
                flexShrink: 0,
              }}
            >
              ➤
            </button>
          </div>
        </div>

        {/* Disclaimer */}
        <div
          style={{
            textAlign: "center",
            fontSize: "10.5px",
            color: "var(--text-muted)",
            marginTop: "8px",
            opacity: 0.7,
          }}
        >
          Aria may make mistakes. Verify important details with official college websites.
        </div>
      </div>
    </div>
  );
}
