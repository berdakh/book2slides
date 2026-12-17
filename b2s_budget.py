"""Persistent production-only spend ledger. Reserve estimates before dispatch."""
import sqlite3
import uuid
from pathlib import Path
import math
import b2s_price as price


class Ledger:
    def __init__(self, root):
        self.path = Path(root)/"production-budget.sqlite3"
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, revision TEXT, lecture INTEGER, role TEXT, model TEXT, estimate REAL, actual REAL, status TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value REAL)")

    def connect(self):
        return sqlite3.connect(self.path,timeout=10,isolation_level="IMMEDIATE")

    @staticmethod
    def totals(db):
        row=db.execute("SELECT COALESCE(SUM(COALESCE(actual,estimate,0)),0), COUNT(CASE WHEN COALESCE(actual,estimate) IS NULL THEN 1 END), COUNT(CASE WHEN status='reserved' OR status='uncertain' THEN 1 END) FROM calls").fetchone()
        return dict(spent=row[0],unknown=row[1],uncertain=row[2])

    def summary(self):
        with self.connect() as db:
            return self.totals(db)

    @property
    def limit(self):
        with self.connect() as db:
            row=db.execute("SELECT value FROM config WHERE key='limit'").fetchone()
            return row[0] if row else 0

    def set_limit(self,value):
        if not math.isfinite(value) or value<0:
            raise ValueError("Invalid production budget.")
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO config VALUES ('limit',?)",(value,))

    @staticmethod
    def check(summary,amount,limit):
        if limit and (amount is None or summary["unknown"] or summary["spent"]+amount>limit):
            raise ValueError("Paused before the next call. Check the persistent budget and unknown charges.")

    def reserve(self,revision,lecture,job,amount,limit):
        id=uuid.uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self.check(self.totals(db),amount,limit)
            db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,NULL,'reserved')",
                       (id,revision,lecture,job["role"],job["model"],amount))
        return id

    def finish(self,id,model,tokens):
        valid=(isinstance(tokens,(list,tuple)) and len(tokens)==2 and
               all(type(n)==int and n>=0 for n in tokens) and any(tokens))
        actual=price.cost(model,*tokens) if valid else None
        with self.connect() as db:
            db.execute("UPDATE calls SET actual=?,status=? WHERE id=? AND status IN ('reserved','uncertain')",
                       (actual,"reported" if actual is not None else "uncertain",id))
