-- PredictAI schema snapshot (PostgreSQL 16), generated from Alembic head with:
--   pg_dump --schema-only --no-owner --no-privileges
-- Alembic (backend/migrations) is the source of truth; regenerate this file after a migration.

-- PostgreSQL database dump


-- Name: btree_gist; Type: EXTENSION; Schema: -; Owner: -

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;

-- Name: EXTENSION btree_gist; Type: COMMENT; Schema: -; Owner: -

COMMENT ON EXTENSION btree_gist IS 'support for indexing common datatypes in GiST';

-- Name: audit_logs_block_mutation(); Type: FUNCTION; Schema: public; Owner: -

CREATE FUNCTION public.audit_logs_block_mutation() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
          RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = 'insufficient_privilege';
        END $$;

-- Name: alerts; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.alerts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    facility_id uuid NOT NULL,
    equipment_id uuid NOT NULL,
    prediction_id uuid,
    severity character varying(16) NOT NULL,
    status character varying(16) DEFAULT 'OPEN'::character varying NOT NULL,
    dedup_key character varying(128) NOT NULL,
    message text NOT NULL,
    recommended_action character varying(200) NOT NULL,
    occurrences integer DEFAULT 1 NOT NULL,
    acknowledged_by uuid,
    acknowledged_at timestamp with time zone,
    resolved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_alerts_severity_valid CHECK (((severity)::text = ANY ((ARRAY['WARNING'::character varying, 'CRITICAL'::character varying])::text[]))),
    CONSTRAINT ck_alerts_status_valid CHECK (((status)::text = ANY ((ARRAY['OPEN'::character varying, 'ACKNOWLEDGED'::character varying, 'RESOLVED'::character varying])::text[])))
);

-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.audit_logs (
    id bigint NOT NULL,
    org_id uuid NOT NULL,
    facility_id uuid,
    actor_id uuid,
    entity_type character varying(48) NOT NULL,
    entity_id character varying(64) NOT NULL,
    action character varying(64) NOT NULL,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    request_id character varying(64),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_audit_logs_action_present CHECK ((length((action)::text) > 0))
);

-- Name: audit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.audit_logs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.audit_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: equipment; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.equipment (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    facility_id uuid NOT NULL,
    type_id uuid NOT NULL,
    asset_tag character varying(32) NOT NULL,
    serial_number character varying(64) NOT NULL,
    name character varying(160) NOT NULL,
    installed_at timestamp with time zone,
    status character varying(24) DEFAULT 'ACTIVE'::character varying NOT NULL,
    provenance jsonb DEFAULT '{}'::jsonb NOT NULL,
    last_maintenance_at timestamp with time zone,
    archived_at timestamp with time zone,
    version integer DEFAULT 1 NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_equipment_status_valid CHECK (((status)::text = ANY ((ARRAY['ACTIVE'::character varying, 'UNDER_MAINTENANCE'::character varying, 'OUT_OF_SERVICE'::character varying, 'ARCHIVED'::character varying])::text[]))),
    CONSTRAINT ck_equipment_version_positive CHECK ((version > 0))
);

-- Name: failure_predictions; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.failure_predictions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    equipment_id uuid NOT NULL,
    cycle integer NOT NULL,
    model_id uuid NOT NULL,
    probability double precision NOT NULL,
    horizon_cycles integer NOT NULL,
    risk_level character varying(16) NOT NULL,
    rul_prediction_id uuid,
    explanation jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_failure_predictions_probability_range CHECK (((probability >= (0)::double precision) AND (probability <= (1)::double precision))),
    CONSTRAINT ck_failure_predictions_risk_level_valid CHECK (((risk_level)::text = ANY ((ARRAY['LOW'::character varying, 'WARNING'::character varying, 'CRITICAL'::character varying])::text[])))
);

-- Name: rul_predictions; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.rul_predictions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    equipment_id uuid NOT NULL,
    cycle integer NOT NULL,
    model_id uuid NOT NULL,
    predicted_rul_cycles double precision NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_rul_predictions_rul_non_negative CHECK ((predicted_rul_cycles >= (0)::double precision))
);

-- Name: equipment_latest_risk_view; Type: VIEW; Schema: public; Owner: -

CREATE VIEW public.equipment_latest_risk_view AS
 SELECT DISTINCT ON (fp.equipment_id) fp.equipment_id,
    e.facility_id,
    fp.cycle,
    fp.probability,
    fp.risk_level,
    rp.predicted_rul_cycles,
    fp.model_id,
    fp.created_at
   FROM ((public.failure_predictions fp
     JOIN public.equipment e ON ((e.id = fp.equipment_id)))
     LEFT JOIN public.rul_predictions rp ON ((rp.id = fp.rul_prediction_id)))
  ORDER BY fp.equipment_id, fp.cycle DESC, fp.created_at DESC;

-- Name: equipment_types; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.equipment_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    sensor_schema character varying(48),
    description text NOT NULL
);

