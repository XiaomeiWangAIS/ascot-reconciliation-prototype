"""IMS interpretation contracts with current parent-payment Concur support."""
from copy import deepcopy
import csv
import hashlib
import json
import sys
from pathlib import Path

import pytest

from src.ascot import concur_evidence
from src.ascot import verify_ims_sun as legacy
from src.ascot import verify_ims_transactions as coordinator
from test_concur_evidence import case, parent, allocation, evidence, frozen


@pytest.mark.parametrize('name,status,basis', [
    ('full', 'VERIFIED', 'CONCUR_FULL_SUPPORT'),
    ('none', 'UNRESOLVED', None), ('ambiguous', 'UNRESOLVED', None),
    ('reuse', 'UNRESOLVED', None), ('partial', 'UNRESOLVED', None),
    ('partial_ambiguous', 'UNRESOLVED', None), ('net_failure', 'UNRESOLVED', None),
    ('payment', 'VERIFIED', 'CONCUR_FULL_SUPPORT'), ('outstanding', 'UNRESOLVED', None),
    ('void', 'VERIFIED', 'IMS_INTERNAL_VOID_CONTROL'), ('void_failure', 'UNRESOLVED', None),
    ('blank', 'VERIFIED', 'CONCUR_FULL_SUPPORT'), ('inheritance', 'VERIFIED', 'CONCUR_FULL_SUPPORT')])
def test_population_and_decision(name, status, basis):
    parents, sun, allocations = case(name)
    original = deepcopy((parents, sun, allocations))
    expected = concur_evidence.verify_concur_evidence(parents, sun, allocations)
    batch = coordinator.verify_ims_transactions(parents, sun, allocations)
    assert (parents, sun, allocations) == original
    assert batch['concur'] == expected
    assert len(batch['records']) == len(parents)
    assert [r['ims_transaction_id'] for r in batch['records']] == [p['transaction_id'] for p in parents]
    assert batch['configured_source_ids'] == ['CONCUR']
    for record, attempt in zip(batch['records'], expected['attempts']):
        assert record['overall_verification']['status'] == status
        assert record['overall_verification']['verification_basis'] == basis
        assert record['evidence_attempts'] == {'CONCUR': attempt}
        assert record['routing_complete']
        assert record['review'] == {'status': 'NOT_EVALUATED'}
        assert 'accounting_ready' not in record
        assert record['ims_snapshot_ref']['source_workbook'] == 'ims.xlsx'
        assert len(record['allocation_refs']) == len(expected['detailed_results'][attempt['detailed_result_ref']]['allocations'])
        if basis is None:
            assert record['overall_verification']['blocking_reasons']
        else:
            assert not record['overall_verification']['blocking_reasons']


@pytest.mark.parametrize('status', ['outstanding', 'returned', 'void_reference', 'other_non_date_text'])
def test_explicit_lifecycle_preserved_not_missing_or_accounting_error(status):
    source = parent(cleared_status=status, cleared_dates='', date_cleared_raw=status)
    result = coordinator.verify_ims_transactions([source], [evidence()], [allocation()])
    record, = result['records']
    assert record['lifecycle']['cleared_status'] == status
    assert record['lifecycle']['deferred_or_excluded']
    assert record['overall_verification']['status'] == 'UNRESOLVED'
    assert record['evidence_attempts']['CONCUR']['support_status'] == 'NOT_APPLICABLE'
    assert not record['evidence_attempts']['CONCUR']['attempted']
    assert record['routing_complete']  # Current sole route considered, not actually searched.


def test_void_internal_only_no_new_allocation_obligation_or_external_claim():
    parents = [parent(cleared_status='same_month_void'), parent('P2', '100', cleared_status='same_month_void')]
    result = coordinator.verify_ims_transactions(parents, [evidence()], [])
    for record in result['records']:
        assert record['overall_verification']['verification_basis'] == 'IMS_INTERNAL_VOID_CONTROL'
        assert not record['overall_verification']['relationship_refs']
        assert not record['evidence_attempts']['CONCUR']['evidence_refs']
        assert not record['evidence_attempts']['CONCUR']['relationship_refs']
        assert not record['evidence_attempts']['CONCUR']['attempted']
        assert not record['lifecycle']['deferred_or_excluded']
        controls = {c['control_id']: c for c in record['internal_controls']}
        assert controls['IMS_VOID_OR_CLEARING_CONTROL']['status'] == 'PASSED'
        assert controls['PARENT_ALLOCATION_NET_ZERO']['status'] == 'NOT_APPLICABLE'
        assert controls['LINKED_ALLOCATION_COMPLETENESS']['status'] == 'NOT_APPLICABLE'


