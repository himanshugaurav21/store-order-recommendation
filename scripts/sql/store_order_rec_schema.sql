-- Store Order Recommendation System - Lakebase Postgres schema
-- Database: store_order_rec on Lakebase instance store-order-reco-lakebase
-- Operational state store for the Store Order Workbench: low-latency reads/writes
-- for active recommendation state, approvals/overrides, collaboration threads,
-- explainability summaries, and user task queues.

BEGIN;

-- Active recommendation state (mirrors serving.active_recommendations, kept hot
-- so the app reads/writes approval state without a warehouse round-trip).
CREATE TABLE IF NOT EXISTS recommendations (
    rec_id              TEXT PRIMARY KEY,
    store_id            TEXT NOT NULL,
    store_name          TEXT,
    region              TEXT,
    department          TEXT,
    category            TEXT,
    sku_id              TEXT NOT NULL,
    sku_name            TEXT,
    rec_date            DATE,
    recommended_qty     INTEGER NOT NULL,
    override_qty        INTEGER,
    confidence_score    NUMERIC,
    confidence_tier     TEXT,
    stockout_risk_score NUMERIC,
    approval_status     TEXT NOT NULL DEFAULT 'pending',  -- pending|approved|overridden|rejected
    explanation_summary TEXT,
    assigned_to         TEXT,
    pilot_flag          BOOLEAN DEFAULT FALSE,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_rec_store ON recommendations(store_id);
CREATE INDEX IF NOT EXISTS idx_rec_status ON recommendations(approval_status);
CREATE INDEX IF NOT EXISTS idx_rec_dept ON recommendations(department);

-- Approval / override action log (audit trail of what changed and why).
CREATE TABLE IF NOT EXISTS approvals (
    approval_id   BIGSERIAL PRIMARY KEY,
    rec_id        TEXT NOT NULL REFERENCES recommendations(rec_id) ON DELETE CASCADE,
    action        TEXT NOT NULL,          -- approve|override|reject
    final_qty     INTEGER,
    reason_code   TEXT,
    comment       TEXT,
    actor         TEXT NOT NULL,
    actor_role    TEXT NOT NULL DEFAULT 'store_manager',  -- store_manager|planner
    created_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_approvals_rec ON approvals(rec_id);

-- Peer collaboration threads scoped to store / department / sku / recommendation.
CREATE TABLE IF NOT EXISTS discussion_threads (
    thread_id     BIGSERIAL PRIMARY KEY,
    scope_type    TEXT NOT NULL,          -- store|department|sku|recommendation
    scope_id      TEXT NOT NULL,
    rec_id        TEXT,
    department    TEXT,
    store_segment TEXT,
    title         TEXT,
    created_by    TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_threads_scope ON discussion_threads(scope_type, scope_id);

CREATE TABLE IF NOT EXISTS discussion_messages (
    message_id    BIGSERIAL PRIMARY KEY,
    thread_id     BIGINT NOT NULL REFERENCES discussion_threads(thread_id) ON DELETE CASCADE,
    rec_id        TEXT,
    author        TEXT NOT NULL,
    author_role   TEXT NOT NULL DEFAULT 'store_manager',
    body          TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON discussion_messages(thread_id);

-- User task queues (which recommendations are waiting on which user/role).
CREATE TABLE IF NOT EXISTS user_tasks (
    task_id       BIGSERIAL PRIMARY KEY,
    rec_id        TEXT NOT NULL,
    assigned_to   TEXT,
    queue         TEXT NOT NULL DEFAULT 'review',   -- review|approved|escalated
    role          TEXT NOT NULL DEFAULT 'store_manager',
    status        TEXT NOT NULL DEFAULT 'open',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tasks_assignee ON user_tasks(assigned_to, queue);

COMMIT;
