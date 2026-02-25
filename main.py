from fastapi import FastAPI, HTTPException
from typing import List, Optional
import sqlite3
import json
import os
from datetime import datetime

from database import init_db, get_connection, reset_db
from models import Order, Payment, ReconciliationSummary
from matcher import reconcile, STATUS_MATCHED, STATUS_REVIEW, STATUS_UNMATCHED

app = FastAPI(
    title="QuickMart Reconciliation Service",
    description="Matches payment records to orders — handles fuzzy amounts, timing gaps, and multi-currency.",
    version="1.0.0",
)


@app.on_event("startup")
def startup():
    init_db()
    _auto_load_data()


def _auto_load_data():
    """If the DB is empty, load test data and run reconciliation automatically."""
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    conn.close()
    if count > 0:
        return  # already loaded

    base_dir = os.path.dirname(__file__)
    orders_path = os.path.join(base_dir, "data", "orders.json")
    payments_path = os.path.join(base_dir, "data", "payments.json")

    if not os.path.exists(orders_path) or not os.path.exists(payments_path):
        return  # no data files found

    with open(orders_path) as f:
        orders_raw = json.load(f)
    with open(payments_path) as f:
        payments_raw = json.load(f)

    upload_orders([Order(**o) for o in orders_raw])
    upload_payments([Payment(**p) for p in payments_raw])
    run_reconciliation()


# ---------------------------------------------------------------------------
# Data ingestion
# ---------------------------------------------------------------------------

@app.post("/orders/upload", summary="Upload a list of orders")
def upload_orders(orders: List[Order]):
    conn = get_connection()
    cursor = conn.cursor()
    inserted = 0
    for o in orders:
        try:
            cursor.execute(
                "INSERT OR IGNORE INTO orders (order_id, amount, currency, created_at, customer_id, reference, status) VALUES (?,?,?,?,?,?,?)",
                (o.order_id, o.amount, o.currency, o.created_at, o.customer_id, o.reference, o.status),
            )
            inserted += cursor.rowcount
        except sqlite3.Error as e:
            raise HTTPException(status_code=400, detail=str(e))
    conn.commit()
    conn.close()
    return {"message": f"{inserted} orders inserted (duplicates skipped)."}


@app.post("/payments/upload", summary="Upload a list of payments")
def upload_payments(payments: List[Payment]):
    conn = get_connection()
    cursor = conn.cursor()
    inserted = 0
    for p in payments:
        try:
            cursor.execute(
                "INSERT OR IGNORE INTO payments (payment_id, amount, currency, paid_at, processor, reference, customer_id) VALUES (?,?,?,?,?,?,?)",
                (p.payment_id, p.amount, p.currency, p.paid_at, p.processor, p.reference, p.customer_id),
            )
            inserted += cursor.rowcount
        except sqlite3.Error as e:
            raise HTTPException(status_code=400, detail=str(e))
    conn.commit()
    conn.close()
    return {"message": f"{inserted} payments inserted (duplicates skipped)."}


# ---------------------------------------------------------------------------
# Reconciliation trigger
# ---------------------------------------------------------------------------

@app.post("/reconcile", summary="Run the matching engine")
def run_reconciliation():
    conn = get_connection()
    orders = [dict(r) for r in conn.execute("SELECT * FROM orders").fetchall()]
    payments = [dict(r) for r in conn.execute("SELECT * FROM payments").fetchall()]
    conn.close()

    if not orders:
        raise HTTPException(status_code=400, detail="No orders loaded. Upload orders first.")
    if not payments:
        raise HTTPException(status_code=400, detail="No payments loaded. Upload payments first.")

    results = reconcile(orders, payments)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM matches")  # clear previous run
    for r in results:
        if r["order_id"] and r["payment_id"]:  # only store actual pairs
            cursor.execute(
                "INSERT INTO matches (order_id, payment_id, confidence, status, match_reasons) VALUES (?,?,?,?,?)",
                (r["order_id"], r["payment_id"], r["confidence"], r["status"], json.dumps(r["match_reasons"])),
            )
    conn.commit()
    conn.close()

    matched = sum(1 for r in results if r["status"] == STATUS_MATCHED)
    review  = sum(1 for r in results if r["status"] == STATUS_REVIEW)
    return {
        "message": "Reconciliation complete.",
        "matched": matched,
        "needs_review": review,
        "unmatched_orders": sum(1 for r in results if r["status"] == STATUS_UNMATCHED and r["order_id"] and not r["payment_id"]),
        "unmatched_payments": sum(1 for r in results if r["status"] == STATUS_UNMATCHED and r["payment_id"] and not r["order_id"]),
    }


