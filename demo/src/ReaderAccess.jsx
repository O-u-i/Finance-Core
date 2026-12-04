import React, { useEffect, useState } from 'react';
import { Button, Dialog, Field, Panel } from './components.jsx';
import './ReaderAccess.css';

function localOrigin(value) {
  const url = new URL(value);
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(url.hostname) || !url.port || url.username || url.password || url.pathname !== '/' || url.search || url.hash) throw new Error('Use a local HTTP address with an explicit port.');
  return url.origin;
}

export function connectionConfiguration(created, apiUrl, uiUrl) {
  const { workspaceIds, scopes, readGrant } = created.data;
  if (!readGrant || workspaceIds.length !== 1 || scopes.length !== 1 || scopes[0] !== 'ledger:read' || typeof created.token !== 'string' || /\s/.test(created.token)) throw new Error('A dedicated read-only connection is required.');
  return `FINANCE_CORE_PLUGIN_API_URL=${localOrigin(apiUrl)}\nFINANCE_CORE_PLUGIN_UI_URL=${localOrigin(uiUrl)}\nFINANCE_CORE_PLUGIN_READ_TOKEN=${created.token}\nFINANCE_CORE_PLUGIN_RECORDS_JSON=${JSON.stringify({[workspaceIds[0]]:[]})}\n`;
}

const modes = {
  selected: 'Only items you select below.',
  investment: 'Includes future Investment items and whole-Journal reports.',
  living: 'Includes future Living items.',
  all: 'Includes current and future financial records and whole-Vault reports. Portfolio reviews require individual selection.',
};
const groups = ['Reports', 'Investment', 'Living', 'Other items'];
const kindLabels = { account: 'Account', arrangement: 'Agreement', asset: 'Asset', plan: 'Cash-flow plan', transfer: 'Transfer totals', 'portfolio-review': 'Portfolio review' };

function itemGroup(item) {
  if (item.kind === 'report') return 'Reports';
  if (item.segment === 'investment') return 'Investment';
  if (item.segment === 'living') return 'Living';
  return 'Other items';
}

function ItemPicker({ items, selected, setSelected, loading, error, retry, busy }) {
  const [search, setSearch] = useState('');
  const query = search.trim().toLocaleLowerCase();
  const visible = items.filter(item => (
    `${item.label} ${itemGroup(item)} ${kindLabels[item.kind] ?? item.kind}`.toLocaleLowerCase().includes(query)
  ));
  return <fieldset className="reader-items" disabled={busy}>
    <legend>Choose readable items</legend>
    {loading ? <p role="status">Loading items…</p> : error ? <div role="alert">
      <p>{error}</p><Button type="button" onClick={retry}>Retry</Button>
    </div> : items.length ? <>
      <div className="reader-items-tools">
        <Field label="Find an item" type="search" value={search} onChange={event => setSearch(event.target.value)}/>
        <span role="status">{selected.length} selected</span>
        {selected.length > 0 && <Button type="button" onClick={() => setSelected([])}>Clear selection</Button>}
      </div>
      {!visible.length && <p role="status">No items match. Try another search.</p>}
      {groups.map(group => {
        const choices = visible.filter(item => itemGroup(item) === group);
        if (!choices.length) return null;
        const count = selected.filter(id => choices.some(item => item.id === id)).length;
        return <details className="reader-items-group" key={group} open={Boolean(query)}>
          <summary>{group} <span>{count ? `${count} selected / ` : ''}{choices.length}</span></summary>
          {group === 'Reports' && <p className="reader-hint">Whole reports include their full named scope.</p>}
          {choices.map(item => <label className="reader-item" key={item.id}>
            <input type="checkbox" checked={selected.includes(item.id)} onChange={event => {
              setSelected(current => event.target.checked ? [...current, item.id] : current.filter(id => id !== item.id));
            }}/>
            <span>{item.label}{item.kind !== 'report' && <small>{kindLabels[item.kind] ?? 'Financial item'}</small>}</span>
          </label>)}
        </details>;
      })}
    </> : <p>No readable items are available in this Vault.</p>}
  </fieldset>;
}

const apiUrl = typeof __FC_API_URL__ === 'string' ? __FC_API_URL__ : 'http://127.0.0.1:8788';

