"""Before/after evaluation of approved v6.2 invoice rules; no rule tuning.

Uses the previously audited positive-only benchmark crosswalk after revalidating
its raw/canonical input hashes. Ablations only disable approved inference plans.
"""
import argparse
import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path
from src.ascot import verify_ims_sun as v

BENCHMARK = Path('data/validation/july_concur_benchmark/processed/evaluation_confirmed')
BASELINE = Path('data/processed/verification/ims_to_sun_v6_1_rerun/verification_results.jsonl')
T = Path('data/processed/aic_ims_all_months_transactions.csv')
A = Path('data/processed/aic_ims_all_months_allocations.csv')
S = sorted(Path('data/processed/sun_jnl').glob('sun_jnl_????-??.csv'))


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def read_jsonl(p):
    return [json.loads(line) for line in Path(p).read_text().splitlines()]


def ablation(parents, sun, allocations, mode):
    spec = importlib.util.spec_from_file_location('invoice_ablation_' + mode, Path(v.__file__))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    original = module.concur_invoice_plans
    def restricted(parent, records, population, invoices):
        plans = original(parent, records, population, invoices)
        return [p for p in plans if not (p['derived_ids'] if mode == 'sibling_only' else p['context_ids'])]
    module.concur_invoice_plans = restricted
    return module.verify_transactions(parents, sun, allocations)


def summary(rows, gold, gold_allocations, incomplete):
    july = [r for r in rows if r['accounting_period']=='2026-07']
    earlier = [r for r in rows if r['accounting_period']!='2026-07']
    support = {r['ims_transaction_id'] for r in july if r['sun_support_status']==v.SUPPORTED}
    lines = {a['ims_allocation_id'] for r in july for a in r['allocations'] if a['sun_support_status']==v.SUPPORTED}
    return dict(july_supported=len(support), july_eligible=sum(r['sun_eligible'] for r in july),
        july_support_rate=len(support)/sum(r['sun_eligible'] for r in july),
        july_residual=sum(r['sun_support_status']==v.REVIEW for r in july),
        gold_label_overlap=len(support & gold), complete_gold_recall=len(support & (gold-incomplete))/len(gold-incomplete),
        parent_presence_recall=len(support & gold)/len(gold), gold_supported_allocation_overlap=len(lines & gold_allocations),
        allocation_recall=len(lines & gold_allocations)/len(gold_allocations),
        system_supported_not_in_gold=sorted(support-gold), system_supported_allocations_not_in_gold=sorted(lines-gold_allocations),
        jan_jun_supported=sum(r['sun_support_status']==v.SUPPORTED for r in earlier),
        jan_jul_supported=sum(r['sun_support_status']==v.SUPPORTED for r in rows),
        jan_jul_residual=sum(r['sun_support_status']==v.REVIEW for r in rows),
        july_supported_allocations=len(lines), july_backup_rows=sum(len(r['allocations']) for r in july if r['sun_support_status']==v.SUPPORTED),
        july_je_rows=sum(len(r['matched_sun_rows']) for r in july if r['sun_support_status']==v.SUPPORTED),
        monthly=v.summarize(rows) if all('sun_eligibility_basis' in r for r in rows) else [])


