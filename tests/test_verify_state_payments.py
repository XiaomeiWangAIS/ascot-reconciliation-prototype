"""Locked State Payments hierarchy and population-wide evidence ownership."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess

import pytest

from src.ascot import verify_state_payments as v
from src.ascot.state_payments_state import extract_state


def parent(tid='P',amount='-100',description='New York State Department of Financial Services',**changes):
    return dict(dict(transaction_id=tid,source_signed_amount=amount,source_description=description,
        accounting_period='2026-07',row_kind='source_transaction',method='O',payment_type='Direct Debit',
        transaction_datetime='2026-07-30',cleared_status='cleared',cleared_dates='2026/07/31',
        date_cleared_raw='2026/07/31',workpaper_amount_numeric='999'),**changes)


def row(n='1',amount='100',state='NY',paid='2026-07-02',**changes):
    return dict(dict(state_payment_row_id='SP-'+str(n),source_file='state.xlsx',source_sheet='Sheet1',
        source_row=str(n),source_sha256='source-snapshot',accounting_period='2026-07',company='AIC',
        state=state,payment_date=paid,total=amount,owed_amount=amount,bank_fee='0.00',
        filing='Evidence metadata only',pay_type='State Site',gl_account='100',cost_center='FINU'),**changes)


def run(parents=None,rows=None,owned=()):
    return v.verify_state_payments(parents if parents is not None else [parent()],
        rows if rows is not None else [row()],owned)


def test_known_state_unique_single_line_ignores_ims_dates_and_displayed_allocation():
    result,=run()
    assert result['support_status']==v.SUPPORTED and result['match_method']==v.DIRECT
    assert result['ims_payment_amount']=='100.00'
    assert result['state_payment_date']=='2026-07-02'
    assert result['evidence_source_rows'][0]['source_row']=='1'
    assert not result['stage_2_attempted']


def test_known_state_duplicate_single_line_is_ambiguous_even_if_group_would_match():
    result,=run(rows=[row(),row('2',paid='2026-07-20')])
    assert result['support_status']=='AMBIGUOUS'
    assert 'MULTIPLE_SINGLE_LINE_MATCHES' in result['reason_codes']
    # Duplicates may not be erased by a fallback that happens to net correctly.
    result,=run(rows=[row(),row('2'),row('3','-100')])
    assert result['state_date_candidates'] and result['support_status']=='AMBIGUOUS'


@pytest.mark.parametrize('description,status',[
    ('NAIC SERFF','STATE_NOT_IDENTIFIED'),('State Comptroller','STATE_AMBIGUOUS'),
    ('New York and Kentucky offices','STATE_AMBIGUOUS')])
def test_unknown_or_ambiguous_state_globally_unique_single_line(description,status):
    p=parent(description=description)
    result,=run([p],[row(state='TX')])
    assert result['state_extraction_status']==status and result['extracted_state'] is None
    assert result['state_payment_state']=='TX' and result['match_method']==v.GLOBAL_DIRECT
    assert result['support_status']==v.SUPPORTED and not result['stage_2_attempted']
    assert extract_state(description)['extracted_state'] is None  # No retroactive amount-to-state extraction.


def test_unknown_state_global_duplicates_do_not_use_date_or_other_fields():
    result,=run([parent(description='NAIC SERFF')],[row(),row('2',state='CA',paid='2026-07-30',pay_type='Check')])
    assert result['support_status']=='AMBIGUOUS'
    assert 'MULTIPLE_GLOBAL_SINGLE_LINE_MATCHES' in result['reason_codes']
    assert 'MULTIPLE_GLOBAL_STATE_DATE_MATCHES' in result['reason_codes']
    assert not result['stage_2_attempted']


def test_failed_direct_falls_back_to_complete_state_date_group():
    result,=run(rows=[row(amount='60'),row('2','40')])
    assert result['support_status']==v.SUPPORTED and result['match_method']==v.GROUP
    assert result['state_payment_group_sum']=='100.00'
    assert len(result['evidence_source_rows'])==2


def test_stage1_consumption_precedes_stage2_and_is_population_wide():
    parents=[parent('P50','-50'),parent('P100')]
    rows=[row(amount='50'),row('2','60'),row('3','40')]
    result=run(parents,rows)
    assert [r['match_method'] for r in result]==[v.DIRECT,v.GROUP]
    assert {r['source_row'] for r in result[1]['evidence_source_rows']}=={'2','3'}
    assert result[1]['residual_state_date_groups'][0]['state_payment_group_sum']=='100.00'


def test_unknown_state_skips_known_state_stage2_but_can_use_stage3():
    result,=run([parent(description='Office of Commissioner, Attn: IFO Division')],[row(amount='60'),row('2','40')])
    assert result['support_status']==v.SUPPORTED and result['match_method']==v.GLOBAL_GROUP
    assert not result['stage_2_attempted'] and result['stage_3_attempted']
    assert not result['state_date_candidates']


def test_no_subset_filing_channel_or_gl_selection():
    rows=[row(amount='60',filing='Chosen',pay_type='Optins'),
        row('2','40',filing='Chosen',pay_type='Optins'),row('3','1',filing='Other',gl_account='different')]
    result,=run(rows=rows)
    assert result['support_status']=='UNRESOLVED'
    assert result['residual_state_date_groups'][0]['state_payment_group_sum']=='101.00'


def test_direct_reuse_competition_known_and_unknown_cannot_double_own():
    parents=[parent(),parent('P2',description='NAIC SERFF')]
    result=run(parents)
    assert all(r['support_status']=='AMBIGUOUS' and 'EVIDENCE_REUSE_CONFLICT' in r['reason_codes'] for r in result)
    assert all(not r['evidence_source_rows'] for r in result)


def test_global_nonuniqueness_is_not_greedily_resolved_by_a_state_specific_parent():
    parents=[parent(),parent('P2',description='NAIC SERFF')]
    result=run(parents,[row(),row('2',state='CA')])
    assert all(r['support_status']=='AMBIGUOUS' for r in result)
    assert 'MULTIPLE_GLOBAL_SINGLE_LINE_MATCHES' in result[1]['reason_codes']
    assert all('EVIDENCE_REUSE_CONFLICT' in r['reason_codes'] for r in result)


def test_group_reuse_conflict_includes_all_plausible_claims():
    result=run([parent(),parent('P2')],[row(amount='60'),row('2','40')])
    assert all('EVIDENCE_REUSE_CONFLICT' in r['reason_codes'] for r in result)
    assert all(r['support_status']=='AMBIGUOUS' for r in result)


def test_disputed_direct_evidence_cannot_be_reused_via_fallback_or_dropped_from_total():
    parents=[parent('P1','-60'),parent('P2','-60'),parent('P3')]
    result=run(parents,[row(amount='60'),row('2','40')])
    assert all(r['support_status']=='AMBIGUOUS' for r in result)
    assert all('EVIDENCE_REUSE_CONFLICT' in r['reason_codes'] for r in result)
    assert result[2]['residual_state_date_groups'][0]['state_payment_group_sum']=='100.00'


def test_multiple_state_date_matches_and_cross_date_sums_prohibited():
    rows=[row(amount='60'),row('2','40'),row('3','70',paid='2026-07-03'),row('4','30',paid='2026-07-03')]
    result,=run(rows=rows)
    assert result['support_status']=='AMBIGUOUS'
    assert result['reason_codes']==['MULTIPLE_STATE_DATE_MATCHES']
    result,=run(rows=[row(amount='60'),row('2','40',paid='2026-07-03')])
    assert result['support_status']=='UNRESOLVED'


def test_source_signs_are_preserved_and_no_cent_tolerance():
    result,=run(rows=[row(amount='120'),row('2','-20')])
    assert result['match_method']==v.GROUP and result['state_payment_group_sum']=='100.00'
    for target,actual in [('5266.07','5266.28'),('172.15','172.14')]:
        result,=run([parent(amount='-'+target)],[row(amount=actual)])
        assert result['support_status']=='UNRESOLVED'
    with pytest.raises(ValueError,match='exact-cent'):
        run(rows=[row(amount='100.000001')])


def test_undated_same_state_does_not_block_single_line_or_become_a_date():
    result,=run(rows=[row(),row('2','1',paid=None)])
    assert result['support_status']==v.SUPPORTED and result['match_method']==v.DIRECT
    result,=run(rows=[row(paid=None)])
    assert result['support_status']==v.SUPPORTED and result['state_payment_date'] is None


def test_undated_residual_same_state_blocks_group_completeness():
    rows=[row(amount='60'),row('2','40'),row('3','1',paid=None)]
    result,=run(rows=rows)
    assert result['support_status']=='UNRESOLVED'
    assert result['reason_codes']==['UNDATED_STATE_EVIDENCE_COMPLETENESS_UNCERTAIN']
    # A genuinely consumed undated single-line payment is no longer unassigned.
    result=run([parent(),parent('P1','-1')],rows)
    assert [r['match_method'] for r in result]==[v.GROUP,v.DIRECT]


def test_undated_other_state_does_not_block_known_state_group():
    result,=run(rows=[row(amount='60'),row('2','40'),row('3','1',state='CA',paid=None)])
    assert result['support_status']==v.SUPPORTED


def test_order_independence_serialization_no_mutation_and_unique_evidence():
    parents=[parent('P50','-50'),parent('P100')]
    rows=[row(amount='50'),row('2','60'),row('3','40')]
    before=deepcopy((parents,rows));first=run(parents,rows)
    reverse=run(list(reversed(parents)),list(reversed(rows)))
    assert {r['ims_transaction_id']:r for r in first}=={r['ims_transaction_id']:r for r in reverse}
    assert (parents,rows)==before and json.loads(json.dumps(first))==first
    refs=[r['state_payment_row_id'] for p in first for r in p['evidence_source_rows']]
    assert len(refs)==len(set(refs))


def test_concur_owned_excluded_before_state_extraction_and_does_not_compete(monkeypatch):
    def forbidden(_): raise AssertionError('Concur-owned parent entered state extraction')
    original=v.extract_state
    monkeypatch.setattr(v,'extract_state',forbidden)
    result,=run(owned={'P'})
    assert result['eligibility_reason']=='CONCUR_OWNED' and not result['eligibility']
    assert result['support_status']=='NOT_APPLICABLE' and result['state_extraction_status']=='NOT_EVALUATED'
    monkeypatch.setattr(v,'extract_state',original)
    result=run([parent(),parent('P2')],owned={'P'})
    assert result[1]['support_status']==v.SUPPORTED


@pytest.mark.parametrize('status',['same_month_void','outstanding','returned','void_reference','other_text','other_non_date_text',None])
def test_excluded_canonical_lifecycle(status):
    result,=run([parent(cleared_status=status)])
    assert not result['eligibility'] and not result['evidence_source_rows']


@pytest.mark.parametrize('method',['ACH','Check','Wire',''])
def test_direct_debit_only(method):
    result,=run([parent(payment_type=method)])
    assert result['eligibility_reason']=='NOT_DIRECT_DEBIT'


def test_invalid_parent_money_clearing_and_normal_parent_boundary():
    for changes in [dict(source_signed_amount='100'),dict(source_signed_amount='0'),dict(source_signed_amount='NaN'),
        dict(source_signed_amount='-100.001'),dict(cleared_dates='not a date'),dict(row_kind='void_transaction'),dict(method='V')]:
        result,=run([parent(**changes)])
        assert not result['eligibility']
    result,=run([parent(cleared_status='blank',cleared_dates='',date_cleared_raw='')])
    assert result['support_status']==v.SUPPORTED
    result,=run([parent(cleared_status='blank',cleared_dates='',date_cleared_raw='Outstanding')])
    assert not result['eligibility']


def test_empty_unavailable_duplicate_and_mixed_snapshot_inputs():
    assert run([],[])==[]
    assert run(rows=[])[0]['support_status']=='UNRESOLVED'
    with pytest.raises(TypeError): v.verify_state_payments([parent()],None,set())
    with pytest.raises(TypeError): v.verify_state_payments([parent()],[row()],None)
    with pytest.raises(ValueError,match='identifiers'):run([parent(),parent()])
    with pytest.raises(ValueError,match='provenance'):run(rows=[row(),row()])
    with pytest.raises(ValueError,match='snapshot'):run(rows=[row(accounting_period='2026-08')])
    with pytest.raises(ValueError,match='company'):run(rows=[row(company='OTHER')])


def test_state_extraction_is_bounded_and_has_exact_triggers():
    for desc,code in [('MS Department of Revenue','MS'),('MN Dept of Labor & Industry-Financial Services','MN'),
        ('West Virginia Life and Health Insurance Guaranty Association','WV'),('City of Chicago','IL'),('Joliet Fire Department','IL')]:
        result=extract_state(desc)
        assert result['state_extraction_status']=='STATE_IDENTIFIED' and result['extracted_state']==code
        assert all(item['trigger_text'] in desc for item in result['state_mapping_basis'])
    for desc in ('NAIC SERFF','Melrose Park Fire Department','The Bank of Nova Scotia','CAOM Holdings','HI services'):
        assert extract_state(desc)['extracted_state'] is None
    assert extract_state('Arizona and Kentucky')['state_extraction_status']=='STATE_AMBIGUOUS'


def test_concur_and_ims_sanitizer_sources_unchanged_from_finalized_feature():
    sha='911b67cc1efbd6b94f621565b79acf97dd3a2ca9'
    for name in ('concur_payments.py','concur_evidence.py','verify_ims_sun.py','verify_ims_transactions.py','sanitize_aic_ims.py'):
        path='src/ascot/'+name
        expected = subprocess.check_output(['git','show',sha+':'+path])
        if name == 'sanitize_aic_ims.py':
            from hardening_source_contract import expected_epoch_aware_sanitizer
            expected = expected_epoch_aware_sanitizer(expected)
        if name == 'verify_ims_sun.py':
            from test_native_concur_input import expected_filename_independent_verifier
            expected = expected_filename_independent_verifier(expected)
        assert Path(path).read_bytes() == expected


def test_no_filing_programme_or_accounting_metadata_is_required():
    evidence=row()
    for key in ('filing','pay_type','gl_account','cost_center'):evidence.pop(key)
    assert run(rows=[evidence])[0]['match_method']==v.DIRECT


def test_city_whitespace_normalization_preserves_actual_trigger_fragment():
    result=extract_state(' City  of   Chicago ')
    assert result['extracted_state']=='IL'
    assert result['state_mapping_basis'][0]['trigger_text']=='City  of   Chicago'


@pytest.mark.parametrize('description,status', [('NAIC SERFF','STATE_NOT_IDENTIFIED'),('State Comptroller','STATE_AMBIGUOUS')])
def test_unknown_state_unique_global_group_preserves_extraction(description,status):
    result,=run([parent(description=description)],[row(amount='60',state='GA'),row('2','40',state='GA')])
    assert result['match_method']==v.GLOBAL_GROUP and result['support_status']==v.SUPPORTED
    assert result['state_extraction_status']==status and result['extracted_state'] is None
    assert result['state_mapping_basis']==[]
    assert (result['state_payment_state'],result['state_payment_date'],result['state_payment_group_sum'])==('GA','2026-07-02','100.00')
    assert not result['reason_codes'] and len(result['evidence_source_rows'])==2


def test_unknown_state_multiple_equal_global_date_groups_are_ambiguous():
    evidence=[row(amount='60'),row('2','40'),row('3','70',state='CA',paid='2026-07-03'),row('4','30',state='CA',paid='2026-07-03')]
    result,=run([parent(description='NAIC SERFF')],evidence)
    assert result['support_status']=='AMBIGUOUS'
    assert result['reason_codes']==['MULTIPLE_GLOBAL_STATE_DATE_MATCHES']
    assert len(result['global_state_date_candidates'])==2 and not result['evidence_source_rows']


@pytest.mark.parametrize('evidence',[
    [row(amount='60',filing='A'),row('2','40',filing='A'),row('3','1',filing='B')],
    [row(amount='60'),row('2','40',paid='2026-07-03')],
    [row(amount='60'),row('2','40',state='CA')],
])
def test_global_group_no_convenient_subset_cross_date_or_cross_state(evidence):
    result,=run([parent(description='NAIC SERFF')],evidence)
    assert result['support_status']=='UNRESOLVED'
    assert result['reason_codes']==['NO_GLOBAL_STATE_DATE_AMOUNT_MATCH']


def test_known_state_group_consumes_before_unknown_global_group():
    result=run([parent('KNOWN'),parent('UNKNOWN',description='NAIC SERFF')],[row(amount='60'),row('2','40')])
    known,unknown=result
    assert known['match_method']==v.GROUP and known['support_status']==v.SUPPORTED
    assert unknown['support_status']=='UNRESOLVED' and unknown['stage_3_attempted']
    assert not unknown['residual_global_state_date_groups'] and not unknown['evidence_source_rows']


def test_global_group_uses_complete_residual_after_direct_consumption():
    result=run([parent('DIRECT','-50'),parent('UNKNOWN',description='NAIC SERFF')],
        [row(amount='50'),row('2','60'),row('3','40')])
    assert result[0]['match_method']==v.DIRECT and result[1]['match_method']==v.GLOBAL_GROUP
    assert {ref['source_row'] for ref in result[1]['evidence_source_rows']}=={'2','3'}
    assert result[1]['state_payment_group_sum']=='100.00'


def test_global_group_population_wide_reuse_conflict():
    result=run([parent('U1',description='NAIC SERFF'),parent('U2',description='Office of Commissioner')],
        [row(amount='60'),row('2','40')])
    assert all(r['support_status']=='AMBIGUOUS' for r in result)
    assert all(r['reason_codes']==['EVIDENCE_REUSE_CONFLICT'] for r in result)
    assert all(not r['evidence_source_rows'] for r in result)


def test_global_group_cannot_consume_disputed_stronger_direct_evidence():
    result=run([parent('KNOWN','-60'),parent('UNKNOWN',description='NAIC SERFF')],
        [row(amount='60'),row('2','60'),row('3','-20')])
    assert all(r['support_status']=='AMBIGUOUS' for r in result)
    assert all('EVIDENCE_REUSE_CONFLICT' in r['reason_codes'] for r in result)
    assert result[1]['global_state_date_candidates'][0]['state_payment_group_sum']=='100.00'
    assert len(result[1]['global_state_date_candidates'][0]['evidence_source_rows'])==3


@pytest.mark.parametrize('undated_state,supported',[('NY',False),('CA',True)])
def test_global_group_completeness_respects_undated_candidate_state(undated_state,supported):
    result,=run([parent(description='NAIC SERFF')],
        [row(amount='60'),row('2','40'),row('3','1',state=undated_state,paid=None)])
    assert (result['support_status']==v.SUPPORTED)==supported
    assert len(result['undated_global_evidence'])==1
    if not supported:
        assert result['reason_codes']==['UNDATED_STATE_EVIDENCE_COMPLETENESS_UNCERTAIN']


def test_global_group_does_not_erase_existing_single_line_ambiguity():
    result,=run([parent(description='NAIC SERFF')],[row(),row('2'),row('3','-100')])
    assert result['support_status']=='AMBIGUOUS'
    assert result['reason_codes']==['MULTIPLE_GLOBAL_SINGLE_LINE_MATCHES']
    assert len(result['global_state_date_candidates'])==1


def test_three_stage_row_order_independence_and_no_mutation():
    parents=[parent('KNOWN'),parent('U1','-200',description='NAIC SERFF'),parent('U2','-150',description='Office of Commissioner')]
    evidence=[row(amount='60'),row('2','40'),row('3','120',state='CA'),row('4','80',state='CA'),
        row('5','90',state='TX'),row('6','60',state='TX')]
    before=deepcopy((parents,evidence));first=run(parents,evidence)
    reverse=run(list(reversed(parents)),list(reversed(evidence)))
    assert [r['match_method'] for r in first]==[v.GROUP,v.GLOBAL_GROUP,v.GLOBAL_GROUP]
    assert {r['ims_transaction_id']:r for r in first}=={r['ims_transaction_id']:r for r in reverse}
    assert (parents,evidence)==before
    used=[ref['state_payment_row_id'] for r in first for ref in r['evidence_source_rows']]
    assert len(used)==len(set(used))==6
