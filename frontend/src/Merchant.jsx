import { useEffect, useState } from "react";
import "./Merchant.css";

const API = "http://127.0.0.1:8000/merchant";
const LIMIT = 50;

async function request(path, token, options = {}) {
  const response = await fetch(API + path, {
    ...options,
    cache: "no-store",
    headers: {
      Authorization: ["Bearer", token].join(" "),
      "Content-Type": "application/json"
    }
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));

    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : `Request failed (HTTP ${response.status})`
    );
  }

  return response.status === 204 ? null : response.json();
}

const date = value =>
  value ? new Date(value).toLocaleString("en-IN") : "—";

const keyStatus = key =>
  key.revoked_at
    ? "Revoked"
    : Date.parse(key.expires_at) <= Date.now()
      ? "Expired"
      : "Active";


export default function Merchant({ token }) {

  const [rows, setRows] = useState([]);
  const [name, setName] = useState("");
  const [secret, setSecret] = useState("");
  const [reveal, setReveal] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    request(`/keys?limit=${LIMIT}&offset=${offset}`, token, {
      signal: controller.signal
    })
      .then(data => {
        if (!controller.signal.aborted) {
          setRows(data.keys);
        }
      })
      .catch(error => {
        if (!controller.signal.aborted) {
          setError(error.message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();

  }, [token, offset, version]);


  function reload(nextOffset = offset) {
    setLoading(true);
    setOffset(nextOffset);
    setVersion(v => v + 1);
  }


  async function createKey(event) {
    event.preventDefault();

    if (busy || secret || !name.trim()) return;

    setBusy(true);
    setError("");
    setMessage("");

    try {
      const result = await request("/keys", token, {
        method: "POST",
        body: JSON.stringify({
          name: name.trim()
        })
      });

      setSecret(result.api_key);
      setReveal(false);
      setName("");
      reload(0);

    } catch (error) {
      setError(error.message);

    } finally {
      setBusy(false);
    }
  }


  async function revokeKey(key) {

    if (
      busy ||
      secret ||
      !window.confirm(`Revoke "${key.name}"? New requests using this key will be rejected.`)
    ) return;

    setBusy(true);
    setError("");
    setMessage("");

    try {
      await request("/keys/" + key.key_id, token, {
        method: "DELETE"
      });

      setSecret("");
      setReveal(false);
      setMessage("API key revoked.");
      reload();

    } catch (error) {
      setError(error.message);

    } finally {
      setBusy(false);
    }
  }


  async function copyKey() {
    try {
      await navigator.clipboard.writeText(secret);

      setMessage(
        "API key copied. Store it securely on your server."
      );

    } catch {
      setError(
        "Clipboard unavailable. Reveal the key to copy it manually."
      );
    }
  }


  return (
    <section className="mk-shell">

      <div className="mk-intro">
        <div>
          <h2>Merchant API</h2>

          <p>
            Connect your backend to FraudShield AI using sandbox API keys.
          </p>
        </div>

        <button
          type="button"
          className="mk-secondary"
          disabled={loading || busy}
          onClick={() => {
            setError("");
            reload();
          }}
        >
          Reload Keys
        </button>
      </div>


      <article className="mk-panel">

        <h3>Create API Key</h3>

        <form className="mk-form" onSubmit={createKey}>

          <label htmlFor="merchant-key-name">
            Key Name
          </label>

          <div className="mk-row">

            <input
              id="merchant-key-name"
              value={name}
              onChange={e => setName(e.target.value)}
              placeholder="Checkout sandbox"
              maxLength={80}
              required
            />

            <button
              className="mk-primary"
              disabled={busy || !!secret || !name.trim()}
            >
              {busy ? "Please wait..." : "Generate Key"}
            </button>

          </div>
        </form>

        <p className="mk-muted">
          Keys can submit compatible transactions only.
          Valid for 90 days unless revoked.
        </p>

      </article>


      {secret && (
        <article className="mk-panel mk-secret">

          <h3>Your New API Key</h3>

          <p>
            Save this key now. It will not appear again
            after you dismiss this panel.
          </p>

          <code>
            {reveal
              ? secret
              : "••••••••••••••••••••••••••••••••"}
          </code>

          <div className="mk-row">

            <button
              className="mk-primary"
              onClick={copyKey}
            >
              Copy API Key
            </button>

            <button
              className="mk-secondary"
              onClick={() => setReveal(v => !v)}
            >
              {reveal ? "Hide" : "Reveal"}
            </button>

            <button
              className="mk-secondary"
              onClick={() => {
                setSecret("");
                setReveal(false);
              }}
            >
              Dismiss
            </button>

          </div>
        </article>
      )}


      {error && (
        <p className="mk-feedback mk-danger" role="alert">
          {error}
        </p>
      )}

      {message && (
        <p className="mk-feedback" role="status">
          {message}
        </p>
      )}


      <article className="mk-panel">

        <h3>API Keys</h3>

        <div className="mk-scroll">

          <table className="mk-table">

            <thead>
              <tr>
                <th>Name</th>
                <th>Key Prefix</th>
                <th>Expires</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>

            <tbody>
              {loading ? (
                <tr>
                  <td colSpan="5">Loading keys...</td>
                </tr>

              ) : !rows.length ? (
                <tr>
                  <td colSpan="5">No API keys on this page.</td>
                </tr>

              ) : rows.map(key => {

                const status = keyStatus(key);

                return (
                  <tr key={key.key_id}>

                    <td>{key.name}</td>

                    <td>
                      <code>{key.key_prefix}…</code>
                    </td>

                    <td>{date(key.expires_at)}</td>

                    <td>
                      <span className={`mk-status ${status.toLowerCase()}`}>
                        {status}
                      </span>
                    </td>

                    <td>
                      <button
                        className="mk-revoke"
                        disabled={busy || !!secret || !!key.revoked_at}
                        onClick={() => revokeKey(key)}
                      >
                        Revoke
                      </button>
                    </td>

                  </tr>
                );
              })}
            </tbody>

          </table>

        </div>

        <div className="mk-pagination">

          <button
            className="mk-secondary"
            disabled={loading || busy || offset === 0}
            onClick={() => reload(Math.max(0, offset - LIMIT))}
          >
            Previous
          </button>

          <span>
            Page {Math.floor(offset / LIMIT) + 1}
          </span>

          <button
            className="mk-secondary"
            disabled={loading || busy || rows.length < LIMIT}
            onClick={() => reload(offset + LIMIT)}
          >
            Next
          </button>

        </div>

      </article>


      <article className="mk-panel">

        <h3>Integration Endpoint</h3>

        <code className="mk-endpoint">
          POST /merchant/transactions
        </code>

        <p className="mk-muted">
          Send model-compatible feature JSON from your server.
          Include X-API-Key and a unique Idempotency-Key for each
          logical transaction. Reuse the same idempotency key
          when retrying that transaction.
        </p>

        <p className="mk-muted">
          Use sandbox data only. Never place secret API keys
          in public frontend code or send card credentials.
        </p>

      </article>

    </section>
  );
}