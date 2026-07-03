/**
 * components/LeadGate.jsx
 * -------------------------
 * Full-screen mandatory lead capture form.
 * User must submit name + email + phone before accessing the AI counsellor.
 * On success, calls onUnlock(leadData) to reveal the chat.
 */

import React, { useState, useRef, useEffect } from "react";
import { submitLead } from "../utils/api";

// ─── Floating label input ──────────────────────────────────────
function FloatingInput({ id, label, type = "text", value, onChange, error, icon, maxLength, pattern, inputMode }) {
  const [focused, setFocused] = useState(false);
  const isActive = focused || value.length > 0;

  return (
    <div style={{ position: "relative", marginBottom: "6px" }}>
      {/* Icon */}
      <div
        style={{
          position: "absolute",
          left: "16px",
          top: "50%",
          transform: "translateY(-50%)",
          fontSize: "18px",
          zIndex: 2,
          transition: "opacity 0.2s",
          opacity: isActive ? 1 : 0.5,
          pointerEvents: "none",
        }}
      >
        {icon}
      </div>

      {/* Input */}
      <input
        id={id}
        type={type}
        value={value}
        onChange={onChange}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        maxLength={maxLength}
        pattern={pattern}
        inputMode={inputMode}
        autoComplete={id}
        style={{
          width: "100%",
          padding: "22px 16px 8px 48px",
          background: focused
            ? "rgba(15, 32, 64, 0.95)"
            : "rgba(10, 22, 40, 0.7)",
          border: error
            ? "1.5px solid rgba(244,63,94,0.7)"
            : focused
            ? "1.5px solid rgba(212,168,67,0.7)"
            : "1.5px solid rgba(255,255,255,0.1)",
          borderRadius: "14px",
          color: "var(--text-primary)",
          fontSize: "15px",
          fontFamily: "var(--font-body)",
          outline: "none",
          transition: "all 0.25s ease",
          boxShadow: focused
            ? error
              ? "0 0 0 3px rgba(244,63,94,0.1)"
              : "0 0 0 3px rgba(212,168,67,0.12), 0 4px 20px rgba(0,0,0,0.3)"
            : "0 2px 8px rgba(0,0,0,0.2)",
          caretColor: "var(--gold-400)",
        }}
      />

      {/* Floating label */}
      <label
        htmlFor={id}
        style={{
          position: "absolute",
          left: "48px",
          top: isActive ? "8px" : "50%",
          transform: isActive ? "translateY(0)" : "translateY(-50%)",
          fontSize: isActive ? "11px" : "14px",
          fontWeight: isActive ? 600 : 400,
          color: error
            ? "#f43f5e"
            : focused
            ? "var(--gold-400)"
            : "var(--text-muted)",
          transition: "all 0.2s ease",
          pointerEvents: "none",
          letterSpacing: isActive ? "0.06em" : "0",
          textTransform: isActive ? "uppercase" : "none",
        }}
      >
        {label}
      </label>

      {/* Error message */}
      {error && (
        <div
          style={{
            fontSize: "12px",
            color: "#f43f5e",
            marginTop: "5px",
            marginLeft: "16px",
            animation: "fadeUp 0.2s ease",
          }}
        >
          ⚠ {error}
        </div>
      )}
    </div>
  );
}

// ─── Animated background particles ────────────────────────────
function Particles() {
  return (
    <div style={{ position: "absolute", inset: 0, overflow: "hidden", pointerEvents: "none" }}>
      {Array.from({ length: 20 }).map((_, i) => (
        <div
          key={i}
          style={{
            position: "absolute",
            width: `${Math.random() * 3 + 1}px`,
            height: `${Math.random() * 3 + 1}px`,
            borderRadius: "50%",
            background: "rgba(212,168,67,0.4)",
            left: `${Math.random() * 100}%`,
            top: `${Math.random() * 100}%`,
            animation: `float-particle ${5 + Math.random() * 10}s ease-in-out ${Math.random() * 5}s infinite alternate`,
          }}
        />
      ))}
    </div>
  );
}

