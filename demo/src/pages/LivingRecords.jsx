import React, { useId, useState } from 'react';
import { Button, Dialog, DialogError, Empty, Field, Panel, Status, Table } from '../components.jsx';
import { shanghaiDate } from '../navigation.js';
import { useLedgerRead } from '../state.jsx';
import { cashFields, cashPayload, comparableCashAccounts, LivingCashFields } from './LivingCashFields.jsx';
import { BalanceCheckFacts, LivingWarnings } from './LivingReview.jsx';

const draftPath = day => `/living-record-drafts/${day}`;
const dirtyScope = 'living-balance-batch';
const blankBalance = { amount: '', source: '', note: '' };
const byAccount = rows => new Map(rows.map(row => [row.accountId, row]));

function BalanceRows({ scope, previous, edit }) {
  return <Table controls={false} caption="Living account balances" rows={scope} rowKey="accountId" columns={[
    ['name', 'Account', row => <><strong>{row.name}</strong><small>{row.code} · {row.type}</small></>],
    ['date', 'Observed date', row => previous.get(row.accountId)?.observedDate || '—'],
    ['amount', 'Recorded balance', row => {
      const entry = previous.get(row.accountId);
      return <span className="living-balance-amount">{entry ? entry.amount : '—'} <small>{row.currency}</small></span>;
    }],
    ...(edit ? [['new', 'New observation', edit]] : []),
  ]}/>;
}

function BalanceEntry({ row, value, invalid, update }) {
  if (!row.classified) return <Status state="warning">Confirm classification in Master data</Status>;
  const missingAmount = !value.amount.trim(), missingSource = !value.source.trim();
  return <details className="living-balance-entry" data-missing={missingAmount || missingSource || undefined}>
    <summary aria-label={`New balance for ${row.name}${invalid ? ' (incomplete)' : ''}`}>
      <span>{value.amount || 'Enter balance'}</span>
      {invalid ? <Status state="error">{missingAmount && missingSource ? 'Balance and source required' : missingAmount ? 'Balance required' : 'Source required'}</Status> :
        !missingAmount && !missingSource ? <Status state="success">Entered</Status> : null}
    </summary>
    <div className="living-balance-fields">
      <Field label={`New balance · ${row.currency}`}><input name="newBalance" inputMode="decimal" required aria-invalid={invalid && missingAmount || undefined} value={value.amount}
        onChange={event => update({ amount: event.target.value })}/></Field>
      <Field label="Statement / observation source"><input name="observationSource" required aria-invalid={invalid && missingSource || undefined} maxLength={500} value={value.source}
        onChange={event => update({ source: event.target.value })}/></Field>
      <details className="living-balance-note"><summary>{value.note ? 'Edit note' : 'Add note'} <small>(optional)</small></summary>
        <Field label="Note"><textarea rows={2} maxLength={4000} value={value.note} onChange={event => update({ note: event.target.value })}/></Field>
      </details>
    </div>
  </details>;
}

function BatchReadout({ validation }) {
  if (!validation) return null;
  const { canPublish, report } = validation;
  const assessed = report.currencies.some(item => item.balanceCashCheck?.plannedNet != null);
  return <section className="living-batch-result" aria-label="Balance validation results" aria-live="polite">
    <p><strong>{canPublish ? 'All balances validated' : 'Cash difference needs review'}</strong></p>
    {assessed && <p>Estimated from the recorded cash changes and the transactions entered here. Full statement reconciliation is available in Monthly review.</p>}
    {!assessed && <p>{report.currencies.some(item => item.balanceCashCheck) ? 'Plan history does not cover this window. Cash error is unknown.' :
      'No comparable earlier cash balances. This record can establish a new baseline.'}</p>}
    {report.currencies.map(item => <div key={item.currency} className="batch-result-currency">
      <h3>{item.currency}</h3>
      <p>{item.wealth.startDate || 'No opening record'} → {report.endDate} · Net asset change {item.wealth.delta ?? 'Unknown'} · Sample variance {item.wealth.statistics.sampleVariance ?? 'Unknown'}</p>
      <LivingWarnings item={item}/>
      {item.balanceCashCheck ? <BalanceCheckFacts item={item}/> : <p>Cash comparison unavailable for this currency.</p>}
    </div>)}
  </section>;
}

