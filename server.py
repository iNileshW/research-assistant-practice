"""The governed retrieval surface — an MCP server over the passport caseload.

These are the *safe, known* operations: read-only, parameterised lookups and the
statutory guidance. They are NOT where aggregate analysis belongs — computing medians,
backlogs and rates over the whole caseload is the open-ended work, and that goes through
the contained run_analysis tool, not here. This is the starter you extend in Part B.

Run standalone to sanity-check:  python server.py   (starts a stdio MCP server)
"""
import os, sqlite3, csv
from fastmcp import FastMCP

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(HERE, "data", "passport_applications.csv")

# Load the caseload into an in-memory SQLite so lookups are parameterised, not string-built.
_con = sqlite3.connect(":memory:", check_same_thread=False)
_con.row_factory = sqlite3.Row
_con.execute("""CREATE TABLE applications(
    application_id INTEGER, office TEXT, service_type TEXT,
    submitted_date TEXT, decided_date TEXT, status TEXT, fraud_flag TEXT)""")
with open(CSV) as f:
    rows = [(int(r["application_id"]), r["office"], r["service_type"], r["submitted_date"],
             r["decided_date"] or None, r["status"], r["fraud_flag"]) for r in csv.DictReader(f)]
_con.executemany("INSERT INTO applications VALUES (?,?,?,?,?,?,?)", rows)
_con.commit()

mcp = FastMCP("passport-casework")


@mcp.tool
def get_application(application_id: int) -> dict:
    "Return a single application by id."
    row = _con.execute("SELECT * FROM applications WHERE application_id = ?",
                       (application_id,)).fetchone()
    return dict(row) if row else {"found": False}


@mcp.tool
def search_applications(office: str = "", status: str = "", service_type: str = "",
                        fraud_flag: str = "", date_from: str = "", date_to: str = "",
                        limit: int = 50) -> list[dict]:
    """Find applications matching any of office / status / service_type / fraud_flag,
    optionally restricted to a submitted_date range (YYYY-MM-DD, inclusive). Read-only, capped."""
    clauses, params = [], []
    for col, val in (("office", office), ("status", status), ("service_type", service_type),
                     ("fraud_flag", fraud_flag)):
        if val:
            clauses.append(f"{col} = ?"); params.append(val)
    if date_from:
        clauses.append("submitted_date >= ?"); params.append(date_from)
    if date_to:
        clauses.append("submitted_date <= ?"); params.append(date_to)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(limit, 200)))
    rows = _con.execute(f"SELECT * FROM applications{where} LIMIT ?", params).fetchall()
    return [dict(r) for r in rows]


@mcp.resource("casework://office/{office}")
def office_summary(office: str) -> str:
    """Per-office lookup: total, counts by status and service_type, plus fraud-flag split.
    A directory-style read, not an aggregate analysis — no medians or backlog ageing here."""
    total = _con.execute("SELECT COUNT(*) FROM applications WHERE office = ?",
                         (office,)).fetchone()[0]
    if total == 0:
        return f"# {office}\n\nNo applications on record for this office."
    by_status = _con.execute("SELECT status, COUNT(*) c FROM applications WHERE office = ? "
                             "GROUP BY status ORDER BY c DESC", (office,)).fetchall()
    by_service = _con.execute("SELECT service_type, COUNT(*) c FROM applications WHERE office = ? "
                              "GROUP BY service_type ORDER BY c DESC", (office,)).fetchall()
    by_fraud = _con.execute("SELECT fraud_flag, COUNT(*) c FROM applications WHERE office = ? "
                            "GROUP BY fraud_flag ORDER BY c DESC", (office,)).fetchall()
    lines = [f"# {office} — caseload summary", f"", f"Total applications: {total}", "",
             "## By status"] + [f"- {r['status']}: {r['c']}" for r in by_status] + [
             "", "## By service type"] + [f"- {r['service_type']}: {r['c']}" for r in by_service] + [
             "", "## Fraud flag"] + [f"- {r['fraud_flag']}: {r['c']}" for r in by_fraud]
    return "\n".join(lines)


@mcp.resource("guidance://passport/processing")
def processing_guidance() -> str:
    "The published processing service standard the assistant must cite."
    with open(os.path.join(HERE, "guidance.md")) as f:
        return f.read()


if __name__ == "__main__":
    mcp.run()
