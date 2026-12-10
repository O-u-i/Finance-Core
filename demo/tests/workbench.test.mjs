import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server, components;
before(async () => {
  server = await createServer({ configFile: false, cacheDir: '.tmp/ui-render-cache', optimizeDeps: { noDiscovery: true, entries: [] }, server: { middlewareMode: true, watch: null, hmr: false } });
  components = await server.ssrLoadModule('/demo/src/components.jsx');
});
after(async () => { await server?.close(); });
const render = (Component, props) => renderToStaticMarkup(React.createElement(Component, props));

test('generic API access exposes exact Read Write Both scopes while FRAG stays read only', async () => {
  const {accessScopes, tokenStatus} = await server.ssrLoadModule('/demo/src/pages/Settings.jsx');
  assert.deepEqual(Array.from(accessScopes('read')), ['ledger:read']);
  assert.deepEqual(Array.from(accessScopes('write')), ['ledger:write']);
  assert.deepEqual(Array.from(accessScopes('both')), ['ledger:read','ledger:write']);
  assert.throws(() => accessScopes('unknown'));
  assert.equal(tokenStatus({revokedAt:'2026-01-01'}),'Revoked');
  assert.equal(tokenStatus({expiresAt:'2000-01-01T00:00:00Z'}),'Expired');
  assert.equal(tokenStatus({}),'Active');
  const {pageSections} = await server.ssrLoadModule('/demo/src/navigation.js');
  assert.ok(pageSections('settings').some(item=>item.key==='api-access'));
});

test('Settings sidebar sections follow the same order as the page content', async () => {
  const {default: Settings} = await server.ssrLoadModule('/demo/src/pages/Settings.jsx');
  const {pageSections} = await server.ssrLoadModule('/demo/src/navigation.js');
  const workspace = {id:'synthetic',displayName:'Synthetic',kind:'sandbox',status:'active'};
  const html = render(Settings, {fc:{workspace,workspaces:[workspace],client:{},data:{tokens:[]},
    setup:{ready:true,sessionReady:true,workspaceReady:true,masterReady:true,loaded:true,currencyCount:1,accountCount:2},
    busy:false,readonly:false,health:{},controlUndo:null}});
  const sections = [...html.matchAll(/data-section-title="([^"]+)"/g)].map(match => match[1].replaceAll('&amp;', '&'));
  assert.deepEqual(sections, pageSections('settings').map(section => section.label));
});

test('permanent deletion requires a typed name and visibly explains irreversible scope', async () => {
  const {PermanentDeleteConfirmation} = await server.ssrLoadModule('/demo/src/pages/Settings.jsx');
  for (const kind of ['Vault','token']) {
    const html = render(PermanentDeleteConfirmation,{target:{kind,id:'synthetic-id',name:'Synthetic name'},busy:false,onClose(){},onDelete(){}});
    assert.match(html,/No undo/); assert.match(html,/Type the exact name to confirm/);
    assert.match(html,/role="alert"/); assert.match(html,/Record ID: synthetic-id/);
    assert.match(html,/type="submit" disabled=""/);
    if(kind==='Vault') { assert.match(html,/revokes its tokens/); assert.match(html,/Backups and exports are kept/); }
  }
});

test('workspaces keep retired rows in a closed disclosure and distinguish duplicates', async () => {
  const {WorkspaceSettings} = await server.ssrLoadModule('/demo/src/pages/Settings.jsx');
  const active = {id:'retained',displayName:'Synthetic',kind:'personal',status:'active',slug:'synthetic'};
  const retired = {...active,id:'retired',slug:'synthetic-2',status:'archived'};
  const quarantine = {...active,id:'quarantine',status:'quarantined',slug:'synthetic-3'};
  const html = render(WorkspaceSettings, {fc:{workspace:active,workspaces:[active,retired,quarantine]}});
  assert.match(html, /Active workspaces/);
  assert.match(html, /<details class="settings-fold"><summary>Archived &amp; quarantined <span>2/);
  assert.match(html, /synthetic-2/);
  assert.match(html, /synthetic-3/);
  assert.match(html, /Open read-only/);
  assert.match(html, /Delete permanently/);
  const empty = render(WorkspaceSettings, {fc:{workspaces:[quarantine]}});
  assert.match(empty, /No active workspaces/);
  assert.match(empty, /<details class="settings-fold" open=""><summary>Archived/);
});

test('issued access displays view actions only for recoverable active credentials', async () => {
  const {default: Settings} = await server.ssrLoadModule('/demo/src/pages/Settings.jsx');
  const workspace = {id:'synthetic',displayName:'Synthetic',kind:'sandbox',status:'active'};
  const token = {name:'Remembered', id:'remembered', scopes:['ledger:read'], canReveal:true};
  const tokens = [token, {...token,name:'Connection', id:'reader',readGrant:{mode:'living'}},
    {...token,name:'Earlier',id:'earlier',canReveal:false}, {...token,name:'Revoked',id:'revoked',revokedAt:'2026-01-01'}];
  const html = render(Settings, {fc:{workspace,workspaces:[workspace],client:{},data:{tokens},
    setup:{ready:true,loaded:true,currencyCount:1,accountCount:2},health:{}}});
  for (const label of ['Show token', 'Show connection', 'Token not viewable', 'Copy access token']) {
    assert.equal((html.match(new RegExp(label, 'g')) || []).length, label === 'Copy access token' ? 0 : 1);
  }
  assert.doesNotMatch(html, /Shown once|supports the same active currency/);
});

