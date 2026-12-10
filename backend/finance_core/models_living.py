"""Owner-session contracts for complete Living records and cash evidence."""
from decimal import Decimal
from typing import Annotated, Literal
import re

from pydantic import BeforeValidator, Field, field_validator, model_validator

from finance_core.models_personal import (
    CurrencySummary, FinanceIssue, Money, Month, ObservedDate, OverviewAssetTotal, OverviewBalance, OverviewHistory,
    OverviewInvestment, OverviewLiving, OverviewPerformance, OverviewSeries, OverviewStatistics, PersonalModel, money,
)
from finance_core.models_v2 import MonthlyPlanV2


def bounded_amount(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'-?\d{1,48}(?:\.\d{1,18})?', value, flags=re.ASCII):
        raise ValueError('Use a decimal string with up to 18 fractional digits.')
    return money(value)


Amount = Annotated[str, BeforeValidator(bounded_amount)]
Identity = Annotated[str, Field(min_length=1, max_length=120, pattern=r'\S')]
SourceText = Annotated[str, Field(min_length=1, max_length=500, pattern=r'\S')]
Revision = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Basis = Literal['record', 'period']
Version = Annotated[int, Field(ge=1, strict=True)]


class PlanVersion(PersonalModel):
    version: Version
    effective_date: ObservedDate = Field(alias='effectiveDate')
    created_at: str = Field(alias='createdAt')
    action: Literal['baseline', 'create', 'edit', 'delete', 'restore', 'undo']
    restored_from: Version | None = Field(alias='restoredFrom')
    status: Literal['current', 'archived']


class PlanVersionDetail(PlanVersion):
    plans: list[MonthlyPlanV2]


class PlanVersionTrendPoint(PersonalModel):
    version: Version
    effective_date: ObservedDate = Field(alias='effectiveDate')


class PlanVersionTrendSeries(PersonalModel):
    id: str
    name: str
    inflow: list[Money | None]
    outflow: list[Money | None]
    net: list[Money | None]


class PlanVersionTrend(PersonalModel):
    month: Month
    currencies: list[str]
    currency: str | None
    dimension: Literal['total', 'category', 'plan']
    versions: list[PlanVersionTrendPoint]
    series: list[PlanVersionTrendSeries]


class PlanHistory(PersonalModel):
    current_version: Version = Field(alias='currentVersion')
    versions: list[PlanVersion]
    trend: PlanVersionTrend | None = None


class RestorePlan(PersonalModel):
    expected_version: Version = Field(alias='expectedVersion')


class PlanChanges(PersonalModel):
    expected_version: Version | None = Field(alias='expectedVersion')
    add: list[MonthlyPlanV2]
    edit: list[MonthlyPlanV2]
    remove: list[str]

    @model_validator(mode='after')
    def validate_changes(self):
        ids = [item.id for item in self.add + self.edit] + self.remove
        if not ids or len(ids) != len(set(ids)):
            raise ValueError('Confirm at least one change and submit each plan only once.')
        return self


class LivingBalance(PersonalModel):
    account_id: Identity = Field(alias='accountId')
    amount: Amount
    source: SourceText
    note: str = Field(default='', max_length=4000)
    legacy_balance_id: Identity | None = Field(default=None, alias='legacyBalanceId')


class LivingScopeAccount(PersonalModel):
    account_id: Identity = Field(alias='accountId')
    name: str
    code: str
    currency: str
    type: Literal['asset', 'liability']
    cash: bool
    linked: bool
    classified: bool


class CashTransaction(PersonalModel):
    account_id: Identity = Field(alias='accountId')
    date: ObservedDate
    currency: Annotated[str, Field(min_length=1, max_length=30)]
    direction: Literal['in', 'out']
    kind: Literal['income', 'expense', 'internal-transfer', 'investment-transfer', 'fx', 'debt-principal']
    amount: Amount
    purpose: SourceText
    reference: SourceText
    link: Identity | None = None
    unplanned: bool = Field(default=False, strict=True)

    @field_validator('reference', 'purpose', 'link')
    @classmethod
    def trim(cls, value):
        return value.strip() if value is not None else None

    @model_validator(mode='after')
    def valid_transaction(self):
        if (not self.currency or Decimal(self.amount) <= 0
                or (self.kind == 'income' and self.direction != 'in')
                or (self.kind in {'expense', 'debt-principal'} and self.direction != 'out')
                or (self.unplanned and self.kind not in {'income', 'expense'})
                or (bool(self.link) != (self.kind in {'internal-transfer', 'investment-transfer', 'fx'}))):
            raise ValueError('Check amount, direction, classification and the required transfer link.')
        return self


