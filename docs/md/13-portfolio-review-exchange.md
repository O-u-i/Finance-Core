# Portfolio review exchange

Finance Core API 3.12.0 introduced a bounded Portfolio-Lab (PL) review summary through a separate metadata workflow; API 3.13.0 retains that contract. FC calculates holdings and P&L from its own recorded lots, postings and quotes.

## Approve, deliver and verify

All paths below are relative to `/api/v3/workspaces/{workspace_id}`.

| Operation | Authorization and result |
| --- | --- |
| `POST /portfolio-reviews/approvals` | The owner session sends the exact summary as a UTF-8 string in `summary`, its `approvedSha256`, the inclusive `fromDate`, `holdingAccountIds` and `realizedAccountIds`. FC verifies the summary and account types, then returns a token once. The summary's `as_of` ends the window. |
| `POST /portfolio-reviews` | Use the owner-issued `portfolio-review:deliver` token. Send the original staged JSON bytes with `Content-Type: application/json` and `X-FC-Approved-SHA256`. FC verifies the exact bytes and the approved Vault and plan. Equal bytes within the same approved scope return the existing receipt, including on concurrent retries. |
| `GET /portfolio-reviews/{receipt_id}` | The delivery token reads the receipt for its approved summary. The owner can read it independently after token expiry or revocation. The receipt contains the Vault, contract, request, plan, protocol and reconciliation hashes, and approval and receipt times. |

The dedicated token is valid for 30 minutes. Revoke it under **Settings → Issued access**. Approval and receipt records live in the FC registry and are separate from Vault ledger backups. The summary carries dates, hashes and checkpoint counts. Its schema excludes personal financial amounts, holdings, orders and free-form observations.

## Read outcomes from approved accounts

Create a separate connection in **Settings → Read-only connections → Selected items** and select the received portfolio review. The catalog lists it by date and receipt ID prefix. `GET /reader/portfolio-reviews/{receipt_id}` returns the whole evidence to that selected grant. Broad grants omit it.

- Holdings use posted lot movements at the approved cutoff and the last same-currency quote through that date in Shanghai time. Each lot carries its price date. Missing quotes yield `null` market value and unrealized P&L.
- Realized P&L uses postings on nominated income or expense accounts for selected disposals and their reversals in the inclusive window. A mixed disposal or a disposal without a nominated posting makes the affected currency's realized P&L unknown. The owner selects dedicated strategy accounts and checks their coverage.
- Amounts use decimal strings. Currencies remain separate and external completeness is unknown. The receipt persists while the outcome can change with backdated entries or price corrections. Recheck the evidence revision when using it in a review.

The official reader `1.13.0` retains this item through protocol `2`. FC contract tests and the reader ran on synthetic inputs. The running FRAG Host needs its own matching archive pin and native acceptance. [Reader artifact](02-frag-finance-core-plugin.md).
