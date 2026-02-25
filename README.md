# QuickMart Payment Reconciliation Service

A backend service that intelligently matches payment records from external processors to internal order records — handling fuzzy amounts, timing gaps, multi-currency, and messy real-world data.

---

## How to Run

### 1. Install dependencies
```bash
pip3 install -r requirements.txt
```

### 2. Generate test data
```bash
python3 generate_data.py
```

### 3. Start the server
```bash
python3 -m uvicorn main:app --reload
```

### 4. Open the interactive API docs
Visit [http://localhost:8000/docs](http://localhost:8000/docs) in your browser.

### 5. Load data and run reconciliation

Upload orders:
```bash
curl -X POST http://localhost:8000/orders/upload \
  -H "Content-Type: application/json" \
  -d @data/orders.json
```

Upload payments:
```bash
curl -X POST http://localhost:8000/payments/upload \
  -H "Content-Type: application/json" \
  -d @data/payments.json
```

Run the matcher:
```bash
curl -X POST http://localhost:8000/reconcile
```

View results:
```bash
curl http://localhost:8000/results/summary
curl http://localhost:8000/results/matched
curl http://localhost:8000/results/unmatched-payments
curl http://localhost:8000/results/unmatched-orders
```

---

## Matching Algorithm

The engine scores every possible order-payment pair (0–100 points) using four signals:

### 1. Exact ID Match — +50 points
If `payment.reference` equals `order.order_id` (or vice versa), the pair scores +50. This is the strongest signal and alone is enough to reach the "review" threshold.

### 2. Amount Match — +25 points
- **Same currency:** within ±$0.50 fixed tolerance. Catches rounding errors (e.g., BRL 100.50 order vs BRL 100.48 payment) without being permissive on large amounts.
- **Cross-currency:** within 1% after conversion. Exchange rate fluctuations justify a percentage-based tolerance here.

### 3. Time Proximity — up to +15 points
Each payment method has its own expected delay window, based on real processor behavior:

| Payment Method | Full 15pts | Acceptable 10pts | Late 5pts | 0pts |
|---|---|---|---|---|
| PIX | < 1 min | < 30 min | < 2 hours | > 2 hours |
| Credit/Debit Card | < 2 hours | < 24 hours | < 3 days | > 3 days |
| TED | < 4 hours | < 1 business day | — | > 1 day |
| DOC | < 24 hours | < 1 day | < 2 days | > 2 days |
| Bank Transfer | < 1 day | < 3 days | < 5 days | > 5 days |
| Boleto | < 1 day | < 3 days | < 5 days | > 5 days |
| OXXO | < 24 hours | < 48 hours | < 72 hours | > 72 hours |

This prevents penalizing a bank transfer that takes 3 days (normal) while correctly flagging a PIX that takes 3 days (suspicious).

### 4. Same Currency — +10 points
Bonus for exact currency alignment.

### Thresholds

| Score | Status | Meaning |
|---|---|---|
| 85–100 | ✅ Matched | High confidence, auto-accepted |
| 40–84 | ⚠️ Review | Likely match, needs human confirmation |
| 0–39 | ❌ Unmatched | No viable match found |

### Conflict Resolution
- One payment → one order only (1-to-1 matching).
- Pairs are assigned greedily from highest score down.
- If two payments have scores within 5 points of each other for the same order, both are flagged as "review" instead of auto-assigning.

---

## Test Dataset

150 orders and 150 payments across 6 scenarios:

| Scenario | Orders | Payments | Description |
|---|---|---|---|
| A — Clean exact matches | 100 | 100 | Reference ID + exact amount + normal timing |
| B — Fuzzy matches | 20 | 20 | No reference, ±$0.49 amount diff, wider time gap |
| C — Ambiguous (ties) | 10 | 10 | Multiple orders with similar amount/time |
| D — Orphaned payments | 0 | 10 | No matching order (overpayments/errors) |
| E — Orphaned orders | 10 | 0 | No matching payment (failed/pending payments) |
| F — Cross-currency | 10 | 10 | USD order paid in BRL via PIX |

Currencies: BRL (55%), CLP (30%), USD (15%)
Payment methods: PIX, CreditCard_Visa, CreditCard_Master, DebitCard, BankTransfer, Boleto, TED, DOC, OXXO

---

## Sample Output

### Summary (`GET /results/summary`)
```json
{
  "total_orders": 150,
  "total_payments": 150,
  "matched_count": 110,
  "review_count": 39,
  "unmatched_orders_count": 1,
  "unmatched_payments_count": 1,
  "match_rate_pct": 99.3,
  "total_value_matched": 9700480.37,
  "total_value_unmatched_payments": 1549.64,
  "by_confidence": { "85-100": 110, "40-84": 26, "0-39": 13 },
  "by_processor": { "PIX": 32, "TED": 17, "OXXO": 20, ... }
}
```

### Matched pair — high confidence (`GET /results/matched`)
```json
{
  "order_id": "ORD-1000",
  "payment_id": "PAY-2000",
  "confidence": 100,
  "status": "matched",
  "match_reasons": [
    "exact ID match",
    "amounts match (diff 0.00 BRL)",
    "time within ideal window (46 min)",
    "same currency"
  ]
}
```

### Matched pair — fuzzy match
```json
{
  "order_id": "ORD-1103",
  "payment_id": "PAY-2103",
  "confidence": 50,
  "status": "review",
  "match_reasons": [
    "amounts match (diff 0.29 BRL)",
    "time within ideal window (456 min)",
    "same currency"
  ]
}
```

---

## Project Structure

```
quickmart-reconciliation/
├── main.py           API routes (FastAPI)
├── database.py       SQLite setup (orders, payments, matches tables)
├── models.py         Pydantic data models
├── matcher.py        Matching engine and scoring logic
├── generate_data.py  Test data generator
├── data/
│   ├── orders.json   150 test orders
│   └── payments.json 150 test payments
├── requirements.txt
└── README.md
```

## Stack
- **Python 3.9+**
- **FastAPI** — REST API framework with auto-generated docs
- **SQLite** — zero-setup embedded database
- **Pydantic** — data validation

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| POST | `/orders/upload` | Bulk upload orders (JSON array) |
| POST | `/payments/upload` | Bulk upload payments (JSON array) |
| POST | `/reconcile` | Run the matching engine |
| GET | `/results/matched` | Matched pairs (filter by `?min_confidence=N`) |
| GET | `/results/unmatched-payments` | Orphaned payments |
| GET | `/results/unmatched-orders` | Orphaned orders |
| GET | `/results/summary` | Aggregate statistics |
| DELETE | `/reset` | Clear all data |