def test_full_concur_support_cannot_repair_internal_control_failure(monkeypatch):
    result = concur_evidence.verify_concur_evidence(*case('full'))
    attempt = result['attempts'][0]
    detail = result['detailed_results'][attempt['detailed_result_ref']]
    detail['ims_internal_control'] = dict(status='FAILED', reason_code='SYNTHETIC_INTERNAL_CONTROL_FAILURE')
    monkeypatch.setattr(concur_evidence, 'verify_concur_evidence', lambda *args: result)
    batch = coordinator.verify_ims_transactions(*case('full'))
    record, = batch['records']
    assert record['evidence_attempts']['CONCUR']['support_status'] == 'SUPPORTED'
    assert record['overall_verification']['status'] == 'UNRESOLVED'
    assert 'SYNTHETIC_INTERNAL_CONTROL_FAILURE' in record['overall_verification']['blocking_reasons']
    assert 'NO_FULL_SUPPORT_FROM_CONFIGURED_SOURCES' not in record['overall_verification']['blocking_reasons']
    assert not record['overall_verification']['relationship_refs']


def test_missing_allocations_and_parent_net_failure_remain_blockers():
    result = coordinator.verify_ims_transactions([parent()], [evidence()], [])
    record, = result['records']
    assert record['overall_verification']['status'] == 'UNRESOLVED'
    assert 'MISSING_OR_INVALID_LINKED_ALLOCATION_AMOUNTS' in record['overall_verification']['blocking_reasons']
    record, = coordinator.verify_ims_transactions(*case('net_failure'))['records']
    assert 'INTERNAL_ALLOCATION_NET_FAILURE' in record['overall_verification']['blocking_reasons']
    assert record['evidence_attempts']['CONCUR']['coverage'] == 'NONE'


@pytest.mark.parametrize('source_status,execution', [('NOT_RUN', 'NOT_RUN'), ('ERROR', 'ERROR')])
def test_unconsidered_current_route_never_complete_or_verified(monkeypatch, source_status, execution):
    # Synthetic facade output, not an implemented new source or an error-swallowing policy.
    result = concur_evidence.verify_concur_evidence(*case('none'))
    result['attempts'][0].update(attempted=False, applicable=True, support_status=source_status,
        execution_status=execution, coverage='NONE', reason_codes=['SOURCE_UNAVAILABLE'])
    monkeypatch.setattr(concur_evidence, 'verify_concur_evidence', lambda *args: result)
    record, = coordinator.verify_ims_transactions(*case('none'))['records']
    assert not record['routing_complete']
    assert record['overall_verification']['status'] == 'UNRESOLVED'
    assert 'CONFIGURED_EVIDENCE_ROUTE_INCOMPLETE' in record['overall_verification']['blocking_reasons']
    assert set(record['evidence_attempts']) == {'CONCUR'}


def test_population_assertion_rejects_facade_omission(monkeypatch):
    result = concur_evidence.verify_concur_evidence(*case('full'))
    result['attempts'] = []
    monkeypatch.setattr(concur_evidence, 'verify_concur_evidence', lambda *args: result)
    with pytest.raises(AssertionError, match='population conservation'):
        coordinator.verify_ims_transactions(*case('full'))


def test_canonical_parent_boundary_and_missing_source_errors():
    with pytest.raises(ValueError, match='canonical IMS parent'):
        coordinator.verify_ims_transactions([parent(row_kind='balance_forward')], [], [])
    with pytest.raises(ValueError, match='canonical IMS parent'):
        coordinator.verify_ims_transactions([parent(row_kind='allocation_or_supplemental')], [], [])
    with pytest.raises(TypeError, match='unavailable'):
        coordinator.verify_ims_transactions([parent()], None, [allocation()])


