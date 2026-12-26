"""FraudShield AI - one local Razorpay sandbox checkout, no live charges.

Run in a normal PowerShell terminal:
    python razorpay_test_checkout.py

Requires the already-installed FraudShield payment-events endpoint on localhost.
Credentials are read privately at runtime, never written to disk. Provider
verification uses authenticated HTTPS reads, not browser callbacks. This is a
local test connector, not a live webhook or a fraud scoring integration.
"""
import argparse
import base64
import getpass
import json
import re
import sys
import time
import uuid
import warnings
import webbrowser
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    Request, build_opener, HTTPRedirectHandler, ProxyHandler
)

RZP = "https://api.razorpay.com/v1"
FS = "http://127.0.0.1:8000"
AMOUNT = 49900
CURRENCY = "INR"
REFERENCE_PREFIX = "fs-test-"
METHODS = {
    "card": "card", "upi": "upi", "netbanking": "net_banking",
    "wallet": "wallet", "bank_transfer": "bank_transfer",
    "cash": "cash",
}


class Stop(Exception):
    pass


class ApiError(Stop):
    def __init__(self, label, status):
        self.status = status
        super().__init__(f"{label}: HTTP {status}")


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Don't forward credentials to redirects or proxy localhost traffic.
REMOTE = build_opener(NoRedirects())
LOCAL = build_opener(ProxyHandler({}), NoRedirects())


def call(opener, base, method, path, headers, label, body=None):
    req = Request(
        base + path, method=method,
        headers={"Accept": "application/json",
                 "Content-Type": "application/json", **headers},
        data=json.dumps(body).encode("utf-8") if body is not None else None,
    )
    try:
        with opener.open(req, timeout=20) as response:
            status = response.status
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise Stop(label + ": response too large")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise Stop(label + ": unexpected response")
        return status, result
    except HTTPError as err:
        # Never display full provider responses: they may include personal data.
        err.close()
        raise ApiError(label, err.code) from None
    except (URLError, TimeoutError, OSError):
        raise Stop(label + ": connection failed or timed out") from None
    except (ValueError, UnicodeError):
        raise Stop(label + ": invalid response") from None