class LivingDraftUpdate(PersonalModel):
    expected_revision: Revision | None = Field(alias='expectedRevision')
    expected_scope: Revision = Field(alias='expectedScope')
    balance: LivingBalance | None = None
    use_legacy: bool = Field(default=False, alias='useLegacy', strict=True)
    exceptions: list[CashTransaction] | None = Field(default=None, max_length=250)


class LivingPublish(PersonalModel):
    expected_revision: Revision = Field(alias='expectedRevision')
    expected_scope: Revision = Field(alias='expectedScope')
    confirmed: Literal[True]
    reason: SourceText | None = None


class LivingBatch(PersonalModel):
    expected_revision: Revision | None = Field(alias='expectedRevision')
    expected_scope: Revision = Field(alias='expectedScope')
    balances: list[LivingBalance]
    transactions: list[CashTransaction] = Field(default_factory=list, max_length=250)
    reason: SourceText | None = None


class LivingBatchPublish(LivingBatch):
    confirmed: Literal[True]
    validation_revision: Revision = Field(alias='validationRevision')


class BalanceExplanations(PersonalModel):
    opening_record_id: Identity = Field(alias='openingRecordId')
    adjustments: list[CashTransaction] = Field(max_length=250)


class LivingRecordPayload(PersonalModel):
    owner_party_id: Identity = Field(alias='ownerPartyId')
    scope: list[LivingScopeAccount] = Field(min_length=1)
    balances: list[LivingBalance]
    exceptions: list[CashTransaction]
    balance_explanations: BalanceExplanations | None = Field(default=None, alias='balanceExplanations')


class LivingRecord(LivingRecordPayload):
    id: Identity
    observed_date: ObservedDate = Field(alias='observedDate')
    revision: Version
    supersedes: Identity | None
    published_at: str = Field(alias='publishedAt')
    reason: SourceText | None


class LivingRecordSummary(PersonalModel):
    id: Identity
    observed_date: ObservedDate = Field(alias='observedDate')
    revision: Version
    published_at: str = Field(alias='publishedAt')
    owner_party_id: Identity = Field(alias='ownerPartyId')
    reason: SourceText | None


class LivingDay(PersonalModel):
    observed_date: ObservedDate = Field(alias='observedDate')
    scope_revision: Revision = Field(alias='scopeRevision')
    draft_revision: Revision | None = Field(alias='draftRevision')
    scope: list[LivingScopeAccount]
    balances: list[LivingBalance]
    exceptions: list[CashTransaction]
    balance_explanations: BalanceExplanations | None = Field(default=None, alias='balanceExplanations')
    missing_account_ids: list[str] = Field(alias='missingAccountIds')
    legacy_account_count: int = Field(alias='legacyAccountCount')
    legacy_balances: list[LivingBalance] = Field(default_factory=list, alias='legacyBalances')
    current: LivingRecord | None
    previous: LivingRecord | None


class CashEvidence(PersonalModel):
    opening_record_id: Identity = Field(alias='openingRecordId')
    transactions: list[CashTransaction] = Field(max_length=2000)
    source: SourceText
    reason: SourceText | None = None


class CashReviewUpdate(CashEvidence):
    expected_record_id: Identity = Field(alias='expectedRecordId')
    expected_revision: Annotated[int, Field(ge=0, strict=True)] = Field(alias='expectedRevision')
    confirmed: Literal[True]


class CashReview(CashEvidence):
    id: Identity
    record_id: Identity = Field(alias='recordId')
    revision: Version


class CashWindow(PersonalModel):
    opening: LivingRecord
    closing: LivingRecord
    saved: CashReview | None
    stale: CashReview | None
    revision: int


class Thresholds(PersonalModel):
    volatility_percent: Amount = Field(default='10', alias='volatilityPercent')
    cash_error_percent: Amount = Field(default='10', alias='cashErrorPercent')

    @field_validator('volatility_percent', 'cash_error_percent')
    @classmethod
    def positive_or_zero(cls, value):
        if Decimal(value) < 0:
            raise ValueError('A threshold must be zero or greater.')
        return value


