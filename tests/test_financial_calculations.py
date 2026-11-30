from datetime import date
from decimal import Decimal

import pytest

from app.db_and_finance_functions import (
    _map_offer,
    calculate_apy,
    calculate_cash_flow_schedule,
    calculate_estimated_profit,
    calculate_offer_cash_flow_schedule,
    calculate_offer_estimated_profit,
)


def test_monthly_deposit_apy_matches_preprocessed_example():
    apy = calculate_apy(Decimal("0.045"), 91, "monthly")

    assert apy == pytest.approx(Decimal("0.0459398250405896"), abs=Decimal("1e-15"))


def test_deposit_at_maturity_uses_simple_interest_for_profit():
    profit = calculate_estimated_profit(
        Decimal("0.045"),
        Decimal("10000"),
        183,
        "at_maturity",
    )

    assert profit == "225.62"


def test_deposit_apy_is_annualized_from_simple_interest_growth():
    term_years = Decimal(183) / Decimal(365)
    growth_factor = Decimal(1) + Decimal("0.045") * term_years

    assert calculate_apy(Decimal("0.045"), 183, "at_maturity") == (
        growth_factor ** (Decimal(1) / term_years) - Decimal(1)
    )


@pytest.mark.parametrize(
    ("capitalization", "periods"),
    [("daily", 365), ("monthly", 12), ("quarterly", 4), ("annual", 1)],
)
def test_compound_deposit_apy_uses_diagram_frequency(capitalization, periods):
    rate = Decimal("0.06")
    expected = (Decimal(1) + rate / periods) ** periods - Decimal(1)

    assert (
        calculate_apy(
            rate,
            365,
            capitalization,
            term_value=Decimal(12),
            term_unit="months",
        )
        == expected
    )


def test_three_month_deposit_uses_exact_term_units_for_return():
    rate = Decimal("0.045")
    expected_growth = (Decimal(1) + rate / 12) ** 3

    assert calculate_apy(
        rate,
        91,
        "monthly",
        term_value=Decimal(3),
        term_unit="months",
    ) == expected_growth**4 - Decimal(1)

    assert (
        calculate_estimated_profit(
            rate,
            Decimal("10000"),
            91,
            "monthly",
            term_value=Decimal(3),
            term_unit="months",
        )
        == "112.92"
    )


@pytest.mark.parametrize(
    ("annual_rate", "capitalization", "expected_apy"),
    [
        ("0.123456", "monthly", "13.07"),
        ("0.123456", "at_maturity", "12.35"),
        ("0.07", "at_maturity", "7.00"),
    ],
)
def test_offer_apy_percentage_is_rounded_to_two_decimal_places(
    annual_rate,
    capitalization,
    expected_apy,
):
    offer = _map_offer(
        {
            "product_type": "term_deposit",
            "capitalization": capitalization,
            "currency": "PLN",
            "interest_rate": Decimal(annual_rate),
            "term_days": 365,
            "product_id": 1,
            "variant_id": 2,
            "variant_code": "DEP-1",
            "institution_name": "Bank",
            "name": "Deposit",
            "term_value": Decimal(12),
            "term_unit": "months",
            "rate_type": "fixed",
            "product_code": "DEP-1",
            "additional_conditions": None,
            "apy": None,
            "interest_payout": None,
            "inflation_indexed": None,
            "early_termination": None,
            "interest_details": None,
        }
    )

    assert offer["apy"] == expected_apy


def test_offer_mapping_uses_stored_apy_and_new_technical_fields():
    offer = _map_offer(
        {
            "product_type": "term_deposit",
            "capitalization": "monthly",
            "currency": "PLN",
            "interest_rate": Decimal("0.05"),
            "term_days": 365,
            "product_id": 1,
            "variant_id": 2,
            "variant_code": "DEP-1",
            "institution_name": "Bank",
            "name": "Deposit",
            "term_value": Decimal(12),
            "term_unit": "months",
            "rate_type": "fixed",
            "product_code": "DEP-1",
            "additional_conditions": None,
            "apy": Decimal("0.061234"),
            "interest_payout": True,
            "inflation_indexed": False,
            "early_termination": True,
            "interest_details": "Interest is paid to the linked account.",
        }
    )

    assert offer["apy"] == "6.12"
    assert offer["interest_payout"] is True
    assert offer["inflation_indexed"] is False
    assert offer["early_termination"] is True
    assert offer["interest_details"] == "Interest is paid to the linked account."


