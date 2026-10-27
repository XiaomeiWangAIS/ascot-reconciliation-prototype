"""Positive-gold acceptance for the production single-line-first hierarchy.

The gold workbook is only a label/crosswalk fixture. Production consumes the
original complete-format canonical parent records, never gold-shaped rows.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess

import openpyxl
from src.ascot.sanitize_state_payments import sanitize_workbook,decimal_cents
from src.ascot.verify_state_payments import verify_state_payments,summarize,SUPPORTED,DIRECT,GLOBAL_DIRECT,GROUP,GLOBAL_GROUP,RULES_VERSION

ROOT=Path(__file__).resolve().parents[3]
SOURCE=ROOT/'data/raw/statepayments_backup_forIMS_july2026.xlsx'
GOLD=ROOT/'data/raw/ims_supported_by_statepayment_july2026.xlsx'
PARENTS=ROOT/'data/processed/aic_ims_all_months_transactions.csv'


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_gold():
    with PARENTS.open(encoding='utf-8-sig',newline='') as stream: canonical=list(csv.DictReader(stream))
    workbook=openpyxl.load_workbook(GOLD,read_only=True,data_only=True)
    parents=[];crosswalk=[]
    try:
        for n,r in enumerate(workbook['Sheet1'].iter_rows(min_row=2,values_only=True),2):
            if not any(v is not None for v in r):continue
            assert isinstance(r[0],datetime) and r[4]==r[10]
            signed=decimal_cents(r[6]);assert signed<0
            candidates=[p for p in canonical if p['source_description'].strip()==r[4].strip()
                and p['transaction_datetime']==r[0].date().isoformat() and decimal_cents(p['source_signed_amount'])==signed]
            assert len(candidates)==1,('Nonunique/missing gold crosswalk',n)
            parents.append(candidates[0])
            crosswalk.append(dict(gold_row=n,ims_transaction_id=candidates[0]['transaction_id'],
                description=r[4],gold_signed_credit=str(signed),displayed_allocation_amount=str(decimal_cents(r[11]))))
    finally:workbook.close()
    assert len(parents)==len({p['transaction_id'] for p in parents})==28
    return parents,crosswalk


def evaluate(rows):
    parents,crosswalk=load_gold()
    # Labels already designate State-Payments-supported positives. Do not rerun
    # Concur or substitute stale Concur decisions to relabel these parents.
    results=verify_state_payments(parents,rows,set())
    reversed_results=verify_state_payments(list(reversed(parents)),list(reversed(rows)),set())
    assert {r['ims_transaction_id']:r for r in results}=={r['ims_transaction_id']:r for r in reversed_results}
    summary=summarize(results)
    summary.update(gold_parents=len(parents),gold_recall=summary['supported']/len(parents),precision=None,
        ownership_basis='Provided positive State Payments labels; no Concur rerun',input_order_independent=True,
        state_extraction_counts=dict(Counter(r['state_extraction_status'] for r in results)),
        source_rows=len(rows),undated_rows=sum(r['payment_date'] is None for r in rows),
        unresolved_gold=[dict(ims_transaction_id=r['ims_transaction_id'],description=r['raw_description'],
            amount=r['ims_payment_amount'],state=r['extracted_state'],reasons=r['reason_codes'])
            for r in results if r['support_status']!='SUPPORTED_BY_STATE_PAYMENTS'])
    assert summary['eligible']==summary['gold_parents']==28
    return results,summary,crosswalk


def write_report(out,results,summary,crosswalk):
    fields=['ims_transaction_id','raw_description','ims_payment_amount','state_extraction_status','extracted_state',
        'eligibility','support_status','match_method','state_payment_state','state_payment_date','state_payment_group_sum',
        'evidence_source_rows','reason_codes']
    with (out/'gold_results.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for r in results:
            value={k:r[k] for k in fields}
            value['evidence_source_rows']='|'.join(ref['source_row'] for ref in r['evidence_source_rows'])
            value['reason_codes']='|'.join(r['reason_codes']);writer.writerow(value)
    (out/'gold_results.jsonl').write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in results))
    (out/'gold_crosswalk.json').write_text(json.dumps(crosswalk,indent=2)+'\n')
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    report=ROOT/'docs/STATE_PAYMENTS_JULY_PRODUCTION_VALIDATION.md'
    text=['# State Payments: July production validation',
        f'**CURRENT LOCKED STATE PAYMENTS DESIGN — {RULES_VERSION}, accepted.** Single-line first, known-state groups second, global unknown-state groups third. This supersedes the earlier group-first diagnostic. Filing/programme hypotheses were not implemented. Branch `feature/state-payment-verification`; no pipeline integration or merge. This report records the accepted feature freeze.',
        'Gold: `ims_supported_by_statepayment_july2026.xlsx` (positive labels only). Source: updated `statepayments_backup_forIMS_july2026.xlsx`. The gold file is crosswalked exactly to canonical IMS parents by Description, transaction date and signed Credit. Matching uses those canonical parent records, not the manually separated workbook schema. Existing gold source ownership is assumed from the labels; no Concur run or precision claim.',
        '| Metric | Result |\n| --- | ---: |\n'+''.join(f'| {label} | {value} |\n' for label,value in [
            ('Gold parents',summary['gold_parents']),('Eligible',summary['eligible']),
            (DIRECT,summary['by_method'].get(DIRECT,0)),(GLOBAL_DIRECT,summary['by_method'].get(GLOBAL_DIRECT,0)),
            (GROUP,summary['by_method'].get(GROUP,0)),(GLOBAL_GROUP,summary['by_method'].get(GLOBAL_GROUP,0)),('Supported',summary['supported']),('Ambiguous',summary['ambiguous']),
            ('Unresolved',summary['unresolved']),('Evidence-reuse-conflict parents',summary['evidence_reuse_conflicts']),
            ('Accepted evidence rows',summary['accepted_evidence_rows']),('Gold recall',f"{summary['gold_recall']:.2%}")]),
        'The sanitizer retains all 121 populated components, including four undated and two negative rows, and skips only the 1,045,810 formatting-only serialized rows. Source Total is summed once. State extraction remains independent of amounts; an amount-only supported parent retains its unknown/ambiguous extraction status while the source row supplies its matched jurisdiction.',
        '## Every gold parent',
        '| IMS ID | Description | Parent amount | Extracted state | Source state/date | Method/status | Rows | Reason |\n| --- | --- | ---: | --- | --- | --- | --- | --- |']
    table_rows=[]
    for r in results:
        cells=[r['ims_transaction_id'],r['raw_description'],r['ims_payment_amount'],r['extracted_state'] or r['state_extraction_status'],
            f"{r['state_payment_state'] or ''} {r['state_payment_date'] or ''}",r['match_method'] or r['support_status'],
            ', '.join(ref['source_row'] for ref in r['evidence_source_rows']),', '.join(r['reason_codes'])]
        table_rows.append('| '+' | '.join(str(c).replace('|',' / ') for c in cells)+' |')
    text[-1]+='\n'+'\n'.join(table_rows)
    text.extend(['## Locked unresolved boundary and previously failed cases',
        'The eight remaining gold cases are intentionally unresolved under the accepted evidence rules and define the current human-review boundary. No NAIC/bank/comptroller exceptions, CO subsets, cross-date sums or Arizona/Melrose tolerance are authorized. This is a positive-only gold benchmark: 71.43% is recall, not precision.',
        'Utah 33447.00, CAOM 926.45, WCPF 900.99 and Joliet 242.60 are supported by their independent single rows before any state/date aggregation. MN 3190.13 also matches a single row; an unrelated undated MN audit fee cannot block it.',
        'The generic Division of Workers Compensation payment 21959.99 matches exactly one FL source row globally. Its IMS state remains ambiguous; the supported source jurisdiction is FL. The other generic Division payment 15905.15 has no individual matching row: CO has 15904.15 + 1.00, but the complete residual CO/date group is 77573.65. Stage 3 cannot take only the WC components.',
        'Colorado 61668.50 remains unresolved: no single row equals it, and the complete residual CO July 22 group is 61651.00 + 17.50 + 15904.15 + 1.00 = 77573.65. No Filing/channel subset is allowed. The unknown-state WC payment cannot consume only the surcharge components: Stage 2 finishes first, then Stage 3 sees that same complete residual CO group.',
        'Office of Commissioner 728326.70 is newly supported by UNIQUE_STATE_DATE_GROUP_AMOUNT_NO_STATE: the complete residual GA / July 27 group (rows 100–101) is 728321.70 + 5.00 = 728326.70 and is globally unique after Stages 1–2. Description extraction remains STATE_NOT_IDENTIFIED with extracted_state=None; source jurisdiction/date are GA / 2026-07-27. This is the only previously unresolved gold case recovered by the general Stage 3 rule; there is no transaction-specific exception. State Comptroller 575225.01 still has no matching single row or complete residual group; its displayed allocation 8998.17 is not the target and the tempting 8998.17 + 566226.84 spans source dates.',
        'NAIC SERFF 1510.00 and 4079.00 and Bank of Nova Scotia 50811.05 have no globally matching single source row or complete residual state/date group. Arizona 5266.07 does not equal source 5266.28. Melrose Park 172.15 does not equal source 172.14. These remain unresolved with exact amounts, no tolerance, no inferred state and no arbitrary subsets.',
        'Complete per-parent reason codes, direct candidates, Stage 2 and Stage 3 residual group totals, source metadata, raw values and original row references are retained in the JSONL/CSV artifacts. The source/date fields and sums for every supported parent are preserved. LA and MA continue to use complete residual state/date groups; there is no Filing-family rule.',
        '## Reproduction',
        'Run `.venv/bin/python -m data.validation.state_payments_july.validate_production --output-dir docs/state_payments_production_july_replay` with a fresh output directory. Optional `--sanitized-jsonl` reads a previously sanitized snapshot after provenance and data validation. Tests: `.venv/bin/python -m pytest -q`. No Concur, IMS sanitizer or coordinator changes are part of this feature.',
        'Artifacts for this run: `'+str(out.relative_to(ROOT))+'` (sanitized source, QA, source hashes, gold crosswalk, all detailed results, CSV and summary). Production design and API: [STATE_PAYMENTS_VERIFICATION.md](STATE_PAYMENTS_VERIFICATION.md).'])
    report.write_text('\n\n'.join(text)+'\n')
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output-dir',type=Path,required=True)
    cli.add_argument('--sanitized-jsonl',type=Path)
    args=cli.parse_args();out=args.output_dir.resolve()
    if out.exists():raise FileExistsError(out)
    if args.sanitized_jsonl:
        rows=[json.loads(line) for line in args.sanitized_jsonl.read_text().splitlines()]
        source_sha=sha(SOURCE)
        if not rows or any(r['source_sha256']!=source_sha for r in rows):raise ValueError('Sanitized source is not the current workbook snapshot')
        qa=dict(source_sha256=sha(SOURCE),source_rows=len(rows),loaded_from=str(args.sanitized_jsonl))
    else:rows,qa=sanitize_workbook(SOURCE,accounting_period='2026-07')
    results,summary,crosswalk=evaluate(rows)
    out.mkdir(parents=True)
    (out/'sanitized_state_payments.jsonl').write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in rows))
    (out/'sanitizer_qa.json').write_text(json.dumps(qa,indent=2)+'\n')
    report=write_report(out,results,summary,crosswalk)
    inputs=[GOLD,SOURCE,PARENTS,ROOT/'src/ascot/sanitize_state_payments.py',ROOT/'src/ascot/state_payments_state.py',ROOT/'src/ascot/verify_state_payments.py',Path(__file__).resolve()]
    manifest=dict(inputs={str(p.relative_to(ROOT)):sha(p) for p in inputs},
        outputs={p.name:sha(p) for p in out.iterdir() if p.is_file()},report_sha256=sha(report),
        head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        scope='Positive gold only; production parent input; no Concur rerun or precision estimate')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':main()
