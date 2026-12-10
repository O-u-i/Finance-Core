import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server;
before(async () => {
  server = await createServer({ configFile: false, cacheDir: '.tmp/ui-render-cache', optimizeDeps: { noDiscovery: true, entries: [] }, server: { middlewareMode: true, watch: null, hmr: false } });
});
after(async () => { await server?.close(); });
const render = (Component, props) => renderToStaticMarkup(React.createElement(Component, props));

test('line geometry connects sample dots directly and gives a compact readable value axis', async () => {
  const { lineGeometry } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const dates = ['2026-11-01','2026-11-12','2026-11-19'];
  const series = [{ id:'balance', name:'Balance', points:['22000','22200','22400'] }];
  const geometry = lineGeometry(dates, series, 640);

  assert.equal(geometry.paths[0].length, 1);
  assert.equal(geometry.paths[0][0].split(' ').length, 3, 'one vertex per observed sample; no stair-step duplicates');
  assert.equal(geometry.dots[0].length, 3, 'every recorded value is exposed as a scatter point');
  assert.ok(geometry.y(22000) > geometry.y(22400));
  assert.ok(geometry.ticks.every(tick => Number.isFinite(tick.y) && Number.isFinite(tick.value)));
  assert.equal(new Set(geometry.ticks.map(tick => tick.label)).size, geometry.ticks.length, 'adjacent ticks remain visually distinct');
  assert.ok(geometry.ticks[0].value > 0, 'positive observations are not needlessly stretched down to zero');
});

test('null samples remain gaps, while unsampled union dates do not add false dots or gaps', async () => {
  const { lineGeometry } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const dates = ['2026-11-01','2026-11-02','2026-11-03','2026-11-04'];
  const legacy = lineGeometry(dates, [{ id:'legacy', points:['1',null,'3','4'] }], 640);
  assert.deepEqual(legacy.paths[0].map(segment => segment.split(' ').length), [1,2]);
  assert.equal(legacy.dots[0].length, 3);

  const comparison = lineGeometry(dates, [{ id:'sampled', points:['5','5',null,'7'], sampled:[true,false,true,true] }], 640);
  assert.deepEqual(comparison.paths[0].map(segment => segment.split(' ').length), [1,1]);
  assert.deepEqual(comparison.dots[0].map(point => point.index), [0,3]);

  const bridge = lineGeometry(dates, [{ id:'sparse', points:['5','5','5','7'], sampled:[true,false,false,true] }], 640);
  assert.equal(bridge.paths[0].length, 1, 'other series dates are skipped rather than breaking a sparse series');
  assert.deepEqual(bridge.dots[0].map(point => point.index), [0,3]);
  assert.equal(bridge.paths[0][0].split(' ').length, 2, 'the next actual point is joined by one straight segment');
});

test('generic line history supports ordered version labels, point details and independent series', async () => {
  const { LineHistoryPlot } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const html = render(LineHistoryPlot, {
    title:'CF plan version history', unit:'CNY', xLabels:['v3','v4','v5'], activeIndex:1,
    pointDetails:['2026-09-01','2026-10-01','2026-11-01'],
    series:[
      { id:'inflow', name:'Inflow', points:['100','120','140'], color:'#23623D' },
      { id:'outflow', name:'Outflow', points:['30','40','50'], color:'#2D5C92' },
      { id:'net', name:'Netflow', points:['70','80','90'], color:'#9B5B2D' },
    ],
  });
  assert.match(html, /CF plan version history/);
  assert.match(html, /v1|v3/); // version labels are kept as labels, not parsed as dates
  assert.match(html, /2026-10-01/);
  assert.match(html, /Inflow/);
  assert.equal((html.match(/class="overview-history-dot"/g) || []).length, 9);
  assert.equal((html.match(/<polyline /g) || []).length, 3);
});

test('Overview keeps the shared History date control and all extreme geometry finite', async () => {
  const { default: OverviewLineChart, lineGeometry } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const dates = ['2026-10-15','2026-11-01','2026-11-19'];
  const history = { dates, series:[{ id:'total', kind:'total', name:'Living balance', segment:'living', category:'living-balance', formula:'Synthetic total', points:['1' + '0'.repeat(308),'-' + '1' + '0'.repeat(308),'1' + '0'.repeat(309)] }] };
  const html = render(OverviewLineChart, { history, unit:'CNY' });
  assert.match(html, /History date/);
  assert.match(html, /aria-haspopup="listbox"/);
  assert.match(html, /overview-history-cursor/);
  assert.doesNotMatch(html, /NaN|Infinity/);
  const extreme = lineGeometry(dates, history.series, 400);
  assert.doesNotMatch(JSON.stringify({ paths:extreme.paths, dots:extreme.dots, ticks:extreme.ticks }), /NaN|Infinity/);
});