test('local reader defaults to selected items and keeps the optional FRAG export', async () => {
  const {pageSections} = await server.ssrLoadModule('/demo/src/navigation.js');
  assert.ok(pageSections('settings').some(item=>item.key==='reader-access' && item.label==='Read-only connections'));
  const {default:Access,connectionConfiguration} = await server.ssrLoadModule('/demo/src/ReaderAccess.jsx');
  const fc={workspace:{id:'test-vault'},workspaces:[{id:'test-vault',displayName:'Synthetic sandbox',kind:'sandbox',status:'active'}],client:{},busy:false};
  const html=render(Access,{fc});
  assert.match(html,/<details class="settings-fold"><summary>New connection/);
  assert.match(html,/Create read-only connection/); assert.match(html,/Selected items/);
  assert.match(html,/Choose readable items/); assert.match(html,/type="submit" disabled=""/);
  assert.match(html,/Living/); assert.match(html,/Investment/); assert.match(html,/All financial data/);
  assert.doesNotMatch(html,/workspaceId|RECORDS_JSON|READ_TOKEN|fcv3r_/);
  const created={data:{workspaceIds:['test-vault'],scopes:['ledger:read'],readGrant:{mode:'living',itemIds:[]}},token:'synthetic-one-time-reader-token'};
  const text=connectionConfiguration(created,'http://127.0.0.1:8788','http://localhost:5174');
  assert.equal(text.split('\n').filter(Boolean).length,4);
  assert.match(text,/FINANCE_CORE_PLUGIN_RECORDS_JSON=\{"test-vault":\[\]\}/);
  assert.match(text,/READ_TOKEN=synthetic-one-time-reader-token/);
  assert.throws(()=>connectionConfiguration({...created,data:{...created.data,scopes:['ledger:read','ledger:write']}},'http://127.0.0.1:8788','http://localhost:5174'));
  assert.throws(()=>connectionConfiguration(created,'https://external.example','http://localhost:5174'));
});

test('ready identity can be FINCR-only without changing the full authentication Logo', () => {
  assert.match(render(components.Logo, {}), /Finance Core/);
  const ready = render(components.Logo, { markOnly:true, small:true });
  assert.match(ready, /alt="FINCR"/);
  assert.doesNotMatch(ready, /Finance Core|Local finance/);
});

test('shared record rows keep exact amounts, metadata, semantic state and fixed action slots', () => {
  const html = render(components.RecordRow, { title:'Synthetic account', meta:'2026-09-12', amount:'9007199254740993.12', currency:'CNY',
    status:React.createElement(components.Status,{state:'warning'},'Pending'), actions:React.createElement('button',{},'Details') });
  for(const slot of ['record-identity','record-primary','record-actions']) assert.match(html,new RegExp(slot));
  assert.match(html,/9007199254740993.12/); assert.match(html,/data-state="warning"/);
  assert.ok(html.indexOf('record-identity')<html.indexOf('record-primary')&&html.indexOf('record-primary')<html.indexOf('record-actions'));
});

test('ordinary panel explanations use help while irreversible notices remain visible', () => {
  const html = render(components.Panel, { title:'Synthetic operation', description:'Ordinary calculation explanation.', notice:'No ordinary undo.' });
  assert.match(html, /class="help-trigger"/); assert.doesNotMatch(html, /<p>Ordinary calculation/);
  assert.match(html, /<p class="notice">No ordinary undo\.<\/p>/);
});

test('branched navigation exposes page headings as controlled second-level destinations', async () => {
  const { default: Sidebar } = await server.ssrLoadModule('/demo/src/BranchedMenu.jsx');
  const html = render(Sidebar, { items:[{key:'journal',label:'Journal'},{key:'review',label:'Monthly review',children:[{key:'review-body',label:'Investment monthly review'},{key:'close',label:'Immutable month close'}]}], activeKey:'review',activeSection:'close' });
  assert.match(html, /aria-expanded="true"/);
  assert.match(html, /Investment monthly review/); assert.match(html, /Immutable month close/);
  assert.match(html, /aria-current="location"/);
  assert.match(html, /<svg/);
});

test('branched navigation retains multiple independently open groups instead of a route-only accordion', async () => {
  const { default: Menu } = await server.ssrLoadModule('/demo/src/BranchedMenu.jsx');
  const html = render(Menu, { items:[{key:'journal',label:'Journal',children:[{key:'drafts',label:'Unposted drafts'},{key:'entries',label:'Posted journal'}]},
    {key:'review',label:'Monthly review',children:[{key:'review-body',label:'Investment monthly review'},{key:'close',label:'Immutable month close'}]}], activeKey:'review',defaultOpen:['journal','review'] });
  assert.equal((html.match(/aria-expanded="true"/g)||[]).length,2);
  assert.doesNotMatch(html,/hidden=""/);
});

test('single-section pages do not repeat their heading as a branch; folded groups stay inert for a CSS transition', async () => {
  const { default: Menu } = await server.ssrLoadModule('/demo/src/BranchedMenu.jsx');
  const html = render(Menu,{items:[{key:'positions',label:'Securities & positions',children:[{key:'one',label:'Securities & positions'}]},
    {key:'journal',label:'Journal',children:[{key:'drafts',label:'Unposted drafts'},{key:'entries',label:'Posted journal'}]}],activeKey:'positions'});
  assert.equal((html.match(/Securities &amp; positions/g)||[]).length,1);
  assert.match(html,/branched-menu__fold/); assert.match(html,/inert=""/);
  assert.doesNotMatch(html,/ hidden=""/);
});

test('legacy review has compact controls and stable sections even without activity, with completeness visible', async () => {
  const { default: Review } = await server.ssrLoadModule('/demo/src/pages/MonthlyReview.jsx');
  const html = render(Review,{fc:{route:{view:'monthlyreview'},data:{monthlyReview:{month:'2026-09',status:'ready',months:[{month:'2026-09',currencies:[]}],windowStart:'2026-07-01',windowEndExclusive:'2026-10-01',calculationVersion:'monthly-activity-v1',openingEntryIds:[]}}}});
  assert.match(html,/Three-month comparison/); assert.match(html,/Corrections and coverage/);
  assert.match(html,/External completeness unknown/); assert.match(html,/Calculation and source revision/);
  assert.doesNotMatch(html,/Your month, in context|CLOSED-MONTH REVIEW/);
});

