"""Read-only allocation relationship inspection; no subset search or rule tuning.

Run: python -m src.ascot.inspect_ims_sun_allocations --output-dir ...
Outputs are ignored historical artifacts. See docs/ims_sun_allocation_inspection.md.
"""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from .verify_ims_sun import (aic_population, allocation_candidates, sun_eligibility,
                             close_amount, identity, identity_evidence, money,
                             payment_agrees, read_csv, row_key, RULES_VERSION)


def inspect(parents, allocations, sun):
    by_id = {p['transaction_id']: p for p in parents}
    population = aic_population(sun)
    linked = defaultdict(list)
    for a in allocations:
        linked[a['transaction_id']].append(a)
    eligible = {tid: sun_eligibility(p, linked[tid])[0] for tid, p in by_id.items()}
    report = {}
    for period in sorted({p['accounting_period'] for p in parents}):
        lines = [a for a in allocations if a['accounting_period'] == period and eligible[a['transaction_id']]]
        pool = [s for s in population if s['accounting_period'] == period]
        counts = Counter(); claims = defaultdict(list); splits = []; repeats = []
        positions = []; previous = {}
        for a in sorted(lines, key=lambda a: (a['source_workbook'], a['source_sheet'], int(a['source_row']))):
            p = by_id[a['transaction_id']]
            exact = [s for s in pool if close_amount(money(s['amount']), money(a['allocation_amount_numeric']))
                     and s['account_code'] == a['account'] and s['cost_center'] == a['cost_center']]
            agreed = [s for s in exact if identity_evidence(p, a, s)['agrees']]
            counts['allocations'] += 1
            counts['zero' if not exact else 'one' if len(exact)==1 else 'multiple'] += 1
            counts['multiple_resolved_vendor'] += len(exact)>1 and len(agreed)==1
            counts['one_vendor_agrees'] += len(exact)==1 and len(agreed)==1
            counts['negative_exact_candidates'] += sum(money(s['amount'])<0 for s in exact)
            counts['one_payment_agrees'] += len(agreed)==1 and payment_agrees(p, agreed[0])
            for s in agreed: claims[row_key(s)].append(a['allocation_id'])
            candidates, _ = allocation_candidates(p, a, population)
            plausible = [c for c in candidates if c['vendor_agrees']]
            if len(plausible)==1 and plausible[0]['valid_sun_fields']:
                counts['unique_valid_vendor_candidates'] += 1
                counts['unique_valid_payment_agrees' if plausible[0]['payment_agrees'] else 'unique_valid_payment_conflicts'] += 1
            for c in plausible:
                if c['method']=='COMPLETE_INVOICE_GROUP':
                    splits.append(dict(allocation_id=a['allocation_id'], **c))
            if len(exact)>1:
                repeats.append(dict(allocation_id=a['allocation_id'], sun_rows=[dict(source_file=s['source_file'],source_sheet=s['source_sheet'],source_row=s['source_row'],vendor=s['description'],reference=s['transaction_reference']) for s in exact]))
            if len(agreed)==1:
                s=agreed[0]; key=(s['source_file'],s['source_sheet'],identity(s['description']))
                position=int(s['source_row'])
                if key in previous: positions.append(position-previous[key])
                previous[key]=position
        counts['reused_vendor_agree_rows'] = sum(len(v)>1 for v in claims.values())
        counts['negative_aic_sun_rows'] = sum(money(s['amount']) is not None and money(s['amount'])<0 for s in pool)
        # A whole linked allocation bucket is an investigative many-to-one
        # witness, not authorization to reuse a SUN row in production.
        buckets=defaultdict(list)
        for a in lines:
            if a['account'] and a['cost_center']:
                buckets[(a['transaction_id'],a['account'],a['cost_center'],identity(a['allocation_description']))].append(a)
        consolidations=[]
        for (tid,account,center,vendor), group in buckets.items():
            values=[money(a['allocation_amount_numeric']) for a in group]
            if len(group)<2 or any(v is None for v in values): continue
            for s in pool:
                if s['account_code']==account and s['cost_center']==center and identity(s['description'])==vendor and close_amount(money(s['amount']),sum(values,Decimal(0))):
                    consolidations.append(dict(transaction_id=tid,allocation_ids=[a['allocation_id'] for a in group],sun_row=list(row_key(s)),sun_amount=s['amount']))
        report[period]=dict(counts=dict(counts), shared_invoice_split_witnesses=splits,
                            whole_allocation_bucket_consolidation_witnesses=consolidations,
                            repeated_accounting_candidates=repeats,
                            reused_vendor_agree_rows=[dict(sun_row=list(k),allocation_ids=v) for k,v in sorted(claims.items()) if len(v)>1],
                            consecutive_vendor_source_order=dict(pairs=len(positions),increasing=sum(v>0 for v in positions),equal=sum(v==0 for v in positions),decreasing=sum(v<0 for v in positions)))
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ims',type=Path,default=Path('data/processed/aic_ims_all_months_transactions.csv'))
    parser.add_argument('--allocations',type=Path,default=Path('data/processed/aic_ims_all_months_allocations.csv'))
    parser.add_argument('--sun-dir',type=Path,default=Path('data/processed/sun_jnl'))
    parser.add_argument('--output-dir',type=Path,default=Path('data/processed/verification/ims_sun_allocation_inspection_v' + RULES_VERSION.replace('.', '_')))
    args=parser.parse_args(); files=sorted(args.sun_dir.glob('sun_jnl_????-??.csv'))
    paths=[args.ims,args.allocations,*files]
    report=inspect(read_csv(args.ims),read_csv(args.allocations),[s for f in files for s in read_csv(f)])
    args.output_dir.mkdir(parents=True,exist_ok=True)
    output=args.output_dir/'allocation_inspection.json'
    output.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    manifest=dict(rules_version=RULES_VERSION,inputs=[dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths],output=dict(path=str(output),sha256=hashlib.sha256(output.read_bytes()).hexdigest()),
                  limitation='Whole invoice and whole linked allocation buckets only; mathematical coincidences are investigative witnesses, not business proof. No arbitrary subsets inspected.')
    (args.output_dir/'inspection_manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    print(json.dumps({p:{'counts':r['counts'],'splits':len(r['shared_invoice_split_witnesses']),'consolidations':len(r['whole_allocation_bucket_consolidation_witnesses']),'ordering':r['consecutive_vendor_source_order']} for p,r in report.items()},indent=2))


if __name__=='__main__':
    main()
