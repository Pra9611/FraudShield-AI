import json
import os
from pathlib import Path
from decimal import Decimal
import psycopg
from confluent_kafka import Consumer
from inference import predict

ROOT = Path(__file__).resolve().parents[1]

env_path = ROOT / ".env"

config = {}

if env_path.is_file():
    config = dict(
        line.split("=", 1)
        for line in env_path.read_text(
            encoding="utf-8-sig"
        ).splitlines()
        if "=" in line
        and not line.lstrip().startswith("#")
    )

config.update(os.environ)

consumer = Consumer({
    "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092"),
    "broker.address.family": "v4",
    "group.id": "fraud-engine-v2",
    "auto.offset.reset": "earliest",
    "enable.auto.commit": False
})

consumer.subscribe(["transactions.raw"])

try:
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=5432,
        dbname="fraudshield",
        user="fraudshield",
        password=config["POSTGRES_PASSWORD"].strip().strip('"'),
        autocommit=True
    ) as conn:
        print("waiting for transactions...")

        while True:
            message = consumer.poll(1.0)

            if message is None:
                continue
            if message.error():
                raise RuntimeError(message.error())

            event = json.loads(message.value())

            result = predict(event)

            conn.execute("""
                INSERT INTO transactions(
                    transaction_id,
                    user_id,
                    amount,
                    risk_score,
                    flagged,
                    model_version,
                    data_source
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (transaction_id) DO NOTHING
            """, (
                event["TransactionID"],
                event["user_id"],
                Decimal(event.get(
                    "amount_exact",
                    str(event["TransactionAmt"])
                )),
                result["risk_score"],
                result["flagged"],
                result["model_version"],
                event.get("data_source", "dataset_replay")
            ))
            consumer.commit(
                message=message,
                asynchronous=False
            )

            print(
                event["TransactionID"],
                result["risk_score"],
                result["flagged"]
            )
except KeyboardInterrupt:
    print("Consumer stopped")

finally:
    consumer.close()