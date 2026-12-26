# FraudShield AI
FraudShield AI scores transactions for fraud risk and shows alerts on a live dashboard. It uses FastAPI, Kafka, PostgreSQL and a React frontend. Risk flags are signals for review, not confirmed fraud.

A full-stack fraud-risk intelligence project demonstrating model-compatible
transaction scoring, asynchronous event processing, authenticated APIs,
and a dashboard for risk monitoring and sandbox payment events.
• Trained an XGBoost fraud-risk model on [N] transactions ([X]% fraud), achieving [R] recall at [P] precision and [A] PR-AUC on a held-out test set.

## Features

- FastAPI backend with JWT authentication, scoped merchant API keys,
  expiry/revocation and request validation.
- Machine-learning fraud-risk inference for transactions with compatible
  model features. Risk flags are not confirmed fraud.
- Kafka producer/consumer processing, PostgreSQL persistence and Redis.
- React/Vite dashboard for transactions, alerts, analytics and forecasting.
- Separate merchant payment-event ingestion, idempotent retries and
  ownership-aware listing. Ordinary payment events are not automatically
  scored by the model.
- Razorpay test checkout and optional signature-verifying test webhook
  receiver. Webhook stays disabled until configured for HTTPS staging.

## Architecture

```mermaid
flowchart LR
    UI[React dashboard] --> API[FastAPI]
    M[Merchant client] --> API
    API --> DB[(PostgreSQL)]
    API --> R[(Redis)]
    DB --> P[Outbox producer]
    P --> K[Kafka]
    K --> C[Consumer and ML inference]
    C --> DB
    RP[Razorpay sandbox] -. Optional signed webhook .-> API
```

## Technology Stack

- Machine Learning: XGBoost, Fraud Risk Scoring, Predictive Analytics
- Data Science: Python, Pandas, Statistical Forecasting
- Data Engineering: Apache Kafka, PostgreSQL, Redis
- Backend: FastAPI, REST APIs, JWT Authentication
- Frontend: React, Vite
- DevOps: Docker, Docker Compose, Nginx
- Payment Integration: Razorpay Sandbox, Webhooks

## Dataset

This project uses the IEEE-CIS Fraud Detection dataset
for machine learning-based transaction fraud detection.

**Dataset Size:** Approximately 1.27 GB

**Target Variable:** isFraud

**Data Source:** [Kaggle – IEEE-CIS Fraud Detection](https://www.kaggle.com/competitions/ieee-fraud-detection/data)

### Dataset Structure

- train_transaction.csv
- train_identity.csv
- test_transaction.csv
- test_identity.csv

Download and extract the dataset into the data/ directory
before running the training notebook.

## Model Testing Scores

| Model | Accuracy | Precision | Recall | F1 Score | ROC-AUC | Average Precision |
|-------|----------|-----------|--------|----------|---------|-------------------|
| Version 1 | 0.8950 | 0.1648 | 0.4959 | 0.2474 | 0.8178 | 0.2002 |
| **Version 2** | **0.9066** | **0.2243** | **0.6850** | **0.3379** | **0.8968** | **0.5098** |


## Repository structure

```text
backend/     API, authentication, ingestion, merchant routes and SQL
src/         Event processing, inference, forecasting and test scripts
frontend/    React dashboard and frontend container configuration
Dockerfile   Backend runtime image
docker-compose*.yml  Local service definitions
.env.example        Non-secret configuration template
```

## Local development

This public source snapshot intentionally excludes private datasets, trained
model artifacts, notebook outputs, database dumps, credentials and generated
dependencies. A fresh installation requires separately obtained, compatible
model artifacts, licensed data where needed, and the correct database
initialization/migrations. Do not copy production or personal data into a
demo instance.

For the existing configured local environment, start Docker Desktop and use:

```powershell
docker build -t fraudshield-runtime:local .
docker build -t fraudshield-frontend:local ./frontend
docker compose -f docker-compose.yml -f docker-compose.runtime.yml up -d
```

Use your own local environment values based on `.env.example`.
Do not commit the actual `.env`. The API documentation is served locally at
http://localhost:8000/docs and the dashboard at http://localhost:5173
when the matching services are running.

## Testing and demo scope

The payment-event tests (`python src/test_payment_events.py`) exercise a
running configured API with test credentials, including idempotency,
validation and access restrictions. The Razorpay checkout script runs in
sandbox mode only; no real payment is intended. Test payment events remain
separate from model-scored transactions.

Forecasting depends on sufficient eligible historical observations;
insufficient data should not produce invented activity forecasts.

Deployment: local Docker runtime tested; public cloud deployment and HTTPS
webhook activation are separate steps. FraudShield AI is built using a production-oriented, event-driven architecture with containerized services, machine learning inference, secure merchant APIs, and real-time risk monitoring.
