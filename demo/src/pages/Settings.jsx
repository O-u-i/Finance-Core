import React, { useState } from 'react';
import { API_VERSION, SERVICE_VERSION } from '../api.js';
import { Button, Dialog, Field, Panel, ResourceForm, Table, options } from '../components.jsx';
import Setup from './Setup.jsx';
import VaultBackup from '../VaultBackup.jsx';
import ReaderAccess, { CredentialDetails } from '../ReaderAccess.jsx';

export function accessScopes(mode) {
  const scopes = { read: ['ledger:read'], write: ['ledger:write'], both: ['ledger:read', 'ledger:write'] }[mode];
  if (!scopes) throw new Error('Choose Read, Write or Both.');
  return scopes;
}

export function tokenStatus(item) {
  return item.revokedAt ? 'Revoked' : item.expiresAt && Date.parse(item.expiresAt) <= Date.now() ? 'Expired' : 'Active';
}

export function PermanentDeleteConfirmation({ target, busy, onClose, onDelete }) {
  const [name, setName] = useState('');
  return <Dialog title={`Delete ${target.kind} permanently`} onClose={onClose} dismissible={!busy}>
    <p className="notice" role="alert">No undo. {target.kind === 'Vault'
      ? 'Removes this Vault and revokes its tokens. Backups and exports are kept.'
      : 'Removes this inactive token and its read grant.'}</p>
    <p><strong>{target.name}</strong> · Record ID: {target.id}</p>
    {target.error && <p role="alert" className="notice">{target.error}</p>}
    <p>If deletion times out, refresh before retrying.</p>
    <form onSubmit={async event => { event.preventDefault(); if (name === target.name && !busy) await onDelete(name); }}>
      <Field label="Type the exact name to confirm"><input required autoComplete="off" value={name} disabled={busy} onChange={event => setName(event.target.value)}/></Field>
      <div className="actions"><Button type="button" disabled={busy} onClick={onClose}>Cancel</Button><Button type="submit" danger disabled={busy || name !== target.name}>Delete permanently</Button></div>
    </form>
  </Dialog>;
}

function RecordDeletion({ fc, target, onClose }) {
  const [error, setError] = useState('');
  return <PermanentDeleteConfirmation target={{ ...target, error }} busy={fc.busy} onClose={onClose} onDelete={confirmName => fc.run(async api => {
    const isVault = target.kind === 'Vault';
    try {
      const result = await api.request(isVault ? `/api/v3/workspaces/${target.id}/purge` : `/api/v3/access-tokens/${target.id}`, { method: isVault ? 'POST' : 'DELETE', body: { confirmName } });
      if (isVault) {
        fc.setWorkspaces(items => items.filter(item => item.id !== target.id));
        if (fc.controlUndo?.workspaceId === target.id) fc.setControlUndo(null);
      }
      onClose();
      return result;
    } catch (failure) {
      setError(failure.message);
      throw failure;
    }
  }, 'Permanently deleted.', { write: false })}/>;
}

export function WorkspaceSettings({ fc }) {
  const [deletion, setDeletion] = useState(null);
  const active = fc.workspaces.filter(item => item.status === 'active');
  const retired = fc.workspaces.filter(item => item.status !== 'active');
  const control = async (api, path, body, method = 'POST') => {
    const result = await api.request(path, { method, body });
    const all = (await api.request('/api/v3/workspaces')).data;
    fc.setWorkspaces(all);
    const selectedId = fc.workspace?.id;
    const current = all.find(item => item.id === selectedId);
    if (selectedId ? !current || current.status === 'quarantined' : all.some(item => item.status === 'active')) await fc.bootstrap();
    else if (current) fc.setWorkspace(current);
    return result;
  };
  const undo = () => fc.run(async (api) => {
    const result = await api.request('/api/v3/undo', { method: 'POST', body: { undoToken: fc.controlUndo.undoToken } });
    fc.setControlUndo(null); await fc.bootstrap(); return result;
  }, 'Workspace operation undone.', { write: false, reload: false });
  const columns = [
    ['displayName', 'Name', item => <>{item.displayName}
      {fc.workspaces.some(other => other.id !== item.id && other.displayName === item.displayName) && <small>{item.slug}</small>}
      {item.id === fc.workspace?.id && <small>Selected</small>}</>],
    ['kind', 'Kind'], ['status', 'Status'],
    ['actions', 'Actions', item => item.status === 'quarantined'
      ? <Button danger disabled={fc.busy} onClick={() => setDeletion({ kind: 'Vault', id: item.id, name: item.displayName })}>Delete permanently</Button>
      : <div className="actions">
        {item.status === 'archived' && item.id !== fc.workspace?.id &&
          <Button disabled={fc.busy} onClick={() => fc.switchWorkspace(item.id)}>Open read-only</Button>}
        <Button disabled={fc.busy} onClick={() => fc.run((api) => control(api, `/api/v3/workspaces/${item.id}`, { status: item.status === 'active' ? 'archived' : 'active' }, 'PATCH'),
          item.status === 'active' ? 'Workspace archived.' : 'Workspace restored.', { write: false, reload: false })}>{item.status === 'active' ? 'Archive' : 'Restore'}</Button>
        <Button danger disabled={fc.busy} onClick={() => {
          if (confirm(`Quarantine "${item.displayName}" (${item.slug})? Its files will be kept.`)) fc.run((api) =>
            control(api, `/api/v3/workspaces/${item.id}`, undefined, 'DELETE'), 'Vault quarantined.', { write: false, reload: false });
        }}>Quarantine</Button>
      </div>],
  ];
  return <Panel title="Workspaces" sectionKey="workspaces">
    {active.length ? <Table caption="Active workspaces" rows={active} columns={columns} controls={false}/> : <p>No active workspaces.</p>}
    {retired.length > 0 && <details className="settings-fold" open={!active.length || undefined}>
      <summary>Archived &amp; quarantined <span>{retired.length}</span></summary>
      <Table caption="Archived and quarantined workspaces" rows={retired} columns={columns} controls={false}/>
    </details>}
    <details className="settings-fold">
      <summary>New workspace</summary>
      <ResourceForm fc={{ ...fc, readonly: false }} fields={[
        ['displayName', 'Workspace name'], ['kind', 'Kind', 'text', options(['personal', 'sandbox'])],
      ]} submitLabel="Create workspace" onSave={values => fc.run(api => control(api, '/api/v3/workspaces', values), 'Workspace created.', { write: false, reload: false })}/>
    </details>
    {fc.controlUndo && <Button disabled={fc.busy} onClick={undo}>Undo workspace operation</Button>}
    {deletion && <RecordDeletion fc={fc} target={deletion} onClose={() => setDeletion(null)}/>}
  </Panel>;
}