class ThresholdVersion(Thresholds):
    version: int
    effective_date: ObservedDate | None = Field(alias='effectiveDate')


class ThresholdUpdate(Thresholds):
    expected_version: Annotated[int, Field(ge=0, strict=True)] = Field(alias='expectedVersion')


class Movement(PersonalModel):
    start_date: ObservedDate | None = Field(alias='startDate')
    end_date: ObservedDate | None = Field(alias='endDate')
    opening: Money | None
    closing: Money | None
    delta: Money | None
    statistics: OverviewStatistics
    coverage: Literal['exact', 'estimated', 'missing', 'scope-changed']


class PlanWindow(PersonalModel):
    covered: bool
    inflow: Money | None
    outflow: Money | None
    net: Money | None
    count: int
    versions: list[int]


class CashComparison(PersonalModel):
    status: Literal['ready', 'incomplete', 'unreconciled', 'no-plan-history']
    window_end_dates: list[ObservedDate] = Field(default_factory=list, alias='windowEndDates')
    missing_end_dates: list[ObservedDate] = Field(default_factory=list, alias='missingEndDates')
    unreconciled_end_dates: list[ObservedDate] = Field(default_factory=list, alias='unreconciledEndDates')
    actual_inflow: Money | None = Field(default=None, alias='actualInflow')
    actual_outflow: Money | None = Field(default=None, alias='actualOutflow')
    actual_net: Money | None = Field(default=None, alias='actualNet')
    planned_net: Money | None = Field(default=None, alias='plannedNet')
    net_error: Money | None = Field(default=None, alias='netError')
    exception_outflow: Money | None = Field(default=None, alias='exceptionOutflow')
    exception_inflow: Money | None = Field(default=None, alias='exceptionInflow')
    adjusted_net_error: Money | None = Field(default=None, alias='adjustedNetError')
    error_percent: Money | None = Field(default=None, alias='errorPercent')
    other_wealth_movement: Money | None = Field(default=None, alias='otherWealthMovement')
    warning: bool = False
    zero_plan: bool = Field(default=False, alias='zeroPlan')


class BalanceCashCheck(PersonalModel):
    cash_delta: Money = Field(alias='cashDelta')
    excluded_net: Money = Field(alias='excludedNet')
    unplanned_net: Money = Field(alias='unplannedNet')
    planned_net: Money | None = Field(default=None, alias='plannedNet')
    adjusted_net_error: Money | None = Field(default=None, alias='adjustedNetError')
    error_percent: Money | None = Field(default=None, alias='errorPercent')
    warning: bool = False
    zero_plan: bool = Field(default=False, alias='zeroPlan')


class EarlierBalance(PersonalModel):
    opening: OverviewBalance
    closing: OverviewBalance
    delta: Money | None
    formula: str


class EarlierLiving(PersonalModel):
    balance: EarlierBalance | None = None
    liabilities: EarlierBalance | None = None


class RangeLivingMeasure(PersonalModel):
    opening: OverviewBalance
    closing: OverviewBalance
    delta: Money | None
    formula: str
    opening_source: Literal['earlier', 'published'] = Field(alias='openingSource')
    closing_source: Literal['earlier', 'published'] = Field(alias='closingSource')


class RangeLiving(PersonalModel):
    balance: RangeLivingMeasure | None = None
    liabilities: RangeLivingMeasure | None = None


class LivingReviewCurrency(PersonalModel):
    currency: str
    balance: Movement
    liabilities: Movement
    wealth: Movement
    wealth_percent: Money | None = Field(alias='wealthPercent')
    volatility_percent: Money | None = Field(alias='volatilityPercent')
    wealth_plan_gap: Money | None = Field(alias='wealthPlanGap')
    wealth_warning: bool = Field(alias='wealthWarning')
    zero_opening_wealth: bool = Field(alias='zeroOpeningWealth')
    thresholds: ThresholdVersion
    plan: PlanWindow
    cash: CashComparison
    balance_cash_check: BalanceCashCheck | None = Field(default=None, alias='balanceCashCheck')
    earlier_living: EarlierLiving | None = Field(default=None, alias='earlierLiving')


