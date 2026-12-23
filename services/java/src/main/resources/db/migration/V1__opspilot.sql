-- Author: Animesh Kumar Dubey
CREATE TABLE service (
    tenant     varchar(40)  NOT NULL,
    name       varchar(80)  NOT NULL,
    team       varchar(80)  NOT NULL,
    -- 1 is used by customers directly, 4 is missed by nobody for a day.
    tier       smallint     NOT NULL CHECK (tier BETWEEN 1 AND 4),
    language   varchar(40),
    depends_on text[]       NOT NULL DEFAULT '{}',
    revision   bigint       NOT NULL DEFAULT 1,
    -- What a person wrote about a service is not overwritten when its pipeline registers it again.
    edited     boolean      NOT NULL DEFAULT false,
    updated_by varchar(80)  NOT NULL,
    updated_at timestamptz  NOT NULL,
    PRIMARY KEY (tenant, name)
);

-- Deployments and changed settings, as the delivery pipeline and the clouds report them.
CREATE TABLE service_change (
    id               uuid PRIMARY KEY,
    tenant           varchar(40)  NOT NULL,
    source           varchar(80)  NOT NULL,
    event_key        varchar(160) NOT NULL,
    service          varchar(80)  NOT NULL,
    kind             varchar(12)  NOT NULL,
    summary          varchar(300) NOT NULL,
    made_by          varchar(80)  NOT NULL,
    version          varchar(80),
    previous_version varchar(80),
    at               timestamptz  NOT NULL,
    UNIQUE (tenant, source, event_key)
);
CREATE INDEX service_change_recent ON service_change (tenant, service, at DESC);

CREATE TABLE incident (
    id           uuid PRIMARY KEY,
    number       bigint GENERATED ALWAYS AS IDENTITY (START WITH 1001),
    tenant       varchar(40)  NOT NULL,
    service      varchar(80)  NOT NULL,
    title        varchar(200) NOT NULL,
    severity     varchar(4)   NOT NULL,
    status       varchar(16)  NOT NULL,
    root_service varchar(80),
    root_cause   varchar(20),
    assignee     varchar(80),
    outcome      varchar(16),
    note         varchar(2000),
    opened_at    timestamptz  NOT NULL,
    -- Since when no alert is firing any more.
    quiet_since  timestamptz,
    closed_at    timestamptz,
    closed_by    varchar(80),
    updated_at   timestamptz  NOT NULL
);
CREATE UNIQUE INDEX one_open_incident ON incident (tenant, service) WHERE status <> 'CLOSED';
CREATE INDEX incident_list ON incident (tenant, status, opened_at DESC);
CREATE INDEX incident_quiet ON incident (quiet_since) WHERE status <> 'CLOSED';

CREATE TABLE alert (
    id          uuid PRIMARY KEY,
    tenant      varchar(40)  NOT NULL,
    incident_id uuid         NOT NULL REFERENCES incident (id),
    source      varchar(80)  NOT NULL,
    service     varchar(80)  NOT NULL,
    name        varchar(80)  NOT NULL,
    severity    varchar(8)   NOT NULL,
    status      varchar(8)   NOT NULL,
    summary     varchar(300) NOT NULL,
    value       double precision,
    limit_value double precision,
    started_at  timestamptz  NOT NULL,
    received_at timestamptz  NOT NULL,
    last_seen   timestamptz  NOT NULL,
    resolved_at timestamptz
);
-- A repeated alert joins the one that is firing.
CREATE UNIQUE INDEX one_firing_alert ON alert (tenant, source, service, name) WHERE status = 'FIRING';
CREATE INDEX alert_by_incident ON alert (incident_id, received_at);

CREATE TABLE investigation (
    run_id       uuid PRIMARY KEY,
    incident_id  uuid         NOT NULL REFERENCES incident (id),
    tenant       varchar(40)  NOT NULL,
    status       varchar(12)  NOT NULL,
    requested_by varchar(80)  NOT NULL,
    started_at   timestamptz  NOT NULL,
    deadline_at  timestamptz  NOT NULL,
    finished_at  timestamptz,
    reason       varchar(500),
    result       jsonb
);
CREATE UNIQUE INDEX one_running_investigation ON investigation (incident_id) WHERE status = 'RUNNING';
CREATE INDEX investigation_deadline ON investigation (deadline_at) WHERE status = 'RUNNING';
CREATE INDEX investigation_finished ON investigation (finished_at DESC) WHERE status <> 'RUNNING';
CREATE INDEX investigation_by_time ON investigation (tenant, started_at DESC);

CREATE TABLE investigation_step (
    run_id uuid        NOT NULL REFERENCES investigation (run_id),
    agent  varchar(40) NOT NULL,
    at     timestamptz NOT NULL,
    step   jsonb       NOT NULL,
    PRIMARY KEY (run_id, agent, at)
);

