import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Help, Select } from '../components.jsx';
import { chartNumber, overviewAmount } from './OverviewBarChart.jsx';

const colors = {
  living: ['#23623D', '#4E7935', '#256E57', '#628043', '#3E7355'],
  investment: ['#2D5C92', '#4A6A9E', '#316E8E', '#455C88', '#4268A6'],
};
const plotColors = ['#23623D', '#2D5C92', '#9B5B2D', '#75539A', '#3F7B83'];
const order = ['living-balance', 'living-liability', 'investment-cash'];

export function earlierSeriesIds(history) {
  const series = history?.series || [];
  const mixed = new Set(series.filter(item => item.id.startsWith('earlier:')).map(item => item.category));
  return new Set(series.filter(item => item.id.startsWith('earlier:') ||
    (history.earlierCategories?.includes(item.category) && !mixed.has(item.category))).map(item => item.id));
}

function actualAmounts(series) {
  return series.flatMap(item => item.points.flatMap((amount, index) => {
    if (item.sampled && !item.sampled[index]) return [];
    const value = chartNumber(amount);
    return value === null ? [] : [value];
  }));
}

function niceStep(rough) {
  if (!(rough > 0) || !Number.isFinite(rough)) return 1;
  const exponent = Math.floor(Math.log10(rough));
  const magnitude = 10 ** exponent;
  const fraction = rough / magnitude;
  const nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10;
  return Math.max(Number.MIN_VALUE, nice * magnitude);
}

function decimalPlaces(value) {
  for (let digits = 0; digits <= 12; digits += 1) {
    if (Number(value.toFixed(digits)) === value) return digits;
  }
  return 12;
}

function tickLabel(value, step) {
  const absolute = Math.abs(value);
  const divisor = absolute >= 1e9 ? 1e9 : absolute >= 1e6 ? 1e6 : absolute >= 1e3 ? 1e3 : 1;
  const suffix = divisor === 1e9 ? 'B' : divisor === 1e6 ? 'M' : divisor === 1e3 ? 'K' : '';
  const unitStep = step / divisor;
  const decimals = decimalPlaces(unitStep);
  const rounded = Number((value / divisor).toFixed(decimals));
  return rounded === 0 ? '0' : `${rounded.toFixed(decimals)}${suffix}`;
}

// Only plot geometry uses Number. Money and percentages come from the FC backend.
// `sampled:false` omits union dates; `sampled:true, point:null` is a real gap.
export function lineGeometry(dates, series, width = 640, orderedRecords = false) {
  const height = 224, left = 64, right = width - 16, top = 12, bottom = 192;
  const values = actualAmounts(series);
  const magnitude = values.reduce((maximum, value) => Math.max(maximum, Math.abs(value)), 0) || 1;
  const normalized = values.map(value => value / magnitude);
  const minValue = normalized.reduce((minimum, value) => Math.min(minimum, value), normalized.length ? Infinity : -1);
  const maxValue = normalized.reduce((maximum, value) => Math.max(maximum, value), normalized.length ? -Infinity : 1);
  const range = maxValue - minValue;
  const padding = range ? range * 0.07 : Math.max(Math.abs(maxValue) * 0.05, 0.05);
  let low = minValue - padding, high = maxValue + padding;
  const rawStep = niceStep(((high - low) / 4) * magnitude);
  const step = rawStep / magnitude;
  low = Math.floor(low / step) * step;
  high = Math.ceil(high / step) * step;
  if (!(high > low)) { low -= 1; high += 1; }
  const span = high - low;
  const first = Date.parse(dates[0]), last = Date.parse(dates.at(-1));
  const x = index => {
    if (dates.length < 2 || (!orderedRecords && (!Number.isFinite(first) || !Number.isFinite(last) || first === last))) return (left + right) / 2;
    const fraction = orderedRecords ? index / (dates.length - 1) : (Date.parse(dates[index]) - first) / (last - first);
    return left + fraction * (right - left);
  };
  const y = value => bottom - ((value / magnitude - low) / span) * (bottom - top);
  const paths = [], dots = [];
  for (const item of series) {
    const segments = [], marks = [];
    let current = [];
    const flush = () => { if (current.length) segments.push(current.join(' ')); current = []; };
    item.points.forEach((amount, index) => {
      if (item.sampled && !item.sampled[index]) return;
      const number = chartNumber(amount);
      if (number === null) { flush(); return; }
      const point = `${x(index)},${y(number)}`;
      current.push(point);
      marks.push({ x: x(index), y: y(number), index, value: number });
    });
    flush(); paths.push(segments); dots.push(marks);
  }
  const firstTick = Math.ceil(low / step - 1e-10), lastTick = Math.floor(high / step + 1e-10);
  const tickCount = Math.min(7, Math.max(2, lastTick - firstTick + 1));
  let ticks;
  if (range === 0) {
    const raw = maxValue * magnitude;
    const value = Number.isFinite(raw) ? raw : Math.sign(maxValue) * Number.MAX_VALUE;
    ticks = [{ value, y: y(maxValue), label: tickLabel(value, Math.abs(value) || 1) }];
  } else {
    ticks = Array.from({ length: tickCount }, (_, index) => {
      const normalizedValue = (firstTick + index) * step;
      const raw = normalizedValue * magnitude;
      const value = Number.isFinite(raw) ? raw : Math.sign(normalizedValue) * Number.MAX_VALUE;
      return { value, y: bottom - ((normalizedValue - low) / span) * (bottom - top), label: tickLabel(value, rawStep) };
    });
  }
  return { height, left, right, top, bottom, paths, dots, ticks, x, y };
}

