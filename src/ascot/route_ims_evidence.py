"""Concur-first, exclusive-source orchestration. No matching rules live here."""
from copy import deepcopy
from collections import Counter

from . import verify_ims_transactions as concur_coordinator
from .verify_state_payments import verify_state_payments,SUPPORTED as STATE_SUPPORTED


class ReviewPolicyRequired(ValueError):
    pass


def _unique_refs(records,source):
    refs=[];claimed={}
    for r in records:
        if r['source_owner']!=source:continue
        for ref in r['evidence_refs']:
            key=(ref['source_file'],ref['source_sheet'],str(ref['source_row']))
            if key in claimed:raise ValueError(f'Duplicate accepted {source} evidence {key}: {claimed[key]} / {r["ims_transaction_id"]}')
            claimed[key]=r['ims_transaction_id'];refs.append(deepcopy(ref))
    return sorted(refs,key=lambda r:(r['source_file'],r['source_sheet'],int(r['source_row'])))


def route_ims_evidence(parents,allocations,concur_rows,state_rows,*,outstanding_review=None):
    """Run the unchanged Concur batch, then only residual IMS through State.

    outstanding_review is an explicit business display policy, not a source
    applicability/matching setting. None leaves those review decisions pending.
    The assembler refuses to publish a workbook with pending review decisions.
    """
    if outstanding_review is not None and not isinstance(outstanding_review,bool):
        raise ValueError('outstanding_review must be an explicit bool or None')
    concur=concur_coordinator.verify_ims_transactions(parents,concur_rows,allocations)
    original=concur['records']
    supported={r['ims_transaction_id'] for r in original
        if r['evidence_attempts']['CONCUR']['support_status']=='SUPPORTED'}
    residual=[p for p in parents if p['transaction_id'] not in supported]
    state=verify_state_payments(residual,state_rows,supported)
    state_by={r['ims_transaction_id']:r for r in state}
    if len(state_by)!=len(state) or set(state_by)!={p['transaction_id'] for p in residual}:
        raise ValueError('State Payments residual-population conservation failed')
    state_owned={tid for tid,r in state_by.items() if r['support_status']==STATE_SUPPORTED}
    if supported & state_owned:raise ValueError('Double source ownership')
    records=[]
    concur_by_ref={(r['source_file'],r['source_sheet'],str(r['source_row'])):r for r in concur_rows}
    parent_by={p['transaction_id']:p for p in parents}
    for record in original:
        tid=record['ims_transaction_id'];p=parent_by[tid]
        controls=deepcopy(record['internal_controls'])
        failed=[c for c in controls if c['applicable'] and c['status']!='PASSED']
        owner='CONCUR' if tid in supported else 'STATE_PAYMENTS' if tid in state_owned else None
        attempt=record['evidence_attempts']['CONCUR']
        sp=state_by.get(tid)
        internal_void=(record['overall_verification']['verification_basis']=='IMS_INTERNAL_VOID_CONTROL')
        verified=not failed and (owner is not None or internal_void)
        reasons=sorted({reason for c in failed for reason in c['reason_codes']})
        deferred=p['cleared_status']=='outstanding'
        if verified:review=False
        elif deferred:
            review=outstanding_review
            reasons.append('OUTSTANDING_REVIEW_POLICY_PENDING' if review is None else
                'OUTSTANDING_REQUIRES_REVIEW' if review else 'OUTSTANDING_DEFERRED')
        else:
            review=True
            if owner is None:reasons.append('NO_ACCEPTED_SUPPORT_FROM_CURRENT_SOURCES')
        refs=deepcopy(attempt['evidence_refs'] if owner=='CONCUR' else sp['evidence_source_rows'] if owner=='STATE_PAYMENTS' else [])
        if owner=='CONCUR':
            for ref in refs:
                sha=concur_by_ref[(ref['source_file'],ref['source_sheet'],str(ref['source_row']))].get('source_sha256')
                if sha:ref['source_sha256']=sha
        records.append(dict(ims_transaction_id=tid,ims_source=deepcopy(p),source_owner=owner,
            internal_controls=controls,lifecycle=deepcopy(record['lifecycle']),
            verification_status='VERIFIED' if verified else 'UNRESOLVED',
            verification_basis=owner or 'IMS_INTERNAL_VOID_CONTROL' if verified else None,
            needs_human_review=review,review_reason_codes=sorted(set(reasons)),
            concur_attempt=deepcopy(attempt),state_payments_result=deepcopy(sp),
            evidence_refs=refs))
    concur_refs=_unique_refs(records,'CONCUR');state_refs=_unique_refs(records,'STATE_PAYMENTS')
    if len(records)!=len(parents) or len({r['ims_transaction_id'] for r in records})!=len(parents):
        raise ValueError('IMS routing population conservation failed')
    return dict(records=records,concur=concur,state_payments=state,
        concur_evidence_refs=concur_refs,state_payment_evidence_refs=state_refs,
        source_ownership_counts={source:sum((r['source_owner'] or 'NONE')==source for r in records)
            for source in ('CONCUR','STATE_PAYMENTS','NONE')},
        internal_only_verified=sum(r['verification_basis']=='IMS_INTERNAL_VOID_CONTROL' for r in records),
        review_counts=dict(flagged=sum(r['needs_human_review'] is True for r in records),
            blank=sum(r['needs_human_review'] is False for r in records),
            pending=sum(r['needs_human_review'] is None for r in records)),
        state_payment_input_ids=[p['transaction_id'] for p in residual],
        outstanding_review_policy=outstanding_review)
