"""Deterministic exact-Decimal financial calculations (zero floats)."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

MONEY_QUANT = Decimal("0.0001")
TWO_DP = Decimal("0.01")


def quantize_money(value: Decimal | str | int) -> Decimal:
    return Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def compute_signed_amount(txn_type: str, amount: Decimal) -> Decimal:
    amt = quantize_money(amount)
    if amt <= 0:
        raise ValueError("Transaction amount must be strictly positive.")
    if txn_type in ("INCOME", "REFUND"):
        return amt
    if txn_type == "EXPENSE":
        return -amt
    if txn_type == "ADJUSTMENT":
        return amt
    raise ValueError(f"Unsupported txn_type for signed amount: {txn_type}")


def validate_splits(total_amount: Decimal, split_amounts: list[Decimal]) -> None:
    if not split_amounts:
        return
    expected = quantize_money(total_amount)
    total_splits = quantize_money(sum((quantize_money(s) for s in split_amounts), Decimal("0")))
    if total_splits != expected:
        raise ValueError(
            f"Split amounts sum ({total_splits}) must equal transaction amount ({expected})."
        )


def compute_emi(principal: Decimal, annual_rate_pct: Decimal, tenure_months: int) -> Decimal:
    """Standard reducing-balance EMI formula using Decimal arithmetic."""
    if principal <= 0:
        raise ValueError("Principal must be positive.")
    if tenure_months <= 0:
        raise ValueError("Tenure months must be positive.")
    if annual_rate_pct < 0:
        raise ValueError("Interest rate cannot be negative.")
    if annual_rate_pct == 0:
        return quantize_money(principal / Decimal(tenure_months))

    monthly_rate = (annual_rate_pct / Decimal("100")) / Decimal("12")
    factor = (Decimal("1") + monthly_rate) ** tenure_months
    emi = principal * monthly_rate * factor / (factor - Decimal("1"))
    return quantize_money(emi)


@dataclass(frozen=True)
class EmiScheduleItem:
    installment_no: int
    due_date: date
    principal_part: Decimal
    interest_part: Decimal


def add_months(d: date, months: int) -> date:
    month_idx = d.month - 1 + months
    year = d.year + month_idx // 12
    month = month_idx % 12 + 1
    day = min(d.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
                      31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date(year, month, day)


def build_emi_schedule(
    principal: Decimal,
    annual_rate_pct: Decimal,
    tenure_months: int,
    start_date: date,
) -> tuple[Decimal, list[EmiScheduleItem]]:
    emi = compute_emi(principal, annual_rate_pct, tenure_months)
    monthly_rate = (annual_rate_pct / Decimal("100")) / Decimal("12")
    balance = quantize_money(principal)
    items: list[EmiScheduleItem] = []

    for i in range(1, tenure_months + 1):
        interest = quantize_money(balance * monthly_rate)
        principal_part = balance if i == tenure_months else quantize_money(emi - interest)
        balance = quantize_money(balance - principal_part)
        items.append(
            EmiScheduleItem(
                installment_no=i,
                due_date=add_months(start_date, i),
                principal_part=principal_part,
                interest_part=interest,
            )
        )
    return emi, items


def simulate_savings_goal(
    *,
    current_amount: Decimal,
    target_amount: Decimal,
    monthly_contribution: Decimal,
    annual_return_pct: Decimal = Decimal("0"),
    max_months: int = 600,
) -> dict[str, object]:
    balance = quantize_money(current_amount)
    target = quantize_money(target_amount)
    contrib = quantize_money(monthly_contribution)
    if target <= 0:
        raise ValueError("Target amount must be positive.")
    if balance >= target:
        return {"months_to_goal": 0, "projected_amount": str(balance), "reachable": True}
    if contrib <= 0 and annual_return_pct <= 0:
        return {"months_to_goal": None, "projected_amount": str(balance), "reachable": False}

    monthly_rate = (annual_return_pct / Decimal("100")) / Decimal("12")
    for month in range(1, max_months + 1):
        balance = quantize_money(balance * (Decimal("1") + monthly_rate) + contrib)
        if balance >= target:
            return {"months_to_goal": month, "projected_amount": str(balance), "reachable": True}
    return {"months_to_goal": None, "projected_amount": str(balance), "reachable": False}


def get_indian_fy_range(
    target_date: date | None = None, fy_label: str | None = None
) -> tuple[str, date, date]:
    if fy_label:
        # Format: FY2026-27 or 2026-27
        cleaned = fy_label.upper().removeprefix("FY")
        parts = cleaned.split("-")
        if len(parts) != 2 or not parts[0].isdigit():
            raise ValueError(f"Invalid Indian FY label: {fy_label}")
        start_year = int(parts[0])
    else:
        d = target_date or date.today()
        start_year = d.year if d.month >= 4 else d.year - 1
    end_year = start_year + 1
    label = f"FY{start_year}-{str(end_year)[-2:]}"
    return label, date(start_year, 4, 1), date(end_year, 3, 31)


def compute_budget_utilization(
    *,
    limit_amount: Decimal,
    rollover_amount: Decimal,
    spent_amount: Decimal,
    alert_threshold_pct: int = 80,
) -> dict[str, object]:
    effective_limit = quantize_money(limit_amount + rollover_amount)
    spent = quantize_money(spent_amount)
    remaining = quantize_money(effective_limit - spent)
    pct = (
        (spent / effective_limit * Decimal("100")).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        if effective_limit > 0
        else Decimal("0.00")
    )
    if spent > effective_limit:
        status = "EXCEEDED"
    elif pct >= Decimal(alert_threshold_pct):
        status = "WARNING"
    else:
        status = "ON_TRACK"
    return {
        "effective_limit": str(effective_limit),
        "spent_amount": str(spent),
        "remaining_amount": str(remaining),
        "utilization_pct": str(pct),
        "status": status,
    }