export function CredentialDetails({ result, onClose }) {
  const [feedback, setFeedback] = useState(null);
  const connection = !!result.data.readGrant;
  const origin = typeof window === 'undefined' ? '' : window.location.origin;
  let configuration;
  if (connection && origin) {
    try { configuration = connectionConfiguration(result, apiUrl, origin); }
    catch { /* The token is still available on a non-local owner session. */ }
  }
  async function copy(value, label) {
    try {
      await navigator.clipboard.writeText(value);
      setFeedback({ message: `${label} copied.` });
    } catch {
      setFeedback({ error: true, message: 'Select the text and copy it manually.' });
    }
  }
  return <Dialog title={connection ? 'Connection details' : 'API token'} onClose={onClose}>
    <p><strong>{result.data.name}</strong></p>
    {connection && <div className="reader-identity">
      <Field label="API address"><input readOnly value={configuration ? localOrigin(apiUrl) : origin}/></Field>
      <Field label="Vault ID"><input readOnly value={result.data.workspaceIds[0]}/></Field>
    </div>}
    <Field label="Access token"><textarea readOnly rows={2} value={result.token}/></Field>
    <Button type="button" onClick={() => copy(result.token, 'Access token')}>Copy access token</Button>
    {configuration && <details className="reader-export">
      <summary>FRAG configuration</summary>
      <Field label="FRAG configuration text"><textarea readOnly rows={5} value={configuration}/></Field>
      <Button type="button" onClick={() => copy(configuration, 'FRAG configuration')}>Copy FRAG configuration</Button>
    </details>}
    {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.message}</p>}
  </Dialog>;
}

export default function ReaderAccess({ fc, issue }) {
  const activeVaults = fc.workspaces.filter(workspace => workspace.status === 'active');
  const [editing, setEditing] = useState(false);
  const [wid, setWid] = useState(() => activeVaults.some(item => item.id === fc.workspace?.id) ? fc.workspace.id : activeVaults[0]?.id || '');
  const [mode, setMode] = useState('selected');
  const [name, setName] = useState('Local reader');
  const [items, setItems] = useState([]);
  const [selected, setSelected] = useState([]);
  const [catalogError, setCatalogError] = useState('');
  const [loading, setLoading] = useState(Boolean(wid));
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!editing || mode !== 'selected' || !wid) return;
    const controller = new AbortController();
    setLoading(true);
    setCatalogError('');
    fc.client.ledger(wid, '/reader/catalog', { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setItems(value.data.items);
    }).catch(() => { if (!controller.signal.aborted) setCatalogError('Could not load items for this Vault.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [editing, wid, mode, attempt, fc.client]);
  if (typeof window !== 'undefined' && !['127.0.0.1', 'localhost'].includes(window.location.hostname)) {
    return <Panel title="Read-only connections" sectionKey="reader-access"><p>Open Settings on the Finance Core host to create a local connection.</p></Panel>;
  }
  const canCreate = !fc.busy && activeVaults.some(workspace => workspace.id === wid) && name.trim() &&
    (mode !== 'selected' || (!loading && !catalogError && selected.length > 0));
  function resetSelection() {
    setItems([]);
    setSelected([]);
    setCatalogError('');
    setLoading(false);
  }
  async function create(event) {
    event.preventDefault();
    if (!canCreate) return;
    await issue({ name, workspaceIds: [wid], scopes: ['ledger:read'], readGrant: { mode, itemIds: mode === 'selected' ? selected : [] } }, 'Connection created.');
  }
  return <Panel title="Read-only connections" sectionKey="reader-access">
    <details className="settings-fold" onToggle={event => setEditing(event.currentTarget.open)}>
    <summary>New connection</summary>
    <form onSubmit={create}>
      <div className="reader-identity">
        <Field label="Vault"><select required value={wid} disabled={fc.busy} onChange={event => {
          resetSelection();
          setWid(event.target.value);
          setLoading(Boolean(event.target.value) && mode === 'selected');
        }}>
          <option value="">Choose a Vault</option>{activeVaults.map(workspace => <option key={workspace.id} value={workspace.id}>{workspace.displayName} · {workspace.kind}</option>)}
        </select></Field>
        <Field label="Connection name"><input required value={name} maxLength={120} disabled={fc.busy} onChange={event => setName(event.target.value)}/></Field>
      </div>
      <Field label="Readable range"><select value={mode} disabled={fc.busy} onChange={event => {
        resetSelection();
        setMode(event.target.value);
        setLoading(Boolean(wid) && event.target.value === 'selected');
      }}>
        <option value="selected">Selected items</option>
        <option value="investment">Investment</option>
        <option value="living">Living</option>
        <option value="all">All financial data</option>
      </select></Field>
      {modes[mode] && <p className="reader-hint">{modes[mode]}</p>}
      {mode === 'selected' && wid && <ItemPicker key={wid} items={items} selected={selected} setSelected={setSelected}
        loading={loading} error={catalogError} busy={fc.busy} retry={() => { setLoading(true); setAttempt(previous => previous + 1); }}/>}
      <Button type="submit" primary disabled={!canCreate}>Create read-only connection</Button>
    </form>
    </details>
  </Panel>;
}