-- Name: facilities; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.facilities (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    name character varying(160) NOT NULL,
    timezone character varying(64) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: facility_memberships; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.facility_memberships (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    facility_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: failed_jobs; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.failed_jobs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    task_name character varying(120) NOT NULL,
    task_id character varying(160),
    payload jsonb NOT NULL,
    error text NOT NULL,
    attempts integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    replayed_at timestamp with time zone
);

-- Name: failure_history; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.failure_history (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    equipment_id uuid NOT NULL,
    work_order_id uuid,
    occurred_at timestamp with time zone NOT NULL,
    failure_type character varying(64) NOT NULL,
    downtime_hours double precision NOT NULL,
    provenance character varying(32) NOT NULL,
    notes text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_failure_history_downtime_non_negative CHECK ((downtime_hours >= (0)::double precision)),
    CONSTRAINT ck_failure_history_provenance_valid CHECK (((provenance)::text = ANY ((ARRAY['synthetic'::character varying, 'cmapss_run_to_failure'::character varying, 'recorded'::character varying])::text[])))
);

-- Name: maintenance_logs; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.maintenance_logs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    equipment_id uuid NOT NULL,
    work_order_id uuid,
    actual_start timestamp with time zone NOT NULL,
    actual_end timestamp with time zone NOT NULL,
    labor_hours double precision NOT NULL,
    labor_cost double precision NOT NULL,
    parts_cost double precision DEFAULT '0'::double precision NOT NULL,
    maintenance_type character varying(16) DEFAULT 'CORRECTIVE'::character varying NOT NULL,
    notes text NOT NULL,
    provenance character varying(16) DEFAULT 'recorded'::character varying NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_maintenance_logs_costs_non_negative CHECK (((labor_cost >= (0)::double precision) AND (labor_hours >= (0)::double precision) AND (parts_cost >= (0)::double precision))),
    CONSTRAINT ck_maintenance_logs_end_after_start CHECK ((actual_end > actual_start))
);

-- Name: maintenance_schedule; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.maintenance_schedule (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    work_order_id uuid NOT NULL,
    technician_id uuid NOT NULL,
    start_at timestamp with time zone NOT NULL,
    end_at timestamp with time zone NOT NULL,
    status character varying(16) DEFAULT 'SCHEDULED'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_maintenance_schedule_end_after_start CHECK ((end_at > start_at)),
    CONSTRAINT ck_maintenance_schedule_status_valid CHECK (((status)::text = ANY ((ARRAY['SCHEDULED'::character varying, 'DONE'::character varying, 'CANCELLED'::character varying])::text[])))
);

-- Name: model_metrics; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.model_metrics (
    model_id uuid NOT NULL,
    split_name character varying(24) NOT NULL,
    metric_name character varying(48) NOT NULL,
    metric_value double precision NOT NULL,
    evaluated_at timestamp with time zone NOT NULL
);

-- Name: model_registry; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.model_registry (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    task character varying(24) NOT NULL,
    dataset character varying(48) NOT NULL,
    algorithm character varying(48) NOT NULL,
    version character varying(64) NOT NULL,
    artifact_uri character varying(255) NOT NULL,
    feature_schema jsonb NOT NULL,
    horizon_cycles integer,
    checksum character varying(64) NOT NULL,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    risk_policy jsonb,
    is_active boolean DEFAULT false NOT NULL,
    trained_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_model_registry_task_valid CHECK (((task)::text = ANY ((ARRAY['failure_30'::character varying, 'rul'::character varying, 'ai4i_failure'::character varying])::text[])))
);

-- Name: notification_preferences; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.notification_preferences (
    user_id uuid NOT NULL,
    email_enabled boolean DEFAULT false NOT NULL,
    min_severity character varying(16) DEFAULT 'WARNING'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_notification_preferences_min_severity_valid CHECK (((min_severity)::text = ANY ((ARRAY['WARNING'::character varying, 'CRITICAL'::character varying])::text[])))
);

-- Name: notifications; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.notifications (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    alert_id uuid,
    work_order_id uuid,
    channel character varying(8) NOT NULL,
    status character varying(8) DEFAULT 'PENDING'::character varying NOT NULL,
    title character varying(200) NOT NULL,
    body text NOT NULL,
    dedup_key character varying(160) NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    read_at timestamp with time zone,
    sent_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_notifications_channel_valid CHECK (((channel)::text = ANY ((ARRAY['IN_APP'::character varying, 'EMAIL'::character varying])::text[]))),
    CONSTRAINT ck_notifications_status_valid CHECK (((status)::text = ANY ((ARRAY['PENDING'::character varying, 'SENT'::character varying, 'FAILED'::character varying])::text[])))
);

-- Name: organizations; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.organizations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(160) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: outbox_events; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.outbox_events (
    id bigint NOT NULL,
    event_type character varying(48) NOT NULL,
    payload jsonb NOT NULL,
    dedup_key character varying(160) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    published_at timestamp with time zone,
    attempts integer DEFAULT 0 NOT NULL,
    last_error text
);

-- Name: outbox_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.outbox_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.outbox_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: permissions; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.permissions (
    id integer NOT NULL,
    code character varying(64) NOT NULL,
    description character varying(200) NOT NULL
);

-- Name: permissions_id_seq; Type: SEQUENCE; Schema: public; Owner: -

CREATE SEQUENCE public.permissions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- Name: permissions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -

ALTER SEQUENCE public.permissions_id_seq OWNED BY public.permissions.id;

