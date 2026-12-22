-- Phase 1 schema (handbook §10). Requires PostgreSQL 15+ (NULLS NOT DISTINCT).

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS core;    -- cells, sources, features, predictions
CREATE SCHEMA IF NOT EXISTS labels;
CREATE SCHEMA IF NOT EXISTS review;  -- warnings and audit

CREATE TABLE core.cells (
  cell_id TEXT PRIMARY KEY,                   -- H3 index as text
  grid_version TEXT NOT NULL,
  geom geometry(Polygon,4326) NOT NULL,
  area_name TEXT,
  centroid_lat DOUBLE PRECISION, centroid_lon DOUBLE PRECISION   -- D-033: the app finds its cell on the phone
);

CREATE TABLE core.source_records (
  record_id BIGSERIAL PRIMARY KEY,
  source_name TEXT NOT NULL, source_key TEXT,
  observed_at TIMESTAMPTZ, valid_time TIMESTAMPTZ, issued_at TIMESTAMPTZ,
  available_at TIMESTAMPTZ, retrieved_at TIMESTAMPTZ NOT NULL,
  lead_offset_days SMALLINT,                  -- Previous Runs N, when applicable
  data_version TEXT NOT NULL, payload_path TEXT,
  -- Previous Runs gives several N per valid hour, so N is part of the key.
  UNIQUE NULLS NOT DISTINCT (source_name, source_key, valid_time, lead_offset_days, data_version)
);

CREATE TABLE core.feature_snapshots (
  snapshot_id BIGSERIAL PRIMARY KEY,
  cell_id TEXT NOT NULL REFERENCES core.cells,
  issue_time TIMESTAMPTZ NOT NULL,
  window_start TIMESTAMPTZ NOT NULL, window_end TIMESTAMPTZ NOT NULL,
  feature_version TEXT NOT NULL, data_version TEXT NOT NULL,
  features JSONB NOT NULL,
  max_available_at TIMESTAMPTZ NOT NULL,      -- latest available_at among inputs
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (max_available_at <= issue_time),
  CHECK (window_start = issue_time AND window_end = issue_time + interval '24 hours'),
  UNIQUE (cell_id, issue_time, feature_version)
);

CREATE TABLE core.predictions (
  prediction_id BIGSERIAL PRIMARY KEY,
  snapshot_id BIGINT NOT NULL REFERENCES core.feature_snapshots,
  cell_id TEXT NOT NULL, issue_time TIMESTAMPTZ NOT NULL,
  hazard TEXT NOT NULL DEFAULT 'flood' CHECK (hazard IN ('flood', 'heat')),
  window_start TIMESTAMPTZ NOT NULL, window_end TIMESTAMPTZ NOT NULL,
  model_version TEXT NOT NULL, feature_version TEXT NOT NULL,
  score REAL NOT NULL,
  probability REAL CHECK (probability BETWEEN 0 AND 1),   -- NULL until calibration is validated
  conformal_set SMALLINT[],                                -- NULL before MS5; may be '{}'
  empty_set BOOLEAN NOT NULL DEFAULT false,
  risk_category TEXT NOT NULL CHECK (risk_category IN ('low','review','high','insufficient_data')),
  data_freshness JSONB NOT NULL,                           -- per-source age and status
  drivers JSONB NOT NULL DEFAULT '[]',                     -- top SHAP drivers shown with the prediction (D-018)
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (cell_id, hazard, issue_time, model_version)
);

CREATE TABLE core.prediction_runs (                        -- one row per import of a daily run (§11.1)
  run_id BIGSERIAL PRIMARY KEY,
  issue_time TIMESTAMPTZ NOT NULL,
  hazard TEXT NOT NULL DEFAULT 'flood' CHECK (hazard IN ('flood', 'heat')),
  model_version TEXT NOT NULL, feature_version TEXT NOT NULL,
  started_at TIMESTAMPTZ NOT NULL, finished_at TIMESTAMPTZ,
  status TEXT NOT NULL CHECK (status IN ('running','succeeded','failed')),
  rows INTEGER NOT NULL DEFAULT 0,
  freshness JSONB NOT NULL DEFAULT '{}'
);

CREATE TABLE labels.evidence (
  evidence_id BIGSERIAL PRIMARY KEY,
  source_record_id BIGINT REFERENCES core.source_records,
  event_start TIMESTAMPTZ, event_end TIMESTAMPTZ,
  geom geometry(Geometry,4326),
  location_precision TEXT CHECK (location_precision IN ('exact','street','neighbourhood','district')),
  quality TEXT CHECK (quality IN ('high','medium','low')),
  severity SMALLINT CHECK (severity BETWEEN 0 AND 3)
);

CREATE TABLE labels.labels (
  label_id BIGSERIAL PRIMARY KEY,
  cell_id TEXT NOT NULL REFERENCES core.cells,
  window_start TIMESTAMPTZ NOT NULL, window_end TIMESTAMPTZ NOT NULL,
  hazard TEXT NOT NULL DEFAULT 'flood',
  label SMALLINT CHECK (label IN (0,1)),                   -- NULL = unknown
  negative_basis TEXT,                                     -- required when label = 0
  method TEXT NOT NULL CHECK (method IN ('protocol','label_model','reviewed')),
  label_model_p REAL,
  evidence_ids BIGINT[] NOT NULL DEFAULT '{}',
  protocol_version TEXT NOT NULL,
  reviewer_code TEXT, reviewed_at TIMESTAMPTZ, rationale TEXT,
  CHECK (label IS DISTINCT FROM 0 OR negative_basis IS NOT NULL),
  UNIQUE (cell_id, window_start, hazard, method, protocol_version)
);

