CREATE TABLE IF NOT EXISTS source_registry(
 id INTEGER PRIMARY KEY, kind TEXT NOT NULL, locator TEXT NOT NULL, collected TEXT NOT NULL,
 confidence TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(kind,locator,digest));
CREATE TABLE IF NOT EXISTS evidence(
 id INTEGER PRIMARY KEY, entity TEXT NOT NULL, row_id INTEGER NOT NULL, field TEXT NOT NULL,
 value_json TEXT NOT NULL, source_id INTEGER NOT NULL REFERENCES source_registry,
 UNIQUE(entity,row_id,field,source_id));
CREATE TABLE IF NOT EXISTS keyword_inventory(
 id INTEGER PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES database_versions,
 token TEXT NOT NULL, classification TEXT NOT NULL, source_id INTEGER NOT NULL REFERENCES source_registry,
 UNIQUE(version_id,token,source_id));
CREATE TABLE IF NOT EXISTS discovery_runs(
 id INTEGER PRIMARY KEY, alias TEXT NOT NULL, version_id INTEGER NOT NULL REFERENCES database_versions,
 db_name TEXT NOT NULL, build TEXT NOT NULL, captured TEXT NOT NULL, source_id INTEGER NOT NULL REFERENCES source_registry,
 status TEXT NOT NULL CHECK(status IN ('pending','partial','approved','rejected')),
 errors TEXT NOT NULL, previous_id INTEGER REFERENCES discovery_runs);
CREATE TABLE IF NOT EXISTS observations(
 run_id INTEGER NOT NULL REFERENCES discovery_runs, section TEXT NOT NULL,
 ordinal INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(run_id,section,ordinal));
CREATE TABLE IF NOT EXISTS review_log(
 run_id INTEGER PRIMARY KEY REFERENCES discovery_runs, reviewer TEXT NOT NULL,
 decision TEXT NOT NULL, reviewed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS discovery_sections(
 run_id INTEGER NOT NULL REFERENCES discovery_runs, section TEXT NOT NULL,
 row_count INTEGER NOT NULL, PRIMARY KEY(run_id,section));
CREATE INDEX IF NOT EXISTS run_history ON discovery_runs(alias,status,id);
CREATE VIEW IF NOT EXISTS current_metadata AS
SELECT r.alias,r.version_id,r.captured,r.source_id,o.* FROM observations o JOIN discovery_runs r ON o.run_id=r.id
WHERE r.status='approved' AND r.id=(SELECT max(x.id) FROM discovery_runs x WHERE x.status='approved' AND x.alias=r.alias);
CREATE VIEW IF NOT EXISTS evidence_report AS SELECT e.*,s.kind,s.locator,s.collected,s.confidence FROM evidence e JOIN source_registry s ON e.source_id=s.id;
CREATE TABLE IF NOT EXISTS encoding_profiles(
 version_id INTEGER NOT NULL REFERENCES database_versions,encoding_id INTEGER NOT NULL REFERENCES character_encodings,
 server_supported TEXT,icu_supported TEXT,default_collation TEXT,max_bytes INTEGER NOT NULL,
 source_id INTEGER NOT NULL REFERENCES source_registry,PRIMARY KEY(encoding_id,source_id));
CREATE VIEW IF NOT EXISTS approved_inventory AS
SELECT m.alias,m.run_id,m.version_id,m.section,m.payload,m.captured,s.kind,s.confidence,s.locator
FROM current_metadata m JOIN source_registry s ON s.id=m.source_id
WHERE m.section IN ('types','encodings','collations','keywords','server','databases');
