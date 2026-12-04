import React, { useState } from 'react';
import LivingUpgradeNotice from '../LivingUpgradeNotice.jsx';
import Galaxy from '../Galaxy.jsx';
import { EarlierLivingRecords } from '../SnapshotHistory.jsx';
import { Button, Empty, Field, Help, MonthPicker, Select, Table } from '../components.jsx';
import { monthRange, shanghaiDate } from '../navigation.js';
import { useLedgerRead } from '../state.jsx';
import { PersonalOverview } from './PersonalFinance.jsx';
import OverviewBarChart, { overviewAmount } from './OverviewBarChart.jsx';
import OverviewLineChart from './OverviewLineChart.jsx';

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
        {row.partial && <span className="overview-partial">Partial</span>}</div>
      {row.hasChange && <small title={row.changeFormula}>Δ <span>{overviewAmount(row.change, true)}</span>
        <span className="overview-delta-basis">{row.comparisonLabel || (tone === 'living' ? 'vs prior records' : 'last cash entry')}</span></small>}
    </div>)}</dd></div>;
}

function AccountShares({ item }) {
  const [category, setCategory] = useState('living-balance'), [page, setPage] = useState(0);
  const totals = item.history?.series.filter(row => row.kind === 'total') || [];
  const selected = totals.find(row => row.category === category) || totals[0];
  const accounts = item.history?.series.filter(row => row.kind === 'account' && row.category === selected?.category) || [];
  const currentPage = Math.min(page, Math.max(0, Math.ceil(accounts.length / 8) - 1));
  const rows = accounts.slice(currentPage * 8, currentPage * 8 + 8).map(row => ({
    label: row.name, amount: row.sharePercent, tone: row.segment,
    detail: `${overviewAmount(row.points.at(-1))} ${item.currency}`,
    formula: `(${row.name}) / (${selected?.formula || '∅'}) × 100%`,
  }));
  return <OverviewBarChart title="Account shares" unit="%" axisMax={100} tone={selected?.segment || 'living'} rows={rows}
    help={selected ? `Account balance / (${selected.formula}) × 100%` : 'No eligible accounts'}
    controls={<><Select label="Share accounts" value={selected?.category || ''} onChange={next => { setCategory(next); setPage(0); }}
      options={totals.map(row => ({ value: row.category, label: row.name }))} disabled={!totals.length}/>
      {accounts.length > 8 && <div className="overview-share-pages"><button type="button" aria-label="Previous share accounts" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>Previous</button>
        <span>{currentPage + 1}/{Math.ceil(accounts.length / 8)}</span><button type="button" aria-label="Next share accounts" disabled={(currentPage + 1) * 8 >= accounts.length} onClick={() => setPage(currentPage + 1)}>Next</button></div>}</>}/>;
}

function CurrencyCharts({ item }) {
  const [statistic, setStatistic] = useState(item.movement ? 'sampleVariance' : 'mean');
  const { currency, plans, formulas = {} } = item;
  const statisticName = { mean: 'Mean', sum: 'Sum', sampleVariance: 'Variance' }[statistic];
  return <section className="overview-currency-charts" aria-label={`Charts in ${currency}`}>
    <h2 className="overview-currency-heading">{currency}</h2><div className="overview-chart-grid">
      <OverviewLineChart history={item.history} unit={currency} published={!!item.movement}/>
      <AccountShares item={item}/>
      <OverviewBarChart title="Cash-flow plan" unit={currency} tone="living" rows={[
        { label: 'Inflow', amount: plans.inflow, formula: formulas.planInflow, detail: plans.covered === false ? 'Plan history incomplete' : `${plans.count} scheduled occurrences` },
        { label: 'Outflow', amount: plans.outflow, formula: formulas.planOutflow, detail: 'Scheduled outflow' },
        { label: 'Net', amount: plans.net, formula: formulas.plannedNet, detail: 'Inflow − outflow' },
      ]} help={`(${formulas.planInflow || '∅'}) − (${formulas.planOutflow || '∅'})`}/>
      <OverviewBarChart title={item.movement ? 'Balance changes' : 'Recorded amounts (legacy)'} unit={statistic === 'sampleVariance' ? `${currency}²` : currency} variant="dot"
        rows={statsOf(item).map(row => ({ label: row.name, amount: row[statistic], tone: row.tone,
          formula: formulaFor(item, row.key, statisticName), detail: row.count == null ? 'No available statistics' : `${row.count} samples · ${statisticName.toLowerCase()}` }))}
        controls={<div className="overview-statistic" role="group" aria-label={`Statistic in ${currency}`}>{[['mean', 'Mean'], ['sum', 'Sum'], ['sampleVariance', 'Variance']].map(([key, label]) =>
          <button type="button" key={key} aria-pressed={statistic === key} onClick={() => setStatistic(key)}>{label}</button>)}</div>}
        help={statsOf(item).map(row => `${row.name}: ${formulaFor(item, row.key, statisticName) || 'Formula unavailable'}`).join(' · ')}/>
    </div>
  </section>;
}

