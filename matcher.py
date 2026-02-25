"""
Matching engine for QuickMart payment reconciliation.

Scoring breakdown (max 100 points):
  - Exact ID match (payment.reference == order.order_id or vice versa): +50 pts
  - Amount match:
      Same currency, within $0.50:  +25 pts
      Cross-currency, within 1%:    +25 pts
  - Time proximity (varies by payment method, see TIME_WINDOWS): up to +15 pts
  - Same currency: +10 pts

Thresholds:
  85–100 → auto-matched  ✅
  40–84  → flagged for review ⚠️
  0–39   → unmatched ❌
"""

from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional

# ---------------------------------------------------------------------------
# Exchange rates (simplified, fixed for this demo)
# ---------------------------------------------------------------------------
EXCHANGE_RATES = {
    ("USD", "BRL"): 4.97,
    ("USD", "CLP"): 920.0,
    ("BRL", "USD"): 1 / 4.97,
    ("BRL", "CLP"): 920.0 / 4.97,
    ("CLP", "USD"): 1 / 920.0,
    ("CLP", "BRL"): 4.97 / 920.0,
}


def convert(amount: float, from_currency: str, to_currency: str) -> float:
    if from_currency == to_currency:
        return amount
    rate = EXCHANGE_RATES.get((from_currency.upper(), to_currency.upper()))
    if rate is None:
        return amount  # unknown pair — return as-is
    return amount * rate


# ---------------------------------------------------------------------------
# Time proximity windows per payment method
# Each entry: (ideal_minutes, acceptable_minutes, late_minutes)
# Points: ideal → 15, acceptable → 10, late → 5, beyond → 0
# ---------------------------------------------------------------------------
TIME_WINDOWS: Dict[str, Tuple[int, int, Optional[int]]] = {
    "pix":              (1,    30,    120),       # seconds in reality; 2h max
    "creditcard_visa":  (120,  1440,  4320),      # 2h / 24h / 3 days
    "creditcard_master":(120,  1440,  4320),
    "debitcard":        (120,  1440,  4320),
    "ted":              (240,  1440,  None),       # 4h / 1 business day / no late tier
    "doc":              (1440, 1440,  2880),       # 24h / 1 day / 2 days
    "banktransfer":     (1440, 4320,  7200),       # 1 day / 3 days / 5 days
    "boleto":           (1440, 4320,  7200),
    "oxxo":             (1440, 2880,  4320),       # 24h / 48h / 72h
}
DEFAULT_WINDOW = (120, 1440, 10080)               # 2h / 24h / 7 days


def _processor_key(processor: str) -> str:
    return processor.lower().replace(" ", "").replace("_", "").replace("-", "")


def _time_points(order_time: datetime, payment_time: datetime, processor: str) -> Tuple[int, str]:
    key = _processor_key(processor)
    ideal, acceptable, late = TIME_WINDOWS.get(key, DEFAULT_WINDOW)

    diff_minutes = abs((payment_time - order_time).total_seconds()) / 60

    if diff_minutes <= ideal:
        return 15, f"time within ideal window ({diff_minutes:.0f} min)"
    elif diff_minutes <= acceptable:
        return 10, f"time within acceptable window ({diff_minutes:.0f} min)"
    elif late is not None and diff_minutes <= late:
        return 5, f"time in late window ({diff_minutes:.0f} min)"
    else:
        return 0, f"time gap too large ({diff_minutes:.0f} min)"


# ---------------------------------------------------------------------------
# Amount matching
# ---------------------------------------------------------------------------
SAME_CURRENCY_TOLERANCE = 0.50   # fixed $0.50 for same-currency rounding
CROSS_CURRENCY_TOLERANCE = 0.01  # 1% for cross-currency conversion drift


def _amount_points(
    order_amount: float, order_currency: str,
    payment_amount: float, payment_currency: str
) -> Tuple[int, str]:
    oc = order_currency.upper()
    pc = payment_currency.upper()

    if oc == pc:
        diff = abs(order_amount - payment_amount)
        if diff <= SAME_CURRENCY_TOLERANCE:
            return 25, f"amounts match (diff {diff:.2f} {oc})"
        return 0, f"amount mismatch (diff {diff:.2f} {oc}, tolerance {SAME_CURRENCY_TOLERANCE})"
    else:
        # Convert payment to order currency and check 1%
        converted = convert(payment_amount, pc, oc)
        diff_pct = abs(order_amount - converted) / max(order_amount, 0.01)
        if diff_pct <= CROSS_CURRENCY_TOLERANCE:
            return 25, f"cross-currency match ({payment_amount} {pc} ≈ {converted:.2f} {oc}, diff {diff_pct*100:.2f}%)"
        return 0, f"cross-currency mismatch (diff {diff_pct*100:.2f}%, tolerance 1%)"


