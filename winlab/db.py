"""Win Lab tables (stored in its own encrypted file: state/winlab.db.enc)."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (url TEXT PRIMARY KEY, domain TEXT, name TEXT, status TEXT,
  fmt TEXT, mapping TEXT, score REAL, records_last INTEGER, fails INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0,
  last_checked REAL, created REAL, note TEXT);
CREATE TABLE IF NOT EXISTS wins (id TEXT PRIMARY KEY, source TEXT, domain TEXT, actor TEXT, asset TEXT,
  action TEXT, amount REAL, is_usd INTEGER, ts REAL, url TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS pools (pool TEXT PRIMARY KEY, network TEXT, address TEXT, token TEXT, name TEXT,
  created_ts REAL, first_seen REAL, price0 REAL, liq0 REAL, price_last REAL, liq_last REAL, multiple REAL,
  label TEXT, labeled_ts REAL, early_done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS early_buys (pool TEXT, network TEXT, token TEXT, buyer TEXT, rank INTEGER,
  ts REAL, delay_s REAL, router TEXT, label TEXT, PRIMARY KEY (pool, buyer));
CREATE TABLE IF NOT EXISTS pm_markets (cid TEXT PRIMARY KEY, question TEXT, end_ts REAL, volume REAL,
  winner_idx INTEGER, category TEXT, done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS pm_pos (wallet TEXT, cid TEXT, outcome_idx INTEGER, shares REAL, cost REAL,
  avg_price REAL, profit REAL, won INTEGER, first_ts REAL, hours_before_close REAL, category TEXT,
  PRIMARY KEY (wallet, cid, outcome_idx));
CREATE TABLE IF NOT EXISTS stories (url TEXT PRIMARY KEY, source TEXT, title TEXT, ts REAL, data TEXT, tags TEXT,
  amount REAL, replicable INTEGER);
CREATE TABLE IF NOT EXISTS patterns (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, title TEXT,
  detail TEXT, strength REAL, p_value REAL, n INTEGER);
CREATE TABLE IF NOT EXISTS hypotheses (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, data TEXT);
CREATE TABLE IF NOT EXISTS health (ts REAL, part TEXT, seconds REAL, records INTEGER, problems TEXT);
"""
