import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server;
before(async () => {
  server = await createServer({ configFile: false, cacheDir: '.tmp/ui-render-cache',
    optimizeDeps: { noDiscovery: true, entries: [] }, server: { middlewareMode: true, watch: null, hmr: false } });
});
after(async () => { await server?.close(); });
const render = (Component, props) => renderToStaticMarkup(React.createElement(Component, props));

test('plan version trend metrics preserve backend decimal strings and cap selected series', async () => {
  const { metricTrendSeries, visibleTrendSeries } = await server.ssrLoadModule('/demo/src/pages/PlanVersionHistoryCharts.jsx');
  const source = Array.from({ length: 7 }, (_, index) => ({
    id: `plan:${index}`, name: `Synthetic plan ${index}`, inflow: [null, '0.100000000000000001'],
    outflow: ['0', '0.30'], net: ['0', '-0.199999999999999999'],
  }));
  const visible = visibleTrendSeries(source, source.map(item => item.id));
  assert.equal(visible.length, 5);
  assert.deepEqual(metricTrendSeries(visible, 'net')[0], {
    id: 'plan:0', name: 'Synthetic plan 0', points: ['0', '-0.199999999999999999'],
    formula: 'Scheduled inflow minus scheduled outflow.',
  });
  assert.deepEqual(metricTrendSeries(source, 'inflow')[0].points, [null, '0.100000000000000001']);
  assert.equal(visibleTrendSeries(source, ['missing', 'plan:6']).length, 1);
});

test('plan history retains restore controls and discloses same-month per-currency replay', async () => {
  const { default: MonthlyPlans } = await server.ssrLoadModule('/demo/src/pages/MonthlyPlans.jsx');
  const plan = { id: 'rent', name: 'Synthetic rent', kind: 'expense', amount: '10', commodityCode: 'CNY',
    category: 'Home', dayOfMonth: 5, startDate: '2026-01-01', recurringMonthly: true };
  const html = render(MonthlyPlans, { fc: {
    route: { view: 'plans', tab: '2026-12' }, data: {
      planPreview: { version: 2, startDate: '2026-12-01', endDate: '2026-12-31', plans: [plan],
        nextDueDates: {}, currencies: [{ currency: 'CNY', inflow: '0', outflow: '10', net: '-10', count: 1 }],
        occurrences: [], categories: [] },
      plans: [plan], planHistory: { currentVersion: 2, versions: [
        { version: 2, status: 'current', effectiveDate: '2026-12-08', action: 'edit' },
        { version: 1, status: 'archived', effectiveDate: '2026-01-01', action: 'baseline' },
      ] },
    },
  } });
  assert.match(html, /Version trends/);
  assert.match(html, /All versions replay the same forecast month \(2026-12\)/);
  assert.match(html, /no FX conversion/i);
  assert.match(html, /Break down by/);
  assert.match(html, /View v2/);
  assert.match(html, /View or restore v1/);
});