function BalanceBatchForm({ fc, day, data, earlier, onClose, reload, pendingDate }) {
  const [balances, setBalances] = useState(() => byAccount(data.balances));
  const [transactions, setTransactions] = useState(() => cashFields([
    ...data.exceptions, ...(data.balanceExplanations?.adjustments || []),
  ]));
  const [reason, setReason] = useState(''), [validation, setValidation] = useState(null);
  const [checked, setChecked] = useState(false), [cashOpen, setCashOpen] = useState(false);
  const canEdit = !fc.busy && !fc.readonly && !pendingDate;
  const cashAccounts = comparableCashAccounts(data.previous, data);
  const sameDay = byAccount(data.legacyBalances || []);
  const previous = new Map(earlier);
  for (const row of (data.current || data.previous)?.balances || []) {
    previous.set(row.accountId, { ...row, observedDate: (data.current || data.previous).observedDate });
  }
  const missing = data.scope.filter(row => !row.classified || !balances.get(row.accountId)?.amount.trim() || !balances.get(row.accountId)?.source.trim());
  const needsReason = !!data.current && !reason.trim();
  const invalidate = () => { fc.markDirty(dirtyScope); setValidation(null); fc.setNotice(null); };
  const editBalance = (row, update) => {
    setBalances(current => new Map(current).set(row.accountId, { ...blankBalance, ...current.get(row.accountId), ...update,
      accountId: row.accountId, legacyBalanceId: null }));
    invalidate();
  };
  const batch = () => ({ expectedRevision: data.draftRevision, expectedScope: data.scopeRevision,
    balances: data.scope.flatMap(row => balances.has(row.accountId) ? [balances.get(row.accountId)] : []),
    transactions: cashPayload(transactions), reason: reason.trim() || null });
  const validate = async event => {
    event.preventDefault();
    if (!canEdit) return;
    setChecked(true); setValidation(null);
    if (missing.length || needsReason) {
      const row = event.currentTarget.querySelector('.living-balance-entry[data-missing]');
      if (row) {
        row.open = true;
        [...row.querySelectorAll('input[required]')].find(input => !input.value.trim())?.focus();
      } else if (needsReason) event.currentTarget.elements.correctionReason?.focus();
      return;
    }
    const result = await fc.run((api, workspaceId) => api.ledger(workspaceId, `${draftPath(day)}/validate`, {
      method: 'POST', body: batch(),
    }), null, { reload: false });
    if (result) { setValidation(result.data); setCashOpen(!result.data.canPublish && cashAccounts.length > 0); }
  };
  const publish = async () => {
    if (!validation?.canPublish || !canEdit) return;
    const result = await fc.ledger(`${draftPath(day)}/publish-validated`, {
      method: 'POST', body: { ...batch(), validationRevision: validation.validationRevision, confirmed: true },
    }, `Published one complete Living record for ${day}.`);
    if (result) { fc.clean(dirtyScope); onClose(); }
    else setValidation(null);
  };
  if (!data.scope.length) return <Empty>Choose a reporting beneficiary and register its Living accounts in Master data to start a record.</Empty>;
  return <>
    <form className="living-balance-batch" noValidate onSubmit={validate}>
      <fieldset disabled={!canEdit}>
        <div className="living-batch-toolbar">
          <p role="status">{data.scope.length - missing.length} of {data.scope.length} balances entered · {day}</p>
          {sameDay.size > 0 && <Button type="button" onClick={() => {
            setBalances(current => new Map([...sameDay, ...current])); invalidate();
          }}>Copy confirmed observations from this date</Button>}
        </div>
        <div className="actions living-batch-actions">
          <Button type="submit" primary={!validation?.canPublish}>Validate</Button>
          <Button type="button" primary={validation?.canPublish} disabled={!validation?.canPublish} onClick={publish}>
            <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="m3 8 3.5 3.5 6.5-7" fill="none" stroke="currentColor" strokeWidth="1.8"/></svg>
            {data.current ? 'Confirm correction' : 'Confirm record'}
          </Button>
          {cashAccounts.length > 0 && <Button type="button" onClick={() => setCashOpen(true)}>
            {transactions.length ? `Review transactions (${transactions.length})` : 'Add unplanned transaction'}
          </Button>}
          <Button type="button" onClick={() => { if (fc.canLeave()) { fc.clean(dirtyScope); reload(); } }}>Reload account scope</Button>
        </div>
        {checked && missing.length > 0 && <p className="notice error" role="alert">{missing.length} accounts still need a balance and source or a confirmed classification. Check the marked rows.</p>}
        {checked && needsReason && <p className="notice error" role="alert">Enter a correction reason.</p>}
        {data.current && <p>Published revision {data.current.revision} stays in use until the correction is confirmed.</p>}
        <BalanceRows scope={data.scope} previous={previous} edit={row => <BalanceEntry row={row}
          value={balances.get(row.accountId) || blankBalance} invalid={checked && missing.includes(row)} update={change => editBalance(row, change)}/>}/>
        {data.current && <Field label="Correction reason"><input name="correctionReason" required maxLength={500} value={reason}
          onChange={event => { setReason(event.target.value); invalidate(); }}/></Field>}
        <BatchReadout validation={validation}/>
      </fieldset>
    </form>
    {cashOpen && <Dialog title="Review unplanned transactions" dismissible={!fc.busy} onClose={() => setCashOpen(false)}>
      <p>Use statement references for movements after {data.previous.observedDate} through {day}. Enter each unplanned inflow or expense that explains the change. Classify transfers, currency exchanges and debt principal separately.</p>
      <BatchReadout validation={validation}/>
      <form onSubmit={validate}><fieldset disabled={!canEdit}>
        <LivingCashFields rows={transactions} accounts={cashAccounts} balanceCheck onChange={rows => { setTransactions(rows); invalidate(); }}
          firstDate={data.previous.observedDate} lastDate={day}/>
        {!!(missing.length || needsReason) && <p>Return to the table to complete all balances, sources and any correction reason before validating.</p>}
        <div className="actions"><Button type="submit" primary disabled={!!missing.length || needsReason}>Validate again</Button></div>
      </fieldset></form>
      <DialogError notice={fc.notice}/>
    </Dialog>}
  </>;
}