export function OverviewResults({ report, selectedCurrency = 'all' }) {
  const [paused, setPaused] = useState(false);
  if (!report.currencies.length) return <Empty>No recorded balances, plans or posted entries for this selection.</Empty>;
  const selected = selectedCurrency === 'all' ? report.currencies : [report.currencies.find(item => item.currency === selectedCurrency) || report.currencies[0]];
  const metrics = [
    ['Living balance', 'living', 'livingBalance', item => ({ ...balanceOf(item.living), amount: balanceOf(item.living).knownSubtotal, change: balanceOf(item.living).lastChange, hasChange: true })],
    ['Living assets', 'living', 'livingAssets', item => ({ ...item.living.totalAssets, amount: item.living.totalAssets?.knownSubtotal })],
    ['Living liabilities', 'living', 'livingLiabilities', item => ({ ...item.living.liabilities, amount: item.living.liabilities.knownSubtotal, change: item.living.liabilities.lastChange, hasChange: true })],
    ['Planned net', 'living', 'plannedNet', item => ({ amount: item.plans.net, comparisonLabel: item.plans.covered === false ? 'Plan history incomplete' : '' })],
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
        const measure = item.movement?.[({livingBalance: 'balance', livingLiabilities: 'liabilities', investmentCash: 'investmentCash'})[key]];
        const dates = measure?.startDate && measure?.endDate ? `${measure.startDate} → ${measure.endDate}` : 'Comparison unavailable';
        const showChange = data.hasChange && (item.movement ? !!measure : data.change != null);
        return { ...data, hasChange: showChange, currency: item.currency, partial: data.complete === false && data.amount != null,
          formula: item.formulas?.[key], changeFormula: measure ? 'Closing balance − opening balance for comparable records' : item.formulas?.[key + 'Delta'],
          comparisonLabel: measure ? `${measure.coverage === 'estimated' ? 'Estimated · ' : measure.coverage === 'scope-changed' ? 'Scope changed · ' : ''}${dates}` : data.comparisonLabel };
      })}/>) }
      </dl>
    </div>
    {selected.map(item => <CurrencyCharts key={item.currency} item={item}/>)}
    <section className="overview-section"><h2>Largest records</h2><div className="overview-largest">
      {['living', 'investment'].map(tone => <div key={tone} data-tone={tone}>
        <h3>{tone === 'living' ? 'Living' : 'Investment'}</h3>{selected.map(item => {
          const record = item[tone].largest;
          return <div className="overview-largest-item" key={item.currency}>{record ? <>
            <div className="overview-largest-record"><strong>{record.name}</strong><span>{overviewAmount(record.amount)} <small>{item.currency}</small></span></div>
            <p>{record.date}{record.type ? ` · ${record.type}` : ''}</p></> : <p>{item.currency} · None in this period</p>}</div>;
        })}
      </div>)}
    </div></section>
    <details className="overview-readouts"><summary>Data &amp; calculations</summary>
      {selected.map(item => <React.Fragment key={item.currency}>
        <Table caption={`Statistics in ${item.currency}`} rows={statsOf(item)} controls={false} columns={[
          ['name', item.movement ? 'Balance changes' : 'Recorded values'], ['count', 'Count', row => value(row.count)],
          ...[['sum', 'Sum'], ['mean', 'Mean'], ['sampleVariance', 'Sample variance']].map(([key, label]) =>
            [key, label, row => <span title={formulaFor(item, row.key, key === 'sampleVariance' ? 'Variance' : label)}>{overviewAmount(row[key])}</span>]),
        ]}/>
        <dl className="overview-provenance"><div><dt>Living balance · {item.currency}</dt><dd>{balanceOf(item.living).knownAccounts} / {balanceOf(item.living).accounts} accounts recorded
          <small>Observed {value(balanceOf(item.living).earliestDate)} to {value(balanceOf(item.living).lastDate)} · recorded {recordedTime(balanceOf(item.living).lastRecordedAt)}</small>
          <small>{item.movement ? 'Δ compares complete published dates with matching account scope.' : 'Δ compares the latest and prior observations for each account.'}</small></dd></div>
          <div><dt>Living assets · {item.currency}</dt><dd>{item.formulas?.livingAssets || 'Formula unavailable'}<small>Monthly valuations: {item.living.totalAssets?.valuationMonths.join(', ') || 'None'} · {item.living.totalAssets?.missingValuations ?? 'Unknown'} missing.
            Linked accounts are excluded from balance to avoid counting the same asset twice. Purchase cost is not substituted.</small></dd></div>
          <div><dt>Investment cash · {item.currency}</dt><dd>Dated {value(item.investment.lastCashDate)}<small>Posted {recordedTime(item.investment.lastCashRecordedAt)} · prior {recordedTime(item.investment.previousCashRecordedAt)}</small></dd></div>
          {item.movement && <div><dt>Plan coverage · {item.currency}</dt><dd>{report.planStartDate} → {report.planEndDate}<small>
            {item.plans.versions.map(version => `v${version}`).join(', ') || 'No effective versions'}{item.plans.covered ? '' : ' · coverage gap'}
          </small></dd></div>}
        </dl>
      </React.Fragment>)}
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
  const earlierMode = basis === 'earlier' && completeRecords;
  const recordUnavailable = recordMode && !completeRecords;
  const comparePublished = completeRecords && !earlierMode;
  const query = new URLSearchParams(comparePublished ? { ...(recordMode ? { from: today, to: today } : range), basis } : range);
  const read = useLedgerRead(fc, fc.data.ledgerHealth && !fc.migrationRequired && !recordUnavailable ?
    `/reports/${comparePublished ? 'overview-comparison' : 'overview'}?${query}` : null, fc.data);
  const current = read.data;
  const currencies = current?.currencies || [];
  const selectedCurrency = currency === 'all' && currencies.length ? 'all' : currencies.find(item => item.currency === currency)?.currency || currencies[0]?.currency || '';
  const earlierHelp = comparePublished && current && !currencies.some(item =>
    item.movement?.balance.delta != null || item.movement?.liabilities.delta != null);
  const bases = [['period', 'Period'], ['record', 'Record']];
  if (completeRecords) bases.push(['earlier', 'Earlier records']);
  const submit = event => {
    event.preventDefault();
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
          <div>{bases.map(([key, label]) =>
            <Button type="button" key={key} aria-pressed={basis === key} onClick={() => { setBasis(key); setError(''); }}>{label}</Button>)}</div>
        </div>
        {!fc.migrationRequired && !recordMode && <>
        <Select label="Date window" value={mode} onChange={setMode} options={[{ value: 'year', label: 'Year' }, { value: 'month', label: 'Month' }, { value: 'range', label: 'Date range' }]}/>
        {mode === 'year' && <Field label="Year"><input type="number" min="1" max="9999" required value={year} onChange={event => setYear(event.target.value)}/></Field>}
        {mode === 'month' && <Field label="Month"><input type="month" required value={month} onChange={event => setMonth(event.target.value)}/></Field>}
        {mode === 'range' && <><Field label="From"><input type="date" required value={start} onChange={event => setStart(event.target.value)}/></Field><Field label="To"><input type="date" required min={start} value={end} onChange={event => setEnd(event.target.value)}/></Field></>}
        <Button type="submit" primary>Apply</Button>
        </>}
        {!fc.migrationRequired && !recordUnavailable && <Select label="Currency" value={selectedCurrency} onChange={setCurrency} disabled={!currencies.length}
          options={currencies.length ? [...currencies.map(item => ({value:item.currency,label:item.currency})), {value:'all',label:'All'}] : [{value:'',label:'—'}]}/>}
      </form>
    </div>
    {recordUnavailable ? <LivingUpgradeNotice fc={fc} feature="the Record view and complete balance comparisons"/> : fc.migrationRequired ?
      <PersonalOverview fc={fc}/> : <>
      {!completeRecords && <LivingUpgradeNotice fc={fc} feature="complete balance comparisons in the Period and Record views"/>}
      {(error || read.error) && <p role="alert">{error || read.error}</p>}
      {earlierHelp &&
        <div className="notice overview-record-help">
          <p>Living comparisons need two published records with matching account scope. View earlier records to see retained individual observations.</p>
          <div className="actions">
            <Button type="button" onClick={() => setBasis('earlier')}>View earlier records</Button>
            <Button type="button" onClick={() => fc.navigate('balances', '', 'living')}>Open Living balances</Button>
          </div>
        </div>}
      {earlierMode && <p className="notice">Balances use the original per-account rules and may come from different dates. Plan figures use the current schedule. For dated plan history, use Period.</p>}
      {current ? <OverviewResults key={`${fc.workspace?.id}/${basis}`} report={current} selectedCurrency={selectedCurrency}/> :
        !read.error && <p role="status">Loading overview…</p>}
      {earlierMode && <EarlierLivingRecords fc={fc}/>}
      <details className="overview-readouts"><summary>Month-end reconciliation</summary>
        <MonthPicker fc={fc} label="Reconciliation month"/><PersonalOverview fc={fc}/>
      </details>
    </>}
  </div>;
}
