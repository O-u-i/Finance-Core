from __future__ import annotations

import csv
import io
import inspect
import json
import sqlite3
from datetime import date
from functools import wraps
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from pydantic import ValidationError

from finance_core.contracts_v3 import (
    AccountingCsvPreviewResponse,
    AccountListResponse,
    AccountMutationResponse,
    BEARER_OR_SESSION_SECURITY,
    CashFlowResponse,
    CommodityListResponse,
    CommodityMutationResponse,
    CompletedPostingResponse,
    DashboardResponse,
    DraftDeleteResponse,
    DraftListResponse,
    DraftMutationResponse,
    DraftSingleResponse,
    DraftValidationResponse,
    EconomicEvidenceResponse,
    DebtBalanceResponse,
    DebtRepaymentListResponse,
    DebtRepaymentResponse,
    FinancialStatementListResponse,
    HoldingResponse,
    HoldingsResponse,
    JournalEntryListResponse,
    JournalEntryReversalResponse,
    JournalEntrySingleResponse,
    LatestUndoResponse,
    LedgerResponse,
    LedgerUndoResponse,
    LivingAccountListResponse,
    LivingAccountMutationResponse,
    LivingBalanceMutationResponse,
    LivingAccountDeleteResponse,
    LivingSnapshotListResponse,
    MonthlyPlanDeleteResponse,
    MonthlyPlanListResponse,
    MonthlyPlanMutationResponse,
    MonthlyReviewResponse,
    MonthToDateReviewResponse,
    PriceQuoteDeleteResponse,
    PriceQuoteListResponse,
    PriceQuoteMutationResponse,
    ReconciliationResponse,
    RecurringEntryRuleDeleteResponse,
    RecurringEntryRuleListResponse,
    RecurringEntryRuleMutationResponse,
    STANDARD_ERROR_RESPONSES,
    TAccountListResponse,
    TAccountPostingResponse,
    WorldResponse,
)
from finance_core.ledger_repository import LedgerRepository, dump
from finance_core.ledger_backup import unwrap_backup
from finance_core.accounting_csv import AccountingRowsRequest, balanced_drafts
from finance_core.schema_migration import schema_version
from finance_core.personal_finance_snapshot import RevisionConflict, SchemaMigrationRequired
from finance_core.models import UndoRequest
from finance_core.debt_repayments import DebtRepayments
from finance_core.models_personal import DebtRepaymentRequest, DebtRepaymentConfirmation
from finance_core.models_v2 import (
    Account,
    Commodity,
    DraftImportRequest,
    JournalEntryDraft,
    LivingAccountV2,
    MonthlyPlanV2,
    MutableBatchV2,
    PriceQuote,
    RecurringEntryRule,
)


def repo(request: Request) -> LedgerRepository:
    scoped = getattr(request.state, "ledger_repository", None)
    return scoped or request.app.state.ledger_repository


def translate(error: Exception) -> HTTPException:
    if isinstance(error, SchemaMigrationRequired):
        return HTTPException(409, detail={'code': 'SCHEMA_MIGRATION_REQUIRED', 'message': 'Schema 3 requires an explicit reviewed migration into a new Vault copy; history need not be re-entered.'})
    if isinstance(error, RevisionConflict):
        return HTTPException(409, detail={'code': 'REVISION_CONFLICT', 'message': 'The reviewed financial basis changed. Refresh and confirm again.'})
    if isinstance(error, ValidationError):
        return HTTPException(422, detail={
            "code": "INVALID_REQUEST", "message": "Request does not match the Finance Core API contract."
        })
    if isinstance(error, LookupError):
        return HTTPException(404, detail={"code": "RESOURCE_NOT_FOUND", "message": str(error)})
    if isinstance(error, sqlite3.IntegrityError):
        return HTTPException(409, detail={
            "code": "RESOURCE_CONFLICT", "message": "Resource state conflicts with the requested operation."
        })
    if isinstance(error, ValueError):
        return HTTPException(422, detail={"code": "INVALID_REQUEST", "message": str(error)})
    return HTTPException(500, detail={
        "code": "REQUEST_FAILED", "message": "Finance Core could not complete the operation."
    })


