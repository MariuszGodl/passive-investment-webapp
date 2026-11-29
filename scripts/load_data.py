import csv
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db_and_finance_functions import calculate_apy  # noqa: E402
from scripts.preprocess_lokaty import compute_term_days  # noqa: E402

DEPOSITS_CSV = "data/preprocessed/preprocessed_lokaty_warianty.csv"
BONDS_CSV = "data/raw/technical-details-bonds.csv"
BANK_NAMES_CSV = "data/raw/Kody_banków.csv"


def load_institution_names(csv_path: str) -> dict[str, str]:
    names = {}
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        # Every line is quoted as a whole, so it has to be parsed twice
        for line in csv.reader(f):
            if not line:
                continue
            row = next(csv.reader([line[0]]))
            if len(row) == 2 and row[0] and row[0] != "kod_banku":
                names[row[0].strip()] = row[1].strip()
    return names


def split_conditions(conditions: str | None) -> list[str] | None:
    """Turns "1. foo | 2. bar" into ["foo", "bar"]."""
    result = []
    for part in (conditions or "").split(" | "):
        part = re.sub(r"^\d+\.\s*", "", part.strip())
        if part and part.lower() != "no additional requirements":
            result.append(part)
    return result or None


def insert_institutions(conn, df: pd.DataFrame, names: dict[str, str]):
    codes = df["bank_code"].unique()
    conn.execute(
        text("INSERT INTO institution (code, name) VALUES (:code, :name)"),
        [{"code": code, "name": names[code]} for code in codes],
    )
    print(f"Inserted {len(codes)} institutions")


def insert_products(conn, df: pd.DataFrame):
    products = df.drop_duplicates(subset=["bank_code", "product_code"])
    conn.execute(
        text("""
            INSERT INTO product (institution_id, code, name, product_type)
            SELECT id, :product_code, :product_name, :product_type
            FROM institution WHERE code = :bank_code
        """),
        products[["bank_code", "product_code", "product_name", "product_type"]].to_dict(
            "records"
        ),
    )
    print(f"Inserted {len(products)} products")


def insert_variants(conn, df: pd.DataFrame):
    variants = df.drop_duplicates(subset=["bank_code", "product_code", "variant_code"])
    rows = []
    for row in variants.to_dict("records"):
        payout = row["interest_payout"]
        rows.append(
            {
                **row,
                "currency": row["currency"] or "PLN",
                "interest_payout": None if payout is None else payout == "Yes",
                "additional_conditions": split_conditions(row["additional_condition"]),
            }
        )

    conn.execute(
        text("""
            INSERT INTO offer_variant (
                product_id, variant_code, interest_rate, apy, rate_type,
                term_value, term_unit, term_days, currency,
                capitalization, interest_payout, interest_payout_freq,
                inflation_indexed, early_termination,
                interest_details, additional_conditions
            )
            SELECT p.id, :variant_code, :interest_rate, :apy, :rate_type,
                :term_value, :term_unit, :term_days, :currency,
                :capitalization, :interest_payout, :interest_payout_freq,
                :inflation_indexed, :early_termination,
                :interest_details, :additional_conditions
            FROM product p
            JOIN institution i ON i.id = p.institution_id
            WHERE p.code = :product_code AND i.code = :bank_code
        """),
        rows,
    )
    print(f"Inserted {len(rows)} variants")


# Column order of the bonds CSV; None marks columns we don't use
BOND_COLUMNS = [
    "symbol",
    "duration",
    "rate_type",
    "interest_mechanism",
    None,  # APY - calculated
    None,  # investment value - user input
    None,  # estimated profit - calculated
    "capitalization",
    "interest_payout",
    "interest_payout_freq",
    "inflation_indexed",
    "early_redemption",
    "interest_rate",
    "institution_name",
    "name",
    None,  # cash flow dates - schedule is computed by the app
    None,  # cash flow names
    "additional_requirement_1",
    "additional_requirement_2",
]

PAYOUT_FREQUENCIES = {"Monthly": "monthly", "Annually": "annual"}
BOND_INSTITUTION_CODE = "MF"

# Margins from the Ministry of Finance offer terms (decimal fractions)
BOND_MARGINS = {
    "ROR": Decimal("0.0000"),
    "DOR": Decimal("0.0015"),
    "COI": Decimal("0.0150"),
    "EDO": Decimal("0.0200"),
    "ROS": Decimal("0.0200"),
    "ROD": Decimal("0.0250"),
}
# Inflation assumed for future years; defaults to the NBP inflation target
BOND_CPI_RATE = Decimal(os.environ.get("BOND_CPI_RATE", "0.025"))


