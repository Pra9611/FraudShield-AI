import { useState } from "react";
import "./App.css";
import Dashboard from "./Dashboard";

const API = "http://127.0.0.1:8000";

export default function App() {
  const [signup, setSignup] = useState(false);
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [token, setToken] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();

    const form = e.currentTarget;
    const payload = Object.fromEntries(new FormData(form));

    setLoading(true);
    setMessage("");

    try {
      const response = await fetch(
        `${API}/auth/${signup ? "register" : "login"}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(
          typeof data.detail === "string"
            ? data.detail
            : "Request failed"
        );
      }

      if (signup) {
        form.reset();
        setSignup(false);
        setMessage("Account created. Please sign in.");
      } else {
        if (!data.access_token) {
          throw new Error("Access token missing");
        }
        setToken(data.access_token);
      }
    } catch (error) {
      setMessage(error.message);
    } finally {
      setLoading(false);
    }
  }

  if (token) {
  return (
    <Dashboard
      token={token}
      onLogout={() => setToken("")}
    />
    );
  }

  return (
    <main className="auth-page">
      <div className="auth-card">
        <h1>FraudShield AI</h1>
        <p>Intelligent Fraud Detection Platform</p>

        <h2>{signup ? "Create Account" : "Welcome Back"}</h2>

        <form onSubmit={handleSubmit} key={String(signup)}>
          {signup && (
            <input
              name="full_name"
              placeholder="Full Name"
              aria-label="Full Name"
              required
            />
          )}

          <input
            type="email"
            name="email"
            placeholder="Email Address"
            aria-label="Email Address"
            required
          />

          <input
            type="password"
            name="password"
            placeholder="Password"
            aria-label="Password"
            required
          />

          {signup && (
            <input
              type="password"
              name="confirm_password"
              placeholder="Confirm Password"
              aria-label="Confirm Password"
              required
            />
          )}

          <button type="submit" disabled={loading}>
            {loading
              ? "Please wait..."
              : signup ? "Sign Up" : "Sign In"}
          </button>
        </form>

        <p role="status">{message}</p>

        <button
          className="switch-button"
          disabled={loading}
          onClick={() => {
            setSignup(!signup);
            setMessage("");
          }}
        >
          {signup
            ? "Already have an account? Sign In"
            : "New user? Create Account"}
        </button>
      </div>
    </main>
  );
}