-- Name: processed_features; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.processed_features (
    id bigint NOT NULL,
    equipment_id uuid NOT NULL,
    cycle integer NOT NULL,
    feature_schema_version character varying(48) NOT NULL,
    feature_values jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: processed_features_id_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.processed_features ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.processed_features_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: refresh_tokens; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.refresh_tokens (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    token_hash character varying(64) NOT NULL,
    family_id uuid NOT NULL,
    csrf_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    replaced_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: report_jobs; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.report_jobs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    requested_by uuid NOT NULL,
    report_type character varying(32) NOT NULL,
    params jsonb NOT NULL,
    status character varying(16) DEFAULT 'QUEUED'::character varying NOT NULL,
    row_count integer,
    file_path character varying(255),
    error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    completed_at timestamp with time zone,
    expires_at timestamp with time zone,
    CONSTRAINT ck_report_jobs_status_valid CHECK (((status)::text = ANY ((ARRAY['QUEUED'::character varying, 'RUNNING'::character varying, 'DONE'::character varying, 'FAILED'::character varying, 'EXPIRED'::character varying])::text[]))),
    CONSTRAINT ck_report_jobs_type_valid CHECK (((report_type)::text = ANY ((ARRAY['downtime_by_asset'::character varying, 'work_orders'::character varying, 'predictions'::character varying, 'kpi_summary'::character varying])::text[])))
);

-- Name: role_permissions; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.role_permissions (
    role_id integer NOT NULL,
    permission_id integer NOT NULL
);

-- Name: roles; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.roles (
    id integer NOT NULL,
    name character varying(32) NOT NULL,
    description character varying(200) NOT NULL
);

-- Name: roles_id_seq; Type: SEQUENCE; Schema: public; Owner: -

CREATE SEQUENCE public.roles_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- Name: roles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -

ALTER SEQUENCE public.roles_id_seq OWNED BY public.roles.id;

-- Name: sensor_readings; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.sensor_readings (
    id bigint NOT NULL,
    equipment_id uuid NOT NULL,
    source_id character varying(96) NOT NULL,
    cycle integer NOT NULL,
    observed_at timestamp with time zone NOT NULL,
    sensor_schema character varying(48) NOT NULL,
    sensor_values jsonb NOT NULL,
    ingested_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_sensor_readings_cycle_positive CHECK ((cycle > 0))
);

-- Name: sensor_analytics_view; Type: VIEW; Schema: public; Owner: -

CREATE VIEW public.sensor_analytics_view AS
 SELECT r.equipment_id,
    e.facility_id,
    r.cycle,
    r.observed_at,
    ((r.sensor_values ->> 's4'::text))::double precision AS temperature,
    ((r.sensor_values ->> 's3'::text))::double precision AS hpc_outlet_temp,
    ((r.sensor_values ->> 's2'::text))::double precision AS lpc_outlet_temp,
    ((r.sensor_values ->> 's7'::text))::double precision AS hpc_outlet_pressure,
    ((r.sensor_values ->> 's11'::text))::double precision AS hpc_static_pressure,
    ((r.sensor_values ->> 's9'::text))::double precision AS core_speed,
    ((r.sensor_values ->> 's15'::text))::double precision AS bypass_ratio
   FROM (public.sensor_readings r
     JOIN public.equipment e ON ((e.id = r.equipment_id)))
  WHERE ((r.sensor_schema)::text = 'cmapss_fd001_v1'::text);

-- Name: sensor_readings_id_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.sensor_readings ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.sensor_readings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: spare_part_transactions; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.spare_part_transactions (
    id bigint NOT NULL,
    part_id uuid NOT NULL,
    work_order_id uuid,
    action character varying(16) NOT NULL,
    quantity integer NOT NULL,
    actor_id uuid,
    idempotency_key character varying(100),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_spare_part_transactions_action_valid CHECK (((action)::text = ANY ((ARRAY['RESERVE'::character varying, 'CONSUME'::character varying, 'RELEASE'::character varying, 'RESTOCK'::character varying])::text[]))),
    CONSTRAINT ck_spare_part_transactions_quantity_positive CHECK ((quantity > 0)),
    CONSTRAINT ck_spare_part_transactions_work_order_required CHECK ((((action)::text = 'RESTOCK'::text) OR (work_order_id IS NOT NULL)))
);

-- Name: spare_part_transactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.spare_part_transactions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.spare_part_transactions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: spare_parts; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.spare_parts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    facility_id uuid NOT NULL,
    sku character varying(48) NOT NULL,
    name character varying(160) NOT NULL,
    unit_cost double precision NOT NULL,
    quantity_on_hand integer NOT NULL,
    quantity_reserved integer DEFAULT 0 NOT NULL,
    reorder_level integer NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_spare_parts_levels_non_negative CHECK (((reorder_level >= 0) AND (unit_cost >= (0)::double precision))),
    CONSTRAINT ck_spare_parts_on_hand_non_negative CHECK ((quantity_on_hand >= 0)),
    CONSTRAINT ck_spare_parts_reserved_non_negative CHECK ((quantity_reserved >= 0)),
    CONSTRAINT ck_spare_parts_reserved_within_stock CHECK ((quantity_reserved <= quantity_on_hand))
);

-- Name: user_roles; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.user_roles (
    user_id uuid NOT NULL,
    role_id integer NOT NULL
);

