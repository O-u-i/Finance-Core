"""Workspace-scoped writer for Living drafts, published records and reviews."""
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import re
from uuid import uuid4

from finance_core import plan_history
from finance_core.database import transaction
from finance_core.earlier_living import earlier_living, ordered_balances
from finance_core.living_review import (
    DEFAULT_THRESHOLDS, cash_mismatches, cash_scope, check_transactions, living_review, scope_accounts,
)
from finance_core.models_living import CashReview, LivingBalance, LivingRecord, LivingRecordPayload, ThresholdVersion
from finance_core.models_v2 import MonthlyPlanV2
from finance_core.personal_finance import ledger_at
from finance_core.personal_finance_snapshot import RevisionConflict, dump
from finance_core.recorded_balances import balance_order
from finance_core.schema_migration import canonical, fingerprint, rows


DRAFTS = 'living_record_drafts_v4'
RECORDS = 'living_records_v4'
CASH = 'living_cash_reviews_v4'
THRESHOLDS = 'living_thresholds_v4'


def read_records(connection, *, history: bool = False, through: str | None = None,
                 observed_date: str | None = None) -> list[dict]:
    query = f'SELECT * FROM {RECORDS} r'
    conditions, parameters = [], []
    if through is not None:
        conditions.append('r.observed_date<=?')
        parameters.append(through)
    if observed_date is not None:
        conditions.append('r.observed_date=?')
        parameters.append(observed_date)
    if not history:
        conditions.append(f'r.id NOT IN (SELECT supersedes FROM {RECORDS} WHERE supersedes IS NOT NULL)')
    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)
    return [
        {**json.loads(row['payload_json']), 'id': row['id'], 'observedDate': row['observed_date'],
         'revision': row['revision'], 'publishedAt': row['published_at'], 'supersedes': row['supersedes']}
        for row in connection.execute(query + ' ORDER BY r.observed_date,r.revision', parameters)
    ]


def read_thresholds(connection) -> list[dict]:
    return [{**json.loads(row['payload_json']), 'version': row['version'], 'effectiveDate': row['effective_date']}
            for row in connection.execute(f'SELECT * FROM {THRESHOLDS} ORDER BY version')]


