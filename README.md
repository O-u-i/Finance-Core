# Finance Core 3.14.2

A local-first workbench for investment accounting and household finances. Review balances in Overview, post entries in Investment, and record balances and plan cash flow in Living. Finance Core stores each Vault in local SQLite and uses exact decimal arithmetic. It runs without FRAG, model providers or external financial services.

[![Original code: MIT](https://img.shields.io/badge/original_code-MIT-blue.svg)](LICENSE)
[![GitHub repository](https://img.shields.io/badge/GitHub-Finance--Core-181717?logo=github)](https://github.com/O-u-i/Finance-Core)

[Quick start](#first-use) · [Screenshots](#screenshots) · [Workflows](#usage) · [Verify and build](#verify-and-build)

## Screenshots

All three screenshots use a synthetic demo Vault. Select an image to view it at full size.

### Overview dashboard

Compare Living balances and liabilities with Investment cash. Account history
distinguishes published records from earlier observations and lets you jump to
their dates. Planned net previews the latest confirmed CF plan version.

[![Overview with period controls, balance summaries, account history and account shares](docs/images/overview.png)](docs/images/overview.png)

### Investment cash flow

Review posted cash activity for a month, with opening balances listed separately.

[![Investment Cash flow showing current-period activity and separate opening stock effects](docs/images/investment.png)](docs/images/investment.png)

### Living cash-flow plans

Stage cash-flow plan changes together, then confirm them as one new plan version.

[![Living Cash-flow plans with pending changes and the Confirm button](docs/images/living.png)](docs/images/living.png)

## First use

Install Python **3.12**, Node.js **22+**, npm and `uv`. Clone with Git (or
download/extract the source and start from its repository root):

```powershell
git clone https://github.com/O-u-i/Finance-Core.git
Set-Location Finance-Core
npm.cmd ci
uv sync --project backend --locked --cache-dir .tmp/uv-cache
```

### Windows launcher

Run this once from the repository root to create a **Finance Core Launcher**
desktop shortcut. The installer preserves existing shortcuts.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\install-launcher-shortcut.ps1
```

1. Open the shortcut and choose **Start**. On first use, register this Windows
   user with a long random admin token from your password manager. The launcher
   reuses an existing unambiguous `FINANCE_CORE_ADMIN_TOKEN` when available.
2. Finance Core saves the token under this Windows profile with Windows data
   protection. **Start** and **Open Finance Core** sign your browser in
   automatically. Use the launcher to sign in again after a browser session
   expires or after signing out.
3. For a new installation, the launcher initializes an empty default Registry
   at `.local-data/v3`. A custom data root must contain an existing Registry.
   Resolve conflicting data-root settings before starting.

**Start** waits for both managed services. An occupied port blocks startup.
**Stop** or closing the launcher asks for confirmation before stopping its
services. Finish active saves first. Force stop requires a second confirmation.

### Terminal launch

Set a long random admin token in the launch shell, then open
**http://127.0.0.1:5174** and sign in with that token.

```powershell
$env:FINANCE_CORE_ADMIN_TOKEN = "<long-random-secret-from-your-password-manager>"
npm.cmd run dev
```

The API listens at `127.0.0.1:8788` and OpenAPI is at `http://127.0.0.1:8788/docs`.
`npm.cmd run dev:api` starts only the API. Keep the development servers on
loopback. `.env.example` lists supported variables for manual configuration.
Optional `FINANCE_CORE_DATA_ROOT` selects the storage root.
[Environment details](docs/md/01-fc-v3-api-env-loading.md).

Use an empty **Sandbox** Vault for synthetic examples and a separate **Personal**
Vault for real records.

## Usage

Select your Sandbox and configure its currencies and accounts in **Master data**.
Then try either workflow:

- **Investment → Journal:** create a synthetic draft, validate and review it,
  then post it explicitly. Inspect **Cash flow** or **Statements**.
- **Living → Accounts & balances:** select **Record a balance** and set one
  date. Open **Enter balance** for each account and enter a balance and source.
  Select **Validate**, review any unplanned transactions, then select
  **Confirm record** when validation passes. Compare published records in
  **Monthly review**.

Journal imports remain drafts until you post them. Forecasts do not post transactions.

If the UI cannot connect, check the local API from a second PowerShell window:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8788/api/v3/health'
```

A health response confirms that the API is reachable, not that financial records are complete.

### Overview

Choose **Record** to compare the latest complete Living records and most recent
posted Investment cash entries. Choose **Period** to set a year, month or
inclusive date range. In Period, the Living balance and liability cards subtract
the first in-range total from the last when both samples are complete, even if
the accounts differ. Investment cash uses its first and last posted samples
inside the range. The cards show the dates used for the comparison.
Each currency has its own balances, plan, account history, shares and statistics.
The account-history selector supports up to five lines with keyboard inspection.

**Account history** plots dated samples and uses separate lines for earlier
observations and published Living records. **Period** limits those samples to
the selected range. **Record** keeps the charts and disables the date controls
while Currency remains available.

In **Investment** or **Living**, select the up chevron at the bottom right to
return to the header without leaving the current page. Select **Overview** there
to switch views.

The **Living assets** card sums confirmed month-end valuations by ownership
share and excludes Living balance. Hover over its **?** for the calculation.
Separate currency totals, actual observation dates, estimated period boundaries,
sample variance and missing inputs are visible in **Data & calculations**.
Sharpe and Treynor require return, risk-free rate and benchmark observations.

In **Living → Assets & liabilities**, use **Edit asset** for registry details or
**Record valuation** and **Edit valuation** for month-end amounts. If an asset
was marked disposed by mistake, choose **Details → Clear disposal → Confirm clear disposal**
to reopen later months and keep existing valuations.

### Living and Investment reviews

In **Living → Cash-flow plans**, select **Update plan** to add, edit, or delete
items in a draft. Pending changes do not affect forecasts. Once the draft differs
from the confirmed plans, select **Confirm** to save all changes together.
**Cancel update** discards the draft.

In schema 4 Vaults, confirmation creates one new plan version. Open
**View version history** to review or restore an earlier plan. Restoring v2
while v4 is current saves the v2 contents as v5. New plan versions become
effective on the next Shanghai calendar day. **Version trends** compares
inflow, outflow and netflow across saved versions for one forecast month and
currency.

**Living → Monthly review** compares observed net asset changes, volatility and
cash-flow plans in **Record** and **Period** views. Set both warning percentages
in **Warning thresholds**. A cash difference above the threshold opens the
unplanned transaction dialog during balance validation. Use **Review cash
transactions** in Monthly review to reconcile full statements. Earlier
per-account balances are visible in both review modes. To browse individual
observations and pending inputs, open **Living → Accounts & balances**, then
select **View earlier observations** in **Published Living records**.

**Investment → Monthly review** reports the Investment ledger and ownership.
**Review data checks** links to the agreed interest draft workflow and the
relevant ownership agreements.
**Consolidated month close** retains the whole-Vault confirmation workflow,
including its separate month-end inputs.

[Calculation, data and upgrade design](docs/md/13-living-records-and-plan-history.md) ·
[Backup-to-chart compatibility checks](docs/md/13-living-records-and-plan-history.md#backup-to-chart-checks)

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

Before restarting or reloading, confirm or make a note of any pending plan
changes you want to keep. Unconfirmed changes live only in the open page.
After an update, start both the UI and API from the same checkout.

1. In **Settings → Export & backup**, prepare and download the Vault backup. Verify it in your browser's Downloads and keep it **outside Git**, then stop FC. Schema 4 full backups use format 5.
2. Review your local changes, then fetch and switch to the intended reviewed revision. Never overwrite local work blindly.
3. Refresh dependencies and restart with the same data root and secret:

```powershell
npm.cmd ci
uv sync --project backend --locked --cache-dir .tmp/uv-cache
npm.cmd run check:versions
npm.cmd run dev
```

Existing schema 2 and 3 Vaults keep their schema when opened. FC supports one
writer process per configured data root.

### Create a schema 4 Vault copy

If Overview shows that you are viewing an older Vault, create a separate schema 4
copy to use complete balance comparisons:

1. Select the original under **Workspace**. In **Settings → Export & backup**,
   prepare and download a separate Vault backup and keep it outside Git.
2. Select **Create schema 4 copy** in the Overview notice or in **Settings →
   Export & backup**. Give the copy a distinct name, then select **Create and
   restore copy**.
3. After **Restored and validated** appears, select **Open upgraded Vault**.
   Confirm **Selected Vault ledger schema** is **4** in **Settings → About
   Finance Core**. Check **Overview → Record** and select a historical month
   in **Period**. Previously restored schema 4 Vaults show retained data through
   the same views after the application update.

Copying leaves the source unchanged and does not save a backup file or copy
Workspace access grants. To return to the old Vault, select it under **Workspace**;
records added to the copy are not copied back. In **Settings → Workspaces**,
**Archive** makes an unused Vault read-only without moving or deleting its files.
Find archived Vaults under **Archived & quarantined**. Use **Open read-only**
to view one or **Restore** to put it back in the Workspace picker.

[Upgrade and rollback details](docs/md/13-living-records-and-plan-history.md#upgrade-and-rollback)

## Technology

- **UI:** React 19, JavaScript and Vite; desktop-first.
- **API:** Python 3.12, FastAPI and Pydantic; Workspace-scoped `/api/v3`.
- **Data:** local SQLite, canonical Decimal strings and reversible operations where supported.
- **Tools:** Node.js **22+**, npm and `uv`. Lockfiles pin dependencies.

## Repository layout

```text
backend/finance_core/  Domain rules, application operations, API and SQLite adapters
backend/tests/         Synthetic backend and contract tests
demo/src/              Standalone React UI and Workspace-scoped client
demo/tests/            UI behavior and development-server safety checks
plugins/finance-core/  Official optional FRAG reader source
public/                Branding and distribution license notices
tools/                 Build, verification and synthetic browser helpers
docs/images/           Reviewed workbench screenshots with synthetic data
docs/md/               Usage, accounting and API notes
docs/release/          Released OpenAPI contracts and pinned reader archives
docs/architecture/     Architecture diagram and local viewer
```

Ignored `.local-data/`, `.local-acceptance/`, `test/`, `private/` and `.tmp/` are not distributable source. Build output is `dist/v3.14.2/`.

## Data and access boundaries

- Every finance request names a Workspace. The UI never opens SQLite or calculates financial amounts.
- Admin sign-in uses an HttpOnly, SameSite session cookie. Scoped access tokens belong in authorized local backend clients, never browser storage, chat or Git.
- The UI development server serves UI inputs, not backend files, Vault storage or private/test directories. `public/` is public and copied into builds: never store private files there. This is not an operating-system sandbox.
- Missing observations and external completeness stay **unknown**, not invented zeroes. Reports retain separate currencies; forecasts never create transactions or payments.
- Backups, exports, credentials, real journals, personal plans and personal-Vault screenshots stay outside Git. The README screenshots and automated tests use isolated synthetic data.
- No bank/broker/market connectors, trading, transfers, automatic deployment or production migration are included. Local application checks cannot guarantee security against a compromised OS, browser, dependency or public server configuration.

[Unified accounting](docs/md/05-unified-personal-accounting.md) · [Opening balances](docs/md/06-opening-balances-and-notes.md) · [Economic evidence](docs/md/10-economic-evidence-and-debt-timing.md) · [Month-to-date review](docs/md/11-month-to-date-review.md)

### API permissions and cleanup

- **Settings → API access → New API token** creates general local-client tokens: **Read** grants only `ledger:read`, **Write** only `ledger:write`, and **Read and write** grants both. For specific financial items or reports, use **Read-only connections**.
- **Settings → Issued access:** use **Show token** or **Show connection** to view and copy an active credential created in the UI. Earlier hash-only tokens still work but cannot be recovered; create a replacement if needed. A revealed value is not kept in browser storage. Revoked or expired token records can be permanently deleted by confirming their exact name.
- Keep the server's data root private. The reveal key is stored there separately from SQLite and is not included in Vault backups. If the key is lost, existing credentials still authenticate but cannot be shown again.
- **Settings → Workspaces → Archived & quarantined:** quarantine a Vault before selecting **Delete permanently**, then confirm its exact name. There is **no undo**. This removes its one recorded database (or only the registry entry if quarantine recorded no files and both locations are clear), invalidates its undo records, and revokes tokens containing that Vault. Extra files or changed/linked paths block deletion. Backups, exports, directories and audit history are kept; this is not secure erasure.
- If deletion fails or times out, refresh and review before an explicit retry: irreversible deletion may already have started. FC never automatically retries it.

## Optional FRAG connection

In **Settings → Read-only connections → New connection**, choose one Vault and the items you want to share. Copy the access token for a local app such as Portfolio-Lab, or expand **FRAG configuration** to copy the matching VS Code configuration. You can reopen the details from **Settings → Issued access**. In VS Code, use **FRAG: Connect Finance Core**, check the connection and explicitly authorize the smaller evidence selection. Keep owner credentials in Finance Core.

**FC 3.14.2 / API 3.13.0** pairs with official reader **1.13.0 / protocol 2**. The reader can access one exact published Living account balance on schema 4 with an explicit selected-account grant. Whole Living records, publishing, Overview and cash-flow plan history still require an FC owner session.

[Reader access and authorization](docs/md/12-financial-reader-access.md) · [Plugin contract](docs/md/02-frag-finance-core-plugin.md) · [OpenAPI](docs/release/finance-core-v3.14.2-openapi.json)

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

Third-party licenses remain separate. React Bits `BranchedMenu` and the Overview `Galaxy` background retain their respective MIT + Commons Clause notices, so the complete frontend is **not MIT-only**. Preserve [third-party notices](public/THIRD-PARTY-NOTICES.txt), font OFL notices and the [Archify notice](docs/architecture/finance-core-overview/LICENSE-Archify.txt) with their material. Frontend builds include `LICENSE.txt`; Python distributions include `backend/LICENSE`. Distribute the repository license alongside separately distributed reader archives without changing their pinned bytes.
