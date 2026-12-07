"""Three real monthly sources in; preserved AIC workpaper out."""
import argparse
import hashlib
import json
from pathlib import Path

from .aic_source_workbooks import monthly_identity,read_ims_workbook,read_concur_workbook
from .sanitize_state_payments import sanitize_workbook as read_state
from .route_ims_evidence import route_ims_evidence,ReviewPolicyRequired
from .assemble_aic_workpaper import assemble_aic_workpaper


def _sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def run_month(resource_pro,concur_source,state_source,output_dir,*,outstanding_review=None,overwrite_output=False,source_snapshot_period=None):
    sources={name:Path(path).resolve() for name,path in (
        ('resource_pro',resource_pro),('concur',concur_source),('state',state_source))}
    if len(set(sources.values()))!=3:raise ValueError('Three distinct production source workbooks are required')
    identity=monthly_identity(sources['resource_pro']);period=identity['accounting_period']
    out=Path(output_dir).resolve()
    if (out/identity['output_filename']).exists() and not overwrite_output:raise FileExistsError(out/identity['output_filename'])
    internal=out/'internal';internal.mkdir(parents=True,exist_ok=True)
    hashes={name:_sha(path) for name,path in sources.items()}
    _,parents,allocations,ims_qa=read_ims_workbook(sources['resource_pro'],internal/'canonical')
    if ims_qa.get('ambiguous_supplemental_block_count') or ims_qa.get('source_continuation_inheritance_ambiguity_count'):
        raise ValueError('Canonical IMS linkage remains ambiguous; no workbook published')
    concur,concur_qa=read_concur_workbook(sources['concur'],period,source_snapshot_period=source_snapshot_period)
    state,state_qa=read_state(sources['state'],accounting_period=period)
    result=route_ims_evidence(parents,allocations,concur,state,outstanding_review=outstanding_review)
    result['input_sha256']=hashes
    (internal/'routing.json').write_text(json.dumps(result,indent=2)+'\n')
    (internal/'source_qa.json').write_text(json.dumps(dict(ims=ims_qa,concur=concur_qa,state=state_qa),indent=2)+'\n')
    (internal/'concur_canonical.jsonl').write_text(''.join(json.dumps(row,sort_keys=True)+'\n' for row in concur))
    (internal/'state_canonical.jsonl').write_text(''.join(json.dumps(row,sort_keys=True)+'\n' for row in state))
    if result['review_counts']['pending']:
        raise ReviewPolicyRequired(f'{result["review_counts"]["pending"]} Outstanding parents need an explicit review flag policy; sources/routing retained internally, no workbook published')
    workbook=assemble_aic_workpaper(sources['resource_pro'],sources['concur'],sources['state'],result,out,
        header_row=ims_qa['header_row'],last_data_row=ims_qa['last_meaningful_row'],
        concur_header_row=concur_qa['header_row'],concur_source_sheet=concur_qa['source_sheet'],
        overwrite_output=overwrite_output)
    if any(_sha(path)!=hashes[name] for name,path in sources.items()):raise ValueError('Production source changed during run')
    receipt=dict(accounting_period=period,concur_source_snapshot_period=source_snapshot_period or period,inputs={name:str(path) for name,path in sources.items()},input_sha256=hashes,
        month=identity['month'],year=identity['year'],ims_parents=len(parents),
        ownership=result['source_ownership_counts'],internal_only_verified=result['internal_only_verified'],
        review=result['review_counts'],workbook=workbook)
    (internal/'run_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resource-pro',type=Path,required=True)
    parser.add_argument('--concur',type=Path,required=True)
    parser.add_argument('--state-payments',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--period', help='Explicit Concur source snapshot period assertion (YYYY-MM); required for native Concur')
    parser.add_argument('--outstanding-review',choices=('flag','defer'))
    parser.add_argument('--overwrite-output',action='store_true')
    args=parser.parse_args()
    review=None if args.outstanding_review is None else args.outstanding_review=='flag'
    try:
        result=run_month(args.resource_pro,args.concur,args.state_payments,args.output_dir,
            outstanding_review=review,overwrite_output=args.overwrite_output,source_snapshot_period=args.period)
    except ReviewPolicyRequired as exc:parser.error(str(exc))
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