export function LivingBalanceWorkbench({ fc, accounts, latest, recording, onClose }) {
  const [day, setDay] = useState(recording || shanghaiDate());
  const [chosenDate, setChosenDate] = useState(day);
  const read = useLedgerRead(fc, recording ? draftPath(day) : null);
  const record = useLedgerRead(fc, !recording && latest ? `/living-records/${encodeURIComponent(latest.id)}` : null);
  const replaced = new Set((fc.data.balanceRecords || []).map(row => row.supersedes));
  const earlier = new Map();
  for (const item of fc.data.balanceRecords || []) {
    if (replaced.has(item.id) || (recording && item.observedDate > day)) continue;
    const prior = earlier.get(item.subjectId);
    if (!prior || `${prior.observedDate}/${prior.recordedAt}` <= `${item.observedDate}/${item.recordedAt}`) earlier.set(item.subjectId, item);
  }
  const scope = record.data?.scope || accounts.map(item => ({ accountId: item.id, name: item.name, code: item.code,
    currency: item.allowedCommodityCodes[0], type: item.type }));
  const previous = record.data ? byAccount(record.data.balances.map(row => ({ ...row, observedDate: record.data.observedDate }))) : earlier;
  return <Panel title="Latest balances" sectionKey="latest-balances" className="living-balance-workbench"
    action={recording && <Button type="button" disabled={fc.busy} onClick={() => {
      if (fc.canLeave()) { fc.clean(dirtyScope); onClose(); }
    }}>Cancel recording</Button>}>
    {recording ? <>
      <form className="living-batch-date" onSubmit={event => {
        event.preventDefault();
        if (chosenDate !== day && fc.canLeave()) { fc.clean(dirtyScope); setDay(chosenDate); }
      }}><Field label="Observation date for all accounts"><input name="batchDate" type="date" value={chosenDate} required max={shanghaiDate()} autoFocus
        disabled={fc.busy} onChange={event => setChosenDate(event.target.value)}/></Field>
        {chosenDate !== day && <Button type="submit" disabled={fc.busy}>Load date</Button>}
        <p>Open each row to enter its new balance and source. All rows use {day} (Asia/Shanghai).</p>
      </form>
      {read.loading && <p role="status">Loading applicable accounts…</p>}
      {read.error && <p role="alert">{read.error} <Button type="button" onClick={read.reload}>Retry</Button></p>}
      {read.data && <BalanceBatchForm key={`${day}/${read.data.scopeRevision}/${read.data.draftRevision}`} fc={fc}
        day={day} data={read.data} earlier={earlier} reload={read.reload} onClose={onClose} pendingDate={chosenDate !== day}/>}
    </> : <>
      {record.error ? <p role="alert">{record.error} <Button type="button" onClick={record.reload}>Retry</Button></p> : record.loading ?
        <p role="status">Loading published balances…</p> : <BalanceRows scope={scope} previous={previous}/>}
    </>}
  </Panel>;
}

