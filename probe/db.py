"""Database schema for Atlas (global non-US systems) & Siege (deep rule-inversion sandbox)."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS atlas_systems (
  id TEXT PRIMARY KEY,
  name TEXT,
  region TEXT,
  category TEXT,
  pool_size_usd REAL,
  rule_summary TEXT,
  data_urls TEXT,
  access_from_ethiopia TEXT,
  access_score REAL,
  potential_score REAL,
  combined_score REAL,
  probes_done INTEGER DEFAULT 0,
  last_probed REAL DEFAULT 0,
  created REAL,
  raw_json TEXT
);

CREATE TABLE IF NOT EXISTS siege_trials (
  id TEXT PRIMARY KEY,
  system_id TEXT,
  day TEXT,
  hypothesis_title TEXT,
  inverted_assumption TEXT,
  mechanism_code_spec TEXT,
  trials_run INTEGER,
  raw_edge_pct REAL,
  net_edge_after_friction_pct REAL,
  sharpe_deflated REAL,
  capacity_ceiling_usd REAL,
  compounded_500_to_usd REAL,
  survival_rate REAL,
  passed_code_gate INTEGER,
  critic_verdict TEXT,
  critic_notes TEXT,
  scores_json TEXT,
  ts REAL
);

CREATE TABLE IF NOT EXISTS api_credits (
  month TEXT,
  service TEXT,
  used INTEGER,
  PRIMARY KEY(month, service)
);
"""