def bond_apy(symbol: str, interest_rate: float, months: int) -> Decimal | None:
    code = symbol.split()[0].upper()
    rate = Decimal(str(interest_rate))
    margin = BOND_MARGINS.get(code)
    return calculate_apy(
        rate,
        compute_term_days(months, "months"),
        None,
        term_value=Decimal(months),
        term_unit="months",
        bond_code=code,
        cpi_rate=BOND_CPI_RATE,
        bond_margin=margin,
        # Current ROR/DOR rate = NBP reference rate + margin
        nbp_reference_rate=None if margin is None else rate - margin,
    )


def parse_bond_months(duration: str) -> int:
    """ "3 years" -> 36, "3 months" -> 3"""
    value, unit = duration.split()
    if unit.startswith("year"):
        return int(value) * 12
    if unit.startswith("month"):
        return int(value)
    raise ValueError(f"Unknown bond duration: {duration!r}")


def load_bonds(csv_path: str) -> pd.DataFrame:
    """Reshapes the bonds CSV to match the deposits one (one product + one variant per bond)."""
    df = pd.read_csv(csv_path, dtype=str)
    df.columns = BOND_COLUMNS
    df = df[[c for c in BOND_COLUMNS if c]]
    df = df.apply(lambda col: col.str.strip()).replace({np.nan: None, "-": None})

    months = df["duration"].map(parse_bond_months)
    rates = (
        df["interest_rate"].str.rstrip("%").str.replace(",", ".").astype(float) / 100
    )
    capitalization = (
        df["capitalization"]
        .str.lower()
        .str.replace(" ", "_")
        .replace({"annually": "annual"})
    )
    conditions = (
        df["additional_requirement_1"].fillna("")
        + " | "
        + df["additional_requirement_2"].fillna("")
    )

    return pd.DataFrame(
        {
            "bank_code": BOND_INSTITUTION_CODE,
            "institution_name": df["institution_name"],
            "product_code": df["symbol"],
            "product_name": df["name"],
            "product_type": "treasury_bond",
            "variant_code": df["name"],
            "interest_rate": rates,
            "apy": [bond_apy(s, r, m) for s, r, m in zip(df["symbol"], rates, months)],
            "rate_type": df["rate_type"].str.lower(),
            "term_value": months,
            "term_unit": "months",
            "term_days": [compute_term_days(m, "months") for m in months],
            "currency": "PLN",
            "capitalization": capitalization,
            "interest_payout": df["interest_payout"],
            "interest_payout_freq": df["interest_payout_freq"].map(PAYOUT_FREQUENCIES),
            "inflation_indexed": df["inflation_indexed"] == "Yes",
            "early_termination": df["early_redemption"] == "Yes",
            "interest_details": df["interest_mechanism"],
            "additional_condition": conditions,
        }
    )


def fill_missing_apy(df: pd.DataFrame) -> pd.DataFrame:
    """Computes APY where the source doesn't have it; drops rows where that's not possible."""

    def apy(row):
        if row["apy"] is not None:
            return row["apy"]
        term_value = row["term_value"]
        return calculate_apy(
            Decimal(str(row["interest_rate"])),
            row["term_days"],
            row["capitalization"],
            term_value=None if term_value is None else Decimal(str(term_value)),
            term_unit=row["term_unit"],
        )

    df = df.assign(apy=df.apply(apy, axis=1))
    missing = df["apy"].isna()
    if missing.any():
        print(
            "Dropped variants without APY:", ", ".join(df.loc[missing, "variant_code"])
        )
    return df[~missing]


def main():
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg2://app:app@localhost:5432/passive_investment",
    )

    deposits = pd.read_csv(DEPOSITS_CSV)
    bonds = load_bonds(BONDS_CSV)
    names = load_institution_names(BANK_NAMES_CSV)
    names[BOND_INSTITUTION_CODE] = bonds["institution_name"].iloc[0]

    df = pd.concat(
        [deposits, bonds.drop(columns="institution_name")], ignore_index=True
    )
    # psycopg2 needs None, not NaN, to insert NULL
    df = df.astype(object).where(df.notna(), None)
    df = fill_missing_apy(df)

    engine = create_engine(db_url)
    with engine.begin() as conn:
        insert_institutions(conn, df, names)
        insert_products(conn, df)
        insert_variants(conn, df)


if __name__ == "__main__":
    main()
