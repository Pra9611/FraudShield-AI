import json
import time
import uuid
import getpass
from pathlib import Path
from itertools import islice
from urllib.request import  Request, urlopen

API = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[1]

def post(path, payload, headers=None):
    request = Request(
        API + path,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            **(headers or {})
        },
        method="POST"
    )

    with urlopen(request, timeout=15) as response:
        return json.load(response)

auth = post("/auth/login", {
    "email":input("Email:"),
    "password": getpass.getpass("Password: ")
})

token = auth["access_token"]
run_id = uuid.uuid4().hex

file = next(
    (ROOT / "data" / "processed").glob("transaction_events.json?")

)

with file.open(encoding="utf-8") as events:
    for i, line in enumerate(islice(events, 10), 1):
        event = json.loads(line)
        event.pop("TransactionID", None)
        event.pop("user_id", None)

        result = post("/ingestion/transactions", event, {
            "Authorization": f"Bearer {token}",
            "Idempotency-key": f"sim-{run_id}-{i}"
        })

        print("Transaction submitted:", result)
        time.sleep(2)