@pytest.mark.parametrize(
    ("bond_code", "rate", "term_months", "frequency", "expected_profit"),
    [
        ("ROR", "0.04", 12, "monthly", "39.96"),
        ("COI", "0.0475", 48, "annual", "167.50"),
    ],
)
def test_bond_coupon_estimates_and_cash_flows(
    bond_code,
    rate,
    term_months,
    frequency,
    expected_profit,
):
    offer = _map_offer(
        {
            "product_type": "treasury_bond",
            "capitalization": "at_maturity",
            "currency": "PLN",
            "interest_rate": Decimal(rate),
            "term_days": round(term_months * 365 / 12),
            "product_id": 1,
            "variant_id": 2,
            "product_code": bond_code,
            "variant_code": f"{bond_code}-TEST",
            "institution_code": "MF",
            "institution_name": "Ministry of Finance",
            "name": f"{bond_code} test bond",
            "term_value": Decimal(term_months),
            "term_unit": "months",
            "rate_type": "variable",
            "additional_conditions": ["Eligibility requirement"],
            "apy": None,
            "interest_payout": True,
            "interest_payout_freq": frequency,
            "inflation_indexed": bond_code == "COI",
            "early_termination": True,
            "interest_details": "Bond coupon rules",
        }
    )

    profit = calculate_offer_estimated_profit(offer, Decimal("1000"))
    flows = calculate_offer_cash_flow_schedule(
        offer,
        Decimal("1000"),
        profit,
        start_date=date(2026, 1, 1),
    )

    assert offer["badge"] == "Treasury bond"
    assert offer["requirement"] == "Eligibility requirement"
    assert offer["interest_payout_label"] == "Yes"
    assert profit == expected_profit
    assert (
        len(flows) == term_months + 1
        if frequency == "monthly"
        else term_months // 12 + 1
    )
    assert flows[0]["operation"] == "Bond purchase"
    assert flows[-1]["operation"] == "Interest payout and bond redemption"


def test_open_ended_savings_estimate_uses_requested_horizon():
    offer = _map_offer(
        {
            "product_type": "savings_account",
            "capitalization": "monthly",
            "currency": "PLN",
            "interest_rate": Decimal("0.045"),
            "term_days": None,
            "product_id": 1,
            "variant_id": 3,
            "product_code": "SAV-1",
            "variant_code": "SAV-1",
            "institution_code": "BANK",
            "institution_name": "Bank",
            "name": "Savings account",
            "term_value": None,
            "term_unit": None,
            "rate_type": "fixed",
            "additional_conditions": None,
            "apy": Decimal("0.0459398250405896"),
            "interest_payout": False,
            "interest_payout_freq": None,
            "inflation_indexed": False,
            "early_termination": None,
            "interest_details": None,
        }
    )

    profit = calculate_offer_estimated_profit(
        offer,
        Decimal("10000"),
        horizon_months=3,
    )
    flows = calculate_offer_cash_flow_schedule(
        offer,
        Decimal("10000"),
        profit,
        start_date=date(2026, 1, 1),
        horizon_months=3,
    )

    assert profit == "112.92"
    assert flows[-1]["date"] == "2026-04-01"
    assert flows[-1]["amount"] == "10112.92"


def test_cash_flow_schedule_has_initial_outflow_and_single_maturity_payout():
    flows = calculate_cash_flow_schedule(
        Decimal("10000"),
        "112.92",
        91,
        "PLN",
        start_date=date(2026, 1, 1),
        term_value=Decimal(3),
        term_unit="months",
    )

    assert flows == [
        {
            "date": "2026-01-01",
            "operation": "Initial investment",
            "amount": "-10000.00",
            "currency": "PLN",
        },
        {
            "date": "2026-04-01",
            "operation": "Maturity payout (principal + interest)",
            "amount": "10112.92",
            "currency": "PLN",
        },
    ]


@pytest.mark.parametrize("capitalization", [None, "unknown"])
def test_unknown_deposit_capitalization_returns_no_estimate(capitalization):
    assert calculate_apy(Decimal("0.05"), 365, capitalization) is None
    assert (
        calculate_estimated_profit(
            Decimal("0.05"), Decimal("10000"), 365, capitalization
        )
        is None
    )


def test_ots_bond_apy_uses_quarterly_annualization():
    expected = (Decimal(1) + Decimal("0.05") / 4) ** 4 - Decimal(1)

    assert calculate_apy(Decimal("0.05"), 180, None, bond_code="OTS") == expected


def test_tos_bond_apy_is_the_fixed_rate():
    assert calculate_apy(Decimal("0.05"), 730, None, bond_code="TOS") == Decimal("0.05")


@pytest.mark.parametrize("bond_code", ["EDO", "ROS", "ROD", "COI"])
def test_indexed_bond_apy_uses_first_year_rate_then_cpi_and_margin(bond_code):
    growth_factor = Decimal("1.06") * Decimal("1.03") ** 2
    expected = growth_factor ** (Decimal(1) / Decimal(3)) - Decimal(1)

    assert (
        calculate_apy(
            Decimal("0.06"),
            1095,
            None,
            bond_code=bond_code,
            cpi_rate=Decimal("0.02"),
            bond_margin=Decimal("0.01"),
        )
        == expected
    )


@pytest.mark.parametrize("bond_code", ["ROR", "DOR"])
def test_monthly_payout_bond_uses_reference_rate_and_margin(bond_code):
    growth_factor = (Decimal(1) + Decimal("0.04") / 12) * (
        Decimal(1) + (Decimal("0.05") + Decimal("0.01")) / 12
    ) ** 11

    assert calculate_apy(
        Decimal("0.04"),
        365,
        None,
        bond_code=bond_code,
        bond_margin=Decimal("0.01"),
        nbp_reference_rate=Decimal("0.05"),
    ) == growth_factor - Decimal(1)


def test_bond_estimate_is_unavailable_without_required_index_inputs():
    assert calculate_apy(Decimal("0.06"), 1095, None, bond_code="EDO") is None