-- Name: users; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.users (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    org_id uuid NOT NULL,
    email character varying(254) NOT NULL,
    full_name character varying(120) NOT NULL,
    password_hash character varying(255) NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: work_order_history; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.work_order_history (
    id bigint NOT NULL,
    work_order_id uuid NOT NULL,
    old_status character varying(16),
    new_status character varying(16) NOT NULL,
    actor_id uuid,
    reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

-- Name: work_order_history_id_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.work_order_history ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.work_order_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: work_orders; Type: TABLE; Schema: public; Owner: -

CREATE TABLE public.work_orders (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    number bigint NOT NULL,
    facility_id uuid NOT NULL,
    equipment_id uuid NOT NULL,
    alert_id uuid,
    title character varying(200) NOT NULL,
    description text NOT NULL,
    reason text NOT NULL,
    priority character varying(16) NOT NULL,
    status character varying(16) DEFAULT 'CREATED'::character varying NOT NULL,
    due_at timestamp with time zone,
    assignee_id uuid,
    approved_by uuid,
    started_at timestamp with time zone,
    submitted_at timestamp with time zone,
    completed_at timestamp with time zone,
    repair_notes text,
    review_notes text,
    cancel_reason text,
    idempotency_key character varying(100),
    version integer DEFAULT 1 NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_work_orders_priority_valid CHECK (((priority)::text = ANY ((ARRAY['LOW'::character varying, 'MEDIUM'::character varying, 'HIGH'::character varying, 'CRITICAL'::character varying])::text[]))),
    CONSTRAINT ck_work_orders_status_valid CHECK (((status)::text = ANY ((ARRAY['CREATED'::character varying, 'APPROVED'::character varying, 'ASSIGNED'::character varying, 'IN_PROGRESS'::character varying, 'UNDER_REVIEW'::character varying, 'COMPLETED'::character varying, 'CANCELLED'::character varying])::text[]))),
    CONSTRAINT ck_work_orders_version_positive CHECK ((version > 0))
);

-- Name: work_orders_number_seq; Type: SEQUENCE; Schema: public; Owner: -

ALTER TABLE public.work_orders ALTER COLUMN number ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.work_orders_number_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- Name: permissions id; Type: DEFAULT; Schema: public; Owner: -

ALTER TABLE ONLY public.permissions ALTER COLUMN id SET DEFAULT nextval('public.permissions_id_seq'::regclass);

-- Name: roles id; Type: DEFAULT; Schema: public; Owner: -

ALTER TABLE ONLY public.roles ALTER COLUMN id SET DEFAULT nextval('public.roles_id_seq'::regclass);

-- Name: maintenance_schedule ex_schedule_technician_overlap; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_schedule
    ADD CONSTRAINT ex_schedule_technician_overlap EXCLUDE USING gist (technician_id WITH =, tstzrange(start_at, end_at, '[)'::text) WITH &&) WHERE (((status)::text = 'SCHEDULED'::text));

-- Name: alerts pk_alerts; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT pk_alerts PRIMARY KEY (id);

-- Name: audit_logs pk_audit_logs; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT pk_audit_logs PRIMARY KEY (id);

-- Name: equipment pk_equipment; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT pk_equipment PRIMARY KEY (id);

-- Name: equipment_types pk_equipment_types; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment_types
    ADD CONSTRAINT pk_equipment_types PRIMARY KEY (id);

-- Name: facilities pk_facilities; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facilities
    ADD CONSTRAINT pk_facilities PRIMARY KEY (id);

-- Name: facility_memberships pk_facility_memberships; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facility_memberships
    ADD CONSTRAINT pk_facility_memberships PRIMARY KEY (id);

-- Name: failed_jobs pk_failed_jobs; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failed_jobs
    ADD CONSTRAINT pk_failed_jobs PRIMARY KEY (id);

-- Name: failure_history pk_failure_history; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_history
    ADD CONSTRAINT pk_failure_history PRIMARY KEY (id);

-- Name: failure_predictions pk_failure_predictions; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_predictions
    ADD CONSTRAINT pk_failure_predictions PRIMARY KEY (id);

-- Name: maintenance_logs pk_maintenance_logs; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_logs
    ADD CONSTRAINT pk_maintenance_logs PRIMARY KEY (id);

-- Name: maintenance_schedule pk_maintenance_schedule; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_schedule
    ADD CONSTRAINT pk_maintenance_schedule PRIMARY KEY (id);

-- Name: model_metrics pk_model_metrics; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.model_metrics
    ADD CONSTRAINT pk_model_metrics PRIMARY KEY (model_id, split_name, metric_name);

-- Name: model_registry pk_model_registry; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.model_registry
    ADD CONSTRAINT pk_model_registry PRIMARY KEY (id);

-- Name: notification_preferences pk_notification_preferences; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT pk_notification_preferences PRIMARY KEY (user_id);

-- Name: notifications pk_notifications; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT pk_notifications PRIMARY KEY (id);

-- Name: organizations pk_organizations; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.organizations
    ADD CONSTRAINT pk_organizations PRIMARY KEY (id);

-- Name: outbox_events pk_outbox_events; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.outbox_events
    ADD CONSTRAINT pk_outbox_events PRIMARY KEY (id);

-- Name: permissions pk_permissions; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.permissions
    ADD CONSTRAINT pk_permissions PRIMARY KEY (id);

-- Name: processed_features pk_processed_features; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.processed_features
    ADD CONSTRAINT pk_processed_features PRIMARY KEY (id);

-- Name: refresh_tokens pk_refresh_tokens; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT pk_refresh_tokens PRIMARY KEY (id);

-- Name: report_jobs pk_report_jobs; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.report_jobs
    ADD CONSTRAINT pk_report_jobs PRIMARY KEY (id);

-- Name: role_permissions pk_role_permissions; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.role_permissions
    ADD CONSTRAINT pk_role_permissions PRIMARY KEY (role_id, permission_id);

-- Name: roles pk_roles; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT pk_roles PRIMARY KEY (id);

-- Name: rul_predictions pk_rul_predictions; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.rul_predictions
    ADD CONSTRAINT pk_rul_predictions PRIMARY KEY (id);

-- Name: sensor_readings pk_sensor_readings; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.sensor_readings
    ADD CONSTRAINT pk_sensor_readings PRIMARY KEY (id);

-- Name: spare_part_transactions pk_spare_part_transactions; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_part_transactions
    ADD CONSTRAINT pk_spare_part_transactions PRIMARY KEY (id);

-- Name: spare_parts pk_spare_parts; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_parts
    ADD CONSTRAINT pk_spare_parts PRIMARY KEY (id);

-- Name: user_roles pk_user_roles; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT pk_user_roles PRIMARY KEY (user_id, role_id);

-- Name: users pk_users; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.users
    ADD CONSTRAINT pk_users PRIMARY KEY (id);

-- Name: work_order_history pk_work_order_history; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_order_history
    ADD CONSTRAINT pk_work_order_history PRIMARY KEY (id);

-- Name: work_orders pk_work_orders; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT pk_work_orders PRIMARY KEY (id);

-- Name: equipment uq_equipment_facility_id_asset_tag; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT uq_equipment_facility_id_asset_tag UNIQUE (facility_id, asset_tag);

-- Name: equipment uq_equipment_type_id_serial_number; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT uq_equipment_type_id_serial_number UNIQUE (type_id, serial_number);

-- Name: equipment_types uq_equipment_types_organization_id_name; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment_types
    ADD CONSTRAINT uq_equipment_types_organization_id_name UNIQUE (organization_id, name);

-- Name: facilities uq_facilities_organization_id_name; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facilities
    ADD CONSTRAINT uq_facilities_organization_id_name UNIQUE (organization_id, name);

-- Name: facility_memberships uq_facility_memberships_user_id_facility_id; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facility_memberships
    ADD CONSTRAINT uq_facility_memberships_user_id_facility_id UNIQUE (user_id, facility_id);

-- Name: failure_predictions uq_failure_predictions_equipment_id_cycle_model_id; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_predictions
    ADD CONSTRAINT uq_failure_predictions_equipment_id_cycle_model_id UNIQUE (equipment_id, cycle, model_id);

-- Name: maintenance_logs uq_maintenance_logs_work_order_id; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_logs
    ADD CONSTRAINT uq_maintenance_logs_work_order_id UNIQUE (work_order_id);

-- Name: model_registry uq_model_registry_version; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.model_registry
    ADD CONSTRAINT uq_model_registry_version UNIQUE (version);

-- Name: organizations uq_organizations_name; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.organizations
    ADD CONSTRAINT uq_organizations_name UNIQUE (name);

-- Name: permissions uq_permissions_code; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.permissions
    ADD CONSTRAINT uq_permissions_code UNIQUE (code);

-- Name: processed_features uq_processed_features_equipment_id_cycle_feature_schema_version; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.processed_features
    ADD CONSTRAINT uq_processed_features_equipment_id_cycle_feature_schema_version UNIQUE (equipment_id, cycle, feature_schema_version);

-- Name: refresh_tokens uq_refresh_tokens_token_hash; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash);

-- Name: roles uq_roles_name; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT uq_roles_name UNIQUE (name);

-- Name: rul_predictions uq_rul_predictions_equipment_id_cycle_model_id; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.rul_predictions
    ADD CONSTRAINT uq_rul_predictions_equipment_id_cycle_model_id UNIQUE (equipment_id, cycle, model_id);

-- Name: sensor_readings uq_sensor_readings_equipment_id_cycle; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.sensor_readings
    ADD CONSTRAINT uq_sensor_readings_equipment_id_cycle UNIQUE (equipment_id, cycle);

-- Name: sensor_readings uq_sensor_readings_equipment_id_source_id; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.sensor_readings
    ADD CONSTRAINT uq_sensor_readings_equipment_id_source_id UNIQUE (equipment_id, source_id);

-- Name: spare_part_transactions uq_spare_part_transactions_actor_id_idempotency_key; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_part_transactions
    ADD CONSTRAINT uq_spare_part_transactions_actor_id_idempotency_key UNIQUE (actor_id, idempotency_key);

-- Name: spare_parts uq_spare_parts_facility_id_sku; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_parts
    ADD CONSTRAINT uq_spare_parts_facility_id_sku UNIQUE (facility_id, sku);

-- Name: work_orders uq_work_orders_created_by_idempotency_key; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT uq_work_orders_created_by_idempotency_key UNIQUE (created_by, idempotency_key);

-- Name: work_orders uq_work_orders_number; Type: CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT uq_work_orders_number UNIQUE (number);

-- Name: ix_alert_facility_status_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_alert_facility_status_created ON public.alerts USING btree (facility_id, status, created_at DESC);

-- Name: ix_audit_actor_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_audit_actor_created ON public.audit_logs USING btree (actor_id, created_at DESC);

-- Name: ix_audit_facility_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_audit_facility_created ON public.audit_logs USING btree (facility_id, created_at DESC);

-- Name: ix_audit_org_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_audit_org_created ON public.audit_logs USING btree (org_id, created_at DESC);

-- Name: ix_equipment_facility_status; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_equipment_facility_status ON public.equipment USING btree (facility_id, status);

-- Name: ix_facilities_organization_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_facilities_organization_id ON public.facilities USING btree (organization_id);

-- Name: ix_facility_memberships_facility_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_facility_memberships_facility_id ON public.facility_memberships USING btree (facility_id);

-- Name: ix_facility_memberships_user_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_facility_memberships_user_id ON public.facility_memberships USING btree (user_id);

-- Name: ix_failure_equipment_occurred; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_failure_equipment_occurred ON public.failure_history USING btree (equipment_id, occurred_at DESC);

-- Name: ix_failure_pred_equipment_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_failure_pred_equipment_created ON public.failure_predictions USING btree (equipment_id, created_at DESC);

-- Name: ix_maintenance_schedule_work_order_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_maintenance_schedule_work_order_id ON public.maintenance_schedule USING btree (work_order_id);

-- Name: ix_mlog_equipment_end; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_mlog_equipment_end ON public.maintenance_logs USING btree (equipment_id, actual_end DESC);

-- Name: ix_notification_user_unread; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_notification_user_unread ON public.notifications USING btree (user_id, read_at, created_at DESC);

-- Name: ix_outbox_unpublished; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_outbox_unpublished ON public.outbox_events USING btree (id) WHERE (published_at IS NULL);

-- Name: ix_part_tx_part_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_part_tx_part_created ON public.spare_part_transactions USING btree (part_id, created_at DESC);

-- Name: ix_part_tx_work_order; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_part_tx_work_order ON public.spare_part_transactions USING btree (work_order_id);

-- Name: ix_readings_equipment_cycle_desc; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_readings_equipment_cycle_desc ON public.sensor_readings USING btree (equipment_id, cycle DESC);

-- Name: ix_refresh_tokens_family_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_refresh_tokens_family_id ON public.refresh_tokens USING btree (family_id);

-- Name: ix_refresh_tokens_user_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_refresh_tokens_user_id ON public.refresh_tokens USING btree (user_id);

-- Name: ix_report_org_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_report_org_created ON public.report_jobs USING btree (organization_id, created_at DESC);

-- Name: ix_rul_pred_equipment_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_rul_pred_equipment_created ON public.rul_predictions USING btree (equipment_id, created_at DESC);

-- Name: ix_schedule_technician_start; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_schedule_technician_start ON public.maintenance_schedule USING btree (technician_id, start_at);

-- Name: ix_users_org_id; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_users_org_id ON public.users USING btree (org_id);

-- Name: ix_wo_assignee_status_due; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_wo_assignee_status_due ON public.work_orders USING btree (assignee_id, status, due_at);

-- Name: ix_wo_equipment_created; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_wo_equipment_created ON public.work_orders USING btree (equipment_id, created_at DESC);

-- Name: ix_wo_facility_status_due; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_wo_facility_status_due ON public.work_orders USING btree (facility_id, status, due_at);

-- Name: ix_wo_history_order; Type: INDEX; Schema: public; Owner: -

CREATE INDEX ix_wo_history_order ON public.work_order_history USING btree (work_order_id, id);

-- Name: uq_alert_active_dedup; Type: INDEX; Schema: public; Owner: -

CREATE UNIQUE INDEX uq_alert_active_dedup ON public.alerts USING btree (dedup_key) WHERE ((status)::text = ANY ((ARRAY['OPEN'::character varying, 'ACKNOWLEDGED'::character varying])::text[]));

-- Name: uq_model_active_task; Type: INDEX; Schema: public; Owner: -

CREATE UNIQUE INDEX uq_model_active_task ON public.model_registry USING btree (task) WHERE is_active;

-- Name: uq_notification_dedup; Type: INDEX; Schema: public; Owner: -

CREATE UNIQUE INDEX uq_notification_dedup ON public.notifications USING btree (dedup_key);

-- Name: uq_outbox_dedup; Type: INDEX; Schema: public; Owner: -

CREATE UNIQUE INDEX uq_outbox_dedup ON public.outbox_events USING btree (dedup_key);

-- Name: uq_users_email_lower; Type: INDEX; Schema: public; Owner: -

CREATE UNIQUE INDEX uq_users_email_lower ON public.users USING btree (lower((email)::text));

-- Name: uq_wo_open_alert; Type: INDEX; Schema: public; Owner: -

CREATE UNIQUE INDEX uq_wo_open_alert ON public.work_orders USING btree (alert_id) WHERE ((alert_id IS NOT NULL) AND ((status)::text <> ALL ((ARRAY['COMPLETED'::character varying, 'CANCELLED'::character varying])::text[])));

-- Name: audit_logs audit_logs_no_update; Type: TRIGGER; Schema: public; Owner: -

CREATE TRIGGER audit_logs_no_update BEFORE DELETE OR UPDATE ON public.audit_logs FOR EACH ROW EXECUTE FUNCTION public.audit_logs_block_mutation();

-- Name: alerts fk_alerts_acknowledged_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT fk_alerts_acknowledged_by_users FOREIGN KEY (acknowledged_by) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: alerts fk_alerts_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT fk_alerts_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: alerts fk_alerts_facility_id_facilities; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT fk_alerts_facility_id_facilities FOREIGN KEY (facility_id) REFERENCES public.facilities(id) ON DELETE RESTRICT;

-- Name: alerts fk_alerts_prediction_id_failure_predictions; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT fk_alerts_prediction_id_failure_predictions FOREIGN KEY (prediction_id) REFERENCES public.failure_predictions(id) ON DELETE SET NULL;

-- Name: audit_logs fk_audit_logs_actor_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT fk_audit_logs_actor_id_users FOREIGN KEY (actor_id) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: audit_logs fk_audit_logs_facility_id_facilities; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT fk_audit_logs_facility_id_facilities FOREIGN KEY (facility_id) REFERENCES public.facilities(id) ON DELETE RESTRICT;

-- Name: audit_logs fk_audit_logs_org_id_organizations; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT fk_audit_logs_org_id_organizations FOREIGN KEY (org_id) REFERENCES public.organizations(id) ON DELETE RESTRICT;

-- Name: equipment fk_equipment_created_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT fk_equipment_created_by_users FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: equipment fk_equipment_facility_id_facilities; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT fk_equipment_facility_id_facilities FOREIGN KEY (facility_id) REFERENCES public.facilities(id) ON DELETE RESTRICT;

-- Name: equipment fk_equipment_type_id_equipment_types; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT fk_equipment_type_id_equipment_types FOREIGN KEY (type_id) REFERENCES public.equipment_types(id) ON DELETE RESTRICT;

-- Name: equipment_types fk_equipment_types_organization_id_organizations; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.equipment_types
    ADD CONSTRAINT fk_equipment_types_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id) ON DELETE RESTRICT;

