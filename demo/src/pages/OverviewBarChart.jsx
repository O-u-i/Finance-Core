import React, { useId, useState } from 'react';
import { Help } from '../components.jsx';

// Keep every decimal digit from the server; Number is used only for plot geometry.
export function overviewAmount(value, signed = false) {
  if (value == null) return '—';
  const raw = String(value);
  const [integer, fraction] = raw.split('.');
  const sign = signed && !raw.startsWith('-') && !/^0(?:\.0+)?$/.test(raw) ? '+' : '';
  return sign + integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (fraction === undefined ? '' : `.${fraction}`);
}

export function chartNumber(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function axisLabel(value) {
  if (value < 0) return `-${axisLabel(-value)}`;
  if (value >= 1000000000) return `${(value / 1000000000).toFixed(1)}B`;
  if (value >= 1000000) return `${(value / 1000000).toFixed(1)}M`;
  if (value >= 1000) return `${(value / 1000).toFixed(1)}K`;
  return Number(value.toPrecision(3)).toString();
}

export default function OverviewBarChart({ title, unit, rows, help, controls, variant = 'bar', tone = 'investment', signed = false, axisMax }) {
  const id = useId(), [selection, setSelection] = useState(0);
  const known = rows.map(row => ({ ...row, numeric: chartNumber(row.amount) })).filter(row => row.numeric !== null);
  const maximum = axisMax ?? Math.max(0, ...known.map(row => Math.abs(row.numeric)));
  const hasPositive = known.some(row => row.numeric > 0);
  const hasNegative = known.some(row => row.numeric < 0);
  const mixed = hasPositive && hasNegative;
  const zero = mixed ? 160 : hasNegative ? 312 : 8;
  const scale = mixed ? 152 : 304;
  const selected = rows[selection] || rows[0];
  return <figure className="overview-chart" data-tone={tone}>
    <figcaption id={`${id}-title`}><h2>{title}</h2>{help && <Help label={title}>{help}</Help>}</figcaption>
    <div className="overview-chart-tools"><span>{unit}</span>{controls}</div>
    <div className="overview-chart-rows" role="group" aria-labelledby={`${id}-title`}>
        {rows.map((row, index) => {
          const numeric = chartNumber(row.amount);
          const end = numeric === null || !maximum ? zero : zero + (numeric / maximum) * scale;
          const focal = row === selected;
          const label = `${row.label}: ${row.amount ?? 'Unknown'} ${unit}`;
          return <button key={row.id || row.label} type="button" className="overview-chart-row" aria-pressed={focal}
            aria-label={label} title={row.formula || `${label}${row.detail ? ` · ${row.detail}` : ''}`} data-tone={row.tone || tone}
            onClick={() => setSelection(index)} onFocus={() => setSelection(index)}>
            <span className="overview-chart-label">{row.label}{row.partial && <span className="overview-partial">Partial</span>}</span>
            <span className="overview-chart-value">{overviewAmount(row.amount, signed)}{row.amount != null && unit === '%' ? '%' : ''}</span>
            <svg className="overview-bar" viewBox="0 0 320 20" preserveAspectRatio="none" aria-hidden="true">
              <line className="overview-track" x1="8" x2="312" y1="10" y2="10"/>
              <line className="overview-zero" x1={zero} x2={zero} y1="0" y2="20"/>
              {numeric !== null && (variant === 'dot' || numeric === 0 ? <>
                <line className="overview-stem" x1={zero} x2={end} y1="10" y2="10"/>
                <circle className="overview-mark" cx={end} cy="10" r="4"/>
              </> : <rect className="overview-mark" x={Math.min(zero, end)} y="5" width={Math.abs(end - zero)} height="10" rx="2"/>)}
            </svg>
          </button>;
        })}
        {!rows.length && <p className="overview-chart-detail">No accounts for this selection</p>}
    </div>
    <div className="overview-chart-axis" aria-hidden="true"><span>{hasNegative ? axisLabel(-maximum) : known.length || axisMax != null ? '0' : '—'}</span>
      {mixed && <span>0</span>}<span>{hasPositive || axisMax != null ? axisLabel(maximum) : known.length ? '0' : '—'}</span></div>
    <p className="overview-chart-detail" title={selected?.detail} aria-live="polite">{selected?.detail || (selected?.amount == null ? 'No recorded value' : '\u00a0')}</p>
  </figure>;
}
