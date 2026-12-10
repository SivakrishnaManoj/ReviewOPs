CREATE TABLE investigations (
    investigation_id TEXT PRIMARY KEY,
    request JSONB NOT NULL,
    report JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX investigations_created_idx ON investigations (created_at DESC, investigation_id);

CREATE TABLE action_decisions (
    investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id),
    action_index INTEGER NOT NULL CHECK (action_index >= 0),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    reviewer TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    decided_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (investigation_id, action_index)
);

CREATE TABLE review_labels (
    review_id TEXT NOT NULL REFERENCES reviews(review_id),
    theme TEXT NOT NULL CHECK (theme IN
      ('quality', 'delivery', 'value', 'usability', 'support', 'other')),
    reviewer TEXT NOT NULL,
    labelled_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (review_id, theme)
);

-- Expression index avoids rewriting imported rows with a new generated column.
CREATE INDEX reviews_text_search_idx ON reviews USING GIN
    (to_tsvector('english', title || ' ' || body));
