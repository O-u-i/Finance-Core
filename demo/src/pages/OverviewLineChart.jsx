import React, { useEffect, useId, useRef, useState } from 'react';
import { Help } from '../components.jsx';
import { axisLabel, chartNumber, overviewAmount } from './OverviewBarChart.jsx';

const colors = {
  living: ['#23623D', '#4E7935', '#256E57', '#628043', '#3E7355'],
  investment: ['#2D5C92', '#4A6A9E', '#316E8E', '#455C88', '#4268A6'],
};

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
  const [chosen, setChosen] = useState(() => available.filter(item => item.kind === 'total').slice(0, 5).map(item => item.id));
  const [cursor, setCursor] = useState(null), [width, setWidth] = useState(640);
  useEffect(() => { setChosen(current => current.filter(identifier => available.some(item => item.id === identifier))); setCursor(null); }, [history]);
  useEffect(() => {
    if (!plot.current) return undefined;
    const observer = new ResizeObserver(entries => setWidth(Math.max(260, Math.round(entries[0].contentRect.width))));
    observer.observe(plot.current); return () => observer.disconnect();
  }, []);
  const selected = available.filter(item => chosen.includes(item.id)).slice(0, 5);
  const index = Math.min(cursor ?? dates.length - 1, dates.length - 1);
  const recordLabels = history?.recordLabels;
  const geometry = lineGeometry(dates, selected, width, !!recordLabels);
  const toggle = identifier => setChosen(current => current.includes(identifier) ? current.filter(item => item !== identifier) : current.length < 5 ? [...current, identifier] : current);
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
  const color = (item, position) => colors[item.segment][item.kind === 'total' ? (item.category === 'living-liability' ? 1 : 0) : (position % 4) + 1];
  return <figure className="overview-chart overview-history-chart">
    <figcaption><h2>Account history</h2><Help label="Account history formulas">{selected.map(item => `${item.name} = ${item.formula}`).join(' · ') || 'Select an account'}</Help></figcaption>
    <div className="overview-chart-tools"><span>{unit}</span><details className="overview-account-picker">
      <summary>Accounts <span>{selected.length}</span></summary>
      <div className="overview-account-options"><p>Choose up to 5 lines</p>
        <div className="overview-account-actions"><button type="button" onClick={() => setChosen(available.filter(item => item.kind === 'total').slice(0, 5).map(item => item.id))}>Totals</button>
          <button type="button" onClick={() => setChosen([])}>Clear</button></div>
        {['total', 'account'].map(kind => <fieldset key={kind}><legend>{kind === 'total' ? 'Totals' : 'Accounts'}</legend>
          {available.filter(item => item.kind === kind).map(item => <label key={item.id} data-tone={item.segment} title={item.formula}>
            <input type="checkbox" aria-label={`${item.name}${kind === 'total' ? ' · total' : ''}`} checked={chosen.includes(item.id)} disabled={!chosen.includes(item.id) && selected.length >= 5} onChange={() => toggle(item.id)}/>{item.name}{kind === 'total' ? ' · total' : ''}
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
        {selected.map((item, position) => <g key={item.id} fill="none" stroke={color(item, position)} strokeWidth={item.kind === 'total' ? 2.5 : 1.8} strokeDasharray={position > 1 ? `${6 + position * 2} 4` : undefined}>
          {geometry.paths[position].map((points, i) => points.includes(' ') ? <polyline key={i} points={points} vectorEffect="non-scaling-stroke"/> :
            <circle key={i} cx={points.split(',')[0]} cy={points.split(',')[1]} r="3" fill={color(item, position)}/>)}
          {item.points.length && chartNumber(item.points[index]) !== null && <circle cx={geometry.x(index)} cy={geometry.y(chartNumber(item.points[index]))} r={position === 0 ? 4 : 2.5} fill={color(item, position)}/>}
        </g>)}
      </svg>
      <div className="overview-history-labels">
        {geometry.ticks.map((tick, i) => <span className="overview-history-y" key={i} style={{top:tick.y,left:geometry.left - 8}}>{tick.label}</span>)}
        {dates.length > 0 && [...new Set([0, Math.floor((dates.length - 1) / 2), dates.length - 1])].map(i =>
          <span className="overview-history-x" key={i} data-edge={i === 0 ? 'start' : i === dates.length - 1 ? 'end' : 'middle'}
            style={{left:geometry.x(i)}}>{dates[i].slice(5)}</span>)}
      </div>
      {!selected.length && <p className="overview-history-empty">Select accounts to compare.</p>}
    </div>
    <div className="overview-history-date">{dates[index] || 'No dates'} <span>{recordLabels ? recordLabels[index] :
      published ? 'Published Living records · Investment cash by day' : 'Living observations carried forward · Investment posted cash'}</span></div>
    <div className="overview-history-legend" aria-live="polite">{selected.map((item, position) => <div key={item.id} data-tone={item.segment} title={`${item.name} = ${item.formula}`}>
      <span><svg width="24" height="10" aria-hidden="true"><line x1="0" x2="24" y1="5" y2="5" stroke={color(item, position)} strokeWidth="2.5" strokeDasharray={position > 1 ? `${6 + position * 2} 4` : undefined}/></svg>{item.name}</span>
      <strong>{overviewAmount(item.points[index])}</strong>
    </div>)}</div>
  </figure>;
}
