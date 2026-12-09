export const views = {
  overview: ['Overview', {}],
  journal: ['Journal', { drafts: '/journal-entry-drafts', entries: '/journal-entries', undo: '/undo/latest' }],
  taccounts: ['T-accounts', { tAccounts: '/t-accounts' }],
  positions: ['Securities & positions', {}],
  cashflow: ['Cash flow', { cashFlow: '/cash-flow' }],
  statements: ['Statements', { statements: '/financial-statements' }],
  monthlyreview: ['Monthly review', {}],
  legacyreview: ['Journal activity review', {}],
  balances: ['Accounts & balances', {}],
  assets: ['Assets & liabilities', {}],
  plans: ['Cash-flow plans', { plans: '/monthly-plans' }],
  livingreview: ['Monthly review', {}],
  livingdata: ['Import & export', {}],
  planning: ['Living & plans', { living: '/living-accounts', snapshots: '/living-snapshots', plans: '/monthly-plans', world: '/world' }],
  data: ['Import & export', { recurring: '/recurring-entry-rules', drafts: '/journal-entry-drafts', undo: '/undo/latest' }],
  master: ['Master data', { quotes: '/price-quotes', undo: '/undo/latest' }],
  settings: ['Settings', {}],
};
export const segmentViews = {
  investment: ['journal', 'taccounts', 'positions', 'cashflow', 'statements', 'monthlyreview', 'data'],
  living: ['balances', 'assets', 'plans', 'livingreview', 'livingdata'],
};
export const configurationViews = ['overview', 'master', 'settings'];

// Page destinations are owned by the feature, never inferred from the visible tab's DOM.
const sections = {
  journal: [['drafts','Unposted drafts'],['entries','Posted journal']],
  assets: [['valuations','Asset valuations'],['liabilities','Personal liabilities']],
  plans: [['manage','Manage plans'],['totals','Scheduled category totals'],['version-history','Plan version history']],
  monthlyreview: [['review','Investment monthly review'],['close','Consolidated month close']],
  legacyreview: [['comparison','Three-month comparison'],['coverage','Corrections and coverage']],
  livingdata: [['import','Import legacy monthly observations'],['export','Living export']],
  data: [['import','Import drafts','Import'],['backup','Investment export','Segment export'],['recurring','Recurring draft templates','Recurring drafts'],['batch','Atomic batch creation','Atomic batch']],
  planning: [['accounts','Living accounts','Living accounts'],['snapshots','Balance snapshots','Snapshots'],['plans','Cash-flow plans','Cash-flow plans'],['summary','Living balance summary','Summary']],
  settings: [['workspaces','Workspaces'],['configuration','Workspace configuration'],['reader-access','Read-only connections'],['api-access','API access'],['issued-access','Issued access'],['export','Export & backup'],['restore','Restore an empty ledger'],['about','About Finance Core']],
};
export function pageSections(view, legacy = false) {
  let values = sections[view] || [];
  if (legacy) {
    if (view === 'balances') values = sections.planning.slice(0,2);
    if (view === 'monthlyreview') values = sections.legacyreview;
    if (view === 'data') values = sections.data.map(item => item[0] === 'backup' ? [item[0],'Legacy ledger export',item[2]] : item);
    if (['assets','livingdata','livingreview'].includes(view)) values = [];
  }
  return values.map(([key,label,tabLabel]) => ({key,label,...(tabLabel ? {tab:key,tabLabel} : {})}));
}
export const pageTabs = (view, legacy = false) => pageSections(view,legacy).filter(item => item.tab).map(item => [item.tab,item.tabLabel]);

export function masterSections(legacy = false) {
  return [['commodities','Commodities'],['accounts','Accounts'],['prices','Prices'], ...(!legacy ? [['opening','Opening balances'],['ownership','Ownership & agreements'],['repayments','Debt repayments']] : [])];
}

export function latestCompletedMonth(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit' }).formatToParts(now);
  const year = Number(parts.find(part => part.type === 'year').value), month = Number(parts.find(part => part.type === 'month').value);
  return `${month === 1 ? year - 1 : year}-${String(month === 1 ? 12 : month - 1).padStart(2, '0')}`;
}

export function selectedMonth(route, now = new Date()) {
  const month = route.month || route.tab;
  return /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month) ? month : latestCompletedMonth(now);
}

export function shanghaiDate(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(now);
  return ['year', 'month', 'day'].map(type => parts.find(part => part.type === type).value).join('-');
}

export function selectedRecordedMonth(route, now = new Date()) {
  const month = route.month || route.tab;
  return /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month) ? month : shanghaiDate(now).slice(0, 7);
}

export function monthRange(month) {
  if (!/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month) || month.startsWith('0000')) return null;
  const [year, number] = month.split('-').map(Number);
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const last = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][number - 1];
  return { from: `${month}-01`, to: `${month}-${last}` };
}

export const planPreviewPath = range => `/reports/cf-plan-preview?${new URLSearchParams(range)}`;

