import React, { useState } from 'react';
import { Help, Select } from '../components.jsx';
import { useLedgerRead } from '../state.jsx';
import { LineHistoryPlot } from './OverviewLineChart.jsx';
import '../planHistory.css';

const MAX_SERIES = 5;
const metrics = [
  ['inflow', 'CF inflow', 'Scheduled income occurrences in the selected forecast month.'],
  ['outflow', 'CF outflow', 'Scheduled expense occurrences in the selected forecast month.'],
  ['net', 'Netflow', 'Scheduled inflow minus scheduled outflow.'],
];

export function visibleTrendSeries(series, selectedIds) {
  const byId = new Map(series.map(item => [item.id, item]));
  return selectedIds.filter(id => byId.has(id)).slice(0, MAX_SERIES).map(id => byId.get(id));
}

export function metricTrendSeries(series, metric) {
  return series.map(item => ({ id: item.id, name: item.name, points: item[metric], formula: metrics.find(row => row[0] === metric)?.[2] }));
}

export default function PlanVersionHistoryCharts({ fc, month }) {
  const [filters, setFilters] = useState({ month: '', currency: '', dimension: 'total' });
  const [selection, setSelection] = useState({ scope: '', ids: [] });
  const [activeVersion, setActiveVersion] = useState(null);
  const selected = filters.month === month ? filters : { month, currency: '', dimension: 'total' };
  const query = new URLSearchParams({ month, dimension: selected.dimension });
  if (selected.currency) query.set('currency', selected.currency);
  const read = useLedgerRead(fc, `/cf-plan-versions?${query}`);
  const trend = read.data?.trend;
  const currencies = trend?.currencies || [];
  const currency = trend?.currency || selected.currency;
  const sourceSeries = trend?.series || [];
  const scope = `${month}/${currency || ''}/${selected.dimension}`;
  const wantedIds = selection.scope === scope ? selection.ids : sourceSeries.slice(0, MAX_SERIES).map(item => item.id);
  const availableIds = new Set(sourceSeries.map(item => item.id));
  const selectedIds = wantedIds.filter(id => availableIds.has(id)).slice(0, MAX_SERIES);
  const plottedSeries = visibleTrendSeries(sourceSeries, selectedIds);
  const versions = trend?.versions || [];
  const xLabels = versions.map(item => `v${item.version}`);
  const pointDetails = versions.map(item => `Effective ${item.effectiveDate}`);
  const changeFilter = update => setFilters({ month, ...selected, ...update });
  const toggleSeries = id => {
    const next = selectedIds.includes(id) ? selectedIds.filter(item => item !== id) :
      selectedIds.length < MAX_SERIES ? [...selectedIds, id] : selectedIds;
    setSelection({ scope, ids: next });
  };

  return <section className="plan-history-trends" aria-label="Cash-flow plan version trends">
    <h3>Version trends</h3>
    <p className="plan-history-trend-note">All versions replay the same forecast month ({month}). Amounts stay in the selected currency; no FX conversion is applied. Values before a plan first appears in that currency are unknown, not zero.</p>
    <div className="plan-history-trend-filters">
      <Select label="Currency" value={currency || ''} disabled={!currencies.length || read.loading}
        options={currencies.map(code => ({ value: code, label: code }))}
        onChange={value => changeFilter({ currency: value })}/>
      <Select label="Break down by" value={selected.dimension}
        options={[{ value: 'total', label: 'Total' }, { value: 'category', label: 'Category' }, { value: 'plan', label: 'Plan' }]}
        onChange={value => changeFilter({ dimension: value })}/>
    </div>
    {read.loading && <p role="status">Loading version forecast…</p>}
    {read.error && <p className="notice error" role="alert">{read.error}</p>}
    {!read.loading && !read.error && !currencies.length && <p>No currency-specific cash-flow plans are available in version history.</p>}
    {!!sourceSeries.length && selected.dimension !== 'total' && <fieldset className="plan-history-series-picker">
      <legend>Plot series · choose up to {MAX_SERIES}</legend>
      <div>{sourceSeries.map(item => <label key={item.id}>
        <input type="checkbox" checked={selectedIds.includes(item.id)}
          disabled={!selectedIds.includes(item.id) && selectedIds.length >= MAX_SERIES}
          onChange={() => toggleSeries(item.id)}/>{item.name}
      </label>)}</div>
    </fieldset>}
    {!!currencies.length && !read.loading && !read.error && <div className="plan-history-chart-grid">
      {metrics.map(([key, title, formula]) => {
        const series = metricTrendSeries(plottedSeries, key);
        return <LineHistoryPlot key={key} title={title} unit={currency} xLabels={xLabels} series={series}
          selectedIds={selectedIds} orderedX pointDetails={pointDetails} activeIndex={activeVersion}
          onActiveIndexChange={setActiveVersion} headerExtra={<Help label={`${title} calculation`}>{formula}</Help>}
          className="plan-history-line-chart"/>;
      })}
    </div>}
    {sourceSeries.length > 0 && selectedIds.length === 0 && <p>Select one or more series to plot.</p>}
  </section>;
}
