import React from 'react';
import { Button } from './components.jsx';
import { VaultUpgradeButton } from './VaultBackup.jsx';

export default function LivingUpgradeNotice({ fc, feature }) {
  const schema = fc.data.ledgerHealth?.ledgerSchemaVersion;
  if (!schema || schema >= 4) return null;
  return <div className="notice living-upgrade-notice">
    <p><strong>Use a schema 4 Vault for {feature.toLowerCase()}.</strong> You are viewing a schema {schema} Vault.</p>
    <p>Create an upgraded copy to use them. The original Vault and its records stay unchanged.</p>
    <div className="actions">
      <VaultUpgradeButton fc={fc}/>
      <Button type="button" disabled={fc.busy} onClick={() => fc.navigate('settings', 'export')}>Open backup and restore settings</Button>
    </div>
  </div>;
}
