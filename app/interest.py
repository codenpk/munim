"""MSMED Act 2006, sections 15-16: when a buyer pays a micro/small supplier late.

- Due date: the agreed credit period, capped at 45 days from acceptance of the goods.
  No written agreement: 15 days.
- Interest: compound with monthly rests at three times the RBI Bank Rate, from the day after
  the due date. We treat the invoice date as the acceptance date (a simplification; say so in
  letters and let the owner change it).

This produces a figure for a draft letter, not legal advice.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .config import settings


@dataclass
class Overdue:
    due_date: date
    days_late: int
    principal: float
    annual_rate_pct: float
    interest: float


def due_date(invoice_date: date, credit_days: int | None) -> date:
    days = 15 if credit_days is None else min(credit_days, 45)
    return invoice_date + timedelta(days=days)


def msmed_interest(principal: float, invoice_date: date, credit_days: int | None,
                   as_of: date, bank_rate_pct: float | None = None) -> Overdue:
    bank = settings.rbi_bank_rate_pct if bank_rate_pct is None else bank_rate_pct
    annual = 3 * bank
    due = due_date(invoice_date, credit_days)
    late = max(0, (as_of - due).days)
    if late == 0 or principal <= 0:
        return Overdue(due, 0, principal, annual, 0.0)
    monthly = annual / 100 / 12
    full_months, rest_days = divmod(late, 30)
    amount = principal * (1 + monthly) ** full_months
    amount *= 1 + monthly * rest_days / 30  # simple interest for the part month
    return Overdue(due, late, principal, annual, round(amount - principal, 2))


def stage(days_late: int) -> str:
    """Collections ladder used by the UI."""
    if days_late <= 0:
        return "not_due"
    if days_late <= 15:
        return "reminder"
    if days_late <= 30:
        return "firm"
    return "demand"
