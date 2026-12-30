"""Additive schema. The statistical records stay immutable through workflow changes."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS temporary_passwords(uid INTEGER PRIMARY KEY REFERENCES users(id));
CREATE TABLE IF NOT EXISTS intake(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id),
 uid INTEGER NOT NULL REFERENCES users(id), department TEXT NOT NULL,
 title TEXT NOT NULL, body TEXT NOT NULL, priority TEXT NOT NULL, due TEXT NOT NULL,
 tool TEXT NOT NULL, reference TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
 rev INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS intake_project ON intake(pid,uid);
CREATE TABLE IF NOT EXISTS intake_keys(
 iid INTEGER PRIMARY KEY REFERENCES intake(id), pid INTEGER NOT NULL REFERENCES projects(id),
 uid INTEGER NOT NULL REFERENCES users(id), token TEXT NOT NULL, UNIQUE(pid,uid,token));
CREATE TABLE IF NOT EXISTS intake_links(
 iid INTEGER PRIMARY KEY REFERENCES intake(id), pid INTEGER NOT NULL REFERENCES projects(id),
 department TEXT NOT NULL, external_id TEXT NOT NULL, uid INTEGER NOT NULL REFERENCES users(id),
 sha TEXT NOT NULL, line INTEGER NOT NULL, UNIQUE(pid,department,external_id));
CREATE TABLE IF NOT EXISTS work_events(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), uid INTEGER NOT NULL REFERENCES users(id),
 entity TEXT NOT NULL, target INTEGER NOT NULL, label TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS history_project ON work_events(pid,entity,target,id);
CREATE INDEX IF NOT EXISTS changes_project ON work_events(pid,id);
CREATE TABLE IF NOT EXISTS activity_reads(
 pid INTEGER NOT NULL REFERENCES projects(id), uid INTEGER NOT NULL REFERENCES users(id),
 through_id INTEGER NOT NULL REFERENCES work_events(id), PRIMARY KEY(pid,uid));
CREATE TABLE IF NOT EXISTS batches(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), code TEXT NOT NULL,
 source TEXT NOT NULL, shell TEXT NOT NULL, cutoff TEXT NOT NULL, rev INTEGER NOT NULL DEFAULT 1,
 require_numeric INTEGER NOT NULL DEFAULT 0, separate_signer INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'open', created TEXT NOT NULL, UNIQUE(pid,code));
CREATE TABLE IF NOT EXISTS batch_scopes(
 eid INTEGER PRIMARY KEY REFERENCES work_events(id), pid INTEGER NOT NULL REFERENCES projects(id),
 bid INTEGER NOT NULL REFERENCES batches(id), source TEXT NOT NULL, shell TEXT NOT NULL,
 cutoff TEXT NOT NULL, items TEXT);
CREATE INDEX IF NOT EXISTS scope_batch ON batch_scopes(pid,bid,eid);
CREATE TABLE IF NOT EXISTS tasks(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), bid INTEGER NOT NULL REFERENCES batches(id),
 iid INTEGER NOT NULL REFERENCES intake(id), output TEXT NOT NULL, title TEXT NOT NULL, tool TEXT NOT NULL,
 population TEXT NOT NULL, input_key TEXT NOT NULL, event_key TEXT NOT NULL,
 owner INTEGER NOT NULL REFERENCES users(id), reviewer INTEGER NOT NULL REFERENCES users(id),
 due TEXT NOT NULL, priority TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'assigned',
 rev INTEGER NOT NULL DEFAULT 1, rid INTEGER REFERENCES runs(id), created TEXT NOT NULL,
 UNIQUE(bid,output), CHECK (owner<>reviewer));
CREATE INDEX IF NOT EXISTS tasks_project ON tasks(pid,iid);
CREATE TABLE IF NOT EXISTS transfers(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), bid INTEGER NOT NULL REFERENCES batches(id),
 alias TEXT NOT NULL, fid INTEGER NOT NULL REFERENCES files(id), sha TEXT NOT NULL, snapshot_sha TEXT NOT NULL,
 reference TEXT NOT NULL,
 uid INTEGER NOT NULL REFERENCES users(id), created TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
 rev INTEGER NOT NULL DEFAULT 1, response TEXT NOT NULL DEFAULT '', reviewer INTEGER REFERENCES users(id));
CREATE UNIQUE INDEX IF NOT EXISTS active_transfer ON transfers(bid,alias) WHERE status='active';
CREATE UNIQUE INDEX IF NOT EXISTS proposed_transfer ON transfers(bid,alias) WHERE status='pending';
CREATE INDEX IF NOT EXISTS transfers_project ON transfers(pid,bid);
CREATE TABLE IF NOT EXISTS event_details(
 eid INTEGER PRIMARY KEY REFERENCES work_events(id), transfer_id INTEGER REFERENCES transfers(id),
 old_due TEXT, new_due TEXT, old_priority TEXT, new_priority TEXT);
CREATE TABLE IF NOT EXISTS jobs(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), tid INTEGER NOT NULL REFERENCES tasks(id),
 uid INTEGER NOT NULL REFERENCES users(id), token TEXT NOT NULL, task_rev INTEGER NOT NULL,
 plan TEXT NOT NULL, shell TEXT NOT NULL, version TEXT NOT NULL, created TEXT NOT NULL,
 started TEXT, finished TEXT, status TEXT NOT NULL DEFAULT 'queued', message TEXT NOT NULL DEFAULT '',
 rid INTEGER UNIQUE REFERENCES runs(id), parent INTEGER REFERENCES runs(id), log_id TEXT REFERENCES sas_failures(job),
 UNIQUE(pid,uid,token));
CREATE UNIQUE INDEX IF NOT EXISTS active_job ON jobs(tid) WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS jobs_by_project ON jobs(pid,id);
CREATE TABLE IF NOT EXISTS numeric_checks(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), tid INTEGER NOT NULL REFERENCES tasks(id),
 rid INTEGER NOT NULL REFERENCES runs(id), uid INTEGER NOT NULL REFERENCES users(id), created TEXT NOT NULL,
 digest TEXT NOT NULL, source_sha TEXT NOT NULL, status TEXT NOT NULL, job TEXT, archive_sha TEXT, archive BLOB);
CREATE INDEX IF NOT EXISTS numeric_by_run ON numeric_checks(rid,id);
CREATE UNIQUE INDEX IF NOT EXISTS numeric_running ON numeric_checks(rid) WHERE status='running';
CREATE TABLE IF NOT EXISTS quality(
 rid INTEGER PRIMARY KEY REFERENCES runs(id), pid INTEGER NOT NULL REFERENCES projects(id),
 tid INTEGER NOT NULL REFERENCES tasks(id), uid INTEGER NOT NULL REFERENCES users(id),
 created TEXT NOT NULL, compare_id INTEGER NOT NULL REFERENCES runs(id), program TEXT NOT NULL,
 reference TEXT NOT NULL, qc_sha TEXT NOT NULL, resolution TEXT NOT NULL, digest TEXT NOT NULL,
 numeric_id INTEGER REFERENCES numeric_checks(id), UNIQUE(pid,qc_sha));
CREATE TABLE IF NOT EXISTS handoffs(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), bid INTEGER NOT NULL REFERENCES batches(id),
 tid INTEGER NOT NULL REFERENCES tasks(id), rid INTEGER NOT NULL UNIQUE REFERENCES runs(id),
 uid INTEGER NOT NULL REFERENCES users(id), issuer INTEGER NOT NULL REFERENCES users(id),
 created TEXT NOT NULL, sha TEXT NOT NULL, digest TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'sent', rev INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS parcels(
 hid INTEGER PRIMARY KEY REFERENCES handoffs(id), content BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS handoffs_by_project ON handoffs(pid,uid);
CREATE TABLE IF NOT EXISTS citations(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), hid INTEGER NOT NULL REFERENCES handoffs(id),
 uid INTEGER NOT NULL REFERENCES users(id), reference TEXT NOT NULL, section TEXT NOT NULL, created TEXT NOT NULL,
 closed TEXT, closed_by INTEGER REFERENCES users(id), disposition TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS current_citation ON citations(hid,reference,section) WHERE closed IS NULL;
CREATE TABLE IF NOT EXISTS queries(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), tid INTEGER NOT NULL REFERENCES tasks(id),
 uid INTEGER NOT NULL REFERENCES users(id), target INTEGER NOT NULL REFERENCES users(id),
 topic TEXT NOT NULL, created TEXT NOT NULL, due TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'open', rev INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS queries_by_project ON queries(pid,tid,status);
"""
