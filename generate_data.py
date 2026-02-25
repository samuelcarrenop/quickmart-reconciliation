"""
Generate realistic test data for QuickMart reconciliation.
Run once: python3 generate_data.py
Writes data/orders.json and data/payments.json
"""

import json, random, os
from datetime import datetime, timedelta

random.seed(42)

BASE_DATE = datetime(2024, 1, 15, 8, 0, 0)
PROCESSORS = ["PIX", "CreditCard_Visa", "CreditCard_Master", "DebitCard", "BankTransfer", "Boleto", "TED", "DOC", "OXXO"]
CURRENCIES = ["BRL", "CLP", "USD"]
CURRENCY_WEIGHTS = [0.55, 0.30, 0.15]

# Typical payment delays per processor (minutes)
DELAY_MAP = {
    "PIX":               lambda: random.uniform(0.1, 2),
    "CreditCard_Visa":   lambda: random.uniform(5, 90),
    "CreditCard_Master": lambda: random.uniform(5, 90),
    "DebitCard":         lambda: random.uniform(5, 60),
    "TED":               lambda: random.uniform(30, 240),
    "DOC":               lambda: random.uniform(600, 1440),
    "BankTransfer":      lambda: random.uniform(1440, 4320),
    "Boleto":            lambda: random.uniform(1440, 4320),
    "OXXO":              lambda: random.uniform(60, 2880),
}

def rand_amount(currency):
    if currency == "BRL":
        return round(random.uniform(20, 2000), 2)
    elif currency == "CLP":
        return round(random.uniform(5000, 500000), 0)
    else:  # USD
        return round(random.uniform(5, 400), 2)

def rand_customer():
    return f"CUST-{random.randint(1000, 9999)}"

def rand_time(base, offset_hours_min=0, offset_hours_max=168):
    delta = timedelta(hours=random.uniform(offset_hours_min, offset_hours_max))
    return (base + delta).strftime("%Y-%m-%dT%H:%M:%S")

orders = []
payments = []

# ── SCENARIO A: 100 clean matches (exact reference + good amount + good time) ──
for i in range(100):
    oid = f"ORD-{1000 + i}"
    currency = random.choices(CURRENCIES, weights=CURRENCY_WEIGHTS)[0]
    amount = rand_amount(currency)
    created = rand_time(BASE_DATE, 0, 168)
    processor = random.choice(PROCESSORS)
    cid = rand_customer()

    orders.append({
        "order_id": oid,
        "amount": amount,
        "currency": currency,
        "created_at": created,
        "customer_id": cid,
        "reference": None,
        "status": "pending",
    })

    delay = DELAY_MAP[processor]()
    created_dt = datetime.fromisoformat(created)
    paid_at = (created_dt + timedelta(minutes=delay)).strftime("%Y-%m-%dT%H:%M:%S")

    payments.append({
        "payment_id": f"PAY-{2000 + i}",
        "amount": amount,
        "currency": currency,
        "paid_at": paid_at,
        "processor": processor,
        "reference": oid,       # ← exact reference match
        "customer_id": cid,
    })

# ── SCENARIO B: 20 fuzzy matches (no reference, slight amount diff, wider time) ──
for i in range(20):
    oid = f"ORD-{1100 + i}"
    currency = random.choices(CURRENCIES, weights=CURRENCY_WEIGHTS)[0]
    amount = rand_amount(currency)
    created = rand_time(BASE_DATE, 0, 168)
    processor = random.choice(["BankTransfer", "Boleto", "TED", "DOC"])
    cid = rand_customer()

    orders.append({
        "order_id": oid,
        "amount": amount,
        "currency": currency,
        "created_at": created,
        "customer_id": cid,
        "reference": None,
        "status": "pending",
    })

    # Slightly different amount (rounding)
    fuzz = random.uniform(-0.49, 0.49)
    pay_amount = round(amount + fuzz, 2)

    delay_hours = random.uniform(1, 72)
    created_dt = datetime.fromisoformat(created)
    paid_at = (created_dt + timedelta(hours=delay_hours)).strftime("%Y-%m-%dT%H:%M:%S")

    payments.append({
        "payment_id": f"PAY-{2100 + i}",
        "amount": pay_amount,
        "currency": currency,
        "paid_at": paid_at,
        "processor": processor,
        "reference": None,      # ← no reference, fuzzy match only
        "customer_id": cid,
    })

