# Living records and cash-flow plan history

Finance Core 3.14.2 uses ledger schema 4 for complete Living records, cash evidence, warning thresholds and CF plan history. Comparison, publishing and whole-record history require an owner session and an explicit Workspace. The [independently authorized reader](12-financial-reader-access.md) can return one exact published account balance, not those complete records.

## Records and plan versions

In **Living → Accounts & balances**, choose **Record a balance**. Set one observation date for the whole table. Open the arrow beside each recorded amount and enter the new balance and its statement or observation source. Open **Add note** for an optional note. **Validate** and **Confirm record** are above the table. Validation checks the complete account list and cash difference. Resolve any cash warning and select **Confirm record** to publish all rows together. Published corrections require a reason and retain the earlier revision. **View balances** shows the source and any note for each published row. You can copy earlier individual observations recorded on the selected date and review them alongside the remaining rows. Old monthly observations retain their original month-end basis. A schema 3 Vault shows the upgrade action instead of opening the retired one-account entry dialog.

In **Published Living records**, choose **View earlier observations** to search all retained per-account observations, including pending and superseded rows. Month-only rows show their original month-end basis. Published records and revisions stay in the complete-record table; individual observations cannot be revised or silently published from the history view.

In **Living → Cash-flow plans**, choose **Update plan** to reveal the row actions and enable **Add plan**. **Add plan** or **Edit** opens the draft dialog. **Save to draft** keeps the item on the page, and approving **Delete** removes it from the draft. **Confirm** becomes available when at least one change is pending. It saves the whole update as one operation. **Cancel update** discards the draft. Scheduled totals use the saved plan until the update is confirmed.

In ledger schema 4, the first plan version is v1. Each confirmed update, restore, and plan-changing undo appends one snapshot. Open **View version history** and select **View or restore** on an archived version to see its scheduled items. Restoring v2 from v4 appends v5 with the contents of v2. Earlier versions remain archived and viewable. Changes take effect on the next Asia/Shanghai date, and the highest version wins when several share an effective date. Each scheduled occurrence uses the plan effective on its due date. Dates before the first baseline have unknown plan coverage. Version trends replay every saved snapshot for the same selected forecast month and currency. Choose total, category, or plan series; separate charts show inflow, outflow, and netflow. No FX conversion is applied. Vaults on schema 2 or 3 can confirm a plan update and need a reviewed copy upgrade to use version history.

**Planned net** in Overview and **Scheduled category totals** in Cash-flow plans show a forecast using the latest confirmed CF plan version. Overview uses the current Shanghai month in both Period and Record views, so changing the balance date range does not change planned net. Expand the CF plan version below the Overview cards to see its saved items. The plan page shows the same version for its forecast month and lets you inspect **Occurrences** by category and by plan item. Open **Plan effective on each due date** for historical totals. Living review and cash checks continue to use the versions effective on their due dates.

**Due schedule** identifies the calendar day for monthly plans and also lists the scheduled months for quarterly, semi-annual and annual plans. The start month anchors the repeat pattern. Short months use their last day. A due date before the start date rolls into the next scheduled month. For example, a monthly plan due on day 1 that starts December 7 first contributes on January 1. The list shows the reason and the next due date when that start date excludes the plan from the forecast month.

## Comparison rules

**Overview** and **Living → Monthly review** show earlier per-account readouts in **Period** and **Record** when published Living records do not cover the measure. Each readout shows the dates or months of its confirmed inputs. A partial subtotal covers only the available confirmed accounts. A per-account change requires complete boundaries with the same account set. Record uses each account's latest and prior observations. Period uses observations through the selected end and before the start, with at least one confirmed observation in the selected period for a change. Earlier monthly observations enter the readout at month end and keep their month label. Published-record statistics and cash reconciliation use complete same-date records. The two report endpoints expose the earlier readouts in `earlierLiving`.

The Overview owner report exposes the latest retained per-account subtotal through the selected end in `retainedLiving`. Account history keeps the observation dates and source details available.

For **Period**, Overview's Living balance and liability cards use the first and last samples inside the selected range. For each currency, `Δ` equals the last total minus the first total when both samples are complete, even if the account sets differ. The cards show the closing amount, `Δ` and the sample dates. An incomplete boundary leaves `Δ` unavailable. Investment cash uses its first and last in-range posted samples. Living assets compare eligible valuation totals at the selected start and end dates when both totals are complete. **Record** shows the valuation subtotal at the report cutoff. Published records still supply Living movement statistics and cash reconciliation.

Overview uses the same four charts in both modes. **Record** leaves the Period date controls visible and disabled while Currency remains selectable. Its Account history includes older eligible observation dates and posted cash entries, even when the summary compares only the latest records. **Period** plots only discrete Living and cash samples inside the selected date range. Actual sample dots connect with straight lines; unrelated dates are skipped and missing samples remain gaps. Use **History date** to jump to an exact point. When earlier account coverage is partial, the chart readout shows known account amounts and leaves the subtotal unavailable. Earlier observations and published balances use separately labeled series, with no line connecting the two sources. Account shares follow the selected summary source for each balance category. Pending points stay gaps, and earlier balances never become published samples or verified cash movements. In a Vault below schema 4, **Record** explains how to create a compatible copy.

