import React, { useEffect, useRef, useState } from 'react';
import { downloadPrivate, fetchVaultBackup, inspectVaultBackup, vaultBackupPath } from './api.js';
import { Button, Dialog, DialogError, Field, Panel } from './components.jsx';

export function VaultUpgradeButton({ fc, file }) {
  const [open, setOpen] = useState(false);
  const [copy, setCopy] = useState(null);
  const [restored, setRestored] = useState(false);
  const schema = fc.data.ledgerHealth?.ledgerSchemaVersion;
  if (!file && ![2, 3].includes(schema)) return null;
  const source = fc.workspace;
  const canUpgrade = fc.health?.ledgerSchemaVersion >= 4;
  const close = () => { setOpen(false); setCopy(null); setRestored(false); fc.setNotice(null); };
  const create = event => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const displayName = values.get('displayName')?.trim();
    if (!canUpgrade) return;
    if (!copy && !displayName) { fc.setNotice({ error: true, text: 'Enter a name for the new Vault.' }); return; }
    fc.run(async (api, workspaceId) => {
      let step = 'Read source backup';
      let created = copy;
      try {
        const backup = file ?? await fetchVaultBackup(api, workspaceId, schema);
        if (!created) {
          step = 'Create a new Vault';
          const { data } = await api.request('/api/v3/workspaces', { method: 'POST', body: {
            displayName, kind: file ? values.get('kind') : source.kind,
          } });
          if (!data?.id || data.id === workspaceId) throw new Error('The new Vault could not be identified.');
          created = data;
          fc.setWorkspaces(items => [...items.filter(item => item.id !== data.id), data]);
          setCopy(data);
        }
        step = 'Restore into the new Vault';
        const health = await api.ledger(created.id, '/health');
        if (!(health.ledgerSchemaVersion >= 4)) throw new Error('The new Vault does not support ledger schema 4 features.');
        await api.ledger(created.id, '/vault-backup/restore', { method: 'POST', body: backup.text });
        setRestored(true);
      } catch (error) {
        const next = created ? ' Check the new Vault before retrying.' : '';
        error.message = `${step}: ${error.message}${next}`;
        throw error;
      }
    }, '', { write: false, reload: false }); // Only read from the selected source. Restore to the new Vault.
  };
  return <>
    <Button primary type="button" disabled={fc.busy || !canUpgrade} onClick={() => { fc.setNotice(null); setOpen(true); }}>
      {file ? 'Restore into a new Vault' : 'Create schema 4 copy'}
    </Button>
    {!canUpgrade && <p>Start the matching Finance Core backend, then reload this page.</p>}
    {open && <Dialog title={file ? 'Restore backup into a new Vault' : 'Create a schema 4 Vault copy'} onClose={close} dismissible={!fc.busy}>
      {file ? <p>Restore the selected format {file.formatVersion} backup into a new Vault. Existing Vaults stay unchanged.</p> :
        <p>Copy the records in <strong>{source.displayName}</strong> into a new Vault. Your original Vault will stay unchanged. No backup file is saved by this action.</p>}
      {fc.busy && <p role="status">Preparing and restoring the copy…</p>}
      {restored ? <>
        <p className="notice success" role="status">Restored and validated <strong>{copy.displayName}</strong>. Review it before adding new records.</p>
        <p>Open Overview → Earlier records to read retained Living observations. Published records appear in Living → Accounts &amp; balances.</p>
        <Button primary type="button" disabled={fc.busy} onClick={() => {
          if (file) fc.clean('vault-restore');
          fc.switchWorkspace(copy.id, { keepPage: !file && fc.route.view === 'balances' });
        }}>{file ? 'Open restored Vault' : 'Open upgraded Vault'}</Button>
      </> : <>
        <DialogError notice={fc.notice}/>
        <form onSubmit={create}><fieldset disabled={fc.busy}>
          {copy ? <p>New Vault: <strong>{copy.displayName}</strong>. The original was not changed.</p> : <>
            <Field label="New Vault name"><input name="displayName" defaultValue={file ? '' : `${source.displayName.slice(0, 104)} (schema 4 copy)`} maxLength={120} required/></Field>
            {file && <Field label="Kind"><select name="kind"><option value="personal">Personal</option><option value="sandbox">Sandbox</option></select></Field>}
          </>}
          <Button primary type="submit">{copy ? 'Retry restore to this new Vault' : 'Create and restore copy'}</Button>
        </fieldset></form>
      </>}
    </Dialog>}
  </>;
}

