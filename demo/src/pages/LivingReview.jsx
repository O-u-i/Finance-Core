import React, { useState } from 'react';
import { Button, Dialog, DialogError, Empty, Field, Panel, Select, Status, Table } from '../components.jsx';
import { monthRange, selectedRecordedMonth, shanghaiDate } from '../navigation.js';
import { earlierBalanceDates } from '../SnapshotHistory.jsx';
import { useLedgerRead } from '../state.jsx';
import { cashFields, cashPayload, comparableCashAccounts, LivingCashFields } from './LivingCashFields.jsx';

const basisOptions = [{ value: 'period', label: 'Period' }, { value: 'record', label: 'Record' }];
const show = value => value ?? 'Unknown';
const percent = value => value == null ? 'Unknown' : `${value}%`;
const cashLabels = {
  ready: 'Cash reconciled',
  incomplete: 'Cash evidence incomplete',
  unreconciled: 'Cash evidence needs review',
  'no-plan-history': 'Cash reconciled · plan history incomplete',
};

function balanceBoundary(row, side) {
  const earlier = row.earlier?.[side];
  if (!earlier) return show(row[side]);
  if (earlier.knownSubtotal == null) return 'Unknown';
  return <>{earlier.knownSubtotal}{earlier.complete ? '' : ' · Partial'}<br/><small>{earlierBalanceDates(earlier)}</small></>;
}

export function LivingWarnings({ item }) {
  const { currency, wealthWarning, volatilityPercent, cash, thresholds } = item;
  return <>
    {wealthWarning && <p className="notice error" role="alert">{currency} net asset volatility {item.zeroOpeningWealth ?
      'is nonzero with a zero opening balance.' : `is ${volatilityPercent}%, above your ${thresholds.volatilityPercent}% threshold.`}</p>}
    {cash.warning && <p className="notice error" role="alert">{currency} cash differs from plan by {cash.adjustedNetError} after verified unplanned movements.
      {cash.zeroPlan ? ' This window had zero planned cash flow.' : ` The remaining error is ${cash.errorPercent}%, above ${thresholds.cashErrorPercent}%.`}
      {' '}Review the statement and record any unplanned transactions contributing to the difference.</p>}
    {cash.status !== 'ready' && item.balanceCashCheck?.warning && <p className="notice error" role="alert">
      {currency} recorded cash change still differs from plan by {item.balanceCashCheck.adjustedNetError}.
      {item.balanceCashCheck.zeroPlan ? ' This window has zero planned cash flow.' :
        ` The remaining difference is ${item.balanceCashCheck.errorPercent}%, above your ${thresholds.cashErrorPercent}% threshold.`}
    </p>}
  </>;
}

export function BalanceCheckFacts({ item }) {
  const check = item.balanceCashCheck;
  return <dl className="living-review-facts balance-check-facts">
    <div><dt>Observed cash change</dt><dd>{check.cashDelta}</dd></div>
    <div><dt>Planned net cash</dt><dd>{show(check.plannedNet)}</dd></div>
    <div><dt>Excluded movements · net</dt><dd>{check.excludedNet}</dd></div>
    <div><dt>Unplanned transactions · net</dt><dd>{check.unplannedNet}</dd></div>
    <div><dt>Remaining difference</dt><dd>{show(check.adjustedNetError)}{check.errorPercent != null ? ` · ${percent(check.errorPercent)}` : ''}</dd></div>
    <div><dt>Cash threshold</dt><dd>{item.thresholds.cashErrorPercent}%</dd></div>
  </dl>;
}

