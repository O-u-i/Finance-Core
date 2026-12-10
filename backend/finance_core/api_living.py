"""Additive owner-session endpoints for record-based Living and Overview."""
from datetime import date
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import Field

from finance_core import plan_history
from finance_core.api_personal import DataResponse, service
from finance_core.api_v2 import repo, translate
from finance_core.api_v3 import require_admin, workspace_context
from finance_core.contracts_v3 import (
    SESSION_SECURITY, STANDARD_ERROR_RESPONSES, ContractModel, MonthlyPlanReport, PlannedCashTotal,
    PlannedCategoryTotal, PlannedOccurrence,
)
from finance_core.living_repository import LivingRepository
from finance_core.models_living import (
    Basis, CashReview, CashReviewUpdate, CashWindow, InvestmentReview, LivingBatch, LivingBatchPublish,
    LivingBatchValidation, LivingDay, LivingDraftUpdate, LivingPublish,
    LivingRecord, LivingRecordSummary, LivingReview, OverviewComparison, PlanChanges, PlanHistory, PlanVersionDetail, RestorePlan,
    ThresholdUpdate, ThresholdVersion,
)
from finance_core.models_personal import Month, ObservedDate
from finance_core.models_v2 import MonthlyPlanV2
from finance_core.overview_comparison import overview_comparison
from finance_core.monthly_plans import (
    next_plan_due, occurrence_report, occurrence_totals, scheduled_occurrences, versioned_plan_window,
)
from finance_core.personal_finance import investment_summary, month_end
from finance_core.personal_finance_snapshot import RevisionConflict, dump
from finance_core.plan_history_trend import version_trend
from finance_core.schema_migration import schema_version


def operation(request: Request, action, *, require_v4: bool = True) -> dict:
    try:
        if require_v4 and schema_version(request.state.database) < 4:
            raise HTTPException(409, detail={'code': 'LIVING_SCHEMA_UPGRADE_REQUIRED',
                                            'message': 'This feature requires a reviewed copy migration to ledger schema 4.'})
        return {'workspaceId': request.state.workspace_id, 'data': action(LivingRepository(service(request)))}
    except HTTPException:
        raise
    except RevisionConflict as error:
        raise HTTPException(409, detail={'code': 'REVISION_CONFLICT', 'message': str(error)}) from error
    except Exception as error:
        raise translate(error) from error


def version_metadata(row, latest):
    return {'version': row['version'], 'createdAt': row['created_at'], 'effectiveDate': row['effective_date'],
            'action': row['action'], 'restoredFrom': row['restored_from'],
            'status': 'current' if row['version'] == latest else 'archived'}


def plan_versions(living, month: str | None = None, currency: str | None = None,
                  dimension: Literal['total', 'category', 'plan'] = 'total'):
    history = plan_history.history(living.connection)
    latest = history[-1]['version']
    result = {'currentVersion': latest, 'versions': [version_metadata(item, latest) for item in reversed(history)]}
    if month is not None:
        result['trend'] = version_trend(history, month, currency, dimension)
    elif currency is not None or dimension != 'total':
        raise ValueError('Choose a forecast month before filtering cash-flow plan history.')
    return result


def plan_version(living, version):
    history = plan_history.history(living.connection)
    row = next((item for item in history if item['version'] == version), None)
    if row is None:
        raise LookupError('Cash-flow plan version was not found in this Vault.')
    return {**version_metadata(row, history[-1]['version']), 'plans': json.loads(row['plans_json'])}


class VersionedPlanReport(MonthlyPlanReport):
    covered: bool
    versions: list[int]


class LatestPlanPreview(ContractModel):
    version: int
    effective_date: ObservedDate = Field(alias='effectiveDate')
    start_date: ObservedDate = Field(alias='startDate')
    end_date: ObservedDate = Field(alias='endDate')
    plans: list[MonthlyPlanV2]
    next_due_dates: dict[str, ObservedDate] = Field(alias='nextDueDates')
    occurrences: list[PlannedOccurrence]
    currencies: list[PlannedCashTotal]
    categories: list[PlannedCategoryTotal]