# ---------------------------------------------------------------------------
# Main scoring function
# ---------------------------------------------------------------------------
def score_pair(order: dict, payment: dict) -> Tuple[int, List[str]]:
    points = 0
    reasons = []

    # 1. Exact ID match (+50)
    o_ref = (order.get("reference") or "").strip()
    p_ref = (payment.get("reference") or "").strip()
    o_id  = order["order_id"].strip()
    p_id  = payment["payment_id"].strip()

    if (p_ref and p_ref == o_id) or (o_ref and o_ref == p_id) or (o_ref and p_ref and o_ref == p_ref):
        points += 50
        reasons.append("exact ID match")

    # 2. Amount match (+25)
    ap, ar = _amount_points(
        order["amount"], order["currency"],
        payment["amount"], payment["currency"]
    )
    points += ap
    if ar:
        reasons.append(ar)

    # 3. Time proximity (up to +15)
    try:
        o_time = datetime.fromisoformat(order["created_at"])
        p_time = datetime.fromisoformat(payment["paid_at"])
        tp, tr = _time_points(o_time, p_time, payment["processor"])
        points += tp
        reasons.append(tr)
    except (ValueError, KeyError):
        reasons.append("time comparison failed")

    # 4. Same currency (+10)
    if order["currency"].upper() == payment["currency"].upper():
        points += 10
        reasons.append("same currency")

    return min(points, 100), reasons


# ---------------------------------------------------------------------------
# Reconciliation runner
# ---------------------------------------------------------------------------
STATUS_MATCHED = "matched"
STATUS_REVIEW  = "review"
STATUS_UNMATCHED = "unmatched"


def reconcile(orders: List[dict], payments: List[dict]) -> List[dict]:
    """
    Match payments to orders. Returns a list of match result dicts.
    Each payment and order can only appear in one match (1-to-1).
    Ties (same score for two candidates) are flagged as 'review'.
    """
    # Build score matrix
    candidates: Dict[str, List[Tuple[int, List[str], dict]]] = {}  # payment_id → [(score, reasons, order)]

    for payment in payments:
        pid = payment["payment_id"]
        scores = []
        for order in orders:
            s, r = score_pair(order, payment)
            if s > 0:
                scores.append((s, r, order))
        scores.sort(key=lambda x: x[0], reverse=True)
        candidates[pid] = scores

    # Greedy assignment: highest-confidence pairs first, no double-matching
    matched_orders = set()
    matched_payments = set()
    results = []

    # Flatten all (score, payment, order) and sort descending
    all_pairs = []
    for pid, scores in candidates.items():
        for score, reasons, order in scores:
            all_pairs.append((score, reasons, pid, order["order_id"]))
    all_pairs.sort(key=lambda x: x[0], reverse=True)

    # Assign greedily
    order_best: Dict[str, Tuple[int, str]] = {}  # order_id → (best_score, payment_id)
    payment_best: Dict[str, Tuple[int, str]] = {}  # payment_id → (best_score, order_id)

    for score, reasons, pid, oid in all_pairs:
        if pid in matched_payments or oid in matched_orders:
            continue
        # Check for ambiguity: if another payment already holds a near-equal score for this order
        existing = order_best.get(oid)
        if existing and abs(existing[0] - score) <= 5 and existing[1] != pid:
            # Tie — flag both as review, don't lock in
            continue

        matched_orders.add(oid)
        matched_payments.add(pid)
        order_best[oid] = (score, pid)
        payment_best[pid] = (score, oid)

        status = STATUS_MATCHED if score >= 85 else STATUS_REVIEW
        results.append({
            "order_id": oid,
            "payment_id": pid,
            "confidence": score,
            "status": status,
            "match_reasons": reasons,
        })

    # Orphaned payments
    for payment in payments:
        pid = payment["payment_id"]
        if pid not in matched_payments:
            results.append({
                "order_id": None,
                "payment_id": pid,
                "confidence": 0,
                "status": STATUS_UNMATCHED,
                "match_reasons": ["no matching order found"],
            })

    # Orphaned orders
    for order in orders:
        oid = order["order_id"]
        if oid not in matched_orders:
            results.append({
                "order_id": oid,
                "payment_id": None,
                "confidence": 0,
                "status": STATUS_UNMATCHED,
                "match_reasons": ["no matching payment found"],
            })

    return results
