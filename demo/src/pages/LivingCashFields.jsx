import React from 'react';
import { id } from '../api.js';
import { Button, Field } from '../components.jsx';

const kinds = [
  ['expense', 'Expense'], ['income', 'Income'], ['internal-transfer', 'Internal Living transfer'],
  ['investment-transfer', 'Investment transfer'], ['fx', 'Currency exchange'], ['debt-principal', 'Debt principal'],
];
const hasLink = kind => ['internal-transfer', 'investment-transfer', 'fx'].includes(kind);

export function comparableCashAccounts(opening, closing) {
  if (!opening) return [];
  const signature = (scope, currency) => JSON.stringify(scope.filter(row => row.currency === currency)
    .map(row => [row.accountId, row.type, row.cash, row.linked]));
  return closing.scope.filter(row => row.cash && signature(opening.scope, row.currency) === signature(closing.scope, row.currency));
}

export const cashFields = transactions => transactions.map(row => ({ ...row, key: id('cash-row') }));
export const cashPayload = rows => rows.map(({ key, ...row }) => ({ ...row, link: hasLink(row.kind) ? row.link : null }));

export function LivingCashFields({ accounts, rows, onChange, firstDate, lastDate, balanceCheck = false }) {
  const add = () => onChange([...rows, { key: id('cash-row'), accountId: accounts[0].accountId, currency: accounts[0].currency,
    date: lastDate, direction: 'out', kind: 'expense', amount: '', purpose: '', reference: '', link: '', unplanned: balanceCheck }]);
  return <div className="cash-evidence-rows">
    {rows.map((row, index) => {
      const edit = values => onChange(rows.map(item => item.key === row.key ? { ...row, ...values } : item));
      const freeDirection = hasLink(row.kind);
      return <fieldset key={row.key} className="cash-evidence-row">
        <legend>{balanceCheck ? 'Transaction' : 'Cash movement'} {index + 1}</legend>
        <div className="form-grid">
          <Field label="Cash account"><select required value={row.accountId} onChange={event => {
            const account = accounts.find(item => item.accountId === event.target.value);
            if (account) edit({ accountId: account.accountId, currency: account.currency });
          }}>{!accounts.some(account => account.accountId === row.accountId) && <option value={row.accountId}>Review account</option>}
            {accounts.map(account => <option key={account.accountId} value={account.accountId}>{account.code} · {account.name} · {account.currency}</option>)}
          </select></Field>
          <Field label="Transaction date"><input required type="date" min={firstDate} max={lastDate} value={row.date} onChange={event => edit({ date: event.target.value })}/></Field>
          <Field label="Classification"><select value={row.kind} onChange={event => {
            const kind = event.target.value;
            edit({ kind, direction: kind === 'income' ? 'in' : 'out', link: '', unplanned: balanceCheck && ['income', 'expense'].includes(kind) });
          }}>{kinds.map(([value, label]) => <option key={value} value={value}>{balanceCheck && ['income', 'expense'].includes(value) ? `Unplanned ${label.toLowerCase()}` : label}</option>)}</select></Field>
          {freeDirection && <Field label="Direction"><select value={row.direction} onChange={event => edit({ direction: event.target.value })}>
            <option value="in">Inflow</option><option value="out">Outflow</option>
          </select></Field>}
          <Field label={`Amount · ${row.currency}`}><input required inputMode="decimal" value={row.amount} onChange={event => edit({ amount: event.target.value })}/></Field>
          <Field label="Statement transaction reference"><input required maxLength={500} value={row.reference} onChange={event => edit({ reference: event.target.value })}/></Field>
          <Field label="Purpose"><input required maxLength={500} value={row.purpose} onChange={event => edit({ purpose: event.target.value })}/></Field>
          {hasLink(row.kind) && <Field label={row.kind === 'investment-transfer' ? 'Posted Investment entry ID' : 'Shared reference for both legs'}>
            <input required value={row.link || ''} maxLength={120} onChange={event => edit({ link: event.target.value })}/>
          </Field>}
        </div>
        <div className="actions">
          {!balanceCheck && ['income', 'expense'].includes(row.kind) && <label className="balance-confirmation">
            <input type="checkbox" checked={row.unplanned} onChange={event => edit({ unplanned: event.target.checked })}/> Unplanned transaction
          </label>}
          <Button type="button" onClick={() => onChange(rows.filter(item => item.key !== row.key))}>Remove</Button>
        </div>
      </fieldset>;
    })}
    <Button type="button" disabled={!accounts.length || rows.length >= (balanceCheck ? 250 : 2000)} onClick={add}>
      {balanceCheck ? 'Add transaction' : 'Add cash movement'}
    </Button>
  </div>;
}