class LivingReview(PersonalModel):
    basis: Basis
    start_date: ObservedDate = Field(alias='startDate')
    end_date: ObservedDate = Field(alias='endDate')
    currencies: list[LivingReviewCurrency]
    latest_record_date: ObservedDate | None = Field(alias='latestRecordDate')
    latest_thresholds: ThresholdVersion = Field(alias='latestThresholds')
    external_completeness: Literal['unknown'] = Field(alias='externalCompleteness')


class LivingBatchValidation(PersonalModel):
    validation_revision: Revision = Field(alias='validationRevision')
    can_publish: bool = Field(alias='canPublish')
    report: LivingReview


class OverviewMovements(PersonalModel):
    balance: Movement
    liabilities: Movement
    wealth: Movement
    investment_cash: Movement = Field(alias='investmentCash')


class ComparisonSeries(OverviewSeries):
    sampled: list[bool] | None = None


class ComparisonHistory(OverviewHistory):
    basis: Literal['last-observed-living-and-posted-investment-cash', 'period-discrete-samples']
    series: list[ComparisonSeries]
    record_labels: list[str] | None = Field(default=None, alias='recordLabels')


class OverviewRangeCash(PersonalModel):
    opening_date: ObservedDate = Field(alias='openingDate')
    closing_date: ObservedDate = Field(alias='closingDate')
    opening: Money
    closing: Money
    delta: Money


class OverviewRangeAssets(PersonalModel):
    opening_date: ObservedDate = Field(alias='openingDate')
    closing_date: ObservedDate = Field(alias='closingDate')
    opening: OverviewAssetTotal
    closing: OverviewAssetTotal
    delta: Money | None
    formula: str


class CompatibleChartHistory(ComparisonHistory):
    earlier_categories: list[Literal['living-balance', 'living-liability']] = Field(alias='earlierCategories')


class EarlierToPublished(PersonalModel):
    opening: OverviewBalance
    closing: Money
    end_date: ObservedDate = Field(alias='endDate')
    delta: Money


class ComparisonCurrency(PersonalModel):
    currency: str
    formulas: dict[str, str]
    history: ComparisonHistory
    chart_history: CompatibleChartHistory | None = Field(default=None, alias='chartHistory')
    period_chart_history: CompatibleChartHistory | None = Field(default=None, alias='periodChartHistory')
    living: OverviewLiving
    investment: OverviewInvestment
    plans: PlanWindow
    movement: OverviewMovements
    earlier_living: EarlierLiving | None = Field(default=None, alias='earlierLiving')
    range_living: RangeLiving | None = Field(default=None, alias='rangeLiving')
    range_investment_cash: OverviewRangeCash | None = Field(default=None, alias='rangeInvestmentCash')
    range_total_assets: OverviewRangeAssets | None = Field(default=None, alias='rangeTotalAssets')
    retained_living: EarlierLiving | None = Field(default=None, alias='retainedLiving')
    earlier_to_published: dict[Literal['balance', 'liabilities'], EarlierToPublished] | None = Field(default=None, alias='earlierToPublished')
    earlier_total_assets: OverviewAssetTotal | None = Field(default=None, alias='earlierTotalAssets')


class OverviewComparison(PersonalModel):
    basis: Basis
    start_date: ObservedDate = Field(alias='startDate')
    end_date: ObservedDate = Field(alias='endDate')
    plan_start_date: ObservedDate = Field(alias='planStartDate')
    plan_end_date: ObservedDate = Field(alias='planEndDate')
    currencies: list[ComparisonCurrency]
    investment_status: Literal['ready', 'blocked'] = Field(alias='investmentStatus')
    performance: OverviewPerformance
    calculation_version: Literal['overview-comparison-v1'] = Field(alias='calculationVersion')


class InvestmentReviewIssue(FinanceIssue):
    arrangement_id: Identity | None = Field(default=None, alias='arrangementId')
    currency: str | None = None
    special_period: bool | None = Field(default=None, alias='specialPeriod')


class InvestmentReview(PersonalModel):
    month: Month
    as_of: ObservedDate = Field(alias='asOf')
    coverage: dict[str, str | bool]
    issues: list[InvestmentReviewIssue]
    currencies: list[CurrencySummary]
    calculation_version: Literal['investment-summary-v1'] = Field(alias='calculationVersion')
