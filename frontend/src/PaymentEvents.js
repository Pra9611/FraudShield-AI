import { createElement as h, useEffect, useState } from "react";

export const PAGE_SIZE = 25;
const REFRESH_MS = 10000;

const methodLabels = {
  card: "Card", upi: "UPI", net_banking: "Net banking", wallet: "Wallet",
  bank_transfer: "Bank transfer", cash: "Cash", other: "Other",
};
const paymentLabels = {
  authorized: "Authorized", paid: "Paid", failed: "Failed",
  refunded: "Refunded", disputed: "Disputed",
};

const eventDate = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "short", timeZone: "UTC",
});

// Amounts arrive as decimal strings; preserve all decimal digits.
export function formatPaymentAmount(value, currency) {
  if (typeof value !== "string" || !/^\d+(?:\.\d{1,4})?$/.test(value)) return "—";
  const [integer, decimals = ""] = value.split(".");
  const fraction = decimals.replace(/0+$/, "").padEnd(2, "0");
  const exact = BigInt(integer).toLocaleString("en-IN") + "." + fraction;
  return (typeof currency === "string" ? currency + " " : "") + exact;
}

export function formatPaymentDate(value) {
  if (typeof value !== "string") return "—";
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? eventDate.format(timestamp) : "—";
}

export function parsePaymentPage(data) {
  if (!Array.isArray(data?.events)) {
    throw new Error("Unexpected payment events response");
  }
  return {
    rows: data.events.slice(0, PAGE_SIZE),
    hasNext: data.events.length > PAGE_SIZE,
  };
}

export function paymentPagePath(page) {
  return "/merchant/payment-events?limit=" + (PAGE_SIZE + 1) +
    "&offset=" + (page * PAGE_SIZE);
}

function PaymentBadge({ value, labels, className = "" }) {
  return h("span", { className: ("fs-payment-badge " + className).trim() },
    labels[value] ?? "Unknown");
}

function PaymentEventTable({ rows }) {
  const headers = ["Payment / Event ID", "Amount", "Method", "Payment status", "Occurred (UTC)", "Analysis"];
  return h("div", { className: "fs-table-wrap fs-payment-table-wrap" },
    h("table", { className: "fs-table fs-payment-table", "aria-label": "Received payment events" },
      h("thead", null, h("tr", null,
        headers.map(title => h("th", { key: title, scope: "col" }, title)))),
      h("tbody", null, rows.map(row =>
        h("tr", { key: row.event_id },
          h("td", { className: "fs-payment-ref" },
            h("strong", { className: "fs-payment-id" }, row.payment_id ?? "—"),
            h("small", { className: "fs-payment-subid" }, row.event_id ?? "—")),
          h("td", { className: "fs-payment-amount" },
            formatPaymentAmount(row.amount, row.currency)),
          h("td", null, methodLabels[row.payment_method] ?? "Unknown"),
          h("td", null, h(PaymentBadge, {
            value: row.payment_status, labels: paymentLabels
          })),
          h("td", null, formatPaymentDate(row.occurred_at)),
          h("td", null,
            h("div", { className: "fs-payment-analysis" },
              h(PaymentBadge, {
                value: row.mode, labels: { test: "Test Mode", live: "Live" },
                className: row.mode === "test" ? "fs-payment-test" : "",
              }),
              h(PaymentBadge, {
                value: row.scoring_status, labels: { not_scored: "Not Scored" },
                className: "fs-payment-unscored",
              }))
          )
        )
      ))
    )
  );
}

export default function PaymentEvents({ token, onLogout, request }) {
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [snapshot, setSnapshot] = useState(null);

  // Scope even cached display data to the active login and page.
  const current = snapshot?.token === token &&
    snapshot?.page === page && snapshot?.revision === revision ? snapshot : null;
  const rows = current?.rows ?? [];
  const isLoading = current === null;

  useEffect(() => {
    let active = true;
    let timer;
    const controller = new AbortController();

    async function load() {
      try {
        const data = await request(paymentPagePath(page), token, {
          cache: "no-store",
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
        });
        const parsed = parsePaymentPage(data);
        if (!active) return;
        setSnapshot({ token, page, revision, ...parsed, error: "" });
      } catch (error) {
        if (!active) return;
        if (error.status === 401) {
          active = false;
          onLogout();
          return;
        }
        setSnapshot({
          token, page, revision, rows: [], hasNext: false,
          error: error.message || "Could not load payment events.",
        });
      } finally {
        // Only the latest page polls. Older pages are loaded on demand.
        if (active && page === 0) timer = setTimeout(load, REFRESH_MS);
      }
    }

    load();
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [token, page, revision, request, onLogout]);

  const hasError = !!current?.error;
  const rangeText = isLoading || hasError
    ? "Page " + (page + 1)
    : rows.length
      ? "Showing " + (page * PAGE_SIZE + 1) + "–" + (page * PAGE_SIZE + rows.length) + " events"
      : "No events on this page";

  return h("section", { className: "fs-panel fs-payments", "aria-busy": isLoading },
    h("div", { className: "fs-payment-toolbar" },
      h("div", null,
        h("h2", null, "Received payments"),
        h("p", { className: "fs-muted" },
          page === 0 ? "Latest events · automatically refreshes every 10 seconds" : "Earlier events")
      ),
      h("button", {
        type: "button",
        className: "fs-payment-action",
        disabled: isLoading,
        onClick: () => setRevision(value => value + 1),
      }, "Refresh")
    ),
    h("p", { className: "fs-payment-notice" },
      "Test-mode records are not verified payment activity or scored for fraud. They are excluded from fraud analytics and forecasting."
    ),
    isLoading
      ? h("div", { className: "fs-empty fs-payment-state", role: "status" }, "Loading payment events…")
      : hasError
        ? h("div", { className: "fs-error", role: "alert" }, "Payment events could not be loaded: " + current.error)
        : rows.length
          ? h(PaymentEventTable, { rows })
          : h("div", { className: "fs-empty fs-payment-state", role: "status" },
              page === 0 ? "No payment events received yet." : "No more payment events."),
    h("div", { className: "fs-payment-pager" },
      h("span", { className: "fs-muted", role: "status" }, rangeText),
      h("div", { className: "fs-payment-pager-actions" },
        h("button", {
          type: "button", className: "fs-payment-action", disabled: page === 0 || isLoading,
          onClick: () => setPage(value => Math.max(0, value - 1)),
        }, "Previous"),
        h("button", {
          type: "button", className: "fs-payment-action", disabled: isLoading || !current?.hasNext,
          onClick: () => setPage(value => value + 1),
        }, "Next")
      )
    )
  );
}
