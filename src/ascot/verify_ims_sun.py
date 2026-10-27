"""Conservative AIC IMS verification using locked canonical IMS and SUN inputs.

Run: python -m src.ascot.verify_ims_sun
CURRENT LOCKED DESIGN: exact vendor, direct parent Amount, residual Paid-Date netting.
SUN supports review; it does not independently prove accounting correctness.
"""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

VERIFIED = 'VERIFIED'
REVIEW = 'HUMAN_REVIEW_REQUIRED'
# Canonical files contain observed Excel artifacts of about 1e-7 dollars.
# This reconciles precision noise, never a cent-level discrepancy.
PRECISION_TOLERANCE = Decimal('0.00001')
AIC_ACCOUNT = ('AIC', 'AIC Disbursements (2693)', '13012085')
RULES_VERSION = '7.0'


def identity(value):
    """Case/punctuation/whitespace only; no vendor aliases or removed words."""
    return re.sub(r'[^\w]', '', str(value or '').casefold())


def money(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def parsed_date(value):
    try:
        return date.fromisoformat(str(value).strip().replace('/', '-'))
    except ValueError:
        return None


def row_key(row):
    return (row['source_file'], row['source_sheet'], str(row['source_row']))


def source_ref(row):
    return dict(zip(('source_file', 'source_sheet', 'source_row'), row_key(row)))


def clearing_dates(row):
    values = str(row.get('cleared_dates') or '').split('|')
    dates = [parsed_date(v) for v in values]
    if row.get('cleared_status') not in ('cleared', 'multiple_cleared_dates') or not all(dates):
        return None
    if row.get('cleared_status') == 'cleared' and len(set(dates)) != 1:
        return None
    return dates


def truly_blank_date_cleared(row):
    """Require canonical blank status AND genuinely empty source/date fields.

    Missing/invalid normalized statuses and explicit text are never a blank.
    """
    def empty(value):
        return value is None or (isinstance(value, str) and not value.strip())
    return (row.get('cleared_status') == 'blank' and 'date_cleared_raw' in row
            and empty(row.get('date_cleared_raw')) and empty(row.get('cleared_dates')))


def sun_eligibility(row, allocations):
    """Return (eligible, basis, exclusion); eligibility is not final support.

    Actual-date behavior is unchanged. Blank dates require a normal canonical
    source transaction with a finite nonzero signed amount and at least one
    usable linked allocation. Once admitted, ALL allocations must still pass
    support and parent completeness, including missing/invalid companion lines.
    """
    if clearing_dates(row):
        return True, 'ACTUAL_CLEARED_DATES', None
    if truly_blank_date_cleared(row):
        signed = money(row.get('source_signed_amount'))
        normal = (row.get('row_kind') in ('source_transaction', 'source_transaction_inherited_metadata')
                  and signed is not None and signed != 0
                  and identity(row.get('method')) != 'v'
                  and identity(row.get('source_description')) != 'void')
        if not normal:
            return False, None, 'BLANK_DATE_CLEARED_NOT_NORMAL_TRANSACTION'
        usable = any(a.get('transaction_id') == row['transaction_id']
                     and money(a.get('allocation_amount_numeric')) is not None
                     and str(a.get('account') or '').strip()
                     and str(a.get('cost_center') or '').strip() for a in allocations)
        if not usable:
            return False, None, 'BLANK_DATE_CLEARED_WITHOUT_USABLE_ALLOCATIONS'
        return True, 'TRULY_BLANK_DATE_CLEARED', None
    exclusion = ('SAME_MONTH_VOID_INTERNAL_CONTROL_ONLY' if row.get('cleared_status') == 'same_month_void'
                 else 'DATE_CLEARED_MISSING_OR_INVALID')
    return False, None, exclusion


def ims_preverification(ims_rows):
    """Run IMS-only controls before candidate generation; exact void netting."""
    controls, groups = {}, defaultdict(list)
    for row in ims_rows:
        tid = row['transaction_id']
        if row.get('cleared_status') == 'same_month_void':
            signed = money(row.get('source_signed_amount'))
            key = (row['accounting_period'], abs(signed) if signed is not None else tid)
            groups[key].append(row)
        elif truly_blank_date_cleared(row):
            # No actual clearing evidence is asserted or required for this
            # newly permitted population. Normality/allocation gates are
            # evaluated independently by sun_eligibility().
            controls[tid] = dict(status='NOT_APPLICABLE',
                                 method='BLANK_DATE_CLEARED_NO_ACTUAL_DATE_EVIDENCE', reason_code=None)
        else:
            passed = bool(clearing_dates(row))
            controls[tid] = dict(status='PASSED' if passed else 'FAILED',
                                 method='VALID_CLEARING_EVIDENCE' if passed else None,
                                 reason_code=None if passed else 'DATE_CLEARED_MISSING_OR_INVALID')
    void_groups = {}
    for (period, absolute), members in groups.items():
        members = sorted(members, key=lambda r: r['transaction_id'])
        amounts = [money(r.get('source_signed_amount')) for r in members]
        valid = all(a is not None and a != 0 for a in amounts)
        net = sum(amounts, Decimal(0)) if valid else None
        passed = valid and net == 0
        amount_label = format(absolute.normalize(), 'f') if isinstance(absolute, Decimal) else absolute
        gid = f'VOID-{period}-{amount_label}'
        activities = [r for r in members if money(r.get('source_signed_amount')) is not None
                      and money(r['source_signed_amount']) < 0
                      and identity(r.get('source_description')) not in ('', 'void')
                      and identity(r.get('method')) != 'v'
                      and identity(r.get('payment_type')) in ('check', 'ach', 'wire', 'directdebit')]
        control = dict(status='PASSED' if passed else 'FAILED',
                       method=('SAME_MONTH_VOID_NET_ZERO' if len(members) == 2 else 'SAME_MONTH_VOID_NET_ZERO_GROUP') if passed else None,
                       reason_code=None if passed else 'VOID_NOT_NETTED_TO_ZERO',
                       group_id=gid, group_member_ids=[r['transaction_id'] for r in members],
                       group_signed_amounts={r['transaction_id']: r.get('source_signed_amount') for r in members},
                       group_net_amount=str(net) if net is not None else None,
                       payment_activity_ids=[r['transaction_id'] for r in activities])
        void_groups[gid] = members
        for row in members:
            controls[row['transaction_id']] = control.copy()
    return controls, void_groups


def payment_agrees(ims, sun):
    method = identity(ims.get('payment_type'))
    raw = str(sun.get('payment_type_raw') or '').strip()
    if method == 'check':
        # Historical June/July check numbers agree exactly with SUN Payment Type.
        ref = str(ims.get('check_or_ref') or '').strip()
        return bool(ref and raw == ref)
    return method in ('ach', 'wire', 'directdebit') and method == identity(raw)


SUPPORTED = 'SUPPORTED'
NOT_APPLICABLE = 'NOT_APPLICABLE'


def aic_population(rows):
    """Exact inspected AIC bank scope for canonical and native July layouts.

    Native Sheet1 lacks a bank code; preserve that absence, never synthesize it.
    Other layouts must continue to supply the exact canonical bank code.
    """
    def included(r):
        if r.get('company') != AIC_ACCOUNT[0] or r.get('bank_account_name') != AIC_ACCOUNT[1]:
            return False
        if r.get('source_sheet') == 'Page1_1':
            return r.get('bank_account_code') == AIC_ACCOUNT[2]
        return (r.get('source_sheet') == 'Sheet1'
            and Path(r.get('source_file', '')).name == 'ConcurSUNNewJuly.xlsx'
            and r.get('bank_account_code') in (None, '', AIC_ACCOUNT[2]))
    return sorted((r for r in rows if included(r)), key=row_key)


def close_amount(left, right):
    return left is not None and right is not None and abs(left-right) <= PRECISION_TOLERANCE


def identity_evidence(parent, allocation, sun):
    """No aliases, token deletion, fuzzy thresholds, or substring matching.

    A populated allocation description is the most specific vendor identity;
    otherwise use the parent payee. SUN description is its vendor/payee field.
    Descriptive text remains in the audit, but free text never overrides a
    materially different populated vendor field.
    """
    name = allocation.get('allocation_description') or parent.get('source_description')
    return dict(ims_identity=identity(name), sun_identity=identity(sun.get('description')),
                agrees=bool(identity(name)) and identity(name) == identity(sun.get('description')),
                ims_description=name, parent_description=parent.get('source_description'),
                sun_description=sun.get('description'), sun_line_description=sun.get('line_description'),
                sun_invoice_reference=sun.get('transaction_reference'))


def allocation_candidates(parent, allocation, population):
    """Enumerate all exact rows and complete explicit invoice groups.

    Invoice groups require a nonempty exact reference, vendor, account and cost
    center on one source sheet/file. Every row in that group must participate.
    There is no subset search, ordering heuristic, or candidate-count cutoff.
    """
    amount = money(allocation.get('allocation_amount_numeric'))
    account, center = allocation.get('account'), allocation.get('cost_center')
    pool = [r for r in population if r['accounting_period'] == parent['accounting_period']]
    if amount is None or not account or not center:
        return [], 'INVALID_OR_MISSING_ALLOCATION_ACCOUNTING_FIELDS'
    accounting = [r for r in pool if r.get('account_code') == account and r.get('cost_center') == center]
    groups = defaultdict(list)
    for r in accounting:
        ref = str(r.get('transaction_reference') or '').strip()
        if ref and identity(r.get('description')):
            groups[(r['source_file'], r['source_sheet'], identity(r['description']), ref)].append(r)
    candidates = [[r] for r in accounting if close_amount(money(r.get('amount')), amount)]
    coherent = {row_key(r) for invoice in native_concur_invoices(pool) for r in invoice['sun_rows']}
    for rows in groups.values():
        # Preserve reference-group compatibility only when Total Amount is
        # absent. A supplied total must establish a coherent complete invoice.
        has_total = any(r.get('total_amount') is not None and str(r.get('total_amount')).strip() for r in rows)
        if has_total and any(row_key(r) not in coherent for r in rows):
            continue
        values = [money(r.get('amount')) for r in rows]
        if len(rows) > 1 and all(v is not None for v in values) and close_amount(sum(values, Decimal(0)), amount):
            candidates.append(rows)
    result = []
    for rows in candidates:
        evidence = [identity_evidence(parent, allocation, r) for r in rows]
        result.append(dict(sun_rows=[source_ref(r) for r in rows],
                           sun_amount=str(sum((money(r['amount']) for r in rows), Decimal(0))),
                           method='EXACT_ALLOCATION' if len(rows) == 1 else 'COMPLETE_INVOICE_GROUP',
                           identity_evidence=evidence,
                           vendor_agrees=all(e['agrees'] for e in evidence),
                           payment_agrees=all(payment_agrees(parent, r) for r in rows),
                           valid_sun_fields=all(parsed_date(r.get('paid_date')) and r.get('currency') == 'USD'
                                                and r.get('debit_credit') == 'D' for r in rows)))
    if result:
        return result, None
    # Distinguish absent evidence from a same-amount accounting conflict; neither
    # classification asserts that the IMS transaction is erroneous.
    conflicts = any(close_amount(money(r.get('amount')), amount) and
                    identity_evidence(parent, allocation, r)['agrees'] for r in pool)
    return [], 'AMOUNT_ACCOUNT_COST_CENTER_CONFLICT' if conflicts else 'NO_SUN_SUPPORT'


def native_concur_invoices(population):
    """Complete explicit invoices, never reference-only or payment-day buckets.

    Do not split a reused reference by total/date to manufacture coherence:
    every row for one file/sheet/period/vendor/reference must agree. A missing
    optional Total Amount produces no inference; legacy candidates are intact.
    """
    buckets = defaultdict(list)
    for row in population:
        vendor = identity(row.get('description'))
        reference = str(row.get('transaction_reference') or '').strip()
        if vendor and reference:
            buckets[(row['source_file'], row['source_sheet'], row['accounting_period'], vendor, reference)].append(row)
    invoices = []
    for key, rows in sorted(buckets.items()):
        totals = [money(row.get('total_amount')) for row in rows]
        amounts = [money(row.get('amount')) for row in rows]
        dates = [parsed_date(row.get('paid_date')) for row in rows]
        payments = {str(row.get('payment_type_raw') or '').strip() for row in rows}
        if (len(rows) < 2 or any(value is None for value in totals + amounts + dates)
                or len(set(totals)) != 1 or len(set(dates)) != 1 or len(payments) != 1 or '' in payments
                or any(row.get('currency') != 'USD' or row.get('debit_credit') != 'D' for row in rows)):
            continue
        total = totals[0]
        actual = sum(amounts, Decimal(0))
        if not close_amount(actual, total):
            continue
        invoice_id = hashlib.sha256(json.dumps([*key, str(total)], ensure_ascii=False).encode()).hexdigest()[:20]
        evidence = []
        for row in rows:
            evidence.append(dict(**source_ref(row), amount=row['amount'], account=row.get('account_code'),
                cost_center=row.get('cost_center'), vendor=row.get('description'),
                transaction_reference=row.get('transaction_reference'), paid_date=row.get('paid_date'),
                payment_type_raw=row.get('payment_type_raw'),
                total_amount_raw=row.get('total_amount_raw', row.get('total_amount')),
                total_amount_decimal=str(money(row.get('total_amount'))),
                raw_values_json=row.get('raw_values_json')))
        invoices.append(dict(invoice_id=invoice_id, accounting_period=key[2], vendor_identity=key[3],
                             transaction_reference=key[4], total_amount_decimal=str(total),
                             sun_amount_sum=str(actual), sun_rows=evidence))
    return invoices


def _candidate_key(candidate):
    return tuple(sorted(row_key(ref) for ref in candidate['sun_rows']))


def _blank_account(value):
    return value is None or (isinstance(value, str) and not value.strip())


def concur_invoice_plans(parent, records, population, invoices):
    """Prove context before resolving candidates; no assignment/subset search.

    Each invoice must have a unique pre-inference accounting/vendor anchor.
    ALL parent allocations with evidence in that invoice must map uniquely,
    disjointly and cover the entire invoice. Inheritance additionally requires
    the entire parent to be this invoice and uniform parent/SUN Account.
    """
    plans = []
    values = [money(r['ims_allocation'].get('allocation_amount_numeric')) for r in records]
    signed = money(parent.get('source_signed_amount'))
    net_ok = (bool(values) and signed is not None and all(value is not None for value in values)
              and close_amount(signed + sum(values, Decimal(0)), Decimal(0)))
    blanks = [r for r in records if _blank_account(r['ims_allocation'].get('account'))]
    parent_account = parent.get('account_raw')
    contradictory = not _blank_account(parent_account) and any(not _blank_account(r['ims_allocation'].get('account'))
                        and r['ims_allocation']['account'] != parent_account for r in records)
    for r in blanks:
        diagnostics = r['account_inheritance_diagnostics']
        if _blank_account(parent_account): diagnostics.append('PARENT_ACCOUNT_MISSING')
        if contradictory: diagnostics.append('CONTRADICTORY_LINKED_ACCOUNTS')
        if not net_ok: diagnostics.append('PARENT_ALLOCATION_NET_FAILURE')
        if r['ims_allocation'].get('allocation_position') != 'supplemental_row':
            diagnostics.append('NOT_LINKED_SUPPLEMENTAL_ALLOCATION')
    if len(records) < 2 or not net_ok:
        return plans
    original = {r['ims_allocation_id']: [c for c in r['candidate_combinations'] if c['vendor_agrees']] for r in records}
    anchors = {aid: choices[0] for aid, choices in original.items()
               if len(choices) == 1 and choices[0]['valid_sun_fields']}
    if not anchors:
        for r in blanks: r['account_inheritance_diagnostics'].append('NO_UNIQUE_PRE_INFERENCE_ANCHOR')
        return plans
    effective = {}
    for r in records:
        a = r['ims_allocation']; aid = r['ims_allocation_id']
        if not _blank_account(a.get('account')):
            effective[aid] = original[aid]
        elif (not _blank_account(parent_account) and not contradictory
              and a.get('allocation_position') == 'supplemental_row'
              and a.get('transaction_id') == parent['transaction_id']
              and a.get('source_workbook') == parent.get('source_workbook')
              and a.get('source_sheet') == parent.get('source_sheet')):
            derived, _ = allocation_candidates(parent, dict(a, account=parent_account), population)
            effective[aid] = [c for c in derived if c['vendor_agrees']]
        else:
            effective[aid] = []
    for invoice in invoices:
        if invoice['accounting_period'] != parent['accounting_period']:
            continue
        keys = {row_key(row) for row in invoice['sun_rows']}
        invoice_anchors = [aid for aid, candidate in anchors.items() if set(_candidate_key(candidate)) <= keys]
        if not invoice_anchors:
            continue
        mapping = {}; ambiguous = False
        for r in records:
            aid = r['ims_allocation_id']
            inside = [c for c in effective[aid] if set(_candidate_key(c)) <= keys]
            if len(inside) > 1:
                ambiguous = True; break
            if inside:
                mapping[aid] = inside[0]
        if ambiguous or len(mapping) < 2:
            continue
        selected = [key for c in mapping.values() for key in _candidate_key(c)]
        if len(selected) != len(set(selected)) or set(selected) != keys:
            continue
        ims_total = sum((money(r['ims_allocation']['allocation_amount_numeric']) for r in records
                         if r['ims_allocation_id'] in mapping), Decimal(0))
        if not close_amount(ims_total, money(invoice['total_amount_decimal'])):
            continue
        derived_ids = [r['ims_allocation_id'] for r in blanks if r['ims_allocation_id'] in mapping]
        if derived_ids:
            # Account inference is only allowed for one complete parent invoice,
            # with unique effective-account evidence for every blank child.
            if (len(mapping) != len(records) or contradictory or _blank_account(parent_account)
                    or any(row['account'] != parent_account for row in invoice['sun_rows'])
                    or not close_amount(-signed, money(invoice['total_amount_decimal']))
                    or any(len(effective[aid]) != 1 for aid in derived_ids)):
                continue
        context_ids = [aid for aid in mapping if len(original[aid]) > 1]
        affected = sorted(set(derived_ids + context_ids))
        if not affected:
            continue
        proof_id = parent['transaction_id'] + ':' + invoice['invoice_id']
        evidence = dict(invoice, parent_transaction_id=parent['transaction_id'],
                        parent_source_row=parent['source_row'], anchor_allocation_ids=sorted(invoice_anchors),
                        participating_allocation_ids=sorted(mapping), ims_invoice_amount_sum=str(ims_total),
                        allocation_sun_mapping={aid: candidate['sun_rows'] for aid, candidate in mapping.items()},
                        parent_signed_amount=str(signed), parent_allocation_sum=str(sum(values, Decimal(0))))
        plans.append(dict(proof_id=proof_id, mapping=mapping, affected_ids=affected,
                          derived_ids=derived_ids, context_ids=context_ids, evidence=evidence))
    proposals = defaultdict(list)
    for plan in plans:
        for aid in plan['affected_ids']: proposals[aid].append(plan)
    # Apply no partial proof if a participant has a competing complete proof.
    accepted = [plan for plan in plans if all(len(proposals[aid]) == 1 for aid in plan['affected_ids'])]
    for r in blanks:
        if not any(r['ims_allocation_id'] in plan['derived_ids'] for plan in accepted):
            r['account_inheritance_diagnostics'].append(
                'COMPETING_INVOICE_INTERPRETATIONS' if len(proposals[r['ims_allocation_id']]) > 1
                else 'NO_UNIQUE_COHERENT_CONCUR_INVOICE')
    return accepted


def resolve_invoice_claims(records, plans):
    """Monotone two-pass reuse audit with contextual dependency rollback.

    A failed proof restores original rivals. Its inferred claims stay reserved
    as unresolved evidence, so neither original nor inferred rivals win greedily.
    There are at most len(plans) withdrawals; this is not bounded sum search.
    """
    by_id = {r['ims_allocation_id']: r for r in records}
    affected = {aid: plan for plan in plans for aid in plan['affected_ids']}
    blocked = set()
    while True:
        active = {}; claims = defaultdict(set)
        for aid, r in by_id.items():
            plan = affected.get(aid)
            if plan and plan['proof_id'] not in blocked:
                selected = plan['mapping'][aid]
                active[aid] = [c for c in r['candidate_combinations'] if not c['vendor_agrees']] + [selected]
            else:
                active[aid] = r['candidate_combinations']
            for c in active[aid]:
                if c['vendor_agrees']:
                    for key in _candidate_key(c): claims[key].add(aid)
        for plan in plans:
            if plan['proof_id'] in blocked:
                for aid, candidate in plan['mapping'].items():
                    for key in _candidate_key(candidate): claims[key].add(aid)
        failed = {plan['proof_id'] for plan in plans if any(
            claims[key] - {aid} for aid, candidate in plan['mapping'].items() for key in _candidate_key(candidate))}
        new = failed - blocked
        if not new:
            break
        blocked.update(new)
    for aid, r in by_id.items():
        r['active_candidate_combinations'] = active[aid]
        plan = affected.get(aid)
        if not plan:
            continue
        r['invoice_context_evidence'] = plan['evidence']
        if plan['proof_id'] in blocked:
            r['invoice_context_status'] = 'WITHDRAWN_EVIDENCE_REUSE_CONFLICT'
            r['invoice_context_reuse_conflicts'] = [dict(
                sun_row=dict(zip(('source_file', 'source_sheet', 'source_row'), key)),
                expected_allocation_id=owner, competing_allocation_ids=sorted(claims[key] - {owner}))
                for owner, candidate in plan['mapping'].items() for key in _candidate_key(candidate)
                if claims[key] - {owner}]
            r['reason_codes'].append('SUN_ROW_REUSE_CONFLICT')
            if aid in plan['derived_ids']:
                r['account_inheritance_diagnostics'].append('INVOICE_EVIDENCE_REUSE_CONFLICT')
            continue
        r['invoice_context_status'] = 'RESOLVED'
        r['candidate_resolution_method'] = ('CONTROLLED_PARENT_ACCOUNT_INHERITANCE'
            if aid in plan['derived_ids'] else 'SIBLING_CONCUR_INVOICE_CONTEXT')
        if aid in plan['derived_ids']:
            r['derived_account_from_parent'] = r['matching_account'] = plan['evidence']['sun_rows'][0]['account']
            r['account_derivation'] = dict(method='CONTROLLED_PARENT_ACCOUNT_INHERITANCE',
                original_account=r['ims_allocation'].get('account'),
                derived_account=r['derived_account_from_parent'], parent_transaction_id=r['ims_transaction_id'],
                parent_source_row=plan['evidence']['parent_source_row'], invoice_id=plan['evidence']['invoice_id'])
            r['derived_candidate_combinations'] = [plan['mapping'][aid]]
    return claims


def verify_transactions(ims_rows, sun_rows, allocations):
    """Verify parent payments; allocations remain independent internal controls."""
    from .concur_payments import verify_payments
    return verify_payments(ims_rows, sun_rows, allocations)


def summarize(results):
    summaries = []
    for period in sorted({r['accounting_period'] for r in results}):
        rows = [r for r in results if r['accounting_period'] == period]
        supported = [r for r in rows if r['sun_support_status'] == SUPPORTED]
        summaries.append(dict(accounting_period=period, ims_source_transactions=len(rows),
            sun_eligible_count=sum(r['sun_eligible'] for r in rows),
            sun_excluded_count=sum(not r['sun_eligible'] for r in rows),
            fully_supported_parents=len(supported),
            payment_method_counts=dict(Counter(r['matching_method'] for r in supported)),
            human_review_transactions=sum(r['sun_support_status']==REVIEW for r in rows),
            internal_control_failures=sum(r['sun_eligible'] and r['status']!=VERIFIED and
                r['sun_support_status']==SUPPORTED for r in rows),
            primary_review_reason_counts=dict(Counter(r['reason_code'] for r in rows if r['sun_support_status']==REVIEW)),
            evidence_rows=sum(len(r['matched_sun_rows']) for r in supported)))
    return summaries


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows, fields):
    with Path(path).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)


