import React, { useEffect, useState } from 'react';
import { Button, Empty, Field, Help, MonthPicker, Select, Table } from '../components.jsx';
import { shanghaiDate } from '../navigation.js';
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

export function monthRange(month) {
  const [year, number] = month.split('-').map(Number);
  if (!Number.isInteger(year) || year < 1 || year > 9999 || number < 1 || number > 12) return null;
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const last = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][number - 1];
  return { from: `${month}-01`, to: `${month}-${last}` };
}

const balanceOf = living => living.balance || living.assets;
const statsOf = item => [
  { name: 'Living balances', key: 'livingAsset', tone: 'living', ...item.living.assetStatistics },
  { name: 'Living liabilities', key: 'livingLiability', tone: 'living', ...item.living.liabilityStatistics },
  { name: 'Investment entries', key: 'investment', tone: 'investment', ...item.investment.statistics },
];

function Summary({ label, tone, rows }) {
  const formula = rows.map(row => `${row.currency}: ${row.formula || 'Formula unavailable'}`).join(' · ');
  return <div className="overview-metric" data-tone={tone}><dt title={formula}>{label}<Help label={`${label} formula`}>{formula}</Help></dt>
    <dd>{rows.map(row => <div className="overview-metric-currency" key={row.currency}>
      <div className="overview-metric-value" title={row.formula}><span className="overview-unit">{row.currency}</span><strong data-long={overviewAmount(row.amount).length > 18 || undefined}>{overviewAmount(row.amount)}</strong>
        {row.partial && <span className="overview-partial">Partial</span>}</div>
      {row.hasChange && <small title={row.changeFormula}>Δ <span>{overviewAmount(row.change, true)}</span><span className="overview-delta-basis">{tone === 'living' ? 'vs prior records' : 'last cash entry'}</span></small>}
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
  const [statistic, setStatistic] = useState('mean');
  const { currency, plans, formulas = {} } = item;
  const statisticName = { mean: 'Mean', sum: 'Sum', sampleVariance: 'Variance' }[statistic];
  return <section className="overview-currency-charts" aria-label={`Charts in ${currency}`}>
    <h2 className="overview-currency-heading">{currency}</h2><div className="overview-chart-grid">
      <OverviewLineChart history={item.history} unit={currency}/>
      <AccountShares item={item}/>
      <OverviewBarChart title="Cash-flow plan" unit={currency} tone="living" rows={[
        { label: 'Inflow', amount: plans.inflow, formula: formulas.planInflow, detail: `${plans.count} scheduled occurrences` },
        { label: 'Outflow', amount: plans.outflow, formula: formulas.planOutflow, detail: 'Scheduled outflow' },
        { label: 'Net', amount: plans.net, formula: formulas.plannedNet, detail: 'Inflow − outflow' },
      ]} help={`(${formulas.planInflow || '∅'}) − (${formulas.planOutflow || '∅'})`}/>
      <OverviewBarChart title="Recorded amounts" unit={statistic === 'sampleVariance' ? `${currency}²` : currency} variant="dot"
        rows={statsOf(item).map(row => ({ label: row.name, amount: row[statistic], tone: row.tone,
          formula: formulas[row.key + statisticName], detail: row.count == null ? 'No available statistics' : `${row.count} records · ${statisticName.toLowerCase()}` }))}
        controls={<div className="overview-statistic" role="group" aria-label={`Statistic in ${currency}`}>{[['mean', 'Mean'], ['sum', 'Sum'], ['sampleVariance', 'Variance']].map(([key, label]) =>
          <button type="button" key={key} aria-pressed={statistic === key} onClick={() => setStatistic(key)}>{label}</button>)}</div>}
        help={statsOf(item).map(row => `${row.name}: ${formulas[row.key + statisticName] || 'Formula unavailable'}`).join(' · ')}/>
    </div>
  </section>;
}

export function OverviewResults({ report, selectedCurrency = 'all' }) {
  if (!report.currencies.length) return <Empty>No recorded balances, plans or posted entries for this selection.</Empty>;
  const selected = selectedCurrency === 'all' ? report.currencies : [report.currencies.find(item => item.currency === selectedCurrency) || report.currencies[0]];
  const metrics = [
    ['Living balance', 'living', 'livingBalance', item => ({ ...balanceOf(item.living), amount: balanceOf(item.living).knownSubtotal, change: balanceOf(item.living).lastChange, hasChange: true })],
    ['Living assets', 'living', 'livingAssets', item => ({ ...item.living.totalAssets, amount: item.living.totalAssets?.knownSubtotal })],
    ['Living liabilities', 'living', 'livingLiabilities', item => ({ ...item.living.liabilities, amount: item.living.liabilities.knownSubtotal, change: item.living.liabilities.lastChange, hasChange: true })],
    ['Investment cash', 'investment', 'investmentCash', item => ({ amount: item.investment.cashBalance, change: item.investment.lastCashChange, hasChange: true })],
    ['Planned net', 'living', 'plannedNet', item => ({ amount: item.plans.net })],
  ];
  return <>
    <p className="overview-period">{report.startDate} – {report.endDate}{selected.length > 1 && <span>Currencies shown separately · no FX conversion</span>}</p>
    {report.investmentStatus === 'blocked' && <p role="alert">Investment totals are unavailable because a posted date or account classification needs review.</p>}
    <dl className="overview-metrics" aria-label={`Summary in ${selected.map(item => item.currency).join(' and ')}`}>
      {metrics.map(([label, tone, key, read]) => <Summary key={key} label={label} tone={tone} rows={selected.map(item => {
        const data = read(item);
        return { ...data, currency: item.currency, partial: data.complete === false && data.amount != null,
          formula: item.formulas?.[key], changeFormula: item.formulas?.[key + 'Delta'] };
      })}/>) }
    </dl>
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
          ['name', 'Recorded values'], ['count', 'Count', row => value(row.count)],
          ...[['sum', 'Sum'], ['mean', 'Mean'], ['sampleVariance', 'Sample variance']].map(([key, label]) =>
            [key, label, row => <span title={item.formulas?.[row.key + (key === 'sampleVariance' ? 'Variance' : label)]}>{overviewAmount(row[key])}</span>]),
        ]}/>
        <dl className="overview-provenance"><div><dt>Living balance · {item.currency}</dt><dd>{balanceOf(item.living).knownAccounts} / {balanceOf(item.living).accounts} accounts recorded
          <small>Observed {value(balanceOf(item.living).earliestDate)} to {value(balanceOf(item.living).lastDate)} · recorded {recordedTime(balanceOf(item.living).lastRecordedAt)}</small>
          <small>Δ = Σ latest balances − Σ previous balances, one prior record per account; not period income or the last chart step.</small></dd></div>
          <div><dt>Living assets · {item.currency}</dt><dd>{item.formulas?.livingAssets || 'Formula unavailable'}<small>Monthly valuations: {item.living.totalAssets?.valuationMonths.join(', ') || 'None'} · {item.living.totalAssets?.missingValuations ?? 'Unknown'} missing.
            Linked accounts are excluded from balance to avoid counting the same asset twice. Purchase cost is not substituted.</small></dd></div>
          <div><dt>Investment cash · {item.currency}</dt><dd>Dated {value(item.investment.lastCashDate)}<small>Posted {recordedTime(item.investment.lastCashRecordedAt)} · prior {recordedTime(item.investment.previousCashRecordedAt)}</small></dd></div>
          <div><dt>Plan Δ · {item.currency}</dt><dd>{overviewAmount(item.plans.previousChange)}<small>Previous plan versions are not recorded.</small></dd></div>
        </dl>
      </React.Fragment>)}
      <p className="overview-note">A dash is unavailable, not zero. Partial subtotals omit missing or unconfirmed values. Account shares require a complete, positive total with nonnegative parts. Statistics describe recorded amounts, not returns; variance uses squared currency units.</p>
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
  const [currency, setCurrency] = useState('all');
  const [result, setResult] = useState(null), [error, setError] = useState('');
  const key = `${fc.workspace?.id || ''}:${range?.from}:${range?.to}`;
  const current = result?.key === key ? result.data : null;
  const currencies = current?.currencies || [];
  const selectedCurrency = currency === 'all' && currencies.length ? 'all' : currencies.find(item => item.currency === currency)?.currency || currencies[0]?.currency || '';
  useEffect(() => {
    if (!fc.workspace?.id || fc.migrationRequired || !range) return undefined;
    const controller = new AbortController();
    setResult(null); setError('');
    const query = new URLSearchParams(range);
    fc.client.ledger(fc.workspace.id, `/reports/overview?${query}`, { signal: controller.signal })
      .then(response => { if (!controller.signal.aborted) setResult({ key, data: response.data }); })
      .catch(reason => {
        if (controller.signal.aborted) return;
        if (reason.status === 401) fc.bootstrap();
        else setError(reason.message);
      });
    return () => controller.abort();
  }, [fc.workspace?.id, fc.migrationRequired, fc.client, fc.bootstrap, key, range]);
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
    {!fc.migrationRequired &&
      <form className="overview-filters" onSubmit={submit}>
        <Select label="Period" value={mode} onChange={setMode} options={[{ value: 'year', label: 'Year' }, { value: 'month', label: 'Month' }, { value: 'range', label: 'Date range' }]}/>
        {mode === 'year' && <Field label="Year"><input type="number" min="1" max="9999" required value={year} onChange={event => setYear(event.target.value)}/></Field>}
        {mode === 'month' && <Field label="Month"><input type="month" required value={month} onChange={event => setMonth(event.target.value)}/></Field>}
        {mode === 'range' && <><Field label="From"><input type="date" required value={start} onChange={event => setStart(event.target.value)}/></Field><Field label="To"><input type="date" required min={start} value={end} onChange={event => setEnd(event.target.value)}/></Field></>}
        <Button type="submit" primary>Apply</Button>
        <Select label="Currency" value={selectedCurrency} onChange={setCurrency} disabled={!currencies.length}
          options={currencies.length ? [...currencies.map(item => ({value:item.currency,label:item.currency})), {value:'all',label:'All'}] : [{value:'',label:'—'}]}/>
      </form>
    }</div>
    {fc.migrationRequired ? <PersonalOverview fc={fc}/> : <>
      {error && <p role="alert">{error}</p>}
      {current ? <OverviewResults key={fc.workspace?.id} report={current} selectedCurrency={selectedCurrency}/> : !error && <p role="status">Loading overview...</p>}
      <details className="overview-readouts"><summary>Month-end reconciliation</summary>
        <MonthPicker fc={fc} label="Reconciliation month"/><PersonalOverview fc={fc}/>
      </details>
    </>}
  </div>;
}
