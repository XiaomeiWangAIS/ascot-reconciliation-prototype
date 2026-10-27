from copy import deepcopy
from pathlib import Path
from decimal import Decimal
import hashlib
import json
import pytest
# SUPERSEDED v6.2 DESIGN: preserve original behavioral witnesses against the
# frozen historical implementation, not as acceptance criteria for production.
from data.validation.july_concur_benchmark.shadow_variants import isolated_verifier
historical = isolated_verifier()
REVIEW, SUPPORTED, NOT_APPLICABLE = historical.REVIEW, historical.SUPPORTED, historical.NOT_APPLICABLE
PRECISION_TOLERANCE = historical.PRECISION_TOLERANCE
verify_transactions, summarize = historical.verify_transactions, historical.summarize
read_csv, row_key = historical.read_csv, historical.row_key
export_results, ims_preverification = historical.export_results, historical.ims_preverification



def ims(tid='I1', amount='-100', **changes):
    row = dict(transaction_id=tid, row_kind='source_transaction', accounting_period='2026-07', source_workbook='ims.xlsx',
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
    module = isolated_verifier()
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
                assert s['account_code']==a['matching_account']
                if a['derived_account_from_parent'] is not None:
                    assert not a['ims_allocation']['account']
                    assert a['matching_account']==r['ims_source']['account_raw']
                    assert a['matching_method']=='CONTROLLED_PARENT_ACCOUNT_INHERITANCE'
                    assert a['invoice_context_status']=='RESOLVED'
                assert s['cost_center']==a['ims_allocation']['cost_center']
                total+=Decimal(s['amount'])
            assert abs(total-Decimal(a['ims_allocation']['allocation_amount_numeric']))<=PRECISION_TOLERANCE
    assert sum(s['fully_supported_parents'] for s in summarize(results))==172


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


@pytest.mark.parametrize('raw', ['', None, '  '])
def test_truly_blank_date_is_eligible_without_inventing_dates(raw):
    r, = run([ims(cleared_status='blank', cleared_dates='', date_cleared_raw=raw)])
    assert r['sun_eligible'] and r['sun_support_status'] == SUPPORTED
    assert r['sun_eligibility_basis'] == 'TRULY_BLANK_DATE_CLEARED'
    assert not r['ims_source']['cleared_dates']
    assert r['ims_internal_control']['status'] == NOT_APPLICABLE
    assert r['ims_internal_control']['reason_code'] is None


@pytest.mark.parametrize('status', ['outstanding', 'returned', 'same_month_void', 'void_reference', 'other_text', ''])
def test_empty_raw_field_does_not_override_explicit_noneligible_status(monkeypatch, status):
    module = isolated_verifier()
    def forbidden(*args): pytest.fail('Excluded status entered SUN matching')
    monkeypatch.setattr(module, 'allocation_candidates', forbidden)
    r, = run([ims(cleared_status=status, cleared_dates='', date_cleared_raw='')])
    assert not r['sun_eligible'] and r['sun_support_status'] == NOT_APPLICABLE


@pytest.mark.parametrize('raw,dates', [('Outstanding ACH',''), ('RETURNED 4/28/26',''),
    ('Same Month Void',''), ('other explicit text',''), ('2026/07/03',''), ('','2026/07/03'), ('','invalid'), (0,''), (False,'')])
def test_inconsistent_blank_status_never_bypasses_raw_evidence(raw, dates):
    r, = run([ims(cleared_status='blank', cleared_dates=dates, date_cleared_raw=raw)])
    assert not r['sun_eligible'] and not r['sun_evidence_attempted']


@pytest.mark.parametrize('changes', [dict(row_kind='void_transaction'), dict(method='V'),
    dict(source_description='Void'), dict(source_signed_amount='0'), dict(source_signed_amount='invalid'),
    dict(row_kind='allocation_or_supplemental')])
def test_blank_requires_normal_ims_source_transaction(changes):
    r, = run([ims(cleared_status='blank', cleared_dates='', date_cleared_raw='', **changes)])
    assert not r['sun_eligible']
    assert r['sun_exclusion_reason'] == 'BLANK_DATE_CLEARED_NOT_NORMAL_TRANSACTION'


@pytest.mark.parametrize('lines', [[], [allocation(account='')], [allocation(cost_center='')],
                                  [allocation(allocation_amount_numeric='invalid')]])
def test_blank_requires_at_least_one_usable_linked_allocation(lines):
    r, = run([ims(cleared_status='blank', cleared_dates='', date_cleared_raw='')], lines=lines)
    assert not r['sun_eligible']
    assert r['sun_exclusion_reason'] == 'BLANK_DATE_CLEARED_WITHOUT_USABLE_ALLOCATIONS'


def test_blank_inherited_normal_transaction_supported():
    r, = run([ims(cleared_status='blank', cleared_dates='', date_cleared_raw='',
                  row_kind='source_transaction_inherited_metadata')])
    assert r['sun_support_status'] == SUPPORTED


def test_blank_partial_population_cannot_skip_unusable_allocations(tmp_path):
    r, = run([ims(cleared_status='blank', cleared_dates='', date_cleared_raw='')],
             lines=[allocation(amount='60'), allocation('A2',amount='40',account='')],
             evidence=[sun(amount='60')])
    assert r['sun_eligible'] and r['sun_support_status'] == REVIEW
    assert 'PARTIAL_ALLOCATION_SUPPORT' in r['reason_codes']
    export_results(tmp_path,[r],[sun(amount='60')],[])
    assert not read_csv(tmp_path/'aic_ims_backup_updates.csv')


def test_blank_still_requires_net_zero_and_unchanged_payment_policy():
    r, = run([ims(amount='-101',cleared_status='blank',cleared_dates='',date_cleared_raw='')])
    assert r['sun_eligible'] and r['reason_codes'] == ['INTERNAL_ALLOCATION_NET_FAILURE']
    r, = run([ims(cleared_status='blank',cleared_dates='',date_cleared_raw='')],evidence=[sun(payment_type_raw='Wire')])
    assert r['sun_eligible'] and r['reason_codes'] == ['PAYMENT_TYPE_CONFLICT']


def test_blank_and_cleared_claims_share_two_pass_reuse_audit():
    parents=[ims(),ims('I2',cleared_status='blank',cleared_dates='',date_cleared_raw='')]
    lines=[allocation(),allocation('A2','I2')]
    results=run(parents,lines=lines)
    assert all(r['sun_eligible'] and 'SUN_ROW_REUSE_CONFLICT' in r['reason_codes'] for r in results)
    assert all(not r['matched_sun_rows'] for r in results)
    assert {r['ims_transaction_id']:r for r in results} == {r['ims_transaction_id']:r for r in run(parents[::-1],lines=lines[::-1])}


def test_inspection_uses_same_blank_eligibility_gate():
    from src.ascot.inspect_ims_sun_allocations import inspect
    p=ims(cleared_status='blank',cleared_dates='',date_cleared_raw='')
    assert inspect([p],[allocation()],[sun()])['2026-07']['counts']['allocations'] == 1
    p['cleared_status']='outstanding'
    assert inspect([p],[allocation()],[sun()])['2026-07']['counts'].get('allocations',0) == 0


def test_blank_eligibility_and_manifest_export(tmp_path):
    r, = run([ims(cleared_status='blank',cleared_dates='',date_cleared_raw='')])
    export_results(tmp_path,[r],[sun()],[])
    assert len(read_csv(tmp_path/'aic_ims_backup_updates.csv')) == 1
    manifest=json.loads((tmp_path/'verification_manifest.json').read_text())
    assert manifest['rules_version']=='6.2' and 'truly empty' in manifest['eligibility']
    assert summarize([r])[0]['sun_eligibility_basis_counts'] == {'TRULY_BLANK_DATE_CLEARED':1}


def test_blank_requires_original_field_provenance():
    p=ims(cleared_status='blank',cleared_dates='',date_cleared_raw='')
    del p['date_cleared_raw']
    r, = run([p])
    assert not r['sun_eligible']


def invoice_siblings(payment='ACH'):
    parents=[ims(amount='-101',payment_type=payment)]
    lines=[allocation(amount='100'),allocation('A2',amount='1',account='200',source_row='4',allocation_position='supplemental_row')]
    evidence=[sun('6','100',total_amount='101.00'),sun('7','1',account_code='200',total_amount='101.00'),
              sun('8','1',account_code='200',transaction_reference='other-invoice',total_amount='999'),
              sun('9','998',account_code='300',transaction_reference='other-invoice',total_amount='999')]
    return parents,lines,evidence


def invoice_inheritance():
    parents=[ims()]
    lines=[allocation(amount='60'),allocation('A2',amount='40',account='',cost_center='ENGU',source_row='4',allocation_position='supplemental_row')]
    evidence=[sun('6','60',total_amount='100'),sun('7','40',cost_center='ENGU',total_amount='100')]
    return parents,lines,evidence


def test_sibling_coherent_total_and_reference_resolves_fee():
    parents,lines,evidence=invoice_siblings()
    r,=run(parents,evidence,lines)
    principal,fee=r['allocations']
    assert r['sun_support_status']==SUPPORTED
    assert fee['matching_method']=='SIBLING_CONCUR_INVOICE_CONTEXT'
    assert [ref['source_row'] for ref in fee['matched_sun_rows']]==['7']
    assert len(fee['candidate_combinations'])==2  # All original rivals remain auditable.
    assert len([c for c in fee['active_candidate_combinations'] if c['vendor_agrees']])==1
    assert fee['invoice_context_evidence']['anchor_allocation_ids']==['A1']
    assert {s['source_row'] for s in fee['invoice_context_evidence']['sun_rows']}=={'6','7'}
    assert fee['invoice_context_evidence']['sun_rows'][0]['total_amount_raw']=='101.00'
    assert Decimal(fee['invoice_context_evidence']['total_amount_decimal'])==Decimal('101')


@pytest.mark.parametrize('change', ['different_total','different_reference','nonreconciling_amounts',
    'missing_total','missing_reference','different_paid_date','different_payment_context','invalid_total'])
def test_sibling_rejects_incoherent_native_invoice(change):
    parents,lines,evidence=invoice_siblings()
    if change=='different_total': evidence[1]['total_amount']='999'
    elif change=='different_reference': evidence[1]['transaction_reference']='wrong-invoice'
    elif change=='nonreconciling_amounts': evidence[0]['total_amount']=evidence[1]['total_amount']='102'
    elif change=='missing_total': evidence[1].pop('total_amount')
    elif change=='missing_reference': evidence[1]['transaction_reference']=''
    elif change=='different_paid_date': evidence[1]['paid_date']='2026-07-03'
    elif change=='different_payment_context': evidence[1]['payment_type_raw']='Wire'
    elif change=='invalid_total': evidence[1]['total_amount']='NaN'
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==REVIEW
    assert not r['allocations'][1].get('candidate_resolution_method')
    assert not r['allocations'][1]['matched_sun_rows']


def test_sibling_two_fee_candidates_within_same_coherent_invoice_stay_ambiguous():
    parents,lines,evidence=invoice_siblings()
    evidence += [sun('10','1',account_code='200',total_amount='101.00'),
                 sun('11','-1',account_code='200',total_amount='101.00')]
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==REVIEW
    assert 'MULTIPLE_PLAUSIBLE_MATCHES' in r['allocations'][1]['reason_codes']


def test_sibling_two_complete_invoices_do_not_supply_a_unique_anchor():
    parents,lines,evidence=invoice_siblings()
    evidence += [sun('10','100',transaction_reference='second-complete',total_amount='101'),
                 sun('11','1',account_code='200',transaction_reference='second-complete',total_amount='101')]
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==REVIEW
    assert all(not a.get('candidate_resolution_method') for a in r['allocations'])


def test_sibling_context_preserves_payment_veto_after_fee_resolution():
    parents,lines,evidence=invoice_siblings('Direct Debit')
    r,=run(parents,evidence,lines)
    assert r['reason_codes']==['PAYMENT_TYPE_CONFLICT']
    assert r['allocations'][1]['candidate_resolution_method']=='SIBLING_CONCUR_INVOICE_CONTEXT'
    assert r['allocations'][1]['invoice_context_status']=='RESOLVED'
    assert all(not a['matched_sun_rows'] for a in r['allocations'])


def test_sibling_context_rolls_back_when_anchor_evidence_is_reused():
    parents,lines,evidence=invoice_siblings()
    parents.append(ims('I2'));lines.append(allocation('A3','I2'))
    results=run(parents,evidence,lines)
    fee=results[0]['allocations'][1]
    assert fee['invoice_context_status']=='WITHDRAWN_EVIDENCE_REUSE_CONFLICT'
    assert fee['invoice_context_reuse_conflicts']
    assert 'SUN_ROW_REUSE_CONFLICT' in fee['reason_codes']
    assert len([c for c in fee['active_candidate_combinations'] if c['vendor_agrees']])==2
    assert all(r['sun_support_status']==REVIEW for r in results)


def test_context_rollback_reinstates_rivals_and_cascades_across_proofs():
    parents,lines,evidence=invoice_siblings()
    parents += [ims('I2',amount='-999'),ims('I3')]
    lines += [allocation('B1','I2',amount='998',account='300'),allocation('B2','I2',amount='1',account='200'),allocation('C1','I3')]
    results=run(parents,evidence,lines)
    assert all(r['sun_support_status']==REVIEW for r in results)
    assert results[0]['allocations'][1]['invoice_context_status']=='WITHDRAWN_EVIDENCE_REUSE_CONFLICT'
    assert results[1]['allocations'][1]['invoice_context_status']=='WITHDRAWN_EVIDENCE_REUSE_CONFLICT'
    assert all(not r['matched_sun_rows'] for r in results)


def test_coherent_invoice_with_unrepresented_zero_line_cannot_justify_context():
    parents,lines,evidence=invoice_siblings()
    evidence.append(sun('10','0',account_code='400',total_amount='101'))
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==REVIEW
    assert not r['allocations'][1].get('candidate_resolution_method')


def test_sibling_context_never_repairs_parent_net_failure():
    parents,lines,evidence=invoice_siblings();parents[0]['source_signed_amount']='-102'
    r,=run(parents,evidence,lines)
    assert 'INTERNAL_ALLOCATION_NET_FAILURE' in r['reason_codes']
    assert not r['allocations'][1].get('candidate_resolution_method')


def test_controlled_account_inheritance_preserves_original_and_export_provenance(tmp_path):
    parents,lines,evidence=invoice_inheritance();original=deepcopy((parents,lines,evidence))
    r,=run(parents,evidence,lines);child=r['allocations'][1]
    assert (parents,lines,evidence)==original
    assert r['sun_support_status']==SUPPORTED
    assert child['ims_allocation']['account']==''
    assert child['matching_account']==child['derived_account_from_parent']=='100'
    assert child['matching_method']=='CONTROLLED_PARENT_ACCOUNT_INHERITANCE'
    assert child['account_derivation']['original_account']==''
    assert child['account_derivation']['parent_transaction_id']=='I1'
    assert child['account_derivation']['parent_source_row']=='3'
    export_results(tmp_path,[r],evidence,[])
    rows=read_csv(tmp_path/'matched_sun_je_backup.csv');row=next(x for x in rows if x['ims_allocation_id']=='A2')
    assert row['ims_account']=='' and row['matching_account']=='100' and row['derived_account_from_parent']=='100'
    assert 'total_amount_raw' in row['matching_evidence']
    assert len(read_csv(tmp_path/'aic_ims_backup_updates.csv'))==2


@pytest.mark.parametrize('change',['nonblank_account','contradictory_sibling','missing_total','conflicting_total',
    'conflicting_reference','nonreconciling_invoice','amount_mismatch','cost_center_mismatch','vendor_mismatch',
    'net_failure','source_row_not_supplemental','parent_account_missing','source_workbook_mismatch'])
def test_account_inheritance_strict_rejection_conditions(change):
    parents,lines,evidence=invoice_inheritance()
    if change=='nonblank_account':lines[1]['account']='other'
    elif change=='contradictory_sibling':
        parents[0]['source_signed_amount']='-125'
        lines.append(allocation('A3',amount='25',account='200'))
        evidence.append(sun('8','25',account_code='200',total_amount='125'))
        evidence[0]['total_amount']=evidence[1]['total_amount']='125'
    elif change=='missing_total':evidence[1].pop('total_amount')
    elif change=='conflicting_total':evidence[1]['total_amount']='101'
    elif change=='conflicting_reference':evidence[1]['transaction_reference']='other'
    elif change=='nonreconciling_invoice':evidence[0]['total_amount']=evidence[1]['total_amount']='101'
    elif change=='amount_mismatch':evidence[1]['amount']='39.99'
    elif change=='cost_center_mismatch':evidence[1]['cost_center']='other'
    elif change=='vendor_mismatch':evidence[1]['description']='other'
    elif change=='net_failure':parents[0]['source_signed_amount']='-101'
    elif change=='source_row_not_supplemental':lines[1]['allocation_position']='source_row'
    elif change=='parent_account_missing':parents[0]['account_raw']=''
    elif change=='source_workbook_mismatch':lines[1]['source_workbook']='unrelated.xlsx'
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==REVIEW
    assert r['allocations'][1]['derived_account_from_parent'] is None
    assert r['allocations'][1]['ims_allocation']['account']==lines[1]['account']
    if change=='contradictory_sibling':assert 'CONTRADICTORY_LINKED_ACCOUNTS' in r['allocations'][1]['account_inheritance_diagnostics']


def test_inheritance_does_not_choose_among_repeated_effective_account_matches():
    parents,lines,evidence=invoice_inheritance()
    evidence += [sun('8','40',cost_center='ENGU',total_amount='100'),sun('9','-40',cost_center='ENGU',total_amount='100')]
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==REVIEW
    assert r['allocations'][1]['derived_account_from_parent'] is None


def test_inheritance_is_withdrawn_if_any_invoice_row_is_competed_for():
    parents,lines,evidence=invoice_inheritance()
    parents.append(ims('I2',amount='-40'));lines.append(allocation('A3','I2',amount='40',cost_center='ENGU'))
    results=run(parents,evidence,lines);child=results[0]['allocations'][1]
    assert all(p['sun_support_status']==REVIEW for p in results)
    assert child['derived_account_from_parent'] is None
    assert child['invoice_context_status']=='WITHDRAWN_EVIDENCE_REUSE_CONFLICT'
    assert 'SUN_ROW_REUSE_CONFLICT' in child['reason_codes']


def test_new_rules_are_order_independent_and_do_not_admit_explicit_statuses():
    parents,lines,evidence=invoice_inheritance()
    assert run(parents,evidence,lines)==run(parents[::-1],evidence[::-1],lines[::-1])
    parents[0]['cleared_status']='same_month_void'
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==NOT_APPLICABLE
    assert all(a['derived_account_from_parent'] is None for a in r['allocations'])


def test_missing_total_keeps_legacy_complete_reference_group_compatibility():
    r,=run(evidence=[sun(amount='60'),sun('7','40')])
    assert r['sun_support_status']==SUPPORTED
    assert r['allocations'][0]['matching_method']=='COMPLETE_INVOICE_GROUP'
    assert not r['allocations'][0].get('invoice_context_evidence')


def test_different_reference_payment_day_bucket_stays_unsupported_even_with_totals():
    r,=run(evidence=[sun(amount='60',total_amount='60'),sun('7','40',total_amount='40',transaction_reference='other')])
    assert r['sun_support_status']==REVIEW and not r['matched_sun_rows']


def test_present_total_requires_coherent_legacy_invoice_group_but_not_single_row():
    rows=[sun(amount='60',total_amount='101'),sun('7','40',total_amount='101')]
    r,=run(evidence=rows)
    assert r['sun_support_status']==REVIEW
    r,=run(evidence=[sun(total_amount='101')])
    assert r['sun_support_status']==SUPPORTED  # Total is structural support, not a replacement accounting field.


def test_native_invoice_may_cover_multiple_account_dimensions_in_one_parent():
    parents,lines,evidence=invoice_siblings()
    lines[1]['cost_center']='OTHER';evidence[1]['cost_center']='OTHER';evidence[2]['cost_center']='OTHER'
    r,=run(parents,evidence,lines)
    assert r['sun_support_status']==SUPPORTED
    assert r['allocations'][1]['matching_method']=='SIBLING_CONCUR_INVOICE_CONTEXT'


def test_historical_invoice_upgrade_loses_no_previously_supported_parents():
    previous=Path('data/processed/verification/ims_to_sun_v6_1_rerun/verification_results.jsonl')
    if not previous.exists():pytest.skip('Local pre-upgrade baseline unavailable')
    before=[json.loads(line) for line in previous.read_text().splitlines()]
    parents=read_csv('data/processed/aic_ims_all_months_transactions.csv')
    lines=read_csv('data/processed/aic_ims_all_months_allocations.csv')
    evidence=[r for f in sorted(Path('data/processed/sun_jnl').glob('sun_jnl_????-??.csv')) for r in read_csv(f)]
    after=verify_transactions(parents,evidence,lines)
    old={r['ims_transaction_id'] for r in before if r['sun_support_status']==SUPPORTED}
    new={r['ims_transaction_id'] for r in after if r['sun_support_status']==SUPPORTED}
    assert old<=new
    assert new-old=={'IMS-2026-07-R5'}
