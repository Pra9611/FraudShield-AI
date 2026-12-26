import { useEffect, useRef, useState } from "react";
import "./Dashboard.css";
import Forecast from "./Forecast";
import Merchant from "./Merchant";
import PaymentEvents from "./PaymentEvents";

const API = "http://127.0.0.1:8000";

const format = (v) =>
  v == null ? "—" : Number(v).toLocaleString("en-IN");

const getRows = (data, key) => {
  const rows = Array.isArray(data)
    ? data
    : data?.[key] ?? data?.items ?? data?.data;

  if (!Array.isArray(rows))
    throw new Error("Unexpected " + key + " response");

  return rows;
};

async function request(path, token, options = {}) {
  const res = await fetch(API + path, {
    ...options,
    headers: {
      Authorization: `Bearer ${token}`,
      ...options.headers,
    },
  });

  const data = await res.json().catch(() => null);

  if (!res.ok) {
    const error = new Error(
      typeof data?.detail === "string"
        ? data.detail
        : `Request failed (${res.status})`
    );
    error.status = res.status;
    throw error;
  }

  return data;
}

// Reusable transaction table
function TransactionTable({ rows }) {
  return (
    <div className="fs-table-wrap">
      <table className="fs-table">
        <thead>
          <tr>
            <th>Transaction ID</th>
            <th>Amount</th>
            <th>Risk Score</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.transaction_id}>
              <td>#{t.transaction_id}</td>
              <td>{format(t.amount)}</td>
              <td>
                {t.risk_score == null
                  ? "—"
                  : Number(t.risk_score).toFixed(4)}
              </td>
              <td>
                <span className={
                  t.flagged === true
                    ? "fs-badge danger"
                    : "fs-badge success"
                }>
                  {t.flagged === true
                    ? "Flagged"
                    : t.flagged === false
                      ? "Not flagged"
                      : "Unknown"}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {!rows.length && (
        <div className="fs-empty">
          No transactions to display
        </div>
      )}
    </div>
  );
}

// Actual transaction activity chart
function ActivityChart({ transactions }) {
  const groups = {};

  transactions.forEach((t) => {
    const time = Date.parse(t.processed_at);
    if (!Number.isFinite(time)) return;

    const hour = Math.floor(time / 3600000) * 3600000;
    groups[hour] = (groups[hour] || 0) + 1;
  });

  const points = Object.entries(groups)
    .sort((a, b) => Number(a[0]) - Number(b[0]))
    .slice(-8);

  const max = Math.max(1, ...points.map((p) => p[1]));

  return (
    <section className="fs-panel">
      <h2>Transaction Activity</h2>
      <p className="fs-muted">Latest active hours in loaded records</p>

      {points.length ? (
        <div className="fs-chart">
          {points.map(([hour, count]) => (
            <div className="fs-column" key={hour}>
              <div className="fs-bar-space">
                <div
                  className="fs-bar"
                  title={`${new Date(Number(hour)).toLocaleString()}: ${count} transactions`}
                  style={{ height: `${count / max * 100}%` }}
                />
              </div>
              <small>{count}</small>
              <small>
                {new Date(Number(hour)).toLocaleTimeString(
                  [], { hour: "2-digit", minute: "2-digit" }
                )}
              </small>
            </div>
          ))}
        </div>
      ) : (
        <div className="fs-chart-empty">
          <span>▥</span>
          Waiting for transaction activity
        </div>
      )}
    </section>
  );
}

