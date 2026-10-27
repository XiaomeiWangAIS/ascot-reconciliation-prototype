"""CURRENT LOCKED DESIGN: vendor-first parent payment reconstruction.

Direct reservations and complete residual date groups are audited simultaneously.
No allocation, payment-method or IMS-date identity veto; no subset selection.
"""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from . import verify_ims_sun as v

DIRECT = 'DIRECT_VENDOR_AMOUNT'
NETTED = 'VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT'

def normalized_vendor(row):
    return v.identity(row.get('description'))


def candidate(method, rows, target):
    total = sum((v.money(r['amount']) for r in rows), Decimal(0))
    return dict(method=method, source_rows=deepcopy(rows), amount_sum=str(total),
        difference=str(total-target), evidence_refs=[v.source_ref(r) for r in rows])


def reconstruct(parents, population):
    """All claims adjudicated simultaneously; no parent-order assignment."""
    pp = sorted(parents, key=lambda p: p['ims_transaction_id'])
    rows = sorted(population, key=v.row_key)
    if len({p['ims_transaction_id'] for p in pp}) != len(pp): raise ValueError('IMS identifiers must be unique')
    if len({v.row_key(r) for r in rows}) != len(rows): raise ValueError('Concur source provenance must be unique')
    direct, claims = {}, defaultdict(set)
    for p in pp:
        tid = p['ims_transaction_id']; target = v.money(p['ims_amount'])
        if target is None or target <= 0: raise ValueError('Parent payment target must be positive')
        direct[tid] = [r for r in rows if p['normalized_vendor'] and normalized_vendor(r) == p['normalized_vendor']
            and v.close_amount(v.money(r['amount']), target)]
        for r in direct[tid]: claims[v.row_key(r)].add(tid)
    provisional = {p['ims_transaction_id']: direct[p['ims_transaction_id']][0]
        for p in pp if len(direct[p['ims_transaction_id']]) == 1
        and len(claims[v.row_key(direct[p['ims_transaction_id']][0])]) == 1}
    reserved = {v.row_key(r): tid for tid, r in provisional.items()}
    buckets, original_buckets = defaultdict(list), defaultdict(list)
    for r in rows:
        paid = v.parsed_date(r.get('paid_date'))
        if not paid or not normalized_vendor(r): continue
        key = (normalized_vendor(r), paid.isoformat())
        original_buckets[key].append(r)
        if v.row_key(r) not in reserved: buckets[key].append(r)
    nets, bucket_claims = {}, defaultdict(set)
    for p in pp:
        tid = p['ims_transaction_id']; target = v.money(p['ims_amount'])
        nets[tid] = []
        # Include provisional direct targets in the ambiguity audit, but not
        # greedy reallocation. An equally plausible unused net group blocks them.
        for key, rr in sorted(buckets.items()):
            amounts = [v.money(r['amount']) for r in rr]
            if key[0] != p['normalized_vendor'] or len(rr) < 2 or any(x is None for x in amounts): continue
            if v.close_amount(sum(amounts, Decimal(0)), target):
                nets[tid].append(key); bucket_claims[key].add(tid)
    # Audit overlap between unresolved direct interpretations and netted groups.
    # A disputed direct row is not free evidence merely because no direct
    # claimant received support; plausible claims must remain visible.
    cross_conflicts = defaultdict(set)
    for key, owners in bucket_claims.items():
        for row in buckets[key]:
            for direct_owner in claims[v.row_key(row)]:
                for net_owner in owners - {direct_owner}:
                    cross_conflicts[direct_owner].add(net_owner)
                    cross_conflicts[net_owner].add(direct_owner)
    cases = []
    for p in pp:
        tid = p['ims_transaction_id']; target = v.money(p['ims_amount'])
        dd, nn = direct[tid], nets[tid]
        reasons = []
        if cross_conflicts[tid]: reasons.append('DIRECT_NETTED_EVIDENCE_REUSE_CONFLICT')
        if len(dd) > 1: reasons.append('MULTIPLE_DIRECT_ROWS')
        if any(len(claims[v.row_key(r)]) > 1 for r in dd): reasons.append('DIRECT_EVIDENCE_REUSE_CONFLICT')
        if len(nn) > 1: reasons.append('MULTIPLE_MATCHING_DATE_BUCKETS')
        if any(len(bucket_claims[k]) > 1 for k in nn): reasons.append('NETTED_EVIDENCE_REUSE_CONFLICT')
        if dd and nn: reasons.append('DIRECT_VERSUS_NETTED_INTERPRETATIONS')
        interpretations = [dict(candidate(DIRECT, [r], target),
            competing_ims_ids=sorted(claims[v.row_key(r)]-{tid})) for r in dd]
        interpretations += [dict(candidate(NETTED, buckets[k], target),
            competing_ims_ids=sorted(bucket_claims[k]-{tid})) for k in nn]
        chosen = None
        if not reasons:
            if tid in provisional:
                chosen = candidate(DIRECT, [provisional[tid]], target)
            elif len(nn) == 1:
                chosen = candidate(NETTED, buckets[nn[0]], target)
        raw_groups = []
        for key, rr in sorted(original_buckets.items()):
            if key[0] != p['normalized_vendor']: continue
            amounts = [v.money(r['amount']) for r in rr]
            raw_groups.append(dict(paid_date=key[1], row_count=len(rr),
                amount_sum=str(sum(amounts, Decimal(0))) if all(x is not None for x in amounts) else None,
                source_rows=[r['source_row'] for r in rr],
                reserved_direct_claims=[dict(source_ref=v.source_ref(r), parent_id=reserved[v.row_key(r)])
                    for r in rr if v.row_key(r) in reserved]))
        cases.append(dict(p, match_result='MATCHED' if chosen else 'AMBIGUOUS' if reasons else 'UNRESOLVED',
            match_method=chosen['method'] if chosen else None, selected_relationship=chosen,
            ambiguity_reasons=reasons, interpretations=interpretations,
            evidence_conflict=any('REUSE_CONFLICT' in reason for reason in reasons),
            original_vendor_date_groups=raw_groups,
            same_vendor_concur_rows=deepcopy([r for r in rows if normalized_vendor(r)==p['normalized_vendor']]),
            residual_vendor_date_groups=[dict(paid_date=k[1], source_rows=deepcopy(rr),
                amount_sum=str(sum((v.money(r['amount']) for r in rr), Decimal(0))))
                for k,rr in sorted(buckets.items()) if k[0]==p['normalized_vendor']
                and all(v.money(r['amount']) is not None for r in rr)]))
    used = {}
    for p in cases:
        if p['selected_relationship']:
            for r in p['selected_relationship']['source_rows']:
                assert v.row_key(r) not in used, 'Selected support reused evidence'
                used[v.row_key(r)] = p['ims_transaction_id']
    audit = dict(stage_b_provisional_direct_reservations=[dict(source_file=k[0],source_sheet=k[1],source_row=k[2],parent_id=owner)
        for k,owner in sorted(reserved.items())],
        contested_direct_rows=[dict(source_file=k[0],source_sheet=k[1],source_row=k[2],claimants=sorted(owners))
            for k,owners in sorted(claims.items()) if len(owners)>1],
        contested_netted_buckets=[dict(normalized_vendor=k[0],paid_date=k[1],claimants=sorted(owners))
            for k,owners in sorted(bucket_claims.items()) if len(owners)>1],
        direct_netted_conflicts={tid:sorted(owners) for tid,owners in sorted(cross_conflicts.items()) if owners},
        selected_evidence_reuse_conflicts=0)
    return cases, audit



