import json
import joblib
import numpy as np
import pandas as pd

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

bundle = joblib.load(
    ROOT / "models/fraud_model_v2.joblib"
)

model = bundle["model"]
threshold = bundle["threshold"]

high = bundle["high_card"]
low = bundle["low_card"]
extra = bundle["extra_features"]

medians = bundle["medians"]
maps = bundle["frequency_maps"]

feature_columns = model.get_booster().feature_names

base_columns = [c for c in feature_columns if c not in extra]
medians = pd.Series(medians, index=base_columns)

def predict(event):
    d = pd.DataFrame([event])
    x = d[["TransactionAmt"]].copy()
    x["amount_log"] = np.log1p(d["TransactionAmt"])
    x["amount_fraction"] = d["TransactionAmt"] % 1
    x["relative_hour"] = (d["TransactionDT"] // 3600) % 24
    x["relative_weekday"] = (d["TransactionDT"] // 86400) % 7
    x["missing_count"] = d[high + low].isna().sum(axis=1)

    for col in high:
        x[f"{col}_freq"] = (
            d[col].astype("string")
            .fillna("__MISSING__")
            .map(maps[col])
            .fillna(0)
        )

    categories = pd.get_dummies(
        d[low].astype("string").fillna("__MISSING__"),
        dtype=np.uint8
    )
    x = pd.concat([x, categories], axis=1)

    x = x.reindex(
        columns=base_columns,
        fill_value=0
    )

    x = x.fillna(medians).astype("float32")
    x = pd.concat(
        [x, d[extra].astype("float32")],
        axis=1
    )
    x = x[feature_columns]
    score = float(model.predict_proba(x)[0, 1])

    return {
        "risk_score": score,
        "flagged": score>= threshold,
        "model_version": bundle["model_name"]
    }

if __name__ == "__main__":
    event_path = ROOT / "data/processed/transaction_events.json1"
    with event_path.open(encoding="utf-8") as file:
        event = json.loads(next(file))
    print("Transaction:", event["TransactionID"])
    print("Prediction", predict(event))