function axisDateLabel(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value.slice(5) : value;
}

/** Shared plotting surface for dated samples and ordered version histories. */
export function LineHistoryPlot({
  title = 'History', unit, xLabels = [], series = [], selectedIds,
  orderedX = true, pointDetails = [], initialIndex,
  activeIndex: controlledIndex, onActiveIndexChange,
  headerExtra, toolbar, legend, className = '', colorForSeries, dashForSeries,
}) {
  const id = useId(), plot = useRef(null);
  const [width, setWidth] = useState(640);
  const [localIndex, setLocalIndex] = useState(initialIndex ?? xLabels.length - 1);
  const chosen = selectedIds ? series.filter(item => selectedIds.includes(item.id)) : series;
  const activeIndex = controlledIndex == null ? localIndex : controlledIndex;
  const index = xLabels.length ? Math.max(0, Math.min(xLabels.length - 1, activeIndex ?? xLabels.length - 1)) : -1;
  const geometry = lineGeometry(xLabels, chosen, width, orderedX);
  useEffect(() => {
    if (initialIndex != null && controlledIndex == null) setLocalIndex(Math.min(Math.max(0, initialIndex), Math.max(0, xLabels.length - 1)));
  }, [initialIndex, xLabels.length, controlledIndex]);
  useEffect(() => {
    if (!plot.current) return undefined;
    const observer = new ResizeObserver(entries => setWidth(Math.max(112, Math.round(entries[0].contentRect.width))));
    observer.observe(plot.current); return () => observer.disconnect();
  }, []);
  const moveTo = next => {
    if (controlledIndex == null) setLocalIndex(next);
    onActiveIndexChange?.(next);
  };
  const pointer = event => {
    if (!xLabels.length) return;
    const box = event.currentTarget.getBoundingClientRect();
    const local = (event.clientX - box.left) / box.width * width;
    let nearest = 0;
    for (let i = 1; i < xLabels.length; i += 1) if (Math.abs(geometry.x(i) - local) < Math.abs(geometry.x(nearest) - local)) nearest = i;
    moveTo(nearest);
  };
  const keydown = event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key) || !xLabels.length) return;
    event.preventDefault();
    moveTo(event.key === 'Home' ? 0 : event.key === 'End' ? xLabels.length - 1 : Math.max(0, Math.min(xLabels.length - 1, index + (event.key === 'ArrowLeft' ? -1 : 1))));
  };
  const middle = Math.floor((xLabels.length - 1) / 2);
  const labelIndexes = xLabels.length <= 3 ? xLabels.map((_, i) => i) : [0, middle, xLabels.length - 1];
  const source = pointDetails[index] || '';
  return <figure className={`overview-chart overview-history-chart ${className}`.trim()}>
    <figcaption><h2>{title}</h2>{headerExtra}</figcaption>
    <div className="overview-chart-tools">{toolbar || <span>{unit}</span>}</div>
    <div className="overview-history-plot" ref={plot} role="group" tabIndex={0}
      aria-label={`${title}${unit ? ` in ${unit}` : ''}. Use left and right arrow keys to inspect points.`}
      onKeyDown={keydown} onPointerMove={pointer}>
      <svg viewBox={`${geometry.left} ${geometry.top} ${geometry.right - geometry.left} ${geometry.bottom - geometry.top}`}
        style={{left:geometry.left,top:geometry.top,width:geometry.right - geometry.left,height:geometry.bottom - geometry.top}}
        role="img" aria-labelledby={`${id}-title ${id}-desc`}>
        <title id={`${id}-title`}>{`${title}${unit ? ` in ${unit}` : ''}`}</title>
        <desc id={`${id}-desc`}>Straight lines connect consecutive recorded samples. Missing observations remain gaps.</desc>
        {geometry.ticks.map((tick, i) => <line key={i} className="overview-history-grid" x1={geometry.left} x2={geometry.right} y1={tick.y} y2={tick.y}/>)}
        {index >= 0 && <line className="overview-history-cursor" x1={geometry.x(index)} x2={geometry.x(index)} y1={geometry.top} y2={geometry.bottom}/>}
        {chosen.map((item, position) => {
          const color = colorForSeries?.(item, position) || item.color || plotColors[position % plotColors.length];
          const dash = dashForSeries?.(item, position) || item.strokeDasharray;
          const marks = geometry.dots[position];
          const selectedSample = index >= 0 && (!item.sampled || item.sampled[index]) ? chartNumber(item.points[index]) : null;
          return <g key={item.id} fill="none" stroke={color} strokeWidth={item.kind === 'total' ? 2.5 : 1.8}
            strokeDasharray={dash}>
            {geometry.paths[position].filter(points => points.includes(' ')).map((points, i) => <polyline key={`line-${i}`} points={points} vectorEffect="non-scaling-stroke"/>)}
            {marks.map(point => <circle key={point.index} className="overview-history-dot" cx={point.x} cy={point.y} r="3" fill={color} stroke={color} />)}
            {selectedSample !== null && <circle className="overview-history-selected-dot" cx={geometry.x(index)} cy={geometry.y(selectedSample)} r="4" fill={color} stroke={color} />}
          </g>;
        })}
      </svg>
      <div className="overview-history-labels">
        {geometry.ticks.map((tick, i) => <span className="overview-history-y" key={i} style={{top:tick.y,left:geometry.left - 8}}>{tick.label}</span>)}
        {labelIndexes.map(i => <span className="overview-history-x" key={i}
          data-edge={xLabels.length === 1 ? 'middle' : i === 0 ? 'start' : i === xLabels.length - 1 ? 'end' : 'middle'}
          style={{left:xLabels.length === 1 ? (geometry.left + geometry.right) / 2 : geometry.x(i)}}>{axisDateLabel(xLabels[i])}</span>)}
      </div>
      {!chosen.some(item => geometry.dots[chosen.indexOf(item)].length) && <p className="overview-history-empty">{series.length && selectedIds?.length === 0 ? 'Select lines to compare.' : 'No recorded points for this selection.'}</p>}
    </div>
    <div className="overview-history-date">{index >= 0 ? <time>{xLabels[index]}</time> : 'No dates'}{source && <span>{source}</span>}</div>
    {legend !== undefined ? legend : <div className="overview-history-legend" aria-live="polite">
      {chosen.map(item => <div key={item.id} title={item.formula || item.name}>
        <span><span className="overview-history-swatch" style={{background:colorForSeries?.(item, chosen.indexOf(item)) || item.color || plotColors[chosen.indexOf(item) % plotColors.length]}} aria-hidden="true"/>{item.name}</span>
        <strong>{overviewAmount(item.points[index])}{unit ? ` ${unit}` : ''}</strong>
      </div>)}
    </div>}
  </figure>;
}

