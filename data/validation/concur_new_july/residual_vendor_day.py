"""Post-verification residual vendor/day experiment; production never imports this."""
import argparse
import importlib.util
import json
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from src.ascot import verify_ims_sun as v
from .evaluate_source import actual_scope, digest, read_jsonl, jsonl, IMS, ALLOC, GOLD

METHOD = 'RESIDUAL_VENDOR_DAY_AGGREGATION'


def plausible(a):
    # Conservatively reserve original rivals as well as active/inferred evidence.
    return [c for field in ('candidate_combinations', 'active_candidate_combinations')
            for c in a.get(field, []) if c.get('vendor_agrees')]


def screen(baseline, population):
    """One simultaneous residual pass: no iterative peeling or subset selection."""
    after = deepcopy(baseline)
    parents = {p['ims_transaction_id']: p for p in after}
    lines = {a['ims_allocation_id']: a for p in after if p['sun_eligible'] for a in p['allocations']}
    reservations = defaultdict(set)
    for aid, a in lines.items():
        refs = list(a['matched_sun_rows'])
        refs += [r for c in plausible(a) for r in c['sun_rows']]
        refs += [c['sun_row'] for c in a.get('evidence_reuse_conflicts', [])]
        refs += [c['sun_row'] for c in a.get('invoice_context_reuse_conflicts', [])]
        for r in refs:
            reservations[v.row_key(r)].add(aid)
    buckets = defaultdict(list)
    invalid_unused = []
    for r in population:
        if v.row_key(r) in reservations:
            continue
        vendor = v.identity(r.get('description'))
        paid = v.parsed_date(r.get('paid_date'))
        if not vendor or not paid:
            invalid_unused.append(v.source_ref(r)); continue
        buckets[(r['accounting_period'], vendor, paid.isoformat())].append(r)
    unresolved = {aid: a for aid, a in lines.items() if a['sun_support_status'] != v.SUPPORTED}
    candidates = defaultdict(list)
    owners = defaultdict(set)
    for aid, a in unresolved.items():
        raw = a['ims_allocation']; p = parents[a['ims_transaction_id']]
        vendor = v.identity(raw.get('allocation_description') or p['ims_source'].get('source_description'))
        target = v.money(raw.get('allocation_amount_numeric'))
        if not vendor or target is None:
            continue
        for key, rows in buckets.items():
            if key[:2] != (a['accounting_period'], vendor) or len(rows) < 2:
                continue
            amounts = [v.money(r.get('amount')) for r in rows]
            if any(x is None for x in amounts):
                continue
            total = sum(amounts, Decimal(0))
            if v.close_amount(total, target):
                candidates[aid].append(key)
                owners[key].add(aid)
    audits = []
    for aid, keys in sorted(candidates.items()):
        a = unresolved[aid]; p = parents[a['ims_transaction_id']]
        for key in keys:
            rows = buckets[key]
            total = sum((v.money(r['amount']) for r in rows), Decimal(0))
            blockers = []
            if len(keys) > 1: blockers.append('MULTIPLE_RESIDUAL_DATE_BUCKETS')
            if len(owners[key]) > 1: blockers.append('RESIDUAL_BUCKET_MULTIPLE_IMS_CLAIMS')
            if plausible(a): blockers.append('EXISTING_COMPETING_PLAUSIBLE_INTERPRETATION')
            if a.get('evidence_reuse_conflicts') or a.get('invoice_context_reuse_conflicts'):
                blockers.append('EXISTING_EVIDENCE_REUSE_CONFLICT')
            if not all(v.payment_agrees(p['ims_source'], r) for r in rows):
                blockers.append('PAYMENT_TYPE_CONFLICT')
            if not all(r.get('currency') == 'USD' and r.get('debit_credit') == 'D' for r in rows):
                blockers.append('INVALID_SUN_EVIDENCE')
            reused = [v.source_ref(r) for r in rows if v.row_key(r) in reservations]
            assert not reused
            proof = dict(method=METHOD, parent_id=a['ims_transaction_id'], allocation_id=aid,
                accounting_period=a['accounting_period'], ims_amount=a['ims_allocation']['allocation_amount_numeric'],
                ims_vendor=a['ims_allocation'].get('allocation_description') or p['ims_source'].get('source_description'),
                normalized_vendor=key[1], paid_date=key[2], bucket_row_count=len(rows),
                summed_bucket_amount=str(total), difference=str(total-v.money(a['ims_allocation']['allocation_amount_numeric'])),
                source_rows=rows, matching_date_bucket_count=len(keys),
                matching_unresolved_allocation_ids=sorted(owners[key]),
                other_allocation_claims=sorted(owners[key]-{aid}),
                existing_plausible_interpretations=len(plausible(a)),
                evidence_reuse_status='UNRESERVED_AND_UNIQUE' if len(owners[key]) == 1 else 'MULTIPLE_RESIDUAL_CLAIMS',
                distinct_accounts=sorted({r.get('account_code') or '' for r in rows}),
                distinct_cost_centers=sorted({r.get('cost_center') or '' for r in rows}),
                distinct_trans_refs=sorted({r.get('transaction_reference') or '' for r in rows}),
                distinct_total_amounts=sorted({r.get('total_amount') or '' for r in rows}),
                blockers=blockers, accepted=not blockers)
            audits.append(proof)
            if not blockers:
                a.update(sun_support_status=v.SUPPORTED, reason_codes=[], matching_method=METHOD,
                    matched_sun_rows=[dict(v.source_ref(r), ims_transaction_id=a['ims_transaction_id'], ims_allocation_id=aid) for r in rows],
                    residual_vendor_day_evidence=proof)
    # Recompute parent completeness only; the original net-zero result is retained.
    for p in after:
        if not p['sun_eligible']:
            continue
        aa=p['allocations']
        reasons={reason for a in aa for reason in a['reason_codes']}
        if not aa: reasons.add('MISSING_IMS_ALLOCATIONS')
        if not p['allocation_net_passed']: reasons.add('INTERNAL_ALLOCATION_NET_FAILURE')
        if any(a['sun_support_status']==v.SUPPORTED for a in aa) and any(a['sun_support_status']!=v.SUPPORTED for a in aa):
            reasons.add('PARTIAL_ALLOCATION_SUPPORT')
        ok=bool(aa) and p['allocation_net_passed'] and all(a['sun_support_status']==v.SUPPORTED for a in aa)
        status=v.SUPPORTED if ok else v.REVIEW
        p.update(sun_support_status=status,sun_verification_status=status,status=v.VERIFIED if ok else v.REVIEW,
            reason_codes=sorted(reasons),reason_code=next(iter(sorted(reasons)),None),
            matched_sun_rows=[r for a in aa for r in a['matched_sun_rows']] if ok else [])
    # Audit all supported allocations, including those in incomplete parents.
    used=set()
    for a in lines.values():
        if a['sun_support_status']==v.SUPPORTED:
            for r in a['matched_sun_rows']:
                assert v.row_key(r) not in used
                used.add(v.row_key(r))
    return after, audits, dict(reserved_rows=len(reservations),unused_rows=sum(map(len,buckets.values())),
        unusable_unused_rows=invalid_unused,reservations=[dict(source_file=k[0],source_sheet=k[1],source_row=k[2],owners=sorted(aa)) for k,aa in reservations.items()])


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output-dir',type=Path,default=Path('data/validation/concur_new_july/processed/residual_vendor_day'))
    args=cli.parse_args();out=args.output_dir
    if out.exists():raise FileExistsError(out)
    prior=Path('data/validation/concur_new_july/processed/current_v6_2_rechecked_20261027')
    old_manifest=json.loads((prior/'diagnostic_manifest.json').read_text())
    for item in old_manifest['inputs']:assert digest(item['path'])==item['sha256']
    for item in old_manifest['outputs']:
        if item['path']==str(prior/'new_concur_canonical.csv'):
            assert digest(item['path'])==item['sha256']
    gold_manifest=json.loads((GOLD/'benchmark_manifest.json').read_text())
    for name in ('parent_crosswalk.jsonl','allocation_crosswalk.jsonl','crosswalk_and_label_issues.jsonl'):
        path=GOLD/name
        expected=next(x['sha256'] for x in gold_manifest['outputs'] if x['path']==str(path))
        assert digest(path)==expected
    protected=[p for root in ('src','data/raw') for p in Path(root).rglob('*') if p.is_file() and '__pycache__' not in str(p)]
    protected += [IMS,ALLOC,prior/'new_concur_canonical.csv',*sorted(Path('data/processed/sun_jnl').glob('sun_jnl_????-??.csv'))]
    hashes={str(p):digest(p) for p in protected}
    pp=v.read_csv(IMS);aa=v.read_csv(ALLOC)
    gold={r['original_transaction_id'] for r in read_jsonl(GOLD/'parent_crosswalk.jsonl')}
    ga={r['canonical_allocation_id'] for r in read_jsonl(GOLD/'allocation_crosswalk.jsonl')}
    partial={r['transaction_id'] for r in read_jsonl(GOLD/'crosswalk_and_label_issues.jsonl') if r['type']=='ORIGINAL_ALLOCATION_OMITTED_FROM_GOLD'}
    def measures(rows):
        supported={p['ims_transaction_id'] for p in rows if p['sun_support_status']==v.SUPPORTED}
        supported_a={a['ims_allocation_id'] for p in rows for a in p['allocations'] if a['sun_support_status']==v.SUPPORTED}
        return dict(supported_parents=len(supported),supported_allocations=len(supported_a),
            gold_parents=len(supported&gold),complete_gold_supported=len(supported&(gold-partial)),complete_gold_total=73,
            gold_allocations=len(supported_a&ga),non_gold_supported=sorted(supported-gold),
            ambiguous_parents=sum('MULTIPLE_PLAUSIBLE_MATCHES' in p['reason_codes'] for p in rows),
            reuse_conflict_parents=sum('SUN_ROW_REUSE_CONFLICT' in p['reason_codes'] for p in rows))
    all_before=[];all_after=[];proofs=[];monthly=[];reservation_audits={}
    for month in range(1,8):
        period=f'2026-{month:02d}'
        parents=[p for p in pp if p['accounting_period']==period]
        allocations=[a for a in aa if a['accounting_period']==period]
        if month==7:
            sun=v.read_csv(prior/'new_concur_canonical.csv')
            spec=importlib.util.spec_from_file_location('approved_july',Path(v.__file__))
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            module.aic_population=actual_scope
            before=module.verify_transactions(parents,sun,allocations)
            population=actual_scope(sun)
        else:
            sun=v.read_csv(Path(f'data/processed/sun_jnl/sun_jnl_{period}.csv'))
            before=v.verify_transactions(parents,sun,allocations);population=v.aic_population(sun)
        after,audit,reserved=screen(before,population)
        before_a={a['ims_allocation_id']:a for p in before for a in p['allocations']}
        for p in after:
            for a in p['allocations']:
                old_a=before_a[a['ims_allocation_id']]
                assert a['ims_allocation']==old_a['ims_allocation']
                if old_a['sun_support_status']==v.SUPPORTED:
                    assert a['sun_support_status']==v.SUPPORTED and a['matched_sun_rows']==old_a['matched_sun_rows']
        if month==7:
            saved=read_jsonl(prior/'new_source_results/verification_results.jsonl')
            def decisions(rows):
                return [(p['ims_transaction_id'],p['sun_support_status'],p['reason_codes'],
                    [(a['ims_allocation_id'],a['sun_support_status'],a['reason_codes'],a['matched_sun_rows']) for a in p['allocations']]) for p in rows]
            assert decisions(before)==decisions(saved)
        original={p['ims_transaction_id']:p for p in before}
        gained=[p['ims_transaction_id'] for p in after if p['sun_support_status']==v.SUPPORTED and original[p['ims_transaction_id']]['sun_support_status']!=v.SUPPORTED]
        lost=[p['ims_transaction_id'] for p in after if p['sun_support_status']!=v.SUPPORTED and original[p['ims_transaction_id']]['sun_support_status']==v.SUPPORTED]
        assert not lost
        accepted=[x for x in audit if x['accepted']]
        monthly.append(dict(period=period,new_residual_matches=len(accepted),new_parents_supported=len(gained),new_parent_ids=gained,
            ambiguous_allocations=len({x['allocation_id'] for x in audit if x['matching_date_bucket_count']>1}),
            reuse_conflict_allocations=len({x['allocation_id'] for x in audit if len(x['matching_unresolved_allocation_ids'])>1}),
            previously_supported_parents_lost=lost,current=measures(before),shadow=measures(after)))
        all_before+=before;all_after+=after;proofs+=audit;reservation_audits[period]=reserved
    july=monthly[-1]
    july_proofs=[x for x in proofs if x['accounting_period']=='2026-07']
    before_lines={a['ims_allocation_id']:a for p in all_before if p['accounting_period']=='2026-07' for a in p['allocations']}
    summary=dict(method=METHOD,diagnostic_only=True,baseline='Approved v6.2 only; previous same-account/day experiment is not enabled',
        current=july['current'],shadow=july['shadow'],monthly=monthly,
        unresolved_gold_allocations_before=sorted(aid for aid in ga if before_lines[aid]['sun_support_status']!=v.SUPPORTED),
        recovered_gold_allocations=[x['allocation_id'] for x in july_proofs if x['accepted'] and x['allocation_id'] in ga],
        newly_supported_gold_parents=sorted(set(july['new_parent_ids'])&gold),
        newly_supported_non_gold_parents=sorted(set(july['new_parent_ids'])-gold),
        july_candidate_proofs=july_proofs,precision=None,
        restrictions='Complete residual vendor/date bucket; >=2 rows; no dimensions or invoice requirements; existing payment and USD/D validity checks retained; no competing existing plausible candidates; one simultaneous pass')
    out.mkdir(parents=True)
    jsonl(out/'before_results.jsonl',all_before);jsonl(out/'shadow_results.jsonl',all_after)
    jsonl(out/'candidate_proofs.jsonl',proofs)
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    (out/'reserved_evidence.json').write_text(json.dumps(reservation_audits,indent=2)+'\n')
    wb=Workbook();ws=wb.active;ws.title='Candidate uniqueness'
    fields=['accounting_period','parent_id','allocation_id','ims_vendor','ims_amount','paid_date','bucket_row_count','summed_bucket_amount','difference','matching_date_bucket_count','matching_unresolved_allocation_ids','existing_plausible_interpretations','evidence_reuse_status','distinct_accounts','distinct_cost_centers','distinct_trans_refs','distinct_total_amounts','accepted','blockers']
    ws.append(fields)
    detail=wb.create_sheet('Every Concur row')
    rf=['source_file','source_sheet','source_row','description','amount','paid_date','account_code','cost_center','transaction_reference','total_amount','payment_type_raw','company','bank_account_name','bank_account_code']
    detail.append(['IMS parent','IMS allocation','Accepted',*rf])
    for x in proofs:
        ws.append([json.dumps(x[k]) if isinstance(x[k],(dict,list)) else x[k] for k in fields])
        for r in x['source_rows']:detail.append([x['parent_id'],x['allocation_id'],x['accepted'],*[r.get(k) for k in rf]])
    for sheet in wb:
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        for c in sheet[1]:c.font=Font(bold=True)
        for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=min(65,max(16,max(len(str(c.value or '')) for c in col)+2))
    wb.save(out/'residual_vendor_day_review.xlsx')
    assert all(digest(p)==h for p,h in hashes.items())
    (out/'manifest.json').write_text(json.dumps(dict(protected_files=hashes,protected_files_unchanged=True,script_sha256=digest(__file__),production_changed=False),indent=2)+'\n')
    print(json.dumps({k:value for k,value in summary.items() if k!='july_candidate_proofs'},indent=2))
    for x in july_proofs:
        print(x['allocation_id'],x['ims_amount'],x['paid_date'],[(r['source_row'],r['amount']) for r in x['source_rows']],x['blockers'])


if __name__=='__main__':main()