def latest_plan_preview(living, start: date, end: date):
    if start > end:
        raise ValueError('Start date must not be after end date.')
    latest = plan_history.latest_saved_version(living.connection) or plan_history.baseline(living.connection)
    plans = [MonthlyPlanV2.model_validate(item) for item in json.loads(latest['plans_json'])]
    totals = occurrence_totals(scheduled_occurrences(plans, start, end),
                              currencies={plan.commodity_code for plan in plans})
    return {**totals, 'version': latest['version'], 'effectiveDate': latest['effective_date'],
            'startDate': start.isoformat(), 'endDate': end.isoformat(), 'plans': plans,
            'nextDueDates': {plan.id: due.isoformat() for plan in plans if (due := next_plan_due(plan, end))}}


def create_living_router() -> APIRouter:
    router = APIRouter(prefix='/api/v3/workspaces/{workspace_id}',
                       dependencies=[Depends(require_admin), Depends(workspace_context, scope='function')],
                       responses=STANDARD_ERROR_RESPONSES)
    extra = {'security': SESSION_SECURITY, 'x-fc-required-actor': 'owner-session'}

    @router.get('/cf-plan-versions', response_model=DataResponse[PlanHistory], response_model_exclude_unset=True,
                openapi_extra=extra)
    def versions(request: Request, month: Month | None = Query(None),
                 currency: str | None = Query(None, min_length=1, max_length=32),
                 dimension: Literal['total', 'category', 'plan'] = Query('total')):
        return operation(request, lambda living: plan_versions(living, month, currency, dimension))

    @router.get('/cf-plan-versions/{version}', response_model=DataResponse[PlanVersionDetail], openapi_extra=extra)
    def version_detail(version: int, request: Request):
        return operation(request, lambda living: plan_version(living, version))

    @router.post('/cf-plan-versions/{version}/restore', response_model=DataResponse[PlanHistory], status_code=201, openapi_extra=extra)
    def restore_version(version: int, item: RestorePlan, request: Request):
        def restore(living):
            living.ledger.restore_plan_version(version, item.expected_version)
            return plan_versions(living)
        return operation(request, restore)

    @router.post('/cf-plans', response_model=DataResponse[MonthlyPlanV2], status_code=201, openapi_extra=extra)
    def create_plan(item: MonthlyPlanV2, request: Request, expected: int = Query(..., ge=1, alias='expectedVersion')):
        return operation(request, lambda living: dump(living.ledger.save_monthly_plan(item, create=True, expected_version=expected)))

    @router.put('/cf-plans/{plan_id}', response_model=DataResponse[MonthlyPlanV2], openapi_extra=extra)
    def edit_plan(plan_id: str, item: MonthlyPlanV2, request: Request, expected: int = Query(..., ge=1, alias='expectedVersion')):
        if plan_id != item.id:
            raise HTTPException(422, detail='Monthly plan id cannot be changed.')
        return operation(request, lambda living: dump(living.ledger.save_monthly_plan(item, create=False, expected_version=expected)))

    @router.delete('/cf-plans/{plan_id}', response_model=DataResponse[bool], openapi_extra=extra)
    def delete_plan(plan_id: str, request: Request, expected: int = Query(..., ge=1, alias='expectedVersion')):
        def remove(living):
            if not living.ledger.delete_monthly_plan(plan_id, expected_version=expected):
                raise LookupError('Monthly plan was not found.')
            return True
        return operation(request, remove)

    # The bundled workbench uses this owner-only command for one confirmed edit session.
    @router.post('/cf-plans/confirm', response_model=DataResponse[bool], include_in_schema=False)
    def confirm_plans(item: PlanChanges, request: Request):
        try:
            changed = repo(request).confirm_monthly_plans(item)
        except RevisionConflict as error:
            raise HTTPException(409, detail={'code': 'REVISION_CONFLICT', 'message': str(error)}) from error
        except Exception as error:
            raise translate(error) from error
        if not changed:
            return Response(status_code=204)
        return {'workspaceId': request.state.workspace_id, 'data': True}

    @router.get('/reports/cf-plans', response_model=DataResponse[VersionedPlanReport], openapi_extra=extra)
    def planned_cash_flow(month: Month, request: Request):
        def report(living):
            end = month_end(month)
            covered, used, items = versioned_plan_window(living.plan_versions(), end.replace(day=1), end)
            return {**occurrence_report(month, [{key: value for key, value in item.items() if key != 'name'} for item in items]),
                    'covered': covered, 'versions': used}
        return operation(request, report)

    # The workbench previews the latest confirmed version for a chosen window.
    @router.get('/reports/cf-plan-preview', response_model=DataResponse[LatestPlanPreview], include_in_schema=False)
    def preview_cash_flow(request: Request, start: ObservedDate = Query(..., alias='from'),
                          end: ObservedDate = Query(..., alias='to')):
        return operation(request, lambda living: latest_plan_preview(living, date.fromisoformat(start), date.fromisoformat(end)))

    @router.get('/living-records', response_model=DataResponse[list[LivingRecordSummary]], openapi_extra=extra)
    def living_records(request: Request):
        return operation(request, lambda living: living.record_summaries())

    @router.get('/living-records/{record_id}', response_model=DataResponse[LivingRecord], openapi_extra=extra)
    def living_record(record_id: str, request: Request):
        return operation(request, lambda living: living.record(record_id))

    @router.get('/living-record-drafts/{day}', response_model=DataResponse[LivingDay], openapi_extra=extra)
    def living_day(day: ObservedDate, request: Request):
        return operation(request, lambda living: living.day(date.fromisoformat(day)))

    @router.put('/living-record-drafts/{day}', response_model=DataResponse[LivingDay], openapi_extra=extra)
    def living_draft(day: ObservedDate, item: LivingDraftUpdate, request: Request):
        return operation(request, lambda living: living.save_draft(date.fromisoformat(day), item))

    @router.delete('/living-record-drafts/{day}', response_model=DataResponse[LivingDay], openapi_extra=extra)
    def discard_draft(day: ObservedDate, request: Request,
                      revision: str = Query(..., pattern=r'^[0-9a-f]{64}$', alias='expectedRevision')):
        return operation(request, lambda living: living.discard_draft(date.fromisoformat(day), revision))

    @router.post('/living-record-drafts/{day}/publish', response_model=DataResponse[LivingRecord], status_code=201, openapi_extra=extra)
    def publish_record(day: ObservedDate, item: LivingPublish, request: Request):
        return operation(request, lambda living: living.publish(date.fromisoformat(day), item))

    @router.post('/living-record-drafts/{day}/validate', response_model=DataResponse[LivingBatchValidation], openapi_extra=extra)
    def validate_record_batch(day: ObservedDate, item: LivingBatch, request: Request):
        return operation(request, lambda living: living.validate_batch(date.fromisoformat(day), item))

    @router.post('/living-record-drafts/{day}/publish-validated', response_model=DataResponse[LivingRecord], status_code=201,
                 openapi_extra=extra)
    def publish_record_batch(day: ObservedDate, item: LivingBatchPublish, request: Request):
        return operation(request, lambda living: living.publish_batch(date.fromisoformat(day), item))

    @router.get('/living-cash-windows/{day}', response_model=DataResponse[CashWindow], openapi_extra=extra)
    def cash_window(day: ObservedDate, request: Request):
        return operation(request, lambda living: living.cash_window(date.fromisoformat(day)))

    @router.put('/living-cash-windows/{day}', response_model=DataResponse[CashReview], openapi_extra=extra)
    def save_window(day: ObservedDate, item: CashReviewUpdate, request: Request):
        return operation(request, lambda living: living.save_cash_window(date.fromisoformat(day), item))

    @router.put('/living-review-thresholds', response_model=DataResponse[ThresholdVersion], openapi_extra=extra)
    def thresholds(item: ThresholdUpdate, request: Request):
        return operation(request, lambda living: living.save_thresholds(item))

    @router.get('/reports/living-review', response_model=DataResponse[LivingReview], openapi_extra=extra)
    def dated_review(request: Request, start: ObservedDate = Query(..., alias='from'),
                     end: ObservedDate = Query(..., alias='to'), basis: Basis = 'period'):
        return operation(request, lambda living: living.review(date.fromisoformat(start), date.fromisoformat(end), basis))

    @router.get('/reports/overview-comparison', response_model=DataResponse[OverviewComparison], openapi_extra=extra)
    def compare_overview(request: Request, start: ObservedDate = Query(..., alias='from'),
                         end: ObservedDate = Query(..., alias='to'), basis: Basis = 'period'):
        return operation(request, lambda living: overview_comparison(date.fromisoformat(start), date.fromisoformat(end),
                         basis, living.personal.snapshot.state(end[:7], include_dated_observations=True),
                         living.report_records(through=end), living.plan_versions()))

    @router.get('/reports/investment-monthly-summary', response_model=DataResponse[InvestmentReview], openapi_extra=extra)
    def investment_review(request: Request, month: Month = Query(...)):
        return operation(request, lambda living: investment_summary(month, living.personal.snapshot.state(month)), require_v4=False)

    return router
