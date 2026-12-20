-- OptiPay PostgreSQL Schema DDL (Student 2)
-- Separated into Global Catalog (shared bipartite graph) and User Wallet (thin personal layer).

CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ==========================================
-- 1. GLOBAL CATALOG
-- ==========================================

CREATE TABLE IF NOT EXISTS merchants (
    id              VARCHAR(64) PRIMARY KEY,
    name_he         VARCHAR(120) NOT NULL,
    name_en         VARCHAR(120) NOT NULL,
    aliases         JSONB DEFAULT '[]'::jsonb,
    category        VARCHAR(64) NOT NULL,
    retail_group    VARCHAR(64) NOT NULL DEFAULT 'independent'
);

CREATE INDEX IF NOT EXISTS idx_merchants_name_he_trgm ON merchants USING gin (name_he gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_merchants_name_en_trgm ON merchants USING gin (name_en gin_trgm_ops);

CREATE TABLE IF NOT EXISTS card_templates (
    id                    VARCHAR(64) PRIMARY KEY,
    name_he               VARCHAR(140) NOT NULL,
    name_en               VARCHAR(140) NOT NULL,
    aliases               JSONB DEFAULT '[]'::jsonb,
    asset_type            VARCHAR(32) NOT NULL CHECK (asset_type IN ('gift_card', 'credit_card')),
    allows_partial        BOOLEAN DEFAULT TRUE,
    default_cashback_rate DOUBLE PRECISION DEFAULT 0.0,
    monthly_cap           DOUBLE PRECISION,
    over_cap_rate         DOUBLE PRECISION DEFAULT 0.0,
    category_rates        JSONB DEFAULT '{}'::jsonb,
    description           TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS acceptance_edges (
    id                SERIAL PRIMARY KEY,
    card_template_id  VARCHAR(64) NOT NULL REFERENCES card_templates(id) ON DELETE CASCADE,
    merchant_id       VARCHAR(64) NOT NULL REFERENCES merchants(id) ON DELETE CASCADE,
    valid_online      BOOLEAN DEFAULT TRUE,
    valid_physical    BOOLEAN DEFAULT TRUE,
    note              VARCHAR(255) DEFAULT '',
    UNIQUE (card_template_id, merchant_id)
);

CREATE TABLE IF NOT EXISTS exclusion_rules (
    id      VARCHAR(64) PRIMARY KEY,
    type_a  VARCHAR(96) NOT NULL,
    type_b  VARCHAR(96) NOT NULL,
    reason  VARCHAR(255) DEFAULT ''
);

CREATE TABLE IF NOT EXISTS clubs (
    id      VARCHAR(64) PRIMARY KEY,
    name_he VARCHAR(120) NOT NULL,
    name_en VARCHAR(120) NOT NULL
);

CREATE TABLE IF NOT EXISTS club_offers (
    id               VARCHAR(64) PRIMARY KEY,
    club_id          VARCHAR(64) NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
    card_template_id VARCHAR(64) NOT NULL REFERENCES card_templates(id) ON DELETE CASCADE,
    discount_rate    DOUBLE PRECISION NOT NULL,
    min_amount       DOUBLE PRECISION DEFAULT 0.0,
    max_amount       DOUBLE PRECISION DEFAULT 1000.0,
    description      VARCHAR(255) DEFAULT ''
);

-- ==========================================
-- 2. USER WALLET & TRANSACTIONS
-- ==========================================

CREATE TABLE IF NOT EXISTS users (
    id            VARCHAR(36) PRIMARY KEY,
    email         VARCHAR(160) UNIQUE NOT NULL,
    full_name     VARCHAR(120) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_clubs (
    id       SERIAL PRIMARY KEY,
    user_id  VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    club_id  VARCHAR(64) NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
    UNIQUE (user_id, club_id)
);

CREATE TABLE IF NOT EXISTS user_assets (
    id                 VARCHAR(36) PRIMARY KEY,
    user_id            VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    asset_type         VARCHAR(32) NOT NULL CHECK (asset_type IN ('gift_card', 'coupon', 'credit_card')),
    card_template_id   VARCHAR(64) REFERENCES card_templates(id),
    single_merchant_id VARCHAR(64) REFERENCES merchants(id),
    custom_name        VARCHAR(140) NOT NULL,
    balance            DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    expiry_date        DATE,
    allows_partial     BOOLEAN DEFAULT TRUE,
    code               VARCHAR(120),
    discount_type      VARCHAR(16),
    discount_value     DOUBLE PRECISION DEFAULT 0.0,
    min_spend          DOUBLE PRECISION DEFAULT 0.0,
    is_active          BOOLEAN DEFAULT TRUE,
    created_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS monthly_card_usage (
    id           SERIAL PRIMARY KEY,
    user_id      VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    asset_id     VARCHAR(36) NOT NULL REFERENCES user_assets(id) ON DELETE CASCADE,
    year_month   VARCHAR(7) NOT NULL,
    amount_spent DOUBLE PRECISION DEFAULT 0.0,
    UNIQUE (asset_id, year_month)
);

CREATE TABLE IF NOT EXISTS transactions (
    id              VARCHAR(36) PRIMARY KEY,
    user_id         VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    merchant_id     VARCHAR(64) NOT NULL REFERENCES merchants(id),
    channel         VARCHAR(16) DEFAULT 'physical',
    original_amount DOUBLE PRECISION NOT NULL,
    net_cash_paid   DOUBLE PRECISION NOT NULL,
    direct_savings  DOUBLE PRECISION DEFAULT 0.0,
    cashback_earned DOUBLE PRECISION DEFAULT 0.0,
    steps_json      JSONB DEFAULT '[]'::jsonb,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
