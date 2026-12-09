import React, { useState } from 'react';
import LivingUpgradeNotice from '../LivingUpgradeNotice.jsx';
import Galaxy from '../Galaxy.jsx';
import { earlierBalanceDates } from '../SnapshotHistory.jsx';
import { Button, Empty, Field, Help, MonthPicker, Select, Table } from '../components.jsx';
import { monthRange, planPreviewPath, shanghaiDate } from '../navigation.js';
import { dueSchedule } from '../planSchedule.js';
import { useLedgerRead } from '../state.jsx';
import { PersonalOverview } from './PersonalFinance.jsx';
import OverviewBarChart, { overviewAmount } from './OverviewBarChart.jsx';
import OverviewLineChart, { earlierSeriesIds } from './OverviewLineChart.jsx';

const value = item => item ?? 'Unknown';
const timestampFormat = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit',
  day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
function recordedTime(raw) {
  if (!raw) return 'Unknown';
  const instant = new Date(raw);
  if (Number.isNaN(instant.valueOf())) return raw;
  const parts = Object.fromEntries(timestampFormat.formatToParts(instant).map(part => [part.type, part.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second} UTC+8`;
}

export { monthRange };

const balanceOf = living => living.balance || living.assets;
const earlierGroup = (item, key) => {
  const pair = item.earlierLiving?.[key];
  return pair?.closing.knownSubtotal == null ? null : pair;
};
const missingValuationLabel = data => data.missingValuations > 0
  ? `${data.missingValuations} ${data.missingValuations === 1 ? 'asset lacks' : 'assets lack'} a confirmed valuation at the cutoff`
  : undefined;
const statsOf = item => [
  { name: 'Living balances', key: 'livingAsset', tone: 'living', ...item.living.assetStatistics },
  { name: 'Living liabilities', key: 'livingLiability', tone: 'living', ...item.living.liabilityStatistics },
  { name: item.movement ? 'Investment cash' : 'Investment entries', key: 'investment', tone: 'investment', ...item.investment.statistics },
];
const formulaFor = (item, key, statistic) => item.movement ? ({
  Sum: 'Σ adjacent balance changes', Mean: 'Σ adjacent balance changes / n',
  Variance: 'Σ (adjacent balance change − mean change)² / (n − 1)',
})[statistic] : item.formulas?.[key + statistic];

function Summary({ label, tone, rows }) {
  const formula = rows.map(row => `${row.currency}: ${row.formula || 'Formula unavailable'}`).join(' · ');
  return <div className="overview-metric" data-tone={tone}><dt title={formula}>{label}<Help label={`${label} formula`}>{formula}</Help></dt>
    <dd>{rows.map(row => <div className="overview-metric-currency" key={row.currency}>
      <div className="overview-metric-value" title={row.formula}><span className="overview-unit">{row.currency}</span><strong data-long={overviewAmount(row.amount).length > 18 || undefined}>{overviewAmount(row.amount)}</strong>
        {row.partial && <span className="overview-partial" title={row.partialReason}
          aria-label={row.partialReason ? `Partial. ${row.partialReason}` : undefined}>Partial</span>}</div>
      {row.earlierDates && <small>Earlier observations · {row.earlierDates}</small>}
      {row.detail && <small>{row.detail}</small>}
      {row.hasChange && <small className="overview-delta" title={row.changeFormula}><span className="overview-delta-value">Δ&nbsp;<strong>{overviewAmount(row.change, true)}</strong></span>{' '}
        <span className="overview-delta-basis">{(row.comparisonLabel || (tone === 'living' ? 'vs prior records' : 'last cash entry'))
          .split(/(\b\d{4}-\d{2}(?:-\d{2})?\b)/).map((part, index) =>
            index % 2 ? <time key={index} dateTime={part}>{part}</time> : part)}</span>
        {row.comparisonSource && <span className="overview-delta-source">{row.comparisonSource}</span>}</small>}
      {row.retained?.knownSubtotal != null && <small className="overview-retained">
        <span>Earlier observations{!row.retained.complete && ' · Partial'}</span>
        <span><strong>{overviewAmount(row.retained.knownSubtotal)}</strong> · {earlierBalanceDates(row.retained)}</span>
      </small>}
    </div>)}</dd></div>;
}

function AccountShares({ item }) {
  const [category, setCategory] = useState('');
  const history = item.chartHistory || item.history;
  const earlier = earlierSeriesIds(history);
  const byCategory = new Map();
  for (const row of history?.series || []) {
    if (row.kind !== 'total') continue;
    const measure = row.category === 'living-balance' ? 'balance' : 'liabilities';
    if (!byCategory.has(row.category) || earlier.has(row.id) === !!earlierGroup(item, measure)) {
      byCategory.set(row.category, row);
    }
  }
  const totals = [...byCategory.values()];
  const selected = byCategory.get(category) || byCategory.get('living-balance') || totals[0];
  const options = totals.map(row => ({ value: row.category, label: row.name }));
  const rows = (history?.series || []).filter(row => row.kind === 'account' && row.category === selected?.category &&
    earlier.has(row.id) === earlier.has(selected.id)).map(row => ({
    id: row.id, label: row.name, amount: row.sharePercent, tone: row.segment,
    detail: `${overviewAmount(row.points.at(-1))} ${item.currency}`,
    formula: `(${row.name}) / (${selected?.formula || '∅'}) × 100%`,
  }));
  return <OverviewBarChart title="Account shares" unit="%" axisMax={100} tone="living" rows={rows}
    help={selected ? `Account balance / (${selected.formula}) × 100%` : 'No eligible accounts'}
    controls={<Select label="Share accounts" value={selected?.category || ''} onChange={setCategory}
      options={options} disabled={!totals.length}/>}/>;
}

function CurrencyCharts({ item, preview, forecast }) {
  const [statistic, setStatistic] = useState(item.movement ? 'sampleVariance' : 'mean');
  const { currency, formulas = {} } = item;
  const plans = preview === undefined ? item.plans : forecast || {};
  const inflow = preview ? `Scheduled inflow in v${preview.version}` : preview === null ? null : formulas.planInflow;
  const outflow = preview ? `Scheduled outflow in v${preview.version}` : preview === null ? null : formulas.planOutflow;
  const statisticName = { mean: 'Mean', sum: 'Sum', sampleVariance: 'Variance' }[statistic];
  return <section className="overview-currency-charts" aria-label={`Charts in ${currency}`}>
    <h2 className="overview-currency-heading">{currency}</h2><div className="overview-chart-grid">
      <OverviewLineChart history={item.chartHistory || item.history} unit={currency} published={!!item.movement}/>
      <AccountShares item={item}/>
      <OverviewBarChart title="Cash-flow plan" unit={currency} tone="living" rows={[
        { label: 'Inflow', amount: plans.inflow, formula: inflow, detail: plans.covered === false ? 'Plan history incomplete' : plans.count == null ? null : `${plans.count} scheduled occurrences` },
        { label: 'Outflow', amount: plans.outflow, formula: outflow, detail: 'Scheduled outflow' },
        { label: 'Net', amount: plans.net, formula: preview === undefined ? formulas.plannedNet : 'Inflow − outflow', detail: 'Inflow − outflow' },
      ]} help={`(${inflow || '∅'}) − (${outflow || '∅'})`}/>
      <OverviewBarChart title={item.movement ? 'Balance changes' : 'Recorded amounts (legacy)'} unit={statistic === 'sampleVariance' ? `${currency}²` : currency} variant="dot"
        rows={statsOf(item).map(row => ({ label: row.name, amount: row[statistic], tone: row.tone,
          formula: formulaFor(item, row.key, statisticName), detail: row.count == null ? 'No available statistics' : `${row.count} samples · ${statisticName.toLowerCase()}` }))}
        controls={<div className="overview-statistic" role="group" aria-label={`Statistic in ${currency}`}>{[['mean', 'Mean'], ['sum', 'Sum'], ['sampleVariance', 'Variance']].map(([key, label]) =>
          <button type="button" key={key} aria-pressed={statistic === key} onClick={() => setStatistic(key)}>{label}</button>)}</div>}
        help={statsOf(item).map(row => `${row.name}: ${formulaFor(item, row.key, statisticName) || 'Formula unavailable'}`).join(' · ')}/>
    </div>
  </section>;
}

export function OverviewResults({ report, planPreview, selectedCurrency = 'all', currencyCodes = report.currencies.map(item => item.currency) }) {
  const [paused, setPaused] = useState(false);
  if (!currencyCodes.length) return <Empty>No recorded balances, plans or posted entries for this selection.</Empty>;
  const byCurrency = new Map(report.currencies.map(item => [item.currency, item]));
  const forecasts = new Map(planPreview?.currencies.map(item => [item.currency, item]));
  const selected = (currencyCodes.includes(selectedCurrency) ? [selectedCurrency] : currencyCodes).map(currency => byCurrency.get(currency) ||
    { currency, living: { assets: {}, liabilities: {} }, plans: {}, investment: {}, movement: report.basis ? {} : null });
  const metrics = [
    ['Living balance', 'living', 'livingBalance', item => ({ ...balanceOf(item.living), amount: balanceOf(item.living).knownSubtotal, change: balanceOf(item.living).lastChange, hasChange: true })],
    ['Living assets', 'living', 'livingAssets', item => ({ ...item.living.totalAssets, amount: item.living.totalAssets?.knownSubtotal })],
    ['Living liabilities', 'living', 'livingLiabilities', item => ({ ...item.living.liabilities, amount: item.living.liabilities.knownSubtotal, change: item.living.liabilities.lastChange, hasChange: true })],
    ['Planned net', 'living', 'plannedNet', item => {
      if (planPreview === undefined) return { amount: item.plans.net, detail: item.plans.covered === false ? 'Plan history incomplete' : '' };
      return { amount: forecasts.get(item.currency)?.net,
        detail: planPreview ? `CF plan v${planPreview.version} · Forecast` : 'Latest forecast unavailable',
        formula: 'Scheduled CF inflow − scheduled CF outflow' };
    }],
    ['Investment cash', 'investment', 'investmentCash', item => ({ amount: item.investment.cashBalance, change: item.investment.lastCashChange, hasChange: true })],
  ];
  return <>
    <div className="overview-period-line">
      <p className="overview-period">{report.basis === 'record' ? `Latest records through ${report.endDate}` : `${report.startDate} – ${report.endDate}`}
        {selected.length > 1 && <span>Currencies shown separately · no FX conversion</span>}</p>
      <Button type="button" className="overview-motion-toggle" aria-label={paused ? 'Resume starfield' : 'Pause starfield'}
        title={paused ? 'Resume starfield' : 'Pause starfield'} onClick={() => setPaused(value => !value)}>
        <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d={paused ? 'M6 4l6 4-6 4z' : 'M6 4v8m4-8v8'}
          fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
      </Button>
    </div>
    {report.investmentStatus === 'blocked' && <p role="alert">Investment totals are unavailable because a posted date or account classification needs review.</p>}
    <div className="overview-summary-surface">
      <Galaxy className="overview-galaxy" aria-hidden="true" disableAnimation={paused}
        starSpeed={0.38} speed={0.8} rotationSpeed={0.018} intro={false} clickWarp={false} dpr={1}/>
      <dl className="overview-metrics" aria-label={`Summary in ${selected.map(item => item.currency).join(' and ')}`}>
      {metrics.map(([label, tone, key, read]) => <Summary key={key} label={label} tone={tone} rows={selected.map(item => {
        const data = read(item);
        const name = ({livingBalance: 'balance', livingAssets: 'balance', livingLiabilities: 'liabilities', investmentCash: 'investmentCash'})[key];
        const earlier = earlierGroup(item, name);
        const isAssets = key === 'livingAssets';
        const group = isAssets ? item.earlierTotalAssets : earlier?.closing;
        if (earlier && group) {
          return { currency: item.currency, amount: group.knownSubtotal, partial: !group.complete,
            partialReason: missingValuationLabel(group),
            earlierDates: earlierBalanceDates(earlier.closing),
            formula: isAssets ? item.formulas?.earlierLivingAssets : earlier.formula,
            hasChange: !isAssets && earlier.delta != null, change: earlier.delta,
            changeFormula: 'Closing per-account subtotal − opening per-account subtotal',
            comparisonLabel: earlier.delta != null ? `from ${earlierBalanceDates(earlier.opening)}` : '' };
        }
        const measure = item.movement?.[name];
        const mixed = measure?.delta == null ? item.earlierToPublished?.[name] : null;
        const noPriorPublished = report.basis === 'record' && tone === 'living' && measure?.closing != null && !measure.startDate;
        const dates = measure?.startDate && measure?.endDate
          ? (name === 'investmentCash' && report.basis === 'record' && measure.startDate === measure.endDate
            ? `Same-day entries · ${measure.endDate}` : `${measure.startDate} → ${measure.endDate}`)
          : noPriorPublished ? 'No prior published record' : 'Comparison unavailable';
        const showChange = data.hasChange && (item.movement ? !!measure : data.change != null);
        return { ...data, hasChange: showChange, currency: item.currency, partial: data.complete === false && data.amount != null,
          retained: isAssets ? null : item.retainedLiving?.[name]?.closing,
          partialReason: missingValuationLabel(data),
          formula: data.formula || item.formulas?.[key],
          ...(mixed ? {
            change: mixed.delta,
            changeFormula: `Published ${overviewAmount(mixed.closing)} − earlier ${overviewAmount(mixed.opening.knownSubtotal)}`,
            comparisonLabel: `${earlierBalanceDates(mixed.opening)} → ${mixed.endDate}`,
            comparisonSource: 'Earlier → Published',
          } : {
            changeFormula: measure ? 'Closing balance − opening balance for comparable records' : item.formulas?.[key + 'Delta'],
            comparisonLabel: measure ? `${measure.coverage === 'estimated' ? 'Estimated · ' : measure.coverage === 'scope-changed' ? 'Scope changed · ' : ''}${dates}` : data.comparisonLabel,
          }) };
      })}/>) }
      </dl>
    </div>
    {planPreview && <details className="overview-readouts">
      <summary>CF plan v{planPreview.version} · Latest confirmed forecast</summary>
      <p>{planPreview.startDate} → {planPreview.endDate} · Version effective {planPreview.effectiveDate}</p>
      <Table caption={`CF plan v${planPreview.version}`} rowKey="id"
        rows={planPreview.plans.filter(plan => selected.some(item => item.currency === plan.commodityCode))}
        columns={[[ 'name', 'Name' ], ['category', 'Category'], ['kind', 'Cash flow', plan => plan.kind === 'income' ? 'CF inflow' : 'CF outflow'],
          ['amount', 'Planned amount'], ['commodityCode', 'Currency'], ['startDate', 'Start date'], ['dayOfMonth', 'Due schedule', dueSchedule]]}/>
    </details>}
    {selected.map(item => <CurrencyCharts key={item.currency} item={item} preview={planPreview} forecast={forecasts.get(item.currency)}/>)}
    <section className="overview-section"><h2>Largest records</h2><div className="overview-largest">
      {['living', 'investment'].map(tone => <div key={tone} data-tone={tone}>
        <h3>{tone === 'living' ? 'Living' : 'Investment'}</h3>{selected.map(item => {
          const record = item[tone].largest;
          return <div className="overview-largest-item" key={item.currency}>{record ? <>
            <div className="overview-largest-record"><strong>{record.name}</strong><span>{overviewAmount(record.amount)} <small>{item.currency}</small></span></div>
            <p>{record.date}{record.type ? ` · ${record.type}` : ''}</p></> :
            <p>{item.currency} · {tone === 'living' && report.basis ? 'No published record in this selection' : 'None in this selection'}</p>}</div>;
        })}
      </div>)}
    </div></section>
    <details className="overview-readouts"><summary>Data &amp; calculations</summary>
      {selected.map(item => {
        if (!byCurrency.has(item.currency)) return <p key={item.currency}>{item.currency} · No data for this selection.</p>;
        const earlier = earlierGroup(item, 'balance');
        const balance = earlier?.closing || balanceOf(item.living);
        const assetTotal = item.earlierTotalAssets || item.living.totalAssets;
        return <React.Fragment key={item.currency}>
        <Table caption={`Statistics in ${item.currency}`} rows={statsOf(item)} controls={false} columns={[
          ['name', item.movement ? 'Balance changes' : 'Recorded values'], ['count', 'Count', row => value(row.count)],
          ...[['sum', 'Sum'], ['mean', 'Mean'], ['sampleVariance', 'Sample variance']].map(([key, label]) =>
            [key, label, row => <span title={formulaFor(item, row.key, key === 'sampleVariance' ? 'Variance' : label)}>{overviewAmount(row[key])}</span>]),
        ]}/>
        <dl className="overview-provenance"><div><dt>Living balance · {item.currency}</dt><dd>{balance.knownAccounts} / {balance.accounts} accounts recorded
          <small>Observed {earlier ? earlierBalanceDates(balance) : `${value(balance.earliestDate)} to ${value(balance.lastDate)}`} · recorded {recordedTime(balance.lastRecordedAt)}</small>
          <small>{item.earlierToPublished?.balance ? 'Δ uses confirmed earlier balances as the opening.'
            : item.movement && !earlier ? 'Δ compares complete published dates with matching account scope.'
              : 'Δ compares observed amounts for the same account set.'}</small></dd></div>
          <div><dt>Living assets · {item.currency}</dt><dd>{(earlier ? item.formulas?.earlierLivingAssets : item.formulas?.livingAssets) || 'Formula unavailable'}<small>Monthly valuations: {assetTotal?.valuationMonths.join(', ') || 'None'} · {assetTotal?.missingValuations ?? 'Unknown'} missing.
            Account scope and valuations use the selected cutoff. Only confirmed valuations count.</small></dd></div>
          <div><dt>Investment cash · {item.currency}</dt><dd>{item.movement ? 'As of' : 'Dated'} {value(item.investment.lastCashDate)}
            <small>Latest cash entry posted {recordedTime(item.investment.lastCashRecordedAt)}
              {item.investment.previousCashRecordedAt && ` · previous entry posted ${recordedTime(item.investment.previousCashRecordedAt)}`}</small></dd></div>
          {item.movement && <div><dt>Effective plan coverage · {item.currency}</dt><dd>{report.planStartDate} → {report.planEndDate}<small>
            {item.plans.versions.map(version => `v${version}`).join(', ') || 'No effective versions'}{item.plans.covered ? '' : ' · coverage gap'}
          </small></dd></div>}
        </dl>
        </React.Fragment>;
      })}
      {selected.some(item => item.earlierLiving || item.retainedLiving || item.earlierToPublished) &&
        <p className="overview-note">Earlier amounts use their own observation dates or month ends. Living change statistics use published records.</p>}
      <p className="overview-note">{report.basis ? 'Variance uses adjacent changes in squared currency units. Record uses up to three comparable points. Period uses the selected dates and daily Investment cash movements.' :
        'Legacy statistics use the amounts in individual observations and entries.'} Unavailable values appear as a dash.</p>
      <dl className="overview-provenance"><div><dt>Sharpe ratio</dt><dd title="(mean portfolio return − risk-free rate) / standard deviation of portfolio returns">{overviewAmount(report.performance.sharpe)}</dd></div>
        <div><dt>Treynor ratio</dt><dd title="(mean portfolio return − risk-free rate) / portfolio beta">{overviewAmount(report.performance.treynor)}</dd></div></dl>
      <p className="overview-note">Return, risk-free rate and market benchmark observations are not available.</p>
    </details>
  </>;
}

export default function FinanceOverview({ fc }) {
  const today = shanghaiDate(), initialMonth = today.slice(0, 7);
  const [mode, setMode] = useState('month'), [year, setYear] = useState(today.slice(0, 4)), [month, setMonth] = useState(initialMonth);
  const [start, setStart] = useState(`${initialMonth}-01`), [end, setEnd] = useState(today);
  const [range, setRange] = useState(() => monthRange(initialMonth));
  const [basis, setBasis] = useState('period');
  const [currency, setCurrency] = useState('all');
  const [error, setError] = useState('');
  const completeRecords = fc.data.ledgerHealth?.ledgerSchemaVersion >= 4;
  const recordMode = basis === 'record';
  const recordUnavailable = recordMode && !completeRecords;
  const canRead = fc.data.ledgerHealth && !fc.migrationRequired;
  // Read both bases for this Vault so switching does not unmount charts or briefly display the other basis.
  const period = useLedgerRead(fc, canRead ? (completeRecords ?
    `/reports/overview-comparison?${new URLSearchParams({ ...range, basis: 'period' })}` :
    `/reports/overview?${new URLSearchParams(range)}`) : null, fc.data);
  const record = useLedgerRead(fc, canRead && completeRecords ?
    `/reports/overview-comparison?${new URLSearchParams({ from: today, to: today, basis: 'record' })}` : null, fc.data);
  const plan = useLedgerRead(fc, canRead && completeRecords ? planPreviewPath(recordMode ? monthRange(initialMonth) : range) : null, fc.data);
  const read = recordMode ? record : period;
  const loading = period.loading || record.loading || plan.loading;
  const currencyCodes = [...new Set([period, record, plan].flatMap(result => result.data?.currencies.map(item => item.currency) || []))].sort();
  const selectedCurrency = currencyCodes.includes(currency) ? currency : currencyCodes.length ? 'all' : '';
  const dateDisabled = recordMode || !canRead;
  const submit = event => {
    event.preventDefault();
    if (dateDisabled) return;
    let next;
    if (mode === 'year') {
      const parsed = Number(year);
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 9999) { setError('Enter a valid year.'); return; }
      const text = String(parsed).padStart(4, '0'); next = { from: `${text}-01-01`, to: `${text}-12-31` };
    } else if (mode === 'month') next = monthRange(month);
    else next = start && end && start <= end ? { from: start, to: end } : null;
    if (!next) { setError('Select a valid date range.'); return; }
    setError(''); setRange(next);
  };
  return <div className="finance-overview"><div className="overview-toolbar"><h1>Overview</h1>
      <form className="overview-filters" onSubmit={submit}>
        <div className="overview-basis" role="group" aria-label="View by">
          <span aria-hidden="true">View by</span>
          <div>{[['period', 'Period'], ['record', 'Record']].map(([key, label]) =>
            <Button type="button" key={key} aria-pressed={basis === key} onClick={() => { setBasis(key); setError(''); }}>{label}</Button>)}</div>
        </div>
        <Select label="Date window" value={mode} onChange={setMode} disabled={dateDisabled}
          options={[{ value: 'year', label: 'Year' }, { value: 'month', label: 'Month' }, { value: 'range', label: 'Date range' }]}/>
        {mode === 'year' && <Field label="Year"><input type="number" min="1" max="9999" required disabled={dateDisabled} value={year} onChange={event => setYear(event.target.value)}/></Field>}
        {mode === 'month' && <Field label="Month"><input type="month" required disabled={dateDisabled} value={month} onChange={event => setMonth(event.target.value)}/></Field>}
        {mode === 'range' && <><Field label="From"><input type="date" required disabled={dateDisabled} value={start} onChange={event => setStart(event.target.value)}/></Field><Field label="To"><input type="date" required min={start} disabled={dateDisabled} value={end} onChange={event => setEnd(event.target.value)}/></Field></>}
        <Button type="submit" primary disabled={dateDisabled}>Apply</Button>
        <Select label="Currency" value={selectedCurrency} onChange={setCurrency} disabled={!currencyCodes.length}
          options={currencyCodes.length ? [{value:'all',label:'All'}, ...currencyCodes.map(value => ({value,label:value}))] : [{value:'',label:'—'}]}/>
      </form>
    </div>
    {recordUnavailable ? <LivingUpgradeNotice fc={fc} feature="the Record view and complete balance comparisons"/> : fc.migrationRequired ?
      <PersonalOverview fc={fc}/> : <>
      {!completeRecords && <LivingUpgradeNotice fc={fc} feature="complete balance comparisons in the Period and Record views"/>}
      {error && <p role="alert">{error}</p>}
      {read.error && <p role="alert">{read.error} <Button type="button" onClick={read.reload}>Retry</Button></p>}
      {plan.error && <p role="alert">Latest CF plan forecast unavailable. {plan.error} <Button type="button" onClick={plan.reload}>Retry forecast</Button></p>}
      {!loading && read.data ? <OverviewResults key={fc.workspace?.id} report={read.data}
        planPreview={completeRecords ? plan.data ?? null : undefined}
        selectedCurrency={selectedCurrency} currencyCodes={currencyCodes}/> :
        !read.error && <p role="status">Loading overview…</p>}
      <details className="overview-readouts"><summary>Month-end reconciliation</summary>
        <MonthPicker fc={fc} label="Reconciliation month"/><PersonalOverview fc={fc}/>
      </details>
    </>}
  </div>;
}