def test_serialization_snapshot_identity_and_empty_population(tmp_path):
    result = coordinator.verify_ims_transactions(*case('inheritance'))
    assert json.loads(json.dumps(result)) == result
    assert result == coordinator.verify_ims_transactions(*case('inheritance'))
    old_run = result['run_id']
    parents, sun, allocations = case('inheritance')
    sun[0]['line_description'] = 'Different provenance'
    assert coordinator.verify_ims_transactions(parents, sun, allocations)['run_id'] != old_run
    assert coordinator.verify_ims_transactions(*case('full'), run_id='custom-run')['records'][0]['run_id'] == 'custom-run'
    with pytest.raises(ValueError, match='run_id'):
        coordinator.verify_ims_transactions(*case('full'), run_id='')
    empty = coordinator.verify_ims_transactions([], [], [])
    assert not empty['records']
    assert coordinator.summarize_ims_records(empty['records'])['totals']['total_ims_parents'] == 0
    out = tmp_path/'ims'
    coordinator.export_ims_results(out, result)
    names = {p.name for p in out.iterdir()}
    assert names == {'ims_verification_records.jsonl', 'ims_verification_summary.json',
        'ims_verification_manifest.json', 'concur_attempt_details.jsonl', 'concur_support_relationships.jsonl'}
    details = {r['detailed_result_ref']: r['result'] for r in map(json.loads, (out/'concur_attempt_details.jsonl').read_text().splitlines())}
    relationships = {r['relationship_ref']: r['relationship'] for r in map(json.loads, (out/'concur_support_relationships.jsonl').read_text().splitlines())}
    for record in result['records']:
        attempt = record['evidence_attempts']['CONCUR']
        assert details[attempt['detailed_result_ref']] == result['concur']['detailed_results'][attempt['detailed_result_ref']]
        assert all(r in relationships for r in attempt['relationship_refs'])
    for item in json.loads((out/'ims_verification_manifest.json').read_text())['outputs']:
        assert hashlib.sha256(Path(item['path']).read_bytes()).hexdigest() == item['sha256']
    with pytest.raises(FileExistsError):
        coordinator.export_ims_results(out, result)


def test_cli_reads_canonical_bom_csv_and_only_writes_new_outputs(tmp_path, monkeypatch):
    parents, sun, allocations = case('full')
    pp, aa = tmp_path/'parents.csv', tmp_path/'allocations.csv'
    folder = tmp_path/'sun'
    folder.mkdir()
    ss = folder/'sun_jnl_2026-07.csv'
    for path, rows in ((pp, parents), (aa, allocations), (ss, sun)):
        with path.open('w', newline='', encoding='utf-8-sig') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    out = tmp_path/'new-ims-run'
    monkeypatch.setattr(sys, 'argv', ['verify_ims_transactions', '--ims', str(pp),
        '--allocations', str(aa), '--sun-dir', str(folder), '--output-dir', str(out)])
    coordinator.main()
    record, = map(json.loads, (out/'ims_verification_records.jsonl').read_text().splitlines())
    assert record['ims_transaction_id'] == 'P'
    assert record['overall_verification']['status'] == 'VERIFIED'
    assert not (out/'verification_results.jsonl').exists()
    with pytest.raises(FileExistsError):
        coordinator.main()


def test_full_population_conservation_and_current_coordinator_consistency():
    pp=Path('data/processed/aic_ims_all_months_transactions.csv')
    aa=Path('data/processed/aic_ims_all_months_allocations.csv')
    files=sorted(Path('data/processed/sun_jnl').glob('sun_jnl_????-??.csv'))
    if not pp.exists() or not aa.exists() or len(files)!=7:
        pytest.skip('Local canonical population required')
    parents,allocations=legacy.read_csv(pp),legacy.read_csv(aa)
    sun=[r for path in files for r in legacy.read_csv(path)]
    result=coordinator.verify_ims_transactions(parents,sun,allocations)
    expected=concur_evidence.verify_concur_evidence(parents,sun,allocations)
    assert result['concur']==expected
    assert len(result['records'])==len(parents)==1099
    totals=coordinator.summarize_ims_records(result['records'])['totals']
    assert totals['concur_applicable']==totals['concur_searched']==731
    assert totals['internal_only_verified']==38
    assert totals['overall_verified']+totals['overall_unresolved']==1099
    assert totals['lifecycle_deferred_or_excluded']==330
    assert totals['routing_complete_parents']==1099
    claims={}
    for relation in expected['relationships'].values():
        assert relation['target_grain']=='IMS_PARENT_PAYMENT'
        for ref in relation['evidence_refs']:
            key=legacy.row_key(ref)
            assert key not in claims
            claims[key]=relation['ims_transaction_id']
