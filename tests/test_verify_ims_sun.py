from copy import deepcopy
from pathlib import Path
from decimal import Decimal
import hashlib
import json
import pytest
from src.ascot.verify_ims_sun import (
    REVIEW, SUPPORTED, NOT_APPLICABLE, PRECISION_TOLERANCE, verify_transactions,
    summarize, read_csv, row_key, export_results, ims_preverification)


def ims(tid='I1', amount='-100', **changes):
    row = dict(transaction_id=tid, accounting_period='2026-07', source_workbook='ims.xlsx',
               source_sheet='AIC IMS', source_row='3', source_signed_amount=amount,
               transaction_datetime='2026-07-01', source_description='Vendor, Inc.',
               cleared_status='cleared', cleared_dates='2026/07/03', date_cleared_raw='2026/07/03',
               payment_type='ACH', check_or_ref='', account_raw='100', cost_center_raw='FINU')
    return dict(row, **changes)


def sun(row='6', amount='100', **changes):
    record = dict(source_file='sun.xlsx', source_sheet='Page1_1', source_row=row,
                  accounting_period='2026-07', amount=amount, description='Vendor Inc',
                  paid_date='2026-07-02', company='AIC', bank_account_name='AIC Disbursements (2693)',
                  bank_account_code='13012085', currency='USD', debit_credit='D',
                  payment_type_raw='ACH', transaction_reference='invoice-1',
                  account_code='100', cost_center='FINU', line_description='Invoice allocation')
    return dict(record, **changes)


def allocation(aid='A1', tid='I1', amount='100', **changes):
    return dict(dict(allocation_id=aid, transaction_id=tid, accounting_period='2026-07',
                     source_workbook='ims.xlsx', source_sheet='AIC IMS', source_row='3',
                     allocation_amount_numeric=amount, account='100', cost_center='FINU',
                     allocation_description='Vendor Inc', backup='', allocation_link_basis='same_source_row'), **changes)


def run(parents=None, evidence=None, lines=None):
    return verify_transactions(parents if parents is not None else [ims()],
                               evidence if evidence is not None else [sun()],
                               lines if lines is not None else [allocation()])


def test_exact_allocation_non_equal_dates_and_precision():
    r, = run([ims(amount='-99.99999997')])
    assert r['sun_support_status'] == SUPPORTED
    assert r['allocation_net_passed']
    assert r['allocations'][0]['matching_method'] == 'EXACT_ALLOCATION'
    assert r['matched_sun_rows'] == [dict(source_file='sun.xlsx', source_sheet='Page1_1', source_row='6', ims_transaction_id='I1', ims_allocation_id='A1')]


def test_supplemental_allocations_use_amount_not_blank_credit(tmp_path):
    lines = [allocation(amount='60'), allocation('A2', amount='40', source_row='4',
                                               allocation_position='supplemental_row', source_credit='')]
    r, = run(lines=lines, evidence=[sun(amount='60'), sun('7', '40')])
    assert r['sun_support_status'] == SUPPORTED
    assert len(r['allocations']) == 2 and r['allocation_total'] == '100'
    export_results(tmp_path, [r], [sun(amount='60'), sun('7','40')], [])
    assert len(read_csv(tmp_path/'aic_ims_backup_updates.csv')) == 2


@pytest.mark.parametrize('changes', [dict(account_code='other'), dict(cost_center='other'), dict(amount='100.01')])
def test_accounting_conflicts_prevent_support(changes):
    r, = run(evidence=[sun(**changes)])
    assert r['sun_support_status'] == REVIEW
    assert not r['matched_sun_rows']


def test_accounting_first_and_vendor_triangulation():
    r, = run(evidence=[sun(description='Other vendor'), sun('7')])
    a, = r['allocations']
    assert len(a['candidate_combinations']) == 2
    assert r['sun_support_status'] == SUPPORTED
    assert a['matched_sun_rows'][0]['source_row'] == '7'


def test_material_vendor_inconsistency():
    r, = run(evidence=[sun(description='Other vendor')])
    assert r['reason_codes'] == ['VENDOR_INCONSISTENCY']