-- Name: facilities fk_facilities_organization_id_organizations; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facilities
    ADD CONSTRAINT fk_facilities_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id) ON DELETE RESTRICT;

-- Name: facility_memberships fk_facility_memberships_facility_id_facilities; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facility_memberships
    ADD CONSTRAINT fk_facility_memberships_facility_id_facilities FOREIGN KEY (facility_id) REFERENCES public.facilities(id) ON DELETE CASCADE;

-- Name: facility_memberships fk_facility_memberships_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.facility_memberships
    ADD CONSTRAINT fk_facility_memberships_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

-- Name: failure_history fk_failure_history_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_history
    ADD CONSTRAINT fk_failure_history_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: failure_history fk_failure_history_work_order_id_work_orders; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_history
    ADD CONSTRAINT fk_failure_history_work_order_id_work_orders FOREIGN KEY (work_order_id) REFERENCES public.work_orders(id) ON DELETE SET NULL;

-- Name: failure_predictions fk_failure_predictions_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_predictions
    ADD CONSTRAINT fk_failure_predictions_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: failure_predictions fk_failure_predictions_model_id_model_registry; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_predictions
    ADD CONSTRAINT fk_failure_predictions_model_id_model_registry FOREIGN KEY (model_id) REFERENCES public.model_registry(id) ON DELETE RESTRICT;

