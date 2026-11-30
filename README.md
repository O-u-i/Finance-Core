# Finance Core 3.12.0

A local-first finance workbench for Investment and Living records. FC owns financial rules, exact calculations and each Vault's SQLite; it runs without FRAG, model providers or external financial services.

[![Original code: MIT](https://img.shields.io/badge/original_code-MIT-blue.svg)](LICENSE)
[![GitHub repository](https://img.shields.io/badge/GitHub-Finance--Core-181717?logo=github)](https://github.com/O-u-i/Finance-Core)

[Issues](https://github.com/O-u-i/Finance-Core/issues) · [Pull requests](https://github.com/O-u-i/Finance-Core/pulls)

**Investment — Synthetic demo data**

![Investment cash-flow workbench with synthetic demo data](docs/images/investment.png)

**Living — Synthetic demo data**

![Living account balances with synthetic demo data](docs/images/living.png)

## Features

- Investment and Living workbenches with Workspace-scoped records and reports.
- Exact financial calculations, draft validation and explicit posting.
- Local Vault storage, backups and optional read-only evidence sharing with FRAG.

## Technology

- **UI:** React 19, JavaScript and Vite; desktop-first.
- **API:** Python 3.12, FastAPI and Pydantic; Workspace-scoped `/api/v3`.
- **Data:** local SQLite, canonical Decimal strings, explicit validation/posting and reversible operations where supported.
- **Tools:** Node.js **22+**, npm and `uv`. Lockfiles pin dependencies.

## First use

Install Python **3.12**, Node.js **22+**, npm and `uv`. Clone with Git (or
download/extract the source and start from its repository root):

```powershell
git clone https://github.com/O-u-i/Finance-Core.git
Set-Location Finance-Core
npm.cmd ci
uv sync --project backend --locked --cache-dir .tmp/uv-cache

$env:FINANCE_CORE_ADMIN_TOKEN = "<long-random-secret-from-your-password-manager>"
npm.cmd run dev
```

1. Open **http://127.0.0.1:5174** and sign in with that admin token.
2. Start with a new empty **Sandbox** Vault for synthetic examples; use a separate **Personal** Vault when ready for real records.
3. Complete **Master data** and **Settings** before entering records. Journal imports create drafts; posting requires separate confirmation.

The API listens at `127.0.0.1:8788`; OpenAPI is at `http://127.0.0.1:8788/docs`. `npm.cmd run dev:api` starts only the API. Both development servers bind to loopback. Do not expose them through port forwarding, a public proxy or `--host 0.0.0.0`.

Keep the same secret in your password manager and set it in the launch shell. The example is a placeholder, not a usable secret; `.env.example` lists supported variables and is **not loaded automatically**. Optional `FINANCE_CORE_DATA_ROOT` selects the storage root; the default is ignored `.local-data/v3`. Startup does not attach an external Vault or import personal files. [Environment details](docs/md/01-fc-v3-api-env-loading.md).

### Windows launcher

After completing first use and creating the Registry, run this once from the
repository root to create a **Finance Core Launcher** desktop shortcut:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\install-launcher-shortcut.ps1
```

The launcher uses the existing backend environment and frontend dependencies.
It checks the configured data root and requires an existing Registry; it does
not create or switch a Vault. An unset data root uses `.local-data/v3`.
Resolve conflicting environment settings before starting. Existing credentials
are used when unambiguous; an entered token is temporary and is passed only to
the backend process. Browser sign-in remains separate.

**Start** waits for both managed services before opening the browser. An occupied
port blocks startup instead of adopting or stopping another process. **Stop** or
closing the launcher asks for confirmation and stops its managed services;
finish active saves first. If normal shutdown times out, force stop requires a
second confirmation. The shortcut installer does not overwrite an existing
shortcut.

## Usage

With FC running, use a second PowerShell window to check the API:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8788/api/v3/health'
```

A health response confirms the API is reachable, not that financial records are
complete. Keep the new Sandbox selected and define its commodities/accounts in
**Master data**, then try either workflow:

- **Investment → Journal:** create a synthetic draft, validate/review it and post explicitly; inspect **Cash flow** or **Statements**.
- **Living → Accounts & balances:** choose **Record a balance**, confirm its actual date and inspect **Latest balances**. This does not create a Journal entry.

Journal imports remain drafts until separately posted; forecasts do not post transactions.

### Overview

Choose a year, a month, or an inclusive date range. Currency offers each recorded
currency and **All**; All displays every currency separately without FX conversion
or mixed-currency totals, including when three or more currencies are present.
Five readouts distinguish Living balance, Living assets, Living liabilities,
Investment cash and planned net. Hover a readout to inspect its formula using
account, asset and plan titles rather than amounts. Living is green; Investment
is blue. Each currency has account-history lines, account-share bars, scheduled
cash flow and recorded-amount charts. The line chart has its own account selector
(one to five lines, including totals), date hover and arrow-key inspection.
Switch recorded amounts between mean, sum and sample variance. Full timestamps, coverage,
statistics and unavailable performance inputs are under **Data & calculations**;
month-end reconciliation remains separately expandable.

The selected period controls scheduled plan occurrences, individual
balance observations and posted entry amounts. Living account subtotals add each
account's latest recorded observation no later than the period's end; dates can
differ, and these are not necessarily current balances. Investment ledger cash
is measured through the period's end. Living Δ is the sum of the latest balance
of every included account minus the sum of each account's preceding observation,
using the same account set. It is neither period income nor the last chart step;
missing or unconfirmed current/prior observations leave Δ unavailable. Investment
Δ is the latest posted cash movement. Unsettled ended accounts remain visible as
coverage gaps. Living assets include Living balance plus owned non-financial
valuations, multiplied by ownership share and rounded to currency scale. Linked
accounts are excluded from balance to prevent double counting. Monthly valuations
are eligible only at month end; their months and missing coverage are disclosed.
Purchase cost is never a missing valuation fallback. A configured reporting party
limits Living ownership; unknown ownership is not silently confirmed.

History uses the current account set, last-observed Living balances carried
forward with missing/unconfirmed gaps, and posted Investment cash. Account-share
bars require a complete positive group total with nonnegative parts; they never
divide mixed currencies or incomplete subtotals. Living assets and liabilities
are not added together, and Investment cash is not portfolio market value.
The owner-only response adds `living.balance`, `living.totalAssets`, `formulas`
and `history`; the existing `living.assets` account-only field is retained for
compatibility. This does not change the official reader's scope or byte pin.

The statistics describe the recorded amounts shown by their labels, not a
return series. They use Decimal arithmetic and round the mean and sample
variance with eight guard places beyond their input precision; sample variance
requires two observations.
Plan totals use the currently saved schedules, not historical plan versions.
Sharpe and Treynor remain unavailable without suitable return, risk-free rate
and benchmark observations. The largest entry is selected within one currency;
a posted entry amount is its total debit valuation, not profit or loss.

## Private access from another PC

The optional private mode serves the built FC UI and API from **one** host and
one Registry. The second PC uses a browser; it does not open or synchronize the
SQLite files. The host must remain awake and running. This is not offline
replication, live collaborative editing or a backup. Only synthetic, single-host
tests have been performed; a real two-device connection remains unverified.

1. Back up the Vault separately, finish active work and stop any other FC writer
   for the same data root. Keep the Registry and Vault on the host's local disk.
2. Review and separately install [Tailscale for Windows](https://tailscale.com/download/windows)
   on both trusted devices, sign in to the same private tailnet, approve the
   devices if required, and restrict access with the tailnet policy.
   Enable MagicDNS and HTTPS certificates if necessary. Certificate Transparency
   records the host's DNS name publicly. Do not enable Funnel, expose the SQLite
   files or forward the backend to the public internet. Tailscale has separate
   terms and is not bundled or installed by FC.
3. Build the matching frontend with `npm.cmd run build`. Configure the existing
   FC data root and a unique random admin credential of at least 32 characters
   in the host's launch environment. Do not put credentials or private URLs in
   Git. Set `FINANCE_CORE_REMOTE_ORIGIN` to the exact private HTTPS origin,
   for example `https://<machine>.<tailnet>.ts.net`, without a port or path.
4. From the project root, start the single backend on loopback with proxy
   headers disabled:

   ```powershell
   uv run --offline --no-sync --project backend --cache-dir .tmp/uv-cache uvicorn finance_core.main:app --host 127.0.0.1 --port 8788 --no-proxy-headers
   ```

5. Inspect `tailscale serve status` before changing an existing mapping. If the
   HTTPS mapping is unused, configure private Serve forwarding:

   ```powershell
   tailscale serve status
   tailscale serve --bg http://127.0.0.1:8788
   tailscale serve status
   ```

   Do not replace an unrelated mapping. See the [Tailscale Serve documentation](https://tailscale.com/docs/reference/examples/serve).
   Open the resulting private HTTPS URL on each device and sign in with the FC
   admin credential. Verify with an empty synthetic Sandbox first; refresh the
   other browser after a completed change.

Private mode requires the configured host, a loopback proxy and the exact HTTPS
browser origin for admin mutations. The remote session cookie is Secure,
HttpOnly and SameSite=Strict. Each remote browser can see the financial data and
perform owner operations; use trusted devices only. FRAG connection creation
remains host-local. To disable private mode, stop the FC process, remove the
specific Serve mapping after reviewing its status, unset
`FINANCE_CORE_REMOTE_ORIGIN`, and restart normally. Do not replace or remove
unrelated Serve mappings.

## Update

1. Save a full Vault backup **outside Git**, then stop FC. Use format 4 when debt arrangements exist.
2. Review your local changes, then fetch and switch to the intended reviewed revision. Never overwrite local work blindly.
3. Refresh dependencies and restart with the same data root and secret:

```powershell
npm.cmd ci
uv sync --project backend --locked --cache-dir .tmp/uv-cache
npm.cmd run check:versions
npm.cmd run dev
```

Opening a Vault does not authorize a schema migration. Do not run an older writer against an extended Vault without a full compatible backup and a reviewed rollback path. FC supports one writer process per configured data root.

## Repository layout

```text
backend/finance_core/  Domain rules, application operations, API and SQLite adapters
backend/tests/         Synthetic backend and contract tests
demo/src/              Standalone React UI and Workspace-scoped client
demo/tests/            UI behavior and development-server safety checks
plugins/finance-core/  Official optional FRAG reader source
public/                Branding and distribution license notices
tools/                 Build, verification and synthetic browser helpers
docs/md/               Usage, accounting and API notes
docs/release/          Released OpenAPI contracts and pinned reader archives
docs/architecture/     Architecture diagram and local viewer
```

Ignored `.local-data/`, `.local-acceptance/`, `test/`, `private/` and `.tmp/` are not distributable source. Build output is `dist/v3.12.0/`.

## Data and access boundaries

- Every finance request names a Workspace. The UI never opens SQLite or calculates financial amounts.
- Admin sign-in uses an HttpOnly, SameSite session cookie. Scoped access tokens belong in authorized local backend clients, never browser storage, chat or Git.
- The UI development server serves UI inputs, not backend files, Vault storage or private/test directories. `public/` is public and copied into builds: never store private files there. This is not an operating-system sandbox.
- Missing observations and external completeness stay **unknown**, not invented zeroes. Reports retain separate currencies; forecasts never create transactions or payments.
- Backups, exports, credentials, journals, screenshots and personal plans stay outside Git. Tests use isolated synthetic data, never an existing personal Vault.
- No bank/broker/market connectors, trading, transfers, automatic deployment or production migration are included. Local application checks cannot guarantee security against a compromised OS, browser, dependency or public server configuration.

[Unified accounting](docs/md/05-unified-personal-accounting.md) · [Opening balances](docs/md/06-opening-balances-and-notes.md) · [Economic evidence](docs/md/10-economic-evidence-and-debt-timing.md) · [Month-to-date review](docs/md/11-month-to-date-review.md)

### API permissions and cleanup

- **Settings → API access** creates general local-client tokens: **Read** grants only `ledger:read`, **Write** only `ledger:write`, and **Both** grants both. For specific financial items or reports, use **Read-only connections**.
- **Settings → Issued access:** revoke an active token first. Revoked or expired tokens offer **Delete permanently**, requiring the exact token name. This removes its token record/read grant, not audit history.
- **Settings → Workspaces:** quarantine a Vault first, then choose **Delete permanently** and type its exact name. This owner-only action has **no undo**: it removes one quarantined database and its Vault record, invalidates its workspace undo records, and revokes tokens containing that Vault. Extra files or changed/linked paths block deletion for manual review. Directories, backups, exports and audit history are retained; this is not secure erasure.
- If deletion fails or times out, refresh and review before an explicit retry: irreversible deletion may already have started. FC never automatically retries it.

## Optional FRAG connection

In **Settings → Read-only connections**, choose one Vault and the items you want to share. Copy the access token for a local app such as Portfolio-Lab, or expand **FRAG configuration** to copy the matching VS Code configuration. In VS Code, use **FRAG: Connect Finance Core**, check the connection and explicitly authorize the smaller evidence selection. Keep owner credentials in Finance Core.

The local **FC 3.12.0 / API 3.12.0** candidate pairs with official reader **1.12.0 / protocol 2**. The existing FRAG Host pins reader 1.11.0 and API 3.11.0 and needs a matching Host update. Access to Overview stays with the owner.

[Reader access and authorization](docs/md/12-financial-reader-access.md) · [Plugin contract](docs/md/02-frag-finance-core-plugin.md) · [OpenAPI](docs/release/finance-core-v3.12.0-openapi.json)

FC also receives [owner-approved portfolio review summaries](docs/md/13-portfolio-review-exchange.md). A separate receipt read verifies delivery. FC calculates holdings and P&L from the approved accounts and dates for an individually authorized review.

## Verify and build

```powershell
npm.cmd run test:ui
npm.cmd test -- --basetemp ".tmp/pytest-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
npm.cmd run build
npm.cmd run check:versions
npm.cmd run check:release
uv run --offline --no-sync --project backend --cache-dir .tmp/uv-cache python tools/build_frag_plugin.py --check
```

On Windows, verify the launcher separately using Windows PowerShell 5.1:

```powershell
powershell.exe -NoProfile -STA -File .\tools\tests\windows-launcher.tests.ps1
powershell.exe -NoProfile -STA -File .\tools\tests\windows-launcher-ui.tests.ps1
powershell.exe -NoProfile -STA -File .\tools\tests\windows-launcher-shortcut.tests.ps1
```

Choose a fresh repository-local pytest base directory. Browser helpers must target an isolated synthetic API, never a personal Vault or the user's browser profile. Automated tests, build success, visual review and live acceptance are separate checks.

[Architecture preview](docs/architecture/finance-core-overview/finance-core-overview-light-2048.png) · [Editable diagram](docs/architecture/finance-core-overview/finance-core-overview.archify.json) · [Local viewer](docs/architecture/finance-core-overview/finance-core-overview.html)

[Overview amount chart](docs/architecture/overview-amount-chart/overview-amount-chart.html) · Synthetic documentation example using the FC UI palette; values are not a personal Vault snapshot.

## Contributing

[Issues](https://github.com/O-u-i/Finance-Core/issues) and focused
[pull requests](https://github.com/O-u-i/Finance-Core/pulls) are welcome. For help or a bug report, include
the version, expected/actual behavior and a minimal synthetic reproduction.
Never attach a personal Vault, real journals, credentials or unredacted exports.

Use [Verify and build](#verify-and-build) for checks. Keep financial calculations
in the backend, preserve Workspace isolation and update affected usage/API
documentation. Original-code contributions use MIT unless explicitly agreed
otherwise; preserve all third-party notices.

## License

Original code and documentation use the [MIT License](LICENSE).

Third-party licenses remain separate. React Bits `BranchedMenu` retains [MIT + Commons Clause](public/REACT-BITS-LICENSE.txt), so the complete frontend is **not MIT-only**. Preserve [third-party notices](public/THIRD-PARTY-NOTICES.txt), font OFL notices and the [Archify notice](docs/architecture/finance-core-overview/LICENSE-Archify.txt) with their material. Frontend builds include `LICENSE.txt`; Python distributions include `backend/LICENSE`. Distribute the repository license alongside separately distributed reader archives without changing their pinned bytes.
