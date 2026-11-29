"""store treasury bonds as products with a single offer variant

Revision ID: a1b2c3d4e5f6
Revises: 2c30aa35fb1e
Create Date: 2026-11-03 17:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "2c30aa35fb1e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        sa.text(r"""
-- An offer issuer is either a bank or the State Treasury
ALTER TABLE bank RENAME TO institution;
ALTER SEQUENCE bank_id_seq RENAME TO institution_id_seq;
ALTER TABLE institution RENAME CONSTRAINT bank_pkey TO institution_pkey;
ALTER TABLE institution RENAME CONSTRAINT bank_code_key TO institution_code_key;

ALTER TABLE product RENAME COLUMN bank_id TO institution_id;
ALTER TABLE product
    RENAME CONSTRAINT product_bank_id_fkey TO product_institution_id_fkey;
ALTER TABLE product
    RENAME CONSTRAINT product_bank_id_code_key TO product_institution_id_code_key;
ALTER INDEX idx_product_bank_id RENAME TO idx_product_institution_id;

ALTER TYPE product_type ADD VALUE 'treasury_bond';

CREATE TYPE payout_frequency AS ENUM ('monthly', 'annual');

ALTER TABLE offer_variant
    ALTER COLUMN interest_payout TYPE BOOLEAN USING interest_payout::boolean,
    ADD COLUMN interest_payout_freq payout_frequency,
    ADD COLUMN additional_conditions TEXT[];

UPDATE offer_variant SET additional_conditions = (
    SELECT array_agg(cond ORDER BY ord)
    FROM unnest(string_to_array(additional_condition, ' | '))
        WITH ORDINALITY AS t(part, ord),
        LATERAL regexp_replace(trim(part), '^\d+\.\s*', '') AS cond
    WHERE lower(cond) <> 'no additional requirements'
);

ALTER TABLE offer_variant DROP COLUMN additional_condition;
    """)
    )


def downgrade() -> None:
    """Downgrade schema. Treasury bond products are deleted."""
    op.execute(
        sa.text("""
ALTER TABLE offer_variant ADD COLUMN additional_condition TEXT;

UPDATE offer_variant SET additional_condition = (
    SELECT string_agg(ord || '. ' || cond, ' | ' ORDER BY ord)
    FROM unnest(additional_conditions) WITH ORDINALITY AS t(cond, ord)
);

DELETE FROM product WHERE product_type = 'treasury_bond';

ALTER TABLE offer_variant
    DROP COLUMN additional_conditions,
    DROP COLUMN interest_payout_freq,
    ALTER COLUMN interest_payout TYPE VARCHAR(100)
        USING CASE interest_payout WHEN TRUE THEN 'Yes' WHEN FALSE THEN 'No' END;

DROP TYPE payout_frequency;

-- PostgreSQL cannot drop an enum value, so the type is recreated
ALTER TYPE product_type RENAME TO product_type_old;
CREATE TYPE product_type AS ENUM (
    'term_deposit',
    'savings_account',
    'deposit_with_fund'
);
ALTER TABLE product
    ALTER COLUMN product_type TYPE product_type
    USING product_type::text::product_type;
DROP TYPE product_type_old;

ALTER INDEX idx_product_institution_id RENAME TO idx_product_bank_id;
ALTER TABLE product
    RENAME CONSTRAINT product_institution_id_code_key TO product_bank_id_code_key;
ALTER TABLE product
    RENAME CONSTRAINT product_institution_id_fkey TO product_bank_id_fkey;
ALTER TABLE product RENAME COLUMN institution_id TO bank_id;

ALTER TABLE institution RENAME CONSTRAINT institution_code_key TO bank_code_key;
ALTER TABLE institution RENAME CONSTRAINT institution_pkey TO bank_pkey;
ALTER SEQUENCE institution_id_seq RENAME TO bank_id_seq;
ALTER TABLE institution RENAME TO bank;
    """)
    )