// Transaction ingestion with retry protection
function SubmitTransaction({ token, onLogout }) {
  const [payload, setPayload] = useState("");
  const [result, setResult] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const keys = useRef(new Map());

  async function submit(e) {
    e.preventDefault();
    if (busy || result) return;

    let body;

    try {
      body = JSON.parse(payload);

      if (!body || typeof body !== "object" || Array.isArray(body))
        throw new Error();
    } catch {
      setMessage("Enter a valid transaction JSON object.");
      return;
    }

    const identity = JSON.stringify(body);

    if (!keys.current.has(identity)) {
      keys.current.set(identity, crypto.randomUUID());
    }

    setBusy(true);
    setMessage("");

    try {
      const data = await request(
        "/ingestion/transactions",
        token,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": keys.current.get(identity),
          },
          body: identity,
          signal: AbortSignal.timeout(15000),
        }
      );

      setResult(data);
    } catch (error) {
      if (error.status === 401) onLogout();
      else setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="fs-panel">
      <h2>Submit Transaction</h2>
      <p className="fs-muted">
        Paste compatible model-feature JSON. Do not enter card credentials.
      </p>

      <form className="fs-submit" onSubmit={submit}>
        <textarea
          rows={12}
          value={payload}
          onChange={(e) => setPayload(e.target.value)}
          placeholder="Paste transaction JSON"
          aria-label="Transaction JSON"
          disabled={busy || !!result}
          required
        />

        <button disabled={busy || !!result}>
          {busy ? "Submitting..." : "Send Transaction"}
        </button>
      </form>

      {message && <p className="fs-error">{message}</p>}

      {result && (
        <div className="fs-result">
          <p>Transaction accepted: {result.transaction_id}</p>
          <p>Status: {result.status}</p>
          <button onClick={() => {
            setPayload("");
            setResult(null);
            keys.current.clear();
          }}>
            New Transaction
          </button>
        </div>
      )}
    </section>
  );
}