def change(before, after):
    old = {r['ims_transaction_id']: r for r in before}
    new = {r['ims_transaction_id']: r for r in after}
    old_lines = {a['ims_allocation_id']: a for r in before for a in r['allocations']}
    new_lines = {a['ims_allocation_id']: a for r in after for a in r['allocations']}
    def supported(p): return p['sun_support_status']==v.SUPPORTED
    def reuse(rows):
        return {(a['ims_allocation_id'], v.row_key(c['sun_row']), other)
                for p in rows for a in p['allocations'] for c in a['evidence_reuse_conflicts']
                for other in c['competing_allocation_ids']}
    return dict(newly_supported_parents=sorted(tid for tid in new if supported(new[tid]) and not supported(old[tid])),
        previously_supported_parents_lost=sorted(tid for tid in new if supported(old[tid]) and not supported(new[tid])),
        newly_supported_allocations=sorted(aid for aid in new_lines if supported(new_lines[aid]) and not supported(old_lines[aid])),
        previously_supported_allocations_lost=sorted(aid for aid in new_lines if supported(old_lines[aid]) and not supported(new_lines[aid])),
        newly_ambiguous_allocations=sorted(aid for aid in new_lines if 'MULTIPLE_PLAUSIBLE_MATCHES' in new_lines[aid]['reason_codes'] and 'MULTIPLE_PLAUSIBLE_MATCHES' not in old_lines[aid]['reason_codes']),
        newly_reused_claim_pairs=sorted(reuse(after)-reuse(before)),
        context_resolved_allocations=sorted(aid for aid,a in new_lines.items() if a.get('candidate_resolution_method')=='SIBLING_CONCUR_INVOICE_CONTEXT'),
        derived_accounts=[dict(allocation_id=aid, parent_id=a['ims_transaction_id'], **a['account_derivation']) for aid,a in sorted(new_lines.items()) if a.get('derived_account_from_parent') is not None],
        account_contradictions=[dict(allocation_id=aid,parent_id=a['ims_transaction_id'],diagnostics=a['account_inheritance_diagnostics']) for aid,a in sorted(new_lines.items()) if 'CONTRADICTORY_LINKED_ACCOUNTS' in a.get('account_inheritance_diagnostics',[])])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=Path('data/validation/july_concur_benchmark/processed/approved_invoice_rules_v6_2'))
    out=parser.parse_args().output_dir
    if out.exists():raise FileExistsError(f'Refusing to overwrite {out}')
    protected=[p for root in [Path('data/raw'),Path('data/processed'),Path('data/validation/new_july_2026/processed'),BENCHMARK] for p in root.rglob('*') if p.is_file()]
    before_hashes={str(p):digest(p) for p in protected}
    # Current code intentionally differs from the audited v6.1 baseline; data
    # and crosswalk artifacts must still match their original manifest hashes.
    m=json.loads((BENCHMARK/'benchmark_manifest.json').read_text())
    for item in m['inputs']:
        if item['path'].startswith('data/raw/') or item['path'].startswith('data/processed/'):
            assert digest(item['path'])==item['sha256']
    for item in m['outputs']: assert digest(item['path'])==item['sha256']
    gold={r['original_transaction_id'] for r in read_jsonl(BENCHMARK/'parent_crosswalk.jsonl')}
    gold_allocations={r['canonical_allocation_id'] for r in read_jsonl(BENCHMARK/'allocation_crosswalk.jsonl')}
    incomplete={r['transaction_id'] for r in read_jsonl(BENCHMARK/'crosswalk_and_label_issues.jsonl') if r['type']=='ORIGINAL_ALLOCATION_OMITTED_FROM_GOLD'}
    assert (len(gold),len(gold_allocations),len(incomplete))==(76,87,3)
    baseline=read_jsonl(BASELINE)
    parents,allocations=v.read_csv(T),v.read_csv(A)
    sun=[r for p in S for r in v.read_csv(p)]
    after=v.verify_transactions(parents,sun,allocations)
    variants={'sibling_only':ablation(parents,sun,allocations,'sibling_only'),
              'inheritance_only':ablation(parents,sun,allocations,'inheritance_only'),'combined':after}
    report=dict(rules_version=v.RULES_VERSION,benchmark_semantics='Positive-only, 73 complete and 3 partial parent allocation populations; precision not identifiable',
        baseline=summary(baseline,gold,gold_allocations,incomplete),
        variants={name:dict(metrics=summary(rows,gold,gold_allocations,incomplete),changes=change(baseline,rows)) for name,rows in variants.items()})
    assert not report['variants']['combined']['changes']['previously_supported_parents_lost']
    assert not report['variants']['combined']['changes']['previously_supported_allocations_lost']
    raw_lookup={a['allocation_id']:a for a in allocations};used=set()
    for p in after:
        for a in p['allocations']:assert a['ims_allocation']==raw_lookup[a['ims_allocation_id']]
        if p['sun_support_status']!=v.SUPPORTED:continue
        assert p['allocation_net_passed']
        for ref in p['matched_sun_rows']:
            key=v.row_key(ref);assert key not in used;used.add(key)
    out.mkdir(parents=True)
    for name,rows in variants.items():
        (out/(name+'_results.jsonl')).write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in rows))
    (out/'comparison_summary.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    for tid,label in [('IMS-2026-07-R29','louisiana'),('IMS-2026-07-R5','ncci')]:
        pair=dict(before=next(r for r in baseline if r['ims_transaction_id']==tid),after=next(r for r in after if r['ims_transaction_id']==tid))
        (out/(label+'_before_after.json')).write_text(json.dumps(pair,indent=2,sort_keys=True)+'\n')
    assert all(digest(p)==value for p,value in before_hashes.items())
    inputs=[BASELINE,T,A,*S,BENCHMARK/'benchmark_manifest.json',Path(v.__file__),Path(__file__)]
    manifest=dict(rules_version=v.RULES_VERSION,approval_provenance=['Codex empirical inspection','July positive-label benchmark','manual human source review','explicit user production approval'],
        inputs=[dict(path=str(p),sha256=digest(p)) for p in inputs],outputs=[dict(path=str(p),sha256=digest(p)) for p in sorted(out.glob('*'))],
        protected_files=before_hashes,protected_files_unchanged=True,payment_policy='Unchanged; DD-to-ACH pending',payment_day_batching='Diagnostic only')
    (out/'evaluation_manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=='__main__':main()