export default function OverviewLineChart({ history, unit, published = false }) {
  const dates = history?.dates || [], available = history?.series || [];
  const earlier = earlierSeriesIds(history);
  const [chosen, setChosen] = useState(null);
  const [cursor, setCursor] = useState(null);
  useEffect(() => { setCursor(null); }, [history]);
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
  const dateOptions = useMemo(() => (history?.dates || []).map((day, position) => ({
    value: String(position), label: `${day}${recordLabels?.[position] && recordLabels[position] !== 'Day end' ? ` · ${recordLabels[position]}` : ''}`,
  })), [history?.dates, recordLabels]);
  const earlierGaps = new Set(totals.filter(item => earlier.has(item.id) && item.points[index] == null).map(item => item.category));
  const knownEarlier = available.filter(item => item.kind === 'account' && earlier.has(item.id) &&
    earlierGaps.has(item.category) && item.points[index] != null && !active.includes(item.id));
  const toggle = identifier => setChosen(active.includes(identifier) ? active.filter(item => item !== identifier) :
    selected.length < 5 ? [...selected.map(item => item.id), identifier] : active);
  const color = item => colors[item.segment][item.kind === 'total' ? (item.category === 'living-liability' ? 1 : 0) : (active.indexOf(item.id) % 4) + 1];
  const hasPublishedLiving = published && available.some(item => item.segment === 'living' && !earlier.has(item.id));
  const mixed = earlier.size > 0 && hasPublishedLiving;
  const dash = item => earlier.has(item.id) ? '4 4' : active.indexOf(item.id) > 1 && (!mixed || item.segment !== 'living')
    ? `${6 + active.indexOf(item.id) * 2} 4` : undefined;
  const sourceLabel = item => earlier.has(item.id) ? 'Earlier observations' : hasPublishedLiving && earlier.size && item.segment === 'living' ? 'Published' : '';
  const last = dates.length - 1, source = earlier.size ? 'Earlier Living observations use actual dates or month ends' :
    published ? 'Published Living records · posted Investment cash' : 'Earlier Living observations · posted Investment cash';
  const legend = <div className="overview-history-legend" data-mixed={mixed || undefined} aria-live="polite">
    {[...knownEarlier, ...selected].map(item => {
      const plotted = active.includes(item.id);
      const sourceName = plotted ? sourceLabel(item) : 'Earlier observations · Partial coverage';
      return <div key={item.id} data-tone={item.segment} title={`${item.name} = ${item.formula}`}>
        <span>{plotted && <svg width="24" height="10" aria-hidden="true">
          <line x1="0" x2="24" y1="5" y2="5" stroke={color(item)} strokeWidth="2.5" strokeDasharray={dash(item)}/>
        </svg>}
        <span>{item.name}{sourceName && <small>{sourceName}</small>}</span></span>
        <strong>{overviewAmount(item.points[index])}</strong>
      </div>;
    })}
  </div>;
  const toolbar = <>
    <div className="overview-history-date-control"><Select label={<><span>History date</span><span className="sr-only"> in {unit}</span></>}
      value={dates.length ? String(index) : ''} onChange={value => setCursor(Number(value))}
      options={dateOptions} disabled={!dates.length} showTags={false}/></div>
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
    </details>
  </>;
  return <LineHistoryPlot title="Account history" unit={unit} xLabels={dates} series={selected}
    orderedX={!!recordLabels} activeIndex={index} onActiveIndexChange={setCursor} pointDetails={recordLabels || dates.map(() => source)}
    headerExtra={<Help label="Account history formulas">{selected.map(item => `${item.name} = ${item.formula}`).join(' · ') || 'Select an account'}</Help>}
    toolbar={toolbar} legend={legend} colorForSeries={color} dashForSeries={dash} className="overview-account-history"/ >;
}