# ---------------------------------------------------------------------------
# Results queries
# ---------------------------------------------------------------------------

@app.get("/results/matched", summary="Matched order-payment pairs")
def get_matched(min_confidence: Optional[int] = None):
    conn = get_connection()
    query = "SELECT * FROM matches WHERE status IN ('matched', 'review')"
    params = []
    if min_confidence is not None:
        query += " AND confidence >= ?"
        params.append(min_confidence)
    query += " ORDER BY confidence DESC"
    rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    conn.close()
    for r in rows:
        r["match_reasons"] = json.loads(r["match_reasons"])
    return rows


@app.get("/results/unmatched-payments", summary="Payments with no matching order")
def get_unmatched_payments():
    conn = get_connection()
    matched_payment_ids = {r["payment_id"] for r in conn.execute("SELECT payment_id FROM matches").fetchall()}
    all_payments = [dict(r) for r in conn.execute("SELECT * FROM payments").fetchall()]
    conn.close()
    return [p for p in all_payments if p["payment_id"] not in matched_payment_ids]


@app.get("/results/unmatched-orders", summary="Orders with no matching payment")
def get_unmatched_orders():
    conn = get_connection()
    matched_order_ids = {r["order_id"] for r in conn.execute("SELECT order_id FROM matches").fetchall()}
    all_orders = [dict(r) for r in conn.execute("SELECT * FROM orders").fetchall()]
    conn.close()
    return [o for o in all_orders if o["order_id"] not in matched_order_ids]


@app.get("/results/summary", summary="Reconciliation statistics", response_model=ReconciliationSummary)
def get_summary():
    conn = get_connection()
    orders   = conn.execute("SELECT * FROM orders").fetchall()
    payments = conn.execute("SELECT * FROM payments").fetchall()
    matches  = conn.execute("SELECT * FROM matches").fetchall()
    conn.close()

    total_orders   = len(orders)
    total_payments = len(payments)

    matched_ids   = {r["order_id"] for r in matches}
    payment_ids   = {r["payment_id"] for r in matches}
    matched_count = sum(1 for r in matches if r["status"] == "matched")
    review_count  = sum(1 for r in matches if r["status"] == "review")

    unmatched_orders   = total_orders   - len(matched_ids)
    unmatched_payments = total_payments - len(payment_ids)

    match_rate = round((len(matched_ids) / total_orders * 100) if total_orders else 0, 1)

    # Value matched
    payment_map = {r["payment_id"]: dict(r) for r in payments}
    total_value_matched = sum(
        payment_map[r["payment_id"]]["amount"]
        for r in matches if r["payment_id"] in payment_map
    )

    # Value unmatched payments
    total_value_unmatched = sum(
        dict(p)["amount"] for p in payments if dict(p)["payment_id"] not in payment_ids
    )

    # By confidence bucket
    by_confidence = {"85-100": 0, "40-84": 0, "0-39": 0}
    for r in matches:
        c = r["confidence"]
        if c >= 85:
            by_confidence["85-100"] += 1
        elif c >= 40:
            by_confidence["40-84"] += 1
        else:
            by_confidence["0-39"] += 1

    # By processor
    by_processor: dict = {}
    for r in matches:
        pid = r["payment_id"]
        if pid in payment_map:
            proc = payment_map[pid]["processor"]
            by_processor[proc] = by_processor.get(proc, 0) + 1

    return ReconciliationSummary(
        total_orders=total_orders,
        total_payments=total_payments,
        matched_count=matched_count,
        review_count=review_count,
        unmatched_orders_count=unmatched_orders,
        unmatched_payments_count=unmatched_payments,
        match_rate_pct=match_rate,
        total_value_matched=round(total_value_matched, 2),
        total_value_unmatched_payments=round(total_value_unmatched, 2),
        by_confidence=by_confidence,
        by_processor=by_processor,
    )


@app.delete("/reset", summary="Clear all data and results")
def reset():
    reset_db()
    return {"message": "All data cleared."}