-- Name: failure_predictions fk_failure_predictions_rul_prediction_id_rul_predictions; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.failure_predictions
    ADD CONSTRAINT fk_failure_predictions_rul_prediction_id_rul_predictions FOREIGN KEY (rul_prediction_id) REFERENCES public.rul_predictions(id) ON DELETE SET NULL;

-- Name: maintenance_logs fk_maintenance_logs_created_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_logs
    ADD CONSTRAINT fk_maintenance_logs_created_by_users FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: maintenance_logs fk_maintenance_logs_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_logs
    ADD CONSTRAINT fk_maintenance_logs_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: maintenance_logs fk_maintenance_logs_work_order_id_work_orders; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_logs
    ADD CONSTRAINT fk_maintenance_logs_work_order_id_work_orders FOREIGN KEY (work_order_id) REFERENCES public.work_orders(id) ON DELETE RESTRICT;

-- Name: maintenance_schedule fk_maintenance_schedule_technician_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_schedule
    ADD CONSTRAINT fk_maintenance_schedule_technician_id_users FOREIGN KEY (technician_id) REFERENCES public.users(id) ON DELETE RESTRICT;

-- Name: maintenance_schedule fk_maintenance_schedule_work_order_id_work_orders; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.maintenance_schedule
    ADD CONSTRAINT fk_maintenance_schedule_work_order_id_work_orders FOREIGN KEY (work_order_id) REFERENCES public.work_orders(id) ON DELETE RESTRICT;