def hidden(prompt):
    if not sys.stdin.isatty():
        raise Stop("Use a normal interactive PowerShell terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except getpass.GetPassWarning:
            raise Stop("Hidden input unavailable. Open a normal PowerShell terminal.") from None


def test_credentials(key, secret):
    if not re.fullmatch(r"rzp_test_[A-Za-z0-9]+", key):
        raise Stop("Only Razorpay rzp_test_ Key IDs are allowed. Live keys are blocked.")
    if not secret:
        raise Stop("Razorpay Key Secret is required.")
    token = base64.b64encode(f"{key}:{secret}".encode()).decode("ascii")
    return {"Authorization": "Basic " + token}


def merchant_credentials():
    key = hidden("FraudShield Merchant API Key (fs_test_...): ")
    if not re.fullmatch(r"fs_test_[a-f0-9]{64}", key):
        raise Stop("Paste the complete active FraudShield fs_test_ key, not its prefix.")
    return {"X-API-Key": key}


def require(ok, message):
    if not ok:
        raise Stop(message)


def valid_id(value, prefix):
    return isinstance(value, str) and bool(re.fullmatch(prefix + r"[A-Za-z0-9]+", value))


def checkout_url(value):
    require(isinstance(value, str), "Checkout URL missing.")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    require(parsed.scheme == "https" and
            (host == "rzp.io" or host == "razorpay.com" or host.endswith(".razorpay.com")) and
            parsed.username is None and parsed.password is None and
            parsed.port in (None, 443),
            "Unexpected checkout URL. Not opening it.")
    return value


def check_link(link, link_id, expected_ref=None):
    require(link.get("id") == link_id and valid_id(link_id, "plink_"),
            "Payment link ID mismatch.")
    reference = link.get("reference_id")
    require(isinstance(reference, str) and
            re.fullmatch(REFERENCE_PREFIX + r"[a-f0-9]{32}", reference),
            "This is not a payment link created by this FraudShield test script.")
    if expected_ref is not None:
        require(reference == expected_ref, "Payment link reference mismatch.")
    require(link.get("amount") == AMOUNT and link.get("currency") == CURRENCY
            and link.get("accept_partial") is False,
            "Payment link amount, currency or partial payment setting mismatch.")


def verify_paid(rzp, link, link_id):
    check_link(link, link_id)
    if link.get("status") in ("expired", "cancelled"):
        raise Stop("Test link expired or was cancelled. No record was submitted.")
    if link.get("status") != "paid":
        return None
    # Confirm the entire amount was paid and fetch the linked captured payment.
    require(link.get("amount_paid") == AMOUNT, "Paid amount mismatch.")
    items = link.get("payments")
    if not isinstance(items, list):
        return None
    captured = [p for p in items if isinstance(p, dict)
                and p.get("status") == "captured" and p.get("amount") == AMOUNT]
    if not captured:
        return None
    require(len(captured) == 1, "Unexpected multiple captured payments.")
    pid = captured[0].get("payment_id")
    require(valid_id(pid, "pay_"), "Payment ID missing or invalid.")
    _, p = rzp("GET", "/payments/" + pid)
    require(p.get("id") == pid and p.get("entity") == "payment",
            "Payment identity mismatch.")
    require(p.get("amount") == AMOUNT and p.get("currency") == CURRENCY,
            "Provider payment amount or currency mismatch.")
    # Link membership is established by the authenticated link response.
    # Additionally enforce order match when Razorpay provides a link order ID.
    if link.get("order_id"):
        require(p.get("order_id") == link["order_id"], "Payment order mismatch.")
    if p.get("status") != "captured" or p.get("captured") is not True:
        return None
    require(p.get("amount_refunded") == 0, "Payment is refunded; not importing as paid.")
    created = p.get("created_at")
    require(type(created) is int and created > 0, "Provider timestamp missing.")
    occurred = datetime.fromtimestamp(created, timezone.utc)
    require(occurred <= datetime.now(timezone.utc) + timedelta(minutes=5),
            "Provider timestamp is unexpectedly in the future.")
    return {
        "event_id": "rzp_test:" + pid + ":captured",
        "payment_id": pid,
        "amount": format(Decimal(p["amount"]) / Decimal(100), ".2f"),
        "currency": CURRENCY,
        # Razorpay payment creation time, not a claimed capture timestamp.
        "occurred_at": occurred.isoformat(),
        "payment_method": METHODS.get(p.get("method"), "other"),
        "payment_status": "paid",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", metavar="plink_ID", help="Check an existing link from this script")
    args = parser.parse_args()
    if args.resume and not valid_id(args.resume, "plink_"):
        raise Stop("Invalid payment link ID.")
    print("=== FraudShield AI | Razorpay TEST checkout ===")
    print("INR 499.00 sandbox payment only. No real cards or UPI accounts.")
    print("No database configuration or passwords will be changed.")
    call(LOCAL, FS, "GET", "/health", {}, "FraudShield local API")
    key = hidden("Razorpay Test Key ID: ")
    secret = hidden("Razorpay Test Key Secret: ")
    auth = test_credentials(key, secret)
    del key, secret

    def rzp(method, path, body=None):
        return call(REMOTE, RZP, method, path, auth, "Razorpay", body)

    rzp("GET", "/payments?count=1")
    merchant = merchant_credentials()
    if args.resume:
        link_id = args.resume
        _, link = rzp("GET", "/payment_links/" + link_id)
        check_link(link, link_id)
        ref = link["reference_id"]
    else:
        print("Creating one private test payment link. No notifications will be sent.")
        ref = REFERENCE_PREFIX + uuid.uuid4().hex
        print("Test reference:", ref)
        _, link = rzp("POST", "/payment_links", {
            "amount": AMOUNT, "currency": CURRENCY, "accept_partial": False,
            "reference_id": ref, "description": "FraudShield AI TEST checkout",
            "expire_by": int(time.time()) + 1800,
            "notify": {"sms": False, "email": False},
            "reminder_enable": False,
        })
        link_id = link.get("id")
        check_link(link, link_id, ref)
    print("Payment link ID:", link_id)
    print("To resume later, run this same script with --resume " + link_id)
    if link.get("status") not in ("paid", "cancelled", "expired"):
        url = checkout_url(link.get("short_url"))
        print("Checkout:", url)
        print("Use ONLY Razorpay's documented TEST card or mock payment option.")
        print("Official test card guide: https://razorpay.com/docs/payments/payments/test-card-details/")
        try:
            webbrowser.open(url)
        except Exception:
            print("Open the checkout URL manually in your browser.")
        print("Waiting for Razorpay to confirm capture (up to 15 minutes)...")
    deadline = time.monotonic() + 900
    while True:
        check_link(link, link_id, ref)
        event = verify_paid(rzp, link, link_id)
        if event is not None:
            break
        if time.monotonic() >= deadline:
            raise Stop("No confirmed captured payment yet. Use --resume with the printed link ID.")
        time.sleep(5)
        _, link = rzp("GET", "/payment_links/" + link_id)

    print("Razorpay TEST payment verified:", event["payment_id"])
    print("Amount: INR", event["amount"], "| Method:", event["payment_method"])
    try:
        status, saved = call(LOCAL, FS, "POST", "/merchant/payment-events", merchant,
                             "FraudShield payment event", event)
    except ApiError as e:
        if e.status != 401:
            raise
        print("Merchant key rejected. Paste an active key from the same FraudShield account.")
        merchant = merchant_credentials()
        status, saved = call(LOCAL, FS, "POST", "/merchant/payment-events", merchant,
                             "FraudShield payment event", event)
    require(status in (200, 201) and saved.get("event_id") == event["event_id"]
            and saved.get("payment_id") == event["payment_id"]
            and saved.get("mode") == "test"
            and saved.get("scoring_status") == "not_scored"
            and saved.get("risk_score") is None,
            "Unexpected FraudShield response. Do not assume the event was imported.")
    print("SUCCESS: FraudShield TEST event " + ("already saved." if status == 200 else "saved."))
    print("Open http://localhost:5173 and select Payment Events.")
    print("This is a provider-verified SANDBOX payment, not a real charge or fraud prediction.")


if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        print("STOP:", exc)
        print("No live payment was requested. If a link ID was printed, use --resume to retry it.")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped. If a link ID was printed, use --resume to continue.")
        sys.exit(130)
    except (EOFError, TypeError, ValueError, OverflowError, OSError):
        print("STOP: Unexpected input or provider response. If printed, keep the link ID for --resume.")
        sys.exit(1)
