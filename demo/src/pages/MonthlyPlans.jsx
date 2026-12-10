import React, { useRef, useState } from 'react';
import { id, localDate } from '../api.js';
import { selectedRecordedMonth } from '../navigation.js';
import { dueSchedule } from '../planSchedule.js';
import { orderedRecords } from '../records.js';
import { Button, Dialog, DialogError, Field, Help, ListControls, MonthPicker, Panel, Select, Table } from '../components.jsx';
import { useLedgerRead } from '../state.jsx';
import LivingUpgradeNotice from '../LivingUpgradeNotice.jsx';
import PlanVersionHistoryCharts from './PlanVersionHistoryCharts.jsx';

const draftScope = 'cf-plan-update', editorScope = 'cf-plan-editor';
const cashFlowLabel = kind => kind === 'income' ? 'CF inflow' : 'CF outflow';

function PlanEditor({ fc, item, categories, onStage, onClose }) {
  const initial = item || { amount: '', kind: 'income', dayOfMonth: 1, startDate: localDate(), recurringMonthly: true, category: '' };
  const [category, setCategory] = useState(categories.includes(initial.category) ? initial.category : '');
  const [interval, setInterval] = useState(initial.recurringMonthly ? String(initial.repeatEveryMonths || 1) : 'once');
  const [startDate, setStartDate] = useState(initial.startDate);
  const [dueDay, setDueDay] = useState(initial.dayOfMonth);
  const [error, setError] = useState(null);
  const dirty = useRef(false);
  const currencies = (fc.data.commodities || []).filter(value => value.kind === 'currency' && value.status === 'active');
  const currencyOptions = currencies.map(value => ({ value: value.code, label: value.code }));
  if (initial.commodityCode && !currencies.some(value => value.code === initial.commodityCode)) {
    currencyOptions.unshift({ value: initial.commodityCode, label: `${initial.commodityCode} (inactive)` });
  }
  const close = () => {
    fc.clean(editorScope);
    onClose();
  };
  const submit = event => {
    event.preventDefault();
    if (fc.busy || fc.readonly) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const name = values.name.trim(), categoryName = values.category?.trim();
    const activeCurrency = currencies.some(value => value.code === values.commodityCode);
    if (!name || !categoryName || !activeCurrency) {
      setError({ error: true, text: !name ? 'Enter a plan name.' : !categoryName ? 'Enter a category name.' : 'Choose an active currency.' });
      return;
    }
    onStage({ ...values, name: values.name, category: categoryName, id: item?.id ?? id('plan'),
      dayOfMonth: Number(values.dayOfMonth || initial.dayOfMonth), recurringMonthly: interval !== 'once',
      repeatEveryMonths: interval === 'once' ? 1 : Number(interval) });
    close();
  };
  return <Dialog title={item ? 'Edit cash-flow plan' : 'Add cash-flow plan'} onClose={() => {
    if (!dirty.current || confirm('Discard unsaved changes to this plan?')) close();
  }}>
    <DialogError notice={error}/>
    <form className="monthly-plan-form" onChangeCapture={() => {
      dirty.current = true; fc.markDirty(editorScope); setError(null);
    }} onSubmit={submit}><fieldset disabled={fc.busy || fc.readonly}><div className="form-grid">
    <Field label="Name"><input name="name" required defaultValue={initial.name || ''}/></Field>
    <Select label="Cash flow" name="kind" defaultValue={initial.kind} options={[{ value: 'income', label: 'CF inflow' }, { value: 'expense', label: 'CF outflow' }]}/>
    <Field label="Planned amount"><input name="amount" required inputMode="decimal" defaultValue={initial.amount}/></Field>
    <Select label="Currency" name="commodityCode" defaultValue={initial.commodityCode || currencies[0]?.code} options={currencyOptions}/>
    <Select label="Category" name={category ? 'category' : undefined} value={category} onChange={setCategory} options={[{ value: '', label: 'New category…' }, ...categories.map(value => ({ value, label: value }))]}/>
    {!category && <Field label="New category"><input name="category" required defaultValue={initial.category} placeholder="e.g. Salary or Housing"/></Field>}
    <Select label="Repeat interval" value={interval} onChange={setInterval} options={[{ value:'1',label:'Monthly' },{ value:'3',label:'Quarterly' },{ value:'6',label:'Semi-annual' },{ value:'12',label:'Annual' },{ value:'once',label:'One time' }]}/>
    <Field label="Start date" help={interval === 'once' ? 'The date of the single occurrence.' :
      'The earliest eligible date. Its month sets the schedule for quarterly, semi-annual and annual plans.'}>
      <input name="startDate" type="date" required value={startDate} onChange={event => setStartDate(event.target.value)}/>
    </Field>
    {interval !== 'once' && <Field label="Due day of month" help="Choose 1–31. Shorter months use their last day. A due day before the start date moves the first occurrence to the next scheduled month.">
      <input name="dayOfMonth" type="number" min="1" max="31" required value={dueDay} onChange={event => setDueDay(event.target.value)}/>
    </Field>}
    {interval !== 'once' && Number(dueDay) >= 1 && Number(dueDay) <= 31 &&
      <p className="plan-due-preview" aria-live="polite">{dueSchedule({ recurringMonthly: true,
        startDate, dayOfMonth: Number(dueDay), repeatEveryMonths: Number(interval) })}</p>}
    <Field label="Note"><textarea name="note" rows={2} maxLength={4000} defaultValue={initial.note || ''}/></Field>
    </div><p className="form-boundary">Forecast only. Save to the draft, then select Confirm on the plan list.</p>
      <div className="actions"><Button type="submit" primary>Save to draft</Button></div>
    </fieldset></form>
  </Dialog>;
}

