import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Help } from '../components.jsx';
import { axisLabel, chartNumber, overviewAmount } from './OverviewBarChart.jsx';

const colors = {
  living: ['#23623D', '#4E7935', '#256E57', '#628043', '#3E7355'],
  investment: ['#2D5C92', '#4A6A9E', '#316E8E', '#455C88', '#4268A6'],
};
const order = ['living-balance', 'living-liability', 'investment-cash'];

export function earlierSeriesIds(history) {
  const series = history?.series || [];
  const mixed = new Set(series.filter(item => item.id.startsWith('earlier:')).map(item => item.category));
  return new Set(series.filter(item => item.id.startsWith('earlier:') ||
    (history.earlierCategories?.includes(item.category) && !mixed.has(item.category))).map(item => item.id));
}

// Only plot geometry uses Number. Money and percentages come from the FC backend.
export function lineGeometry(dates, series, width = 640, orderedRecords = false) {
  const height = 224, left = 64, right = width - 16, top = 12, bottom = 192;
  const values = series.flatMap(item => item.points.map(chartNumber)).filter(item => item !== null);
  const magnitude = values.reduce((maximum, value) => Math.max(maximum, Math.abs(value)), 0) || 1;
  const normalized = values.map(value => value / magnitude);
  const low = normalized.reduce((minimum, value) => Math.min(minimum, value), 0);
  const high = normalized.reduce((maximum, value) => Math.max(maximum, value), 0);
  const span = high - low || 1;
  const first = Date.parse(dates[0]), last = Date.parse(dates.at(-1));
  const x = index => {
    if (dates.length < 2 || (!orderedRecords && first === last)) return (left + right) / 2;
    const fraction = orderedRecords ? index / (dates.length - 1) : (Date.parse(dates[index]) - first) / (last - first);
    return left + fraction * (right - left);
  };
  const y = value => bottom - (value / magnitude - low) / span * (bottom - top);
  const paths = series.map(item => {
    const segments = []; let points = [], prior = null;
    item.points.forEach((amount, index) => {
      const number = chartNumber(amount);
      if (number === null) { if (points.length) segments.push(points.join(' ')); points = []; prior = null; return; }
      if (prior !== null) points.push(`${x(index)},${y(prior)}`);
      points.push(`${x(index)},${y(number)}`); prior = number;
    });
    if (points.length) segments.push(points.join(' '));
    return segments;
  });
  const ticks = Array.from({ length: 5 }, (_, index) => {
    const normalizedValue = low + span * index / 4;
    return { y: bottom - index / 4 * (bottom - top), label: axisLabel(normalizedValue * magnitude) };
  });
  return { height, left, right, top, bottom, paths, ticks, x, y };
}

