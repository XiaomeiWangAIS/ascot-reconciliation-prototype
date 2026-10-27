"""Thin IMS-centered interpretation of Concur parent-payment results.

Concur is the sole configured external route. No final review queue or accounting
readiness is inferred. Internal results are read from the existing detailed run;
no matching, eligibility, void or net-zero algorithm is reimplemented here.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path

from . import concur_evidence
from .verification_records import IMS_SCHEMA_VERSION, IMSVerificationRecord

POLICY_VERSION = 'IMS_CONCUR_ONLY_2.0'
CONFIGURED_SOURCE_IDS = ('CONCUR',)
PARENT_KINDS = frozenset(('source_transaction', 'source_transaction_inherited_metadata', 'void_transaction'))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def _control(control_id, applicable, passed, reasons=(), **details):
    return dict(control_id=control_id, applicable=applicable,
        status=('PASSED' if passed else 'FAILED') if applicable else 'NOT_APPLICABLE',
        reason_codes=sorted(reasons), details=details)


def _internal_controls(detail, is_void):
    """Project pre-existing IMS controls, without changing their arithmetic."""
    original = detail['ims_internal_control']
    lines = detail['allocations']
    complete = bool(lines) and detail['allocation_total'] is not None
    return [
        _control('CANONICAL_PARENT_ALLOCATION_LINKAGE', True, True,
            basis='Validated by completed canonical parent batch; original identifiers and periods retained'),
        _control('IMS_VOID_OR_CLEARING_CONTROL', original['status'] != 'NOT_APPLICABLE',
            original['status'] == 'PASSED',
            [original['reason_code']] if original.get('reason_code') else [],
            legacy_control=deepcopy(original)),
        _control('LINKED_ALLOCATION_COMPLETENESS', not is_void, complete,
            [] if complete or is_void else ['MISSING_OR_INVALID_LINKED_ALLOCATION_AMOUNTS'],
            allocation_count=len(lines), allocation_total=detail['allocation_total']),
        _control('PARENT_ALLOCATION_NET_ZERO', not is_void, detail['allocation_net_passed'],
            [] if detail['allocation_net_passed'] or is_void else ['INTERNAL_ALLOCATION_NET_FAILURE'],
            allocation_net=detail['allocation_net'], legacy_net_passed=detail['allocation_net_passed']),
    ]


def _route_considered(attempt):
    if not attempt['applicable']:
        return (not attempt['attempted'] and attempt['support_status'] == 'NOT_APPLICABLE'
                and attempt['execution_status'] == 'SKIPPED')
    return (attempt['attempted'] and attempt['execution_status'] == 'COMPLETED'
            and attempt['support_status'] in ('SUPPORTED', 'NOT_SUPPORTED', 'AMBIGUOUS'))


def verify_ims_transactions(ims_rows, sun_rows, allocations, *, run_id=None):
    """Return one IMS record per canonical parent, plus complete Concur detail.

    Invalid/missing inputs raise before publication, as at the facade boundary.
    No unavailable source is silently reported as searched or unsupported.
    """
    if any(p.get('row_kind') not in PARENT_KINDS for p in ims_rows):
        raise ValueError('Expected canonical IMS parent transactions, not supplemental/control/balance rows')
    # One full-population call preserves Concur's population-wide claim audit.
    concur = concur_evidence.verify_concur_evidence(ims_rows, sun_rows, allocations)
    expected_ids = [p['transaction_id'] for p in ims_rows]
    attempts = concur['attempts']
    assert len(attempts) == len(expected_ids), 'IMS population conservation: missing/extra source attempts'
    assert [a['ims_transaction_id'] for a in attempts] == expected_ids, 'IMS population conservation: source identities/order differ'
    assert len(set(expected_ids)) == len(expected_ids), 'IMS population conservation: duplicate parent IDs'
    snapshot = 'IMS:canonical:' + _digest(dict(
        parents=sorted(ims_rows, key=lambda p: p['transaction_id']),
        allocations=sorted(allocations, key=lambda a: a['allocation_id'])))
    evidence_snapshot = 'CONCUR:canonical:' + _digest(sorted(sun_rows,
        key=lambda r: (r['source_file'], r['source_sheet'], str(r['source_row']))))
    run_id = run_id if run_id is not None else 'IMS:run:' + _digest(dict(
        ims_snapshot=snapshot, evidence_snapshot=evidence_snapshot, policy=POLICY_VERSION,
        source_rules=sorted({a['source_rules_version'] for a in attempts})))
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError('run_id must be a nonempty string')
    records = []
    for source, attempt in zip(ims_rows, attempts):
        assert attempt['source_id'] == 'CONCUR', 'Only the Concur route is configured'
        detail = concur['detailed_results'][attempt['detailed_result_ref']]
        assert detail['ims_transaction_id'] == source['transaction_id'], 'Detailed parent identity differs'
        is_void = source['cleared_status'] == 'same_month_void'
        controls = _internal_controls(detail, is_void)
        failed = [c for c in controls if c['applicable'] and c['status'] != 'PASSED']
        blockers = {reason for c in failed for reason in c['reason_codes']}
        blockers.update('IMS_CONTROL_FAILED:' + c['control_id'] for c in failed)
        routing_complete = _route_considered(attempt)
        basis = None
        if not failed and is_void and detail['ims_internal_control']['status'] == 'PASSED':
            basis = 'IMS_INTERNAL_VOID_CONTROL'
        elif (not failed and not is_void and routing_complete
                and attempt['support_status'] == 'SUPPORTED' and attempt['coverage'] == 'FULL'):
            basis = 'CONCUR_FULL_SUPPORT'
        if basis is None:
            blockers.update(attempt['reason_codes'])
            if not is_void and not (attempt['support_status'] == 'SUPPORTED' and attempt['coverage'] == 'FULL'):
                blockers.add('NO_FULL_SUPPORT_FROM_CONFIGURED_SOURCES')
            if not routing_complete:
                blockers.add('CONFIGURED_EVIDENCE_ROUTE_INCOMPLETE')
        refs = [dict(ims_allocation_id=a['ims_allocation_id'], source_workbook=a['ims_allocation']['source_workbook'],
            source_sheet=a['ims_allocation']['source_sheet'], source_row=str(a['ims_allocation']['source_row']))
            for a in detail['allocations']]
        records.append(IMSVerificationRecord(schema_version=IMS_SCHEMA_VERSION, run_id=run_id,
            accounting_period=source['accounting_period'], ims_transaction_id=source['transaction_id'],
            ims_snapshot_ref=dict(snapshot_id=snapshot, source_workbook=source['source_workbook'],
                source_sheet=source['source_sheet'], source_row=str(source['source_row'])),
            allocation_refs=refs,
            lifecycle=dict(cleared_status=source['cleared_status'], date_cleared_raw=source.get('date_cleared_raw'),
                cleared_dates=source.get('cleared_dates'), transaction_datetime=source.get('transaction_datetime'),
                internal_only=is_void, deferred_or_excluded=not attempt['applicable'] and not is_void,
                concur_exclusion_reason=detail['sun_exclusion_reason']),
            internal_controls=controls, evidence_attempts={'CONCUR': deepcopy(attempt)},
            overall_verification=dict(policy_version=POLICY_VERSION, status='VERIFIED' if basis else 'UNRESOLVED',
                verification_basis=basis, blocking_reasons=sorted(blockers),
                relationship_refs=list(attempt['relationship_refs']) if basis == 'CONCUR_FULL_SUPPORT' else []),
            routing_complete=routing_complete, review={'status': 'NOT_EVALUATED'}))
    assert len(records) == len(ims_rows), 'IMS population conservation: overall count differs'
    assert [r['ims_transaction_id'] for r in records] == expected_ids, 'IMS population conservation: overall identities differ'
    return dict(records=records, concur=concur, ims_snapshot_id=snapshot,
        concur_snapshot_id=evidence_snapshot, run_id=run_id, configured_source_ids=list(CONFIGURED_SOURCE_IDS))


def summarize_ims_records(records):
    def counts(rows):
        return dict(total_ims_parents=len(rows),
            internal_only_verified=sum(r['overall_verification']['verification_basis'] == 'IMS_INTERNAL_VOID_CONTROL' for r in rows),
            concur_applicable=sum(r['evidence_attempts']['CONCUR']['applicable'] for r in rows),
            concur_searched=sum(r['evidence_attempts']['CONCUR']['attempted'] for r in rows),
            concur_supported=sum(r['evidence_attempts']['CONCUR']['support_status'] == 'SUPPORTED' for r in rows),
            overall_verified=sum(r['overall_verification']['status'] == 'VERIFIED' for r in rows),
            overall_unresolved=sum(r['overall_verification']['status'] == 'UNRESOLVED' for r in rows),
            lifecycle_deferred_or_excluded=sum(r['lifecycle']['deferred_or_excluded'] for r in rows),
            routing_complete_parents=sum(r['routing_complete'] for r in rows))
    monthly = defaultdict(list)
    for r in records:
        monthly[r['accounting_period']].append(r)
    return dict(schema_version=IMS_SCHEMA_VERSION, policy_version=POLICY_VERSION,
        configured_source_ids=list(CONFIGURED_SOURCE_IDS), totals=counts(records),
        monthly=[dict(accounting_period=period, **counts(monthly[period])) for period in sorted(monthly)])


def export_ims_results(output_dir, result, input_paths=()):
    """Write new IMS artifacts and resolvable detail/relationship sidecars only."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=False)
    def jsonl(name, rows):
        (out/name).write_text(''.join(json.dumps(r, sort_keys=True, ensure_ascii=False, allow_nan=False)+'\n'
            for r in rows), encoding='utf-8')
    jsonl('ims_verification_records.jsonl', result['records'])
    (out/'ims_verification_summary.json').write_text(json.dumps(summarize_ims_records(result['records']), indent=2, sort_keys=True)+'\n')
    jsonl('concur_attempt_details.jsonl', [dict(detailed_result_ref=ref, result=value)
        for ref, value in sorted(result['concur']['detailed_results'].items())])
    jsonl('concur_support_relationships.jsonl', [dict(relationship_ref=ref, relationship=value)
        for ref, value in sorted(result['concur']['relationships'].items())])
    def fingerprint(path):
        path = Path(path)
        return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest = dict(schema_version=IMS_SCHEMA_VERSION, policy_version=POLICY_VERSION,
        run_id=result['run_id'], ims_snapshot_id=result['ims_snapshot_id'], concur_snapshot_id=result['concur_snapshot_id'],
        configured_source_ids=result['configured_source_ids'], inputs=[fingerprint(p) for p in input_paths],
        outputs=[fingerprint(p) for p in sorted(out.iterdir())],
        review_policy='Not evaluated; no final human-review queue',
        semantics='Payment verification only; unresolved is not an accounting error or final human review')
    (out/'ims_verification_manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ims', type=Path, default=Path('data/processed/aic_ims_all_months_transactions.csv'))
    parser.add_argument('--allocations', type=Path, default=Path('data/processed/aic_ims_all_months_allocations.csv'))
    parser.add_argument('--sun-dir', type=Path, default=Path('data/processed/sun_jnl'))
    parser.add_argument('--output-dir', type=Path, default=Path('data/processed/verification/ims_transactions_step2'))
    args = parser.parse_args()
    if args.output_dir.exists():
        raise FileExistsError(f'Refusing to overwrite IMS output directory: {args.output_dir}')
    def read(path):
        with Path(path).open(newline='', encoding='utf-8-sig') as stream:
            return list(csv.DictReader(stream))
    parents, allocations = read(args.ims), read(args.allocations)
    files = sorted(args.sun_dir.glob('sun_jnl_????-??.csv'))
    if not files:
        raise FileNotFoundError('No canonical Concur/SUN files available; no run published')
    sun = [r for p in files for r in read(p)]
    missing = {p['accounting_period'] for p in parents} - {r['accounting_period'] for r in sun}
    if missing:
        raise ValueError(f'Missing canonical Concur periods; no run published: {sorted(missing)}')
    result = verify_ims_transactions(parents, sun, allocations)
    code = [Path(__file__), Path(concur_evidence.__file__), Path(__file__).with_name('verification_records.py'),
        Path(__file__).with_name('verify_ims_sun.py')]
    export_ims_results(args.output_dir, result, [args.ims, args.allocations, *files, *code])
    print(json.dumps(summarize_ims_records(result['records']), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