function planChanges(draft) {
  const original = new Map(draft.original.map(item => [item.id, item]));
  const ids = new Set(draft.plans.map(item => item.id));
  return {
    expectedVersion: draft.expectedVersion,
    add: draft.plans.filter(item => !original.has(item.id)),
    edit: draft.plans.filter(item => original.has(item.id) &&
      Object.entries(item).some(([key, value]) => value !== original.get(item.id)[key])),
    remove: draft.original.filter(item => !ids.has(item.id)).map(item => item.id),
  };
}

const totalColumns = [['currency', 'Currency'], ['inflow', 'CF inflow'], ['outflow', 'CF outflow'], ['net', 'Planned net']];

function CategoryTotals({ report, effective, plans }) {
  const [query, setQuery] = useState(''), [sort, setSort] = useState('category'), [descending, setDescending] = useState(false);
  const categories = [...new Set((report?.categories || []).map(item => item.category))].map(category => ({ category }));
  const names = new Map(plans.map(plan => [plan.id, plan.name]));
  const occurrences = row => {
    const items = (report?.occurrences || []).filter(item => item.currency === row.currency &&
      (row.category === undefined || item.category === row.category));
    const counts = new Map();
    for (const item of items) {
      const title = row.category === undefined ? item.category || 'Uncategorized' :
        `${names.get(item.planId) || item.planId} (${cashFlowLabel(item.kind)})`;
      counts.set(title, (counts.get(title) || 0) + 1);
    }
    const category = row.category === undefined ? 'all categories' : row.category || 'Uncategorized';
    return <span className="plan-occurrence-count">{row.count}{items.length > 0 &&
      <Help label={`Occurrences in ${category} · ${row.currency}`}>
        {[...counts].map(([title, count]) => `${title} × ${count}`).join(' + ')}
      </Help>}
    </span>;
  };
  const columns = [...totalColumns, ['count', 'Occurrences', occurrences]];
  return <Panel sectionKey="totals" title="Scheduled category totals" description="Forecasts for the selected month. Plan-list filters leave these totals intact. Each currency has its own total.">
    {!report ? <p>Plan totals are not available.</p> : <>
      {report.version != null && <p>CF plan v{report.version} · Latest confirmed forecast</p>}
      <Table caption="All scheduled plans by currency" rows={report.currencies} columns={columns}/>
      <ListControls label="Categories" columns={[[ 'category', 'Category' ]]} sort={sort} setSort={setSort} descending={descending} setDescending={setDescending} query={query} setQuery={setQuery}/>
      <div className="account-stack">{orderedRecords(categories, [[ 'category', 'Category' ]], sort, descending, query).map(({ category }) => <section className="t-account-card" key={category}>
        <h3>{category || 'Uncategorized'}</h3><Table controls={false} caption={`${category || 'Uncategorized'} forecast`}
          rows={report.categories.filter(item => item.category === category)} columns={columns}/>
      </section>)}</div>
      {effective && <details className="settings-fold"><summary>Plan effective on each due date</summary>
        <p>{effective.versions.map(version => `v${version}`).join(', ') || 'No effective version'}
          {effective.covered === false && ' · Some dates lack plan history'}</p>
        <Table controls={false} caption="Effective schedule totals" rows={effective.categories}
          columns={[[ 'category', 'Category' ], ...totalColumns, ['count', 'Occurrences']]}/>
      </details>}
    </>}
  </Panel>;
}

