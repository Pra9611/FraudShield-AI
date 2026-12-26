"""Smoke test against the user's local FraudShield API.

Creates one explicitly test-mode payment event; leaves it in the test event table.
A temporary API key is revoked in finally. No password/key/token is printed.
"""
import getpass
import json
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

API = "http://127.0.0.1:8000"
PATH = "/merchant/payment-events"


def call(method, path, body=None, headers=None):
    req = Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **(headers or {})},
        method=method,
    )
    try:
        with urlopen(req, timeout=15) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else {}
    except HTTPError as error:
        return error.code, {}


def expect(actual, expected, label):
    if actual != expected:
        raise RuntimeError(f"{label}: expected HTTP {expected}, got {actual}")
    print("PASS:", label, actual)


def require(ok, description):
    if not ok:
        raise RuntimeError(description)
    print("PASS:", description)


def main():
    status, auth = call("POST", "/auth/login", {
        "email": input("Email: "),
        "password": getpass.getpass("Password: "),
    })
    expect(status, 200, "Login")
    bearer = {"Authorization": "Bearer " + auth["access_token"]}

    run = uuid.uuid4().hex
    event = {
        "event_id": "evt_test_" + run,
        "payment_id": "pay_test_" + run,
        "amount": "499.00",
        "currency": "INR",
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "payment_method": "upi",
        "payment_status": "paid",
        "customer_ref": str(uuid.uuid4()),
    }

    status, _ = call("POST", PATH, event)
    expect(status, 401, "Missing API key rejected")

    status, key = call("POST", "/merchant/keys", {"name": "Payment event test " + run[:8]}, bearer)
    expect(status, 201, "Temporary test key created")
    merchant = {"X-API-Key": key["api_key"]}
    key_id = key["key_id"]

    try:
        status, first = call("POST", PATH, event, merchant)
        expect(status, 201, "Payment event accepted")
        require(
            first["event_id"] == event["event_id"] and
            first["amount"] == "499.0000" and
            first["mode"] == "test" and
            first["scoring_status"] == "not_scored" and
            first["risk_score"] is None,
            "Test event stored without invented fraud score",
        )

        status, second = call("POST", PATH, event, merchant)
        expect(status, 200, "Idempotent retry")
        require(first["received_at"] == second["received_at"], "Retry returned the original event")

        status, _ = call("POST", PATH, {**event, "amount": "500"}, merchant)
        expect(status, 409, "Conflicting event rejected")

        status, _ = call("POST", PATH, {**event, "amount": "-1"}, merchant)
        expect(status, 422, "Invalid amount rejected")

        status, _ = call("GET", PATH, headers=merchant)
        require(status in (401, 403), "Write-only API key cannot list raw events")

        # Pages are ordered newest first; the test event should be near the top.
        status, listing = call("GET", PATH + "?limit=100", headers=bearer)
        expect(status, 200, "JWT-authenticated merchant can list received events")
        require(
            sum(r["event_id"] == event["event_id"] for r in listing["events"]) == 1,
            "Exactly one copy of the recent test event is visible",
        )
    finally:
        status, _ = call("DELETE", "/merchant/keys/" + key_id, headers=bearer)
        if status != 204:
            print("WARNING: Revoke the temporary test key in the Merchant API page.")
        expect(status, 204, "Temporary test key revoked")

    status, _ = call("POST", PATH, event, merchant)
    expect(status, 401, "Revoked test key rejected")
    print("All payment event checks passed.")
    print("Saved TEST event:", event["event_id"])
    print("This is only a test event. No real payment or fraud prediction occurred.")


if __name__ == "__main__":
    main()
