CREATE TABLE data_lifecycle_policies (
 category VARCHAR(60) PRIMARY KEY,
 enabled BOOLEAN NOT NULL,
 retention_days INTEGER NOT NULL CHECK (retention_days >= 0),
 last_run_at BIGINT,
 updated_at BIGINT NOT NULL
);

CREATE TABLE data_lifecycle_runs (
 id VARCHAR(100) PRIMARY KEY,
 started_at BIGINT NOT NULL,
 finished_at BIGINT NOT NULL,
 trigger VARCHAR(20) NOT NULL,
 category VARCHAR(60) NOT NULL,
 cutoff_at BIGINT NOT NULL,
 affected_rows INTEGER NOT NULL,
 outcome VARCHAR(20) NOT NULL,
 details VARCHAR(500) NOT NULL
);
CREATE INDEX data_lifecycle_runs_time ON data_lifecycle_runs(started_at DESC);
CREATE INDEX authentication_events_retention ON authentication_events(created_at);
CREATE INDEX product_sync_runs_retention ON product_sync_runs(updated_at);
CREATE INDEX product_sync_items_run ON product_sync_items(run_id);
CREATE INDEX job_outbox_published_retention ON job_outbox(published_at) WHERE state='published';
CREATE INDEX pdd_event_spool_delivered_retention ON pdd_event_spool(delivered_at) WHERE state='delivered';
CREATE INDEX conversations_retention ON conversations(updated_at);
CREATE INDEX agent_runs_message_state ON agent_runs(message_id,state);
CREATE INDEX send_commands_draft_state ON send_commands(draft_id,state);
CREATE INDEX send_commands_manual_state ON send_commands(manual_reply_id,state);

INSERT INTO data_lifecycle_policies(category,enabled,retention_days,updated_at) VALUES
 ('authentication_events',TRUE,180,(extract(epoch from clock_timestamp())*1000)::BIGINT),
 ('product_sync_history',TRUE,90,(extract(epoch from clock_timestamp())*1000)::BIGINT),
 ('published_job_outbox',TRUE,30,(extract(epoch from clock_timestamp())*1000)::BIGINT),
 ('delivered_event_payloads',TRUE,30,(extract(epoch from clock_timestamp())*1000)::BIGINT),
 ('customer_content',FALSE,365,(extract(epoch from clock_timestamp())*1000)::BIGINT);