export default function Settings({ fc }) {
  const [deletion, setDeletion] = useState(null);
  const [credential, setCredential] = useState(null);
  const active = fc.workspaces.filter(item => item.status === 'active').map(item => ({ value: item.id, label: item.displayName }));
  const issue = (body, message) => fc.run(async api => {
    const result = await api.request('/api/v3/access-tokens', { method: 'POST', body: { ...body, remember: true } });
    setCredential(result);
    return result;
  }, message, { write: false });
  const reveal = item => fc.run(async api => {
    const { token } = await api.request(`/api/v3/access-tokens/${item.id}/reveal`, { method: 'POST' });
    setCredential({ data: item, token });
  }, '', { write: false, reload: false });
  return <>
    <WorkspaceSettings fc={fc}/>
    <Setup fc={fc} compact/>
    <ReaderAccess fc={fc} issue={issue}/>
    <Panel title="API access" sectionKey="api-access">
      <details className="settings-fold"><summary>New API token</summary>
        <ResourceForm fc={{ ...fc, readonly: !active.length }} fields={[
          ['name', 'Token name'], ['workspaceId', 'Workspace', 'text', active], ['scope', 'Access mode', 'text', [{ value: 'read', label: 'Read' }, { value: 'write', label: 'Write' }, { value: 'both', label: 'Read and write' }]],
        ]} submitLabel="Create token" onSave={values => issue({ name: values.name, workspaceIds: [values.workspaceId], scopes: accessScopes(values.scope) }, 'Token created.')}/>
      </details>
    </Panel>
    <Panel title="Issued access" sectionKey="issued-access">
      <Table caption="Issued access" rows={fc.data.tokens} controls={false} columns={[
        ['name', 'Name'],
        ['scopes', 'Access', item => item.readGrant ? `Read-only connection · ${item.readGrant.mode}` : item.scopes.join(', ')],
        ['revokedAt', 'Status', tokenStatus],
        ['actions', 'Actions', item => tokenStatus(item) === 'Active'
          ? <div className="actions">{item.canReveal ? <Button disabled={fc.busy} onClick={() => reveal(item)}>{item.readGrant ? 'Show connection' : 'Show token'}</Button>
            : <small title="Create a replacement if you need the token value.">Token not viewable</small>}
            <Button danger disabled={fc.busy} onClick={() => {
              if (confirm(`Revoke "${item.name}"? It will stop working.`)) fc.run(api => api.request(`/api/v3/access-tokens/${item.id}/revoke`, { method: 'POST' }), 'Token revoked.', { write: false });
            }}>Revoke</Button>
          </div>
          : <Button danger disabled={fc.busy} onClick={() => setDeletion({ kind: 'token', id: item.id, name: item.name })}>Delete permanently</Button>],
      ]}/>
    </Panel>
    {credential && <CredentialDetails result={credential} onClose={() => setCredential(null)}/>}
    {deletion && <RecordDeletion fc={fc} target={deletion} onClose={() => setDeletion(null)}/>}
    <VaultBackup fc={fc}/>
    <Panel title="About Finance Core"><dl className="version-list"><dt>Product</dt><dd>{SERVICE_VERSION}</dd><dt>API contract</dt><dd>{API_VERSION}</dd><dt>Selected Vault ledger schema</dt><dd>{fc.data.ledgerHealth?.ledgerSchemaVersion ?? 'Unknown'}</dd><dt>Schema for new Vaults</dt><dd>{fc.health?.ledgerSchemaVersion}</dd><dt>Registry schema</dt><dd>{fc.health?.registrySchemaVersion}</dd></dl></Panel>
  </>;
}
