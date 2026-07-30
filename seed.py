"""Build data/passport_applications.csv — a synthetic HM Passport Office caseload.

Deterministic (fixed seed), plain standard library. Six processing offices with
different throughput: two of them (Liverpool, Belfast) run materially slower and
carry a larger backlog than the rest — which is what the research question at the
end of the activity is there to surface. Run: python seed.py
"""
import csv, os, random
from datetime import date, timedelta

random.seed(11)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "passport_applications.csv")

# office -> (typical processing days, spread, share of caseload, backlog tendency 0..1)
OFFICES = {
    "Durham":       (12, 4, 0.15, 0.10),
    "Peterborough": (15, 5, 0.18, 0.14),
    "Glasgow":      (18, 6, 0.17, 0.16),
    "Newport":      (20, 6, 0.16, 0.18),
    "Liverpool":    (34, 9, 0.17, 0.42),   # slow + heavy backlog
    "Belfast":      (31, 8, 0.17, 0.40),   # slow + heavy backlog
}
SERVICES = ["First adult", "Adult renewal", "First child", "Child renewal"]
START = date(2026, 4, 1)
END = date(2026, 6, 30)
SPAN = (END - START).days
N = 640

rows = []
for i in range(N):
    office = random.choices(list(OFFICES), weights=[o[2] for o in OFFICES.values()])[0]
    typical, spread, _, backlog = OFFICES[office]
    service = random.choice(SERVICES)
    submitted = START + timedelta(days=random.randint(0, SPAN))
    processing = max(3, int(random.gauss(typical, spread)))
    decided = submitted + timedelta(days=processing)

    # Still open if the decision date is in the future, or by backlog tendency.
    in_backlog = decided > END or random.random() < backlog * 0.35
    if in_backlog:
        status, decided_date = "in_examination", ""
    else:
        status = random.choices(
            ["approved", "rejected", "withdrawn"], weights=[0.88, 0.08, 0.04])[0]
        decided_date = decided.isoformat()

    fraud_flag = "yes" if random.random() < 0.03 else "no"
    rows.append({
        "application_id": 500000 + i,
        "office": office,
        "service_type": service,
        "submitted_date": submitted.isoformat(),
        "decided_date": decided_date,
        "status": status,
        "fraud_flag": fraud_flag,
    })

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)

open_count = sum(1 for r in rows if r["status"] == "in_examination")
print(f"wrote {len(rows)} applications to {OUT}  ({open_count} still in examination)")
