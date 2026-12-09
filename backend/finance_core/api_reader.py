"""Explicit financial reader contract; owner endpoints remain owner-only."""
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from finance_core.api_v3 import registry, workspace_context
from finance_core.contracts_v3 import (
    BEARER_OR_SESSION_SECURITY, STANDARD_ERROR_RESPONSES, PublishedLivingBalanceResponse,
    ReaderCatalogResponse, ReaderItemResponse,
)
from finance_core.models_personal import ObservedDate
from finance_core.reader_reports import catalog, item_evidence, published_living_balance
from finance_core.portfolio_review import portfolio_outcome
from finance_core.portfolio_review_contract import MAX_REVIEW_BYTES, PortfolioReaderResponse, canonical
from finance_core.portfolio_review_store import ITEM_PREFIX, read_receipt, review_item, review_items


def portfolio_item(request, receipt_id):
    actor = request.state.actor
    store = registry(request)
    workspace_id = request.state.workspace_id
    item_id = ITEM_PREFIX + receipt_id
    grant = actor.read_grant
    if not actor.is_admin and (not grant or grant['mode'] != 'selected' or item_id not in grant['itemIds']):
        raise PermissionError('Select this portfolio review in an explicit read grant.')
    record, summary, scope = read_receipt(store, workspace_id, receipt_id)
    request.state.database.execute('SAVEPOINT portfolio_reader')
    try:
        result = portfolio_outcome(request.state.ledger_repository, **scope)
    finally:
        request.state.database.execute('RELEASE portfolio_reader')
    item = review_item(receipt_id, record['asOf'])
    evidence = {'schemaVersion': 1, 'itemId': item_id, 'label': item['label'], 'kind': item['kind'],
                'segment': item['segment'], 'content': {'receipt': record, 'summary': summary, 'outcome': result},
                'coverage': {'selectionOnly': True, 'externalCompleteness': 'unknown', 'financialAdviceReady': False}}
    raw = canonical(evidence)
    if len(raw) > MAX_REVIEW_BYTES - 1024:
        raise ValueError('The selected review exceeds the whole-evidence limit.')
    if not actor.is_admin and not store.token_is_active(actor.actor_id):
        raise PermissionError('The financial read grant is no longer active.')
    return {**evidence, 'revision': sha256(raw).hexdigest()}


def create_reader_router():
    router = APIRouter(prefix='/api/v3/workspaces/{workspace_id}', dependencies=[Depends(workspace_context, scope='function')],
                       responses=STANDARD_ERROR_RESPONSES)
    extra = {'security': BEARER_OR_SESSION_SECURITY, 'x-fc-required-scope': 'ledger:read', 'x-fc-required-grant': 'financial-read-grant'}

    @router.get('/reader/catalog', response_model=ReaderCatalogResponse, openapi_extra=extra)
    def reader_catalog(request: Request):
        actor = request.state.actor
        if not actor.is_admin and actor.read_grant is None:
            raise HTTPException(403, detail={'code': 'TOKEN_SCOPE_DENIED', 'message': 'Create an explicit financial read grant in Settings.'})
        try:
            reviews = review_items(registry(request), request.state.workspace_id, actor.read_grant)
            value = catalog(request.state.database, actor.read_grant or {'mode': 'all', 'itemIds': []}, reviews=reviews)
        except ValueError as error:
            raise HTTPException(409, detail={'code': 'READER_SETUP_REQUIRED', 'message': 'Financial reader setup or display capacity requires review.'}) from error
        return {'workspaceId': request.state.workspace_id, 'data': value, 'readOnly': True}

    @router.get('/reader/items/{item_id}', response_model=ReaderItemResponse, openapi_extra=extra)
    def reader_item(item_id: str, request: Request):
        actor = request.state.actor
        if not actor.is_admin and actor.read_grant is None:
            raise HTTPException(403, detail={'code': 'TOKEN_SCOPE_DENIED', 'message': 'An explicit financial read grant is required.'})
        try:
            value = item_evidence(request.state.ledger_repository, actor.read_grant or {'mode': 'all', 'itemIds': []}, item_id)
        except PermissionError as error:
            raise HTTPException(403, detail={'code': 'TOKEN_SCOPE_DENIED', 'message': str(error)}) from error
        except ValueError as error:
            raise HTTPException(409, detail={'code': 'READER_SETUP_REQUIRED', 'message': 'Financial reader data requires review.'}) from error
        return {'workspaceId': request.state.workspace_id, 'data': value, 'readOnly': True}

    @router.get('/reader/published-living-balances/{item_id}', response_model=PublishedLivingBalanceResponse,
                openapi_extra={**extra, 'x-fc-required-grant': 'selected-living-account'})
    def reader_published_living_balance(
        item_id: Annotated[str, Path(pattern=r'^account:[a-f0-9]{32}$')],
        observed_date: Annotated[ObservedDate, Query(alias='observedDate', pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')],
        request: Request, response: Response,
    ):
        actor = request.state.actor
        grant = actor.read_grant
        try:
            if not actor.is_admin and (not grant or grant['mode'] != 'selected' or item_id not in grant['itemIds']):
                raise PermissionError()
            value = published_living_balance(request.state.database, item_id, observed_date)
            if not actor.is_admin and not registry(request).token_is_active(actor.actor_id):
                raise PermissionError()
        except PermissionError:
            raise HTTPException(403, detail={'code': 'TOKEN_SCOPE_DENIED', 'message': 'An active explicit Living account grant is required.'}) from None
        except LookupError:
            raise HTTPException(404, detail={'code': 'RESOURCE_NOT_FOUND', 'message': 'No published Living balance for this account and date.'}) from None
        except ValueError:
            raise HTTPException(409, detail={'code': 'READER_SETUP_REQUIRED', 'message': 'The selected published balance requires schema 4 and consistent data.'}) from None
        response.headers['Cache-Control'] = 'no-store'
        return {'workspaceId': request.state.workspace_id, 'data': value, 'readOnly': True}

    @router.get('/reader/portfolio-reviews/{receipt_id}', response_model=PortfolioReaderResponse,
                openapi_extra={**extra, 'x-fc-required-grant': 'selected-portfolio-review'})
    def reader_portfolio_review(receipt_id: Annotated[str, Path(pattern=r'^[a-f0-9]{64}$')],
                                request: Request, response: Response):
        try:
            value = portfolio_item(request, receipt_id)
        except LookupError:
            raise HTTPException(404, detail={'code': 'RESOURCE_NOT_FOUND', 'message': 'Portfolio review was not found.'}) from None
        except PermissionError:
            raise HTTPException(403, detail={'code': 'TOKEN_SCOPE_DENIED', 'message': 'An active selected portfolio review grant is required.'}) from None
        except (ValueError, ArithmeticError):
            raise HTTPException(409, detail={'code': 'READER_SETUP_REQUIRED', 'message': 'The selected portfolio evidence requires review.'}) from None
        response.headers['Cache-Control'] = 'no-store'
        return {'workspaceId': request.state.workspace_id, 'data': value, 'readOnly': True}

    return router
