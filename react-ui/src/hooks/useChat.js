/**
 * hooks/useChat.js
 * -----------------
 * All chat state + streaming support.
 * Uses /api/chat/stream (SSE) for real-time token delivery.
 * Falls back to /api/chat if streaming fails.
 */

import { useState, useCallback, useRef } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "/api";

const QUICK_REPLIES = [
  "Tell me about MBA programs",
  "Which college has best placements?",
  "What are the fees?",
  "Scholarship options?",
  "Compare Amity vs Manipal",
  "Online vs Offline degree?",
];

function buildWelcome(name) {
  return {
    id:        "welcome",
    role:      "assistant",
    content:   `Hi **${name || "there"}**! 👋 I'm **Aria**, your personal AI Admission Counsellor.\n\nI specialise in **online degree programs** from India's top universities — **Amity, Manipal, Symbiosis, NMIMS, DPU**, and **LPU**.\n\nWhether you're curious about fees, eligibility, scholarships, or which program suits you best — I'm here to help. 🎓\n\n*What would you like to explore today?*`,
    timestamp: new Date(),
    intent:    "greeting",
    streaming: false,
  };
}

function getContextualReplies(intent) {
  const maps = {
    greeting:           ["Tell me about MBA online", "Which college is best for me?", "Fee comparison", "Scholarship options"],
    fee_query:          ["Scholarship options?", "EMI / loan available?", "Compare colleges", "Eligibility criteria"],
    eligibility:        ["Entrance exams needed?", "Apply now", "Fees?", "Scholarship?"],
    comparing:          ["Which has better placements?", "Fee comparison", "Best for working professionals?", "Apply now"],
    placement:          ["Average salary?", "Top recruiters?", "Apply for admission", "Fees?"],
    admission_process:  ["Documents needed?", "Fees?", "Scholarship available?", "Talk to counsellor"],
    online_vs_offline:  ["Why online is better", "Same degree as offline?", "Govt job valid?", "Apply now"],
    admission_ready:    ["Start my application", "Talk to a counsellor", "Documents checklist"],
    lead_capture:       ["Tell me about courses", "Compare colleges", "Apply now"],
    general:            ["MBA programs", "BBA options", "Fees & scholarships", "Compare colleges"],
  };
  return maps[intent] || maps.general;
}

