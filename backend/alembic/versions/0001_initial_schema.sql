-- Watch냥 초기 스키마 (로컬: 로그 영역과 업무 영역을 한 DB에 만듭니다).
-- 로그 테이블은 sec_/inf_ 접두사, 업무 테이블은 다른 이름(users, roles, auth_*, common_*, terms 등)으로 구분합니다.
-- 원본(watchnyang 저장소) 마이그레이션을 적용한 DB에서 pg_dump -s 로 뽑아 매무새(mms_)·소셜·사건(sec_incident_*) 테이블을 뺀 것입니다.
CREATE SCHEMA IF NOT EXISTS audit;
CREATE TYPE public.log_category_t AS ENUM ('security','audit','application','infrastructure');
CREATE TYPE public.log_level_t AS ENUM ('DEBUG','INFO','WARN','ERROR','FATAL');
CREATE TYPE public.log_outcome_t AS ENUM ('success','failure','unknown');

--
-- PostgreSQL database dump
--


-- Dumped from database version 17.12 (Debian 17.12-1.pgdg13+1)
-- Dumped by pg_dump version 17.12 (Debian 17.12-1.pgdg13+1)

--
-- Name: sec_audit_chain_head; Type: TABLE; Schema: audit; Owner: -
--

CREATE TABLE audit.sec_audit_chain_head (
    id smallint DEFAULT 1 NOT NULL,
    last_seq bigint DEFAULT 0 NOT NULL,
    last_hash character(64) DEFAULT repeat('0'::text, 64) NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT sec_audit_chain_head_id_check CHECK ((id = 1))
);

--
-- Name: sec_audit_log; Type: TABLE; Schema: audit; Owner: -
--

CREATE TABLE audit.sec_audit_log (
    occurred_at timestamp with time zone NOT NULL,
    seq bigint NOT NULL,
    event_id uuid NOT NULL,
    event_name text NOT NULL,
    category public.log_category_t NOT NULL,
    level public.log_level_t NOT NULL,
    outcome public.log_outcome_t NOT NULL,
    rule_id text,
    incident_id text,
    actor_ref text,
    ip_ref text,
    session_ref text,
    resource_ref text,
    resource_type text,
    asn integer,
    payload jsonb NOT NULL,
    prev_hash character(64),
    hash character(64) NOT NULL,
    CONSTRAINT sec_audit_log_check CHECK (((payload ->> 'category'::text) = (category)::text)),
    CONSTRAINT sec_audit_log_check1 CHECK (((payload ->> 'event_name'::text) = event_name))
)
PARTITION BY RANGE (occurred_at);

--
-- Name: sec_audit_log_seq_seq; Type: SEQUENCE; Schema: audit; Owner: -
--

CREATE SEQUENCE audit.sec_audit_log_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sec_audit_log_seq_seq; Type: SEQUENCE OWNED BY; Schema: audit; Owner: -
--

ALTER SEQUENCE audit.sec_audit_log_seq_seq OWNED BY audit.sec_audit_log.seq;