class LivingRepository:
    def __init__(self, personal):
        self.personal = personal
        self.ledger = personal.ledger
        self.connection = personal.connection

    def _owner(self) -> str | None:
        return (self.personal.settings() or {}).get('reportingPartyId')

    def scope(self, day: date) -> list[dict]:
        return scope_accounts(self.personal.accounts(), self.personal.assets(), self._owner(), day)

    def records(self, *, history: bool = False) -> list[dict]:
        return read_records(self.connection, history=history)

    def record_summaries(self) -> list[dict]:
        fields = ('id', 'observedDate', 'revision', 'publishedAt', 'ownerPartyId', 'reason')
        return [{key: item[key] for key in fields} for item in reversed(self.records(history=True))]

    def record(self, record_id):
        item = next((row for row in self.records(history=True) if row['id'] == record_id), None)
        if not item:
            raise LookupError('Living record was not found.')
        return item

    def _legacy_balances(self, day: str, scope: list[dict]) -> dict:
        eligible = {row['accountId']: row for row in scope if row['classified']}
        balances = self.personal.balance_records()
        replaced = {row.get('supersedes') for row in balances}
        latest = {}
        for row in sorted(balances, key=balance_order):
            account = eligible.get(row['subjectId'])
            if account and row['id'] not in replaced and row['observedDate'] == day and account['currency'] == row['currency']:
                latest[account['accountId']] = row
        return {key: {'accountId': key, 'amount': row['amount'], 'source': row['source'], 'note': row.get('note', ''),
                      'legacyBalanceId': row['id']} for key, row in latest.items() if row['confirmed']}

    def day(self, day: date) -> dict:
        if day > plan_history.today():
            raise ValueError('A Living balance date cannot be in the future (Asia/Shanghai).')
        text = day.isoformat()
        owner = self._owner()
        scope = self.scope(day)
        current, previous = None, None
        for record in self.records():
            if record['observedDate'] == text:
                current = record
            elif record['observedDate'] < text and record['ownerPartyId'] == owner:
                previous = record
        scope_revision = fingerprint([owner, scope, current['id'] if current else None, previous['id'] if previous else None])
        row = self.connection.execute(f'SELECT * FROM {DRAFTS} WHERE observed_date=?', (text,)).fetchone()
        payload = json.loads(row['payload_json']) if row else (current or {})
        previous_scope = {row['accountId']: row for row in payload.get('scope', [])}
        accounts = {row['accountId']: row for row in scope}
        balance_rows = []
        if payload.get('ownerPartyId') == owner:
            for entry in payload.get('balances', []):
                account = accounts.get(entry['accountId'])
                old = previous_scope.get(entry['accountId'])
                if account and old and all(account[key] == old[key] for key in ('currency', 'type', 'cash', 'linked')):
                    balance_rows.append(entry)
        exceptions = payload.get('exceptions', []) if payload.get('ownerPartyId') == owner else []
        explanations = payload.get('balanceExplanations') if payload.get('ownerPartyId') == owner else None
        if previous:
            transferable = cash_scope(previous, {'scope': scope})
            exceptions = [entry for entry in exceptions if entry['accountId'] in transferable
                          and previous['observedDate'] < entry['date'] <= text]
        else:
            exceptions = []
        if explanations and (not previous or explanations['openingRecordId'] != previous['id'] or
                             any(item['accountId'] not in transferable for item in explanations['adjustments'])):
            explanations = None
        present = {entry['accountId'] for entry in balance_rows}
        legacy = self._legacy_balances(text, scope)
        return {'observedDate': text, 'scopeRevision': scope_revision, 'draftRevision': row['revision'] if row else None,
                'scope': scope, 'balances': balance_rows, 'exceptions': exceptions, 'current': current, 'previous': previous,
                'balanceExplanations': explanations, 'legacyAccountCount': len(legacy), 'legacyBalances': list(legacy.values()),
                'missingAccountIds': [row['accountId'] for row in scope if row['accountId'] not in present or not row['classified']]}

    def _check_draft(self, day, request):
        data = self.day(day)
        if request.expected_revision != data['draftRevision'] or request.expected_scope != data['scopeRevision']:
            raise RevisionConflict('The Living draft, account scope or comparison record changed. Refresh before continuing.')
        if not data['scope']:
            raise ValueError('Set the reporting party and register its Living accounts before recording a balance.')
        return data

    def _check_exceptions(self, data, exceptions):
        if exceptions:
            if not data['previous']:
                raise ValueError('Unplanned transactions require a preceding complete Living record.')
            check_transactions(data['previous'], data, exceptions, prefilling=True)
            for item in exceptions:
                self.personal.snapshot.require_currency(item['currency'], item['amount'])

    def save_draft(self, day: date, request) -> dict:
        with transaction(self.connection):
            data = self._check_draft(day, request)
            if not (request.balance or request.use_legacy or request.exceptions is not None):
                raise ValueError('Supply a balance, reviewed legacy observations or unplanned transactions.')
            balances = {item['accountId']: item for item in data['balances']}
            if request.use_legacy:
                for account, item in self._legacy_balances(data['observedDate'], data['scope']).items():
                    balances.setdefault(account, dump(LivingBalance.model_validate(item)))
            if request.balance:
                row = next((item for item in data['scope'] if item['accountId'] == request.balance.account_id), None)
                if not row or not row['classified'] or request.balance.legacy_balance_id:
                    raise ValueError('Select a classified Living account in this record. Import legacy observations using the review action.')
                self.personal.snapshot.require_currency(row['currency'], request.balance.amount)
                balances[row['accountId']] = dump(request.balance)
            exceptions = data['exceptions'] if request.exceptions is None else [dump(item) for item in request.exceptions]
            self._check_exceptions(data, exceptions)
            payload = {'ownerPartyId': self._owner(), 'scope': data['scope'],
                       'balances': list(balances.values()), 'exceptions': exceptions}
            revision = fingerprint([data['draftRevision'], data['scopeRevision'], payload])
            self.connection.execute(f'INSERT INTO {DRAFTS} VALUES(?,?,?) ON CONFLICT(observed_date) DO UPDATE '
                                    'SET revision=excluded.revision,payload_json=excluded.payload_json',
                                    (data['observedDate'], revision, canonical(payload)))
            self.ledger._invalidate_undo()
            return self.day(day)

    def discard_draft(self, day: date, revision: str) -> dict:
        with transaction(self.connection):
            result = self.connection.execute(f'DELETE FROM {DRAFTS} WHERE observed_date=? AND revision=?',
                                             (day.isoformat(), revision))
            if not result.rowcount:
                raise RevisionConflict('The Living draft changed. Refresh before discarding it.')
            self.ledger._invalidate_undo()
            return self.day(day)

    def publish(self, day: date, request) -> dict:
        with transaction(self.connection):
            data = self._check_draft(day, request)
            if data['missingAccountIds']:
                raise ValueError('Complete every applicable Living balance before publishing.')
            current = data['current']
            if current and not request.reason:
                raise ValueError('A reason is required to correct a published Living record.')
            legacy = self._legacy_balances(data['observedDate'], data['scope'])
            if any(item.get('legacyBalanceId') and item != legacy.get(item['accountId']) for item in data['balances']):
                raise RevisionConflict('A reviewed legacy observation changed. Record its reviewed balance in this draft again.')
            self._check_exceptions(data, data['exceptions'])
            payload = {'ownerPartyId': self._owner(), 'scope': data['scope'], 'balances': data['balances'],
                       'exceptions': data['exceptions'], 'reason': request.reason}
            return self._append_record(data, payload)

    def _append_record(self, data, payload) -> dict:
        current = data['current']
        record_id = str(uuid4())
        date_text, stamp = data['observedDate'], datetime.now(timezone.utc).isoformat()
        revision, supersedes = (current['revision'] + 1, current['id']) if current else (1, None)
        self.connection.execute(f'INSERT INTO {RECORDS} VALUES(?,?,?,?,?,?)',
                                (record_id, date_text, revision, supersedes, stamp, canonical(payload)))
        self.connection.execute(f'DELETE FROM {DRAFTS} WHERE observed_date=?', (date_text,))
        self.ledger._invalidate_undo(stamp)
        return {**payload, 'id': record_id, 'observedDate': date_text,
                'revision': revision, 'supersedes': supersedes, 'publishedAt': stamp}

    def _batch_candidate(self, day: date, request) -> tuple[dict, dict, dict]:
        data = self._check_draft(day, request)
        accounts = {item['accountId']: item for item in data['scope'] if item['classified']}
        keys = {item.account_id for item in request.balances}
        if keys != accounts.keys() or len(keys) != len(data['scope']) or len(keys) != len(request.balances):
            raise ValueError('Supply exactly one balance and observation source for every applicable, classified Living account.')
        if data['current'] and not request.reason:
            raise ValueError('A reason is required to correct a published Living record.')
        legacy = {item['accountId']: item for item in data['legacyBalances']}
        balances = sorted((dump(item) for item in request.balances), key=lambda item: item['accountId'])
        for item in balances:
            if item.get('legacyBalanceId') and item != legacy.get(item['accountId']):
                raise RevisionConflict('A reviewed legacy observation changed. Reload or enter its balance and source again.')
            self.personal.snapshot.require_currency(accounts[item['accountId']]['currency'], item['amount'])

        items = [dump(item) for item in request.transactions]
        opening = data['previous']
        records = self.report_records()
        if items:
            if not opening:
                raise ValueError('Transactions require a preceding complete Living record.')
            check_transactions(opening, data, items)
            for item in items:
                if item['kind'] in {'income', 'expense'} and not item['unplanned']:
                    raise ValueError('Mark income or expense here as unplanned. Review the full statement in Monthly review.')
                self.personal.snapshot.require_currency(item['currency'], item['amount'])
            if self._invalid_investment_transfers(items):
                raise ValueError('Check each Investment transfer against its tagged posted cash entry, date, currency and amount.')
            other_evidence = [review['transactions'] for review in self._active_cash_reviews(records, self._cash_reviews())
                              if review['recordId'] != (data['current'] or {}).get('id')]
            for first, last in zip(records, records[1:]):
                if last['observedDate'] < data['observedDate'] or first['observedDate'] > data['observedDate']:
                    other_evidence.append(self._record_transactions(first, last))
            used = {(item['accountId'], item['reference'].casefold()) for group in other_evidence for item in group}
            if any((item['accountId'], item['reference'].casefold()) in used for item in items):
                raise ValueError('A statement reference is already used in another Living record or cash window.')

        payload = {'ownerPartyId': self._owner(), 'scope': data['scope'], 'balances': balances, 'reason': request.reason,
                   'exceptions': [item for item in items if item['unplanned']]}
        if opening:
            payload['balanceExplanations'] = {'openingRecordId': opening['id'],
                                             'adjustments': [item for item in items if not item['unplanned']]}
        candidate = {**payload, 'id': 'candidate', 'observedDate': data['observedDate']}
        previous = [item for item in records if item['observedDate'] < data['observedDate']]
        report = living_review(day, day, 'record', [*previous, candidate], data['scope'], {}, {},
                               self.plan_versions(), self.thresholds())
        can_publish = not any((row['balanceCashCheck'] or {}).get('warning') for row in report['currencies'])
        revision = fingerprint([data['scopeRevision'], data['draftRevision'], payload, report])
        return data, payload, {'validationRevision': revision, 'canPublish': can_publish, 'report': report}

    def validate_batch(self, day: date, request) -> dict:
        return self._batch_candidate(day, request)[2]

    def publish_batch(self, day: date, request) -> dict:
        with transaction(self.connection):
            data, payload, result = self._batch_candidate(day, request)
            if result['validationRevision'] != request.validation_revision:
                raise RevisionConflict('Balances or comparison inputs changed. Validate the entire batch again.')
            if not result['canPublish']:
                raise ValueError('The cash difference still exceeds the threshold. Review the unplanned transactions and validate again.')
            return self._append_record(data, payload)

    def _cash_reviews(self) -> dict:
        result = {}
        for row in self.connection.execute(f'SELECT * FROM {CASH} ORDER BY revision'):
            result[row['record_id']] = {**json.loads(row['payload_json']), 'id': row['id'], 'recordId': row['record_id'],
                                        'revision': row['revision']}
        return result

    def cash_window(self, day: date) -> dict:
        data = self.day(day)
        opening, closing = data['previous'], data['current']
        if not opening or not closing or opening['ownerPartyId'] != closing['ownerPartyId'] or closing['ownerPartyId'] != self._owner():
            raise LookupError('This date has no published Living cash comparison window.')
        if not cash_scope(opening, closing):
            raise ValueError('No comparable Living cash accounts are available for this window.')
        reviews = self._cash_reviews()
        current = reviews.get(closing['id'])
        saved = current if current and current['openingRecordId'] == opening['id'] else None
        prior = [item for item in self.records(history=True) if item['observedDate'] == closing['observedDate']
                 and item['id'] != closing['id'] and item['ownerPartyId'] == closing['ownerPartyId']]
        stale = (current or next((reviews[item['id']] for item in reversed(prior) if item['id'] in reviews), None)) if not saved else None
        return {'opening': opening, 'closing': closing, 'saved': saved, 'stale': stale,
                'revision': current['revision'] if current else 0}

    def _invalid_investment_transfers(self, items: list[dict], state: dict | None = None) -> set[str]:
        transfers = [item for item in items if item['kind'] == 'investment-transfer']
        if not transfers:
            return set()
        end = max(date.fromisoformat(item['date']) for item in transfers)
        if state is None:
            state = self.personal.snapshot.state(end.isoformat()[:7])
        ledger, _ = ledger_at(state, end)
        bad, seen = set(), set()
        for item in transfers:
            entry_id, currency = item['link'], item['currency']
            key = (entry_id, currency)
            entry = ledger['entries'].get(entry_id)
            amount = ledger['cashByEntry'].get(entry_id, {}).get(currency, Decimal(0))
            expected = Decimal(item['amount'])
            if item['direction'] == 'in':
                expected = expected.copy_negate()
            direction = item['direction']
            if entry and entry['reversal_of']:
                direction = 'out' if direction == 'in' else 'in'
            tag = f"personal-transfer:{direction}:{currency}"
            if (key in seen or not entry or ledger['dates'][entry_id].isoformat() != item['date']
                    or amount != expected or tag not in json.loads(entry['tags_json'])):
                bad.add(currency)
            seen.add(key)
        return bad

    @staticmethod
    def _active_cash_reviews(records, reviews):
        return [reviews[closing['id']] for opening, closing in zip(records, records[1:])
                if closing['id'] in reviews and reviews[closing['id']]['openingRecordId'] == opening['id']]

    @staticmethod
    def _record_transactions(opening, closing):
        explained = closing.get('balanceExplanations')
        if explained and explained['openingRecordId'] == opening['id']:
            return [*closing['exceptions'], *explained['adjustments']]
        return []

    def save_cash_window(self, day: date, request) -> dict:
        with transaction(self.connection):
            window = self.cash_window(day)
            opening, closing = window['opening'], window['closing']
            if (window['revision'] != request.expected_revision or request.opening_record_id != opening['id']
                    or request.expected_record_id != closing['id']):
                raise RevisionConflict('The cash evidence or balance records changed. Refresh and review the current window.')
            if (window['revision'] or window['stale']) and not request.reason:
                raise ValueError('Enter a reason for revising verified cash evidence.')
            items = [dump(item) for item in request.transactions]
            check_transactions(opening, closing, items)
            for item in items:
                self.personal.snapshot.require_currency(item['currency'], item['amount'])
            records = [item for item in self.records() if item['ownerPartyId'] == closing['ownerPartyId']]
            used = {(item['accountId'], item['reference'].casefold()) for review in self._active_cash_reviews(records, self._cash_reviews())
                    if review['recordId'] != closing['id'] for item in review['transactions']}
            used.update((item['accountId'], item['reference'].casefold()) for first, last in zip(records, records[1:])
                        if last['id'] != closing['id'] for item in self._record_transactions(first, last))
            if any((item['accountId'], item['reference'].casefold()) in used for item in items):
                raise ValueError('A statement reference is already verified in another Living cash window.')
            if self._invalid_investment_transfers(items):
                raise ValueError('Check each Investment transfer against its tagged posted cash entry, date, currency and amount.')
            if cash_mismatches(opening, closing, items):
                raise ValueError('The listed movements must reconcile each cash account to its opening and closing balance.')
            payload = {'openingRecordId': opening['id'], 'transactions': items, 'source': request.source, 'reason': request.reason}
            record_id, revision, identifier = closing['id'], window['revision'] + 1, str(uuid4())
            self.connection.execute(f'INSERT INTO {CASH} VALUES(?,?,?,?)', (identifier, record_id, revision, canonical(payload)))
            self.ledger._invalidate_undo()
            return {**payload, 'id': identifier, 'recordId': record_id, 'revision': revision}

    def thresholds(self) -> list[dict]:
        return read_thresholds(self.connection)

    def save_thresholds(self, request) -> dict:
        with transaction(self.connection):
            versions = self.thresholds()
            current = versions[-1] if versions else DEFAULT_THRESHOLDS
            if request.expected_version != current['version']:
                raise RevisionConflict('The Living thresholds changed. Refresh before saving.')
            day = max(current['effectiveDate'] or '', plan_history.today().isoformat())
            payload = {'volatilityPercent': request.volatility_percent, 'cashErrorPercent': request.cash_error_percent}
            version = current['version'] + 1
            self.connection.execute(f'INSERT INTO {THRESHOLDS} VALUES(?,?,?)', (version, day, canonical(payload)))
            self.ledger._invalidate_undo()
            return {**payload, 'version': version, 'effectiveDate': day}

    def plan_versions(self) -> list:
        return [(row['version'], date.fromisoformat(row['effective_date']),
                 [MonthlyPlanV2.model_validate(item) for item in json.loads(row['plans_json'])])
                for row in plan_history.history(self.connection)]

    def review(self, start: date, end: date, basis: str) -> dict:
        records = self.report_records()
        reviews = self._cash_reviews()
        invalid = {}
        for review in self._active_cash_reviews(records, reviews):
            if any(item['kind'] == 'investment-transfer' and item['date'] <= end.isoformat() for item in review['transactions']):
                invalid[review['id']] = self._invalid_investment_transfers(review['transactions'])
        for opening, closing in zip(records, records[1:]):
            explained = closing.get('balanceExplanations')
            if explained and explained['openingRecordId'] == opening['id'] and closing['observedDate'] <= end.isoformat():
                invalid[closing['id']] = self._invalid_investment_transfers(explained['adjustments'])
        state = {'settings': self.personal.settings(), 'accounts': self.personal.accounts(), 'assets': self.personal.assets(),
                 'commodities': rows(self.connection, 'commodities_v2')}
        owner = (state['settings'] or {}).get('reportingPartyId')
        scope = scope_accounts(state['accounts'], state['assets'], owner, end)
        observations = self.personal.snapshot.observations(through_month=end.isoformat()[:7])
        earlier = earlier_living(start, end, basis, state, ordered_balances(observations))
        return living_review(start, end, basis, records, scope, reviews, invalid,
                             self.plan_versions(), self.thresholds(), earlier=earlier)

    def report_records(self, *, through: str | None = None) -> list[dict]:
        owner = self._owner()
        return [item for item in read_records(self.connection, through=through) if item['ownerPartyId'] == owner]