export default function VaultBackup({ fc }) {
  const [download, setDownload] = useState(null), [backup, setBackup] = useState(null);
  const [fileError, setFileError] = useState('');
  const fileGeneration = useRef(0);
  const schema = fc.data.ledgerHealth?.ledgerSchemaVersion;
  const target = fc.workspace.displayName;
  useEffect(() => () => { if (download) URL.revokeObjectURL(download.url); }, [download]);
  useEffect(() => () => { fileGeneration.current++; }, []);

  const prepare = async () => {
    setDownload(null);
    const result = await fc.run((api, wid) => fetchVaultBackup(api, wid, schema), '', { write: false, reload: false });
    if (result) setDownload({ formatVersion: result.formatVersion, url: URL.createObjectURL(new Blob([result.text], { type: 'application/json' })) });
  };
  const choose = async event => {
    const file = event.target.files[0], generation = ++fileGeneration.current;
    event.target.value = '';
    setBackup(null); setFileError(''); fc.setNotice(null); fc.clean('vault-restore');
    if (!file) return;
    try {
      const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
      const info = inspectVaultBackup(text);
      if (generation !== fileGeneration.current) return;
      setBackup(info); fc.markDirty('vault-restore');
    } catch (error) {
      if (generation === fileGeneration.current) setFileError(error instanceof TypeError ? 'Cannot read this backup. Select a valid UTF-8 file.' : error.message);
    }
  };
  const restore = async event => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!backup || backup.schemaVersion > schema || !confirm(`Restore this backup into "${target}"? The target must be empty.`)) return;
    if (await fc.ledger(`${vaultBackupPath(schema)}/restore`, { method: 'POST', body: backup.text }, 'Backup validated and restored.')) {
      fc.clean('vault-restore'); setBackup(null); form.reset();
    }
  };
  return <>
    <Panel title="Export & backup" sectionKey="export" description="Only a full Vault backup can be restored. Keep backups and exports outside Git.">
      <p className="settings-status">Selected Vault: <strong>{target}</strong></p>
      <div className="actions">
        <Button primary disabled={fc.busy || !schema} onClick={prepare}>{schema === 2 ? 'Prepare legacy backup (format 2)' : 'Prepare full Vault backup'}</Button>
        <VaultUpgradeButton fc={fc}/>
        <Button disabled={fc.busy || !schema} onClick={() => downloadPrivate(fc, '/export', 'finance-core-export.json')}>Download JSON export</Button>
        <Button disabled={fc.busy || !schema} onClick={() => downloadPrivate(fc, '/export/journal-entries.csv', 'journal-entries-v3.csv', true)}>Download postings CSV</Button>
      </div>
      {download && <p className="notice"><a href={download.url} download={`finance-core-vault-backup-format-${download.formatVersion}.json`}>Download Vault backup (format {download.formatVersion})</a>. Check your browser’s Downloads to confirm it was saved.</p>}
    </Panel>
    <Panel title="Restore an empty ledger" sectionKey="restore" description="Choose a full Vault backup to restore into a new or empty Vault.">
      <form onSubmit={restore}><fieldset disabled={fc.busy}>
        <Field label="JSON backup"><input type="file" accept=".json,application/json" onChange={choose}/></Field>
      </fieldset>
        {fileError && <p className="notice error" role="alert">{fileError}</p>}
        {backup && <p>Backup format {backup.formatVersion} · Source ledger schema {backup.schemaVersion}</p>}
        <details>
          <summary>Use the selected Vault instead</summary>
          <p>Selected: <strong>{target}</strong>{schema ? ` (ledger schema ${schema})` : ''}. {fc.readonly ? 'This Vault is read-only.' :
            backup && schema < backup.schemaVersion ? `This backup needs ledger schema ${backup.schemaVersion}. Use a new Vault.` :
              'The restore will be refused if this Vault already contains records.'}</p>
          <Button type="submit" disabled={fc.busy || fc.readonly || !schema || !backup || backup.schemaVersion > schema}>Validate and restore</Button>
        </details>
      </form>
      {backup && <div className="actions vault-file-actions"><VaultUpgradeButton fc={fc} file={backup}/></div>}
    </Panel>
  </>;
}
