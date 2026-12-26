from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

class Transaction(BaseModel):

    transaction_id: int
    user_id: str
    amount: Decimal
    data_source: str

    risk_score: float = Field(ge=0, le=1)

    flagged: bool
    model_version: str
    processed_at: datetime

class Analystics(BaseModel):
    total_transactions: int
    flagged_transactions: int
    total_amount: Decimal
    flagged_amount: Decimal
    alert_rate: float