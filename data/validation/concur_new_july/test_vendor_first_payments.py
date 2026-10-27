"""Tests only the isolated proposed payment reconstruction, not production rules."""
from copy import deepcopy
from decimal import Decimal

from data.validation.concur_new_july.benchmark_vendor_first_payments import reconstruct, subset_explanation, v, DIRECT, NETTED


def parent(tid='P', amount='100', vendor='Vendor, Inc.'):
    return dict(ims_transaction_id=tid,ims_amount=amount,vendor_raw=vendor,
        normalized_vendor=v.identity(vendor),ims_transaction_date='2026-07-01')


def row(n, amount, paid='2026-07-02', **kw):
    return dict(dict(source_file='new.xlsx',source_sheet='Sheet1',source_row=str(n),description='Vendor Inc',
        amount=amount,paid_date=paid,account_code=str(n),cost_center='CC'+str(n),
        transaction_reference='REF'+str(n),total_amount=str(n),payment_type_raw='ACH'),**kw)


def test_direct_ignores_accounting_and_ims_date_payment_policy_without_mutation():
    pp=[parent()];rr=[row(1,'100','2026-07-30',payment_type_raw='Wire')]
    original=deepcopy((pp,rr))
    cases,audit=reconstruct(pp,rr)
    assert cases[0]['match_method']==DIRECT and cases[0]['match_result']=='MATCHED'
    assert (pp,rr)==original and audit['selected_evidence_reuse_conflicts']==0


def test_full_date_bucket_may_span_dimensions_refs_totals_and_ims_dates():
    cases,_=reconstruct([parent()],[row(1,'60','2026-07-29'),row(2,'40','2026-07-29')])
    assert cases[0]['match_method']==NETTED
    assert len(cases[0]['selected_relationship']['source_rows'])==2


def test_direct_first_consumption_is_simultaneous_and_order_independent():
    pp=[parent('P1','50'),parent('P2','100')]
    rr=[row(1,'50'),row(2,'60'),row(3,'40')]
    cases,audit=reconstruct(pp,rr)
    assert [p['match_method'] for p in cases]==[DIRECT,NETTED]
    assert reconstruct(list(reversed(pp)),list(reversed(rr)))==(cases,audit)
    assert [r['source_row'] for r in cases[1]['selected_relationship']['source_rows']]==['2','3']


def test_no_arbitrary_subsets_even_when_mathematical_witness_exists():
    rr=[row(1,'60'),row(2,'40'),row(3,'1')]
    cases,_=reconstruct([parent()],rr)
    assert cases[0]['match_result']=='UNRESOLVED'
    explanation=subset_explanation(rr,Decimal('100'))
    assert explanation['witness_count']==1 and not explanation['used_for_support']
    assert cases[0]['selected_relationship'] is None


def test_dates_never_mixed_but_diagnostic_may_explain_cross_date_sum():
    rr=[row(1,'60'),row(2,'40','2026-07-03')]
    cases,_=reconstruct([parent()],rr)
    assert cases[0]['match_result']=='UNRESOLVED'
    diagnostic=subset_explanation(rr,Decimal('100'))
    assert diagnostic['witness_count']==1 and diagnostic['single_date_witness_count']==0


def test_normalized_vendor_is_exact_no_alias_or_fuzzy_name():
    cases,_=reconstruct([parent()],[row(1,'100',description='Vendor Inc Holdings')])
    assert cases[0]['match_result']=='UNRESOLVED' and not cases[0]['same_vendor_concur_rows']


def test_duplicate_equal_rows_and_dates_do_not_choose_nearest():
    cases,_=reconstruct([parent()],[row(1,'100','2026-07-01'),row(2,'100','2026-07-30')])
    assert cases[0]['match_result']=='AMBIGUOUS'
    assert 'MULTIPLE_DIRECT_ROWS' in cases[0]['ambiguity_reasons']
    assert len(cases[0]['interpretations'])==2


def test_same_direct_evidence_cannot_support_two_ims_payments():
    cases,audit=reconstruct([parent('P1'),parent('P2')],[row(1,'100')])
    assert all(p['match_result']=='AMBIGUOUS' and p['evidence_conflict'] for p in cases)
    assert len(audit['contested_direct_rows'])==1
    assert not audit['stage_b_provisional_direct_reservations']


def test_matching_date_groups_are_rivals():
    rr=[row(1,'60'),row(2,'40'),row(3,'70','2026-07-03'),row(4,'30','2026-07-03')]
    cases,_=reconstruct([parent()],rr)
    assert cases[0]['match_result']=='AMBIGUOUS'
    assert cases[0]['ambiguity_reasons']==['MULTIPLE_MATCHING_DATE_BUCKETS']
    assert len(cases[0]['interpretations'])==2


def test_one_whole_bucket_claimed_by_two_ims_payments_remains_contested():
    cases,audit=reconstruct([parent('P1'),parent('P2')],[row(1,'60'),row(2,'40')])
    assert all(p['match_result']=='AMBIGUOUS' and p['evidence_conflict'] for p in cases)
    assert len(audit['contested_netted_buckets'])==1


def test_direct_versus_residual_netted_interpretation_never_silently_wins():
    cases,audit=reconstruct([parent()],[row(1,'100'),row(2,'60'),row(3,'40')])
    assert cases[0]['match_result']=='AMBIGUOUS'
    assert cases[0]['ambiguity_reasons']==['DIRECT_VERSUS_NETTED_INTERPRETATIONS']
    assert {x['method'] for x in cases[0]['interpretations']}=={DIRECT,NETTED}
    assert len(audit['stage_b_provisional_direct_reservations'])==1


def test_existing_decimal_tolerance_only_and_missing_amount_not_dropped():
    cases,_=reconstruct([parent()],[row(1,'60'),row(2,'40.00000001')])
    assert cases[0]['match_result']=='MATCHED'
    cases,_=reconstruct([parent()],[row(1,'60'),row(2,'40.01')])
    assert cases[0]['match_result']=='UNRESOLVED'
    cases,_=reconstruct([parent()],[row(1,'60'),row(2,'40'),row(3,None)])
    assert cases[0]['match_result']=='UNRESOLVED'


def test_subset_explanation_retains_negative_amounts_and_duplicate_occurrences():
    explanation=subset_explanation([row(1,'15'),row(2,'-5'),row(3,'10')],Decimal('10'))
    assert explanation['witness_count']==2 and explanation['exhausted_all_subsets']
    explanation=subset_explanation([row(1,'10'),row(2,'10')],Decimal('10'))
    assert explanation['witness_count']==2
