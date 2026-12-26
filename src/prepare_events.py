from pathlib import Path
import pandas as pd
import joblib

ROOT = Path(__file__).resolve().parents[1]

bundle = joblib.load(ROOT / "models/fraud_model_v2.joblib")

cats = bundle["high_card"] + bundle["low_card"]

cols = [
    "TransactionID", "TransactionDT", "TransactionAmt"
] + cats + bundle["extra_features"]

raw = ROOT / "data"

data = pd.read_csv(
    raw / "train_transaction.csv", usecols=lambda c:c in cols
)

cut = data["TransactionDT"].quantile(0.85)

replay = data[data["TransactionDT"] > cut].head(100).merge(
    pd.read_csv(
        raw / "train_identity.csv", usecols=lambda c:c in cols
    ),
    on = "TransactionID",
    how="left"
)

replay[cats] = replay[cats].astype("string")

replay["user_id"] = (
    "USER_" + (replay["TransactionID"] % 10).astype(str)
)

out = ROOT / "data/processed"
out.mkdir(parents=True, exist_ok=True)

replay.to_json(
    out / "transaction_events.json1",
    orient="records",
    lines=True,
    double_precision=True
)
print("Events generated:", len(replay))