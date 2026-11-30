"""Wire contracts for FC's non-accounting portfolio evidence exchange."""
from datetime import date
from hashlib import sha256
import json
from typing import Annotated, Literal

from pydantic import Field

from finance_core.contracts_v3 import ContractModel, Holding, ReaderCoverage

SUMMARY_CONTRACT = 'pl-nonaccounting-review-summary-v1'
MAX_SUMMARY_BYTES = 8192
MAX_REVIEW_BYTES = 64 * 1024
Hash = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
Day = Annotated[str, Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]
AccountId = Annotated[str, Field(min_length=1, max_length=128)]
Count = Annotated[int, Field(strict=True, ge=0, le=12)]


class ReviewCounts(ContractModel):
    pending: Count
    missing: Count
    needs_evidence: Count = Field(alias='needs-evidence')
    reconciled: Count


class ReviewSummary(ContractModel):
    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)]
    contract: Literal['pl-nonaccounting-review-summary-v1']
    recipient: Literal['Finance Core']
    pl_target_version: Literal['0.6.0']
    vault: Annotated[str, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')]
    plan_sha256: Hash
    protocol_sha256: Hash
    reconciliation_sha256: Hash
    as_of: Day
    checkpoints: Annotated[int, Field(strict=True, ge=1, le=12)]
    counts: ReviewCounts
    deposit_divergences: Count
    fc_gap_checkpoints: Count
    unresolved_fc_gap_checkpoints: Count
    limits: tuple[Literal['non-accounting'], Literal['no-pnl'], Literal['no-holdings'],
                  Literal['human-attestations'], Literal['no-orders']]


class ReviewApproval(ContractModel):
    summary: Annotated[str, Field(min_length=1, max_length=MAX_SUMMARY_BYTES)]
    approved_sha256: Hash = Field(alias='approvedSha256')
    from_date: Day = Field(alias='fromDate')
    holding_ids: list[AccountId] = Field(alias='holdingAccountIds', min_length=1, max_length=50)
    realized_ids: list[AccountId] = Field(alias='realizedAccountIds', max_length=50)


class DeliveryAuthorization(ContractModel):
    token_id: str = Field(alias='tokenId')
    token: str
    expires_at: str = Field(alias='expiresAt')
    request_sha256: Hash = Field(alias='requestSha256')
    plan_sha256: Hash = Field(alias='planSha256')


class ReviewApprovalResponse(ContractModel):
    workspace_id: str = Field(alias='workspaceId')
    data: DeliveryAuthorization
    display_once: Literal[True] = Field(alias='displayOnce')


class Receipt(ContractModel):
    id: Hash
    contract: Literal['pl-nonaccounting-review-summary-v1']
    request_sha256: Hash = Field(alias='requestSha256')
    plan_sha256: Hash = Field(alias='planSha256')
    protocol_sha256: Hash = Field(alias='protocolSha256')
    reconciliation_sha256: Hash = Field(alias='reconciliationSha256')
    as_of: Day = Field(alias='asOf')
    approved_at: str = Field(alias='approvedAt')
    received_at: str = Field(alias='receivedAt')


class ReceiptResponse(ContractModel):
    workspace_id: str = Field(alias='workspaceId')
    data: Receipt


class CurrencyOutcome(ContractModel):
    currency: str
    missing_price_count: int = Field(alias='missingPriceCount')
    unattributed_disposal_count: int = Field(alias='unattributedDisposalCount')
    unrealized_pnl: str | None = Field(alias='unrealizedPnL')
    realized_pnl: str | None = Field(alias='realizedPnL')


class PortfolioOutcome(ContractModel):
    from_date: Day = Field(alias='fromDate')
    as_of: Day = Field(alias='asOf')
    holding_ids: list[AccountId] = Field(alias='holdingAccountIds')
    realized_ids: list[AccountId] = Field(alias='realizedAccountIds')
    valuation_basis: Literal['latest-recorded-same-currency-quote-through-as-of'] = Field(alias='valuationBasis')
    holdings: list[Holding]
    currencies: list[CurrencyOutcome]
    external_completeness: Literal['unknown'] = Field(alias='externalCompleteness')


class ReviewEvidence(ContractModel):
    receipt: Receipt
    summary: ReviewSummary
    outcome: PortfolioOutcome


class PortfolioReaderItem(ContractModel):
    schema_version: Literal[1] = Field(alias='schemaVersion')
    item_id: str = Field(alias='itemId')
    label: str
    kind: Literal['portfolio-review']
    segment: Literal['investment']
    revision: Hash
    content: ReviewEvidence
    coverage: ReaderCoverage


class PortfolioReaderResponse(ContractModel):
    workspace_id: str = Field(alias='workspaceId')
    data: PortfolioReaderItem
    read_only: Literal[True] = Field(alias='readOnly')


def canonical(value, *, summary=False):
    settings = {'indent': 2} if summary else {'separators': (',', ':')}
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, **settings)
    return (text + ('\n' if summary else '')).encode('utf-8')


def unique_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON fields are not permitted.')
            result[key] = value
        return result
    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique)


def validate_summary(raw: bytes, digest: str, workspace_id: str) -> dict:
    if len(raw) > MAX_SUMMARY_BYTES or sha256(raw).hexdigest() != digest:
        raise ValueError('The received bytes differ from the approved summary.')
    parsed = ReviewSummary.model_validate_json(raw)
    data = parsed.model_dump(by_alias=True, mode='json')
    # Rebuilding the allowlisted object also rejects duplicate fields and alternate spellings.
    if data['vault'] != workspace_id or canonical(data, summary=True) != raw:
        raise ValueError('The summary must use exact canonical bytes for this Vault.')
    date.fromisoformat(data['as_of'])
    counts = parsed.counts
    observed = counts.needs_evidence + counts.reconciled
    if (data['checkpoints'] != counts.pending + counts.missing + observed
            or parsed.deposit_divergences > observed
            or not parsed.unresolved_fc_gap_checkpoints <= parsed.fc_gap_checkpoints <= observed):
        raise ValueError('The summary counts do not reconcile.')
    return data