CREATE TABLE change (
    id               uuid PRIMARY KEY,
    number           bigint GENERATED ALWAYS AS IDENTITY (START WITH 501),
    tenant           varchar(40)   NOT NULL,
    incident_id      uuid          NOT NULL REFERENCES incident (id),
    service          varchar(80)   NOT NULL,
    action           varchar(12)   NOT NULL CHECK (action IN ('ROLLBACK', 'RESTART', 'SCALE', 'SET_CONFIG')),
    parameters       jsonb         NOT NULL,
    risk             varchar(6)    NOT NULL,
    reason           varchar(1000) NOT NULL,
    requester        varchar(80)   NOT NULL,
    requester_id     varchar(80)   NOT NULL,
    by_agents        boolean       NOT NULL,
    status           varchar(20)   NOT NULL,
    detail           varchar(1000),
    approvals_needed smallint      NOT NULL DEFAULT 1,
    simulation       jsonb,
    expires_at       timestamptz   NOT NULL,
    command_status   varchar(12)   NOT NULL DEFAULT 'NONE',
    state_before     jsonb,
    state_after      jsonb,
    health           jsonb,
    requested_at     timestamptz   NOT NULL,
    updated_at       timestamptz   NOT NULL,
    finished_at      timestamptz
);
-- Two changes at once on one service would hide which of them helped.
CREATE UNIQUE INDEX one_change_at_a_time ON change (tenant, service) WHERE finished_at IS NULL;
CREATE INDEX change_list ON change (tenant, requested_at DESC);
CREATE INDEX change_by_incident ON change (incident_id, requested_at);
CREATE INDEX change_moving ON change (updated_at) WHERE finished_at IS NULL;

CREATE TABLE approval (
    change_id    uuid        NOT NULL REFERENCES change (id),
    person_id    varchar(80) NOT NULL,
    person       varchar(80) NOT NULL,
    requester_id varchar(80) NOT NULL,
    approved     boolean     NOT NULL,
    note         varchar(1000),
    at           timestamptz NOT NULL,
    PRIMARY KEY (change_id, person_id),
    -- The rule of two people holds in the database too. Taking back an own request is fine.
    CHECK (NOT approved OR person_id <> requester_id)
);

-- What happened in an incident, in the order that people read it.
CREATE TABLE timeline (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id uuid          NOT NULL REFERENCES incident (id),
    at          timestamptz   NOT NULL,
    kind        varchar(16)   NOT NULL,
    actor       varchar(80)   NOT NULL,
    text        varchar(2000) NOT NULL
);
CREATE INDEX timeline_by_incident ON timeline (incident_id, id);

-- While a company is frozen, no change runs.
CREATE TABLE change_freeze (
    tenant     varchar(40)  PRIMARY KEY,
    frozen     boolean      NOT NULL,
    reason     varchar(500) NOT NULL,
    changed_by varchar(80)  NOT NULL,
    changed_at timestamptz  NOT NULL
);

CREATE TABLE audit_entry (
    tenant        varchar(40)  NOT NULL,
    seq           bigint       NOT NULL,
    at            timestamptz  NOT NULL,
    actor         varchar(80)  NOT NULL,
    action        varchar(40)  NOT NULL,
    subject       varchar(160)  NOT NULL,
    details       text         NOT NULL,
    previous_hash char(64)     NOT NULL,
    hash          char(64)     NOT NULL,
    PRIMARY KEY (tenant, seq)
);
CREATE INDEX audit_by_subject ON audit_entry (tenant, subject, seq);
CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit entries cannot be changed or removed';
END $$;
CREATE TRIGGER audit_is_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_entry
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
CREATE TABLE audit_archive (
    tenant      varchar(40)  NOT NULL,
    from_seq    bigint       NOT NULL,
    to_seq      bigint       NOT NULL,
    object_key  varchar(200) NOT NULL,
    sha256      char(64)     NOT NULL,
    archived_at timestamptz  NOT NULL,
    PRIMARY KEY (tenant, to_seq)
);
CREATE TABLE outbox_event (
    id              uuid PRIMARY KEY,
    topic           varchar(80) NOT NULL,
    event_key       varchar(160) NOT NULL,
    event_type      varchar(40) NOT NULL,
    payload         text        NOT NULL,
    status          varchar(8)  NOT NULL DEFAULT 'PENDING',
    attempts        integer     NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL,
    claimed_until   timestamptz,
    last_error      varchar(500),
    created_at      timestamptz NOT NULL,
    sent_at         timestamptz
);
CREATE INDEX outbox_due ON outbox_event (next_attempt_at, created_at) WHERE status = 'PENDING';
CREATE INDEX outbox_sent ON outbox_event (sent_at) WHERE status = 'SENT';
