import { useCallback, useEffect, useRef, useState, useTransition } from 'react';
import { createClient, createCoordinator, readLedgerPaths } from './api.js';

const client = createClient();
const launcherManaged = typeof __FC_LAUNCHER_MANAGED__ !== 'undefined' && __FC_LAUNCHER_MANAGED__;
const signInState = launcherManaged ? 'launcher-required' : 'login';
// Retain only the navigation ID across reloads, never records or credentials.
const workspaceHistory = id => id ? { workspaceId: id } : null;
export { views, parseRoute } from './navigation.js';
import { viewPaths, parseRoute, assessSetup, routeHash } from './navigation.js';

export function useLedgerRead(fc, path, refreshKey) {
  const [read, setRead] = useState(null);
  const [sequence, setSequence] = useState(0);
  const { id } = fc.workspace || {};
  useEffect(() => {
    if (!id || !path) return undefined;
    const controller = new AbortController();
    const publish = result => {
      if (!controller.signal.aborted) setRead({ id, path, refreshKey, sequence, ...result });
    };
    fc.client.ledger(id, path, { signal: controller.signal }).then(result => publish({ data: result.data })).catch(error => {
      if (controller.signal.aborted) return;
      if (error.status === 401) fc.bootstrap();
      publish({ error: error.message });
    });
    return () => controller.abort();
  }, [id, path, refreshKey, sequence, fc.client, fc.bootstrap]);
  const active = read?.id === id && read?.path === path && read?.refreshKey === refreshKey && read?.sequence === sequence;
  return { ...(active ? read : {}), loading: !!(id && path && !active), reload: () => setSequence(value => value + 1) };
}

