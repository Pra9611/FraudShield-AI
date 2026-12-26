import getpass
import json
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8000"


def call(method, path, body=None, headers=None):
    request = Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Content-Type": "application/json",
            **(headers or {})
        },
        method=method
    )

    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}

    except HTTPError as error:
        return error.code, {}


def expect(actual, expected, label):
    if actual != expected:
        raise RuntimeError(
            f"{label}: expected HTTP {expected}, got {actual}"
        )

    print("PASS:", label, actual)


def main():
    file = next(
        (ROOT / "data" / "processed").glob("transaction_events.json*")
    )

    with file.open(encoding="utf-8") as events:
        event = json.loads(events.readline())

    event.pop("TransactionID", None)
    event.pop("user_id", None)

    status, auth = call("POST", "/auth/login", {
        "email": input("Email: "),
        "password": getpass.getpass("Password: ")
    })

    expect(status, 200, "Login")

    bearer = {
        "Authorization": "Bearer " + auth["access_token"]
    }

    run_id = uuid.uuid4().hex
    idem = {"Idempotency-Key": "merchant-test-" + run_id}

    status, _ = call("POST", "/merchant/transactions", event, idem)

    expect(status, 401, "Missing API key rejected")

    status, created = call("POST", "/merchant/keys", {
        "name": "Integration test " + run_id[:8]
    }, bearer)

    expect(status, 201, "API key created")

    key_id = created["key_id"]

    merchant = {
        **idem,
        "X-API-Key": created["api_key"]
    }

    try:
        status, listed = call(
            "GET", "/merchant/keys", headers=bearer
        )

        expect(status, 200, "List API keys")

        keys = listed["keys"]

        if not any(row["key_id"] == key_id for row in keys):
            raise RuntimeError("Created key missing from list")

        if created["api_key"] in json.dumps(listed) or any(
            "key_hash" in row for row in keys
        ):
            raise RuntimeError("Secret exposed in key list")

        print("PASS: Key list hides secrets")

        status, first = call(
            "POST", "/merchant/transactions", event, merchant
        )

        expect(status, 202, "Transaction queued")

        transaction_id = first["transaction_id"]

        status, second = call(
            "POST", "/merchant/transactions", event, merchant
        )

        expect(status, 202, "Idempotent retry")

        if second["transaction_id"] != transaction_id:
            raise RuntimeError("Duplicate transaction created")

        print("PASS: Same transaction ID", transaction_id)

        status, _ = call(
            "GET",
            "/merchant/keys",
            headers={"X-API-Key": created["api_key"]}
        )

        if status not in (401, 403):
            raise RuntimeError(
                f"Merchant key accessed management API: HTTP {status}"
            )

        print("PASS: Merchant key cannot manage keys")

    finally:
        status, _ = call(
            "DELETE", "/merchant/keys/" + key_id, headers=bearer
        )

        if status != 204:
            print("WARNING: Test key needs manual revocation. Key ID:", key_id)

        expect(status, 204, "Test key revoked")

    status, _ = call(
        "POST", "/merchant/transactions", event, merchant
    )

    expect(status, 401, "Revoked API key rejected")

    print("All merchant integration checks passed.")
    print("Check the dashboard for processed transaction:", transaction_id)


if __name__ == "__main__":
    main()