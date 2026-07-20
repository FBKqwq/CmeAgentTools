CREATE TABLE IF NOT EXISTS agent_session_state (
    session_id VARCHAR(128) NOT NULL,
    patient_id BIGINT NULL,
    records_id BIGINT NULL,
    current_stage VARCHAR(32) NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    state_json JSON NOT NULL,
    version BIGINT UNSIGNED NOT NULL DEFAULT 1,
    created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
        ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (session_id),
    KEY idx_agent_session_state_patient (patient_id),
    KEY idx_agent_session_state_records (records_id),
    KEY idx_agent_session_state_status_updated (status, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS agent_session_state_event (
    event_id BIGINT NOT NULL AUTO_INCREMENT,
    session_id VARCHAR(128) NOT NULL,
    request_id VARCHAR(64) NOT NULL,
    operation VARCHAR(32) NOT NULL,
    stage_key VARCHAR(32) NULL,
    question_no INT UNSIGNED NULL,
    change_keys JSON NULL,
    state_version BIGINT UNSIGNED NOT NULL,
    created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (event_id),
    UNIQUE KEY uk_agent_session_event_request (session_id, request_id),
    KEY idx_agent_session_event_session (session_id, event_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
