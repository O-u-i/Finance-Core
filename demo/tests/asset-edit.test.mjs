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

test('Living asset rows expose an edit action and registry fields', async () => {
  const { AssetsLiabilities, AssetEditForm } = await server.ssrLoadModule('/demo/src/pages/PersonalFinance.jsx');
  const fc = {
    route: { view: 'assets', tab: 'valuations', month: '2026-08' },
    data: {
      assets: [{ id: 'vehicle', name: 'Synthetic vehicle', assetType: 'car', currency: 'CNY', purchasedDate: '2026-07-01', purchaseCost: '1000', ownerPartyId: 'owner', ownershipShare: '1', note: 'Registry note' }],
      observations: [], commodities: [{ code: 'CNY', kind: 'currency', status: 'active' }], parties: [{ id: 'owner', name: 'Owner' }], financialAccounts: [],
    }, busy: false, readonly: false, canLeave: () => true, discardChanges() {}, markDirty() {}, clean() {}, ledger() {}, run() {},
  };
  const html = render(AssetsLiabilities, { fc });
  assert.match(html, /Edit asset/);
  assert.match(html, /Asset type/);
  const editHtml = render(AssetEditForm, { fc, asset: fc.data.assets[0], save() {} });
  assert.match(editHtml, /Registry note/);
  assert.match(editHtml, /name="assetType"/);

  fc.data.assets[0].disposedMonth = '2026-08';
  fc.data.observations = [{ id: 'valuation', subjectId: 'vehicle', month: '2026-08', kind: 'valuation', amount: '1000', confirmed: true }];
  const lastIncludedMonth = render(AssetsLiabilities, { fc });
  assert.match(lastIncludedMonth, /Last included month 2026-08/);
  assert.match(lastIncludedMonth, /Edit valuation/);

  fc.route.month = '2026-09';
  const afterDisposal = render(AssetsLiabilities, { fc });
  assert.match(afterDisposal, />Disposed<\/span>/);
  assert.match(afterDisposal, /Last included month 2026-08/);
  assert.doesNotMatch(afterDisposal, /(?:Edit|Record) valuation/);
});

