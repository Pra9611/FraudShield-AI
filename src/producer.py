import json
import sys
import psycopg
import time
import os

from confluent_kafka import KafkaException
from pathlib import Path
from confluent_kafka import  Producer

ROOT = Path(__file__).resolve().parents[1]

EVENT_PATH = ROOT / "data/processed/transaction_events.json1"

producer = Producer({
    "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092"),
    "broker.address.family": "v4",
    "acks": "all",
    "enable.idempotence":True,
    "message.timeout.ms": 1000
})

errors = []

def delivery_report(error, message):

    if error:
        errors.append(error)
    else:
        print(
            f"Delivered: {message.key().decode()} | "
            f"Partition: {message.partition()} | "
            f"Offset: {message.offset()}"
        )

if "--outbox" in sys.argv:
    from backend.database import connect_db

    print("Outbox publisher running...")

    while True:
        try:
            with connect_db() as conn:
                while True:
                    with conn.transaction():
                        row = conn.execute("""
                            SELECT transaction_id, payload
                            FROM transaction_outbox
                            WHERE published_at IS NULL
                            AND next_attempt_at <= NOW()
                            ORDER BY created_at
                            LIMIT 1
                            FOR UPDATE SKIP LOCKED
                        """).fetchone()

                        if row:
                            errors.clear()

                            try:
                                producer.produce(
                                    "transactions.raw",
                                    key=str(row["transaction_id"]),
                                    value=json.dumps(row["payload"]),
                                    on_delivery=delivery_report
                                )
                                success = producer.flush(12) == 0 and not errors
                            except (KafkaException, BufferError):
                                success = False

                            conn.execute("""
                                UPDATE transaction_outbox
                                SET published_at =
                                    CASE WHEN %s THEN NOW() ELSE NULL END,
                                    attempts = attempts + 1,
                                    next_attempt_at = NOW() + INTERVAL '10 seconds'
                                WHERE transaction_id = %s
                            """, (success, row["transaction_id"]))

                    if not row:
                        time.sleep(1)

        except psycopg.Error:
            print("Database unavailable. Retrying...")
            time.sleep(3)

with EVENT_PATH.open(encoding="utf-8") as file:

    for line in file:
        event = json.loads(line)

        producer.produce(
            "transactions.raw",
            key=str(event["TransactionID"]),
            value=line.strip(),
            on_delivery=delivery_report
        )
        pending = producer.flush(10)

        if pending or errors:
            raise RuntimeError(
                f"Delivery failed: {errors}"
            )
        time.sleep(0.2)
print("All transactions delivered sucessfully!")