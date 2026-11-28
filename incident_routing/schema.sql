CREATE TABLE IF NOT EXISTS incidents (
    event_id TEXT PRIMARY KEY,
    service TEXT NOT NULL,
    recommendation TEXT CHECK (recommendation IN ('availability', 'capacity', 'certificates')),
    confidence DOUBLE PRECISION CHECK (confidence >= 0 AND confidence <= 1),
    model_version TEXT,
    routing_reason TEXT NOT NULL CHECK (routing_reason IN ('recommended', 'low_confidence', 'model_unavailable')),
    operator_queue TEXT CHECK (operator_queue IN ('availability', 'capacity', 'certificates')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS routing_changes (
    change_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES incidents (event_id),
    previous_queue TEXT,
    new_queue TEXT NOT NULL CHECK (new_queue IN ('availability', 'capacity', 'certificates')),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS incidents_by_recency ON incidents (created_at DESC, event_id DESC);
