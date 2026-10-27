"""Safety/invariance checks for diagnostic-only benchmark experiments."""
from copy import deepcopy
import pytest
from src.ascot import verify_ims_sun as v
from data.validation.july_concur_benchmark.shadow_variants import run_variant


def parent(tid='P', amount='-100', **changes):
    return dict(dict(transaction_id=tid,accounting_period='2026-07',row_kind='source_transaction',
        source_workbook='ims.xlsx',source_sheet='AIC IMS',source_row='3',source_signed_amount=amount,
        source_description='Vendor Inc',workpaper_description_raw='Vendor Inc',payment_type='ACH',
        method='O',check_or_ref='',cleared_status='cleared',cleared_dates='2026/07/03',
        date_cleared_raw='2026/07/03',account_raw='100'),**changes)


def allocation(aid='A', tid='P', amount='100', **changes):
    return dict(dict(allocation_id=aid,transaction_id=tid,accounting_period='2026-07',
        allocation_amount_numeric=amount,account='100',cost_center='FINU',allocation_description='Vendor Inc',
        source_workbook='ims.xlsx',source_sheet='AIC IMS',source_row='3',allocation_position='source_row',backup=''),**changes)


def sun(row='6',amount='100',**changes):
    return dict(dict(source_file='sun.xlsx',source_sheet='Page1_1',source_row=row,accounting_period='2026-07',
        company='AIC',bank_account_name='AIC Disbursements (2693)',bank_account_code='13012085',
        amount=amount,account_code='100',cost_center='FINU',description='Vendor Inc',
        payment_type_raw='ACH',paid_date='2026-07-04',currency='USD',debit_credit='D',
        transaction_reference='invoice-A',line_description='Invoice'),**changes)


def test_shadow_does_not_mutate_production_or_input_records():
    p,a,s=[parent()],[allocation()],[sun()]
    before=deepcopy((p,a,s));bindings=(v.payment_agrees,v.allocation_candidates,v.sun_eligibility)
    baseline=v.verify_transactions(p,s,a)
    run_variant(p,s,a,payment=True,day_group=True,inherit_account=True,sibling_reference=True)
    assert (p,a,s)==before
    assert (v.payment_agrees,v.allocation_candidates,v.sun_eligibility)==bindings
    assert v.verify_transactions(p,s,a)==baseline


def test_whole_day_shadow_groups_different_invoice_references_without_subset_search():
    rows=[sun(amount='60'),sun('7','40',transaction_reference='invoice-B')]
    baseline,_=run_variant([parent()],rows,[allocation()])
    shadow,_=run_variant([parent()],rows,[allocation()],day_group=True)
    assert baseline[0]['sun_support_status']==v.REVIEW
    assert shadow[0]['sun_support_status']==v.SUPPORTED
    assert len(shadow[0]['matched_sun_rows'])==2
    rows.append(sun('8','999',transaction_reference='invoice-C'))
    shadow,_=run_variant([parent()],rows,[allocation()],day_group=True)
    assert shadow[0]['sun_support_status']==v.REVIEW


@pytest.mark.parametrize('changes',[dict(paid_date='2026-07-05'),dict(account_code='other'),
                                  dict(cost_center='other'),dict(payment_type_raw='Wire'),dict(source_file='other.xlsx')])
def test_day_shadow_never_combines_different_bucket_attributes(changes):
    rows=[sun(amount='60'),sun('7','40',transaction_reference='invoice-B',**changes)]
    r,_=run_variant([parent()],rows,[allocation()],day_group=True)
    assert r[0]['sun_support_status']==v.REVIEW


def test_invoice_group_and_identical_day_group_are_not_duplicate_rivals():
    rows=[sun(amount='60'),sun('7','40')]
    r,_=run_variant([parent()],rows,[allocation()],day_group=True)
    assert r[0]['sun_support_status']==v.SUPPORTED
    assert len(r[0]['allocations'][0]['candidate_combinations'])==1


def test_electronic_equivalence_shadow_preserves_check_identity():
    r,_=run_variant([parent(payment_type='Direct Debit')],[sun()],[allocation()],payment=True)
    assert r[0]['sun_support_status']==v.SUPPORTED
    r,_=run_variant([parent(payment_type='Check',check_or_ref='4447')],
        [sun(payment_type_raw='4448')],[allocation()],payment=True)
    assert r[0]['sun_support_status']==v.REVIEW
    r,_=run_variant([parent(payment_type='Wire')],[sun()],[allocation()],payment=True)
    assert r[0]['sun_support_status']==v.REVIEW


def test_inheritance_only_derives_blank_supplemental_account_in_balanced_population():
    a=[allocation(amount='60'),allocation('B',amount='40',account='',allocation_position='supplemental_row')]
    rows=[sun(amount='60'),sun('7','40')]
    r,derived=run_variant([parent()],rows,a,inherit_account=True)
    assert r[0]['sun_support_status']==v.SUPPORTED
    assert derived==[dict(allocation_id='B',original_account='',derived_account='100')]
    assert a[1]['account']==''
    r,derived=run_variant([parent(amount='-101')],rows,a,inherit_account=True)
    assert not derived and r[0]['sun_support_status']==v.REVIEW
    a[1]['allocation_position']='source_row'
    _,derived=run_variant([parent()],rows,a,inherit_account=True)
    assert not derived


def test_sibling_reference_uses_explicit_invoice_not_date_or_processing_order():
    a=[allocation(amount='1'),allocation('B',amount='130',account='200')]
    rows=[sun(amount='1'),sun('7','130',account_code='200'),sun('8','1',transaction_reference='invoice-B')]
    baseline,_=run_variant([parent(amount='-131')],rows,a)
    shadow,_=run_variant([parent(amount='-131')],rows,a,sibling_reference=True)
    assert baseline[0]['sun_support_status']==v.REVIEW
    assert shadow[0]['sun_support_status']==v.SUPPORTED
    reversed_result,_=run_variant([parent(amount='-131')],rows[::-1],a[::-1],sibling_reference=True)
    assert reversed_result==shadow


def test_shadow_still_enforces_two_pass_reuse_and_parent_net_zero():
    p=[parent(),parent('P2')];a=[allocation(),allocation('B','P2')]
    r,_=run_variant(p,[sun()],a,payment=True,day_group=True,sibling_reference=True)
    assert all('SUN_ROW_REUSE_CONFLICT' in p['reason_codes'] for p in r)
    r,_=run_variant([parent(amount='-101')],[sun()],[allocation()],payment=True,day_group=True)
    assert r[0]['reason_codes']==['INTERNAL_ALLOCATION_NET_FAILURE']


def test_shadow_never_admits_same_month_void():
    r,_=run_variant([parent(cleared_status='same_month_void')],[sun()],[allocation()],
                   payment=True,day_group=True,inherit_account=True,sibling_reference=True)
    assert not r[0]['sun_eligible'] and not r[0]['sun_evidence_attempted']
    assert r[0]['sun_support_status']==v.NOT_APPLICABLE