def export_results(output_dir, results, sun_rows, input_paths):
    """Publish payment-level diagnostics; do not fabricate allocation coverage.

    Historical allocation backup/JE proposals were tied to allocation matching.
    Payment support alone cannot authorize those accounting/workbook changes.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    def jsonl(name, rows):
        (output_dir/name).write_text(''.join(json.dumps(r, ensure_ascii=False, sort_keys=True)+'\n' for r in rows), encoding='utf-8')
    jsonl('verification_results.jsonl', results)
    jsonl('concur_payment_support.jsonl', [dict(ims_transaction_id=r['ims_transaction_id'],
        relationship=r['payment_relationship']) for r in results if r['payment_relationship']])
    jsonl('human_review_required.jsonl', [r for r in results if r['status'] != VERIFIED])
    (output_dir/'verification_summary.json').write_text(json.dumps(summarize(results), indent=2, sort_keys=True)+'\n')
    def fingerprint(path):
        return dict(path=str(path),sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())
    manifest = dict(rules_version=RULES_VERSION, inputs=[fingerprint(p) for p in input_paths],
        outputs=[fingerprint(p) for p in sorted(output_dir.iterdir())],
        precision_tolerance=str(PRECISION_TOLERANCE),
        matching='Exact parent vendor; unique direct Amount; complete residual vendor/Paid-Date group; simultaneous ownership and ambiguity audit',
        target_grain='IMS_PARENT_PAYMENT',
        internal_controls='Separate from payment support; preserved lifecycle and parent/allocation net controls',
        aic_entity_account=AIC_ACCOUNT,
        source_scope='Page1_1 with exact bank code; inspected ConcurSUNNewJuly.xlsx Sheet1 with exact company/bank name and absent or exact code',
        accounting_proposals='Not generated from payment-only evidence')
    (output_dir/'verification_manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ims', type=Path, default=Path('data/processed/aic_ims_all_months_transactions.csv'))
    parser.add_argument('--allocations', type=Path, default=Path('data/processed/aic_ims_all_months_allocations.csv'))
    parser.add_argument('--sun-dir', type=Path, default=Path('data/processed/sun_jnl'))
    parser.add_argument('--output-dir', type=Path, default=Path('data/processed/verification/ims_to_concur_vendor_first'))
    args = parser.parse_args()
    files = sorted(args.sun_dir.glob('sun_jnl_????-??.csv'))
    if not files: raise FileNotFoundError('No canonical SUN files found')
    ims, allocations = read_csv(args.ims), read_csv(args.allocations)
    sun = [r for p in files for r in read_csv(p)]
    missing = {r['accounting_period'] for r in ims}-{r['accounting_period'] for r in sun}
    if missing: raise ValueError(f'Missing SUN periods: {sorted(missing)}')
    results = verify_transactions(ims, sun, allocations)
    export_results(args.output_dir, results, sun, [args.ims, args.allocations, *files])
    print(json.dumps(summarize(results), indent=2))


if __name__ == '__main__':
    main()