CREATE TABLE review.warnings (
  warning_id UUID PRIMARY KEY,
  cell_id TEXT NOT NULL, hazard TEXT NOT NULL DEFAULT 'flood',
  status TEXT NOT NULL CHECK (status IN ('draft','active','expired','cancelled')),
  severity TEXT NOT NULL CHECK (severity IN ('yellow','amber','red')),
  prediction_id BIGINT NOT NULL,          -- reference only; evidence copied below
  model_version TEXT NOT NULL, probability REAL, conformal_set SMALLINT[],
  reason TEXT NOT NULL,                   -- human-readable rationale
  replaces_warning_id UUID REFERENCES review.warnings,
  issued_at TIMESTAMPTZ, expires_at TIMESTAMPTZ NOT NULL,
  reviewed_by TEXT, updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- One draft and one active warning per cell and hazard. A replacement can be drafted while the
-- old warning is active; activating it cancels the old one in the same transaction.
CREATE UNIQUE INDEX one_draft_warning ON review.warnings (cell_id, hazard) WHERE status = 'draft';
CREATE UNIQUE INDEX one_active_warning ON review.warnings (cell_id, hazard) WHERE status = 'active';

CREATE TABLE review.warning_events (            -- audit log of every transition
  event_id BIGSERIAL PRIMARY KEY,
  warning_id UUID NOT NULL REFERENCES review.warnings,
  from_status TEXT, to_status TEXT NOT NULL,
  actor TEXT NOT NULL, reason TEXT NOT NULL,
  at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE review.users (                               -- dashboard sign-in (cookie auth, two roles)
  username TEXT PRIMARY KEY,
  role TEXT NOT NULL CHECK (role IN ('operator','reviewer')),
  password_hash TEXT NOT NULL                              -- ASP.NET Core Identity PasswordHasher (PBKDF2)
);

-- Message templates (§11.4): texts live in configs/message_templates.csv; approvals are bound to the
-- SHA-256 of the exact text, so editing a text voids its approvals.
CREATE TABLE review.template_approvals (
  approval_id BIGSERIAL PRIMARY KEY,
  template_id TEXT NOT NULL, language TEXT NOT NULL CHECK (language IN ('en','pcm','yo')),
  text_hash TEXT NOT NULL, reviewer TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('approve','changes')),
  comment TEXT NOT NULL DEFAULT '', at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (template_id, language, text_hash, reviewer)
);

CREATE TABLE review.comprehension_tests (                  -- RQ5: residents who understood the message
  test_id BIGSERIAL PRIMARY KEY,
  template_id TEXT NOT NULL, language TEXT NOT NULL, text_hash TEXT NOT NULL,
  tested INTEGER NOT NULL CHECK (tested > 0), understood INTEGER NOT NULL CHECK (understood BETWEEN 0 AND tested),
  notes TEXT NOT NULL DEFAULT '', recorded_by TEXT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ON core.cells USING GIST (geom);
CREATE INDEX ON labels.evidence USING GIST (geom);
CREATE INDEX ON core.predictions (issue_time DESC, cell_id);

-- Resident flood reports from the app (D-030): no name, phone or account; position rounded to ~100 m.
CREATE TABLE review.citizen_reports (
  report_id UUID PRIMARY KEY,
  hazard TEXT NOT NULL DEFAULT 'flood' CHECK (hazard = 'flood'),
  lat DOUBLE PRECISION NOT NULL, lon DOUBLE PRECISION NOT NULL,
  place_text TEXT NOT NULL DEFAULT '',
  observed_at TIMESTAMPTZ NOT NULL, received_at TIMESTAMPTZ NOT NULL,
  severity SMALLINT NOT NULL CHECK (severity BETWEEN 1 AND 3),
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','accepted','rejected')),
  reviewed_by TEXT, reviewed_at TIMESTAMPTZ, review_note TEXT
);
CREATE INDEX ON review.citizen_reports (status, received_at);

-- Two-week outlook (D-033): automatic levels for the resident app, recomputed every evening.
CREATE TABLE core.outlook_issues (
  issue_id BIGSERIAL PRIMARY KEY,
  issued_at TIMESTAMPTZ NOT NULL UNIQUE,
  model_versions TEXT NOT NULL, feature_version TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  imported_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE core.outlook_levels (
  outlook_level_id BIGSERIAL PRIMARY KEY,
  issue_id BIGINT NOT NULL REFERENCES core.outlook_issues,
  cell_id TEXT NOT NULL REFERENCES core.cells,
  hazard TEXT NOT NULL CHECK (hazard IN ('flood','heat')),
  day SMALLINT NOT NULL CHECK (day BETWEEN 1 AND 16),
  date TEXT NOT NULL,
  window_start TIMESTAMPTZ NOT NULL, window_end TIMESTAMPTZ NOT NULL,
  lead_days SMALLINT NOT NULL,
  confidence TEXT NOT NULL CHECK (confidence IN ('final','medium','low','very_low')),
  level TEXT NOT NULL CHECK (level IN ('unknown','none','watch','yellow','amber','red')),
  probability REAL,
  category TEXT NOT NULL,
  UNIQUE (issue_id, cell_id, hazard, day)
);

-- Outlook alarms by push (D-034): an anonymous Expo push token, the area and the language only.
CREATE TABLE review.push_subscriptions (
  token TEXT PRIMARY KEY,                     -- Expo push token, or a web push endpoint (D-035)
  kind TEXT NOT NULL DEFAULT 'expo' CHECK (kind IN ('expo','web')),
  p256dh TEXT, auth TEXT,
  cell_id TEXT NOT NULL REFERENCES core.cells,
  language TEXT NOT NULL CHECK (language IN ('en','pcm','yo')),
  told TEXT NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL, last_sent_at TIMESTAMPTZ
);
CREATE INDEX ON review.push_subscriptions (cell_id);
