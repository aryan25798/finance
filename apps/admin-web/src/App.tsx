import React, { useCallback, useEffect, useState } from "react";
import { createClient, type Session } from "@supabase/supabase-js";
import { ADMIN_NAVIGATION } from "./index";

const SUPABASE_URL = import.meta.env.VITE_SUPABASE_URL ?? "";
const SUPABASE_KEY = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY ?? "";
const API_URL = (import.meta.env.VITE_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

const supabase =
  SUPABASE_URL && SUPABASE_KEY ? createClient(SUPABASE_URL, SUPABASE_KEY) : null;

interface TotpEnrollData {
  id: string;
  qr_code: string;
  secret: string;
}

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [aal, setAal] = useState<string>("aal1");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState("overview");

  // MFA state
  const [factorId, setFactorId] = useState<string | null>(null);
  const [enrollData, setEnrollData] = useState<TotpEnrollData | null>(null);
  const [mfaCode, setMfaCode] = useState("");

  // Admin data state
  const [reason, setReason] = useState("Routine platform administration");
  const [dataJson, setDataJson] = useState<string>("");
  const [loading, setLoading] = useState(false);

  const refreshAal = useCallback(async () => {
    if (!supabase) return;
    const { data } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel();
    if (data?.currentLevel) setAal(data.currentLevel);
    const factors = await supabase.auth.mfa.listFactors();
    const verified = factors.data?.totp?.find((f) => f.status === "verified");
    if (verified) setFactorId(verified.id);
  }, []);

  useEffect(() => {
    if (!supabase) return;
    supabase.auth.getSession().then(({ data }) => {
      setSession(data.session ?? null);
      if (data.session) void refreshAal();
    });
    const { data: sub } = supabase.auth.onAuthStateChange((_ev, next) => {
      setSession(next ?? null);
      if (next) void refreshAal();
    });
    return () => sub.subscription.unsubscribe();
  }, [refreshAal]);

  const adminFetch = async (path: string, init: RequestInit = {}) => {
    if (!supabase) return;
    setLoading(true);
    setError(null);
    try {
      const { data } = await supabase.auth.getSession();
      const token = data.session?.access_token;
      const res = await fetch(`${API_URL}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          "X-Admin-Reason": reason.trim() || "Admin review",
          ...(init.headers ?? {}),
        },
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body?.error?.message ?? `HTTP ${res.status}`);
      setDataJson(JSON.stringify(body, null, 2));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      setLoading(false);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supabase) {
      setError("Missing VITE_SUPABASE_URL / VITE_SUPABASE_PUBLISHABLE_KEY.");
      return;
    }
    setError(null);
    const { error: err } = await supabase.auth.signInWithPassword({ email, password });
    if (err) setError(err.message);
  };

  const startEnrollTotp = async () => {
    if (!supabase) return;
    setError(null);
    const res = await supabase.auth.mfa.enroll({ factorType: "totp", friendlyName: "FinLedger Admin" });
    if (res.error) {
      setError(res.error.message);
      return;
    }
    setFactorId(res.data.id);
    setEnrollData({
      id: res.data.id,
      qr_code: res.data.totp.qr_code,
      secret: res.data.totp.secret,
    });
  };

  const verifyTotp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supabase || !factorId) return;
    setError(null);
    const ch = await supabase.auth.mfa.challengeAndVerify({ factorId, code: mfaCode.trim() });
    if (ch.error) {
      setError(ch.error.message);
      return;
    }
    setEnrollData(null);
    setMfaCode("");
    await refreshAal();
  };

  if (!session) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
        <form
          onSubmit={(e) => void handleLogin(e)}
          style={{
            width: "100%",
            maxWidth: 400,
            background: "#1e293b",
            border: "1px solid #334155",
            borderRadius: 12,
            padding: 28,
            display: "grid",
            gap: 12,
          }}
        >
          <h1 style={{ margin: 0, fontSize: 22, color: "#2dd4bf" }}>FinLedger Super Admin</h1>
          <p style={{ margin: 0, fontSize: 13, color: "#94a3b8" }}>
            Sign in with your bootstrapped owner account (MFA required).
          </p>
          <input
            type="email"
            placeholder="Owner email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            style={inputStyle}
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            style={inputStyle}
          />
          {error ? <p style={{ color: "#f87171", fontSize: 13, margin: 0 }}>{error}</p> : null}
          <button type="submit" style={btnStyle}>Sign in</button>
        </form>
      </div>
    );
  }

  if (aal !== "aal2") {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
        <div
          style={{
            width: "100%",
            maxWidth: 440,
            background: "#1e293b",
            border: "1px solid #334155",
            borderRadius: 12,
            padding: 28,
            display: "grid",
            gap: 12,
          }}
        >
          <h2 style={{ margin: 0, color: "#2dd4bf" }}>Mandatory MFA Verification</h2>
          <p style={{ margin: 0, fontSize: 13, color: "#94a3b8" }}>
            Signed in as {session.user.email}. Super Admin access requires TOTP MFA (aal2).
          </p>
          {!factorId && !enrollData ? (
            <button onClick={() => void startEnrollTotp()} style={btnStyle}>
              Enroll Authenticator App (TOTP)
            </button>
          ) : null}
          {enrollData ? (
            <div style={{ display: "grid", gap: 8, justifyItems: "center" }}>
              <img
                src={enrollData.qr_code}
                alt="TOTP QR Code"
                style={{ width: 180, height: 180, background: "#fff", padding: 8, borderRadius: 8 }}
              />
              <code style={{ fontSize: 12, color: "#cbd5e1" }}>Secret: {enrollData.secret}</code>
            </div>
          ) : null}
          {factorId ? (
            <form onSubmit={(e) => void verifyTotp(e)} style={{ display: "grid", gap: 10 }}>
              <input
                placeholder="6-digit authenticator code"
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                style={inputStyle}
                required
              />
              <button type="submit" style={btnStyle}>Verify MFA Code</button>
            </form>
          ) : null}
          {error ? <p style={{ color: "#f87171", fontSize: 13, margin: 0 }}>{error}</p> : null}
          <button
            onClick={() => void supabase?.auth.signOut()}
            style={{ ...btnStyle, background: "#334155" }}
          >
            Sign out
          </button>
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", minHeight: "100vh" }}>
      <aside
        style={{
          width: 260,
          background: "#1e293b",
          borderRight: "1px solid #334155",
          padding: 16,
          display: "flex",
          flexDirection: "column",
          gap: 4,
        }}
      >
        <div style={{ fontWeight: 700, fontSize: 18, color: "#2dd4bf", marginBottom: 4 }}>
          Super Admin
        </div>
        <div style={{ fontSize: 11, color: "#94a3b8", marginBottom: 12 }}>
          {session.user.email} · MFA aal2
        </div>
        {ADMIN_NAVIGATION.map((item) => (
          <button
            key={item.id}
            onClick={() => {
              setActiveTab(item.id);
              if (item.id === "overview") void adminFetch("/api/v1/admin/overview");
              if (item.id === "users") void adminFetch("/api/v1/admin/users");
              if (item.id === "audit-logs") void adminFetch("/api/v1/admin/audit-logs");
              if (item.id === "integrity") void adminFetch("/api/v1/admin/integrity/overview");
            }}
            style={{
              textAlign: "left",
              background: activeTab === item.id ? "#0f766e" : "transparent",
              color: activeTab === item.id ? "#fff" : "#cbd5e1",
              border: "none",
              padding: "8px 10px",
              borderRadius: 6,
              fontSize: 13,
              cursor: "pointer",
            }}
          >
            {item.label}
          </button>
        ))}
        <button
          onClick={() => void supabase?.auth.signOut()}
          style={{ ...btnStyle, marginTop: "auto", background: "#334155" }}
        >
          Sign out
        </button>
      </aside>
      <main style={{ flex: 1, padding: 28, display: "grid", gap: 16, alignContent: "start" }}>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="X-Admin-Reason (audited)"
            style={{ ...inputStyle, minWidth: 280 }}
          />
          <button onClick={() => void adminFetch("/api/v1/admin/overview")} style={btnStyle}>
            Load Overview
          </button>
          <button onClick={() => void adminFetch("/api/v1/admin/users")} style={btnStyle}>
            Load Users
          </button>
          <button onClick={() => void adminFetch("/api/v1/admin/audit-logs")} style={btnStyle}>
            Audit Logs
          </button>
          <button onClick={() => void adminFetch("/api/v1/admin/access-logs")} style={btnStyle}>
            Access Logs
          </button>
          <button
            onClick={() => void adminFetch("/api/v1/admin/integrity/scan", { method: "POST" })}
            style={{ ...btnStyle, background: "#b45309" }}
          >
            Run Orphan Scan
          </button>
        </div>
        {error ? <p style={{ color: "#f87171", margin: 0 }}>{error}</p> : null}
        {loading ? <p style={{ color: "#94a3b8", margin: 0 }}>Loading...</p> : null}
        <pre
          style={{
            background: "#020617",
            border: "1px solid #334155",
            borderRadius: 10,
            padding: 16,
            overflow: "auto",
            fontSize: 12,
            color: "#e2e8f0",
            minHeight: 280,
          }}
        >
          {dataJson || "Select a module or click an action above to inspect live platform data."}
        </pre>
      </main>
    </div>
  );
}

const inputStyle: React.CSSProperties = {
  background: "#0f172a",
  border: "1px solid #334155",
  borderRadius: 8,
  padding: "10px 12px",
  color: "#f8fafc",
  fontSize: 14,
};

const btnStyle: React.CSSProperties = {
  background: "#0f766e",
  border: "none",
  borderRadius: 8,
  padding: "10px 14px",
  color: "#ffffff",
  fontWeight: 600,
  fontSize: 13,
  cursor: "pointer",
};