function CashWindowForm({ fc, day, window, onClose }) {
  const accounts = comparableCashAccounts(window.opening, window.closing);
  const initial = window.saved || window.stale;
  const [rows, setRows] = useState(() => {
    const carried = initial?.transactions.filter(row => row.date > window.opening.observedDate &&
      accounts.some(item => item.accountId === row.accountId)) || [];
    const explained = window.closing.balanceExplanations;
    const extras = [...window.closing.exceptions, ...(explained?.openingRecordId === window.opening.id ? explained.adjustments : [])].filter(row => row.date > window.opening.observedDate &&
      accounts.some(item => item.accountId === row.accountId) &&
      !carried.some(saved => saved.accountId === row.accountId && saved.reference.toLowerCase() === row.reference.toLowerCase()));
    return cashFields(window.saved ? carried : [...carried, ...extras]);
  });
  const [source, setSource] = useState(initial?.source || ''), [reason, setReason] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const dirty = () => { fc.markDirty('living-cash-window'); setConfirmed(false); };
  return <form onSubmit={async event => {
    event.preventDefault();
    if (await fc.ledger(`/living-cash-windows/${day}`, { method: 'PUT', body: {
      openingRecordId: window.opening.id, expectedRecordId: window.closing.id, expectedRevision: window.revision,
      transactions: cashPayload(rows), source, confirmed, ...(reason ? { reason } : {}),
    } }, 'Statement cash movements reconciled. The review recalculated your thresholds.')) {
      fc.clean('living-cash-window'); onClose();
    }
  }}><fieldset disabled={fc.busy || fc.readonly}>
    <p>Include the movements after {window.opening.observedDate} through {day} for each cash account. Use a unique statement reference per account. Link both legs of internal transfers and currency exchanges.</p>
    {window.stale && <p className="notice" role="status">A balance revision or an intervening record changed this window. Review the dates and statement before saving.</p>}
    <LivingCashFields accounts={accounts} rows={rows} onChange={value => { setRows(value); dirty(); }}
      firstDate={window.opening.observedDate} lastDate={day}/>
    <div className="form-grid">
      <Field label="Statement source"><input required maxLength={500} value={source} onChange={event => { setSource(event.target.value); dirty(); }}/></Field>
      {(window.revision > 0 || window.stale) && <Field label="Review / correction reason"><input required maxLength={500}
        value={reason} onChange={event => { setReason(event.target.value); dirty(); }}/></Field>}
    </div>
    <div className="confirmation"><label><input type="checkbox" required checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>
      I reviewed the complete statement movements for these cash accounts, including any accounts with no movement.
    </label><Button type="submit" primary disabled={!confirmed}>Validate and save cash evidence</Button></div>
  </fieldset></form>;
}

function CashWindowDialog({ fc, day, onClose }) {
  const read = useLedgerRead(fc, `/living-cash-windows/${day}`);
  return <Dialog title={`Cash evidence · ${day}`} dismissible={!fc.busy} onClose={() => {
    if (fc.canLeave()) { fc.clean('living-cash-window'); onClose(); }
  }}>
    {read.loading && <p role="status">Loading the cash window…</p>}
    {read.error && <p role="alert">{read.error} <Button type="button" onClick={read.reload}>Retry</Button></p>}
    {read.data && <CashWindowForm fc={fc} day={day} window={read.data} onClose={onClose}/>}
    <DialogError notice={fc.notice}/>
  </Dialog>;
}