class LedgerContractRouter(APIRouter):
    """Apply the v3 consumer contract to every reused workspace ledger route."""

    def add_api_route(self, path: str, endpoint: Any, **kwargs: Any) -> None:
        methods = {method.upper() for method in kwargs.get("methods") or ["GET"]}
        write = bool(methods & {"POST", "PUT", "PATCH", "DELETE"}) and not path.endswith("/validate")
        scope = "ledger:write" if write else "ledger:read"
        extra = dict(kwargs.get("openapi_extra") or {})
        extra.update({
            "security": BEARER_OR_SESSION_SECURITY,
            "x-fc-required-scope": scope,
        })
        kwargs["openapi_extra"] = extra
        kwargs["responses"] = {**STANDARD_ERROR_RESPONSES, **(kwargs.get("responses") or {})}
        method = next(iter(methods))
        response_models: dict[tuple[str, str], Any] = {
            ("/commodities", "GET"): CommodityListResponse,
            ("/commodities", "POST"): CommodityMutationResponse,
            ("/commodities/{code}", "PUT"): CommodityMutationResponse,
            ("/commodities/{code}", "DELETE"): CommodityMutationResponse,
            ("/accounts", "GET"): AccountListResponse,
            ("/accounts", "POST"): AccountMutationResponse,
            ("/accounts/{account_id}", "PUT"): AccountMutationResponse,
            ("/accounts/{account_id}", "DELETE"): AccountMutationResponse,
            ("/price-quotes", "GET"): PriceQuoteListResponse,
            ("/price-quotes", "POST"): PriceQuoteMutationResponse,
            ("/price-quotes/{quote_id}", "DELETE"): PriceQuoteDeleteResponse,
            ("/living-accounts", "GET"): LivingAccountListResponse,
            ("/living-accounts", "POST"): LivingAccountMutationResponse,
            ("/living-accounts/{account_id}", "PUT"): LivingAccountMutationResponse,
            ("/living-accounts/{account_id}/record-balance", "POST"): LivingBalanceMutationResponse,
            ("/living-snapshots", "GET"): LivingSnapshotListResponse,
            ("/monthly-plans", "GET"): MonthlyPlanListResponse,
            ("/reports/economic-evidence", "GET"): EconomicEvidenceResponse,
            ('/debt-repayment-balance', 'GET'): DebtBalanceResponse,
            ('/debt-repayment-arrangements', 'GET'): DebtRepaymentListResponse,
            ('/debt-repayment-arrangements', 'POST'): DebtRepaymentResponse,
            ('/debt-repayment-arrangements/{arrangement_id}', 'GET'): DebtRepaymentResponse,
            ('/debt-repayment-arrangements/{arrangement_id}/confirm', 'POST'): DebtRepaymentResponse,
            ("/monthly-plans", "POST"): MonthlyPlanMutationResponse,
            ("/monthly-plans/{plan_id}", "PUT"): MonthlyPlanMutationResponse,
            ("/monthly-plans/{plan_id}", "DELETE"): MonthlyPlanDeleteResponse,
            ("/journal-entry-drafts", "GET"): DraftListResponse,
            ("/journal-entry-drafts", "POST"): DraftMutationResponse,
            ("/journal-entry-drafts/{draft_id}", "GET"): DraftSingleResponse,
            ("/journal-entry-drafts/{draft_id}", "PUT"): DraftMutationResponse,
            ("/journal-entry-drafts/{draft_id}", "DELETE"): DraftDeleteResponse,
            ("/journal-entry-drafts/{draft_id}/validate", "POST"): DraftValidationResponse,
            ("/journal-entry-drafts/{draft_id}/post", "POST"): CompletedPostingResponse,
            ("/journal-entries", "GET"): JournalEntryListResponse,
            ("/journal-entries/{entry_id}", "GET"): JournalEntrySingleResponse,
            ("/journal-entries/{entry_id}/reverse", "POST"): JournalEntryReversalResponse,
            ("/recurring-entry-rules", "GET"): RecurringEntryRuleListResponse,
            ("/recurring-entry-rules", "POST"): RecurringEntryRuleMutationResponse,
            ("/recurring-entry-rules/{rule_id}", "PUT"): RecurringEntryRuleMutationResponse,
            ("/recurring-entry-rules/{rule_id}", "DELETE"): RecurringEntryRuleDeleteResponse,
            ("/t-accounts", "GET"): TAccountListResponse,
            ("/t-accounts/{account_id}/postings", "GET"): TAccountPostingResponse,
            ("/dashboard", "GET"): DashboardResponse,
            ("/financial-statements", "GET"): FinancialStatementListResponse,
            ("/cash-flow", "GET"): CashFlowResponse,
            ("/reports/monthly-review", "GET"): MonthlyReviewResponse,
            ('/reports/month-to-date', 'GET'): MonthToDateReviewResponse,
            ("/import/accounting-rows/validate", "POST"): AccountingCsvPreviewResponse,
            ("/reconciliation", "GET"): ReconciliationResponse,
            ("/world", "GET"): WorldResponse,
            ("/undo/latest", "GET"): LatestUndoResponse,
            ("/undo", "POST"): LedgerUndoResponse,
        }
        if path == "/holdings" and "GET" in methods:
            kwargs["response_model"] = HoldingsResponse
        elif path == "/holdings/{holding_id}" and "GET" in methods:
            kwargs["response_model"] = HoldingResponse
        elif path == "/living-accounts/{account_id}" and "DELETE" in methods:
            kwargs["response_model"] = LivingAccountDeleteResponse
        elif path == "/export/journal-entries.csv":
            kwargs["response_model"] = None
            kwargs["response_class"] = Response
            kwargs["responses"] = {
                **kwargs["responses"],
                200: {
                    "description": "UTF-8 CSV export.",
                    "content": {"text/csv": {"schema": {"$ref": "#/components/schemas/CsvDocument"}}},
                },
            }
        elif (path, method) in response_models:
            kwargs["response_model"] = response_models[(path, method)]
        else:
            kwargs["response_model"] = LedgerResponse
        kwargs["response_model_exclude_unset"] = True

        if inspect.iscoroutinefunction(endpoint):
            @wraps(endpoint)
            async def workspace_endpoint(*args: Any, **call_kwargs: Any) -> Any:
                result = await endpoint(*args, **call_kwargs)
                request = call_kwargs.get("request")
                if isinstance(result, dict) and request is not None:
                    return {**result, "workspaceId": request.state.workspace_id}
                return result
        else:
            @wraps(endpoint)
            def workspace_endpoint(*args: Any, **call_kwargs: Any) -> Any:
                result = endpoint(*args, **call_kwargs)
                request = call_kwargs.get("request")
                if isinstance(result, dict) and request is not None:
                    return {**result, "workspaceId": request.state.workspace_id}
                return result

        super().add_api_route(path, workspace_endpoint, **kwargs)


