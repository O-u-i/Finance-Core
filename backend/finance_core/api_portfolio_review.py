"""Owner-approved delivery and independent reads of non-accounting receipts."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Header, Path, Request, Response
from starlette.concurrency import run_in_threadpool

from finance_core.api_v3 import authenticate, authorize_workspace, ledger_context, registry, require_admin
from finance_core.contracts_v3 import BEARER_OR_SESSION_SECURITY, ErrorResponse, SESSION_SECURITY, STANDARD_ERROR_RESPONSES
from finance_core.portfolio_review import validate_accounts
from finance_core.portfolio_review_contract import (
    MAX_SUMMARY_BYTES, ReceiptResponse, ReviewApproval, ReviewApprovalResponse, unique_json, validate_summary,
)
from finance_core.portfolio_review_store import accept, approve, read_receipt
from finance_core.registry import Actor, REVIEW_SCOPE

HASH_PATTERN = r'^[a-f0-9]{64}$'


def error(status, code, message):
    return HTTPException(status, detail={'code': code, 'message': message}, headers={'Cache-Control': 'no-store'})


async def json_body(request, limit):
    if request.headers.get('content-type', '').partition(';')[0].strip().lower() != 'application/json':
        raise error(415, 'JSON_REQUIRED', 'Use a UTF-8 JSON request.')
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise error(413, 'REVIEW_TOO_LARGE', 'The review request exceeds the byte limit.')
        body.extend(chunk)
    return bytes(body)


def require_delivery(actor):
    if actor.is_admin or actor.scopes != {REVIEW_SCOPE}:
        raise error(403, 'TOKEN_SCOPE_DENIED', 'Use a dedicated portfolio review delivery token.')


def scope_of(approval, summary):
    first, last = date.fromisoformat(approval.from_date), date.fromisoformat(summary['as_of'])
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if not 0 <= (last - first).days <= 366 or last > today:
        raise ValueError('The inclusive window must span at most 367 dates and end on a nonfuture as-of date.')
    ids = approval.holding_ids + approval.realized_ids
    if len(set(ids)) != len(ids) or any(value != value.strip() or '\0' in value for value in ids):
        raise ValueError('Select distinct account IDs.')
    return {'from_date': approval.from_date, 'as_of': summary['as_of'],
            'holding_ids': sorted(approval.holding_ids), 'realized_ids': sorted(approval.realized_ids)}


def create_portfolio_review_router():
    router = APIRouter(prefix='/api/v3/workspaces/{workspace_id}/portfolio-reviews', tags=['Portfolio reviews'],
                       responses=STANDARD_ERROR_RESPONSES)
    media_errors = {413: {'model': ErrorResponse, 'description': 'The request exceeds the byte limit.'},
                    415: {'model': ErrorResponse, 'description': 'The request is not JSON.'}}
    delivery_security = {'security': [{'BearerAccessToken': []}], 'x-fc-required-scope': REVIEW_SCOPE}

    @router.post('/approvals', status_code=201, response_model=ReviewApprovalResponse, responses=media_errors,
                 openapi_extra={'security': SESSION_SECURITY, 'x-fc-required-actor': 'owner-session',
                                'requestBody': {'required': True, 'content': {'application/json': {
                                    'schema': ReviewApproval.model_json_schema(by_alias=True)}}}})
    async def approve_review(workspace_id: str, request: Request, response: Response, actor: Actor = Depends(require_admin)):
        store = registry(request)
        authorize_workspace(store, workspace_id, actor, write=True)
        body = await json_body(request, 48 * 1024)
        try:
            approval = ReviewApproval.model_validate(unique_json(body))
            summary = validate_summary(approval.summary.encode('utf-8'), approval.approved_sha256, workspace_id)
            scope = scope_of(approval, summary)
        except (ValueError, RecursionError):
            raise error(422, 'INVALID_REVIEW_APPROVAL', 'Review the exact summary, dates and account selection.') from None
        async with ledger_context(store, workspace_id, actor, write=True) as (_, handle):
            request.state.workspace_id = workspace_id
            try:
                await run_in_threadpool(validate_accounts, handle.repository, scope['holding_ids'], scope['realized_ids'])
            except ValueError:
                raise error(422, 'INVALID_PORTFOLIO_ACCOUNTS', 'Select holding asset accounts and realized P&L income or expense accounts.') from None
            try:
                result = await run_in_threadpool(approve, store, workspace_id, summary, approval.approved_sha256, scope)
            except ValueError:
                raise error(409, 'PORTFOLIO_SCOPE_CONFLICT', 'An existing receipt binds this summary to another account selection.') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'workspaceId': workspace_id, 'data': result, 'displayOnce': True}

    @router.post('', response_model=ReceiptResponse, responses=media_errors,
                 openapi_extra={**delivery_security, 'requestBody': {'required': True, 'content': {
                     'application/json': {'schema': {'$ref': '#/components/schemas/ReviewSummary'},
                                          'description': 'Exact UTF-8/LF summary bytes bound to the owner approval.'}}}})
    async def deliver_review(workspace_id: str, request: Request, response: Response,
                             approved_sha256: Annotated[str, Header(alias='X-FC-Approved-SHA256', pattern=HASH_PATTERN)],
                             actor: Actor = Depends(authenticate)):
        require_delivery(actor)
        store = registry(request)
        authorize_workspace(store, workspace_id, actor, write=True, scope=REVIEW_SCOPE)
        raw = await json_body(request, MAX_SUMMARY_BYTES)
        try:
            summary = validate_summary(raw, approved_sha256, workspace_id)
        except (ValueError, RecursionError):
            raise error(422, 'INVALID_REVIEW_SUMMARY', 'Send the exact approved JSON bytes for this Vault.') from None
        async with store.vaults.lock_for(workspace_id):
            authorize_workspace(store, workspace_id, actor, write=True, scope=REVIEW_SCOPE)
            request.state.workspace_id = workspace_id
            try:
                result = await run_in_threadpool(accept, store, workspace_id, actor.actor_id, approved_sha256, summary)
            except PermissionError:
                raise error(403, 'REVIEW_APPROVAL_REQUIRED', 'An active owner approval for these exact bytes is required.') from None
            except ValueError:
                raise error(409, 'PORTFOLIO_SCOPE_CONFLICT', 'An existing receipt binds this summary to another account selection.') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'workspaceId': workspace_id, 'data': result}

    @router.get('/{receipt_id}', response_model=ReceiptResponse,
                openapi_extra={'security': BEARER_OR_SESSION_SECURITY, 'x-fc-required-scope': REVIEW_SCOPE})
    async def get_review_receipt(workspace_id: str, receipt_id: Annotated[str, Path(pattern=HASH_PATTERN)],
                                 request: Request, response: Response, actor: Actor = Depends(authenticate)):
        if not actor.is_admin:
            require_delivery(actor)
        store = registry(request)
        async with store.vaults.lock_for(workspace_id):
            authorize_workspace(store, workspace_id, actor, write=False, scope=REVIEW_SCOPE)
            request.state.workspace_id = workspace_id
            try:
                record, _, _ = await run_in_threadpool(
                    read_receipt, store, workspace_id, receipt_id, delivery_token=None if actor.is_admin else actor.actor_id,
                )
            except (LookupError, PermissionError):
                raise error(404, 'RESOURCE_NOT_FOUND', 'Portfolio review receipt was not found.') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'workspaceId': workspace_id, 'data': record}

    return router