function PlanHistory({ fc, history, updating }) {
  const [selected, setSelected] = useState(null);
  const read = useLedgerRead(fc, selected ? `/cf-plan-versions/${selected.version}` : null);
  const forecastMonth = selectedRecordedMonth(fc.route);
  if (!history) return null;
  return <Panel sectionKey="version-history" title="Plan version history" description={`Restoring an earlier plan appends v${history.currentVersion + 1}. Previous versions stay archived and their scheduled history is retained.`}>
    <PlanVersionHistoryCharts fc={fc} month={forecastMonth}/>
    <Table controls={false} caption="Cash-flow plan versions" rows={history.versions} rowKey="version" columns={[
      ['version', 'Version', row => `v${row.version}`], ['effectiveDate', 'Effective date'],
      ['status', 'Status', row => row.status === 'current' ? 'Current' : 'Archived'],
      ['action', 'Change', row => row.restoredFrom ? `Restored from v${row.restoredFrom}` : row.action],
      ['details', 'Review', row => <Button type="button" onClick={() => { fc.setNotice(null); setSelected({ version: row.version, reviewedHead: history.currentVersion }); }}>
        {row.status === 'current' ? `View v${row.version}` : `View or restore v${row.version}`}</Button>],
    ]}/>
    {selected && <Dialog title={`Cash-flow plan v${selected.version}`} dismissible={!fc.busy} onClose={() => setSelected(null)}>
      {read.error && <p role="alert">{read.error}</p>}
      {read.loading && <p role="status">Loading version…</p>}
      {read.data && <>
        <p>Effective {read.data.effectiveDate} · {read.data.status} · {read.data.plans.length} planned items</p>
        <Table rows={read.data.plans} caption="Plans in this version" rowKey="id" columns={[
          ['name', 'Name'], ['kind', 'Cash flow', item => cashFlowLabel(item.kind)], ['amount', 'Amount'], ['commodityCode', 'Currency'],
          ['category', 'Category'], ['startDate', 'Start date'], ['dayOfMonth', 'Due schedule', dueSchedule],
          ['repeatEveryMonths', 'Frequency', item => item.recurringMonthly ? `Every ${item.repeatEveryMonths} month(s)` : 'One time'],
        ]}/>
        {selected.version < history.currentVersion && <div className="actions report-actions"><Button primary disabled={updating || fc.busy || fc.readonly} onClick={async () => {
          if (!confirm(`Restore v${selected.version} as v${selected.reviewedHead + 1}?`)) return;
          if (await fc.ledger(`/cf-plan-versions/${selected.version}/restore`, { method: 'POST', body: { expectedVersion: selected.reviewedHead } }, 'Plan restored as a new version.')) {
            setSelected(null);
          }
        }}>Restore as a new version</Button></div>}
      </>}
      <DialogError notice={fc.notice}/>
    </Dialog>}
  </Panel>;
}