def verify_payments(ims_rows, sun_rows, allocations):
    parents = {p['transaction_id']: p for p in ims_rows}
    if len(parents) != len(ims_rows) or any(not tid for tid in parents):
        raise ValueError('IMS transaction identifiers must be unique and nonempty')
    if len({v.row_key(r) for r in sun_rows}) != len(sun_rows):
        raise ValueError('Concur source provenance must be unique')
    aids = [a['allocation_id'] for a in allocations]
    if len(set(aids)) != len(aids) or any(not aid for aid in aids):
        raise ValueError('IMS allocation identifiers must be unique and nonempty')
    linked = defaultdict(list)
    for a in sorted(allocations, key=lambda a: a['allocation_id']):
        if a['transaction_id'] not in parents:
            raise ValueError('Orphan IMS allocation')
        if a['accounting_period'] != parents[a['transaction_id']]['accounting_period']:
            raise ValueError('Allocation accounting period disagrees with parent')
        linked[a['transaction_id']].append(a)
    eligibility = {tid: v.sun_eligibility(p, linked[tid]) for tid,p in parents.items()}
    controls, _ = v.ims_preverification(ims_rows)
    cases = {}
    population = v.aic_population(sun_rows)
    # Period/entity scope is retained. Claims are global within each supplied
    # period, including non-gold eligible parents, never just an evaluation label.
    for period in sorted({p['accounting_period'] for p in ims_rows}):
        targets = []
        for tid,p in parents.items():
            signed = v.money(p.get('source_signed_amount'))
            if p['accounting_period'] == period and eligibility[tid][0] and signed is not None and signed < 0:
                targets.append(dict(ims_transaction_id=tid, ims_amount=str(-signed),
                    normalized_vendor=v.identity(p.get('source_description'))))
        rr = [r for r in population if r.get('accounting_period') == period]
        found, _ = reconstruct(targets, rr)
        cases.update({c['ims_transaction_id']: c for c in found})
    results = []
    for p in ims_rows:
        tid = p['transaction_id']; aa = linked[tid]
        eligible,basis,exclusion = eligibility[tid]
        values = [v.money(a.get('allocation_amount_numeric')) for a in aa]
        total = sum(values, Decimal(0)) if values and all(x is not None for x in values) else None
        signed = v.money(p.get('source_signed_amount'))
        net = signed+total if signed is not None and total is not None else None
        net_ok = net is not None and abs(net) <= v.PRECISION_TOLERANCE
        c = cases.get(tid)
        chosen = c['selected_relationship'] if c else None
        reasons = list(c['ambiguity_reasons']) if c else []
        if eligible and not c: reasons.append('INVALID_IMS_PAYMENT_AMOUNT')
        elif eligible and not chosen and not reasons: reasons.append('NO_VENDOR_PAYMENT_MATCH')
        status = (v.SUPPORTED if chosen else v.REVIEW) if eligible else v.NOT_APPLICABLE
        # Allocations are retained verbatim for internal-control interpretation;
        # payment support makes no assertion about any individual allocation.
        lines = [dict(ims_allocation_id=a['allocation_id'], ims_transaction_id=tid,
            ims_allocation=deepcopy(a), sun_support_status=v.NOT_APPLICABLE,
            reason_codes=[], matched_sun_rows=[], candidate_combinations=[],
            evidence_grain='NOT_EVALUATED_AT_ALLOCATION_GRAIN') for a in aa]
        results.append(dict(rules_version=v.RULES_VERSION, ims_transaction_id=tid,
            accounting_period=p['accounting_period'], ims_source=deepcopy(p),
            ims_internal_control=controls[tid], allocations=lines,
            allocation_total=str(total) if total is not None else None,
            allocation_net=str(net) if net is not None else None, allocation_net_passed=net_ok,
            sun_eligible=eligible, sun_eligibility_basis=basis, sun_exclusion_reason=exclusion,
            sun_evidence_attempted=eligible, sun_support_status=status, sun_verification_status=status,
            status=v.VERIFIED if chosen and net_ok and controls[tid]['status']=='PASSED' else v.REVIEW,
            reason_codes=sorted(reasons), reason_code=next(iter(sorted(reasons)),exclusion),
            matching_method=chosen['method'] if chosen else None,
            payment_relationship=chosen, payment_candidates=deepcopy(c['interpretations']) if c else [],
            payment_diagnostic=deepcopy(c),
            matched_sun_rows=[v.source_ref(r) for r in chosen['source_rows']] if chosen else []))
    return results