export function viewPaths(view, tab = '', now = new Date(), segment = '', asOfMonth = '') {
  const month = selectedMonth({ tab, month: asOfMonth }, now);
  if (view === 'legacyreview' || (view === 'monthlyreview' && !segment)) return { monthlyReview: `/reports/${segment ? 'monthly-activity-review' : 'monthly-review'}?month=${month}` };
  const personal = { financialAccounts: '/financial-accounts', parties: '/finance-parties', financeSettings: '/personal-finance-settings' };
  const recordedMonth = selectedRecordedMonth({ tab, month: asOfMonth }, now);
  if (view === 'cashflow') return { activityCashFlow: `/reports/activity-cash-flow?month=${recordedMonth}` };
  const recorded = { balanceRecords: '/balance-records', recordedReport: `/reports/living-recorded-balances?month=${recordedMonth}` };
  if (view === 'overview') return { ...personal, personalReport: `/reports/personal-balance-sheet?month=${month}` };
  if (view === 'master') return { ...views.master[1], ...personal, living: '/living-accounts', ...(tab === 'ownership' ? {
    legacyMapping: '/legacy-living-mapping', arrangements: '/investment-arrangements', personalReport: `/reports/personal-balance-sheet?month=${month}`,
  } : {}), ...(tab === 'opening' ? { openingRecords: '/opening-balances', balanceRecords: '/balance-records' } : {}), ...(tab === 'repayments' ? { debtRepayments: '/debt-repayment-arrangements' } : {}) };
  if (view === 'balances') {
    const day = shanghaiDate(now);
    return { ...personal, ...recorded, observations: '/monthly-observations', livingRecords: '/living-records',
      latestLivingReview: `/reports/living-review?from=${day}&to=${day}&basis=record` };
  }
  if (['assets','monthlyreview','livingreview','livingdata'].includes(view)) {
    const result = { ...views[view][1], ...personal, assets: '/non-financial-assets', observations: '/monthly-observations', arrangements: '/investment-arrangements', closes: '/monthly-closes' };
    const report = view === 'livingreview' ? 'living-monthly-review' : view === 'monthlyreview' ? 'investment-monthly-review' : 'personal-balance-sheet';
    result.personalReport = `/reports/${report}?month=${view === 'livingreview' ? recordedMonth : month}`;
    if (view === 'monthlyreview') result.investmentSummary = `/reports/investment-monthly-summary?month=${month}`;
    if (view === 'livingreview') Object.assign(result, recorded);
    return result;
  }
  if (['planning', 'plans'].includes(view)) return { ...views[view][1], financialAccounts: '/financial-accounts',
    planReport: `/reports/monthly-plans?month=${recordedMonth}`, versionedPlanReport: `/reports/cf-plans?month=${recordedMonth}`,
    ...(view === 'plans' ? { planPreview: planPreviewPath(monthRange(recordedMonth)) } : {}),
    planHistory: '/cf-plan-versions' };
  return views[view][1];
}

export function parseRoute(hash = globalThis.location?.hash || '') {
  let parts = hash.replace(/^#\/?/, '').split('/');
  const segment = ['investment','living'].includes(parts[0]) ? parts.shift() : '';
  let [view, tab, month] = parts;
  if (view === 'reports') {
    view = ({ holdings: 'positions', accounts: 'taccounts', 'cash-flow': 'cashflow', statements: 'statements' })[tab] || 'positions';
    tab = '';
  }
  const route = { view: Object.hasOwn(views, view) ? view : 'overview', tab: tab || '' };
  if (segment) route.segment = segment;
  if (month && /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month)) route.month = month;
  return route;
}

export function routeHash({ view, tab = '', segment = '', month = '' }) {
  const scoped = !configurationViews.includes(view) && segment;
  return `#/${scoped ? segment + '/' : ''}${view}${tab || month ? '/' + tab : ''}${month ? '/' + month : ''}`;
}

// Configuration readiness describes available records; financial validation stays on the backend.
export function assessSetup({ loaded, error = false, settingsError = false, workspace, actor, commodities = [], accounts = [], financialAccounts = [] }) {
  const sessionReady = actor?.actorKind === 'session' && actor.status === 'active';
  const workspaceReady = !settingsError && !!workspace && ['active', 'archived'].includes(workspace.status);
  const currencies = commodities.filter(item => item.status === 'active' && item.kind === 'currency');
  const activeAccounts = accounts.filter(item => item.status === 'active');
  const usableCurrency = currencies.find(currency => activeAccounts.filter(account => account.allowedCommodityCodes?.includes(currency.code)).length >= 2 || financialAccounts.some(account => account.segment === 'living' && account.status === 'active' && account.allowedCommodityCodes?.includes(currency.code)));
  const masterReady = !!loaded && !error && !!usableCurrency;
  return { loaded: !!loaded, error:!!error, settingsError:!!settingsError, sessionReady, workspaceReady, masterReady, ready: sessionReady && workspaceReady && masterReady,
    currencyCount: currencies.length, accountCount: financialAccounts.length || activeAccounts.length,
    missing: [!sessionReady && 'An authenticated owner session is required.', !workspaceReady && 'Select an available Workspace in Settings.',
      !loaded && 'Configuration has not been checked yet.', error && 'Configuration could not be verified. Retry the configuration check.', loaded && !currencies.length && 'Add at least one active currency in Master data.',
      loaded && !usableCurrency && 'Add two Investment ledger accounts for one active currency, or one registered monthly Living account.'].filter(Boolean) };
}
