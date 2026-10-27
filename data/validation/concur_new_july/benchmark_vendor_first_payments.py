"""Standalone positive-gold July payment reconstruction; never production logic.

Stage B assigns unique direct vendor/Amount rows simultaneously. Stage C tests
whole residual vendor/Paid-Date buckets. Subset sums exist ONLY in explanations.
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
import importlib.util
import json
from pathlib import Path

from openpyxl import load_workbook
from src.ascot import verify_ims_sun as v
from .evaluate_source import actual_scope, adapt, digest, read_jsonl, jsonl, IMS, ALLOC, GOLD, SOURCE, OLD

BENCH = Path('data/raw/AIC IMS Concur Payments July 2026.xlsx')
ADAPTED = Path('data/validation/concur_new_july/processed/current_v6_2_rechecked_20261027')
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
    assert len({p['ims_transaction_id'] for p in pp}) == len(pp)
    assert len({v.row_key(r) for r in rows}) == len(rows)
    direct, claims = {}, defaultdict(set)
    for p in pp:
        tid = p['ims_transaction_id']; target = v.money(p['ims_amount'])
        assert target is not None and target > 0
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
    cases = []
    for p in pp:
        tid = p['ims_transaction_id']; target = v.money(p['ims_amount'])
        dd, nn = direct[tid], nets[tid]
        reasons = []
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
        selected_evidence_reuse_conflicts=0)
    return cases, audit


def subset_explanation(rows, target):
    """Exhaustive meet-in-the-middle explanation only; never called by reconstruct."""
    rr = [r for r in rows if v.money(r.get('amount')) is not None]
    def halves(part):
        entries = [(Decimal(0), ())]
        for r in part:
            entries += [(total+v.money(r['amount']), chosen+(r,)) for total,chosen in list(entries)]
        return entries
    mid = len(rr)//2
    left, right = halves(rr[:mid]), sorted(halves(rr[mid:]), key=lambda x:x[0])
    amounts = [x[0] for x in right]
    count = single_date = 0; examples = []
    for total, chosen in left:
        lo = bisect_left(amounts, target-total-v.PRECISION_TOLERANCE)
        hi = bisect_right(amounts, target-total+v.PRECISION_TOLERANCE)
        for other, remaining in right[lo:hi]:
            selected = chosen+remaining
            if not selected:continue
            count += 1
            single_date += len({r.get('paid_date') for r in selected}) == 1
            if len(examples) < 10:
                examples.append(dict(evidence_refs=[v.source_ref(r) for r in selected],
                    amounts=[r['amount'] for r in selected], paid_dates=[r.get('paid_date') for r in selected],
                    amount_sum=str(total+other),difference=str(total+other-target)))
    return dict(diagnostic_only=True, exhausted_all_subsets=True, row_count=len(rr),
        witness_count=count,single_date_witness_count=single_date,examples=examples,
        examples_truncated=count>len(examples),used_for_support=False)


def load_inputs():
    prior=json.loads((ADAPTED/'diagnostic_manifest.json').read_text())
    for item in prior['inputs']:
        if Path(item['path']).name == 'verify_ims_sun.py':
            import subprocess
            import hashlib
            frozen_source = subprocess.check_output(['git', 'show',
                'b1e40b61013a061adbd55c09933080409d132465:src/ascot/verify_ims_sun.py'])
            assert hashlib.sha256(frozen_source).hexdigest() == item['sha256']
        else:
            assert digest(item['path'])==item['sha256'],item['path']
    canonical=ADAPTED/'new_concur_canonical.csv'
    assert digest(canonical)==next(x['sha256'] for x in prior['outputs'] if x['path']==str(canonical))
    manifest=json.loads((GOLD/'benchmark_manifest.json').read_text())
    for item in manifest['inputs']:
        if item['path'] in (str(BENCH),str(IMS),str(ALLOC)):assert digest(item['path'])==item['sha256']
    for name in ('parent_crosswalk.jsonl','allocation_crosswalk.jsonl'):
        path=GOLD/name
        assert digest(path)==next(x['sha256'] for x in manifest['outputs'] if x['path']==str(path))
    crosswalk=read_jsonl(GOLD/'parent_crosswalk.jsonl')
    source={int(x['benchmark_source_row']):x for x in crosswalk}
    originals={p['transaction_id']:p for p in v.read_csv(IMS)}
    w=load_workbook(BENCH,read_only=True,data_only=True)
    assert w.sheetnames==['Sheet1']
    sheet=w['Sheet1']
    assert tuple(next(sheet.iter_rows(min_row=1,max_row=1,values_only=True)))==(
        'TransactionDate','CheckOrRef','Method','PaymentType','Description','Debit','Credit','Date Cleared',
        'Account','Cost Center','Description',' Amount','Backup')
    gold=[];physical=[]
    for n,rr in enumerate(sheet.iter_rows(min_row=2,values_only=True),2):
        if not any(x is not None and str(x).strip() for x in rr):continue
        physical.append(n)
        debit,credit=v.money(rr[5]),v.money(rr[6])
        is_parent=any(x is not None and x!=0 for x in (debit,credit))
        assert is_parent==(n in source),('Parent crosswalk differs from actual source',n)
        if not is_parent:continue
        tid=source[n]['original_transaction_id'];original=originals[tid]
        assert sum((x for x in (debit,credit) if x is not None),Decimal(0))==v.money(original['source_signed_amount'])
        assert v.identity(rr[4])==v.identity(original['source_description'])
        transaction_date=rr[0].date().isoformat() if isinstance(rr[0],datetime) else str(rr[0])
        gold.append(dict(ims_transaction_id=tid,benchmark_source_row=n,benchmark_file=str(BENCH),
            vendor_raw=rr[4],normalized_vendor=v.identity(rr[4]),ims_amount=str(abs(v.money(original['source_signed_amount']))),
            ims_signed_amount=original['source_signed_amount'],ims_transaction_date=transaction_date,
            ims_date_cleared_raw=rr[7],ims_cleared_dates=original['cleared_dates'],
            ims_payment_type=rr[3],original_ims_source_row=original['source_row']))
    w.close()
    assert (len(gold),len(physical))==(76,87)
    # Reuse the already inspected isolated adapter, preserving native raw-value
    # types as well as the unchanged canonical fields (CSV alone loses nulls).
    rows, _, _, _ = adapt(v.aic_population(v.read_csv(OLD)))
    assert len(actual_scope(rows))==len(rows)==190
    for r in rows:
        raw=json.loads(r['raw_values_json']);r['vendor_raw']=raw[1]
    return gold, rows, dict(gold_parents=len(gold),physical_gold_rows=len(physical),supplemental_rows=len(physical)-len(gold),
        concur_raw_nonempty_rows=prior['scope']['raw_nonempty_rows_after_header'],concur_detail_rows=len(rows),aic_scope_rows=190)


def date_diagnostics(p, rows):
    transaction=v.parsed_date(p['ims_transaction_date'])
    cleared=[v.parsed_date(x) for x in str(p['ims_cleared_dates']).split('|')]
    return [dict(concur_paid_date=day,
        minus_ims_transaction_date_days=(v.parsed_date(day)-transaction).days if v.parsed_date(day) and transaction else None,
        minus_ims_cleared_days=[(v.parsed_date(day)-d).days for d in cleared if v.parsed_date(day) and d])
        for day in sorted({r.get('paid_date') or '' for r in rows})]


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output-dir',type=Path,default=Path('data/validation/concur_new_july/processed/vendor_first_payments'))
    out=cli.parse_args().output_dir
    if out.exists():raise FileExistsError(out)
    protected=[p for root in ('src','docs','tests','data/raw') for p in Path(root).rglob('*') if p.is_file() and '__pycache__' not in str(p)]
    protected += [IMS,ALLOC,OLD,ADAPTED/'new_concur_canonical.csv',GOLD/'parent_crosswalk.jsonl']
    hashes={str(p):digest(p) for p in protected}
    parents,rows,scope=load_inputs()
    cases,audit=reconstruct(parents,rows)
    assert reconstruct(list(reversed(parents)),list(reversed(rows)))==(cases,audit), 'Input order changed the benchmark result'
    cases.sort(key=lambda p:p['benchmark_source_row'])
    for p in cases:
        selected=p['selected_relationship']
        if selected:
            rr=selected['source_rows'];p['date_diagnostics']=date_diagnostics(p,rr)
            p['component_variation']={field:dict(values=sorted({str(r.get(field) or '') for r in rr}),
                different=len({str(r.get(field) or '') for r in rr})>1)
                for field in ('account_code','cost_center','transaction_reference','total_amount')}
        else:
            p['all_vendor_subset_diagnostic']=subset_explanation(p['same_vendor_concur_rows'],v.money(p['ims_amount']))
            remaining=[r for group in p['residual_vendor_date_groups'] for r in group['source_rows']]
            p['residual_vendor_subset_diagnostic']=subset_explanation(remaining,v.money(p['ims_amount']))
    # Current v6.2 baseline retains all 137 July parents so reservations remain unchanged.
    from data.validation.july_concur_benchmark.shadow_variants import isolated_verifier
    module=isolated_verifier()
    module.aic_population=actual_scope
    baseline_rows=[{k:value for k,value in r.items() if k!='vendor_raw'} for r in rows]
    legacy=module.verify_transactions([p for p in v.read_csv(IMS) if p['accounting_period']=='2026-07'],baseline_rows,
        [a for a in v.read_csv(ALLOC) if a['accounting_period']=='2026-07'])
    # Extra reporting-only vendor_raw is not supplied to original inference logic.
    saved=read_jsonl(ADAPTED/'new_source_results/verification_results.jsonl')
    assert legacy==saved
    by_old={p['ims_transaction_id']:p for p in legacy}
    gold_ids={p['ims_transaction_id'] for p in cases}
    old_support={tid for tid in gold_ids if by_old[tid]['sun_support_status']==v.SUPPORTED}
    new_support={p['ims_transaction_id'] for p in cases if p['match_result']=='MATCHED'}
    counts=Counter(p['match_result'] for p in cases)
    old_direct=sum(len(by_old[tid]['matched_sun_rows'])==1 for tid in old_support)
    used_rows={v.row_key(r) for p in cases if p['selected_relationship'] for r in p['selected_relationship']['source_rows']}
    summary=dict(scope=scope,diagnostic_only=True,precision=None,
        order_independence_checked=True,
        matched_parents=len(new_support),direct_matches=sum(p['match_method']==DIRECT for p in cases),
        netted_matches=sum(p['match_method']==NETTED for p in cases),gold_parent_recall=len(new_support)/len(cases),
        unresolved_nonambiguous=counts['UNRESOLVED'],ambiguous_parents=counts['AMBIGUOUS'],not_recovered=len(cases)-len(new_support),
        conflict_parents=[p['ims_transaction_id'] for p in cases if p['evidence_conflict']],
        used_concur_rows=len(used_rows),unused_concur_rows=len(rows)-len(used_rows),
        current_v6_2=dict(gold_parents=76,supported=len(old_support),recall=len(old_support)/76,
            direct_parents=old_direct,multirow_parents=len(old_support)-old_direct,
            ambiguous=sum('MULTIPLE_PLAUSIBLE_MATCHES' in by_old[tid]['reason_codes'] or 'SUN_ROW_REUSE_CONFLICT' in by_old[tid]['reason_codes'] for tid in gold_ids),
            not_recovered=76-len(old_support)),
        both_recover=sorted(old_support&new_support),only_v6_2=sorted(old_support-new_support),
        only_vendor_first=sorted(new_support-old_support),neither=sorted(gold_ids-old_support-new_support),
        newly_recovered_v6_2_primary_reasons=dict(Counter(by_old[tid]['reason_code'] for tid in new_support-old_support)),
        nonmatches=[p['ims_transaction_id'] for p in cases if p['match_result']!='MATCHED'],
        netted_field_variation_counts={field:sum(p['match_method']==NETTED and p['component_variation'][field]['different'] for p in cases)
            for field in ('account_code','cost_center','transaction_reference','total_amount')},
        evidence_audit=audit,
        stage_order='Simultaneous unique direct reservations first; complete remaining vendor/date buckets second; all rivals audited; no iterative release/rematching',
        diagnostic_omissions='No Account/Cost Center, payment-method/check-reference or original allocation-completeness veto. Targets are gold parent payment amounts. Existing vendor normalization and Decimal tolerance retained.')
    for p in cases:
        p['v6_2_reason_codes']=by_old[p['ims_transaction_id']]['reason_codes']
    out.mkdir(parents=True)
    jsonl(out/'gold_payment_cases.jsonl',cases);jsonl(out/'v6_2_july_results.jsonl',legacy)
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    table=[]
    for p in cases:
        selected=p['selected_relationship'];rr=selected['source_rows'] if selected else []
        table.append(dict(ims_id=p['ims_transaction_id'],benchmark_row=p['benchmark_source_row'],vendor=p['vendor_raw'],normalized_vendor=p['normalized_vendor'],
            ims_amount=p['ims_amount'],ims_transaction_date=p['ims_transaction_date'],ims_date_cleared=p['ims_date_cleared_raw'],
            match_result=p['match_result'],match_method=p['match_method'] or '',
            concur_paid_dates='; '.join(sorted({r['paid_date'] for r in rr})),concur_row_count=len(rr),
            concur_source_rows='; '.join(r['source_row'] for r in rr),
            concur_raw_vendors='; '.join(str(r['vendor_raw']) for r in rr),
            concur_normalized_vendors='; '.join(normalized_vendor(r) for r in rr),
            concur_amounts='; '.join(r['amount'] for r in rr),concur_sum=selected['amount_sum'] if selected else '',
            difference=selected['difference'] if selected else '',
            accounts='; '.join(r.get('account_code') or '' for r in rr),cost_centers='; '.join(r.get('cost_center') or '' for r in rr),
            trans_refs='; '.join(r.get('transaction_reference') or '' for r in rr),total_amounts='; '.join(r.get('total_amount') or '' for r in rr),
            payment_types='; '.join(r.get('payment_type_raw') or '' for r in rr),evidence_conflict=p['evidence_conflict'],
            accounts_differ=p['component_variation']['account_code']['different'] if selected else '',
            cost_centers_differ=p['component_variation']['cost_center']['different'] if selected else '',
            trans_refs_differ=p['component_variation']['transaction_reference']['different'] if selected else '',
            total_amounts_differ=p['component_variation']['total_amount']['different'] if selected else '',
            date_differences=json.dumps(p.get('date_diagnostics',[])),ambiguity_reasons='; '.join(p['ambiguity_reasons']),
            competing_interpretations=json.dumps([dict(method=x['method'],source_rows=[r['source_row'] for r in x['source_rows']],
                amounts=[r['amount'] for r in x['source_rows']],paid_dates=[r['paid_date'] for r in x['source_rows']],
                other_ims_claimants=x['competing_ims_ids']) for x in p['interpretations']]) if not selected else '',
            v6_2_status=by_old[p['ims_transaction_id']]['sun_support_status'],v6_2_reasons='; '.join(by_old[p['ims_transaction_id']]['reason_codes'])))
    v.write_csv(out/'gold_payment_cases.csv',table,list(table[0]))
    write_report(out,cases,summary)
    assert all(digest(p)==h for p,h in hashes.items())
    (out/'manifest.json').write_text(json.dumps(dict(protected_files_unchanged=True,protected_files=hashes,
        script_sha256=digest(__file__),source_workbook_sha256=digest(SOURCE),gold_workbook_sha256=digest(BENCH),
        canonical_source_sha256=digest(ADAPTED/'new_concur_canonical.csv'),
        outputs=[dict(path=str(p),sha256=digest(p)) for p in sorted(out.iterdir()) if p.is_file()]),indent=2)+'\n')
    print(json.dumps(summary,indent=2))


def write_report(out,cases,s):
    lines=['# July vendor-first payment reconstruction — diagnostic only','',
        f"Gold parents: {len(cases)}; physical gold rows: 87 (11 supplemental). Concur: 190 AIC detail rows, 198 nonempty workbook rows including eight summary/annotation rows excluded.",'',
        f"Matched {s['matched_parents']}/76 ({s['gold_parent_recall']:.2%}): {s['direct_matches']} direct and {s['netted_matches']} netted; ambiguous {s['ambiguous_parents']}; other unresolved {s['unresolved_nonambiguous']}. Precision is not identifiable.",'',
        'This experiment uses gold parent payment Amounts, not linked allocation targets. It omits Account/Cost Center, payment/check and original allocation-completeness vetoes. Date distance does not choose candidates. Direct claims and residual whole-date-group claims are evaluated simultaneously; selected evidence is never reused. Provisional direct reservations remain reserved when an ambiguity audit rejects a relationship, without iterative release or re-matching. Subset sums are explanation only. The gold population is not assumed to exhaust all IMS payments; unused Concur rows are not errors.','',
        '## Recovery comparison','',
        '| Metric | Current v6.2, new Concur source | Vendor-first |','|---|---:|---:|',
        f"| Gold parents | 76 | 76 |",f"| Supported | {s['current_v6_2']['supported']} | {s['matched_parents']} |",
        f"| Parent recall | {s['current_v6_2']['recall']:.2%} | {s['gold_parent_recall']:.2%} |",
        f"| Direct (one evidence row) | {s['current_v6_2']['direct_parents']} | {s['direct_matches']} |",
        f"| Multi-row | {s['current_v6_2']['multirow_parents']} | {s['netted_matches']} |",
        f"| Ambiguous | {s['current_v6_2']['ambiguous']} | {s['ambiguous_parents']} |",
        f"| Not recovered, including ambiguity | {s['current_v6_2']['not_recovered']} | {s['not_recovered']} |",'']
    for field in ('both_recover','only_v6_2','only_vendor_first','neither'):
        lines += [f"**{field} ({len(s[field])}):** "+', '.join(s[field]),'']
    lines += ['**Primary v6.2 reasons among the 18 newly recovered parents:** '+json.dumps(s['newly_recovered_v6_2_primary_reasons']),
        '', f"Concur rows accepted: {s['used_concur_rows']}; unused: {s['unused_concur_rows']}. Selected evidence reuse conflicts: zero. Contested direct evidence rows are listed in summary.json; contested rows remain unsupported.", '',
        '**Field variation across successful netted groups:** '+json.dumps(s['netted_field_variation_counts']), '',
        'The higher recall is not solely an Account/Cost Center effect. This experiment also removes the existing payment/check veto and targets parent payment amounts without the legacy full-allocation gate. No July gold parent has accounting-dimension conflict as its primary v6.2 reason. Differences within valid payment components establish that common dimensions are not universal payment identity, but do not establish that every current allocation-specific dimension test is wrong.','']
    lines += ['## Every successful netted payment','']
    for p in cases:
        if p['match_method']!=NETTED:continue
        rr=p['selected_relationship']['source_rows']
        lines += [f"### {p['ims_transaction_id']} — {p['vendor_raw']}",'',
            f"Normalized vendor: `{p['normalized_vendor']}`; IMS Amount {p['ims_amount']}; IMS transaction date {p['ims_transaction_date']}; Date Cleared {p['ims_date_cleared_raw']}.",
            f"Concur sum {p['selected_relationship']['amount_sum']}; difference {p['selected_relationship']['difference']}; {len(rr)} complete residual rows.",
            'Date differences: '+json.dumps(p['date_diagnostics']),
            'Accounting-field variation: '+json.dumps(p['component_variation']),
            '| Concur row | Raw vendor | Normalized vendor | Amount | Paid Date | Account | Cost Center | Trans Ref | Total Amount | Payment Type |',
            '|---:|---|---|---:|---|---|---|---|---:|---|']
        for r in rr:lines.append('| '+' | '.join(str(x or '') for x in (r['source_row'],r['vendor_raw'],normalized_vendor(r),r['amount'],r['paid_date'],r.get('account_code'),r.get('cost_center'),r.get('transaction_reference'),r.get('total_amount'),r.get('payment_type_raw')))+' |')
        lines.append('')
    lines += ['## Every unresolved or ambiguous gold case','']
    for p in cases:
        if p['match_result']=='MATCHED':continue
        lines += [f"### {p['ims_transaction_id']} — {p['match_result']}",'',
            f"Raw vendor {p['vendor_raw']}; normalized `{p['normalized_vendor']}`; IMS Amount {p['ims_amount']}; transaction date {p['ims_transaction_date']}; Date Cleared {p['ims_date_cleared_raw']}.",
            'Reasons: '+', '.join(p['ambiguity_reasons']),
            'Every same-vendor row (including already reserved rows):','',
            '| Row | Raw vendor | Normalized vendor | Amount | Paid Date | Account | Cost Center | Trans Ref | Total Amount | Payment Type |',
            '|---:|---|---|---:|---|---|---|---|---:|---|']
        for r in p['same_vendor_concur_rows']:lines.append('| '+' | '.join(str(x or '') for x in (r['source_row'],r['vendor_raw'],normalized_vendor(r),r['amount'],r['paid_date'],r.get('account_code'),r.get('cost_center'),r.get('transaction_reference'),r.get('total_amount'),r.get('payment_type_raw')))+' |')
        lines += ['', '**All competing rule interpretations:**','']
        for x in p['interpretations']:
            lines.append('- '+x['method']+'; rows '+', '.join(r['source_row'] for r in x['source_rows'])+'; sum '+x['amount_sum']+'; competing IMS IDs '+str(x['competing_ims_ids']))
        lines += ['', '**Mathematical subset diagnostic, not support:** '+json.dumps(p['all_vendor_subset_diagnostic']),
            '', '**Residual-only mathematical subset diagnostic:** '+json.dumps(p['residual_vendor_subset_diagnostic']),'']
    lines += ['## Assessment','',
        'Natural staged vendor/Amount/date groups show empirical payment relationships, but July positive-only recall cannot establish reliability on unlabelled/negative populations. Gains must be separated from the omitted payment/check policy and allocation-completeness controls before production design. No production promotion is made. Validate independent payment identity, competing non-gold IMS claims, negative cases, another labelled month, and material accounting differences. Do not add subsets or date proximity to reach 100%.','',
        'All source rows above refer to ConcurSUNNewJuly.xlsx / Sheet1. Original raw and normalized names, dates, accounting dimensions, references, totals and payment types remain in JSONL/CSV. No production, architecture, source workbook or existing result was changed.']
    (out/'evaluation_report.md').write_text('\n'.join(lines)+'\n')


if __name__=='__main__':main()
