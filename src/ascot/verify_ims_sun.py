"""Conservative AIC IMS verification using locked canonical IMS and SUN inputs.

Run: python -m src.ascot.verify_ims_sun
Allocation accounting evidence precedes identity triangulation.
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
RULES_VERSION = '6'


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


def ims_preverification(ims_rows):
    """Run IMS-only controls before candidate generation; exact void netting."""
    controls, groups = {}, defaultdict(list)
    for row in ims_rows:
        tid = row['transaction_id']
        if row.get('cleared_status') == 'same_month_void':
            signed = money(row.get('source_signed_amount'))
            key = (row['accounting_period'], abs(signed) if signed is not None else tid)
            groups[key].append(row)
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
    return sorted((r for r in rows if tuple(r.get(k) for k in
                   ('company', 'bank_account_name', 'bank_account_code')) == AIC_ACCOUNT
                   and r.get('source_sheet') == 'Page1_1'), key=row_key)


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
    for rows in groups.values():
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


def verify_transactions(ims_rows, sun_rows, allocations):
    """Canonical allocations are required: never reconstruct them from Credit."""
    parents = {r['transaction_id']: r for r in ims_rows}
    if len(parents) != len(ims_rows) or any(not tid for tid in parents):
        raise ValueError('IMS transaction identifiers must be unique and nonempty')
    if len({row_key(r) for r in sun_rows}) != len(sun_rows):
        raise ValueError('SUN source provenance must be unique')
    aids = [r['allocation_id'] for r in allocations]
    if len(set(aids)) != len(aids) or any(not a for a in aids):
        raise ValueError('IMS allocation identifiers must be unique and nonempty')
    if any(r['transaction_id'] not in parents for r in allocations):
        raise ValueError('Orphan IMS allocation')
    if any(r['accounting_period'] != parents[r['transaction_id']]['accounting_period'] for r in allocations):
        raise ValueError('Allocation accounting period disagrees with parent')
    controls, _ = ims_preverification(ims_rows)
    population = aic_population(sun_rows)
    linked = defaultdict(list)
    claims = defaultdict(set)
    by_aid = {}
    for a in sorted(allocations, key=lambda r: r['allocation_id']):
        p = parents[a['transaction_id']]
        eligible = bool(clearing_dates(p))
        r = dict(ims_allocation_id=a['allocation_id'], ims_transaction_id=p['transaction_id'],
                 accounting_period=p['accounting_period'], ims_allocation=a.copy(),
                 sun_support_status=REVIEW if eligible else NOT_APPLICABLE, reason_codes=[],
                 candidate_combinations=[], matched_sun_rows=[], evidence_reuse_conflicts=[], search_complete=True)
        linked[p['transaction_id']].append(r)
        by_aid[a['allocation_id']] = r
        if not eligible:
            continue
        candidates, reason = allocation_candidates(p, a, population)
        r['candidate_combinations'] = candidates
        # Vendor-inconsistent rows cannot represent this invoice. Payment and
        # validity conflicts remain competing claims pending policy confirmation.
        plausible = [c for c in candidates if c['vendor_agrees']]
        for c in plausible:
            for ref in c['sun_rows']:
                claims[row_key(ref)].add(a['allocation_id'])
        if not candidates:
            r['reason_codes'] = [reason]
        elif not plausible:
            r['reason_codes'] = ['VENDOR_INCONSISTENCY']
        elif len(plausible) > 1:
            r['reason_codes'] = ['MULTIPLE_PLAUSIBLE_MATCHES']
        elif not plausible[0]['valid_sun_fields']:
            r['reason_codes'] = ['INVALID_SUN_EVIDENCE']
        elif not plausible[0]['payment_agrees']:
            r['reason_codes'] = ['PAYMENT_TYPE_CONFLICT']
        else:
            r.update(sun_support_status=SUPPORTED, matched_sun_rows=[dict(ref,
                     ims_transaction_id=p['transaction_id'], ims_allocation_id=a['allocation_id'])
                     for ref in plausible[0]['sun_rows']],
                     matching_method=plausible[0]['method'])
    # Second pass includes all plausible claims, including unresolved claims.
    for key, owners in sorted(claims.items()):
        if len(owners) < 2:
            continue
        for aid in sorted(owners):
            r = by_aid[aid]
            r['evidence_reuse_conflicts'].append(dict(sun_row=dict(zip(
                ('source_file', 'source_sheet', 'source_row'), key)),
                competing_allocation_ids=sorted(owners-{aid})))
            r['reason_codes'].append('SUN_ROW_REUSE_CONFLICT')
            r.update(sun_support_status=REVIEW, matched_sun_rows=[])
    results = []
    for p in ims_rows:
        tid = p['transaction_id']; eligible = bool(clearing_dates(p)); lines = linked[tid]
        values = [money(r['ims_allocation'].get('allocation_amount_numeric')) for r in lines]
        signed = money(p.get('source_signed_amount'))
        total = sum(values, Decimal(0)) if values and all(v is not None for v in values) else None
        net = signed+total if signed is not None and total is not None else None
        net_ok = net is not None and abs(net) <= PRECISION_TOLERANCE
        reasons = sorted({c for r in lines for c in r['reason_codes']}) if eligible else []
        if eligible:
            if not lines: reasons.append('MISSING_IMS_ALLOCATIONS')
            if not net_ok: reasons.append('INTERNAL_ALLOCATION_NET_FAILURE')
            if any(r['sun_support_status'] == SUPPORTED for r in lines) and any(r['sun_support_status'] != SUPPORTED for r in lines):
                reasons.append('PARTIAL_ALLOCATION_SUPPORT')
        status = (SUPPORTED if lines and net_ok and all(r['sun_support_status'] == SUPPORTED for r in lines)
                  else REVIEW) if eligible else NOT_APPLICABLE
        exclusion = None if eligible else ('SAME_MONTH_VOID_INTERNAL_CONTROL_ONLY' if p.get('cleared_status') == 'same_month_void' else 'DATE_CLEARED_MISSING_OR_INVALID')
        results.append(dict(rules_version=RULES_VERSION, ims_transaction_id=tid, accounting_period=p['accounting_period'],
                            ims_source=p.copy(), ims_internal_control=controls[tid], allocations=lines,
                            sun_eligible=eligible, sun_evidence_attempted=eligible, sun_exclusion_reason=exclusion,
                            sun_support_status=status, sun_verification_status=status,
                            status=VERIFIED if status == SUPPORTED else REVIEW,
                            reason_codes=sorted(set(reasons)), reason_code=next(iter(sorted(set(reasons))), exclusion),
                            allocation_total=str(total) if total is not None else None,
                            allocation_net=str(net) if net is not None else None, allocation_net_passed=net_ok,
                            matched_sun_rows=[ref for r in lines for ref in r['matched_sun_rows']] if status == SUPPORTED else []))
    return results


def summarize(results):
    summaries = []
    for period in sorted({r['accounting_period'] for r in results}):
        rows = [r for r in results if r['accounting_period'] == period]
        lines = [a for r in rows for a in r['allocations']]
        supported = [r for r in rows if r['sun_support_status'] == SUPPORTED]
        reviews = [r for r in rows if r['sun_support_status'] == REVIEW]
        summaries.append(dict(accounting_period=period, ims_source_transactions=len(rows),
                              sun_eligible_count=sum(r['sun_eligible'] for r in rows),
                              sun_excluded_count=sum(not r['sun_eligible'] for r in rows),
                              fully_supported_parents=len(supported), supported_allocation_lines=sum(a['sun_support_status'] == SUPPORTED for a in lines),
                              supported_allocations_in_fully_supported_parents=sum(len(r['allocations']) for r in supported),
                              human_review_transactions=len(reviews),
                              primary_review_reason_counts=dict(Counter(r['reason_code'] for r in reviews)),
                              all_review_reason_counts=dict(Counter(c for r in reviews for c in r['reason_codes'])),
                              proposed_backup_updates=sum(len(r['allocations']) for r in supported),
                              je_backup_sun_rows=sum(len(r['matched_sun_rows']) for r in supported)))
    return summaries


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows, fields):
    with Path(path).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)


def export_results(output_dir, results, sun_rows, input_paths):
    output_dir = Path(output_dir); output_dir.mkdir(parents=True, exist_ok=True)
    def jsonl(name, rows):
        (output_dir/name).write_text(''.join(json.dumps(r, ensure_ascii=False, sort_keys=True)+'\n' for r in rows), encoding='utf-8')
    jsonl('verification_results.jsonl', results)
    jsonl('allocation_sun_support.jsonl', [a for r in results for a in r['allocations']])
    jsonl('human_review_required.jsonl', [r for r in results if r['sun_support_status'] == REVIEW])
    (output_dir/'verification_summary.json').write_text(json.dumps(summarize(results), indent=2, sort_keys=True)+'\n', encoding='utf-8')
    updates, backup = [], []
    lookup = {row_key(r): r for r in sun_rows}
    for p in sorted(results, key=lambda r: r['ims_transaction_id']):
        if p['sun_support_status'] != SUPPORTED: continue
        for r in p['allocations']:
            a = r['ims_allocation']
            updates.append(dict(accounting_period=p['accounting_period'], ims_transaction_id=p['ims_transaction_id'],
                                ims_allocation_id=a['allocation_id'], source_workbook=a['source_workbook'],
                                source_sheet=a['source_sheet'], source_row=a['source_row'], current_backup=a.get('backup', ''),
                                proposed_backup='Concur report', sun_support_status=SUPPORTED))
            for ref in r['matched_sun_rows']:
                row = dict(lookup[row_key(ref)])
                row.update(ims_transaction_id=p['ims_transaction_id'], ims_allocation_id=a['allocation_id'],
                           ims_source_row=a['source_row'], matched_amount=a['allocation_amount_numeric'],
                           ims_account=a['account'], ims_cost_center=a['cost_center'], matching_method=r['matching_method'],
                           matching_evidence=json.dumps(r['candidate_combinations'], sort_keys=True))
                backup.append(row)
    update_fields=['accounting_period','ims_transaction_id','ims_allocation_id','source_workbook','source_sheet','source_row','current_backup','proposed_backup','sun_support_status']
    backup_fields=sorted({k for r in sun_rows for k in r})+['ims_transaction_id','ims_allocation_id','ims_source_row','matched_amount','ims_account','ims_cost_center','matching_method','matching_evidence']
    write_csv(output_dir/'aic_ims_backup_updates.csv', updates, update_fields)
    write_csv(output_dir/'matched_sun_je_backup.csv', backup, backup_fields)
    def fingerprint(p):
        return dict(path=str(p), sha256=hashlib.sha256(Path(p).read_bytes()).hexdigest())
    names=['verification_results.jsonl','allocation_sun_support.jsonl','human_review_required.jsonl','verification_summary.json','aic_ims_backup_updates.csv','matched_sun_je_backup.csv']
    manifest=dict(rules_version=RULES_VERSION, inputs=[fingerprint(p) for p in input_paths],
                  source_provenance=dict(
                      ims_workbooks=sorted({r['ims_source'].get('source_workbook', '') for r in results}),
                      sun_source_files=sorted({r['source_file'] for r in sun_rows}),
                      accounting_periods=sorted({r['accounting_period'] for r in results})),
                  outputs=[fingerprint(output_dir/n) for n in names], precision_tolerance=str(PRECISION_TOLERANCE),
                  aic_entity_account=AIC_ACCOUNT, source_sheet='Page1_1',
                  sun_semantics='Concur-derived supporting evidence with known extraction errors; not absolute accounting truth',
                  eligibility='Unchanged clearing_dates: actual cleared/multiple_cleared_dates only',
                  matching='Allocation Amount + Account + Cost Center; exact normalized vendor triangulation; whole explicit invoice groups only; no subsets or ordering tie-breaks; two-pass reuse',
                  payment_type_policy='ENFORCED; DIAGNOSTIC / PENDING ASCOT CONFIRMATION',
                  final_control='Signed parent source amount + all linked allocation Amounts = 0 within precision tolerance',
                  workbook_updates='Proposals only; JE insertion manual/pending')
    (output_dir/'verification_manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ims', type=Path, default=Path('data/processed/aic_ims_all_months_transactions.csv'))
    parser.add_argument('--allocations', type=Path, default=Path('data/processed/aic_ims_all_months_allocations.csv'))
    parser.add_argument('--sun-dir', type=Path, default=Path('data/processed/sun_jnl'))
    parser.add_argument('--output-dir', type=Path, default=Path('data/processed/verification/ims_to_sun_v6'))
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