test('record tables expose sort direction and order decimal strings without losing precision', () => {
  const html = render(components.Table, { caption: 'Synthetic balances', columns: [['amount', 'Amount']],
    rows: [{ amount: '9007199254740993.12' }, { amount: '-2' }, { amount: '0.09' }, { amount: '0.1' }] });
  assert.match(html, /Sort by/);
  assert.match(html, /Sort descending/);
  assert.ok(html.indexOf('>-2<') < html.indexOf('>0.09<'));
  assert.ok(html.indexOf('>0.09<') < html.indexOf('>0.1<'));
  assert.ok(html.indexOf('>0.1<') < html.indexOf('>9007199254740993.12<'));
});

test('Overview keeps reconciliation checks available without dumping technical IDs into the page', async () => {
  const { PersonalOverview } = await server.ssrLoadModule('/demo/src/pages/PersonalFinance.jsx');
  const html = render(PersonalOverview, { fc: { route: {}, data: { commodities: [], financialAccounts: [], personalReport: {
    asOf: '2026-09-30', coverage: { complete: false }, currencies: [],
    issues: [{ code: 'OPENING_BALANCE_MISSING', subjectId: 'synthetic-account-id', message: 'Missing input.' }],
  } } } });
  assert.match(html, /Review data checks/);
  assert.doesNotMatch(html, /synthetic-account-id/);
  assert.match(html, /2026-09-30/);
});

test('T-accounts show exact server balances in clickable account/currency summary cards', async () => {
  const { Reports } = await server.ssrLoadModule('/demo/src/pages/Dashboard.jsx');
  const html = render(Reports, { fc: { route: { view: 'taccounts' }, data: { tAccounts: [
    { accountId: 'a', accountCode: '1002', accountName: 'Bank B', commodityCode: 'USD', credit: '2', debit: '3', balance: '1' },
    { accountId: 'b', accountCode: '1001', accountName: 'Bank A', commodityCode: 'CNY', credit: '7', debit: '9', balance: '2' },
  ] } } });
  assert.equal((html.match(/class="t-account-card"/g) || []).length, 2);
  assert.ok(html.indexOf('1001') < html.indexOf('1002'));
  assert.match(html, /class="t-account-grid"/);
  assert.match(html, /View postings for 1001 Bank A, CNY/);
  assert.match(html, />Balance</);
  assert.doesNotMatch(html, />Difference<|>Normal balance<|>Posting count<|<table/);
  assert.match(html, />Debit</); assert.match(html, />Credit</);
});

test('Cash-flow plans start in read mode with batch controls and saved forecast totals', async () => {
  const { default: Planning } = await server.ssrLoadModule('/demo/src/pages/Planning.jsx');
  const html = render(Planning, { fc: { route: { view: 'plans' }, data: { commodities: [{ code: 'CNY', kind: 'currency', status: 'active' }],
    plans: [{ id: 'salary', name: 'Synthetic salary', category: 'Work', kind: 'income', amount: '0.3', commodityCode: 'CNY', dayOfMonth: 13, startDate: '2026-01-01', recurringMonthly: true }],
    planReport: { month: '2026-02', currencies: [], occurrences: [], categories: [{ category: 'Work', currency: 'CNY', inflow: '0.3', outflow: '0', net: '0.3', count: 1 }] },
    planHistory: { currentVersion: 3, versions: [{ version: 3, status: 'current', effectiveDate: '2026-02-01', action: 'edit' }] },
  } } });
  assert.match(html, />Category</);
  assert.match(html, />Update plan<\/button>/);
  assert.match(html, /<button[^>]* disabled=""[^>]*>Add plan<\/button>/);
  assert.match(html, /<button[^>]* disabled=""[^>]*>Confirm<\/button>/);
  assert.doesNotMatch(html, />Edit<|>Delete<|>Actions<|class="[^"]*monthly-plan-form/);
  assert.match(html, /Current CF plan v3/);
  assert.match(html, /Scheduled category totals/);
  assert.match(html, /CF inflow/);
});

test('Cash-flow plan rows and occurrence counts use the latest confirmed forecast', async () => {
  const { default: MonthlyPlans } = await server.ssrLoadModule('/demo/src/pages/MonthlyPlans.jsx');
  const { dueSchedule } = await server.ssrLoadModule('/demo/src/planSchedule.js');
  const base = { commodityCode: 'CNY', amount: '40', dayOfMonth: 4, startDate: '2026-02-01', recurringMonthly: true };
  assert.equal(dueSchedule(base), 'Day 4 each month');
  assert.equal(dueSchedule({ ...base, repeatEveryMonths: 3 }), 'Feb / May / Aug / Nov · day 4');
  assert.equal(dueSchedule({ ...base, repeatEveryMonths: 6 }), 'Feb / Aug · day 4');
  assert.equal(dueSchedule({ ...base, repeatEveryMonths: 12 }), 'Feb · day 4');
  assert.equal(dueSchedule({ ...base, recurringMonthly: false }), '2026-02-01');
  const plan = { ...base, id: 'supplies', name: 'Synthetic supplies', kind: 'income', category: 'Essentials' };
  const upcoming = { ...base, id: 'service', name: 'Synthetic service', kind: 'income', category: 'Utilities',
    dayOfMonth: 1, startDate: '2026-12-07' };
  const total = { currency: 'CNY', inflow: '40', outflow: '0', net: '40', count: 1 };
  const planPreview = { version: 5, startDate: '2026-12-01', endDate: '2026-12-31',
    plans: [plan, upcoming], nextDueDates: { service: '2027-01-01' }, currencies: [total],
    categories: [{ ...total, category: 'Essentials' }],
    occurrences: [{ planId: 'supplies', dueDate: '2026-12-04', amount: '40', currency: 'CNY', category: 'Essentials', kind: 'income' }] };
  const html = render(MonthlyPlans, { fc: { route: { view: 'plans', tab: '2026-12' }, data: {
    planPreview, planHistory: { currentVersion: 5, versions: [{ version: 5, effectiveDate: '2026-12-08' }] },
    plans: [{ ...plan, kind: 'expense', name: 'Stale projection' }],
    versionedPlanReport: { covered: true, versions: [4, 5], categories: [], occurrences: [] },
  } } });
  assert.match(html, /CF plan v5 · Latest confirmed forecast/);
  assert.match(html, /Next 2027-01-01/);
  assert.match(html, /Start date follows this month’s due date/);
  assert.match(html, /Occurrences in all categories · CNY: Essentials × 1/);
  assert.match(html, /Occurrences in Essentials · CNY: Synthetic supplies \(CF inflow\) × 1/);
  assert.match(html, /Plan effective on each due date/);
  assert.doesNotMatch(html, /Not in known schedule|Stale projection/);
});