export default function OverviewLineChart({ history, unit, published = false }) {
  const id = useId(), plot = useRef(null);
  const dates = history?.dates || [], available = history?.series || [];
  const earlier = earlierSeriesIds(history);
  const [chosen, setChosen] = useState(null);
  const [cursor, setCursor] = useState(null), [width, setWidth] = useState(640);
  useEffect(() => { setCursor(null); }, [history]);
  useEffect(() => {
    if (!plot.current) return undefined;
    const observer = new ResizeObserver(entries => setWidth(Math.max(112, Math.round(entries[0].contentRect.width))));
    observer.observe(plot.current); return () => observer.disconnect();
  }, []);
  const hasPoints = item => item.points.some(point => chartNumber(point) !== null);
  const totals = available.filter(item => item.kind === 'total').sort((a, b) => order.indexOf(a.category) - order.indexOf(b.category));
  const defaults = totals.map(total => hasPoints(total) ? total.id : available.find(item =>
    item.kind === 'account' && item.category === total.category &&
    earlier.has(total.id) === earlier.has(item.id) && hasPoints(item))?.id || total.id);
  const byId = new Map(available.map(item => [item.id, item]));
  const availableChoices = chosen?.filter(id => byId.has(id));
  const active = chosen && (availableChoices.length || !chosen.length) ? availableChoices : defaults;
  const selected = active.map(identifier => byId.get(identifier)).filter(Boolean);
  const index = Math.min(cursor ?? dates.length - 1, dates.length - 1);
  const recordLabels = history?.recordLabels;
  const dateOptions = useMemo(() => (history?.dates || []).map((day, position) => (
    <option key={position} value={position}>
      {day}{recordLabels?.[position] && recordLabels[position] !== 'Day end' ? ` · ${recordLabels[position]}` : ''}
    </option>
  )), [history?.dates, recordLabels]);
  const earlierGaps = new Set(totals.filter(item => earlier.has(item.id) && item.points[index] == null).map(item => item.category));
  const knownEarlier = available.filter(item => item.kind === 'account' && earlier.has(item.id) &&
    earlierGaps.has(item.category) && item.points[index] != null && !active.includes(item.id));
  const geometry = lineGeometry(dates, selected, width, !!recordLabels);
  const toggle = identifier => setChosen(active.includes(identifier) ? active.filter(item => item !== identifier) :
    selected.length < 5 ? [...selected.map(item => item.id), identifier] : active);
  const pointer = event => {
    if (!dates.length) return;
    const box = event.currentTarget.getBoundingClientRect();
    const local = (event.clientX - box.left) / box.width * width;
    let nearest = 0;
    for (let i = 1; i < dates.length; i += 1) if (Math.abs(geometry.x(i) - local) < Math.abs(geometry.x(nearest) - local)) nearest = i;
    setCursor(nearest);
  };
  const keydown = event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key) || !dates.length) return;
    event.preventDefault();
    setCursor(event.key === 'Home' ? 0 : event.key === 'End' ? dates.length - 1 : Math.max(0, Math.min(dates.length - 1, index + (event.key === 'ArrowLeft' ? -1 : 1))));
  };
  const color = item => colors[item.segment][item.kind === 'total' ? (item.category === 'living-liability' ? 1 : 0) : (active.indexOf(item.id) % 4) + 1];
  const hasPublishedLiving = published && available.some(item => item.segment === 'living' && !earlier.has(item.id));
  const mixed = earlier.size > 0 && hasPublishedLiving;
  const dash = item => earlier.has(item.id) ? '4 4' : active.indexOf(item.id) > 1 && (!mixed || item.segment !== 'living')
    ? `${6 + active.indexOf(item.id) * 2} 4` : undefined;
  const sourceLabel = item => earlier.has(item.id) ? 'Earlier observations' : hasPublishedLiving && earlier.size && item.segment === 'living' ? 'Published' : '';
  const last = dates.length - 1, middle = Math.floor(last / 2);
  const singleDate = dates[0] === dates[last];
  const showMiddle = dates[middle] !== dates[0] && dates[middle] !== dates[last] &&
    geometry.x(middle) - geometry.x(0) > 42 && geometry.x(last) - geometry.x(middle) > 42;
  const axisDates = last < 0 ? [] : singleDate ? [middle] : [0, ...(showMiddle ? [middle] : []), last];
  const source = earlier.size ? 'Earlier Living observations use actual dates or month ends' :
    published ? 'Published Living records · posted Investment cash' : 'Earlier Living observations · posted Investment cash';
  return <figure className="overview-chart overview-history-chart">
    <figcaption><h2>Account history</h2><Help label="Account history formulas">{selected.map(item => `${item.name} = ${item.formula}`).join(' · ') || 'Select an account'}</Help></figcaption>
    <div className="overview-chart-tools">
      <label className="overview-history-date-control">History date
        <select className="overview-history-picker" aria-label={`History date in ${unit}`} value={index} disabled={!dates.length}
          onChange={event => setCursor(Number(event.target.value))}>
          {dateOptions.length ? dateOptions : <option value={-1}>No dates</option>}
        </select>
      </label>
      <details className="overview-account-picker">
      <summary>Accounts <span>{selected.length}</span></summary>
      <div className="overview-account-options"><p>Choose up to 5 lines</p>
        <div className="overview-account-actions"><button type="button" onClick={() => setChosen(totals.map(item => item.id))}>Totals</button>
          <button type="button" onClick={() => setChosen([])}>Clear</button></div>
        {['total', 'account'].map(kind => <fieldset key={kind}><legend>{kind === 'total' ? 'Totals' : 'Accounts'}</legend>
          {available.filter(item => item.kind === kind).map(item => <label key={item.id} data-tone={item.segment} title={item.formula}>
            <input type="checkbox" aria-label={[item.name, kind === 'total' && 'total', sourceLabel(item)].filter(Boolean).join(' · ')} checked={active.includes(item.id)} disabled={!active.includes(item.id) && selected.length >= 5} onChange={() => toggle(item.id)}/>
            {[item.name, sourceLabel(item)].filter(Boolean).join(' · ')}
          </label>)}</fieldset>)}
      </div>
    </details></div>
    <div className="overview-history-plot" ref={plot} role="group" tabIndex={0} aria-label={`Account history in ${unit}. Use left and right arrow keys to inspect dates.`}
      onKeyDown={keydown} onPointerMove={pointer}>
      <svg viewBox={`${geometry.left} ${geometry.top} ${geometry.right - geometry.left} ${geometry.bottom - geometry.top}`}
        style={{left:geometry.left,top:geometry.top,width:geometry.right - geometry.left,height:geometry.bottom - geometry.top}}
        role="img" aria-labelledby={`${id}-title ${id}-desc`}>
        <title id={`${id}-title`}>{`Account history in ${unit}`}</title>
        <desc id={`${id}-desc`}>Last-observed Living balances and posted Investment cash, with missing observations left as gaps.</desc>
        {geometry.ticks.map((tick, i) => <line key={i} className="overview-history-grid" x1={geometry.left} x2={geometry.right} y1={tick.y} y2={tick.y}/>)}
        {dates.length > 0 && <>
          <line className="overview-history-cursor" x1={geometry.x(index)} x2={geometry.x(index)} y1={geometry.top} y2={geometry.bottom}/>
        </>}
        {selected.map((item, position) => <g key={item.id} fill="none" stroke={color(item)} strokeWidth={item.kind === 'total' ? 2.5 : 1.8} strokeDasharray={dash(item)}>
          {geometry.paths[position].map((points, i) => points.includes(' ') ? <polyline key={i} points={points} vectorEffect="non-scaling-stroke"/> :
            <circle key={i} cx={points.split(',')[0]} cy={points.split(',')[1]} r="3" fill={color(item)}/>)}
          {item.points.length && chartNumber(item.points[index]) !== null && <circle cx={geometry.x(index)} cy={geometry.y(chartNumber(item.points[index]))} r={position === 0 ? 4 : 2.5} fill={color(item)}/>}
        </g>)}
      </svg>
      <div className="overview-history-labels">
        {geometry.ticks.map((tick, i) => <span className="overview-history-y" key={i} style={{top:tick.y,left:geometry.left - 8}}>{tick.label}</span>)}
        {axisDates.map(i =>
          <span className="overview-history-x" key={i} data-edge={singleDate ? 'middle' : i === 0 ? 'start' : i === last ? 'end' : 'middle'}
            style={{left:singleDate ? (geometry.left + geometry.right) / 2 : geometry.x(i)}}>{dates[i].slice(5)}</span>)}
      </div>
      {!selected.some(hasPoints) && <p className="overview-history-empty">{!selected.length && available.length ? 'Select accounts to compare.' : 'No recorded points for this selection.'}</p>}
    </div>
    <div className="overview-history-date">{dates[index] ? <time dateTime={dates[index]}>{dates[index]}</time> : 'No dates'}
      <span title={source}>{recordLabels?.[index] || source}</span></div>
    <div className="overview-history-legend" data-mixed={mixed || undefined} aria-live="polite">
      {[...knownEarlier, ...selected].map(item => {
        const plotted = active.includes(item.id);
        const source = plotted ? sourceLabel(item) : 'Earlier observations · Partial coverage';
        return <div key={item.id} data-tone={item.segment} title={`${item.name} = ${item.formula}`}>
          <span>{plotted && <svg width="24" height="10" aria-hidden="true">
            <line x1="0" x2="24" y1="5" y2="5" stroke={color(item)} strokeWidth="2.5" strokeDasharray={dash(item)}/>
          </svg>}
          <span>{item.name}{source && <small>{source}</small>}</span></span>
          <strong>{overviewAmount(item.points[index])}</strong>
        </div>;
      })}
    </div>
  </figure>;
}