function CashComparison({ item, fc, open }) {
  const { cash, currency } = item;
  const [selected, setSelected] = useState('');
  const windows = cash.windowEndDates;
  const day = windows.includes(selected) ? selected : cash.unreconciledEndDates[0] || cash.missingEndDates[0] || windows.at(-1);
  return <section className="living-cash-comparison" aria-label={`Cash review in ${currency}`}>
    <h3>Cash flow and plan</h3>
    <Status state={cash.status === 'ready' && !cash.warning ? 'success' : 'warning'}>{cashLabels[cash.status]}</Status>
    {cash.status !== 'ready' && item.balanceCashCheck && <>
      <p>{item.balanceCashCheck.warning ? 'Balance check: difference exceeds your threshold.' : 'Balance check from recorded cash accounts.'} Verify the full statement below for a reconciled result.</p>
      <BalanceCheckFacts item={item}/>
    </>}
    {cash.missingEndDates.length > 0 && <p role="alert">Verify statement evidence for windows ending {cash.missingEndDates.join(', ')} to determine the remaining error.</p>}
    {cash.unreconciledEndDates.length > 0 && <p role="alert">Check the cash windows ending {cash.unreconciledEndDates.join(', ')}.</p>}
    {!!windows.length && <div className="actions cash-window-actions">
      {windows.length > 1 && <Select label="Window ending" value={day} onChange={setSelected} options={windows.map(value => ({ value, label: value }))}/>}
      <Button type="button" disabled={fc.busy || fc.readonly} onClick={() => { fc.setNotice(null); open(day); }}>Review cash transactions</Button>
    </div>}
    <dl className="living-review-facts">
      <div><dt>Planned net</dt><dd>{show(item.plan.net)}</dd></div>
      <div><dt>Observed net asset change − planned net</dt><dd>{show(item.wealthPlanGap)}</dd></div>
      <div><dt>Actual inflow</dt><dd>{show(cash.actualInflow)}</dd></div>
      <div><dt>Actual outflow</dt><dd>{show(cash.actualOutflow)}</dd></div>
      <div><dt>Verified unplanned outflow</dt><dd>{show(cash.exceptionOutflow)}</dd></div>
      <div><dt>Verified unplanned inflow</dt><dd>{show(cash.exceptionInflow)}</dd></div>
      <div><dt>Remaining cash plan error</dt><dd>{show(cash.adjustedNetError)}{cash.errorPercent != null ? ` · ${percent(cash.errorPercent)}` : ''}</dd></div>
      <div><dt>Actual net − planned net</dt><dd>{show(cash.netError)}</dd></div>
      <div><dt>Other observed net asset movement</dt><dd>{show(cash.otherWealthMovement)}</dd></div>
    </dl>
    {!item.plan.covered && <small>Part of this window has no effective plan history. Its plan totals are unknown.</small>}
    {item.plan.versions.length > 0 && <small>Plan versions by due date · {item.plan.versions.map(version => `v${version}`).join(', ')}</small>}
  </section>;
}

function ThresholdForm({ fc, current }) {
  return <details className="builder-section"><summary>Warning thresholds</summary>
    <p>Saved thresholds apply to all review windows. Volatility uses the sample standard deviation divided by the absolute opening net assets. Cash error uses the absolute remaining difference divided by total planned inflows and outflows.</p>
    <form onChangeCapture={() => fc.markDirty('living-thresholds')} onSubmit={async event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(event.currentTarget));
      if (await fc.ledger('/living-review-thresholds', { method: 'PUT', body: { ...values, expectedVersion: current.version } },
        'Living warning thresholds updated.')) fc.clean('living-thresholds');
    }}><fieldset disabled={fc.busy || fc.readonly}>
      <div className="form-grid">
        <Field label="Net asset volatility threshold (%)"><input name="volatilityPercent" inputMode="decimal" required defaultValue={current.volatilityPercent}/></Field>
        <Field label="Remaining cash error threshold (%)"><input name="cashErrorPercent" inputMode="decimal" required defaultValue={current.cashErrorPercent}/></Field>
      </div>
      <Button type="submit">Save thresholds</Button>
    </fieldset></form>
  </details>;
}