// ─── Main LeadGate component ───────────────────────────────────
export default function LeadGate({ onUnlock }) {
  const [form, setForm] = useState({ name: "", email: "", phone: "" });
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [step, setStep] = useState("form"); // "form" | "success"
  const nameRef = useRef(null);

  useEffect(() => {
    nameRef.current?.focus();
  }, []);

  const set = (field) => (e) => {
    setForm((f) => ({ ...f, [field]: e.target.value }));
    if (errors[field]) setErrors((er) => ({ ...er, [field]: "" }));
    setSubmitError("");
  };

  const validate = () => {
    const errs = {};
    if (!form.name.trim() || form.name.trim().length < 2)
      errs.name = "Please enter your full name (min 2 characters)";
    if (!form.email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email))
      errs.email = "Please enter a valid email address";
    if (!form.phone.trim() || !/^[6-9]\d{9}$/.test(form.phone.replace(/\s/g, "")))
      errs.phone = "Enter a valid 10-digit Indian mobile number";
    return errs;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const errs = validate();
    if (Object.keys(errs).length) { setErrors(errs); return; }

    setLoading(true);
    setSubmitError("");

    try {
      await submitLead({
        name: form.name.trim(),
        email: form.email.trim().toLowerCase(),
        phone: form.phone.trim(),
        source: "gate_form",
      });
      setStep("success");
      setTimeout(() => onUnlock({ ...form }), 1800);
    } catch (err) {
      setSubmitError("Something went wrong. Please try again.");
      setLoading(false);
    }
  };

  return (
    <>
      {/* Particle float keyframes injected once */}
      <style>{`
        @keyframes float-particle {
          from { transform: translateY(0px) scale(1); opacity: 0.3; }
          to   { transform: translateY(-40px) scale(1.5); opacity: 0.8; }
        }
        @keyframes gate-card-in {
          from { opacity: 0; transform: translateY(32px) scale(0.97); }
          to   { opacity: 1; transform: translateY(0) scale(1); }
        }
        @keyframes success-scale {
          0%   { transform: scale(0); }
          60%  { transform: scale(1.15); }
          100% { transform: scale(1); }
        }
        @keyframes orbit {
          from { transform: rotate(0deg) translateX(52px) rotate(0deg); }
          to   { transform: rotate(360deg) translateX(52px) rotate(-360deg); }
        }
        @keyframes orbit2 {
          from { transform: rotate(120deg) translateX(52px) rotate(-120deg); }
          to   { transform: rotate(480deg) translateX(52px) rotate(-480deg); }
        }
        @keyframes orbit3 {
          from { transform: rotate(240deg) translateX(52px) rotate(-240deg); }
          to   { transform: rotate(600deg) translateX(52px) rotate(-600deg); }
        }
      `}</style>

      {/* Full-screen gate */}
      <div
        style={{
          position: "fixed",
          inset: 0,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "var(--navy-950)",
          zIndex: 1000,
          padding: "20px",
          overflow: "auto",
        }}
      >
        {/* Ambient background */}
        <div style={{ position: "absolute", inset: 0 }}>
          {/* Gradient orbs */}
          <div style={{
            position: "absolute", width: "600px", height: "600px",
            borderRadius: "50%",
            background: "radial-gradient(circle, rgba(212,168,67,0.06) 0%, transparent 70%)",
            top: "-100px", left: "-100px",
          }} />
          <div style={{
            position: "absolute", width: "500px", height: "500px",
            borderRadius: "50%",
            background: "radial-gradient(circle, rgba(42,79,150,0.12) 0%, transparent 70%)",
            bottom: "-80px", right: "-80px",
          }} />
          {/* Grid */}
          <div style={{
            position: "absolute", inset: 0,
            backgroundImage: `linear-gradient(rgba(212,168,67,0.03) 1px, transparent 1px),
                              linear-gradient(90deg, rgba(212,168,67,0.03) 1px, transparent 1px)`,
            backgroundSize: "50px 50px",
          }} />
          <Particles />
        </div>

        {/* Card */}
        {step === "form" ? (
          <div
            style={{
              position: "relative",
              width: "100%",
              maxWidth: "460px",
              background: "rgba(10,22,40,0.85)",
              border: "1px solid rgba(212,168,67,0.2)",
              borderRadius: "28px",
              padding: "40px 36px 36px",
              backdropFilter: "blur(24px)",
              boxShadow: "0 24px 80px rgba(0,0,0,0.6), 0 0 0 1px rgba(212,168,67,0.08), inset 0 1px 0 rgba(255,255,255,0.06)",
              animation: "gate-card-in 0.6s var(--ease-out) both",
            }}
          >
            {/* Top glow line */}
            <div style={{
              position: "absolute", top: 0, left: "10%", right: "10%", height: "1px",
              background: "linear-gradient(90deg, transparent, rgba(212,168,67,0.5), transparent)",
              borderRadius: "50%",
            }} />

            {/* Logo / Avatar */}
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", marginBottom: "28px" }}>
              {/* Orbiting icon */}
              <div style={{ position: "relative", width: "80px", height: "80px", marginBottom: "16px" }}>
                <div style={{
                  width: "80px", height: "80px", borderRadius: "50%",
                  background: "linear-gradient(135deg, #d4a843, #8b6914)",
                  display: "flex", alignItems: "center", justifyContent: "center",
                  fontSize: "34px",
                  boxShadow: "0 0 30px rgba(212,168,67,0.4), 0 0 60px rgba(212,168,67,0.15)",
                  border: "2px solid rgba(212,168,67,0.4)",
                }}>
                  🎓
                </div>
                {/* Orbit dots */}
                {[
                  { anim: "orbit 3s linear infinite", color: "#d4a843" },
                  { anim: "orbit2 3s linear infinite", color: "#60a5fa" },
                  { anim: "orbit3 3s linear infinite", color: "#34d399" },
                ].map((o, i) => (
                  <div key={i} style={{
                    position: "absolute",
                    top: "50%", left: "50%",
                    marginTop: "-3px", marginLeft: "-3px",
                    width: "6px", height: "6px",
                    borderRadius: "50%",
                    background: o.color,
                    boxShadow: `0 0 6px ${o.color}`,
                    animation: o.anim,
                  }} />
                ))}
              </div>

              <div style={{
                fontFamily: "var(--font-display)",
                fontSize: "26px", fontWeight: 700,
                color: "var(--text-primary)",
                letterSpacing: "-0.02em",
                lineHeight: 1.1,
                textAlign: "center",
              }}>
                Meet{" "}
                <span style={{
                  background: "linear-gradient(90deg, var(--gold-500), var(--gold-300))",
                  WebkitBackgroundClip: "text",
                  WebkitTextFillColor: "transparent",
                }}>
                  Aria
                </span>
              </div>
              <div style={{
                fontSize: "13px", color: "var(--text-muted)",
                marginTop: "6px", textAlign: "center", lineHeight: 1.5,
              }}>
                Your personal AI Admission Counsellor for<br />
                <span style={{ color: "var(--gold-400)", fontWeight: 500 }}>
                  Amity · Manipal · NMIMS · Symbiosis · DPU · LPU
                </span>
              </div>
            </div>

            {/* Divider with label */}
            <div style={{ display: "flex", alignItems: "center", gap: "12px", marginBottom: "24px" }}>
              <div style={{ flex: 1, height: "1px", background: "rgba(255,255,255,0.08)" }} />
              <div style={{
                fontSize: "11px", color: "var(--text-muted)", fontWeight: 600,
                letterSpacing: "0.1em", textTransform: "uppercase",
              }}>
                Quick Registration
              </div>
              <div style={{ flex: 1, height: "1px", background: "rgba(255,255,255,0.08)" }} />
            </div>

            {/* Form */}
            <form onSubmit={handleSubmit} noValidate>
              <div style={{ display: "flex", flexDirection: "column", gap: "14px", marginBottom: "20px" }}>
                <div ref={nameRef} tabIndex={-1} style={{ outline: "none" }}>
                  <FloatingInput
                    id="name"
                    label="Full Name"
                    icon="👤"
                    value={form.name}
                    onChange={set("name")}
                    error={errors.name}
                    maxLength={80}
                  />
                </div>
                <FloatingInput
                  id="email"
                  label="Email Address"
                  type="email"
                  icon="✉️"
                  value={form.email}
                  onChange={set("email")}
                  error={errors.email}
                  maxLength={120}
                  inputMode="email"
                />
                <FloatingInput
                  id="phone"
                  label="Mobile Number (10 digits)"
                  type="tel"
                  icon="📱"
                  value={form.phone}
                  onChange={set("phone")}
                  error={errors.phone}
                  maxLength={10}
                  inputMode="numeric"
                  pattern="[6-9][0-9]{9}"
                />
              </div>

              {/* Server error */}
              {submitError && (
                <div style={{
                  padding: "10px 14px",
                  background: "rgba(244,63,94,0.1)",
                  border: "1px solid rgba(244,63,94,0.3)",
                  borderRadius: "10px",
                  fontSize: "13px",
                  color: "#fda4af",
                  marginBottom: "16px",
                  animation: "fadeIn 0.3s ease",
                }}>
                  ⚠ {submitError}
                </div>
              )}

              {/* Submit button */}
              <button
                type="submit"
                disabled={loading}
                style={{
                  width: "100%",
                  padding: "15px",
                  borderRadius: "14px",
                  border: "none",
                  background: loading
                    ? "rgba(212,168,67,0.2)"
                    : "linear-gradient(135deg, #d4a843 0%, #b8860b 60%, #d4a843 100%)",
                  backgroundSize: "200% auto",
                  color: loading ? "var(--text-muted)" : "#0a1628",
                  fontSize: "15px",
                  fontWeight: 700,
                  fontFamily: "var(--font-body)",
                  cursor: loading ? "not-allowed" : "pointer",
                  letterSpacing: "0.04em",
                  transition: "all 0.3s ease",
                  boxShadow: loading ? "none" : "0 4px 20px rgba(212,168,67,0.35)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: "10px",
                  animation: loading ? "none" : "shimmer 2.5s linear infinite",
                }}
                onMouseEnter={(e) => {
                  if (!loading) {
                    e.currentTarget.style.boxShadow = "0 6px 30px rgba(212,168,67,0.55)";
                    e.currentTarget.style.transform = "translateY(-1px)";
                  }
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.boxShadow = "0 4px 20px rgba(212,168,67,0.35)";
                  e.currentTarget.style.transform = "translateY(0)";
                }}
              >
                {loading ? (
                  <>
                    <div style={{
                      width: "16px", height: "16px",
                      borderRadius: "50%",
                      border: "2px solid rgba(255,255,255,0.2)",
                      borderTopColor: "var(--gold-400)",
                      animation: "spin 0.8s linear infinite",
                    }} />
                    Connecting to Aria…
                  </>
                ) : (
                  <>
                    Talk to Aria — Free Counselling
                    <span style={{ fontSize: "16px" }}>✦</span>
                  </>
                )}
              </button>
            </form>

            {/* Trust signals */}
            <div style={{
              marginTop: "20px",
              display: "flex",
              justifyContent: "center",
              gap: "20px",
              flexWrap: "wrap",
            }}>
              {[
                { icon: "🔒", text: "100% Private" },
                { icon: "⚡", text: "Instant Access" },
                { icon: "🎯", text: "Free Counselling" },
              ].map(({ icon, text }) => (
                <div key={text} style={{
                  display: "flex", alignItems: "center", gap: "5px",
                  fontSize: "11.5px", color: "var(--text-muted)",
                }}>
                  <span>{icon}</span>
                  <span>{text}</span>
                </div>
              ))}
            </div>

            {/* Fine print */}
            <div style={{
              marginTop: "16px",
              fontSize: "10.5px",
              color: "var(--text-muted)",
              textAlign: "center",
              opacity: 0.7,
              lineHeight: 1.5,
            }}>
              By continuing, you agree to be contacted by our admission counsellors.<br />
              Your information is safe and never shared with third parties.
            </div>
          </div>
        ) : (
          /* ── Success state ── */
          <div
            style={{
              position: "relative",
              textAlign: "center",
              animation: "gate-card-in 0.5s var(--ease-out) both",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: "16px",
            }}
          >
            <div style={{
              width: "80px", height: "80px",
              borderRadius: "50%",
              background: "linear-gradient(135deg, var(--emerald), #059669)",
              display: "flex", alignItems: "center", justifyContent: "center",
              fontSize: "36px",
              boxShadow: "0 0 40px rgba(16,185,129,0.5)",
              animation: "success-scale 0.5s var(--ease-spring) both",
            }}>
              ✓
            </div>
            <div style={{
              fontFamily: "var(--font-display)",
              fontSize: "24px", fontWeight: 700,
              color: "var(--text-primary)",
            }}>
              Welcome, {form.name.split(" ")[0]}! 🎓
            </div>
            <div style={{ fontSize: "15px", color: "var(--text-muted)" }}>
              Launching your counselling session…
            </div>
            <div style={{ display: "flex", gap: "6px", marginTop: "8px" }}>
              {[0, 1, 2].map(i => (
                <div key={i} style={{
                  width: "8px", height: "8px", borderRadius: "50%",
                  background: "var(--gold-500)",
                  animation: `typing-dot 1s ease-in-out ${i * 0.2}s infinite`,
                }} />
              ))}
            </div>
          </div>
        )}
      </div>

      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </>
  );
}