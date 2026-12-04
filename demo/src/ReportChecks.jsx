import React, { useEffect, useRef, useState } from 'react';
import { id } from './api.js';
import { Button, Dialog, DialogError, Field, Table } from './components.jsx';

const titles = {
  OPENING_BASELINE_UNCONFIRMED: 'Opening baseline not confirmed',
  OPENING_BALANCE_MISSING: 'Opening month-end balance missing',
  CLOSING_BALANCE_MISSING: 'Closing month-end balance missing',
  OWNERSHIP_UNCLASSIFIED: 'Investment ownership not confirmed',
  TRANSFER_TOTALS_UNCONFIRMED: 'Cross-segment transfer totals not confirmed',
  TRANSFER_TOTALS_MISMATCH: 'Cross-segment transfer totals do not match',
  ASSET_VALUATION_MISSING: 'Asset month-end value missing',
  LIABILITY_BENEFICIARY_UNKNOWN: 'Liability beneficiary not classified',
  ACCOUNT_CLASSIFICATION_PENDING: 'Account classification not confirmed',
  ENDED_ACCOUNT_UNSETTLED: 'Ended account balance needs review',
  INTEREST_ACCRUAL_REVIEW_REQUIRED: 'Agreed interest needs review',
  INVESTMENT_REPORTING_PARTY_REQUIRED: 'Reporting beneficiary missing',
};

const interestScope = 'investment-interest-check';