// Main dashboard
export default function Dashboard({ token, onLogout }) {
  const [page, setPage] = useState("Overview");
  const [analytics, setAnalytics] = useState({});
  const [transactions, setTransactions] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [profile, setProfile] = useState({});
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("All");
  const [live, setLive] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    let timer, retry, socket;
    let connected = false;

    const controller = new AbortController();

    const get = (path) =>
      request(path, token, {
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(12000),
        ]),
      });

    async function refresh() {
      try {
        const [a, t, p, f] = await Promise.all([
          get("/analytics"),
          get("/transactions"),
          get("/auth/me"),
          connected ? Promise.resolve(null) : get("/alerts"),
        ]);

        if (stopped) return;

        setAnalytics(a.analytics ?? a);
        setTransactions(getRows(t, "transactions"));
        setProfile(p.user ?? p);

        if (f && !connected)
          setAlerts(getRows(f, "alerts"));

        setError("");
      } catch (err) {
        if (stopped) return;

        if (err.status === 401) onLogout();
        else setError(err.message);
      } finally {
        if (!stopped) timer = setTimeout(refresh, 5000);
      }
    }

    function connect() {
      socket = new WebSocket(
        "ws://127.0.0.1:8000/ws/alerts"
      );

      socket.onopen = () => socket.send(token);

      socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);

          if (!stopped && Array.isArray(data.alerts)) {
            connected = true;
            setLive(true);
            setAlerts(data.alerts);
          }
        } catch {
          // Ignore malformed messages
        }
      };

      socket.onclose = (event) => {
        connected = false;

        if (!stopped) {
          setLive(false);

          if (event.code !== 1008)
            retry = setTimeout(connect, 3000);
        }
      };
    }

    refresh();
    connect();

    return () => {
      stopped = true;
      controller.abort();
      clearTimeout(timer);
      clearTimeout(retry);
      socket?.close();
    };
  }, [token, onLogout]);

  const total = analytics.total_transactions;
  const flagged = analytics.flagged_transactions;

  const rate = total > 0 && flagged != null
    ? Math.min(100, Math.max(0, flagged / total * 100))
    : null;

  const metrics = [
    ["Total Transactions", total, "⇄"],
    ["Flagged Transactions", flagged, "!"],
    ["Total Amount", analytics.total_amount, "∑"],
    ["Flagged Amount", analytics.flagged_amount, "◇"],
  ];

  const navigation = [
    ["Overview", "▦"],
    ["Transactions", "⇄"],
    ["Live Alerts", "◉"],
    ["Submit Transaction", "+"],
    ["Merchant API", "⚿"],
    ["Payment Events", "▤"],
    ["Forecasting", "↗"],
    ["Profile", "◎"],
  ];

  const filtered = transactions.filter((t) =>
    String(t.transaction_id).includes(search) &&
    (
      filter === "All" ||
      (filter === "Flagged"
        ? t.flagged === true
        : t.flagged === false)
    )
  );

  return (
    <div className="fs-shell">

      <aside className="fs-sidebar">
        <div className="fs-brand">
          <div className="fs-logo">F</div>
          <div>
            <strong>FraudShield AI</strong>
            <small>Risk Intelligence</small>
          </div>
        </div>

        <nav>
          {navigation.map(([name, icon]) => (
            <button
              key={name}
              className={page === name ? "selected" : ""}
              onClick={() => setPage(name)}
            >
              <span>{icon}</span> {name}
            </button>
          ))}
        </nav>

        <div className="fs-user">
          <strong>{profile.full_name ?? "User"}</strong>
          <small>{profile.role ?? "Account"}</small>
          <button onClick={onLogout}>Sign Out</button>
        </div>
      </aside>

      <main className="fs-main">
        <header className="fs-header">
          <div>
            <h1>
              {page === "Overview"
                ? "Fraud Intelligence"
                : page}
            </h1>
            <p>FraudShield AI</p>
          </div>

          <div className={live ? "fs-live online" : "fs-live"}>
            ● {live ? "Live Alerts" : "Polling"}
          </div>
        </header>

        {error && (
          <div className="fs-error">
            Data refresh failed: {error}
          </div>
        )}

        {page === "Overview" && (
          <>
            <div className="fs-kpis">
              {metrics.map(([name, value, icon]) => (
                <div className="fs-metric" key={name}>
                  <div className="fs-metric-head">
                    <p>{name}</p>
                    <span>{icon}</span>
                  </div>
                  <h2>{format(value)}</h2>
                </div>
              ))}
            </div>

            <div className="fs-middle">

              <ActivityChart transactions={transactions} />

              <section className="fs-panel">
                <h2>Risk Monitoring</h2>
                <p className="fs-muted">Flagged transaction rate</p>

                <div
                  className="fs-ring"
                  style={{ "--rate": `${rate ?? 0}%` }}
                >
                  <div>
                    <strong>
                      {rate == null ? "—" : `${rate.toFixed(1)}%`}
                    </strong>
                    <small>Flagged Rate</small>
                  </div>
                </div>

                <h3>Latest Alerts</h3>

                {alerts.length ? alerts.slice(0, 3).map((t) => (
                  <div className="fs-alert" key={t.transaction_id}>
                    <strong>#{t.transaction_id}</strong>
                    <span>Flagged</span>
                  </div>
                )) : (
                  <p className="fs-empty">No alerts to display</p>
                )}
              </section>

            </div>

            <section className="fs-panel">
              <div className="fs-panel-header">
                <h2>Recent Transactions</h2>
                <button onClick={() => setPage("Transactions")}>
                  View All →
                </button>
              </div>
              <TransactionTable rows={transactions.slice(0, 8)} />
            </section>
          </>
        )}

        {page === "Transactions" && (
          <section className="fs-panel">
            <div className="fs-filters">
              <input
                placeholder="Search Transaction ID"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option>All</option>
                <option>Flagged</option>
                <option>Not flagged</option>
              </select>
            </div>
            <TransactionTable rows={filtered} />
          </section>
        )}

        {page === "Live Alerts" && (
          <section className="fs-panel">
            <h2>Flagged Transactions</h2>
            <TransactionTable rows={alerts} />
          </section>
        )}

        <div hidden={page !== "Submit Transaction"}>
          <SubmitTransaction token={token} onLogout={onLogout} />
        </div>

        {page === "Forecasting" && <Forecast token={token} />}
        {page === "Merchant API" && <Merchant token={token} />}
        {page === "Payment Events" && (
          <PaymentEvents token={token} onLogout={onLogout} request={request} />
        )}
        {page === "Profile" && (
          <section className="fs-panel fs-profile">
            <h2>Account Information</h2>
            <p>Name: {profile.full_name ?? "—"}</p>
            <p>Email: {profile.email ?? "—"}</p>
            <p>Role: {profile.role ?? "—"}</p>
          </section>
        )}
      </main>
    </div>
  );
}