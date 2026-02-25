from pydantic import BaseModel
from typing import Optional, List


class Order(BaseModel):
    order_id: str
    amount: float
    currency: str           # BRL, CLP, USD
    created_at: str         # ISO 8601, e.g. "2024-01-15T14:30:00"
    customer_id: str
    reference: Optional[str] = None   # extra reference that might match a payment
    status: Optional[str] = "pending"


class Payment(BaseModel):
    payment_id: str
    amount: float
    currency: str           # BRL, CLP, USD
    paid_at: str            # ISO 8601
    processor: str          # PIX, CreditCard_Visa, BankTransfer, Boleto, OXXO, etc.
    reference: Optional[str] = None   # might equal an order_id
    customer_id: Optional[str] = None


class MatchResult(BaseModel):
    order_id: str
    payment_id: str
    confidence: int         # 0–100
    status: str             # "matched", "review", "unmatched"
    match_reasons: List[str]


class ReconciliationSummary(BaseModel):
    total_orders: int
    total_payments: int
    matched_count: int
    review_count: int
    unmatched_orders_count: int
    unmatched_payments_count: int
    match_rate_pct: float
    total_value_matched: float
    total_value_unmatched_payments: float
    by_confidence: dict     # e.g. {"85-100": 50, "40-84": 12, "0-39": 8}
    by_processor: dict      # e.g. {"PIX": 30, "CreditCard_Visa": 20, ...}
