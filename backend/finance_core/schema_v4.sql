CREATE TABLE cf_plan_versions_v4 (
  version INTEGER PRIMARY KEY CHECK(version >= 1),
  effective_date TEXT NOT NULL,
  created_at TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN ('baseline','create','edit','delete','restore','undo')),
  restored_from INTEGER REFERENCES cf_plan_versions_v4(version),
  plans_json TEXT NOT NULL CHECK(json_valid(plans_json))
) STRICT;
CREATE TRIGGER cf_plan_version_no_update BEFORE UPDATE ON cf_plan_versions_v4 BEGIN SELECT RAISE(ABORT,'Plan versions are immutable'); END;
CREATE TRIGGER cf_plan_version_no_delete BEFORE DELETE ON cf_plan_versions_v4 BEGIN SELECT RAISE(ABORT,'Plan versions are immutable'); END;

CREATE TABLE living_record_drafts_v4 (
  observed_date TEXT PRIMARY KEY,
  revision TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
) STRICT;
CREATE TABLE living_records_v4 (
  id TEXT PRIMARY KEY,
  observed_date TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK(revision >= 1),
  supersedes TEXT UNIQUE REFERENCES living_records_v4(id),
  published_at TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  UNIQUE(observed_date, revision)
) STRICT;
CREATE TRIGGER living_record_no_update BEFORE UPDATE ON living_records_v4 BEGIN SELECT RAISE(ABORT,'Published records are immutable'); END;
CREATE TRIGGER living_record_no_delete BEFORE DELETE ON living_records_v4 BEGIN SELECT RAISE(ABORT,'Published records are immutable'); END;

CREATE TABLE living_cash_reviews_v4 (
  id TEXT PRIMARY KEY,
  record_id TEXT NOT NULL REFERENCES living_records_v4(id),
  revision INTEGER NOT NULL CHECK(revision >= 1),
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  UNIQUE(record_id, revision)
) STRICT;
CREATE TRIGGER living_cash_review_no_update BEFORE UPDATE ON living_cash_reviews_v4 BEGIN SELECT RAISE(ABORT,'Cash evidence revisions are immutable'); END;
CREATE TRIGGER living_cash_review_no_delete BEFORE DELETE ON living_cash_reviews_v4 BEGIN SELECT RAISE(ABORT,'Cash evidence revisions are immutable'); END;

CREATE TABLE living_thresholds_v4 (
  version INTEGER PRIMARY KEY CHECK(version >= 1),
  effective_date TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
) STRICT;
CREATE TRIGGER living_thresholds_no_update BEFORE UPDATE ON living_thresholds_v4 BEGIN SELECT RAISE(ABORT,'Threshold versions are immutable'); END;
CREATE TRIGGER living_thresholds_no_delete BEFORE DELETE ON living_thresholds_v4 BEGIN SELECT RAISE(ABORT,'Threshold versions are immutable'); END;
