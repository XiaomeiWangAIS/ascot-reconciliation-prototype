"""Standalone State Payments -> canonical IMS parent verification, rules 1.1.

Uncontested single-line evidence first; complete residual state/date groups
second; globally unique residual groups for state-unavailable parents third.
No Filing logic, accounting-dimension veto, tolerance or routing calls.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date
from decimal import Decimal

from .sanitize_state_payments import decimal_cents, source_ref
from .state_payments_state import extract_state, STATE_IDENTIFIED

RULES_VERSION='STATE_PAYMENTS_1.1'
SUPPORTED='SUPPORTED_BY_STATE_PAYMENTS'
DIRECT='STATE_SINGLE_LINE_AMOUNT'
GLOBAL_DIRECT='UNIQUE_SINGLE_LINE_AMOUNT_NO_STATE'
GROUP='STATE_DATE_GROUP_AMOUNT'
GLOBAL_GROUP='UNIQUE_STATE_DATE_GROUP_AMOUNT_NO_STATE'
NORMAL_KINDS=frozenset(('source_transaction','source_transaction_inherited_metadata'))


def _empty(value):
    return value is None or isinstance(value,str) and not value.strip()


def eligibility(parent,concur_owned_ids):
    """Exclude ownership first; preserve canonical lifecycle/status distinctions.

    Genuine blank clearing is not an explicit excluded status. This parent-only
    verifier does not claim allocation/internal-control correctness.
    """
    if parent['transaction_id'] in concur_owned_ids: return False,'CONCUR_OWNED',None
    if str(parent.get('payment_type') or '').strip().casefold()!='direct debit':
        return False,'NOT_DIRECT_DEBIT',None
    status=parent.get('cleared_status')
    if status=='same_month_void': return False,'SAME_MONTH_VOID',None
    if status=='outstanding': return False,'OUTSTANDING',None
    if parent.get('row_kind') not in NORMAL_KINDS or str(parent.get('method') or '').strip().casefold()=='v':
        return False,'NOT_NORMAL_IMS_PARENT',None
    if str(parent.get('source_description') or '').strip().casefold()=='void':
        return False,'NOT_NORMAL_IMS_PARENT',None
    if status=='blank':
        if not all(k in parent and _empty(parent[k]) for k in ('date_cleared_raw','cleared_dates')):
            return False,'INVALID_BLANK_CLEARING',None
    elif status in ('cleared','multiple_cleared_dates'):
        tokens=str(parent.get('cleared_dates') or '').split('|')
        try:
            dates=[date.fromisoformat(t.strip().replace('/','-')) for t in tokens]
        except ValueError:
            return False,'INVALID_CLEARING_DATES',None
        if status=='cleared' and len(set(dates))!=1:
            return False,'INVALID_CLEARING_DATES',None
        if status=='multiple_cleared_dates' and len(dates)<2:
            return False,'INVALID_CLEARING_DATES',None
    else:
        return False,'EXCLUDED_LIFECYCLE_STATUS',None
    try: signed=decimal_cents(parent.get('source_signed_amount'))
    except ValueError: return False,'INVALID_IMS_PAYMENT_AMOUNT',None
    if signed>=0: return False,'NOT_IMS_CASH_OUTFLOW',None
    return True,'ELIGIBLE_DIRECT_DEBIT_PARENT',-signed


def _validate_inputs(parents,rows,company):
    ids=[p['transaction_id'] for p in parents]
    if any(not tid for tid in ids) or len(set(ids))!=len(ids):
        raise ValueError('Canonical IMS parent identifiers must be unique and nonempty')
    row_ids=[r['state_payment_row_id'] for r in rows]
    provenance=[(r['source_sha256'],r['source_sheet'],str(r['source_row'])) for r in rows]
    if any(not rid for rid in row_ids) or len(set(row_ids))!=len(row_ids) or len(set(provenance))!=len(provenance):
        raise ValueError('State Payments evidence identifiers/provenance must be unique')
    periods={p.get('accounting_period') for p in parents}|{r.get('accounting_period') for r in rows}
    if periods and (None in periods or '' in periods or len(periods)!=1):
        raise ValueError('Supply one aligned company/accounting-period source snapshot per call')
    for row in rows:
        if row['company']!=company: raise ValueError('Supply only the requested company source snapshot')
        if not isinstance(row.get('state'),str) or len(row['state'])!=2 or not row['state'].isalpha() or row['state']!=row['state'].upper():
            raise ValueError('Invalid canonical State Payments state code')
        decimal_cents(row['total'])
        if row.get('payment_date') is not None:
            if not row['payment_date']: raise ValueError('Canonical undated rows must use None')
            parsed=date.fromisoformat(row['payment_date'])
            if parsed.strftime('%Y-%m')!=row['accounting_period']:
                raise ValueError('Source date outside declared source period')


def _candidate(method,rows):
    ordered=sorted(rows,key=lambda r:r['state_payment_row_id'])
    return dict(match_method=method,state_payment_state=ordered[0]['state'],
        state_payment_date=ordered[0].get('payment_date'),
        state_payment_group_sum=str(sum((decimal_cents(r['total']) for r in ordered),Decimal('0.00'))),
        evidence_source_rows=[source_ref(r) for r in ordered])


def verify_state_payments(ims_parents,state_payments,concur_owned_ims_ids,*,company='AIC'):
    """Return one source result per supplied canonical parent (including skips).

    Each call uses a single explicit company/period source snapshot. Global
    amount uniqueness means every available row in that snapshot, all states,
    dates and channels. Supply completed upstream Concur ownership IDs; this
    function never runs Concur or the coordinator. Inputs are never mutated.
    """
    if state_payments is None: raise TypeError('Sanitized State Payments source is unavailable')
    if concur_owned_ims_ids is None: raise TypeError('Explicit Concur-owned IMS IDs are required')
    owned=frozenset(concur_owned_ims_ids)
    _validate_inputs(ims_parents,state_payments,company)
    rows=sorted(state_payments,key=lambda r:r['state_payment_row_id'])
    results={};direct={};direct_claims=defaultdict(set)
    eligible=[];reasons=defaultdict(set)
    for p in ims_parents:
        tid=p['transaction_id'];applicable,basis,amount=eligibility(p,owned)
        result=dict(rules_version=RULES_VERSION,ims_transaction_id=tid,eligibility=applicable,
            eligibility_reason=basis,raw_description=p.get('source_description'),
            state_extraction_status='NOT_EVALUATED',extracted_state=None,state_mapping_basis=[],
            ims_payment_amount=str(amount) if amount is not None else None,
            support_status='UNRESOLVED' if applicable else 'NOT_APPLICABLE',match_method=None,
            state_payment_state=None,state_payment_date=None,state_payment_group_sum=None,
            evidence_source_rows=[],evidence_rows=[],reason_codes=[] if applicable else [basis],
            single_line_candidates=[],state_date_candidates=[],residual_state_date_groups=[],
            undated_state_evidence=[],stage_2_attempted=False,stage_3_attempted=False,
            global_state_date_candidates=[],residual_global_state_date_groups=[],
            undated_global_evidence=[])
        results[tid]=result
        if not applicable: continue
        result.update(extract_state(p.get('source_description')))
        eligible.append(tid)
        state=result['extracted_state'];known=result['state_extraction_status']==STATE_IDENTIFIED
        method=DIRECT if known else GLOBAL_DIRECT
        matches=[r for r in rows if (not known or r['state']==state) and decimal_cents(r['total'])==amount]
        direct[tid]=matches
        result['single_line_candidates']=[_candidate(method,[r]) for r in matches]
        for r in matches: direct_claims[r['state_payment_row_id']].add(tid)
        if len(matches)>1:
            reasons[tid].add('MULTIPLE_SINGLE_LINE_MATCHES' if known else 'MULTIPLE_GLOBAL_SINGLE_LINE_MATCHES')
    # All Stage 1 claims exist before any row is consumed, including ambiguous
    # rivals. A globally nonunique amount never becomes unique by greedily
    # allocating one of its rivals to a more specific parent.
    used={}
    for tid in eligible:
        matches=direct[tid]
        if any(len(direct_claims[r['state_payment_row_id']])>1 for r in matches):
            reasons[tid].add('EVIDENCE_REUSE_CONFLICT')
        if len(matches)==1 and not reasons[tid]:
            row=matches[0];rid=row['state_payment_row_id'];used[rid]=tid
            method=DIRECT if results[tid]['state_extraction_status']==STATE_IDENTIFIED else GLOBAL_DIRECT
            results[tid].update(_candidate(method,[row]),support_status=SUPPORTED,evidence_rows=[deepcopy(row)])
    residual=[r for r in rows if r['state_payment_row_id'] not in used]
    groups=defaultdict(list);undated=defaultdict(list)
    for r in residual:
        if r.get('payment_date') is None: undated[r['state']].append(r)
        else: groups[(r['state'],r['payment_date'])].append(r)
    nets={};group_claims=defaultdict(set)
    for tid in eligible:
        result=results[tid]
        if result['support_status']==SUPPORTED: continue
        if result['state_extraction_status']!=STATE_IDENTIFIED:
            if not reasons[tid]: reasons[tid].add('NO_GLOBAL_SINGLE_LINE_AMOUNT_MATCH')
            continue
        result['stage_2_attempted']=True
        state=result['extracted_state'];target=decimal_cents(result['ims_payment_amount'])
        result['undated_state_evidence']=[source_ref(r) for r in undated[state]]
        if undated[state]: reasons[tid].add('UNDATED_STATE_EVIDENCE_COMPLETENESS_UNCERTAIN')
        matches=[]
        for key,component_rows in sorted(groups.items()):
            if key[0]!=state: continue
            candidate=_candidate(GROUP,component_rows)
            result['residual_state_date_groups'].append(candidate)
            if decimal_cents(candidate['state_payment_group_sum'])==target:
                matches.append(key);group_claims[key].add(tid)
                result['state_date_candidates'].append(candidate)
        nets[tid]=matches
        if len(matches)>1: reasons[tid].add('MULTIPLE_STATE_DATE_MATCHES')
        if not matches and not reasons[tid]: reasons[tid].add('NO_STATE_DATE_AMOUNT_MATCH')
    # Disputed direct rows stay in the COMPLETE residual totals, but cannot be
    # assigned to another parent through a backdoor aggregate. Do not remove
    # them to engineer a sum, and do not let a fallback erase direct ambiguity.
    for tid,matches in nets.items():
        for key in matches:
            contenders=set(group_claims[key])-{tid}
            for row in groups[key]:
                contenders.update(direct_claims[row['state_payment_row_id']]-{tid})
            if contenders:
                reasons[tid].add('EVIDENCE_REUSE_CONFLICT')
                for other in contenders: reasons[other].add('EVIDENCE_REUSE_CONFLICT')
    for tid,matches in nets.items():
        if len(matches)==1 and not reasons[tid]:
            component_rows=groups[matches[0]]
            for r in component_rows:
                rid=r['state_payment_row_id']
                if rid in used: raise AssertionError('State Payments evidence reuse')
                used[rid]=tid
            results[tid].update(_candidate(GROUP,component_rows),support_status=SUPPORTED,
                evidence_rows=deepcopy(sorted(component_rows,key=lambda r:r['state_payment_row_id'])))
    # Stage 3 is weaker than known-state groups: finish Stage 2 adjudication
    # and consumption before constructing this new residual source partition.
    global_groups=defaultdict(list);global_undated=defaultdict(list)
    for row in rows:
        if row['state_payment_row_id'] in used: continue
        if row.get('payment_date') is None: global_undated[row['state']].append(row)
        else: global_groups[(row['state'],row['payment_date'])].append(row)
    # Carry unresolved stronger claims forward; they are not consumed or erased.
    known_group_row_claims=defaultdict(set)
    for tid,keys in nets.items():
        for key in keys:
            for row in groups[key]:
                if row['state_payment_row_id'] not in used:
                    known_group_row_claims[row['state_payment_row_id']].add(tid)
    global_nets={};global_group_claims=defaultdict(set)
    for tid in eligible:
        result=results[tid]
        if result['support_status']==SUPPORTED or result['state_extraction_status']==STATE_IDENTIFIED:
            continue
        result['stage_3_attempted']=True
        # A failed earlier search is not a blocker; genuine earlier ambiguity
        # or ownership conflict remains sticky, just as for known-state fallback.
        reasons[tid].discard('NO_GLOBAL_SINGLE_LINE_AMOUNT_MATCH')
        target=decimal_cents(result['ims_payment_amount']);matches=[]
        result['undated_global_evidence']=[source_ref(row) for state in sorted(global_undated)
            for row in global_undated[state]]
        for key,component_rows in sorted(global_groups.items()):
            candidate=_candidate(GLOBAL_GROUP,component_rows)
            result['residual_global_state_date_groups'].append(candidate)
            if decimal_cents(candidate['state_payment_group_sum'])!=target: continue
            matches.append(key);global_group_claims[key].add(tid)
            result['global_state_date_candidates'].append(candidate)
            # Unrelated states' undated rows do not block a complete candidate.
            # Missing-date evidence for the candidate state does block it.
            if global_undated[key[0]]:
                reasons[tid].add('UNDATED_STATE_EVIDENCE_COMPLETENESS_UNCERTAIN')
        global_nets[tid]=matches
        if len(matches)>1: reasons[tid].add('MULTIPLE_GLOBAL_STATE_DATE_MATCHES')
        if not matches and not reasons[tid]: reasons[tid].add('NO_GLOBAL_STATE_DATE_AMOUNT_MATCH')
    for tid,matches in global_nets.items():
        for key in matches:
            contenders=set(global_group_claims[key])-{tid}
            for row in global_groups[key]:
                rid=row['state_payment_row_id']
                contenders.update(direct_claims[rid]-{tid})
                contenders.update(known_group_row_claims[rid]-{tid})
            if contenders:
                reasons[tid].add('EVIDENCE_REUSE_CONFLICT')
                for other in contenders: reasons[other].add('EVIDENCE_REUSE_CONFLICT')
    for tid,matches in global_nets.items():
        if len(matches)==1 and not reasons[tid]:
            component_rows=global_groups[matches[0]]
            for row in component_rows:
                rid=row['state_payment_row_id']
                if rid in used: raise AssertionError('State Payments Stage 3 evidence reuse')
                used[rid]=tid
            # Source jurisdiction/date are populated separately. Description
            # extraction status, extracted_state and mapping basis are untouched.
            results[tid].update(_candidate(GLOBAL_GROUP,component_rows),support_status=SUPPORTED,
                evidence_rows=deepcopy(sorted(component_rows,key=lambda r:r['state_payment_row_id'])))
    for tid in eligible:
        result=results[tid]
        if result['support_status']==SUPPORTED:
            if reasons[tid]: raise AssertionError('Supported State Payments parent has unresolved competing claims')
            continue
        result['reason_codes']=sorted(reasons[tid])
        result['support_status']='AMBIGUOUS' if reasons[tid]&{
            'MULTIPLE_SINGLE_LINE_MATCHES','MULTIPLE_GLOBAL_SINGLE_LINE_MATCHES',
            'MULTIPLE_STATE_DATE_MATCHES','MULTIPLE_GLOBAL_STATE_DATE_MATCHES','EVIDENCE_REUSE_CONFLICT'} else 'UNRESOLVED'
    output=[results[p['transaction_id']] for p in ims_parents]
    refs=[ref['state_payment_row_id'] for r in output if r['support_status']==SUPPORTED for ref in r['evidence_source_rows']]
    assert len(refs)==len(set(refs))==len(used)
    assert not any(r['support_status']==SUPPORTED and r['ims_transaction_id'] in owned for r in output)
    return output


def summarize(results):
    counts=Counter(r['match_method'] for r in results if r['support_status']==SUPPORTED)
    return dict(ims_parents=len(results),eligible=sum(r['eligibility'] for r in results),
        supported=sum(counts.values()),by_method=dict(sorted(counts.items())),
        ambiguous=sum(r['support_status']=='AMBIGUOUS' for r in results),
        unresolved=sum(r['support_status']=='UNRESOLVED' for r in results),
        ineligible=sum(not r['eligibility'] for r in results),
        evidence_reuse_conflicts=sum('EVIDENCE_REUSE_CONFLICT' in r['reason_codes'] for r in results),
        accepted_evidence_rows=sum(len(r['evidence_source_rows']) for r in results))
