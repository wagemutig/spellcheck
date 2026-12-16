"""Analytics store (SQLite on the Pi). Per-check stats, findings with short context, opt-in full texts."""
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, user TEXT NOT NULL, version TEXT, lang TEXT, input_type TEXT,
  pages INTEGER, chars INTEGER, words INTEGER,
  t_extract REAL, t_lt REAL, t_llm REAL, t_total REAL, llm_ok INTEGER,
  n_lt INTEGER, n_ki INTEGER, n_both INTEGER, n_spelling INTEGER, n_grammar INTEGER, n_style INTEGER, n_ai INTEGER,
  typography INTEGER, n_typo INTEGER, est_total REAL);
CREATE TABLE IF NOT EXISTS findings (
  id INTEGER PRIMARY KEY, check_id INTEGER NOT NULL REFERENCES checks(id) ON DELETE CASCADE, ts TEXT NOT NULL,
  source TEXT, rule TEXT, category TEXT, kind TEXT, flagged TEXT, before TEXT, after TEXT, suggestion TEXT);
CREATE TABLE IF NOT EXISTS texts (
  id INTEGER PRIMARY KEY, check_id INTEGER NOT NULL REFERENCES checks(id) ON DELETE CASCADE, ts TEXT NOT NULL,
  user TEXT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_checks_ts ON checks(ts);
CREATE INDEX IF NOT EXISTS idx_findings_check ON findings(check_id);
"""
CHECK_COLS = ["user", "version", "lang", "input_type", "pages", "chars", "words", "t_extract", "t_lt", "t_llm",
              "t_total", "llm_ok", "n_lt", "n_ki", "n_both", "n_spelling", "n_grammar", "n_style", "n_ai", "typography", "n_typo", "est_total"]
FINDING_COLS = ["source", "rule", "category", "kind", "flagged", "before", "after", "suggestion"]
TABLES = ("checks", "findings", "texts")


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def context(text, start, end, words=5):
    before = " ".join(text[:start].split()[-words:])
    after = " ".join(text[end:].split()[:words])
    return before, after


def finding_rows(text, matches):
    rows = []
    for m in matches:
        a, b = m["offset"], m["offset"] + m["length"]
        before, after = context(text, a, b)
        source = "ki" if m["kind"] == "ai" else ("both" if m.get("also_ai") else "lt")
        rows.append({"source": source, "rule": m.get("rule", ""), "category": m.get("category", ""),
                     "kind": m["kind"], "flagged": text[a:b], "before": before, "after": after,
                     "suggestion": (m.get("replacements") or [""])[0]})
    return rows


class Store:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        have = {r[1] for r in self.db.execute("PRAGMA table_info(checks)")}
        for col in ("typography", "n_typo", "est_total"):  # migrate databases created by 1.3.0
            if col not in have:
                self.db.execute(f"ALTER TABLE checks ADD COLUMN {col} {'REAL' if col == 'est_total' else 'INTEGER'}")

    def query(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def record(self, check, findings, text=None, now=None):
        ts = _iso(now or datetime.now(timezone.utc))
        with self.lock:
            cur = self.db.cursor()
            cur.execute("BEGIN")
            cur.execute(f"INSERT INTO checks (ts,{','.join(CHECK_COLS)}) VALUES (?{',?' * len(CHECK_COLS)})",
                        [ts] + [check.get(c) for c in CHECK_COLS])
            cid = cur.lastrowid
            cur.executemany(f"INSERT INTO findings (check_id,ts,{','.join(FINDING_COLS)}) "
                            f"VALUES (?,?{',?' * len(FINDING_COLS)})",
                            [[cid, ts] + [f.get(c, "") for c in FINDING_COLS] for f in findings])
            if text:
                cur.execute("INSERT INTO texts (check_id,ts,user,text) VALUES (?,?,?,?)", (cid, ts, check["user"], text))
            cur.execute("COMMIT")
        return cid

    def purge(self, detail_days=90, stats_days=365, now=None):
        now = now or datetime.now(timezone.utc)
        d, s = _iso(now - timedelta(days=detail_days)), _iso(now - timedelta(days=stats_days))
        with self.lock:
            self.db.execute("DELETE FROM findings WHERE ts < ?", (d,))
            self.db.execute("DELETE FROM texts WHERE ts < ?", (d,))
            self.db.execute("DELETE FROM checks WHERE ts < ?", (s,))

    def delete_user(self, user):
        with self.lock:
            return self.db.execute("DELETE FROM checks WHERE user = ?", (user,)).rowcount

    def delete_text(self, text_id):
        with self.lock:
            self.db.execute("DELETE FROM texts WHERE id = ?", (text_id,))

    def export(self, table):
        if table not in TABLES:
            raise ValueError(table)
        with self.lock:
            cur = self.db.execute(f"SELECT * FROM {table} ORDER BY id")
            return [d[0] for d in cur.description], cur.fetchall()
