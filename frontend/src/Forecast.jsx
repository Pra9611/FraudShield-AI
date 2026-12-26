import { useEffect, useState } from "react";
import "./Forecast.css";

const format = (value) =>
  value == null ? "—" : Number(value).toLocaleString("en-IN");

function ForecastChart({ title, metric, report }) {
  const rows = report.history.map((row) => ({
    day: row.day,
    value: row[metric],
    future: false
  }));

  if (report.prediction) {
    rows.push({
      day: report.forecast_date,
      value: report.prediction[metric],
      future: true
    });
  }

  const max = Math.max(1, ...rows.map((row) => row.value));

  return (
    <article className="fc-panel">
      <h3>{title}</h3>

      <div className="fc-scroll">
        <div className="fc-chart">
          {rows.map((row) => (
            <div className="fc-column" key={row.day}>
              <div className="fc-track">
                <div
                  className={`fc-bar ${row.future ? "fc-future" : ""}`}
                  style={{
                    height: `${(row.value / max) * 100}%`
                  }}
                  title={`${row.day}: ${row.value}`}
                >
                  <span>{format(row.value)}</span>
                </div>
              </div>

              <small>{row.day.slice(5)}</small>
            </div>
          ))}
        </div>
      </div>

      <div className="fc-legend">
        <span>Observed</span>
        {report.prediction && <span>Forecast</span>}
      </div>
    </article>
  );
}

export default function Forecast({ token }) {
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    async function loadForecast() {
      setLoading(true);
      setError("");
      setReport(null);

      try {
        const response = await fetch(
          "http://127.0.0.1:8000/forecast/activity",
          {
            headers: {
              Authorization: ["Bearer", token].join(" ")
            },
            signal: controller.signal,
            cache: "no-store"
          }
        );

        if (!response.ok) {
          throw new Error(
            response.status === 401
              ? "Session expired. Please sign in again."
              : `Forecast unavailable (${response.status})`
          );
        }

        const data = await response.json();

        if (!controller.signal.aborted) {
          setReport(data);
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(err.message);
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    loadForecast();

    return () => controller.abort();
  }, [token, attempt]);

  const prediction = report?.prediction;

  return (
    <section className="fc-shell">
      <div className="fc-heading">
        <div>
          <h2>Transaction Forecasting</h2>
          <p>Account-specific activity · UTC</p>
        </div>

        <button
          disabled={loading}
          onClick={() => setAttempt((value) => value + 1)}
        >
          Reload Report
        </button>
      </div>

      {loading && (
        <div className="fc-panel" role="status">
          Loading forecast...
        </div>
      )}

      {error && (
        <div className="fc-panel" role="alert">
          {error}
        </div>
      )}

      {report && (
        <>
          <p className="fc-note">
            Based on {report.observed_days} of{" "}
            {report.required_days} required completed days.
            Dataset replay excluded. Records may include tests.
          </p>

          {!prediction && (
            <article className="fc-panel" role="status">
              <h3>Insufficient historical data</h3>
              <p>
                Forecasting requires 28 consecutive completed
                days with transaction activity.
              </p>

              <progress
                value={report.observed_days}
                max={report.required_days}
                style={{ width: "100%" }}
              />
            </article>
          )}

          <div className="fc-metrics">
            <article className="fc-panel fc-metric">
              <small>Predicted Transactions</small>
              <h2>{format(prediction?.transactions)}</h2>
            </article>

            <article className="fc-panel fc-metric">
              <small>Estimated Flagged Count</small>
              <h2>{format(prediction?.flagged)}</h2>
            </article>

            <article className="fc-panel fc-metric">
              <small>Estimated Flagged Rate</small>
              <h2>
                {prediction?.flagged_rate != null
                  ? `${prediction.flagged_rate}%`
                  : "—"}
              </h2>
            </article>
          </div>

          {report.history.length > 0 && (
            <>
              <ForecastChart
                title="Transaction Volume"
                metric="transactions"
                report={report}
              />

              <ForecastChart
                title="Flagged Activity"
                metric="flagged"
                report={report}
              />
            </>
          )}

          <article className="fc-panel">
            <h3>Forecast Method</h3>
            <p>{report.method}</p>
            <p className="fc-muted">
              Target date: {report.forecast_date} (UTC).
              Flagged transactions are not confirmed fraud.
            </p>
          </article>
        </>
      )}
    </section>
  );
}