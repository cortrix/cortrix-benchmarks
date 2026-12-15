"""Conservative CNY reservations across processes and service restarts."""
import json
import sqlite3
import time
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

from .settings import budget_cap_micros, budget_stop_fraction

LIMIT_MICROS = budget_cap_micros()
STOP_MICROS = int(Decimal(LIMIT_MICROS) * budget_stop_fraction())
PRICE_VERSION = "deepseek-flash-peak-upper-bound"
PRICE_SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"


class BudgetExceeded(Exception):
    pass


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS charges (
              request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
              reserved_micros INTEGER NOT NULL, charged_micros INTEGER,
              status TEXT NOT NULL, usage_json TEXT, price_version TEXT NOT NULL,
              created_at REAL NOT NULL, updated_at REAL NOT NULL)""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=20000")
        return db

    def request_ordinal(self,request_id):
        with self.connect() as db:
            row=db.execute('SELECT rowid,run_id FROM charges WHERE request_id=?',(request_id,)).fetchone()
            if not row:raise ValueError('Unknown reserved request')
            return db.execute('SELECT COUNT(*) FROM charges WHERE run_id=? AND rowid<=?',(row['run_id'],row['rowid'])).fetchone()[0]

    @staticmethod
    def upper_cost(input_tokens, output_tokens):
        # Peak noncached rates also bound cache hits and off-peak calls.
        return int((Decimal(input_tokens) * 2 + Decimal(output_tokens) * 8)
                   .to_integral_value(rounding=ROUND_CEILING))

    def reserve(self, request_id, run_id, max_output_tokens=4096, max_requests=None):
        amount = self.upper_cost(1_000_000, max_output_tokens)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM charges WHERE request_id=?", (request_id,)).fetchone():
                raise ValueError("Duplicate billing request ID")
            if max_requests is not None and db.execute("SELECT COUNT(*) FROM charges WHERE run_id=?", (run_id,)).fetchone()[0] >= max_requests:
                raise BudgetExceeded("Model round limit exceeded")
            total = db.execute("SELECT COALESCE(SUM(COALESCE(charged_micros,reserved_micros)),0) FROM charges").fetchone()[0]
            if total + amount > LIMIT_MICROS:
                raise BudgetExceeded("Spend cap exhausted")
            # An optional limits file can only tighten the spend cap.
            limits_path = self.path.with_suffix(self.path.suffix + '.limits.json')
            if limits_path.exists():
                limits = json.loads(limits_path.read_text())
                cap, requests = limits['max_total_micros'], limits['max_total_requests']
                if type(cap) is not int or type(requests) is not int or cap < 0 or requests < 0:
                    raise ValueError('Invalid execution budget limits')
                count = db.execute('SELECT COUNT(*) FROM charges').fetchone()[0]
                if total + amount > cap or count + 1 > requests:
                    raise BudgetExceeded('Spend limit exhausted')
            now = time.time()
            db.execute("INSERT INTO charges VALUES (?,?,?,?,?,?,?,?,?)",
                       (request_id, run_id, amount, None, "reserved", None, PRICE_VERSION, now, now))
        return amount

    def settle(self, request_id, usage):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM charges WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                raise ValueError("Unknown billing request ID")
            if row['status'] != 'reserved':
                return
            valid = (isinstance(usage, dict) and
                     isinstance(usage.get('prompt_tokens'), int) and
                     isinstance(usage.get('completion_tokens'), int) and
                     0 <= usage['prompt_tokens'] <= 1_000_000 and
                     usage['completion_tokens'] >= 0)
            amount = self.upper_cost(usage['prompt_tokens'], usage['completion_tokens']) if valid else row['reserved_micros']
            status = 'estimated_upper_bound' if valid else 'unresolved_reserved'
            db.execute("UPDATE charges SET charged_micros=?,status=?,usage_json=?,updated_at=? WHERE request_id=?",
                       (amount, status, json.dumps(usage) if valid else None, time.time(), request_id))

    def snapshot(self):
        with self.connect() as db:
            total = db.execute("SELECT COALESCE(SUM(COALESCE(charged_micros,reserved_micros)),0) FROM charges").fetchone()[0]
            pending = db.execute("SELECT COUNT(*) FROM charges WHERE status IN ('reserved','unresolved_reserved')").fetchone()[0]
            count = db.execute("SELECT COUNT(*) FROM charges").fetchone()[0]
        return dict(currency='CNY', limit=str(Decimal(LIMIT_MICROS)/1_000_000), stop_threshold=str(Decimal(STOP_MICROS)/1_000_000), accounted_upper_bound=str(Decimal(total)/1_000_000),
                    remaining_upper_bound=str(Decimal(max(0,LIMIT_MICROS-total))/1_000_000),
                    request_count=count, unresolved_count=pending, accounting='estimated_upper_bound',
                    price_version=PRICE_VERSION, price_source=PRICE_SOURCE)