--
-- Name: auth_login_id_mails; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auth_login_id_mails (
    id integer NOT NULL,
    user_id integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: auth_login_id_mails_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.auth_login_id_mails_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: auth_login_id_mails_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.auth_login_id_mails_id_seq OWNED BY public.auth_login_id_mails.id;

--
-- Name: auth_refresh_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auth_refresh_tokens (
    id integer NOT NULL,
    user_id integer NOT NULL,
    token_hash character varying(64) NOT NULL,
    family_id character varying(43) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    replaced_by_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: auth_refresh_tokens_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.auth_refresh_tokens_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: auth_refresh_tokens_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.auth_refresh_tokens_id_seq OWNED BY public.auth_refresh_tokens.id;

--
-- Name: common_code_groups; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.common_code_groups (
    group_code character varying(50) NOT NULL,
    owner character varying(20) NOT NULL,
    name character varying(100) NOT NULL,
    description text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_common_code_groups_group_code_format CHECK (((group_code)::text ~ '^[A-Z][A-Z0-9_]*$'::text)),
    CONSTRAINT ck_common_code_groups_group_code_owner_prefix CHECK (((group_code)::text ~~ ((owner)::text || '\_%'::text))),
    CONSTRAINT ck_common_code_groups_owner_format CHECK (((owner)::text ~ '^[A-Z][A-Z0-9]*$'::text))
);

--
-- Name: common_codes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.common_codes (
    group_code character varying(50) NOT NULL,
    code character varying(50) NOT NULL,
    label character varying(100) NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_common_codes_code_format CHECK (((code)::text ~ '^[A-Z][A-Z0-9_]*$'::text))
);

--
-- Name: email_verifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_verifications (
    id integer NOT NULL,
    code_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    verified_at timestamp with time zone,
    used_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    email_hash character varying(64) NOT NULL
);

--
-- Name: email_verifications_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.email_verifications_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: email_verifications_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.email_verifications_id_seq OWNED BY public.email_verifications.id;

--
-- Name: password_reset_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.password_reset_tokens (
    id integer NOT NULL,
    user_id integer NOT NULL,
    token_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: password_reset_tokens_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.password_reset_tokens_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: password_reset_tokens_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.password_reset_tokens_id_seq OWNED BY public.password_reset_tokens.id;

--
-- Name: roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.roles (
    id integer NOT NULL,
    code character varying(30) NOT NULL,
    name character varying(50) NOT NULL
);

--
-- Name: roles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.roles_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: roles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.roles_id_seq OWNED BY public.roles.id;

--
-- Name: terms; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.terms (
    id integer NOT NULL,
    code character varying(30) NOT NULL,
    version integer NOT NULL,
    title character varying(100) NOT NULL,
    is_required boolean NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: terms_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.terms_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: terms_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.terms_id_seq OWNED BY public.terms.id;

--
-- Name: user_roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_roles (
    user_id integer NOT NULL,
    role_id integer NOT NULL
);

--
-- Name: user_term_agreements; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_term_agreements (
    user_id integer NOT NULL,
    term_id integer NOT NULL,
    agreed_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id integer NOT NULL,
    hashed_password character varying(255) NOT NULL,
    name character varying(50) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    login_id character varying(30) NOT NULL,
    nickname character varying(30),
    gender character varying(10),
    avatar_url character varying(500),
    email_verified_at timestamp with time zone,
    failed_login_count integer DEFAULT 0 NOT NULL,
    locked_until timestamp with time zone,
    last_login_at timestamp with time zone,
    password_changed_at timestamp with time zone,
    deactivated_at timestamp with time zone,
    deleted_at timestamp with time zone,
    avatar_key character varying(200),
    has_password boolean DEFAULT true NOT NULL,
    email_enc bytea NOT NULL,
    email_hash character varying(64) NOT NULL,
    phone_enc bytea,
    phone_hash character varying(64),
    phone_verified_at timestamp with time zone,
    birth_date_enc bytea,
    birth_year smallint,
    postcode_enc bytea,
    address_enc bytea,
    address_detail_enc bytea,
    pii_key_version smallint NOT NULL
);

--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;

--
-- Name: sec_audit_log seq; Type: DEFAULT; Schema: audit; Owner: -
--

ALTER TABLE ONLY audit.sec_audit_log ALTER COLUMN seq SET DEFAULT nextval('audit.sec_audit_log_seq_seq'::regclass);

--
-- Name: auth_login_id_mails id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_login_id_mails ALTER COLUMN id SET DEFAULT nextval('public.auth_login_id_mails_id_seq'::regclass);

--
-- Name: auth_refresh_tokens id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_refresh_tokens ALTER COLUMN id SET DEFAULT nextval('public.auth_refresh_tokens_id_seq'::regclass);

--
-- Name: email_verifications id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_verifications ALTER COLUMN id SET DEFAULT nextval('public.email_verifications_id_seq'::regclass);

--
-- Name: password_reset_tokens id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_reset_tokens ALTER COLUMN id SET DEFAULT nextval('public.password_reset_tokens_id_seq'::regclass);

--
-- Name: roles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles ALTER COLUMN id SET DEFAULT nextval('public.roles_id_seq'::regclass);

--
-- Name: terms id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.terms ALTER COLUMN id SET DEFAULT nextval('public.terms_id_seq'::regclass);

--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);

--
-- Name: sec_audit_chain_head sec_audit_chain_head_pkey; Type: CONSTRAINT; Schema: audit; Owner: -
--

ALTER TABLE ONLY audit.sec_audit_chain_head
    ADD CONSTRAINT sec_audit_chain_head_pkey PRIMARY KEY (id);

--
-- Name: sec_audit_log sec_audit_log_occurred_at_event_id_key; Type: CONSTRAINT; Schema: audit; Owner: -
--

ALTER TABLE ONLY audit.sec_audit_log
    ADD CONSTRAINT sec_audit_log_occurred_at_event_id_key UNIQUE (occurred_at, event_id);

--
-- Name: sec_audit_log sec_audit_log_pkey; Type: CONSTRAINT; Schema: audit; Owner: -
--

ALTER TABLE ONLY audit.sec_audit_log
    ADD CONSTRAINT sec_audit_log_pkey PRIMARY KEY (occurred_at, seq);

--
-- Name: auth_login_id_mails auth_login_id_mails_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_login_id_mails
    ADD CONSTRAINT auth_login_id_mails_pkey PRIMARY KEY (id);

--
-- Name: auth_refresh_tokens auth_refresh_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_pkey PRIMARY KEY (id);

--
-- Name: auth_refresh_tokens auth_refresh_tokens_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_token_hash_key UNIQUE (token_hash);

--
-- Name: common_code_groups common_code_groups_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.common_code_groups
    ADD CONSTRAINT common_code_groups_pkey PRIMARY KEY (group_code);

--
-- Name: common_codes common_codes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.common_codes
    ADD CONSTRAINT common_codes_pkey PRIMARY KEY (group_code, code);

--
-- Name: email_verifications email_verifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_verifications
    ADD CONSTRAINT email_verifications_pkey PRIMARY KEY (id);

--
-- Name: password_reset_tokens password_reset_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_pkey PRIMARY KEY (id);

--
-- Name: password_reset_tokens password_reset_tokens_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_token_hash_key UNIQUE (token_hash);

--
-- Name: roles roles_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_code_key UNIQUE (code);

--
-- Name: roles roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);

--
-- Name: terms terms_code_version_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.terms
    ADD CONSTRAINT terms_code_version_key UNIQUE (code, version);

--
-- Name: terms terms_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.terms
    ADD CONSTRAINT terms_pkey PRIMARY KEY (id);

--
-- Name: user_roles user_roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT user_roles_pkey PRIMARY KEY (user_id, role_id);

--
-- Name: user_term_agreements user_term_agreements_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_term_agreements
    ADD CONSTRAINT user_term_agreements_pkey PRIMARY KEY (user_id, term_id);

--
-- Name: users users_email_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_email_hash_key UNIQUE (email_hash);

--
-- Name: users users_nickname_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_nickname_key UNIQUE (nickname);

--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);

--
-- Name: idx_sec_audit_log_actor; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_actor ON ONLY audit.sec_audit_log USING btree (actor_ref, occurred_at DESC);

--
-- Name: idx_sec_audit_log_asn; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_asn ON ONLY audit.sec_audit_log USING btree (asn, occurred_at DESC) WHERE (asn IS NOT NULL);

--
-- Name: idx_sec_audit_log_daily; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_daily ON ONLY audit.sec_audit_log USING btree (category, occurred_at DESC);

--
-- Name: idx_sec_audit_log_incident; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_incident ON ONLY audit.sec_audit_log USING btree (incident_id, seq) WHERE (incident_id IS NOT NULL);

--
-- Name: idx_sec_audit_log_ip; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_ip ON ONLY audit.sec_audit_log USING btree (ip_ref, event_name, occurred_at DESC);

--
-- Name: idx_sec_audit_log_resource; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_resource ON ONLY audit.sec_audit_log USING btree (resource_ref, occurred_at);

--
-- Name: idx_sec_audit_log_rule; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX idx_sec_audit_log_rule ON ONLY audit.sec_audit_log USING btree (rule_id, occurred_at DESC) WHERE (rule_id IS NOT NULL);

--
-- Name: ix_auth_login_id_mails_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_login_id_mails_created_at ON public.auth_login_id_mails USING btree (created_at);

--
-- Name: ix_auth_login_id_mails_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_login_id_mails_user_id ON public.auth_login_id_mails USING btree (user_id);

--
-- Name: ix_auth_refresh_tokens_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_refresh_tokens_expires_at ON public.auth_refresh_tokens USING btree (expires_at);

--
-- Name: ix_auth_refresh_tokens_family_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_refresh_tokens_family_id ON public.auth_refresh_tokens USING btree (family_id);

--
-- Name: ix_auth_refresh_tokens_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_auth_refresh_tokens_user_id ON public.auth_refresh_tokens USING btree (user_id);

--
-- Name: ix_common_code_groups_owner; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_common_code_groups_owner ON public.common_code_groups USING btree (owner);

--
-- Name: ix_email_verifications_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_verifications_created_at ON public.email_verifications USING btree (created_at);

--
-- Name: ix_email_verifications_email_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_verifications_email_hash ON public.email_verifications USING btree (email_hash);

--
-- Name: ix_password_reset_tokens_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_password_reset_tokens_user_id ON public.password_reset_tokens USING btree (user_id);

--
-- Name: ix_users_login_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_login_id ON public.users USING btree (login_id);

--
-- Name: ix_users_phone_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_users_phone_hash ON public.users USING btree (phone_hash);

--
-- Name: auth_login_id_mails auth_login_id_mails_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_login_id_mails
    ADD CONSTRAINT auth_login_id_mails_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: auth_refresh_tokens auth_refresh_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: common_codes common_codes_group_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.common_codes
    ADD CONSTRAINT common_codes_group_code_fkey FOREIGN KEY (group_code) REFERENCES public.common_code_groups(group_code) ON DELETE CASCADE;

--
-- Name: password_reset_tokens password_reset_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: user_roles user_roles_role_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT user_roles_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id) ON DELETE CASCADE;

