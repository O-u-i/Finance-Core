# Living records and cash-flow plan history

Finance Core 3.13.0 uses ledger schema 4 for complete Living records, cash evidence, warning thresholds and CF plan history. Comparison and history endpoints require an owner session and an explicit Workspace. Reader API 3.12.0 remains independently authorized.

## Records and plan versions

In **Living → Accounts & balances**, choose **Record a balance**. Set one observation date for the whole table. Open the arrow beside each recorded amount and enter the new balance and its statement or observation source. Open **Add note** for an optional note. **Validate** and **Confirm record** are above the table. Validation checks the complete account list and cash difference. Resolve any cash warning and select **Confirm record** to publish all rows together. Published corrections require a reason and retain the earlier revision. **View balances** shows the source and any note for each published row. You can copy earlier individual observations recorded on the selected date and review them alongside the remaining rows. Old monthly observations retain their original month-end basis. A schema 3 Vault shows the upgrade action instead of opening the retired one-account entry dialog.

Each Vault begins its CF plan at v1. Open **Cash-flow plans → View version history** and select **View or restore** on an archived version to see its scheduled items. Create, edit, delete, restore and plan-changing undo append a snapshot. Restoring v2 from v4 appends v5 with the contents of v2. Earlier versions remain archived and viewable. Changes take effect on the next Asia/Shanghai date, and the highest version wins when several share an effective date. Each scheduled occurrence uses the plan effective on its due date. Dates before the first baseline have unknown plan coverage.

## Comparison rules

**Overview → View by** shows **Period** and **Record**. On an older Vault, **Record** explains how to create a compatible copy. On schema 4, **Earlier records** runs the original per-account report for the selected period and lists retained actual-date and monthly observations. **Living → Monthly review → Earlier records** shows the same history. An earlier monthly balance keeps its month and confirmation status. Actual-date records keep their own observation dates. The original report uses the current plan schedule.

| Basis | Balance change | Variance samples |
| --- | --- | --- |
| Living Record | Latest complete record minus the preceding comparable record | Adjacent changes among the latest three comparable observations |
| Living Period | Last complete observation through the selected end minus the last complete observation before the start | Adjacent changes within the selection, including the opening boundary |
| Investment Record | Posted cash after the newest entry minus cash after the preceding entry | Cash changes among the latest three entry balances, in date and posting order |
| Investment Period | Posted cash at the selected end minus cash before the start | Net cash movement for each posting day in the selection |

Living period coverage is exact when the opening observation falls on the day before the start and the closing observation falls on the selected end. Other observed boundaries are labeled estimated. A break in the applicable account set interrupts comparison. Missing inputs stay unknown. Each currency is calculated separately.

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
4. In the new Vault, check the plans, registered accounts, **Overview → Earlier records** and month-end reports before adding records. Publish complete records for dates you can verify to enable complete-record comparisons. Export a format 5 backup after verification. Keep the original Vault for rollback. Records entered after switching stay in the schema 4 Vault.

### Next ledger schema

Before enabling schema 5, register its explicit full-backup format and update the supported restore paths. Keep each historical format and its source table shape readable. FC rejects backup and restore for a ledger schema without a registered format.

Run the restore regressions with schema 3 formats 3 and 4 and a pinned schema 4 format 5 backup against the new schema. Compare historical balances, valuation dates, reports, plan versions, published revisions and pending drafts before and after restore. Verify rejected restores leave the destination empty and the original Vault can still be used for rollback. Run the release version check after the compatibility tests.