-- Name: model_metrics fk_model_metrics_model_id_model_registry; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.model_metrics
    ADD CONSTRAINT fk_model_metrics_model_id_model_registry FOREIGN KEY (model_id) REFERENCES public.model_registry(id) ON DELETE CASCADE;

-- Name: notification_preferences fk_notification_preferences_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT fk_notification_preferences_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

-- Name: notifications fk_notifications_alert_id_alerts; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_alert_id_alerts FOREIGN KEY (alert_id) REFERENCES public.alerts(id) ON DELETE SET NULL;

-- Name: notifications fk_notifications_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

-- Name: notifications fk_notifications_work_order_id_work_orders; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_work_order_id_work_orders FOREIGN KEY (work_order_id) REFERENCES public.work_orders(id) ON DELETE SET NULL;

-- Name: processed_features fk_processed_features_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.processed_features
    ADD CONSTRAINT fk_processed_features_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: refresh_tokens fk_refresh_tokens_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT fk_refresh_tokens_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

-- Name: report_jobs fk_report_jobs_organization_id_organizations; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.report_jobs
    ADD CONSTRAINT fk_report_jobs_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id) ON DELETE RESTRICT;

-- Name: report_jobs fk_report_jobs_requested_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.report_jobs
    ADD CONSTRAINT fk_report_jobs_requested_by_users FOREIGN KEY (requested_by) REFERENCES public.users(id) ON DELETE RESTRICT;