export function useFinance() {
  const gate = useRef(createCoordinator()).current;
  const [route, setRoute] = useState(parseRoute);
  const [session, setSession] = useState('connecting');
  const [health, setHealth] = useState(null);
  const [actor, setActor] = useState(null);
  const [sessionOrigin, setSessionOrigin] = useState('restored');
  const [setupRecords, setSetupRecords] = useState({ loaded: false });
  const [workspaces, setWorkspaces] = useState([]);
  const [workspace, setWorkspace] = useState(null);
  const setup = assessSetup({ ...setupRecords, workspace, actor });
  const [data, setData] = useState({});
  const [notice, setNotice] = useState(null);
  const [loading, setLoading] = useState(false);
  const [preparingPage, startPageTransition] = useTransition();
  const [busy, setBusy] = useState(false);
  const [controlUndo, setControlUndo] = useState(null);
  const dirty = useRef(new Set());
  // Session-memory only: no finance data is persisted in browser storage.
  const journalBuffer = useRef(null);
  const workspaceRef = useRef(workspace); workspaceRef.current = workspace;
  const routeRef = useRef(route); routeRef.current = route;
  const fail = useCallback((error) => {
    if (error.name === 'AbortError') return;
    setNotice({ error: true, text: error.message });
    if (error.status === 401) { history.replaceState(null, ''); gate.invalidate(); journalBuffer.current = null; setData({}); setWorkspace(null); setWorkspaces([]); setControlUndo(null); setSession(signInState); setActor(null); setSetupRecords({ loaded: false }); dirty.current.clear(); }
  }, [gate]);

  const bootstrap = useCallback(async ({ fresh = false } = {}) => {
    const ticket = gate.read(); if (!workspaceRef.current) setSession('connecting'); setNotice(null);
    let launcherFailed = false;
    if (location.hash.startsWith('#launch=')) {
      const launchCode = location.hash.slice('#launch='.length);
      history.replaceState(history.state, '', routeHash(routeRef.current));
      try {
        if (location.protocol !== 'http:' || location.hostname !== '127.0.0.1' || !/^[0-9a-f]{64}$/.test(launchCode)) {
          throw new Error('Invalid launcher sign-in.');
        }
        await client.request('/api/v3/_launcher/session', { method: 'POST', body: { ticket: launchCode }, signal: ticket.signal });
        fresh = true;
      } catch {
        if (!ticket.current()) return;
        launcherFailed = true;
      }
    }
    try {
      const [healthResult, me] = await Promise.all([
        client.request('/api/v3/health', { signal: ticket.signal }),
        client.request('/api/v3/me', { signal: ticket.signal }),
      ]);
      const result = await client.request('/api/v3/workspaces', { signal: ticket.signal });
      if (!ticket.current()) return;
      if (fresh) setSessionOrigin('signed-in');
      setHealth(healthResult); setActor(me.data); setWorkspaces(result.data);
      const preferred = workspaceRef.current?.id ?? (fresh ? null : history.state?.workspaceId);
      const selected = result.data.find(item => item.id === preferred && item.status !== 'quarantined')
        || result.data.find(item => item.status === 'active') || null;
      if (selected?.id !== workspaceRef.current?.id) { journalBuffer.current = null; setData({}); setSetupRecords({ loaded: false }); }
      history.replaceState(workspaceHistory(selected?.id), '');
      setWorkspace(selected); setSession(selected ? 'ready' : 'wizard');
    } catch (error) {
      if (!ticket.current()) return;
      fail(error);
      setSession(error.status === 401 ? (launcherFailed ? 'launcher-required' : signInState) : 'unavailable');
      if (error.status === 401 && (launcherFailed || launcherManaged)) setNotice(null);
    }
  }, [gate, fail]);
  useEffect(() => { bootstrap(); return () => gate.invalidate(); }, [bootstrap, gate]);

  const refresh = useCallback(async (selected = workspaceRef.current, view = routeRef.current.view, nextRoute = null) => {
    if (!selected) return;
    const ticket = gate.read(); setLoading(true);
    try {
      const target = nextRoute || routeRef.current;
      const paths = { ledgerHealth: '/health', commodities: '/commodities' + (['master', 'overview'].includes(view) ? '?includeUsage=true' : ''), accounts: '/accounts', financialAccounts:'/financial-accounts', ...viewPaths(view, target.tab, new Date(), target.segment, target.month) };
      const result = await readLedgerPaths(client, selected.id, paths, ticket.signal).catch(error => {
        // Registry management must stay reachable when the selected ledger cannot be opened.
        if (view !== 'settings' || error.code !== 'WORKSPACE_FILES_UNAVAILABLE') throw error;
        return { workspaceReadError: error.message };
      });
      if (result.migrationRequired && view === 'overview') {
        Object.assign(result, await readLedgerPaths(client, selected.id, { legacyDashboard: '/dashboard', world: '/world' }, ticket.signal));
      }
      if(result.migrationRequired && view === 'monthlyreview') {
        const legacy = viewPaths('legacyreview', target.tab, new Date(), target.segment, target.month);
        result.monthlyReview = (await client.ledger(selected.id,legacy.monthlyReview,{signal:ticket.signal})).data;
      }
      if (result.migrationRequired && ['balances','livingreview','planning'].includes(view)) {
        Object.assign(result, await readLedgerPaths(client, selected.id, viewPaths('planning',target.tab,new Date(),'living',target.month),ticket.signal));
      }
      if (view === 'settings') {
        const [workspaceResult, tokenResult] = await Promise.all([
          client.request('/api/v3/workspaces', { signal: ticket.signal }), client.request('/api/v3/access-tokens', { signal: ticket.signal }),
        ]);
        result.workspaces = workspaceResult.data; result.tokens = tokenResult.data;
      }
      if (ticket.current() && selected.id === workspaceRef.current?.id && (nextRoute || view === routeRef.current.view)) {
        const commit = () => {
          setData(result);
          setSetupRecords(previous => ({ loaded: true, error: !!result.workspaceReadError, settingsError: !!result.workspaceReadError,
            commodities: result.commodities, accounts: result.accounts, financialAccounts: Object.hasOwn(result,'financialAccounts') ? result.financialAccounts : previous.financialAccounts,
            migrationRequired: Object.hasOwn(result,'migrationRequired') ? result.migrationRequired : previous.migrationRequired }));
          if (nextRoute) {
            dirty.current.clear(); routeRef.current = nextRoute; setRoute(nextRoute);
          }
          if (result.workspaces) setWorkspaces(result.workspaces);
        };
        // Keep the current page visible if the destination's lazy UI is not ready yet.
        if (nextRoute) startPageTransition(commit); else commit();
      }
    } catch (error) { if (ticket.current()) {
      if (error.configurationError) setSetupRecords(previous => ({...previous,error:true,settingsError:!!error.settingsError}));
      fail(error); if (nextRoute) history.replaceState(workspaceHistory(error.status === 401 ? null : selected.id), '', routeHash(routeRef.current));
    } }
    finally { if (ticket.current()) setLoading(false); }
  }, [gate, fail, startPageTransition]);
  // Page navigation loads and commits the target atomically; this effect handles Workspace/session changes only.
  useEffect(() => { if (session === 'ready') refresh(workspaceRef.current, routeRef.current.view); }, [workspace?.id, session, refresh]);

  const canLeave = useCallback(() => !gate.writing && (!dirty.current.size || confirm('Discard unsaved changes?')), [gate]);
  const transition = useCallback((next) => {
    setNotice(null);
    if (next.view !== routeRef.current.view || next.segment !== routeRef.current.segment || next.month !== routeRef.current.month || (['master','balances','assets','plans','planning','monthlyreview','livingreview','legacyreview'].includes(next.view) && next.tab !== routeRef.current.tab)) refresh(workspaceRef.current, next.view, next);
    else { gate.invalidate(); setLoading(false); dirty.current.clear(); routeRef.current = next; setRoute(next); }
  }, [gate, refresh]);
  useEffect(() => {
    const changed = () => {
      const selection = workspaceHistory(workspaceRef.current?.id);
      if (!canLeave()) { history.replaceState(selection, '', routeHash(routeRef.current)); return; }
      if (location.hash.startsWith('#launch=')) { bootstrap(); return; }
      history.replaceState(selection, '');
      transition(parseRoute());
    };
    const beforeUnload = (event) => { if (dirty.current.size || gate.writing || journalBuffer.current?.unsaved) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('hashchange', changed); window.addEventListener('beforeunload', beforeUnload);
    return () => { window.removeEventListener('hashchange', changed); window.removeEventListener('beforeunload', beforeUnload); };
  }, [bootstrap, canLeave, gate, transition]);

  const navigate = (view, tab = '', segment = routeRef.current.segment || 'investment', month = '') => {
    const next = { view, tab, segment, ...(month ? { month } : {}) };
    const hash = routeHash(next);
    if (location.hash === hash) return true;
    if (!canLeave()) return false;
    history.pushState(workspaceHistory(workspaceRef.current?.id), '', hash); transition(next);
    return true;
  };
  const switchWorkspace = (wid, { keepPage = false } = {}) => {
    const next = workspaces.find(item => item.id === wid && item.status !== 'quarantined');
    if (!next) return;
    if (!canLeave() || (journalBuffer.current?.unsaved && !confirm('Discard the retained Journal editor and switch Workspace? Saved drafts are kept.'))) return;
    gate.invalidate(); journalBuffer.current = null; dirty.current.clear(); setData({}); setSetupRecords({ loaded: false }); setControlUndo(null); setNotice(null);
    workspaceRef.current = next; setWorkspace(next);
    setSession('ready');
    if (!keepPage) routeRef.current = { view: 'overview', tab: '' };
    setRoute(routeRef.current);
    history.replaceState(workspaceHistory(next.id), '', routeHash(routeRef.current));
    window.scrollTo({ top: 0, behavior: 'instant' });
  };
  const run = async (work, message = 'Operation completed.', { write = true, reload = true } = {}) => {
    if (!gate.beginWrite()) return undefined;
    setBusy(true); setLoading(false); setNotice(null);
    try {
      if (write && workspaceRef.current?.status === 'archived') throw new Error('Archived workspaces are read-only.');
      const result = await work(client, workspaceRef.current?.id);
      if (result?.undo && !result.undo.operationType?.startsWith('ledger')) setControlUndo(result.undo);
      if (message) setNotice({ text: message });
      if (reload) await refresh();
      return result;
    } catch (error) { fail(error); return undefined; }
    finally { gate.endWrite(); setBusy(false); }
  };
  const ledger = (path, options, message) => run((api, wid) => api.ledger(wid, path, options), message);
  const signOut = () => {
    if (!canLeave() || (journalBuffer.current?.unsaved && !confirm('Discard the retained Journal editor and sign out? Saved drafts are kept.'))) return;
    run(async (api) => {
      // Exit the local UI immediately, even if cookie revocation cannot reach the backend.
      gate.invalidate(); journalBuffer.current = null; setLoading(false); setData({}); setWorkspace(null); workspaceRef.current = null;
      history.replaceState(null, '');
      setWorkspaces([]); setActor(null); setSetupRecords({ loaded: false }); setControlUndo(null);
      dirty.current.clear(); setSession(signInState);
      try { await api.request('/api/v3/session', { method: 'DELETE' }); }
      catch (error) { throw new Error('Exited this page, but the saved session could not be revoked. Reconnect and use Forget saved sign-in before reopening your records.'); }
    }, 'Signed out of this browser.', { write: false, reload: false });
  };
  return { route, session, health, actor, setup, sessionOrigin, workspaces, workspace, data, notice, loading:loading || preparingPage, busy, controlUndo, journalBuffer,
    setControlUndo, setNotice, setWorkspace, setWorkspaces, setSession, bootstrap, refresh, navigate, switchWorkspace,
    run, ledger, signOut, canLeave, discardChanges: () => dirty.current.clear(), markDirty: (scope = 'page') => { dirty.current.add(scope); }, clean: (scope = 'page') => { dirty.current.delete(scope); },
    readonly: workspace?.status === 'archived', migrationRequired: setupRecords.migrationRequired, client };
}