# ── SCENARIO C: 10 ambiguous payments (could match 2–3 orders) ──
# Create 10 orders with very similar amount + currency, close in time
AMB_CURRENCY = "BRL"
AMB_AMOUNT = 150.00
AMB_TIME = rand_time(BASE_DATE, 10, 30)

for i in range(10):
    oid = f"ORD-{1200 + i}"
    orders.append({
        "order_id": oid,
        "amount": AMB_AMOUNT + i * 0.01,
        "currency": AMB_CURRENCY,
        "created_at": AMB_TIME,
        "customer_id": rand_customer(),
        "reference": None,
        "status": "pending",
    })

# 10 payments that could match any of the ambiguous orders
for i in range(10):
    amt = AMB_AMOUNT + random.uniform(-0.10, 0.10)
    paid_at = (datetime.fromisoformat(AMB_TIME) + timedelta(minutes=random.uniform(5, 120))).strftime("%Y-%m-%dT%H:%M:%S")
    payments.append({
        "payment_id": f"PAY-{2200 + i}",
        "amount": round(amt, 2),
        "currency": AMB_CURRENCY,
        "paid_at": paid_at,
        "processor": "PIX",
        "reference": None,
        "customer_id": None,
    })

# ── SCENARIO D: 10 orphaned payments (no matching order) ──
for i in range(10):
    currency = random.choices(CURRENCIES, weights=CURRENCY_WEIGHTS)[0]
    payments.append({
        "payment_id": f"PAY-{2300 + i}",
        "amount": rand_amount(currency),
        "currency": currency,
        "paid_at": rand_time(BASE_DATE, 0, 168),
        "processor": random.choice(PROCESSORS),
        "reference": f"UNKNOWN-{9000 + i}",  # reference doesn't match any order
        "customer_id": rand_customer(),
    })

# ── SCENARIO E: 10 orphaned orders (no matching payment) ──
for i in range(10):
    currency = random.choices(CURRENCIES, weights=CURRENCY_WEIGHTS)[0]
    orders.append({
        "order_id": f"ORD-{1300 + i}",
        "amount": rand_amount(currency),
        "currency": currency,
        "created_at": rand_time(BASE_DATE, 0, 168),
        "customer_id": rand_customer(),
        "reference": None,
        "status": "pending",
    })

# ── SCENARIO F: 10 cross-currency orders (USD order, BRL payment) ──
EXCHANGE_USD_BRL = 4.97
for i in range(10):
    oid = f"ORD-{1400 + i}"
    usd_amount = round(random.uniform(10, 200), 2)
    brl_amount = round(usd_amount * EXCHANGE_USD_BRL + random.uniform(-0.20, 0.20), 2)
    created = rand_time(BASE_DATE, 0, 168)
    cid = rand_customer()

    orders.append({
        "order_id": oid,
        "amount": usd_amount,
        "currency": "USD",
        "created_at": created,
        "customer_id": cid,
        "reference": None,
        "status": "pending",
    })

    delay = DELAY_MAP["PIX"]()
    paid_at = (datetime.fromisoformat(created) + timedelta(minutes=delay)).strftime("%Y-%m-%dT%H:%M:%S")
    payments.append({
        "payment_id": f"PAY-{2400 + i}",
        "amount": brl_amount,
        "currency": "BRL",
        "paid_at": paid_at,
        "processor": "PIX",
        "reference": oid,
        "customer_id": cid,
    })

# ── Save ──
os.makedirs("data", exist_ok=True)
with open("data/orders.json", "w") as f:
    json.dump(orders, f, indent=2)
with open("data/payments.json", "w") as f:
    json.dump(payments, f, indent=2)

print(f"Generated {len(orders)} orders and {len(payments)} payments.")
print("Scenarios:")
print(f"  A – Clean exact matches:    100 orders / 100 payments")
print(f"  B – Fuzzy matches:           20 orders /  20 payments")
print(f"  C – Ambiguous (ties):        10 orders /  10 payments")
print(f"  D – Orphaned payments:        0 orders /  10 payments")
print(f"  E – Orphaned orders:         10 orders /   0 payments")
print(f"  F – Cross-currency:          10 orders /  10 payments")
print(f"  Total:                      {len(orders)} orders / {len(payments)} payments")