-- Name: role_permissions fk_role_permissions_permission_id_permissions; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.role_permissions
    ADD CONSTRAINT fk_role_permissions_permission_id_permissions FOREIGN KEY (permission_id) REFERENCES public.permissions(id) ON DELETE CASCADE;

-- Name: role_permissions fk_role_permissions_role_id_roles; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.role_permissions
    ADD CONSTRAINT fk_role_permissions_role_id_roles FOREIGN KEY (role_id) REFERENCES public.roles(id) ON DELETE CASCADE;

-- Name: rul_predictions fk_rul_predictions_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.rul_predictions
    ADD CONSTRAINT fk_rul_predictions_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: rul_predictions fk_rul_predictions_model_id_model_registry; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.rul_predictions
    ADD CONSTRAINT fk_rul_predictions_model_id_model_registry FOREIGN KEY (model_id) REFERENCES public.model_registry(id) ON DELETE RESTRICT;

-- Name: sensor_readings fk_sensor_readings_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.sensor_readings
    ADD CONSTRAINT fk_sensor_readings_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: spare_part_transactions fk_spare_part_transactions_actor_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_part_transactions
    ADD CONSTRAINT fk_spare_part_transactions_actor_id_users FOREIGN KEY (actor_id) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: spare_part_transactions fk_spare_part_transactions_part_id_spare_parts; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_part_transactions
    ADD CONSTRAINT fk_spare_part_transactions_part_id_spare_parts FOREIGN KEY (part_id) REFERENCES public.spare_parts(id) ON DELETE RESTRICT;

-- Name: spare_part_transactions fk_spare_part_transactions_work_order_id_work_orders; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_part_transactions
    ADD CONSTRAINT fk_spare_part_transactions_work_order_id_work_orders FOREIGN KEY (work_order_id) REFERENCES public.work_orders(id) ON DELETE RESTRICT;

-- Name: spare_parts fk_spare_parts_facility_id_facilities; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.spare_parts
    ADD CONSTRAINT fk_spare_parts_facility_id_facilities FOREIGN KEY (facility_id) REFERENCES public.facilities(id) ON DELETE RESTRICT;

-- Name: user_roles fk_user_roles_role_id_roles; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT fk_user_roles_role_id_roles FOREIGN KEY (role_id) REFERENCES public.roles(id) ON DELETE RESTRICT;

-- Name: user_roles fk_user_roles_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT fk_user_roles_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

-- Name: users fk_users_created_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.users
    ADD CONSTRAINT fk_users_created_by_users FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: users fk_users_org_id_organizations; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.users
    ADD CONSTRAINT fk_users_org_id_organizations FOREIGN KEY (org_id) REFERENCES public.organizations(id) ON DELETE RESTRICT;

-- Name: work_order_history fk_work_order_history_actor_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_order_history
    ADD CONSTRAINT fk_work_order_history_actor_id_users FOREIGN KEY (actor_id) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: work_order_history fk_work_order_history_work_order_id_work_orders; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_order_history
    ADD CONSTRAINT fk_work_order_history_work_order_id_work_orders FOREIGN KEY (work_order_id) REFERENCES public.work_orders(id) ON DELETE RESTRICT;

-- Name: work_orders fk_work_orders_alert_id_alerts; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT fk_work_orders_alert_id_alerts FOREIGN KEY (alert_id) REFERENCES public.alerts(id) ON DELETE RESTRICT;

-- Name: work_orders fk_work_orders_approved_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT fk_work_orders_approved_by_users FOREIGN KEY (approved_by) REFERENCES public.users(id) ON DELETE SET NULL;

-- Name: work_orders fk_work_orders_assignee_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT fk_work_orders_assignee_id_users FOREIGN KEY (assignee_id) REFERENCES public.users(id) ON DELETE RESTRICT;

-- Name: work_orders fk_work_orders_created_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT fk_work_orders_created_by_users FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE RESTRICT;

-- Name: work_orders fk_work_orders_equipment_id_equipment; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT fk_work_orders_equipment_id_equipment FOREIGN KEY (equipment_id) REFERENCES public.equipment(id) ON DELETE RESTRICT;

-- Name: work_orders fk_work_orders_facility_id_facilities; Type: FK CONSTRAINT; Schema: public; Owner: -

ALTER TABLE ONLY public.work_orders
    ADD CONSTRAINT fk_work_orders_facility_id_facilities FOREIGN KEY (facility_id) REFERENCES public.facilities(id) ON DELETE RESTRICT;

-- PostgreSQL database dump complete


