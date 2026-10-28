"""Exclusive routing and preservation of the existing internal-control meaning."""
from copy import deepcopy
import pytest

from src.ascot import route_ims_evidence as routing
from src.ascot.verify_state_payments import verify_state_payments
from test_concur_evidence import parent,allocation,evidence
from test_verify_state_payments import row as state_row


def test_concur_owned_parent_never_reaches_state_verifier(monkeypatch):
    parents=[parent(),parent('P2','-200',payment_type='Direct Debit',source_description='New York agency',source_row='4')]
    allocations=[allocation(),allocation('B','P2','200',source_row='4')]
    original=deepcopy((parents,allocations));seen=[]
    def spy(residual,state,owned):
        seen.append(([p['transaction_id'] for p in residual],set(owned)))
        assert not ({p['transaction_id'] for p in residual}&set(owned))
        return verify_state_payments(residual,state,owned)
    monkeypatch.setattr(routing,'verify_state_payments',spy)
    result=routing.route_ims_evidence(parents,allocations,[evidence()],[state_row(amount='200')])
    assert seen==[(['P2'],{'P'})]
    assert [r['source_owner'] for r in result['records']]==['CONCUR','STATE_PAYMENTS']
    assert all(not r['needs_human_review'] for r in result['records'])
    assert result['records'][0]['state_payments_result'] is None
    assert (parents,allocations)==original


def test_passing_same_month_void_is_internal_only_and_blank():
    parents=[parent(cleared_status='same_month_void'),parent('P2','100',cleared_status='same_month_void')]
    result=routing.route_ims_evidence(parents,[],[],[])
    assert all(r['source_owner'] is None and not r['needs_human_review'] for r in result['records'])
    assert all(r['verification_basis']=='IMS_INTERNAL_VOID_CONTROL' for r in result['records'])


def test_internal_failure_remains_review_even_with_source_ownership():
    result=routing.route_ims_evidence([parent()],[allocation(amount='99')],[evidence()],[])
    record,=result['records']
    assert record['source_owner']=='CONCUR' and record['needs_human_review']
    assert 'INTERNAL_ALLOCATION_NET_FAILURE' in record['review_reason_codes']


def test_outstanding_requires_explicit_display_policy_and_is_never_matched():
    p=parent(cleared_status='outstanding',date_cleared_raw='Outstanding Check',cleared_dates='')
    for policy,expected in ((None,None),(False,False),(True,True)):
        result=routing.route_ims_evidence([p],[allocation()],[evidence()],[state_row()],outstanding_review=policy)
        record,=result['records']
        assert record['source_owner'] is None and record['needs_human_review'] is expected
        assert not record['concur_attempt']['attempted']
        assert not record['state_payments_result']['eligibility']


def test_source_inapplicability_is_not_review_when_concur_supported():
    record,=routing.route_ims_evidence([parent(payment_type='ACH')],[allocation()],[evidence()],[])['records']
    assert record['source_owner']=='CONCUR' and record['needs_human_review'] is False


def test_genuine_unresolved_needs_review_and_reuse_invariants_fail_loudly():
    result=routing.route_ims_evidence([parent()],[allocation()],[],[])
    assert result['records'][0]['needs_human_review'] is True
    records=[dict(ims_transaction_id='P',source_owner='CONCUR',evidence_refs=[dict(source_file='a',source_sheet='S',source_row='2')])]
    records+=deepcopy(records)
    with pytest.raises(ValueError,match='Duplicate accepted'):
        routing._unique_refs(records,'CONCUR')


def test_concur_ambiguity_does_not_force_review_when_state_supports_parent():
    p=parent(payment_type='Direct Debit')
    result=routing.route_ims_evidence([p],[allocation()],[evidence(),evidence('7')],[state_row()])
    record,=result['records']
    assert record['concur_attempt']['support_status']=='AMBIGUOUS'
    assert record['source_owner']=='STATE_PAYMENTS'
    assert record['verification_status']=='VERIFIED' and record['needs_human_review'] is False
