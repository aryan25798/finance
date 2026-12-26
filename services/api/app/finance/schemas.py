from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

AccountType = Literal["BANK", "CASH", "WALLET", "CREDIT_CARD", "SAVINGS", "OTHER"]
TransactionType = Literal["INCOME", "EXPENSE", "TRANSFER", "REFUND", "ADJUSTMENT"]
CategoryKind = Literal["INCOME", "EXPENSE", "TRANSFER"]
BudgetPeriodType = Literal["WEEKLY", "MONTHLY", "CUSTOM"]
BillingCycle = Literal["WEEKLY", "MONTHLY", "QUARTERLY", "YEARLY"]


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    account_type: AccountType
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    institution_name: str | None = Field(default=None, max_length=120)
    last4: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    opening_balance: Decimal = Field(default=Decimal("0.0000"))


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    institution_name: str | None = Field(default=None, max_length=120)
    version: int = Field(ge=1)


class AccountReconcile(BaseModel):
    reconciled_balance: Decimal
    version: int = Field(ge=1)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: CategoryKind
    icon: str | None = Field(default=None, max_length=40)


class SplitInput(BaseModel):
    category_id: UUID | None = None
    amount: Decimal = Field(gt=Decimal("0"))
    notes: str | None = Field(default=None, max_length=300)


class TransactionCreate(BaseModel):
    account_id: UUID
    destination_account_id: UUID | None = None
    category_id: UUID | None = None
    txn_type: TransactionType
    amount: Decimal = Field(gt=Decimal("0"))
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    txn_date: date
    description: str = Field(default="", max_length=240)
    notes: str | None = Field(default=None, max_length=2000)
    splits: list[SplitInput] = Field(default_factory=list)


class TransactionUpdate(BaseModel):
    category_id: UUID | None = None
    description: str | None = Field(default=None, max_length=240)
    notes: str | None = Field(default=None, max_length=2000)
    version: int = Field(ge=1)


class TransactionReverseRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class BudgetCategoryInput(BaseModel):
    category_id: UUID
    limit_amount: Decimal = Field(gt=Decimal("0"))
    rollover_amount: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0"))
    alert_threshold_pct: int = Field(default=80, ge=1, le=100)


class BudgetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    period_type: BudgetPeriodType = "MONTHLY"
    period_start: date
    period_end: date
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    total_limit: Decimal = Field(gt=Decimal("0"))
    rollover_enabled: bool = False
    categories: list[BudgetCategoryInput] = Field(default_factory=list)


class SubscriptionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    billing_cycle: BillingCycle
    amount: Decimal = Field(gt=Decimal("0"))
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    next_renewal_date: date


class GoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount: Decimal = Field(gt=Decimal("0"))
    current_amount: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0"))
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    target_date: date | None = None


class GoalContributionCreate(BaseModel):
    amount: Decimal = Field(gt=Decimal("0"))
    transaction_id: UUID | None = None


class GoalSimulateRequest(BaseModel):
    current_amount: Decimal = Field(ge=Decimal("0"))
    target_amount: Decimal = Field(gt=Decimal("0"))
    monthly_contribution: Decimal = Field(ge=Decimal("0"))
    annual_return_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("50"))


class LoanCreate(BaseModel):
    account_id: UUID | None = None
    lender_name: str = Field(min_length=1, max_length=120)
    principal: Decimal = Field(gt=Decimal("0"))
    interest_rate: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    tenure_months: int = Field(ge=1, le=480)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    start_date: date