function InterestDraft({ fc, report, issue, schedule, goToJournal }) {
  const [generated, setGenerated] = useState(false);
  const heading = useRef(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return <section className="interest-review-form" aria-label="Prepare agreed interest draft">
    <h3 ref={heading} tabIndex={-1}>Agreed interest · {report.month} · {issue.currency}</h3>
    {generated ? <p role="status">Draft created. Open the Journal, validate it, then explicitly post it.</p> : <>
      <p>If a draft already exists for this schedule and month, review that draft in Journal. The agreed monthly amount is {schedule.monthlyAmount} {issue.currency}.</p>
      <form onChangeCapture={() => fc.markDirty(interestScope)} onSubmit={async event => {
        event.preventDefault();
        const form = event.currentTarget, { date, amount, reason, specialPeriodConfirmed } = Object.fromEntries(new FormData(form));
        const result = await fc.ledger(`/investment-arrangements/${encodeURIComponent(issue.arrangementId)}/drafts`, {
          method: 'POST', body: { id: id('interest'), date, amount, reason, operation: 'interest', interestAgreementId: issue.subjectId,
            specialPeriodConfirmed: specialPeriodConfirmed === 'on', expectedRevision: fc.data.personalReport.revision },
        }, 'Agreed interest draft created.');
        if (result) { fc.clean(interestScope); setGenerated(true); }
      }}>
        <fieldset disabled={fc.busy || fc.readonly || !fc.data.personalReport?.revision}>
          <div className="form-grid">
            <Field label="Accrual date"><input name="date" type="date" required min={`${report.month}-01`} max={report.asOf} defaultValue={report.asOf}/></Field>
            <Field label={`Agreed amount · ${issue.currency}`}><input name="amount" inputMode="decimal" required defaultValue={schedule.monthlyAmount} readOnly={!issue.specialPeriod}/></Field>
            <Field label="Reviewed accrual reason"><input name="reason" required maxLength={500}/></Field>
          </div>
          {issue.specialPeriod && <p><label><input name="specialPeriodConfirmed" type="checkbox" required/> I reviewed the agreed amount for this first, last or principal-change month.</label></p>}
          <Button type="submit" primary>Create unposted interest draft</Button>
        </fieldset>
      </form>
    </>}
    <Button type="button" disabled={fc.busy} onClick={goToJournal}>Open Journal drafts</Button>
    <DialogError notice={fc.notice}/>
  </section>;
}

export default function ReportChecks({ report, accounts = [], parties = [], assets = [], investment = false, fc }) {
  const [open, setOpen] = useState(false);
  const [interest, setInterest] = useState(null);
  if (!report) return <p>Financial report is not available.</p>;
  const issues = report.issues || [];
  const close = () => {
    if (interest && !fc.canLeave()) return;
    if (interest) fc.clean(interestScope);
    setInterest(null); setOpen(false);
  };
  const go = (view, tab, month = '') => {
    if (fc.navigate(view, tab, 'investment', month)) { setOpen(false); setInterest(null); }
  };
  const schedule = issue => (fc?.data.arrangements || []).filter(item => item.id === issue.arrangementId && item.currency === issue.currency &&
    item.fromMonth <= report.month).sort((a, b) => b.version - a.version)[0]?.interestAgreements.find(value => value.id === issue.subjectId);
  const nextStep = issue => {
    if (issue.code === 'INTEREST_ACCRUAL_REVIEW_REQUIRED') return schedule(issue) ?
      <Button type="button" disabled={fc.busy} onClick={() => {
        if (fc.canLeave()) { fc.clean(interestScope); fc.setNotice(null); setInterest(issue); }
      }}>Review interest accrual</Button> : <Button type="button" onClick={() => go('master', 'ownership', report.month)}>Open ownership &amp; agreements</Button>;
    if (['OWNERSHIP_UNCLASSIFIED','LIABILITY_BENEFICIARY_UNKNOWN','INVESTMENT_REPORTING_PARTY_REQUIRED'].includes(issue.code))
      return <Button type="button" onClick={() => go('master', 'ownership', report.month)}>Open ownership &amp; agreements</Button>;
    if (['ACCOUNT_CLASSIFICATION_PENDING','UNREGISTERED_ACCOUNT','POSTING_SOURCE_CONFLICT'].includes(issue.code))
      return <Button type="button" onClick={() => go('master', 'accounts')}>Open account registry</Button>;
    if (['MISSING_AS_OF_PRICE','INVALID_PRICE_DATE'].includes(issue.code))
      return <Button type="button" onClick={() => go('master', 'prices')}>Review dated prices</Button>;
    return 'Review the record reference';
  };
  const names = new Map([...accounts.map(item => [item.id, `${item.code} · ${item.name}`]), ...parties.map(item => [item.id, item.name]), ...assets.map(item => [item.id, item.name]), ['personal', 'Reporting baseline']]);
  return <>
    <div className={`notice coverage-summary ${report.coverage.complete ? 'success' : ''}`} role="status">
      <div><strong>{investment ? (report.coverage.complete ? 'Investment inputs reconciled' : 'Investment inputs incomplete') :
        report.coverage.complete ? 'Recorded inputs reconciled' : 'Month-end report incomplete'}</strong>
        <p>As of {report.asOf}. {investment ? 'Checks cover posted Investment activity, valuation and ownership.' : 'Missing month-end inputs stay unknown.'}</p>
        {report.coverage.needsReview && <p>Inputs changed after a confirmed close. Review the checks before closing again.</p>}</div>
      <Button type="button" onClick={() => setOpen(true)}>Review data checks ({issues.length})</Button>
    </div>
    {open && <Dialog title={investment ? 'Investment data checks' : 'Month-end data checks'} onClose={close} dismissible={!fc?.busy}>
      <p>{investment ? 'Review posted Investment inputs for this month. External completeness remains unknown.' :
        `These checks cover the consolidated report dated ${report.asOf}, including transfers, Living observations and beneficiary agreements.`}</p>
      <Table caption="Report checks" rows={issues.map((issue, index) => ({ ...issue, id: index, title: titles[issue.code] || issue.code.toLowerCase().replaceAll('_', ' '), subject: issue.currency || names.get(issue.subjectId) || (/^[A-Z]{3,8}$/.test(issue.subjectId) ? issue.subjectId : 'Related record') }))} columns={[
        ['title', 'Check'], ['subject', 'Account or reporting area'], ['message', 'Explanation'],
        ...(investment && fc ? [['actions', 'Next step', nextStep]] : []),
        ['details', 'Technical details', issue => <details><summary>Reference</summary><p><code>{issue.code}</code></p><p>{issue.subjectId}</p></details>],
      ]}/>
      {interest && schedule(interest) && <InterestDraft key={`${interest.arrangementId}/${interest.subjectId}`} fc={fc} report={report}
        issue={interest} schedule={schedule(interest)} goToJournal={() => go('journal', '')}/>}
    </Dialog>}
  </>;
}