--
-- Name: user_roles user_roles_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_roles
    ADD CONSTRAINT user_roles_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: user_term_agreements user_term_agreements_term_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_term_agreements
    ADD CONSTRAINT user_term_agreements_term_id_fkey FOREIGN KEY (term_id) REFERENCES public.terms(id);

--
-- Name: user_term_agreements user_term_agreements_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_term_agreements
    ADD CONSTRAINT user_term_agreements_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- PostgreSQL database dump complete
--


-- 월 파티션 + DEFAULT 파티션 (파티션이 없어도 기록이 실패하지 않게)
CREATE TABLE audit.sec_audit_log_2026_11 PARTITION OF audit.sec_audit_log FOR VALUES FROM ('2026-11-01 00:00:00+00') TO ('2026-12-01 00:00:00+00');
CREATE TABLE audit.sec_audit_log_2026_12 PARTITION OF audit.sec_audit_log FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00');
CREATE TABLE audit.sec_audit_log_2027_01 PARTITION OF audit.sec_audit_log FOR VALUES FROM ('2027-01-01 00:00:00+00') TO ('2027-02-01 00:00:00+00');
CREATE TABLE audit.sec_audit_log_default PARTITION OF audit.sec_audit_log DEFAULT;

-- 초기 데이터: 해시 체인 머리, 임시 역할(로컬 테스트용 4역할, 와치냥 전용 역할로 교체 예정), 약관 3종
INSERT INTO audit.sec_audit_chain_head (id) VALUES (1) ON CONFLICT DO NOTHING;
INSERT INTO public.roles (id, code, name) VALUES
  (1, 'MASTER', '시스템 전체 관리자'),
  (2, 'OWNER', '자신이 소유한 데이터 관리'),
  (3, 'VIEWER', '조회 전용 사용자'),
  (4, 'WRITER', '데이터 작성 및 수정 사용자');
SELECT setval(pg_get_serial_sequence('public.roles', 'id'), 4);
INSERT INTO public.terms (code, version, title, is_required) VALUES
  ('terms', 1, '이용약관', true),
  ('privacy', 1, '개인정보 수집 및 이용', true),
  ('marketing', 1, '마케팅 정보 수신', false);