export default function MonthlyPlans({ fc }) {
  const preview = fc.data.planPreview;
  const plans = preview?.plans ?? fc.data.plans ?? [], report = preview || fc.data.planReport;
  const history = fc.data.planHistory, currentVersion = history?.currentVersion;
  const [draft, setDraft] = useState(null), [editor, setEditor] = useState(null);
  const [category, setCategory] = useState(''), [kind, setKind] = useState('');
  const disabled = fc.busy || fc.readonly, displayedPlans = draft?.plans ?? plans;
  const categories = [...new Set(displayedPlans.map(item => item.category).filter(Boolean))].sort();
  const categoryFilter = categories.includes(category) ? category : '';
  const changes = draft && planChanges(draft);
  const pending = changes ? changes.add.length + changes.edit.length + changes.remove.length : 0;
  const pendingIds = new Set(changes && [...changes.add, ...changes.edit].map(item => item.id));
  const beginUpdate = async () => {
    fc.setNotice(null);
    // Read the plans from the same immutable version that Confirm will check.
    const snapshot = currentVersion ? (await fc.run((api, workspaceId) => (
      api.ledger(workspaceId, `/cf-plan-versions/${currentVersion}`)
    ), null, { write: false, reload: false }))?.data : { version: null, plans };
    if (snapshot) setDraft({ original: snapshot.plans, plans: snapshot.plans, expectedVersion: snapshot.version });
  };
  const stage = nextPlans => {
    const next = { ...draft, plans: nextPlans };
    const { add, edit, remove } = planChanges(next);
    if (add.length || edit.length || remove.length) fc.markDirty(draftScope);
    else fc.clean(draftScope);
    setDraft(next);
  };
  const closeUpdate = () => { fc.clean(draftScope); setDraft(null); };
  const confirmUpdate = async () => {
    if (!pending || disabled) return;
    const completed = await fc.run(async (api, workspaceId) => {
      const result = await api.ledger(workspaceId, '/cf-plans/confirm', { method: 'POST', body: changes });
      fc.setNotice({ text: result ? 'Cash-flow plan update confirmed.' : 'No changes to save.' });
      return true;
    }, null);
    if (completed) closeUpdate();
  };
  const rows = displayedPlans.filter(item => (!categoryFilter || item.category === categoryFilter) && (!kind || item.kind === kind)).map(item => {
    const occurrence = report?.occurrences.find(value => value.planId === item.id);
    return { ...item, pending: pendingIds.has(item.id), dueDate: occurrence?.dueDate, scheduledAmount: occurrence?.amount,
      nextDueDate: preview?.nextDueDates?.[item.id] };
  });
  return <>
    <Panel sectionKey="manage" title="Manage plans" description="Forecast expected inflows and outflows on a monthly, quarterly, semi-annual, annual or one-time schedule."
      action={<div className="actions plan-update-actions">
        <Button type="button" primary={!draft} disabled={disabled || !!draft} onClick={beginUpdate}>Update plan</Button>
        <Button type="button" disabled={disabled || !draft} onClick={() => setEditor({ item: null })}>Add plan</Button>
        <Button type="button" primary={pending > 0} disabled={disabled || !pending} onClick={confirmUpdate}>Confirm</Button>
        {draft && <Button type="button" disabled={fc.busy} onClick={() => {
          if (!pending || confirm('Discard all unconfirmed cash-flow plan changes?')) { fc.setNotice(null); closeUpdate(); }
        }}>Cancel update</Button>}
      </div>}>
      {history && <div className="living-batch-toolbar">
        <p><strong>Current CF plan v{currentVersion}</strong> · Effective {history.versions[0].effectiveDate} · {history.versions.length - 1} archived</p>
        <Button type="button" onClick={() => document.querySelector('#main-content [data-section-key="version-history"]')?.scrollIntoView({
          behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
        })}>View version history</Button>
      </div>}
      {draft && <p role="status">{pending ? `${pending} pending ${pending === 1 ? 'change' : 'changes'}. Totals still use the confirmed plans.` : 'Add, edit, or delete a plan to enable Confirm.'}</p>}
      <MonthPicker fc={fc} value={selectedRecordedMonth(fc.route)} label="Forecast month"/>
      <div className="plan-filters"><Select label="Category filter" value={categoryFilter} onChange={setCategory} options={[{ value: '', label: 'All categories' }, ...categories.map(value => ({ value, label: value }))]}/><Select label="Cash flow filter" value={kind} onChange={setKind} options={[{ value: '', label: 'All flows' }, { value: 'income', label: 'CF inflow' }, { value: 'expense', label: 'CF outflow' }]}/></div>
      <Table caption="Cash-flow plans" rows={rows} rowKey="id" columns={[
        ['name', 'Name', item => item.pending ? <>{item.name}<small>Pending confirmation</small></> : item.name],
        ...(draft ? [['actions', 'Actions', item => <div className="actions">
          <Button type="button" disabled={disabled} aria-label={`Edit ${item.name}`} onClick={() => setEditor({ item })}>Edit</Button>
          <Button type="button" danger disabled={disabled} aria-label={`Delete ${item.name}`} onClick={() => {
            if (confirm(`Remove "${item.name}" from the cash-flow plan?`)) stage(displayedPlans.filter(plan => plan.id !== item.id));
          }}>Delete</Button>
        </div>]] : []),
        ['category', 'Category'], ['kind', 'Cash flow', item => cashFlowLabel(item.kind)], ['amount', 'Planned amount'], ['commodityCode', 'Currency'],
        ['repeatEveryMonths', 'Repeat interval', item => item.recurringMonthly ? ({1:'Monthly',3:'Quarterly',6:'Semi-annual',12:'Annual'})[item.repeatEveryMonths || 1] : 'One time'],
        ['dayOfMonth', 'Due schedule', dueSchedule], ['startDate', 'Start date'],
        ['dueDate', 'Scheduled this month', item => {
          if (item.pending) return 'Pending confirmation';
          if (item.dueDate) return `${item.dueDate} · ${item.scheduledAmount}`;
          if (item.nextDueDate) {
            // The first month's nominal due date can precede an item's start.
            const startsAfterDueDay = item.recurringMonthly && item.startDate >= preview.startDate && item.startDate <= preview.endDate;
            return <>Next {item.nextDueDate}<small className="plan-schedule-reason">
              {startsAfterDueDay ? 'Start date follows this month’s due date' : 'No occurrence this month'}
            </small></>;
          }
          return report ? 'No occurrence this month' : 'Forecast unavailable';
        }],
        ['note', 'Note', item => item.note ? <details><summary>Note</summary><p className="note-text">{item.note}</p></details> : '—'],
      ]}/>
    </Panel>
    {editor && <PlanEditor fc={fc} item={editor.item} categories={categories} onClose={() => setEditor(null)} onStage={item => {
      stage(editor.item ? displayedPlans.map(plan => plan.id === item.id ? item : plan) : [...displayedPlans, item]);
    }}/>}
    <CategoryTotals report={report} effective={fc.data.versionedPlanReport} plans={plans}/>
    {history ? <PlanHistory fc={fc} history={history} updating={!!draft}/> : <Panel title="Plan version history" sectionKey="version-history">
      <LivingUpgradeNotice fc={fc} feature="Cash-flow plan history and rollback"/>
    </Panel>}
  </>;
}
