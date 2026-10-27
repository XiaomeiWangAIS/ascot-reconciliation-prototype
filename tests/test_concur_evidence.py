"""Current parent-payment facade contracts; frozen fixture for history only."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
from types import ModuleType

import pytest

from src.ascot import concur_evidence as facade
from src.ascot import verify_ims_sun as current

BASELINE_SHA = 'b1e40b61013a061adbd55c09933080409d132465'


def parent(tid='P', amount='-100', **kw):
    return dict(dict(transaction_id=tid, row_kind='source_transaction', accounting_period='2026-07',
        source_workbook='ims.xlsx', source_sheet='AIC IMS', source_row='3', source_signed_amount=amount,
        source_description='Vendor, Inc.', transaction_datetime='2026-07-01',
        cleared_status='cleared', cleared_dates='2026/07/03', date_cleared_raw='2026/07/03',
        payment_type='ACH', check_or_ref='', account_raw='100'), **kw)


def allocation(aid='A', tid='P', amount='100', **kw):
    return dict(dict(allocation_id=aid, transaction_id=tid, accounting_period='2026-07',
        source_workbook='ims.xlsx', source_sheet='AIC IMS', source_row='3',
        allocation_amount_numeric=amount, account='100', cost_center='FINU',
        allocation_description='Vendor Inc', allocation_position='source_row', backup=''), **kw)


def evidence(n='6', amount='100', **kw):
    return dict(dict(source_file='sun.xlsx', source_sheet='Page1_1', source_row=n,
        accounting_period='2026-07', description='Vendor Inc', amount=amount,
        account_code='100', cost_center='FINU', company='AIC',
        bank_account_name='AIC Disbursements (2693)', bank_account_code='13012085',
        currency='USD', debit_credit='D', paid_date='2026-07-02',
        payment_type_raw='ACH', transaction_reference='invoice'), **kw)


@pytest.fixture(scope='module')
def frozen():
    source = subprocess.check_output(['git', 'show', f'{BASELINE_SHA}:src/ascot/verify_ims_sun.py'])
    # A clean-room module from the frozen Git object; no monkey patch of current logic.
    module = ModuleType('frozen_v6_2_verifier')
    exec(compile(source, f'{BASELINE_SHA}:verify_ims_sun.py', 'exec'), module.__dict__)
    return module


def case(name):
    p, s, a = [parent()], [evidence()], [allocation()]
    if name == 'none':
        s = []
    elif name == 'ambiguous':
        s += [evidence('7', transaction_reference='other')]
    elif name == 'reuse':
        p += [parent('P2', payment_type='Wire')]
        a += [allocation('B', 'P2')]
    elif name in ('partial', 'partial_ambiguous'):
        a = [allocation(amount='60'), allocation('B', amount='40')]
        s = [evidence(amount='60')]
        if name == 'partial_ambiguous':
            s += [evidence('7', '40', transaction_reference='second'), evidence('8', '40', transaction_reference='third')]
    elif name == 'net_failure':
        p = [parent(amount='-101')]
    elif name == 'void':
        p = [parent(cleared_status='same_month_void'), parent('P2', '100', cleared_status='same_month_void')]
        a += [allocation('B', 'P2', '-100')]
    elif name == 'void_failure':
        p = [parent(cleared_status='same_month_void')]
    elif name == 'outstanding':
        p = [parent(cleared_status='outstanding', cleared_dates='', date_cleared_raw='Outstanding ACH')]
    elif name == 'blank':
        p = [parent(cleared_status='blank', cleared_dates='', date_cleared_raw='')]
    elif name == 'payment':
        p = [parent(payment_type='Direct Debit')]
    elif name == 'inheritance':
        a = [allocation(amount='60'), allocation('B', amount='40', account='',
            cost_center='ENGU', source_row='4', allocation_position='supplemental_row')]
        s = [evidence(amount='60', total_amount='100'), evidence('7', '40', cost_center='ENGU', total_amount='100')]
    return p, s, a



@pytest.mark.parametrize('name,status,coverage', [
    ('full','SUPPORTED','FULL'), ('none','NOT_SUPPORTED','NONE'),
    ('ambiguous','AMBIGUOUS','NONE'), ('reuse','AMBIGUOUS','NONE'),
    ('partial','NOT_SUPPORTED','NONE'), ('partial_ambiguous','NOT_SUPPORTED','NONE'),
    ('net_failure','NOT_SUPPORTED','NONE'), ('payment','SUPPORTED','FULL'),
    ('void','NOT_APPLICABLE','NONE'), ('void_failure','NOT_APPLICABLE','NONE'),
    ('outstanding','NOT_APPLICABLE','NONE'), ('blank','SUPPORTED','FULL'),
    ('inheritance','SUPPORTED','FULL')])
def test_source_mapping(name,status,coverage):
    parents,sun,lines=case(name); before=deepcopy((parents,sun,lines))
    result=facade.verify_concur_evidence(parents,sun,lines)
    assert (parents,sun,lines)==before
    for attempt in result['attempts']:
        assert (attempt['support_status'],attempt['coverage'])==(status,coverage)
        assert attempt['source_rules_version']=='7.0'
        detail=result['detailed_results'][attempt['detailed_result_ref']]
        assert detail in result['legacy_results']
        assert attempt['applicable']==detail['sun_eligible']
        assert attempt['attempted']==detail['sun_evidence_attempted']


def test_parent_relationships_serialization_provenance_and_stable_ids():
    parents,sun,lines=case('inheritance')
    result=facade.verify_concur_evidence(parents,sun,lines)
    assert json.loads(json.dumps(result,allow_nan=False))==result
    assert result==facade.verify_concur_evidence(parents,list(reversed(sun)),list(reversed(lines)))
    attempt,=result['attempts']; ref,=attempt['relationship_refs']
    relation=result['relationships'][ref]
    assert relation['target_grain']=='IMS_PARENT_PAYMENT'
    assert relation['covered_allocation_ids']==[]
    assert relation['matching_method']=='VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT'
    assert Decimal(relation['amount_difference'])==0
    assert len(relation['evidence_rows'])==2
    changed=deepcopy(sun);changed[0]['source_file']='other.xlsx'
    assert facade.verify_concur_evidence(parents,changed,lines)['attempts'][0]['detailed_result_ref']!=attempt['detailed_result_ref']


def test_parent_support_is_independent_of_allocation_net_and_dimensions():
    p,s,a=case('full');a[0]['allocation_amount_numeric']='99'
    result=facade.verify_concur_evidence(p,s,a)
    attempt,=result['attempts']
    assert (attempt['support_status'],attempt['coverage'])==('SUPPORTED','FULL')
    relation=result['relationships'][attempt['relationship_refs'][0]]
    assert not relation['parent_allocation_net_passed']
    assert relation['covered_allocation_ids']==[]


def test_projection_retains_ambiguous_parent_interpretations():
    result=facade.verify_concur_evidence(*case('ambiguous'))
    attempt,=result['attempts']
    detail=result['detailed_results'][attempt['detailed_result_ref']]
    assert len(detail['payment_candidates'])==2
    assert not attempt['relationship_refs'] and not attempt['evidence_refs']


def test_unavailable_and_execution_errors_never_become_no_support():
    with pytest.raises(TypeError,match='unavailable'):
        facade.verify_concur_evidence([parent()],None,[allocation()])
    with pytest.raises(ValueError,match='identifiers'):
        facade.verify_concur_evidence([parent(),parent()],[],[allocation()])
    assert facade.verify_concur_evidence([parent()],[],[allocation()])['attempts'][0]['support_status']=='NOT_SUPPORTED'
    assert facade.verify_concur_evidence([],[],[])['attempts']==[]


def test_historical_frozen_baseline_remains_reproducible(frozen):
    # History is a reproducibility witness, never production parity acceptance.
    assert frozen.RULES_VERSION=='6.2' and current.RULES_VERSION=='7.0'
    assert frozen.verify_transactions(*case('payment'))[0]['sun_support_status']!='SUPPORTED'
    assert facade.verify_concur_evidence(*case('payment'))['attempts'][0]['support_status']=='SUPPORTED'
