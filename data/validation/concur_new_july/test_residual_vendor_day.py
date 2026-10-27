"""Focused shadow safety tests; no production matching changes."""
from copy import deepcopy
from data.validation.concur_new_july.residual_vendor_day import screen, v


def row(n, amount, day='2026-07-01', **kw):
    r=dict(source_file='new.xlsx',source_sheet='Sheet1',source_row=str(n),
        accounting_period='2026-07',description='Vendor, Inc.',amount=str(amount),
        paid_date=day,account_code=str(n),cost_center='CC'+str(n),
        transaction_reference='REF'+str(n),total_amount=str(amount),
        payment_type_raw='ACH',currency='USD',debit_credit='D')
    return dict(r,**kw)


def parent(tid='P1', amount='10', **kw):
    a=dict(ims_allocation_id=tid+'-A1',ims_transaction_id=tid,accounting_period='2026-07',
        ims_allocation=dict(allocation_amount_numeric=amount,allocation_description='Vendor Inc'),
        sun_support_status=v.REVIEW,reason_codes=['NO_SUN_SUPPORT'],matched_sun_rows=[],
        candidate_combinations=[],active_candidate_combinations=[],evidence_reuse_conflicts=[])
    p=dict(ims_transaction_id=tid,sun_eligible=True,accounting_period='2026-07',
        ims_source=dict(source_description='Vendor Inc',payment_type='ACH'),allocations=[a],
        allocation_net_passed=True,sun_support_status=v.REVIEW,reason_codes=['NO_SUN_SUPPORT'])
    return dict(p,**kw)


def test_cross_dimensions_references_and_totals_allowed_and_input_immutable():
    p=[parent()]; original=deepcopy(p)
    after,audit,_=screen(p,[row(1,4),row(2,6)])
    assert after[0]['sun_support_status']==v.SUPPORTED
    assert p==original and audit[0]['bucket_row_count']==2
    assert audit[0]['distinct_accounts']==['1','2'] and audit[0]['difference']=='0'


def test_whole_bucket_no_subsets():
    after,audit,_=screen([parent()],[row(1,4),row(2,6),row(3,1)])
    assert not audit and after[0]['sun_support_status']==v.REVIEW


def test_no_mixing_dates_or_fuzzy_vendors():
    for rows in ([row(1,4),row(2,6,day='2026-07-02')],
                 [row(1,4),row(2,6,description='Other Vendor')]):
        after,audit,_=screen([parent()],rows)
        assert not audit and after[0]['sun_support_status']==v.REVIEW


def test_multiple_matching_dates_rejected():
    after,audit,_=screen([parent()],[row(1,4),row(2,6),row(3,3,day='2026-07-02'),row(4,7,day='2026-07-02')])
    assert len(audit)==2 and all('MULTIPLE_RESIDUAL_DATE_BUCKETS' in x['blockers'] for x in audit)
    assert after[0]['sun_support_status']==v.REVIEW


def test_two_claimants_no_greedy_assignment():
    pp=[parent('P1'),parent('P2')];rr=[row(1,4),row(2,6)]
    after,audit,_=screen(pp,rr)
    assert all(p['sun_support_status']==v.REVIEW for p in after)
    assert all(x['other_allocation_claims'] and 'RESIDUAL_BUCKET_MULTIPLE_IMS_CLAIMS' in x['blockers'] for x in audit)
    rev,rev_audit,_=screen(list(reversed(pp)),list(reversed(rr)))
    assert {p['ims_transaction_id']:p['sun_support_status'] for p in rev}=={p['ims_transaction_id']:p['sun_support_status'] for p in after}
    assert len(rev_audit)==len(audit)


def test_reserved_unresolved_evidence_never_reused():
    pp=[parent('P1'),parent('P2','4')];rr=[row(1,4),row(2,6)]
    pp[1]['allocations'][0]['candidate_combinations']=[dict(vendor_agrees=True,sun_rows=[v.source_ref(rr[0])])]
    _,audit,reservation=screen(pp,rr)
    assert reservation['reserved_rows']==1 and not audit


def test_existing_competing_method_blocks_residual():
    p=parent();p['allocations'][0]['candidate_combinations']=[dict(vendor_agrees=True,sun_rows=[v.source_ref(row(9,10))])]
    after,audit,_=screen([p],[row(1,4),row(2,6),row(9,10)])
    assert 'EXISTING_COMPETING_PLAUSIBLE_INTERPRETATION' in audit[0]['blockers']
    assert after[0]['sun_support_status']==v.REVIEW


def test_payment_conflict_preserved():
    p=parent();p['ims_source']['payment_type']='Direct Debit'
    after,audit,_=screen([p],[row(1,4),row(2,6)])
    assert audit[0]['blockers']==['PAYMENT_TYPE_CONFLICT']
    assert after[0]['sun_support_status']==v.REVIEW


def test_parent_net_and_exclusion_preserved():
    after,audit,_=screen([parent(allocation_net_passed=False)],[row(1,4),row(2,6)])
    assert audit[0]['accepted'] and after[0]['sun_support_status']==v.REVIEW
    assert 'INTERNAL_ALLOCATION_NET_FAILURE' in after[0]['reason_codes']
    after,audit,_=screen([parent(sun_eligible=False)],[row(1,4),row(2,6)])
    assert not audit and after[0]['sun_support_status']==v.REVIEW


def test_invalid_currency_and_missing_amount_block_whole_bucket():
    after,audit,_=screen([parent()],[row(1,4,currency='EUR'),row(2,6)])
    assert 'INVALID_SUN_EVIDENCE' in audit[0]['blockers'] and after[0]['sun_support_status']==v.REVIEW
    _,audit,_=screen([parent()],[row(1,4),row(2,6),dict(row(3,0),amount=None)])
    assert not audit