def test_allocation_identity_more_specific_than_parent():
    r, = run([ims(source_description='Parent clearing payee')])
    assert r['sun_support_status'] == SUPPORTED
    r, = run(lines=[allocation(allocation_description='Different invoice vendor')])
    assert r['sun_support_status'] == REVIEW


def test_duplicate_candidates_never_first_match_or_proximity_wins():
    rows = [sun(), sun('7', paid_date='2026-07-30')]
    first = run(evidence=rows)
    assert first == run(evidence=rows[::-1])
    assert first[0]['reason_codes'] == ['MULTIPLE_PLAUSIBLE_MATCHES']


def test_reuse_two_pass_including_payment_conflicting_claim():
    parents = [ims(), ims('I2', payment_type='Wire')]
    lines = [allocation(), allocation('A2', 'I2')]
    before = deepcopy((parents, lines))
    results = run(parents, lines=lines)
    assert (parents, lines) == before
    assert all('SUN_ROW_REUSE_CONFLICT' in r['reason_codes'] for r in results)
    assert all(not r['matched_sun_rows'] for r in results)
    reverse = run(parents[::-1], lines=lines[::-1])
    assert {r['ims_transaction_id']:r for r in results} == {r['ims_transaction_id']:r for r in reverse}


def test_reuse_within_same_parent_also_conflicts():
    r, = run([ims(amount='-200')], lines=[allocation(), allocation('A2')])
    assert r['sun_support_status'] == REVIEW
    assert 'SUN_ROW_REUSE_CONFLICT' in r['reason_codes']


def test_final_parent_net_failure_blocks_updates_and_je(tmp_path):
    r, = run([ims(amount='-101')])
    assert r['allocations'][0]['sun_support_status'] == SUPPORTED
    assert r['reason_codes'] == ['INTERNAL_ALLOCATION_NET_FAILURE']
    export_results(tmp_path, [r], [sun()], [])
    assert not read_csv(tmp_path/'aic_ims_backup_updates.csv')
    assert not read_csv(tmp_path/'matched_sun_je_backup.csv')


def test_partial_allocation_support_blocks_parent_export(tmp_path):
    r, = run(lines=[allocation(amount='60'), allocation('A2', amount='40')], evidence=[sun(amount='60')])
    assert r['sun_support_status'] == REVIEW
    assert 'PARTIAL_ALLOCATION_SUPPORT' in r['reason_codes']
    export_results(tmp_path, [r], [sun(amount='60')], [])
    assert not read_csv(tmp_path/'aic_ims_backup_updates.csv')


