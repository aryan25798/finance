from datetime import date
from decimal import Decimal

import pytest

from app.finance.calculations import (
    build_emi_schedule,
    compute_budget_utilization,
    compute_emi,
    compute_signed_amount,
    get_indian_fy_range,
    quantize_money,
    simulate_savings_goal,
    validate_splits,
)


def test_quantize_and_signed_amounts() -> None:
    assert quantize_money("1234.56789") == Decimal("1234.5679")
    assert compute_signed_amount("INCOME", Decimal("50000")) == Decimal("50000.0000")
    assert compute_signed_amount("EXPENSE", Decimal("1250.50")) == Decimal("-1250.5000")
    assert compute_signed_amount("REFUND", Decimal("300")) == Decimal("300.0000")
    with pytest.raises(ValueError):
        compute_signed_amount("EXPENSE", Decimal("-10"))


def test_split_validation() -> None:
    validate_splits(Decimal("1000.00"), [Decimal("600.25"), Decimal("399.75")])
    with pytest.raises(ValueError, match="must equal"):
        validate_splits(Decimal("1000.00"), [Decimal("600.00"), Decimal("399.00")])


def test_emi_and_schedule_balance_to_zero() -> None:
    emi = compute_emi(Decimal("100000"), Decimal("12"), 12)
    assert emi > Decimal("8880") and emi < Decimal("8890")
    _, schedule = build_emi_schedule(Decimal("100000"), Decimal("12"), 12, date(2026, 4, 1))
    assert len(schedule) == 12
    total_principal = sum((item.principal_part for item in schedule), Decimal("0"))
    assert total_principal == Decimal("100000.0000")


def test_savings_goal_simulation() -> None:
    res = simulate_savings_goal(
        current_amount=Decimal("10000"),
        target_amount=Decimal("50000"),
        monthly_contribution=Decimal("5000"),
        annual_return_pct=Decimal("0"),
    )
    assert res["reachable"] is True
    assert res["months_to_goal"] == 8

    unreachable = simulate_savings_goal(
        current_amount=Decimal("1000"),
        target_amount=Decimal("5000"),
        monthly_contribution=Decimal("0"),
        annual_return_pct=Decimal("0"),
    )
    assert unreachable["reachable"] is False


def test_indian_financial_year_boundaries() -> None:
    label_mar, s_mar, e_mar = get_indian_fy_range(target_date=date(2026, 3, 31))
    assert label_mar == "FY2025-26"
    assert s_mar == date(2025, 4, 1) and e_mar == date(2026, 3, 31)

    label_apr, s_apr, e_apr = get_indian_fy_range(target_date=date(2026, 4, 1))
    assert label_apr == "FY2026-27"
    assert s_apr == date(2026, 4, 1) and e_apr == date(2027, 3, 31)

    label_explicit, s_ex, e_ex = get_indian_fy_range(fy_label="FY2026-27")
    assert label_explicit == "FY2026-27"
    assert s_ex == date(2026, 4, 1) and e_ex == date(2027, 3, 31)


def test_budget_utilization_thresholds() -> None:
    on_track = compute_budget_utilization(
        limit_amount=Decimal("10000"), rollover_amount=Decimal("0"), spent_amount=Decimal("5000")
    )
    assert on_track["status"] == "ON_TRACK"
    warning = compute_budget_utilization(
        limit_amount=Decimal("10000"), rollover_amount=Decimal("0"), spent_amount=Decimal("8500")
    )
    assert warning["status"] == "WARNING"
    exceeded = compute_budget_utilization(
        limit_amount=Decimal("10000"), rollover_amount=Decimal("0"), spent_amount=Decimal("12000")
    )
    assert exceeded["status"] == "EXCEEDED"
