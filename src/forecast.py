import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]


def forecast(series):
    y = pd.concat([
        series,
        pd.Series([np.nan], index=[series.index[-1] + 1])
    ])

    X = pd.DataFrame({
        f"lag{i}": y.shift(i) for i in (1, 2, 7, 14)
    })

    X["mean7"] = y.shift(1).rolling(7).mean()
    X = X.dropna()

    future = X.iloc[[-1]]
    X, y = X.iloc[:-1], y.loc[X.index[:-1]]

    a, b = int(len(y) * 0.7), int(len(y) * 0.85)
    model = make_pipeline(StandardScaler(), Ridge(alpha=10))

    def predict(rows):
        return np.maximum(0, np.rint(model.predict(rows)))

    def mae(actual, predicted):
        return round(float(np.abs(actual - predicted).mean()), 3)

    model.fit(X.iloc[:a], y.iloc[:a])

    validation = X.iloc[a:b]

    use_ml = mae(y.iloc[a:b], predict(validation)) < mae(
        y.iloc[a:b], validation["lag7"].to_numpy()
    )

    model.fit(X.iloc[:b], y.iloc[:b])

    test = X.iloc[b:]
    baseline = test["lag7"].to_numpy()
    predicted = predict(test) if use_ml else baseline

    result = {
        "model": "Ridge" if use_ml else "Weekly naive",
        "test_mae": mae(y.iloc[b:], predicted),
        "baseline_mae": mae(y.iloc[b:], baseline)
    }

    model.fit(X, y)

    value = predict(future)[0] if use_ml else future["lag7"].iloc[0]
    result["prediction"] = int(value)

    return result


def main():
    data = pd.read_csv(
        ROOT / "data/train_transaction.csv",
        usecols=["TransactionDT", "isFraud"]
    )

    if data.isna().any().any() or not data["isFraud"].isin([0, 1]).all():
        raise ValueError("Invalid historical dataset")

    day = data["TransactionDT"].astype("int64") // 86400

    daily = data.groupby(day)["isFraud"].agg(
        transactions="size",
        fraud="sum"
    )

    daily = daily.reindex(
        range(daily.index.min(), daily.index.max() + 1),
        fill_value=0
    ).iloc[1:-1].rename_axis("day")

    if len(daily) < 70:
        raise ValueError("At least 70 complete historical days required")

    results = {
        name: forecast(daily[name])
        for name in daily.columns
    }

    results["fraud"]["prediction"] = min(
        results["fraud"]["prediction"],
        results["transactions"]["prediction"]
    )

    output = {
        "source": "historical_dataset",
        "forecast_day": int(daily.index[-1]) + 1,
        "historical_days": len(daily),
        "results": results,
        "history": daily.tail(14).reset_index().to_dict("records")
    }

    path = ROOT / "models/forecast.json"
    path.parent.mkdir(exist_ok=True)

    path.write_text(json.dumps(output, indent=2), encoding="utf-8")

    print(json.dumps({
        k: v for k, v in output.items() if k != "history"
    }, indent=2))

    print("Saved:", path)


if __name__ == "__main__":
    main()