def create_v2_router(
    *,
    prefix: str = "/api/v2",
    dependencies: list[Any] | None = None,
    service_version: str = "2.0.0",
    api_version: str = "2.0.0",
) -> APIRouter:
    router_type = LedgerContractRouter if prefix.startswith("/api/v3/workspaces/") else APIRouter
    router = router_type(prefix=prefix, dependencies=dependencies or [])

    @router.get("/health")
    def health(request: Request) -> dict[str, Any]:
        database = getattr(request.state, "database", None) or request.app.state.database
        database.execute("SELECT 1").fetchone()
        return {
            "status": "ok",
            "service": "finance-core",
            "serviceVersion": service_version,
            "apiVersion": api_version,
            "ledgerSchemaVersion": schema_version(database),
            "registrySchemaVersion": 1 if api_version.startswith("3.") else None,
            "supportedApiVersions": [api_version],
            "capabilities": [
                "decimal-strings", "commodities", "typed-accounts", "price-quotes",
                "journal-drafts", "aggregate-validation", "atomic-post", "linked-reversal",
                "explicit-fx-valuation", "explicit-lot-allocation", "derived-holdings",
                "t-accounts", "financial-statements", "cash-flow", "reconciliation",
                "recurring-drafts", "draft-import", "living-world", "monthly-plans",
                "json-export", "csv-import-export", "hashed-backup-restore",
                "single-step-undo", "atomic-mutable-batch", "workspace-scoped",
            ],
        }

    @router.get("/commodities")
    def list_commodities(request: Request, include_usage: bool = Query(False, alias='includeUsage', description='Include read-only reference flags for safe deletion and registry visibility.')) -> dict[str, Any]:
        ledger = repo(request)
        usage = ledger.commodity_usage() if include_usage else None
        return {"data": [{**dump(item), **({'inUse': usage[item.code]} if usage is not None else {})}
                         for item in ledger.list_commodities()]}

    @router.get("/undo/latest")
    def latest_undo(request: Request) -> dict[str, Any]:
        return {"data": repo(request).latest_undo()}

    @router.post("/undo")
    def undo(payload: UndoRequest, request: Request) -> dict[str, Any]:
        try:
            result = repo(request).undo(payload.undo_token)
        except ValueError as error:
            raise HTTPException(409, detail={"code": "UNDO_CONFLICT", "message": str(error)}) from error
        if result is None:
            raise HTTPException(410, detail={
                "code": "UNDO_EXPIRED",
                "message": "Undo token is invalid, expired, consumed, or superseded.",
            })
        return result

    @router.post("/batch")
    def mutable_batch(payload: MutableBatchV2, request: Request) -> dict[str, Any]:
        try:
            return {"applied": repo(request).mutable_batch(payload), "undo": repo(request).latest_undo()}
        except Exception as error:
            raise translate(error) from error

    @router.post("/commodities", status_code=201)
    def create_commodity(item: Commodity, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).save_commodity(item, create=True))}
        except Exception as error:
            raise translate(error) from error

    @router.put("/commodities/{code}")
    def update_commodity(code: str, item: Commodity, request: Request) -> dict[str, Any]:
        if item.code != code.upper():
            raise HTTPException(422, detail="Commodity code cannot be changed.")
        try:
            return {"data": dump(repo(request).save_commodity(item, create=False))}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/commodities/{code}")
    def delete_commodity(code: str, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).delete_commodity(code))}
        except Exception as error:
            raise translate(error) from error

    @router.get("/accounts")
    def list_accounts(request: Request) -> dict[str, Any]:
        return {"data": [dump(item) for item in repo(request).list_accounts()]}

    @router.post("/accounts", status_code=201)
    def create_account(item: Account, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).save_account(item, create=True))}
        except Exception as error:
            raise translate(error) from error

    @router.put("/accounts/{account_id}")
    def update_account(account_id: str, item: Account, request: Request) -> dict[str, Any]:
        if item.id != account_id:
            raise HTTPException(422, detail="Account id cannot be changed.")
        try:
            return {"data": dump(repo(request).save_account(item, create=False))}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/accounts/{account_id}")
    def delete_account(account_id: str, request: Request) -> dict[str, Any]:
        try:
            return {"data": repo(request).delete_account(account_id, ledger_only=True)}
        except Exception as error:
            raise translate(error) from error

    @router.get("/price-quotes")
    def list_price_quotes(request: Request) -> dict[str, Any]:
        return {"data": [dump(item) for item in repo(request).list_price_quotes()]}

    @router.post("/price-quotes", status_code=201)
    def create_price_quote(item: PriceQuote, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).create_price_quote(item))}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/price-quotes/{quote_id}")
    def delete_price_quote(quote_id: str, request: Request) -> dict[str, Any]:
        if not repo(request).delete_price_quote(quote_id):
            raise HTTPException(404, detail="Price quote was not found.")
        return {"deleted": True, "id": quote_id}

    @router.get("/living-accounts")
    def list_living_accounts(request: Request) -> dict[str, Any]:
        return {"data": [dump(item) for item in repo(request).list_living_accounts()]}

    @router.post("/living-accounts", status_code=201)
    def create_living_account(item: LivingAccountV2, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).save_living_account(item, create=True))}
        except Exception as error:
            raise translate(error) from error

    @router.put("/living-accounts/{account_id}")
    def update_living_account(account_id: str, item: LivingAccountV2, request: Request) -> dict[str, Any]:
        if item.id != account_id:
            raise HTTPException(422, detail="Living account id cannot be changed.")
        try:
            return {"data": dump(repo(request).save_living_account(item, create=False))}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/living-accounts/{account_id}")
    def delete_living_account(account_id: str, request: Request, preserve_history: bool = Query(False, alias='preserveHistory', description='Refuse deletion when snapshots or a nonzero recorded balance exist; original undoable delete remains the default.')) -> dict[str, Any]:
        try:
            result = repo(request).delete_living_account(account_id, preserve_history=preserve_history)
        except Exception as error:
            raise translate(error) from error
        if result is None:
            raise HTTPException(404, detail={
                "code": "RESOURCE_NOT_FOUND", "message": "Living account was not found."
            })
        account, snapshot_count, undo = result
        workspace_id = getattr(request.state, "workspace_id", None)
        operation = {
            **undo,
            "operationId": str(uuid4()),
            "workspaceId": workspace_id,
            "operationType": "living-account.delete",
        }
        return {
            "data": dump(account),
            "deletedSnapshotCount": snapshot_count,
            "undo": operation,
        }

    @router.post("/living-accounts/{account_id}/record-balance")
    def record_living_balance(account_id: str, request: Request, balance: str = Body(embed=True)) -> dict[str, Any]:
        try:
            account, snapshot = repo(request).record_living_balance(account_id, balance)
            return {"data": dump(account), "snapshot": dump(snapshot)}
        except Exception as error:
            raise translate(error) from error

    @router.get("/living-snapshots")
    def list_living_snapshots(request: Request) -> dict[str, Any]:
        return {"data": [dump(item) for item in repo(request).list_living_snapshots()]}

    @router.get("/monthly-plans")
    def list_monthly_plans(request: Request) -> dict[str, Any]:
        return {"data": [dump(item) for item in repo(request).list_monthly_plans()]}

    @router.post("/monthly-plans", status_code=201)
    def create_monthly_plan(item: MonthlyPlanV2, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).save_monthly_plan(item, create=True))}
        except Exception as error:
            raise translate(error) from error

    @router.put("/monthly-plans/{plan_id}")
    def update_monthly_plan(plan_id: str, item: MonthlyPlanV2, request: Request) -> dict[str, Any]:
        if item.id != plan_id:
            raise HTTPException(422, detail="Monthly plan id cannot be changed.")
        try:
            return {"data": dump(repo(request).save_monthly_plan(item, create=False))}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/monthly-plans/{plan_id}")
    def delete_monthly_plan(plan_id: str, request: Request) -> dict[str, Any]:
        if not repo(request).delete_monthly_plan(plan_id):
            raise HTTPException(404, detail="Monthly plan was not found.")
        return {"deleted": True, "id": plan_id}

    @router.get("/journal-entry-drafts")
    def list_drafts(request: Request) -> dict[str, Any]:
        return {"data": repo(request).list_drafts()}

    @router.post("/journal-entry-drafts", status_code=201)
    def create_draft(item: JournalEntryDraft, request: Request) -> dict[str, Any]:
        try:
            return {"data": repo(request).create_draft(item)}
        except Exception as error:
            raise translate(error) from error

    @router.get("/journal-entry-drafts/{draft_id}")
    def get_draft(draft_id: str, request: Request) -> dict[str, Any]:
        item = repo(request).get_draft(draft_id)
        if item is None:
            raise HTTPException(404, detail="Draft was not found.")
        return {"data": item}

    @router.put("/journal-entry-drafts/{draft_id}")
    def update_draft(draft_id: str, item: JournalEntryDraft, request: Request) -> dict[str, Any]:
        try:
            return {"data": repo(request).update_draft(draft_id, item)}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/journal-entry-drafts/{draft_id}")
    def delete_draft(draft_id: str, request: Request) -> dict[str, Any]:
        if not repo(request).delete_draft(draft_id):
            raise HTTPException(404, detail="Draft was not found or is already posted.")
        return {"deleted": True, "id": draft_id}

    @router.post("/journal-entry-drafts/{draft_id}/validate")
    def validate_draft(draft_id: str, request: Request) -> dict[str, Any]:
        stored = repo(request).get_draft(draft_id)
        if stored is None:
            raise HTTPException(404, detail="Draft was not found.")
        item = JournalEntryDraft.model_validate(stored["draft"])
        completed, issues = repo(request).validate_draft(item)
        return {
            "valid": completed is not None,
            "preview": dump(completed) if completed else None,
            "issues": [dump(issue) for issue in issues],
        }

    @router.post("/journal-entry-drafts/{draft_id}/post")
    def post_draft(draft_id: str, request: Request) -> dict[str, Any]:
        try:
            result = repo(request).post_draft(draft_id)
        except Exception as error:
            raise translate(error) from error
        if not result["posted"]:
            raise HTTPException(422, detail={"code": "DRAFT_INVALID", "issues": result["issues"]})
        return result

    @router.get("/journal-entries")
    def list_entries(request: Request) -> dict[str, Any]:
        return {"data": repo(request).list_entries()}

    @router.get("/journal-entries/{entry_id}")
    def get_entry(entry_id: str, request: Request) -> dict[str, Any]:
        item = repo(request).get_entry(entry_id)
        if item is None:
            raise HTTPException(404, detail="Entry was not found.")
        return {"data": item}

    @router.post("/journal-entries/{entry_id}/reverse", status_code=201)
    def reverse_entry(entry_id: str, request: Request) -> dict[str, Any]:
        try:
            return {"data": repo(request).reverse_entry(entry_id)}
        except Exception as error:
            raise translate(error) from error

    @router.get("/recurring-entry-rules")
    def list_recurring_rules(request: Request) -> dict[str, Any]:
        return {"data": [dump(item) for item in repo(request).list_recurring_rules()]}

    @router.post("/recurring-entry-rules", status_code=201)
    def create_recurring_rule(item: RecurringEntryRule, request: Request) -> dict[str, Any]:
        try:
            return {"data": dump(repo(request).save_recurring_rule(item, create=True))}
        except Exception as error:
            raise translate(error) from error

    @router.put("/recurring-entry-rules/{rule_id}")
    def update_recurring_rule(rule_id: str, item: RecurringEntryRule, request: Request) -> dict[str, Any]:
        if item.id != rule_id:
            raise HTTPException(422, detail="Recurring rule id cannot be changed.")
        try:
            return {"data": dump(repo(request).save_recurring_rule(item, create=False))}
        except Exception as error:
            raise translate(error) from error

    @router.delete("/recurring-entry-rules/{rule_id}")
    def delete_recurring_rule(rule_id: str, request: Request) -> dict[str, Any]:
        if not repo(request).delete_recurring_rule(rule_id):
            raise HTTPException(404, detail="Recurring rule was not found.")
        return {"deleted": True, "id": rule_id}

    @router.post("/recurring-entry-rules/generate-due")
    def generate_due(request: Request, as_of: date = Body(embed=True, alias="asOf")) -> dict[str, Any]:
        return {"generatedDraftIds": repo(request).generate_due_drafts(as_of), "period": as_of.strftime("%Y-%m")}

    @router.post("/import/accounting-rows/validate")
    def accounting_preview(payload: AccountingRowsRequest, request: Request) -> dict[str, Any]:
        try:
            drafts = balanced_drafts(payload)
            for draft in drafts:
                completed, issues = repo(request).validate_draft(draft)
                if completed is None or any(issue.severity == "error" for issue in issues):
                    raise ValueError("Mapped drafts failed FC financial validation. No drafts were imported.")
            return {"drafts": [dump(draft) for draft in drafts], "readOnly": True}
        except (ValueError, ValidationError) as error:
            raise translate(error) from error

    @router.post("/import/drafts", status_code=201)
    def import_drafts(payload: DraftImportRequest, request: Request) -> dict[str, Any]:
        try:
            result = repo(request).import_drafts(payload)
        except Exception as error:
            raise translate(error) from error
        if result["imported"] == 0:
            raise HTTPException(422, detail={"code": "IMPORT_INVALID", **result})
        return result

    @router.post("/import/drafts.csv", status_code=201)
    async def import_drafts_csv(request: Request) -> dict[str, Any]:
        grouped: dict[str, dict[str, Any]] = {}
        try:
            raw = (await request.body()).decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(raw), strict=True)
            fields = reader.fieldnames or []
            required = {"entryId", "date", "description", "balancingCommodityCode", "postingId", "accountId", "side", "units", "commodityCode"}
            if len(fields) != len(set(fields)) or not required.issubset(fields):
                raise ValueError("CSV requires unique FC posting headers and all required fields.")
            rows = list(reader)
            for line, row in enumerate(rows, start=2):
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"CSV row {line} does not match the header width.")
                entry_id = (row.get("entryId") or "").strip()
                if not entry_id:
                    raise ValueError(f"CSV row {line} is missing entryId.")
                draft = grouped.setdefault(entry_id, {
                    "id": entry_id,
                    "date": row.get("date", ""),
                    "description": row.get("description", ""),
                    "payee": row.get("payee", ""),
                    "source": row.get("source", "csv"),
                    "reference": row.get("reference", ""),
                    "tags": [tag.strip() for tag in row.get("tags", "").split("|") if tag.strip()],
                    "balancingCommodityCode": row.get("balancingCommodityCode", ""),
                    "postings": [],
                })
                posting: dict[str, Any] = {
                    "id": row.get("postingId", ""),
                    "accountId": row.get("accountId", ""),
                    "side": row.get("side", ""),
                    "units": row.get("units", ""),
                    "commodityCode": row.get("commodityCode", ""),
                    "memo": row.get("memo", ""),
                    "cashFlowCategory": row.get("cashFlowCategory", "other") or "other",
                }
                for csv_key, contract_key in (("valuationRate", "valuationRate"), ("rateType", "rateType"), ("lotAction", "lotAction"), ("lotId", "lotId")):
                    if row.get(csv_key):
                        posting[contract_key] = row[csv_key]
                if row.get("lotAllocationsJson"):
                    posting["lotAllocations"] = json.loads(row["lotAllocationsJson"])
                draft["postings"].append(posting)
            payload = DraftImportRequest(drafts=[JournalEntryDraft.model_validate(item) for item in grouped.values()])
            result = repo(request).import_drafts(payload)
        except (UnicodeDecodeError, csv.Error) as error:
            raise HTTPException(422, detail={"code": "INVALID_CSV", "message": "CSV must be valid UTF-8 with well-formed quoted fields."}) from error
        except Exception as error:
            raise translate(error) from error
        if result["imported"] == 0:
            raise HTTPException(422, detail={"code": "IMPORT_INVALID", **result})
        return result

    @router.get("/export")
    def export_bundle(request: Request) -> dict[str, Any]:
        return {"data": repo(request).export_bundle()}

    @router.get("/backup")
    def create_backup(request: Request) -> dict[str, Any]:
        try:
            return {"data": repo(request).create_backup()}
        except ValueError as error:
            raise HTTPException(409, detail={'code': 'FULL_VAULT_BACKUP_REQUIRED', 'message': str(error)}) from error

    @router.post("/backup/restore", status_code=201, openapi_extra={'x-fc-owner-required-backup-formats': [3, 4, 5]})
    def restore_backup(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        payload = unwrap_backup(payload)
        # The legacy consumer endpoint must not bypass the full-Vault owner gate.
        if payload.get('formatVersion') in (3, 4, 5) and not getattr(getattr(request.state, 'actor', None), 'is_admin', False):
            raise HTTPException(403, detail={'code': 'TOKEN_SCOPE_DENIED', 'message': 'Full Vault restore requires an owner session.'})
        try:
            return {"restored": repo(request).restore_backup(payload)}
        except Exception as error:
            raise translate(error) from error

    @router.get("/export/journal-entries.csv")
    def export_entries_csv(request: Request) -> Response:
        output = io.StringIO(newline="")
        fields = [
            "entryId", "date", "description", "postingId", "accountId", "side", "units",
            "commodityCode", "valuationRate", "valuationAmount", "rateType", "cashFlowCategory",
            "balancingCommodityCode", "payee", "source", "reference", "tags", "memo",
        ]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for entry in repo(request).list_entries():
            for posting in entry["postings"]:
                writer.writerow({
                    "entryId": entry["id"], "date": entry["date"], "description": entry["description"],
                    "postingId": posting["id"], "accountId": posting["accountId"], "side": posting["side"],
                    "units": posting["units"], "commodityCode": posting["commodityCode"],
                    "valuationRate": posting["valuationRate"], "valuationAmount": posting["valuationAmount"],
                    "rateType": posting["rateType"], "cashFlowCategory": posting["cashFlowCategory"],
                    "balancingCommodityCode": entry["balancingCommodityCode"],
                    "payee": entry.get("payee", ""), "source": entry.get("source", ""),
                    "reference": entry.get("reference", ""), "tags": "|".join(entry.get("tags", [])),
                    "memo": posting.get("memo", ""),
                })
        return Response(
            "\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=journal-entries-v2.csv"},
        )

    @router.get("/holdings")
    def holdings(request: Request) -> dict[str, Any]:
        return {"data": repo(request).holdings(), "readOnly": True}

    @router.get("/holdings/{holding_id}")
    def get_holding(holding_id: str, request: Request) -> dict[str, Any]:
        item = repo(request).get_holding(holding_id)
        if item is None:
            raise HTTPException(404, detail={
                "code": "RESOURCE_NOT_FOUND", "message": "Holding was not found."
            })
        return {"data": item, "readOnly": True}

    @router.get("/t-accounts")
    def t_accounts(request: Request) -> dict[str, Any]:
        return {"data": repo(request).account_flows()}

    if prefix.startswith("/api/v3/workspaces/"):
        @router.get("/t-accounts/{account_id}/postings")
        def t_account_postings(
            account_id: str, request: Request, commodity_code: str = Query(alias="commodityCode", min_length=1),
            offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=200),
        ) -> dict[str, Any]:
            try:
                return repo(request).account_postings(account_id, commodity_code, offset, limit)
            except LookupError as error:
                raise translate(error) from error

    @router.get("/dashboard")
    def dashboard(request: Request) -> dict[str, Any]:
        return {"data": repo(request).dashboard()}

    @router.get("/financial-statements")
    def statements(request: Request) -> dict[str, Any]:
        return {"data": repo(request).financial_statements()}

    @router.get("/cash-flow")
    def cash_flow(request: Request) -> dict[str, Any]:
        return {"data": repo(request).cash_flow()}

    @router.get('/reports/economic-evidence')
    def economic_evidence_report(request: Request, as_of: str = Query(alias='asOf'), through: str = Query()):
        try:
            return {'data': repo(request).economic_evidence(as_of, through), 'readOnly': True}
        except ValueError as error:
            raise translate(error) from error

    @router.get('/debt-repayment-balance')
    def debt_repayment_balance(request: Request, account_id: str = Query(alias='accountId'), currency: str = Query(), as_of: str = Query(alias='asOf')):
        try:
            return {'data': DebtRepayments(repo(request)).quote(account_id, currency, as_of), 'readOnly': True}
        except Exception as error:
            raise translate(error) from error

    @router.get('/debt-repayment-arrangements')
    def debt_repayment_arrangements(request: Request):
        try:
            return {'data': DebtRepayments(repo(request)).list()}
        except Exception as error:
            raise translate(error) from error

    @router.post('/debt-repayment-arrangements', status_code=201)
    def create_debt_repayment(request: Request, payload: DebtRepaymentRequest):
        try:
            return {'data': DebtRepayments(repo(request)).create(payload)}
        except Exception as error:
            raise translate(error) from error

    @router.get('/debt-repayment-arrangements/{arrangement_id}')
    def get_debt_repayment(arrangement_id: str, request: Request):
        try:
            value = next((item for item in DebtRepayments(repo(request)).list() if item['id'] == arrangement_id), None)
            if value is None:
                raise LookupError('Debt arrangement was not found.')
            return {'data': value}
        except Exception as error:
            raise translate(error) from error

    @router.post('/debt-repayment-arrangements/{arrangement_id}/confirm')
    def confirm_debt_repayment(arrangement_id: str, request: Request, payload: DebtRepaymentConfirmation):
        try:
            return {'data': DebtRepayments(repo(request)).confirm(arrangement_id, payload)}
        except Exception as error:
            raise translate(error) from error

    @router.get("/reports/monthly-review")
    def monthly_review_report(month: str, request: Request) -> dict[str, Any]:
        try:
            return {"data": repo(request).monthly_review(month), "readOnly": True}
        except ValueError as error:
            raise translate(error) from error

    @router.get('/reports/month-to-date')
    def month_to_date_report(request: Request, as_of: str = Query(alias='asOf')) -> dict[str, Any]:
        try:
            return {'data': repo(request).month_to_date_review(as_of), 'readOnly': True}
        except ValueError as error:
            raise translate(error) from error

    @router.get("/reconciliation")
    def reconciliation(request: Request) -> dict[str, Any]:
        return {"data": repo(request).reconciliation()}

    @router.get("/world")
    def world(request: Request) -> dict[str, Any]:
        return {"data": repo(request).world()}

    @router.post("/demo/load-synthetic", status_code=201)
    def load_synthetic(request: Request, profile: Literal['economic-evidence'] | None = None, as_of: str | None = Query(default=None, alias='asOf')) -> dict[str, Any]:
        workspace = getattr(request.state, "workspace", None)
        if workspace is not None and workspace["kind"] != "sandbox":
            raise HTTPException(403, detail="Synthetic data can only be loaded into a sandbox workspace.")
        ledger = repo(request)
        if profile is not None:
            if as_of is None:
                raise HTTPException(422, detail='Select an explicit asOf date for the synthetic profile.')
            from finance_core.synthetic_economics import load_economic_demo
            try:
                return load_economic_demo(ledger, as_of)
            except ValueError as error:
                if 'empty financial Vault' in str(error):
                    raise HTTPException(409, detail='Synthetic profiles require an entirely empty sandbox Vault.') from error
                raise translate(error) from error
        if as_of is not None:
            raise HTTPException(422, detail='asOf requires the explicit economic-evidence profile.')
        if ledger.list_commodities() or ledger.list_accounts():
            raise HTTPException(409, detail="Synthetic demo data can only be loaded into an empty v2 ledger.")
        try:
            commodities = [
                Commodity(code="CNY", kind="currency", scale=2, name="Chinese Yuan"),
                Commodity(code="DEMO", kind="security", scale=4, name="Synthetic Fund"),
            ]
            accounts = [
                Account(id="cash", code="1001", name="Synthetic Cash", type="asset", subtype="cash", allowedCommodityCodes=["CNY"]),
                Account(id="investment", code="1101", name="Synthetic Investment", type="asset", subtype="investment", allowedCommodityCodes=["DEMO"]),
                Account(id="capital", code="3001", name="Synthetic Opening Capital", type="equity", allowedCommodityCodes=["CNY"]),
                Account(id="gain", code="4001", name="Synthetic Investment Gain", type="income", subtype="realized-gain", allowedCommodityCodes=["CNY"]),
                Account(id="expense", code="6001", name="Synthetic Expense", type="expense", allowedCommodityCodes=["CNY"]),
            ]
            draft = JournalEntryDraft.model_validate({
                "id": "demo-opening",
                "date": date.today().isoformat(),
                "description": "Synthetic opening balance",
                "balancingCommodityCode": "CNY",
                "postings": [
                    {"id": "demo-opening-p1", "accountId": "cash", "side": "debit", "units": "10000", "commodityCode": "CNY", "cashFlowCategory": "financing"},
                    {"id": "demo-opening-p2", "accountId": "capital", "side": "credit", "units": "10000", "commodityCode": "CNY", "cashFlowCategory": "financing"},
                ],
            })
            ledger.mutable_batch(MutableBatchV2(commodities=commodities, accounts=accounts, drafts=[draft]))
        except Exception as error:
            raise translate(error) from error
        return {"loaded": True, "draftId": "demo-opening"}

    return router