def validate_restored_state(snapshot) -> None:
    connection = snapshot.connection
    plan_history.validate_history(connection)
    previous, by_id = {}, {}
    parties = {item['id'] for item in snapshot.parties()}
    accounts = {item['id']: item for item in snapshot.accounts()}
    for record in read_records(connection, history=True):
        LivingRecord.model_validate(record)
        day = record['observedDate']
        prior = previous.get(day)
        if (record['revision'], record['supersedes']) != ((prior['revision'] + 1, prior['id']) if prior else (1, None)):
            raise ValueError('Invalid Living record revision chain.')
        if prior and not record['reason']:
            raise ValueError('A restored Living correction requires its reviewed reason.')
        _validate_payload(record, accounts, parties, complete=True)
        if explained := record.get('balanceExplanations'):
            opening = by_id.get(explained['openingRecordId'])
            if (not opening or opening['ownerPartyId'] != record['ownerPartyId'] or opening['observedDate'] >= day
                    or any(item['kind'] in {'income', 'expense'} for item in explained['adjustments'])
                    or any(not item['unplanned'] for item in record['exceptions'])):
                raise ValueError('Invalid Living balance explanation or record boundary.')
            check_transactions(opening, record, [*record['exceptions'], *explained['adjustments']])
        previous[day] = by_id[record['id']] = record
    for row in rows(connection, DRAFTS):
        day = date.fromisoformat(row['observed_date'])
        if day.isoformat() != row['observed_date'] or not re.fullmatch('[0-9a-f]{64}', row['revision']):
            raise ValueError('Invalid Living draft identity.')
        _validate_payload(json.loads(row['payload_json']), accounts, parties, complete=False)
    latest = {}
    for row in connection.execute(f'SELECT * FROM {CASH} ORDER BY record_id,revision'):
        payload = json.loads(row['payload_json'])
        key = row['record_id']
        CashReview.model_validate({**payload, 'id': row['id'], 'recordId': key, 'revision': row['revision']})
        opening, closing = by_id.get(payload['openingRecordId']), by_id.get(key)
        revision = latest.get(key, 0) + 1
        if (revision != row['revision'] or (revision > 1 and not payload['reason']) or not opening or not closing
                or opening['ownerPartyId'] != closing['ownerPartyId'] or opening['observedDate'] >= closing['observedDate']
                or not cash_scope(opening, closing)):
            raise ValueError('Invalid Living cash evidence revision or record boundary.')
        check_transactions(opening, closing, payload['transactions'])
        if cash_mismatches(opening, closing, payload['transactions']):
            raise ValueError('Restored Living cash evidence does not reconcile its recorded balances.')
        latest[key] = revision
    effective = ''
    for version, item in enumerate(read_thresholds(connection), 1):
        ThresholdVersion.model_validate(item)
        if item['version'] != version or not item['effectiveDate'] or item['effectiveDate'] < effective:
            raise ValueError('Invalid Living threshold version history.')
        effective = item['effectiveDate']


def _validate_payload(payload, accounts, parties, *, complete):
    if not isinstance(payload, dict):
        raise ValueError('Invalid Living record payload.')
    fields = {'ownerPartyId', 'scope', 'balances', 'exceptions'}
    item = LivingRecordPayload.model_validate({key: value for key, value in payload.items() if key in fields})
    keys = {row.account_id: row for row in item.scope}
    listed = {row.account_id for row in item.balances}
    if (item.owner_party_id not in parties or len(keys) != len(item.scope) or len(listed) != len(item.balances)
            or listed - keys.keys() or (complete and (listed != keys.keys() or any(not row.classified for row in item.scope)))):
        raise ValueError('Invalid Living record account coverage.')
    for identity, row in keys.items():
        account = accounts.get(identity)
        if (not account or account['segment'] != 'living' or account.get('ownerPartyId') != item.owner_party_id
                or account['allowedCommodityCodes'] != [row.currency] or account['type'] != row.type):
            raise ValueError('Restored Living record account identity or currency is inconsistent.')