export function LivingMonthlyReview({ fc }) {
  const today = shanghaiDate();
  const [basis, setBasis] = useState(fc.route.tab && fc.route.tab !== 'record' ? 'period' : 'record');
  const [range, setRange] = useState(() => monthRange(selectedRecordedMonth(fc.route)));
  const [window, setWindow] = useState(null);
  const query = new URLSearchParams({ ...(basis === 'record' ? { from: today, to: today } : range), basis });
  const read = useLedgerRead(fc, `/reports/living-review?${query}`, fc.data);
  const hasEarlier = read.data?.currencies.some(item => item.earlierLiving);
  return <>
    <Panel title="Living monthly review">
      <form className="overview-filters living-review-filters" onSubmit={event => {
        event.preventDefault();
        const { from, to } = Object.fromEntries(new FormData(event.currentTarget));
        if (from <= to) setRange({ from, to });
        else fc.setNotice({ error: true, text: 'Choose an end date on or after the start date.' });
      }}>
        <Select label="View by" value={basis} options={basisOptions} onChange={setBasis}/>
        {basis === 'period' && <><Field label="From"><input type="date" name="from" required defaultValue={range.from}/></Field>
          <Field label="To"><input type="date" name="to" required defaultValue={range.to}/></Field><Button primary type="submit">Apply</Button></>}
      </form>
      {read.loading && <p role="status">Calculating Living movements…</p>}
      {read.error && <p role="alert">{read.error} <Button type="button" onClick={read.reload}>Retry</Button></p>}
      {read.data && <>
        <p>{basis === 'record' ? read.data.latestRecordDate ? `Latest complete record · ${read.data.latestRecordDate}` :
          hasEarlier ? `Earlier observations through ${read.data.endDate}` : 'Record two complete observations in Accounts & balances to compare them.' :
          `${read.data.startDate} through ${read.data.endDate}`}</p>
        {!read.data.latestRecordDate && !hasEarlier && <div className="actions">
          <Button type="button" onClick={() => fc.navigate('balances', '', 'living')}>Open Accounts & balances</Button>
        </div>}
        <ThresholdForm key={read.data.latestThresholds.version} fc={fc} current={read.data.latestThresholds}/>
        {!read.data.currencies.length && <Empty>Publish Living balances and set up cash-flow plans to start reviewing changes.</Empty>}
        {read.data.currencies.map(item => {
          const { wealth, currency, thresholds } = item;
          return <article className="living-review-currency" key={currency}>
            <h3>{currency}</h3>
            <LivingWarnings item={item}/>
            {item.earlierLiving && wealth.closing == null ?
              <p>Earlier balances use per-account dates or month ends. Published records are needed for net asset comparisons and cash reconciliation.</p> :
              <p>Observed {show(wealth.startDate)} → {show(wealth.endDate)} · {({
              exact: 'Comparable records', estimated: 'Estimated boundaries', missing: 'Comparison unavailable', 'scope-changed': 'Account scope changed',
              })[wealth.coverage]}</p>}
            <Table controls={false} caption={`Observed balance changes in ${currency}`} rowKey="name" rows={[
              { name: 'Living balance', ...item.balance, earlier: item.earlierLiving?.balance },
              { name: 'Liabilities', ...item.liabilities, earlier: item.earlierLiving?.liabilities },
              { name: 'Net assets', ...wealth },
            ]} columns={[
              ['name', 'Measure', row => row.earlier ? <>{row.name}<br/><small>Earlier observations</small></> : row.name],
              ['opening', 'Opening', row => balanceBoundary(row, 'opening')], ['closing', 'Closing', row => balanceBoundary(row, 'closing')],
              ['delta', 'Δ', row => show(row.earlier ? row.earlier.delta : row.delta)],
              ['count', 'Samples', row => row.earlier ? '—' : row.statistics.count],
              ['variance', `Sample variance (${currency}²)`, row => show(row.earlier ? null : row.statistics.sampleVariance)],
            ]}/>
            <small>Net asset change {percent(item.wealthPercent)} · volatility {percent(item.volatilityPercent)} · thresholds {thresholds.volatilityPercent}% volatility and {thresholds.cashErrorPercent}% cash error. Includes recorded balances and liabilities. Separate appraisals are tracked in Living assets.</small>
            <CashComparison item={item} fc={fc} open={setWindow}/>
          </article>;
        })}
      </>}
    </Panel>
    {window && <CashWindowDialog fc={fc} day={window} onClose={() => setWindow(null)}/>}
  </>;
}