The report's movement statistics use the comparison bases below.

| Basis | Balance change | Variance samples |
| --- | --- | --- |
| Living Record | Latest complete record minus the preceding comparable record | Adjacent changes among the latest three comparable observations |
| Living Period | Last complete observation through the selected end minus the last complete observation before the start | Adjacent changes within the selection, including the opening boundary |
| Investment Record | Posted cash after the newest entry minus cash after the preceding entry | Cash changes among the latest three entry balances, in date and posting order |
| Investment Period | Posted cash at the selected end minus cash before the start | Net cash movement for each posting day in the selection |

Living period coverage is exact when the opening observation falls on the day before the start and the closing observation falls on the selected end. Other observed boundaries are labeled estimated. A break in the applicable account set interrupts comparison. Missing inputs stay unknown. Each currency is calculated separately.

Overview's **Living assets** card shows the subtotal of confirmed eligible appraisals, weighted by ownership. Each appraisal takes effect at month end. The owner report exposes the subtotal in `living.assetValuations`. Living balance is excluded, and purchase cost is never substituted for an appraisal. Published balance amounts remain on the scope saved with each record.

In **Living → Assets & liabilities**, use **Edit asset** to update the asset name, type or registry note. Use **Record valuation** or **Edit valuation** to save a confirmed month-end amount. A correction keeps the previous valuation in history.

**Disposed** appears when the selected valuation month is after the asset's last included month. Valuations can still be recorded or corrected through that month. To correct an erroneous disposal, choose **Details → Clear disposal → Confirm clear disposal**. Existing valuations are retained. Previously closed reports may need review.

FC reports sample variance in squared currency units using `Σ (change − mean)² / (n − 1)`. Two changes are the minimum. The percentage alert compares `100 × sample standard deviation / |opening net assets|` with the saved threshold. The signed change percentage uses the same denominator. An estimated period can still show volatility from its comparable observations and labels their actual dates. Net assets here are recorded Living assets minus recorded liabilities. Separate appraisals appear in Overview’s Living assets readout. A zero opening amount leaves a positive relative volatility undefined and raises a warning.

## Cash plan error

For an exact window, Living shows `observed net asset change − planned net`. It also shows the contribution of cash activity and any other net asset movement after statement reconciliation. Cash evidence covers movements strictly after the opening date through the closing date. Each account must reconcile to its own balance difference. Statement references are unique per account. Internal transfers, currency exchanges, verified Investment transfer legs and debt principal are shown through their classifications and are excluded from income and expenses.

The cash warning uses the remaining error after verified exceptions:

```text
remaining error = (actual income − actual expenses)
                − (verified unplanned income − verified unplanned expenses)
                − (planned income − planned expenses)
error %         = 100 × abs(remaining error) / (planned income + planned expenses)
```

Both defaults are 10%. A warning is raised above the threshold. With a covered zero plan, any nonzero remaining error raises a warning and has no percentage. For a planned expense of 1,000 and actual expense of 1,250, verifying 100 of unplanned expense leaves 15% and the warning stays visible. Verifying 150 leaves 10% and clears the cash warning at the default. The observed asset change remains intact.

During balance recording, add one or more unplanned transactions from the statement. **Validate** opens the transaction dialog when the estimated cash difference exceeds the threshold. **Validate again** recalculates the difference using those entries. The confirmation becomes available when validation passes. A first record can establish a baseline. If the account sets or plan history do not cover the comparison window, the app shows the cash result as unknown.

In **Monthly review → Review cash transactions**, verify the full statement for each cash account to reconcile the window. A failed validation leaves the saved evidence intact. A correction to either bound or an intervening published record requires verification for the new window. External completeness stays unknown.

## Investment monthly checks

Open **Investment → Monthly review → Review data checks** for the selected month. Use **Review interest accrual** to check the effective agreement and prepare an unposted draft. Confirm the agreed amount for a first, last or principal-change month. Open **Journal**, review the draft, select **Validate draft**, and explicitly confirm posting. Return to the same review month to check the result. For an ownership check on a currency with Investment activity or exposure, use **Open ownership & agreements** and record the applicable beneficiary agreement and effective month.

## Storage and upgrade

Each Workspace has its own SQLite ledger. Within a ledger, Investment posts journal facts and Living publishes observations and statement evidence. An Investment transfer can be referenced from Living by its posted entry ID, tagged direction, date, currency and amount. The consolidated month close reads its original whole-Vault inputs. The Investment monthly summary reads the Investment ledger and ownership agreements.