test('shared date, month and file controls have English application-owned affordances', () => {
  for (const type of ['date', 'month', 'datetime-local', 'file']) {
    const html = render(components.Field, { label: 'Synthetic '+type, children: React.createElement('input', { type, name: 'synthetic', required: true }) });
    if (type === 'file') { assert.match(html, /Choose file/); assert.match(html, /No file selected/); }
    else { assert.match(html, /type="text"/); assert.match(html, /YYYY-MM/); }
  }
  assert.doesNotMatch(render(components.Field,{label:'Journal date',type:'date',required:true}),/type="date"/);
});

test('Asset rows show confirmed valuations from the selected or latest eligible month', async () => {
  const { AssetsLiabilities } = await server.ssrLoadModule('/demo/src/pages/PersonalFinance.jsx');
  const fc = { route: { view: 'assets', tab: '2026-09', segment: 'living' }, data: {
    parties: [{ id: 'owner', name: 'Synthetic owner' }], commodities: [{ code: 'CNY', kind: 'currency', status: 'active' }],
    assets: [{ id: 'bicycle', name: 'Synthetic bicycle', assetType: 'Bicycle', currency: 'CNY', purchasedDate: '2026-01-03', purchaseCost: '120', ownershipShare: '1', ownerPartyId: 'owner', note: 'Synthetic registry context' }],
    observations: [{ id: 'value', subjectId: 'bicycle', month: '2026-09', kind: 'valuation', amount: '90', currency: 'CNY', source: 'Synthetic valuation', note: 'Synthetic valuation context', confirmed: true }],
  } };
  const html = render(AssetsLiabilities, { fc });
  assert.match(html, /asset-record/);
  assert.match(html, />90<span class="record-currency">CNY/);
  assert.match(html, />Confirmed</);
  assert.doesNotMatch(html, /Synthetic registry context|Synthetic valuation context|<form|<textarea/);
  assert.match(html, /2026-09-30/);
  assert.doesNotMatch(html, /As-of month \(balances are month-end observations\)/);
  assert.match(html, /Edit valuation/);
  assert.match(html, /Details/);
  const forMonth = tab => render(AssetsLiabilities, { fc: { ...fc, route: { ...fc.route, tab } } });
  const october = forMonth('2026-10');
  assert.match(october, /Last valuation 2026-09/);
  assert.match(october, />90<span class="record-currency">CNY/);
  assert.match(october, />Confirmed</);
  assert.match(october, /Record valuation/);
  assert.doesNotMatch(october, /Edit valuation/);
  assert.match(forMonth('2026-08'), />No valuation</);
});

test('Journal lists expose independent searchable date and description ordering', async () => {
  const { default: Journal } = await server.ssrLoadModule('/demo/src/pages/Journal.jsx');
  const html = render(Journal, { fc: { route: { view: 'journal' }, data: { commodities: [], accounts: [], drafts: [], entries: [] } } });
  assert.match(html, /Filter Unposted drafts/);
  assert.match(html, /Filter Posted journal/);
  assert.equal((html.match(/aria-label="Sort ascending"/g) || []).length, 2);
});