export function useChat() {
  const [lead, setLead]             = useState({ name: null, email: null, phone: null, city: null });
  const [messages, setMessages]     = useState([buildWelcome(null)]);
  const [input, setInput]           = useState("");
  const [isTyping, setIsTyping]     = useState(false);
  const [sessionId, setSessionId]   = useState(null);
  const [quickReplies, setQuickReplies] = useState(QUICK_REPLIES);
  const [error, setError]           = useState(null);
  const [collegesActive, setCollegesActive] = useState([]);
  const streamingIdRef = useRef(null);

  // Seed lead from gate form — called once on unlock
  const seedLead = useCallback((gateData) => {
    setLead({
      name:  gateData.name  || null,
      email: gateData.email || null,
      phone: gateData.phone || null,
      city:  gateData.city  || null,
    });
    setMessages([buildWelcome(gateData.name)]);
  }, []);

  // ── Streaming send ─────────────────────────────────────────
  const send = useCallback(async (text) => {
    const trimmed = (text || input).trim();
    if (!trimmed || isTyping) return;

    setInput("");
    setError(null);
    setQuickReplies([]);
    setIsTyping(false);   // no spinner — tokens appear immediately

    // Add user message
    const userMsgId = Date.now();
    setMessages(prev => [...prev, {
      id:        userMsgId,
      role:      "user",
      content:   trimmed,
      timestamp: new Date(),
    }]);

    // Add empty assistant placeholder immediately
    const asstMsgId = userMsgId + 1;
    streamingIdRef.current = asstMsgId;
    setMessages(prev => [...prev, {
      id:        asstMsgId,
      role:      "assistant",
      content:   "",
      timestamp: new Date(),
      streaming: true,
    }]);

    try {
      const body = { message: trimmed };
      if (sessionId) body.sessionId = sessionId;

      const response = await fetch(`${API_BASE}/chat/stream`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify(body),
      });

      if (!response.ok) throw new Error(`HTTP ${response.status}`);

      const reader  = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer    = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop();   // keep partial line

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const payload = JSON.parse(line.slice(6));

            // Individual token — append to message
            if (payload.token) {
              setMessages(prev => prev.map(m =>
                m.id === asstMsgId
                  ? { ...m, content: m.content + payload.token }
                  : m
              ));
            }

            // Session ID from server
            if (payload.sessionId && !sessionId) {
              setSessionId(payload.sessionId);
            }

            // Stream complete
            if (payload.done) {
              setMessages(prev => prev.map(m =>
                m.id === asstMsgId
                  ? { ...m, streaming: false }
                  : m
              ));
            }

            // Lead data update from final meta
            if (payload.meta?.lead_data) {
              setLead(prev => ({
                name:  payload.meta.lead_data.name  || prev.name,
                email: payload.meta.lead_data.email || prev.email,
                phone: payload.meta.lead_data.phone || prev.phone,
                city:  payload.meta.lead_data.city  || prev.city,
              }));
            }

            // College tracking
            if (payload.meta?.colleges_mentioned?.length) {
              setCollegesActive(payload.meta.colleges_mentioned);
              setMessages(prev => prev.map(m =>
                m.id === asstMsgId
                  ? { ...m, intent: payload.meta.intent, colleges: payload.meta.colleges_mentioned }
                  : m
              ));
              setQuickReplies(getContextualReplies(payload.meta.intent));
            }

            // Error from Python
            if (payload.error) {
              setMessages(prev => prev.map(m =>
                m.id === asstMsgId
                  ? { ...m, content: "I'm having trouble right now. Please try again!", streaming: false, isError: true }
                  : m
              ));
            }

          } catch {
            // Partial JSON — ignore
          }
        }
      }

    } catch (err) {
      // ── Fallback to standard endpoint ──────────────────────
      setError(`Streaming failed — using standard mode`);
      try {
        const body = { message: trimmed };
        if (sessionId) body.sessionId = sessionId;

        const res  = await fetch(`${API_BASE}/chat`, {
          method:  "POST",
          headers: { "Content-Type": "application/json" },
          body:    JSON.stringify(body),
        });
        const data = await res.json();

        if (data.sessionId && !sessionId) setSessionId(data.sessionId);
        if (data.lead) {
          setLead(prev => ({
            name:  data.lead.name  || prev.name,
            email: data.lead.email || prev.email,
            phone: data.lead.phone || prev.phone,
            city:  data.lead.city  || prev.city,
          }));
        }
        if (data.meta?.collegesMentioned?.length) {
          setCollegesActive(data.meta.collegesMentioned);
        }

        setMessages(prev => prev.map(m =>
          m.id === asstMsgId
            ? { ...m, content: data.message, streaming: false, intent: data.intent }
            : m
        ));
        setQuickReplies(getContextualReplies(data.intent));
        setError(null);

      } catch (fallbackErr) {
        setMessages(prev => prev.map(m =>
          m.id === asstMsgId
            ? { ...m, content: "I'm having trouble connecting. Please try again!", streaming: false, isError: true }
            : m
        ));
      }
    }
  }, [input, isTyping, sessionId]);

  // Reset — keep lead data (user already registered)
  const reset = useCallback(() => {
    setMessages([buildWelcome(lead.name)]);
    setSessionId(null);
    setQuickReplies(QUICK_REPLIES);
    setCollegesActive([]);
    setError(null);
  }, [lead.name]);

  return {
    messages,
    input, setInput,
    isTyping,
    lead,
    sessionId,
    quickReplies,
    error,
    collegesActive,
    send,
    reset,
    seedLead,
  };
}