def test_exact_export_provenance_hashes_and_determinism(tmp_path):
    r, = run()
    input_file = tmp_path/'input.csv'; input_file.write_text('input')
    export_results(tmp_path, [r], [sun()], [input_file])
    updates = read_csv(tmp_path/'aic_ims_backup_updates.csv')
    assert updates[0]['proposed_backup'] == 'Concur report'
    assert updates[0]['ims_allocation_id'] == 'A1'
    backup, = read_csv(tmp_path/'matched_sun_je_backup.csv')
    assert all(backup[k] == v for k,v in sun().items())
    assert backup['ims_transaction_id'] == 'I1'
    assert backup['ims_allocation_id'] == 'A1'
    assert backup['ims_source_row'] == '3'
    manifest = json.loads((tmp_path/'verification_manifest.json').read_text())
    for item in manifest['inputs']+manifest['outputs']:
        assert hashlib.sha256(Path(item['path']).read_bytes()).hexdigest() == item['sha256']
    before = {p.name:p.read_bytes() for p in tmp_path.iterdir()}
    export_results(tmp_path, [r], [sun()], [input_file])
    assert before == {p.name:p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize('status,dates', [('same_month_void','2026/07/03'), ('outstanding','2026/07/03'),
    ('returned',''), ('',''), ('void_reference',''), ('other_non_date_text',''), ('cleared','invalid'),
    ('cleared',''), ('cleared','2026/07/02|2026/07/03'), ('multiple_cleared_dates','2026/07/03|invalid')])
def test_ineligible_never_searches_or_claims(monkeypatch, status, dates):
    import src.ascot.verify_ims_sun as module
    def forbidden(*args): pytest.fail('Ineligible parent entered SUN matching')
    monkeypatch.setattr(module, 'allocation_candidates', forbidden)
    r, = run([ims(cleared_status=status, cleared_dates=dates)])
    assert r['sun_support_status'] == NOT_APPLICABLE
    assert not r['sun_evidence_attempted'] and not r['matched_sun_rows']
    assert not r['allocations'][0]['candidate_combinations']


def test_multiple_cleared_dates_eligible():
    r, = run([ims(cleared_status='multiple_cleared_dates', cleared_dates='2026/07/03|2026/07/04')])
    assert r['sun_support_status'] == SUPPORTED


@pytest.mark.parametrize('changes', [dict(company='AICRE'), dict(company='AAIC'), dict(bank_account_code='wrong'),
    dict(bank_account_name='other'), dict(source_sheet='Sheet1'), dict(accounting_period='2026-06')])
def test_exact_aic_filter(changes):
    r, = run(evidence=[sun(**changes)])
    assert r['sun_support_status'] == REVIEW
    assert r['reason_codes'] == ['NO_SUN_SUPPORT']


@pytest.mark.parametrize('parent,payment,passed', [(ims(),'ACH',True), (ims(),'Wire',False),
    (ims(payment_type='Check', check_or_ref='4447'),'4447',True),
    (ims(payment_type='Check', check_or_ref='4447'),'4448',False), (ims(),'Direct Debit',False)])
def test_payment_policy_preserved(parent, payment, passed):
    r, = run([parent], evidence=[sun(payment_type_raw=payment)])
    assert (r['sun_support_status'] == SUPPORTED) == passed
    if not passed: assert r['reason_codes'] == ['PAYMENT_TYPE_CONFLICT']


def test_explicit_complete_invoice_group_allows_negative_rows():
    rows = [sun(amount='80'), sun('7', '30'), sun('8', '-10')]
    r, = run(evidence=rows)
    assert r['sun_support_status'] == SUPPORTED
    assert len(r['matched_sun_rows']) == 3
    assert r['allocations'][0]['matching_method'] == 'COMPLETE_INVOICE_GROUP'


def test_no_subset_or_cross_invoice_search():
    r, = run(evidence=[sun(amount='60'), sun('7', '40', transaction_reference='other')])
    assert r['sun_support_status'] == REVIEW
    r, = run(evidence=[sun(amount='60'), sun('7', '40'), sun('8', '999')])
    assert r['sun_support_status'] == REVIEW


def test_whole_invoice_and_exact_row_remain_rivals():
    r, = run(evidence=[sun(), sun('7', '60', transaction_reference='split'), sun('8','40', transaction_reference='split')])
    assert r['reason_codes'] == ['MULTIPLE_PLAUSIBLE_MATCHES']


def test_no_bounded_partial_search():
    r, = run(evidence=[sun(str(n)) for n in range(100)])
    assert r['sun_support_status'] == REVIEW
    assert r['allocations'][0]['search_complete']
    assert len(r['allocations'][0]['candidate_combinations']) == 100


@pytest.mark.parametrize('changes', [dict(currency='EUR'), dict(debit_credit='C'), dict(paid_date='bad')])
def test_invalid_sun_evidence_review(changes):
    r, = run(evidence=[sun(**changes)])
    assert r['reason_codes'] == ['INVALID_SUN_EVIDENCE']


def test_missing_allocations_not_reconstructed_from_parent():
    r, = run(lines=[])
    assert r['sun_support_status'] == REVIEW
    assert 'MISSING_IMS_ALLOCATIONS' in r['reason_codes']


def test_invalid_identifiers_fail():
    with pytest.raises(ValueError): run([ims(),ims()])
    with pytest.raises(ValueError): run(evidence=[sun(),sun()])
    with pytest.raises(ValueError): run(lines=[allocation(),allocation()])
    with pytest.raises(ValueError): run(lines=[allocation(tid='orphan')])


def test_void_internal_controls_still_exact_and_separate():
    parents = [ims(cleared_status='same_month_void'), ims('I2',amount='100',cleared_status='same_month_void',source_description='Void')]
    controls,_ = ims_preverification(parents)
    assert all(c['status'] == 'PASSED' for c in controls.values())
    results = run(parents, lines=[allocation(),allocation('A2','I2')])
    assert all(r['sun_support_status'] == NOT_APPLICABLE for r in results)
    assert all(r['ims_internal_control'] == controls[r['ims_transaction_id']] for r in results)
    parents[1]['source_signed_amount'] = '100.00000001'
    controls,_ = ims_preverification(parents)
    assert all(c['status'] == 'FAILED' for c in controls.values())


def test_historical_allocation_witnesses_and_conservation():
    path = Path('data/processed/aic_ims_all_months_transactions.csv')
    files = sorted(Path('data/processed/sun_jnl').glob('sun_jnl_2026-??.csv'))
    ap = Path('data/processed/aic_ims_all_months_allocations.csv')
    if not path.exists() or not ap.exists() or len(files)!=7: pytest.skip('Historical inputs unavailable')
    parents, lines = read_csv(path), read_csv(ap)
    evidence = [r for p in files for r in read_csv(p)]
    results = verify_transactions(parents, evidence, lines)
    assert len(results) == len(parents)
    assert sum(len(r['allocations']) for r in results) == len(lines)
    assert sum(r['sun_eligible'] for r in results) == 731
    assert all(not r['sun_eligible'] for r in results if r['ims_source']['cleared_status']=='same_month_void')
    lookup = {row_key(r):r for r in evidence}; used=set()
    for r in results:
        if r['sun_support_status'] != SUPPORTED: continue
        assert abs(Decimal(r['allocation_net'])) <= PRECISION_TOLERANCE
        for a in r['allocations']:
            total=Decimal(0)
            for ref in a['matched_sun_rows']:
                key=row_key(ref)
                assert key not in used
                used.add(key); s=lookup[key]
                assert s['company']=='AIC' and s['bank_account_code']=='13012085'
                assert s['account_code']==a['ims_allocation']['account']
                assert s['cost_center']==a['ims_allocation']['cost_center']
                total+=Decimal(s['amount'])
            assert abs(total-Decimal(a['ims_allocation']['allocation_amount_numeric']))<=PRECISION_TOLERANCE
    assert sum(s['fully_supported_parents'] for s in summarize(results))==171


def test_allocation_period_must_agree_with_parent():
    with pytest.raises(ValueError): run(lines=[allocation(accounting_period='2026-06')])


def test_invoice_group_cannot_cross_source_files_or_accounting_dimensions():
    r, = run(evidence=[sun(amount='60'), sun('7', '40', source_file='other.xlsx')])
    assert r['sun_support_status'] == REVIEW
    r, = run(evidence=[sun(amount='60'), sun('7', '40', account_code='other')])
    assert r['sun_support_status'] == REVIEW


def test_inspection_quantifies_without_enabling_many_to_one():
    from src.ascot.inspect_ims_sun_allocations import inspect
    # Whole linked allocation bucket totals one SUN row: investigative witness
    # only; production must not turn it into two independent supported claims.
    lines=[allocation(amount='60'),allocation('A2',amount='40')]
    report=inspect([ims()],lines,[sun()])['2026-07']
    assert report['counts']['zero'] == 2
    assert len(report['whole_allocation_bucket_consolidation_witnesses']) == 1
    assert run(lines=lines)[0]['sun_support_status'] == REVIEW


def test_missing_account_never_automatically_matches_blank_sun_dimension():
    r, = run(lines=[allocation(account='')], evidence=[sun(account_code='')])
    assert r['reason_codes'] == ['INVALID_OR_MISSING_ALLOCATION_ACCOUNTING_FIELDS']


def test_review_export_excludes_not_applicable(tmp_path):
    parents=[ims(cleared_status='outstanding'),ims('I2')]
    lines=[allocation(),allocation('A2','I2')]
    results=run(parents,evidence=[],lines=lines)
    export_results(tmp_path,results,[],[])
    rows=[json.loads(s) for s in (tmp_path/'human_review_required.jsonl').read_text().splitlines()]
    assert [r['ims_transaction_id'] for r in rows] == ['I2']