New Vaults start with ledger schema 4. The Registry stays at schema 1. Existing schema 2 and 3 Vaults keep their schemas when opened. Format 5 is the full schema 4 backup and includes all revisions and pending drafts. A compatible empty Vault can restore formats 2–4 with their original histories. Restoring a schema 3 full backup into schema 4 establishes the existing plan projection as v1 from the restore date.

### Upgrade and rollback

1. From the upgrade notice or **Settings → Export & backup**, choose **Create schema 4 copy**, name the copy and confirm **Create and restore copy**. FC validates and restores the source backup into a new Vault. This does not change the source, save a backup file, or copy registry-level access grants. Select **Open upgraded Vault** when the restore finishes.
2. For a separate file, choose **Prepare full Vault backup** and then **Download Vault backup**. Check your browser's Downloads. Select the unedited file under **Restore an empty ledger** and choose **Restore into a new Vault**. To reuse an empty Vault you have already selected, expand **Use the selected Vault instead**. New downloads contain the backup document itself. The app can also extract it from an earlier API envelope without changing the hashed JSON. The backend can restore an older browser download with lossless number formatting changes only when the reconstructed payload matches its original SHA-256. If the check still fails, download a fresh backup instead of editing the file.
3. To preserve a full schema 2 or 3 SQLite source through an offline file copy, use `python -m finance_core.schema_migration <source>` in the FC backend environment for a dry run. A file upgrade takes a new `--target`, `--writers-stopped` and `--approval REAL_DATA_MIGRATION_APPROVED`. Keep the source and review the receipt before selecting the upgraded copy.
4. In the new Vault, check the plans, registered accounts, **Overview → Record**, a historical **Period**, and month-end reports before adding records. Publish complete records for dates you can verify to enable complete-record comparisons. Export a format 5 backup after verification. Keep the original Vault for rollback. Records entered after switching stay in the schema 4 Vault.

### Backup-to-chart checks

Run from the repository root with the normal development environment:

```powershell
npm.cmd run test:compat
npm.cmd run check:versions
npm.cmd run check:release
```

`test:compat` runs `test_living_package.py` (including mixed Earlier → Published
range-boundary coverage) and the full UI test suite using synthetic Vaults in a
fresh ignored `.tmp/backup-compat-*`
directory. It restores pinned schema 3 sources
(formats 3 and 4) and a pinned schema 4 source (format 5) into the current
schema, then checks the restored data through the owner API and chart rendering
through the UI tests. It does not open an active Vault.

When a chart is blank or disagrees with a restored amount, follow the first
failing step in this order, using a synthetic or explicitly approved copy:

1. **Restore:** verify the selected Workspace and the ledger schema, backup
   format and original SHA-256. Restore to a new empty Vault through FC.
   Compare the retained dated balances, monthly observations and confirmed
   valuation months; also check plan versions, published revisions and pending
   drafts when present. Failed restores must leave the target unchanged.
2. **Read:** for the same Workspace, currency and dates, compare
   `balance-records` and `monthly-observations` with the owner-session
   `reports/living-review` and `reports/overview-comparison` responses.
   `earlierLiving` carries fallback boundaries. In both views, `retainedLiving`
   carries earlier amounts alongside a published summary. `earlierToPublished`
   identifies a comparison with a retained opening and a published close.
   `movement` and `history` describe published Living records and posted cash. Check the plan's
   effective dates before treating an uncovered plan as zero, and the saved
   valuation month before treating an asset as pending. Never use purchase cost
   as a valuation.
3. **Plot:** use `chartHistory` if present, otherwise `history`. Check that
   each `series[].points` (and `recordLabels` when present) aligns with `dates`.
   Look for exact decimal strings, `null` gaps and one point per same-day
   Investment entry in Record mode. Month-only inputs enter at month end.
   Period includes the retained opening dates used for comparison.
   `earlierCategories` identifies categories with retained observations. Where a
   category contains both sources, its retained series IDs start with `earlier:`.
   If a restored balance has `earlierLiving` but no `chartHistory`, check the
   running backend's OpenAPI for `ComparisonCurrency.chartHistory`. For the
   newer card comparison, check for `ComparisonCurrency.earlierToPublished`.
4. **Render:** in the isolated app, select an earlier Period, then switch to
   Record and back. The filters and four chart frames should stay in place,
   the date controls should disable only in Record, and omitted values should
   stay missing. Open Currency near the right edge and try arrow keys, Enter,
   and Escape. Check **Living → Monthly review**, the individual balances and
   the asset register with the restored Vault still selected.

### Next ledger schema

Before enabling schema 5, register its explicit full-backup format and add its
restore path without replacing the schema 3/4 source shapes. An unmapped ledger
schema must reject backup and restore. Run the compatibility checks above
against the new target, including digest rejection, old-source readback,
published-record priority and the browser checks. Keep the source usable for
rollback and do not ship the upgrade until old data is visible in the new UI.