export function PublishedLivingRecords({ fc, openRecord, earlierHistory }) {
  const [selected, select] = useState(null);
  const [showEarlier, setShowEarlier] = useState(false);
  const historyId = useId();
  const read = useLedgerRead(fc, selected ? `/living-records/${encodeURIComponent(selected)}` : null);
  const history = fc.data.livingRecords || [];
  const owner = fc.data.financeSettings?.reportingPartyId;
  const latest = history.find(item => item.ownerPartyId === owner && history.find(row => row.observedDate === item.observedDate).id === item.id);
  return <Panel title="Published Living records" sectionKey="published-records" description={latest ? `Latest complete record · ${latest.observedDate} · revision ${latest.revision}` :
    'Publish a complete record to start tracking changes across accounts.'}
    action={earlierHistory && <Button type="button" aria-expanded={showEarlier} aria-controls={historyId}
      onClick={() => setShowEarlier(open => !open)}>{showEarlier ? 'Hide earlier observations' : 'View earlier observations'}</Button>}>
    {earlierHistory && <section id={historyId} hidden={!showEarlier} className="legacy-reconciliation" aria-label="Earlier Living observations">
      {showEarlier && <><h3>Earlier Living observations</h3><p>Read-only account history. Month-end rows carry the original month and no actual observation date.</p>
        {earlierHistory}</>}
    </section>}
    <Table caption="Complete records and earlier revisions" rows={history} rowKey="id" columns={[
      ['observedDate', 'Record date'], ['revision', 'Revision'], ['reason', 'Correction reason'],
      ['detail', 'Details', item => <div className="actions"><Button type="button" onClick={() => select(item.id)}>View balances</Button>
        {history.find(row => row.observedDate === item.observedDate).id === item.id && <Button type="button" disabled={fc.busy || fc.readonly}
          onClick={() => {
            if (!fc.canLeave()) return;
            fc.clean(dirtyScope);
            openRecord(item.observedDate);
            document.querySelector('#main-content [data-section-key="latest-balances"]')?.scrollIntoView({ block: 'start' });
          }}>Revise this date</Button>}</div>],
    ]}/>
    {selected && <Dialog title="Published Living record" onClose={() => select(null)}>
      {read.loading && <p role="status">Loading record…</p>}
      {read.error && <p role="alert">{read.error}</p>}
      {read.data && <><p>{read.data.observedDate} · revision {read.data.revision}</p>
        <Table controls={false} caption="Published account balances" rowKey="accountId" rows={read.data.scope.map(account => ({
          ...account, ...read.data.balances.find(row => row.accountId === account.accountId),
        }))} columns={[
          ['name', 'Account'], ['type', 'Type'], ['currency', 'Currency'], ['amount', 'Balance'], ['source', 'Source'],
          ['note', 'Note', row => row.note ? <details><summary>View note</summary><p className="note-text">{row.note}</p></details> : '—'],
        ]}/>
      </>}
    </Dialog>}
  </Panel>;
}