test('Overview shows separate currencies, backend statistics and only the largest records', async () => {
  const { OverviewResults, monthRange } = await server.ssrLoadModule('/demo/src/pages/Overview.jsx');
  const emptyGroup = {knownSubtotal:null,complete:false,knownAccounts:0,accounts:0,lastDate:null,previousDate:null,lastChange:null};
  const stats = {count:2,sum:'0.30',mean:'0.15',sampleVariance:'0.005'};
  const report = {startDate:'2026-09-01',endDate:'2026-09-30',investmentStatus:'ready',performance:{sharpe:null,treynor:null},currencies:[{
    currency:'CNY',plans:{inflow:'10',outflow:'4',net:'6',count:1,previousChange:null},
    formulas:{livingBalance:'Wallet + Savings',livingBalanceDelta:'(Wallet latest + Savings latest) − (Wallet previous + Savings previous)',livingAssets:'Wallet + Savings + Bicycle valuation × ownership share',plannedNet:'Salary − Rent'},
    history:{dates:['2026-09-01','2026-09-14','2026-09-30'],series:[
      {id:'living-balance:total',name:'Living balance',kind:'total',segment:'living',category:'living-balance',formula:'Wallet + Savings',points:['0.10','0.13','0.13']},
      {id:'living:a',name:'Wallet',kind:'account',segment:'living',category:'living-balance',formula:'Wallet',points:['0.10','0.13','0.13'],sharePercent:'100'},
    ]},
    living:{assets:{...emptyGroup,knownSubtotal:'99.13'},
      balance:{...emptyGroup,knownSubtotal:'0.13',knownAccounts:1,accounts:1,lastDate:'2026-09-14',lastRecordedAt:'2026-09-14T03:20:00Z'},liabilities:emptyGroup,assetStatistics:stats,liabilityStatistics:stats,
      totalAssets:{knownSubtotal:'20.13',complete:true,missingValuations:0,valuationMonths:['2026-08']},
      assetValuations:{knownSubtotal:'20',complete:true,missingValuations:0,valuationMonths:['2026-08']},
      largest:{name:'Synthetic Living maximum',date:'2026-09-14',amount:'0.13',type:'asset'}},
    investment:{cashBalance:'9007199254740993.12',lastCashDate:null,previousCashDate:null,lastCashChange:null,statistics:stats,
      largest:{name:'Synthetic Investment maximum',date:'2026-09-12',amount:'0.30'}},
  }]};
  const html = render(OverviewResults, {report});
  assert.match(html,/Synthetic Investment maximum/); assert.match(html,/Synthetic Living maximum/);
  assert.match(html,/9,007,199,254,740,993.12/); assert.match(html,/Sample variance/);
  for (const title of ['Account history','Account shares','Cash-flow plan','Recorded amounts (legacy)']) assert.ok(html.includes(`<h2>${title}</h2>`));
  assert.match(html, /class="galaxy-canvas" aria-hidden="true"/);
  assert.doesNotMatch(html, /vs prior records|last cash entry/);
  assert.equal((html.match(/<figure class="overview-chart/g) || []).length, 4);
  assert.equal((html.match(/class="overview-metric"/g) || []).length, 5);
  assert.equal((html.match(/class="overview-chart-row"/g) || []).length, 7);
  assert.match(html,/Living balance/);
  assert.doesNotMatch(html,/99\.13/); // The legacy account-only assets field is not the Living balance readout.
  assert.match(html,/title="Wallet \+ Savings"/);
  assert.match(html,/data-tone="living"/); assert.match(html,/data-tone="investment"/);
  assert.match(html,/100%/); assert.match(html,/Choose up to 5 lines/);
  const starfieldSummary = html.match(/<dl class="overview-metrics".*?<\/dl>/s)?.[0] || '';
  assert.match(starfieldSummary, /Living assets.*Living balance is excluded\..*<strong>20<\/strong>/s);
  assert.doesNotMatch(starfieldSummary, /20\.13/);
  assert.doesNotMatch(starfieldSummary,/overview-partial|Earlier observations|Opening sample|Selected samples|Change unavailable/);
  assert.match(html,/Sharpe ratio/); assert.match(html,/Unknown/);
  assert.match(html,/<details class="overview-readouts"><summary>Data &amp; calculations/);
  assert.ok(html.indexOf('2026-09-14 11:20:00 UTC+8') > html.indexOf('<details'));
  assert.doesNotMatch(html,/Show more records|Journal postings|Record mix/);
  report.currencies[0].living.balance.lastChange = '0.03';
  report.currencies[0].living.balance.previousDate = '2026-09-05';
  assert.match(render(OverviewResults, {report}), /class="overview-delta-value">Δ\u00a0<strong>\+0\.03<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-09-05">2026-09-05<\/time> → <time dateTime="2026-09-14">2026-09-14<\/time><\/span>/);
  report.currencies.push({...report.currencies[0],currency:'USD',investment:{cashBalance:'24',statistics:stats}});
  const all = render(OverviewResults,{report,selectedCurrency:'all'});
  assert.match(all,/Summary in CNY and USD/);
  assert.match(all,/Currencies shown separately/);
  assert.match(all,/Charts in CNY/); assert.match(all,/Charts in USD/);
  assert.equal((all.match(/<figure class="overview-chart/g) || []).length, 8);
  report.currencies.push({...report.currencies[0],currency:'MYR'});
  const allThree = render(OverviewResults,{report,selectedCurrency:'all'});
  assert.match(allThree,/Summary in CNY and USD and MYR/);
  assert.match(allThree,/Charts in MYR/);
  assert.equal((allThree.match(/<figure class="overview-chart/g) || []).length, 12);
  const usd = render(OverviewResults,{report,selectedCurrency:'USD'});
  assert.match(usd,/Summary in USD/);
  assert.doesNotMatch(usd,/9007199254740993|9,007,199,254,740,993|CNY|MYR/);
  const earlier = {
    opening: { ...emptyGroup, knownSubtotal:'12.25', earliestDate:'2026-08', lastDate:'2026-08' },
    closing: { ...emptyGroup, knownSubtotal:'15.75', earliestDate:'2026-09-14', lastDate:'2026-09-14' },
    delta:'3.5', formula:'Wallet + Savings',
  };
  const chartHistory = { dates: ['2026-08-31','2026-09-14'], earlierCategories:['living-balance'], series: [
    {id:'living-balance:total',name:'Living balance',kind:'total',segment:'living',category:'living-balance',formula:'Earlier wallet',points:['12.25','15.75']},
    {id:'living:earlier',name:'Earlier wallet',kind:'account',segment:'living',category:'living-balance',formula:'Earlier wallet',points:['12.25','15.75'],sharePercent:'100'},
  ] };
  const periodPair = { opening: { ...earlier.opening, earliestDate: '2026-08-31', lastDate: '2026-08-31' },
    closing: earlier.closing, delta: '3.5', formula: 'Wallet + Savings',
    openingSource: 'earlier', closingSource: 'earlier' };
  const periodChartHistory = { ...chartHistory, basis: 'period-discrete-samples' };
  for (const basis of ['record', 'period']) {
    const legacy = render(OverviewResults, { report: { ...report, basis, currencies: [{
      ...report.currencies[0], chartHistory, living: { ...report.currencies[0].living,
        assetValuations: { knownSubtotal: '50', complete: true, delta: basis === 'period' ? '5' : null } },
      ...(basis === 'period' ? {
        periodChartHistory, rangeLiving: { balance: periodPair },
        rangeTotalAssets: { openingDate: '2026-08-31', closingDate: '2026-09-14',
          opening: { knownSubtotal:'65.75', complete:true, missingValuations:0, valuationMonths:['2026-08'] },
          closing: { knownSubtotal:'65.75', complete:true, missingValuations:0, valuationMonths:['2026-08'] }, delta: '0' },
      } : { earlierLiving: { balance:earlier },
        earlierTotalAssets: { knownSubtotal:'65.75', complete:true, missingValuations:0, valuationMonths:['2026-08'] } }),
    }] } });
    assert.match(legacy, /15\.75/);
    const metricSurface = legacy.match(/<dl class="overview-metrics".*?<\/dl>/s)?.[0] || '';
    assert.match(metricSurface, /Living assets.*<strong>50<\/strong>/s);
    assert.doesNotMatch(metricSurface, /65\.75/);
    assert.doesNotMatch(metricSurface, /Earlier observations|Published record|Opening sample|Selected samples|Change unavailable|Partial/);
    if (basis === 'record') {
      assert.match(legacy, /\+3\.5<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-08">2026-08<\/time> month-end → <time dateTime="2026-09-14">2026-09-14<\/time><\/span>/);
    } else {
      assert.match(legacy, /\+3\.5<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-08-31">2026-08-31<\/time> → <time dateTime="2026-09-14">2026-09-14<\/time><\/span>/);
      assert.match(metricSurface, /Δ\u00a0<strong>\+5<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-09-01">2026-09-01<\/time> → <time dateTime="2026-09-30">2026-09-30<\/time>/);
    }
    assert.match(legacy, /Account history formulas: Living balance = Earlier wallet/);
    assert.match(legacy, /Earlier wallet: 100 %/);
    assert.match(legacy, /<polyline/);
  }
  const primary = report.currencies[0];
  const changedScope = {
    opening: { ...emptyGroup, knownSubtotal:'5000', complete:true, earliestDate:'2026-11-01', lastDate:'2026-11-01' },
    closing: { ...emptyGroup, knownSubtotal:'3100.25', complete:true, earliestDate:'2026-12-05', lastDate:'2026-12-05' },
    delta:'-1899.75', formula:'Successor wallet', openingSource:'earlier', closingSource:'published',
  };
  const changedScopeDelta = render(OverviewResults, { report: { ...report, basis:'period', startDate:'2026-10-31', endDate:'2026-12-05',
    currencies:[{ ...primary, rangeLiving:{ balance:changedScope } }] } });
  const changedScopeBalance = changedScopeDelta.match(/<div class="overview-metric" data-tone="living"><dt[^>]*>Living balance.*?<\/div><\/dd><\/div>/s)?.[0] || '';
  assert.match(changedScopeBalance, /3,100\.25/);
  assert.match(changedScopeBalance, /class="overview-delta-value">Δ\u00a0<strong>-1,899\.75<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-11-01">2026-11-01<\/time> → <time dateTime="2026-12-05">2026-12-05<\/time><\/span>/);
  assert.doesNotMatch(changedScopeBalance, /Earlier observations|Published record|Opening sample|Selected samples|Change unavailable/);
  const incomplete = render(OverviewResults, { report: { ...report, basis: 'period', currencies: [{ ...primary,
    rangeLiving: { balance: { ...changedScope, opening: { ...changedScope.opening, complete: false }, delta: null } },
  }] } }).match(/<dl class="overview-metrics".*?<\/dl>/s)?.[0] || '';
  assert.match(incomplete, /Δ\u00a0<strong>—<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-11-01">2026-11-01<\/time> → <time dateTime="2026-12-05">2026-12-05<\/time>/);
  const published = {
    ...primary, plans: { ...primary.plans, versions: [] },
    living: { ...primary.living,
      balance: { ...primary.living.balance, knownSubtotal: '70', complete: true, lastChange: null },
      liabilities: { ...emptyGroup, knownSubtotal: '500', complete: true } },
    movement: { balance: { closing: '70', startDate: null, endDate: '2026-09-30' },
      liabilities: { closing: '500', startDate: null, endDate: '2026-09-30' } },
    retainedLiving: { balance: earlier, liabilities: { ...earlier,
      closing: { ...earlier.closing, knownSubtotal: '0', complete: true, earliestDate: '2026-08', lastDate: '2026-08' } } },
  };
  const renderSummary = (basis, item) => render(OverviewResults, { report: { ...report, basis, currencies: [item] } })
    .match(/<dl class="overview-metrics".*?<\/dl>/s)?.[0];
  const summary = renderSummary('record', published);
  assert.match(summary, /<strong>70<\/strong>/);
  assert.match(summary, /<strong>500<\/strong>/);
  assert.doesNotMatch(summary, /Earlier observations|Published record|No prior published record|Partial/);
  assert.doesNotMatch(summary, /\+3\.5/);
  for (const basis of ['record']) {
    const mixed = renderSummary(basis, { ...published, earlierToPublished: { balance: {
      opening: { ...earlier.opening, knownSubtotal: '15.75' }, closing: '70', endDate: '2026-09-30', delta: '54.25',
    } } });
    assert.match(mixed, /<strong>70<\/strong>/);
    assert.match(mixed, /\+54\.25<\/strong><\/span> <span class="overview-delta-basis"><time dateTime="2026-08">2026-08<\/time> month-end → <time dateTime="2026-09-30">2026-09-30<\/time><\/span>/);
    assert.doesNotMatch(mixed, /Earlier observations|Published record|Earlier → Published|Partial/);
  }
  const missing = render(OverviewResults, {report:{...report,basis:'record',currencies:[report.currencies[0]]},
    currencyCodes:['CNY', 'USD'], selectedCurrency:'USD'});
  assert.match(missing, /Charts in USD/);
  assert.doesNotMatch(missing, /CNY|undefined scheduled/);
  assert.equal((missing.match(/<figure class="overview-chart/g) || []).length, 4);
  const preview = render(OverviewResults, { report: { ...report, currencies: [published] },
    planPreview: { version: 5, effectiveDate: '2026-12-08', startDate: '2026-12-01', endDate: '2026-12-31',
      currencies: [{ currency: 'CNY', net: '-24.5', inflow: '0', outflow: '24.5', count: 1 }],
      plans: [{ id: 'service', name: 'Synthetic service', kind: 'expense', category: 'Test', commodityCode: 'CNY',
        recurringMonthly: true, startDate: '2026-02-01', dayOfMonth: 4, repeatEveryMonths: 3, amount: '24.5' }] },
  });
  assert.match(preview, /<strong>-24\.5<\/strong>/);
  assert.match(preview, /CF plan v5 · Latest confirmed forecast/);
  assert.match(preview, /Feb \/ May \/ Aug \/ Nov · day 4/);
  assert.match(preview, /Synthetic service/);
  const plannedNet = basis => {
    const html = render(OverviewResults, { report: { ...report, basis, currencies: [published] },
      planPreview: { version: 5, effectiveDate: '2026-12-08', startDate: '2026-12-01', endDate: '2026-12-31',
        currencies: [{ currency: 'CNY', net: '-24.5', inflow: '0', outflow: '24.5', count: 1 }], plans: [] } });
    const start = html.indexOf('>Planned net<');
    return html.slice(start).match(/<strong[^>]*>(.*?)<\/strong>/)?.[1];
  };
  assert.equal(plannedNet('period'), '-24.5');
  assert.equal(plannedNet('record'), '-24.5');
  const noRangeOpening = render(OverviewResults, { report: { ...report, basis: 'period', currencies: [{
    ...report.currencies[0], earlierLiving: { balance: earlier }, retainedLiving: { balance: earlier },
  }] } });
  const noRangeBalance = noRangeOpening.match(/<div class="overview-metric" data-tone="living"><dt[^>]*>Living balance.*?<\/div><\/dd><\/div>/s)?.[0] || '';
  assert.match(noRangeBalance, /<strong>—<\/strong>/);
  assert.doesNotMatch(noRangeBalance, /15\.75|No dated sample|Earlier observations|Opening sample|Selected samples/);
  assert.deepEqual(monthRange('2024-02'),{from:'2024-02-01',to:'2024-02-29'});
  assert.deepEqual(monthRange('1900-02'),{from:'1900-02-01',to:'1900-02-28'});
});

test('schema 3 exposes Record and Period and offers an upgrade instead of single-account entry', async () => {
  const { default: Overview } = await server.ssrLoadModule('/demo/src/pages/Overview.jsx');
  const { RecordedBalances } = await server.ssrLoadModule('/demo/src/pages/RecordedBalances.jsx');
  const fc = { route: { view: 'overview' }, workspace: { id: 'fixture', displayName: 'Fixture Vault', kind: 'sandbox' }, health: { ledgerSchemaVersion: 4 },
    data: { ledgerHealth: { ledgerSchemaVersion: 3 } } };
  const overview = render(Overview, { fc });
  assert.match(overview, /aria-pressed="true">Period<\/button>/);
  assert.match(overview, /aria-pressed="false">Record<\/button>/);
  assert.doesNotMatch(overview, />Earlier records<\/button>/);
  assert.match(overview, /Create schema 4 copy/);
  const balances = render(RecordedBalances, { fc });
  assert.match(balances, /disabled="">Record a balance<\/button>/);
  assert.match(balances, /Create schema 4 copy/);
  assert.doesNotMatch(balances, /Record an individual observation/);
});

test('schema 4 compares retained observations without an Earlier records mode', async () => {
  const { default: Overview } = await server.ssrLoadModule('/demo/src/pages/Overview.jsx');
  const { LivingMonthlyReview } = await server.ssrLoadModule('/demo/src/pages/LivingReview.jsx');
  const { RecordedBalances } = await server.ssrLoadModule('/demo/src/pages/RecordedBalances.jsx');
  const observation = { id:'balance', subjectId:'wallet', month:'2026-08', kind:'balance', currency:'CNY', amount:'15.75', confirmed:true };
  const fc = { route: {}, workspace: { id: 'fixture' }, data: {
    ledgerHealth: { ledgerSchemaVersion: 4 }, observations: [observation],
    balanceRecords: [{ ...observation, id:'dated-balance', observedDate:'2026-08-31' }],
  } };
  assert.doesNotMatch(render(Overview, { fc }), />Earlier records<\/button>/);
  assert.doesNotMatch(render(LivingMonthlyReview, { fc }), /value="earlier"/);
  const history = render(RecordedBalances, { fc });
  assert.match(history, /Published Living records/);
  assert.match(history, /aria-expanded="false"[^>]*>View earlier observations<\/button>/);
  const { default: SnapshotHistory } = await server.ssrLoadModule('/demo/src/SnapshotHistory.jsx');
  const retained = render(SnapshotHistory, { historyOnly: true, records: [
    observation, { ...observation, id:'dated-balance', observedDate:'2026-08-31', confirmed:false },
  ] });
  assert.match(retained, /2026-08 month-end/);
  assert.match(retained, /2026-08-31/);
  assert.match(retained, />Confirmed</);
  assert.match(retained, />Pending</);
  assert.doesNotMatch(retained, />Revise this date</);
});

test('mixed history identifies each Living source and keeps earlier nulls separate', async () => {
  const { default: Lines } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const dates = ['2026-08-10', '2026-08-31', '2026-09-03'];
  const total = { id:'living-balance:total', kind:'total', category:'living-balance', name:'Living balance',
    segment:'living', formula:'Synthetic wallet', points:[null,null,'35'] };
  const history = { dates, earlierCategories:['living-balance'], series:[
    total, { ...total, id:'earlier:living-balance:total', points:['12.25','15.75',null] },
  ] };
  const html = render(Lines, { history, unit:'CNY', published:true });
  assert.match(html, /Living balance · total · Published/);
  assert.match(html, /Living balance · total · Earlier observations/);
  assert.match(html, /stroke-dasharray="4 4"/);
  assert.match(html, /<strong>35<\/strong>/);
  assert.match(html, /<strong>—<\/strong>/);
});

test('Account history exposes eligible dates and the known account at a partial point', async () => {
  const { default: Lines } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const sample = { kind: 'total', category: 'living-liability', name: 'Living liabilities', segment: 'living',
    id: 'living-liability:total', formula: 'Two loans', points: ['40', null] };
  const history = { dates: ['2026-10-15', '2026-11-01'], earlierCategories: ['living-liability'], series: [sample,
    { ...sample, kind: 'account', name: 'Synthetic loan', id: 'living:loan', points: ['20', '24'] }] };
  const html = render(Lines, { history, unit: 'CNY', published: true });
  assert.match(html, /History date/);
  assert.match(html, /aria-haspopup="listbox"/);
  assert.match(html, /aria-expanded="false"/);
  assert.match(html, /2026-11-01/);
  assert.match(html, /Synthetic loan<small>Earlier observations · Partial coverage<\/small><\/span><\/span><strong>24<\/strong>/);
  assert.match(html, /<strong>—<\/strong>/);
});

test('Overview account lines keep null gaps, exact labels and finite geometry on every sign case', async () => {
  const { default: Lines, lineGeometry } = await server.ssrLoadModule('/demo/src/pages/OverviewLineChart.jsx');
  const dates = ['2026-09-01','2026-09-02','2026-09-20','2026-09-30'];
  for (const points of [['0','0','0','0'],['-12','-8','-1','0'],['1','2',null,'4'],['1'+'0'.repeat(308),'-'+'1'+'0'.repeat(308),null,'1'+'0'.repeat(309)]]) {
    const series = [{id:'total',kind:'total',name:'Synthetic total',segment:'living',formula:'Wallet + Savings',points}];
    const geometry = lineGeometry(dates,series,400);
    assert.doesNotMatch(JSON.stringify({paths:geometry.paths,ticks:geometry.ticks}),/NaN|Infinity/);
    assert.ok(geometry.ticks.every(tick=>Number.isFinite(tick.y)));
    assert.ok(geometry.x(2)-geometry.x(1)>geometry.x(1)-geometry.x(0));
    if (points[0] === '1') assert.equal(geometry.paths[0].length,2);
    const html = render(Lines,{history:{dates,series},unit:'USD'});
    assert.match(html,/Wallet \+ Savings/);
    assert.match(html,/Use left and right arrow keys/);
    assert.doesNotMatch(html,/NaN|Infinity/);
  }
});

test('Overview chart keeps negative, missing and extreme amounts finite and selectable', async () => {
  const { default: Chart, overviewAmount } = await server.ssrLoadModule('/demo/src/pages/OverviewBarChart.jsx');
  const rows = [
    {label:'Living assets',amount:null}, {label:'Investment cash',amount:'-' + '1' + '0'.repeat(308)},
    {label:'Plan inflow',amount:'0'}, {label:'Plan outflow',amount:'1'},
    {label:'Unplottable',amount:'1' + '0'.repeat(309)},
  ];
  const html = render(Chart, { title:'Synthetic comparison',unit:'USD',rows });
  assert.match(html, /Investment cash: -1[0-9]+ USD/);
  assert.match(html, /Living assets: Unknown USD/);
  assert.doesNotMatch(html, /NaN|Infinity/);
  assert.equal((html.match(/class="overview-chart-row" aria-pressed=/g) || []).length, 5);
  assert.equal((html.match(/class="overview-mark"/g) || []).length, 3);
  assert.match(html, /class="overview-zero" x1="160"/);
  const negativeOnly = render(Chart,{title:'Negative',unit:'USD',rows:[{label:'Cash',amount:'-12'}]});
  assert.match(negativeOnly,/class="overview-mark" x="8" y="5" width="304"/);
  const dot = render(Chart,{title:'Means',unit:'USD',variant:'dot',rows:[{label:'Cash',amount:'12'}]});
  assert.match(dot,/<circle class="overview-mark" cx="312"/);
  assert.equal(overviewAmount('9007199254740993.1200'),'9,007,199,254,740,993.1200');
  assert.equal(overviewAmount('-0.005',true),'-0.005');
  assert.equal(overviewAmount('0.00',true),'0.00');
  assert.equal(overviewAmount('1.00',true),'+1.00');
  assert.equal(overviewAmount(null),'—');
  const empty = render(Chart, {title:'Unrecorded',unit:'USD',rows:[{label:'Missing',amount:' '}]});
  assert.doesNotMatch(empty, /class="overview-mark"/);
});

test('review account cards retain exact balances, unknown states and independent currencies', async () => {
  const { RecordedBalanceReadout } = await server.ssrLoadModule('/demo/src/pages/RecordedBalances.jsx');
  const html = render(RecordedBalanceReadout, { report:{month:'2026-09',accounts:[
    {accountId:'one',code:'L1',name:'Synthetic one',currency:'CNY',amount:'9007199254740993.12',status:'confirmed'},
    {accountId:'two',code:'L2',name:'Synthetic two',currency:'USD',amount:null,status:'unknown'},
  ]} });
  assert.match(html,/<ul class="summary-card-grid"/); assert.match(html,/<li class="summary-card"/);
  assert.match(html,/9007199254740993.12/);
  assert.match(html,/USD/); assert.match(html,/Unknown/); assert.doesNotMatch(html,/<table/);
});

test('Batch creation and ownership agreements offer structured fields instead of required JSON input', async () => {
  const { default: Batch } = await server.ssrLoadModule('/demo/src/pages/AtomicBatch.jsx');
  const { default: Agreement } = await server.ssrLoadModule('/demo/src/pages/AgreementEditor.jsx');
  const fc = { data: { commodities: [{ code: 'CNY', kind: 'currency', status: 'active' }], parties: [{ id: 'owner', name: 'Synthetic owner' }], financialAccounts: [], drafts: [] } };
  const batch = render(Batch, { fc });
  assert.match(batch, /New code/); assert.match(batch, /Stage new record/);
  assert.match(batch, /cannot edit existing records/); assert.doesNotMatch(batch, /<textarea/);
  const agreement = render(Agreement, { fc, initial: { id: 'agreement', version: 1, currency: 'CNY', fromMonth: '2026-09', residualShares: [{ partyId: 'owner', share: '1' }], claims: [], interestAgreements: [], reason: '' } });
  assert.match(agreement, /Residual share \(0–1\)/); assert.match(agreement, /Add beneficiary share/);
  assert.match(agreement, /Beneficiary claims/); assert.doesNotMatch(agreement, /JSON contract/);
});
