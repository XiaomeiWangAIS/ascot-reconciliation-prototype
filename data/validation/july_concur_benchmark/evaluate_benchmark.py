"""Positive-label July benchmark evaluation; production rules remain unchanged.

Run from repository root with -m data.validation.july_concur_benchmark.evaluate_benchmark.
A fresh --output-dir is required for repeat runs. No workbook cells are rewritten.
"""
import argparse
import hashlib
import importlib.util
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from decimal import Decimal
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.utils import get_column_letter

from src.ascot import verify_ims_sun as v
from .shadow_variants import run_variant

BENCH = Path('data/raw/AIC IMS Concur Payments July 2026.xlsx')
TRANSACTIONS = Path('data/processed/aic_ims_all_months_transactions.csv')
ALLOCATIONS = Path('data/processed/aic_ims_all_months_allocations.csv')
SUN_FILES = sorted(Path('data/processed/sun_jnl').glob('sun_jnl_????-??.csv'))
SANITIZER = Path('src/ascot/sanitize_aic_ims.py')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def jsonl(path, rows):
    path.write_text(''.join(json.dumps(r, sort_keys=True, ensure_ascii=False)+'\n' for r in rows), encoding='utf-8')


def core(p):
    return (p['transaction_datetime'], v.money(p['source_signed_amount']), v.identity(p['payment_type']),
            p['check_or_ref'], v.identity(p['source_description']))


def signature(a):
    return (v.money(a['allocation_amount_numeric']), a['account'], a['cost_center'],
            v.identity(a['allocation_description']))


def raw_signature(r):
    return (v.money(r['workpaper_amount_numeric']), r['account_raw'], r['cost_center_raw'],
            v.identity(r['workpaper_description_raw']))


def normalize_benchmark(output):
    """Local adapter only: inspected Sheet1 alias, July period, output routing.

    All locked normalization and linkage rules stay unchanged. Provenance is
    corrected to actual Sheet1 after aliasing; the orphan is retained as an issue.
    """
    spec = importlib.util.spec_from_file_location('benchmark_locked_sanitizer', SANITIZER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original_map = module.get_sheet_map
    def sheet_alias(z):
        mapping = original_map(z)
        assert set(mapping) == {'Sheet1'}
        return dict(mapping, **{'AIC IMS': mapping['Sheet1']})
    module.get_sheet_map = sheet_alias
    module.accounting_period_label = lambda _: '2026-07'
    module.PROCESSED_FOLDER = output/'canonical'
    normalized, parents, allocations, qa = module.sanitize_one_workbook(BENCH, 1)
    folder = module.PROCESSED_FOLDER/BENCH.stem
    for rows, filename in [(normalized,'aic_ims_rows.csv'),(parents,'aic_ims_transactions.csv'),(allocations,'aic_ims_allocations.csv')]:
        for r in rows:
            r['source_sheet'] = 'Sheet1'
        module.write_csv(folder/filename, rows)
    return (v.read_csv(folder/'aic_ims_rows.csv'), v.read_csv(folder/'aic_ims_transactions.csv'),
            v.read_csv(folder/'aic_ims_allocations.csv'), qa)


# These identifiers attach human explanations AFTER evaluation; none participates
# in candidate generation, crosswalk selection, or shadow matching.
EXPLANATIONS = {
 'IMS-2026-07-R5': ('A','Missing IMS account on four supplemental lines',
    'Parent Account 1020855 is populated, but four linked child Accounts are blank in both original IMS and gold. Each child has unique same-amount, same-Cost-Center NCCI SUN evidence using Account 1020855. Source indentation/inheritance is a plausible rule gap, not a SUN extraction error; only one independent July parent exhibits this pattern.'),
 'IMS-2026-07-R11': ('A','Multiple invoices within one allocation',
    'IMS 243,750 / 3015034 / GLPQ / Wire. SUN 920–921: 168,750 + 75,000, same vendor/account/center/paid day/Wire, different invoice references. Current complete-INVOICE-reference grouping cannot generate this apparent payment-day batch.'),
 'IMS-2026-07-R20': ('D','Benchmark includes only part of the parent allocation population',
    'Benchmark rows 19–20 label 13,001.25 and 395,489.68, both already supported by SUN 927/926. Original parent Credit is -410,269.15 and also has an omitted 1,778.22 / 3015034 / ZZZZ allocation with no exact SUN evidence. Locked benchmark sanitizer leaves row20 orphaned because the filtered block no longer balances; global exact allocation signature recovers its parent. Gold rows do not prove full-parent support.'),
 'IMS-2026-07-R29': ('C','Repeated fee and payment policy',
    'IMS fee 1.50 / 1020862 / FINU has three exact Louisiana SUN rows 502/512/522. Principal 138,030.54 uniquely points to SUN 501; reference LA 2026 Q2 AIC links 501 to 502. Current independent-allocation scope cannot use sibling invoice context. Parent Direct Debit versus SUN ACH also blocks support. Shadow can resolve the fee only through explicit sibling reference, never proximity.'),
 'IMS-2026-07-R33': ('A','Direct Debit versus ACH policy',
    'Exact accounting and vendor match at SUN 739; IMS Direct Debit, SUN ACH. Only production payment policy blocks support. Benchmark supports investigating this deterministic electronic-method equivalence; Ascot approval is still required.'),
 'IMS-2026-07-R34': ('A','Direct Debit versus ACH policy',
    'Exact accounting and vendor match at SUN 1080; IMS Direct Debit, SUN ACH. No Account or Cost Center discrepancy; production payment veto is the blocker.'),
 'IMS-2026-07-R36': ('A','Direct Debit versus ACH policy',
    'Exact accounting and vendor match at SUN 564; IMS Direct Debit, SUN ACH. Current production policy is the only blocker.'),
 'IMS-2026-07-R38': ('A','Multiple invoices plus payment policy',
    'IMS 395 / 1020857 / REGU. SUN 1119/1121: 95 + 300, same vendor/account/center/day/ACH, different references. Current group scope excludes the batch; IMS Direct Debit versus ACH is a second blocker. Both changes would be needed.'),
 'IMS-2026-07-R42': ('C','Repeated identical claims with no unique invoice identity',
    'IMS NAIC 21 / 1020862 / PRDU competes with another independent IMS 21 claim. SUN 638/642/655 each has 21 with the same vendor/account/center, but different references. No IMS invoice reference selects one; no first-match, date-proximity, or ordered assignment is safe. Human selection cannot be inferred from the positive label.'),
 'IMS-2026-07-R55': ('A','Multiple invoices within one allocation',
    'IMS 1,666 / 1020515 / AMNU / ACH. SUN 424/425: 833 + 833, same vendor/account/center/day/ACH, different references 794100/828375. Explicit-invoice grouping omits this apparent payment batch.'),
 'IMS-2026-07-R57': ('A','Direct Debit versus ACH policy',
    'Exact accounting/vendor support at SUN 280 for 17.50; Direct Debit versus ACH is the production blocker.'),
 'IMS-2026-07-R58': ('D','Benchmark includes only part of the parent allocation population',
    'Gold labels only 78,781, already supported at SUN 928. Original signed source is -79,948.65 and includes an omitted 1,167.65 / 3015034 / ZZZZ allocation with no exact SUN support. Cannot treat a positive row as proof of parent completeness.'),
 'IMS-2026-07-R61': ('A','Direct Debit versus ACH policy',
    'Exact accounting/vendor match at SUN 570 for 6,804; production Direct Debit versus ACH veto blocks support.'),
 'IMS-2026-07-R70': ('A','Multiple invoices plus payment policy',
    'IMS 7,774 / 3023035 / FINU. SUN 412/414: 382 + 7,392, same vendor/account/center/day/ACH but different references. IMS Direct Debit adds a second blocker. This cleared parent is distinct from an outstanding Washington parent with the same source Credit but Cost Center ZZZZ.'),
 'IMS-2026-07-R73': ('A','Multiple invoices in several allocations',
    'Three original allocations: 368,028.16 / 3015034 / ICRQ equals all six July22 bucket rows 111/113/114/115/117/118; 1,078.95 / 1020531 / ICRQ already matches SUN110; 1,633.97 / 1020531 / ERCQ equals July22 rows112/116 (1,214.56 + 419.41). Different invoice references prevent the two grouped claims.'),
 'IMS-2026-07-R88': ('A','Direct Debit versus ACH policy',
    'Exact accounting/vendor match at SUN634 for 83 / 1020862 / REGU. Only Direct Debit versus ACH blocks support.'),
 'IMS-2026-07-R108': ('A','Multiple invoices within one allocation',
    'IMS 45,488.23 / 3015034 / ICRQ / ACH. SUN119/120: 16,158.94 + 29,329.29, same vendor/account/center/paid day, different invoice references. Current invoice-group scope omits this apparent batch.'),
 'IMS-2026-07-R113': ('A','Direct Debit versus ACH policy',
    'Exact accounting/vendor match at SUN960 for 1,010 / 3023037 / FINU. Direct Debit versus ACH is the sole production blocker.'),
 'IMS-2026-07-R121': ('A','Multiple invoices within one allocation',
    'IMS 131,009.43 / 3024020 / FINU / ACH. SUN559/560/561: 1,179.56 + 120,665.20 + 9,164.67, all same vendor/account/center/paid day, three invoice references. Current grouping omits the batch.'),
 'IMS-2026-07-R122': ('D','Benchmark includes only part of the parent allocation population',
    'Gold labels the 750 allocation, already supported at SUN431. Original Credit -816.56 also includes 66.56 / 1060117 with blank Cost Center and description, absent from gold. No exact SUN amount is available for this omitted component. Label semantics are incomplete; do not drop it or call the original parent a net failure.'),
 'IMS-2026-07-R154': ('C','Repeated identical claims with no unique invoice identity',
    'Independent NAIC 21 / 1020862 / PRDU claim competes with IMS-R42 for SUN638/642/655. The label supplies no SUN invoice assignment, so multiple plausible matches and reuse protection appropriately require review.'),
}


def comparison_metrics(results, baseline, gold_ids):
    before={r['ims_transaction_id']:r for r in baseline}
    supported={r['ims_transaction_id'] for r in results if r['sun_support_status']==v.SUPPORTED}
    old_supported={r['ims_transaction_id'] for r in baseline if r['sun_support_status']==v.SUPPORTED}
    def has(p,reason):return reason in p['reason_codes']
    jul={r['ims_transaction_id'] for r in results if r['accounting_period']=='2026-07'}
    earlier={r['ims_transaction_id'] for r in results if r['accounting_period']!='2026-07'}
    def ambiguous_allocations(rows):
        return {(p['ims_transaction_id'], a['ims_allocation_id']) for p in rows for a in p['allocations']
                if 'MULTIPLE_PLAUSIBLE_MATCHES' in a['reason_codes']}
    def reuse_pairs(rows):
        return {(a['ims_allocation_id'], v.row_key(c['sun_row']), other)
                for p in rows for a in p['allocations'] for c in a['evidence_reuse_conflicts']
                for other in c['competing_allocation_ids']}
    new_reuse = reuse_pairs(results)-reuse_pairs(baseline)
    final_rows = [v.row_key(ref) for p in results if p['sun_support_status']==v.SUPPORTED for ref in p['matched_sun_rows']]
    assert len(final_rows)==len(set(final_rows)), 'Shadow reused final supporting evidence'
    return dict(newly_ambiguous_allocations=sorted(ambiguous_allocations(results)-ambiguous_allocations(baseline)),
        newly_reuse_conflict_claim_pairs=sorted(new_reuse),
        newly_reuse_conflict_sun_rows=sorted({pair[1] for pair in new_reuse}),
        gold_recovered=sorted((supported-old_supported)&gold_ids),gold_lost=sorted((old_supported-supported)&gold_ids),
        july_supported=len(supported&jul),gold_overlap=len(supported&gold_ids),
        july_supported_not_in_gold=sorted((supported&jul)-gold_ids),
        newly_july_supported_not_in_gold=sorted(((supported-old_supported)&jul)-gold_ids),
        newly_ambiguous_parents=[r['ims_transaction_id'] for r in results if has(r,'MULTIPLE_PLAUSIBLE_MATCHES') and not has(before[r['ims_transaction_id']],'MULTIPLE_PLAUSIBLE_MATCHES')],
        newly_reuse_conflict_parents=[r['ims_transaction_id'] for r in results if has(r,'SUN_ROW_REUSE_CONFLICT') and not has(before[r['ims_transaction_id']],'SUN_ROW_REUSE_CONFLICT')],
        jan_jun_supported=len(supported&earlier),jan_jun_newly_supported=sorted((supported-old_supported)&earlier),
        jan_jun_lost_supported=sorted((old_supported-supported)&earlier),
        previously_supported_lost=sorted(old_supported-supported),
        supported_allocations=sum(a['sun_support_status']==v.SUPPORTED for r in results for a in r['allocations']))


def excel(output, datasets):
    wb=Workbook();wb.remove(wb.active)
    for name, rows in datasets:
        ws=wb.create_sheet(name)
        if not rows:rows=[{'note':'No cases in this category'}]
        headers=list(rows[0]);ws.append(headers)
        for row in rows:
            values=[]
            for key in headers:
                value=row.get(key,'')
                if isinstance(value,(dict,list,tuple,set)):value=json.dumps(value,ensure_ascii=False,sort_keys=True,default=str)
                if isinstance(value,Decimal):value=float(value)
                values.append(value)
            ws.append(values)
            for c in ws[ws.max_row]:
                if isinstance(c.value,str):c.data_type='s'
        ws.freeze_panes='C2';ws.sheet_view.zoomScale=80
        tab=Table(displayName=name+'Table',ref=f'A1:{get_column_letter(len(headers))}{ws.max_row}')
        tab.tableStyleInfo=TableStyleInfo(name='TableStyleMedium2',showRowStripes=True);ws.add_table(tab)
        ws.row_dimensions[1].height=48
        for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='18354A');c.alignment=Alignment(wrap_text=True)
        for j,key in enumerate(headers,1):
            width=62 if any(k in key for k in ('explanation','diagnosis','note','rationale')) else 35 if any(k in key for k in ('description','vendor','reason','file','path','category')) else 24
            ws.column_dimensions[get_column_letter(j)].width=width
        for row in ws.iter_rows(min_row=2):
            lines=1
            for c in row:
                c.alignment=Alignment(wrap_text=True,vertical='top');c.font=Font(size=10)
                width=ws.column_dimensions[c.column_letter].width
                lines=max(lines,math.ceil(len(str(c.value or ''))/(width-2)))
                if c.value in ('SUPPORTED','YES'):c.fill=PatternFill('solid',fgColor='E2F0D9')
                elif c.value in ('HUMAN_REVIEW_REQUIRED','NO'):c.fill=PatternFill('solid',fgColor='FCE4D6')
            ws.row_dimensions[row[0].row].height=min(360,max(45,14*lines+8))
    wb.save(output)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=Path('data/validation/july_concur_benchmark/processed/evaluation'))
    args=parser.parse_args();out=args.output_dir
    if out.exists():raise FileExistsError(f'Refusing to overwrite completed diagnostic: {out}')
    protected=[p for root in [Path('data/processed'),Path('data/validation/new_july_2026/processed')] for p in root.rglob('*') if p.is_file()]
    protected += [BENCH,SANITIZER,Path(v.__file__),Path('src/ascot/sanitize_sun_jnl.py')]
    before={str(p):digest(p) for p in protected}
    raw,bparents,ballocations,qa=normalize_benchmark(out)
    assert len(raw)==87 and len(bparents)==76
    assert all(v.identity(r['backup_raw'])=='concurreport' for r in raw)
    transactions=v.read_csv(TRANSACTIONS);allocations=v.read_csv(ALLOCATIONS)
    sun=[r for p in SUN_FILES for r in v.read_csv(p)]
    current=v.verify_transactions(transactions,sun,allocations)
    original=[p for p in transactions if p['accounting_period']=='2026-07']
    july=[p for p in current if p['accounting_period']=='2026-07']
    result_by_id={p['ims_transaction_id']:p for p in current}
    original_by_id={p['transaction_id']:p for p in original}
    linked=defaultdict(list);by_core=defaultdict(list);bench_linked=defaultdict(list)
    for a in allocations:linked[a['transaction_id']].append(a)
    for p in original:by_core[core(p)].append(p)
    for a in ballocations:bench_linked[a['transaction_id']].append(a)
    parent_map={};parent_crosswalk=[];issues=[]
    for p in bparents:
        possible=by_core[core(p)]
        bs=Counter(signature(a) for a in bench_linked[p['transaction_id']])
        full=[x for x in possible if Counter(signature(a) for a in linked[x['transaction_id']])==bs]
        subset=[x for x in possible if not bs-Counter(signature(a) for a in linked[x['transaction_id']])]
        narrowed=full or subset
        unique=narrowed[0] if len(narrowed)==1 else None
        if unique:parent_map[p['transaction_id']]=unique['transaction_id']
        else:issues.append(dict(type='UNRESOLVED_PARENT',benchmark_parent=p['transaction_id'],candidates=[x['transaction_id'] for x in narrowed]))
        parent_crosswalk.append(dict(benchmark_transaction_id=p['transaction_id'],benchmark_source_row=p['source_row'],benchmark_sheet='Sheet1',original_transaction_id=unique['transaction_id'] if unique else '',original_source_row=unique['source_row'] if unique else '',core_candidates=len(possible),full_signature_candidates=len(full),subset_signature_candidates=len(subset),crosswalk_method='CORE_PLUS_FULL_ALLOCATION_SIGNATURE' if full and unique else 'CORE_PLUS_SUBSET_ALLOCATION_SIGNATURE' if unique else 'UNRESOLVED'))
    assert len(parent_map)==76 and len(set(parent_map.values()))==76
    mapped_parent_ids=set(parent_map.values())
    by_signature=defaultdict(list)
    for p in original:
        for a in linked[p['transaction_id']]:by_signature[signature(a)].append(a)
    raw_allocation_rows=[];gold_allocations={};allocation_parent_gold=defaultdict(list)
    for r in raw:
        if r['row_kind']=='source_transaction':
            tid=parent_map[r['transaction_id']]
            possible=[a for a in linked[tid] if signature(a)==raw_signature(r)]
            method='MAPPED_PARENT_PLUS_EXACT_ALLOCATION_SIGNATURE'
        else:
            possible=[a for a in by_signature[raw_signature(r)] if a['transaction_id'] in mapped_parent_ids]
            method='GLOBAL_UNIQUE_ALLOCATION_SIGNATURE'
            if len(possible)>1 and r.get('linked_transaction_id') in parent_map:
                tid=parent_map[r['linked_transaction_id']]
                possible=[a for a in possible if a['transaction_id']==tid]
                method='LOCKED_LINKED_PARENT_PLUS_EXACT_SIGNATURE'
        if len(possible)!=1:
            issues.append(dict(type='UNRESOLVED_ALLOCATION',benchmark_source_row=r['source_row'],candidates=[a['allocation_id'] for a in possible]));continue
        a=possible[0]
        assert a['allocation_id'] not in gold_allocations
        gold_allocations[a['allocation_id']]=r
        allocation_parent_gold[a['transaction_id']].append(a['allocation_id'])
        raw_allocation_rows.append(dict(benchmark_file=BENCH.name,benchmark_sheet='Sheet1',benchmark_source_row=int(r['source_row']),benchmark_parent_id=r['transaction_id'] or r['linked_transaction_id'],canonical_parent_id=a['transaction_id'],canonical_allocation_id=a['allocation_id'],canonical_source_row=a['source_row'],crosswalk_method=method,benchmark_date_cleared=r['date_cleared_raw'],benchmark_row_kind=r['row_kind'],amount=r['workpaper_amount_numeric'],account=r['account_raw'],cost_center=r['cost_center_raw'],description=r['workpaper_description_raw'],backup=r['backup_raw']))
        if r['row_kind']!='source_transaction' and not r.get('linked_transaction_id'):
            issues.append(dict(type='FILTERED_ORPHAN_RECOVERED_BY_GLOBAL_SIGNATURE',benchmark_source_row=r['source_row'],canonical_allocation_id=a['allocation_id'],canonical_parent_id=a['transaction_id'],explanation='No adjacency assignment; exact Amount/Account/Cost Center/description uniquely identify original allocation within mapped July parents.'))
    assert len(gold_allocations)==87
    gold_ids=set(gold_allocations)
    allocation_results={a['ims_allocation_id']:a for p in july for a in p['allocations']}
    system_ids={aid for aid,a in allocation_results.items() if a['sun_support_status']==v.SUPPORTED}
    system_parent_ids={p['ims_transaction_id'] for p in july if p['sun_support_status']==v.SUPPORTED}
    missing_allocations=[];incomplete=[]
    for tid in mapped_parent_ids:
        absent=[a for a in linked[tid] if a['allocation_id'] not in gold_ids]
        if absent:
            incomplete.append(tid)
            for a in absent:missing_allocations.append(dict(type='ORIGINAL_ALLOCATION_OMITTED_FROM_GOLD',**a))
    issues.extend(missing_allocations)
    discrepancies=[];parent_rows=[];allocation_rows=[];candidate_rows=[]
    sun_july=v.aic_population([s for s in sun if s['accounting_period']=='2026-07'])
    sun_map={v.row_key(s):s for s in sun_july}
    for b in bparents:
        tid=parent_map[b['transaction_id']];p=result_by_id[tid];t=p['ims_source']
        complete=tid not in incomplete
        category='gold_supported_and_system_supported' if p['sun_support_status']==v.SUPPORTED else 'gold_supported_but_system_review'
        parent_rows.append(dict(category=category,benchmark_parent_id=b['transaction_id'],benchmark_source_row=b['source_row'],original_parent_id=tid,original_workbook=t['source_workbook'],original_sheet=t['source_sheet'],original_source_row=t['source_row'],transaction_date=t['transaction_datetime'],vendor=t['source_description'],source_credit=t['source_credit'],source_signed_amount=t['source_signed_amount'],payment_type=t['payment_type'],check_reference=t['check_or_ref'],date_cleared=t['date_cleared_raw'],cleared_status=t['cleared_status'],gold_label='Concur Report',gold_allocation_rows=len(allocation_parent_gold[tid]),complete_original_allocation_population_in_gold=complete,original_allocation_rows=len(p['allocations']),system_supported_allocations=sum(a['sun_support_status']==v.SUPPORTED for a in p['allocations']),system_support_status=p['sun_support_status'],system_reason_codes=p['reason_codes'],parent_allocation_net=p['allocation_net'],canonical_net_passed=p['allocation_net_passed'],benchmark_present_allocation_net=str(v.money(t['source_signed_amount'])+sum((v.money(a['allocation_amount_numeric']) for a in linked[tid] if a['allocation_id'] in gold_ids),Decimal(0)))))
        if p['sun_support_status']!=v.SUPPORTED:
            classification,pattern,narrative=EXPLANATIONS[tid]
            discrepancies.append(dict(original_parent_id=tid,benchmark_parent_id=b['transaction_id'],benchmark_source_row=b['source_row'],original_source_row=t['source_row'],vendor=t['source_description'],source_credit=t['source_credit'],date_cleared=t['date_cleared_raw'],system_reason_codes=p['reason_codes'],classification=classification,classification_confidence='Candidate rule gap; not permission to promote' if classification=='A' else 'Source-backed ambiguity / conservative control',pattern=pattern,diagnosis=narrative,complete_parent_gold_assertion=complete))
        for a in p['allocations']:
            x=a['ims_allocation'];aid=x['allocation_id'];g=gold_allocations.get(aid)
            allocation_rows.append(dict(original_parent_id=tid,original_allocation_id=aid,original_workbook=x['source_workbook'],original_sheet=x['source_sheet'],original_source_row=x['source_row'],gold_present=bool(g),gold_source_row=g['source_row'] if g else '',ims_amount=x['allocation_amount_numeric'],ims_account=x['account'],ims_cost_center=x['cost_center'],ims_description=x['allocation_description'],ims_payment_type=t['payment_type'],parent_date_cleared=t['date_cleared_raw'],system_support_status=a['sun_support_status'],system_reason_codes=a['reason_codes'],matched_sun_rows=a['matched_sun_rows'],candidate_combinations=a['candidate_combinations'],evidence_reuse_conflicts=a['evidence_reuse_conflicts'],parent_support_status=p['sun_support_status']))
            if p['sun_support_status']==v.SUPPORTED:continue
            refs={v.row_key(ref) for c in a['candidate_combinations'] for ref in c['sun_rows']}
            bucket=defaultdict(list)
            vendor_rows=[s for s in sun_july if v.identity_evidence(t,x,s)['agrees']]
            for s in vendor_rows:
                if s['account_code']==x['account'] and s['cost_center']==x['cost_center']:
                    bucket[(s['paid_date'],s['payment_type_raw'])].append(s)
            hypotheses={}
            for key,ss in bucket.items():
                if len(ss)>1 and v.close_amount(sum((v.money(s['amount']) for s in ss),Decimal(0)),v.money(x['allocation_amount_numeric'])):
                    for s in ss:hypotheses[v.row_key(s)]=dict(hypothesis='COMPLETE_PAYMENT_DAY_ACCOUNTING_BUCKET',day=key[0],total=str(sum((v.money(z['amount']) for z in ss),Decimal(0))),sun_rows=[z['source_row'] for z in ss])
            rows=[s for s in sun_july if s in vendor_rows or v.row_key(s) in refs]
            for s in rows:
                candidate_rows.append(dict(original_parent_id=tid,benchmark_parent_id=b['transaction_id'],gold_allocation_present=bool(g),gold_allocation_source_row=g['source_row'] if g else '',original_allocation_id=aid,ims_source_workbook=x['source_workbook'],ims_source_sheet=x['source_sheet'],ims_allocation_source_row=x['source_row'],ims_amount=x['allocation_amount_numeric'],ims_account=x['account'],ims_cost_center=x['cost_center'],ims_vendor=x['allocation_description'] or t['source_description'],ims_payment_type=t['payment_type'],ims_date_cleared=t['date_cleared_raw'],sun_file=s['source_file'],sun_sheet=s['source_sheet'],sun_row=s['source_row'],sun_amount=s['amount'],sun_account=s['account_code'],sun_cost_center=s['cost_center'],sun_vendor=s['description'],sun_payment_type=s['payment_type_raw'],sun_paid_date=s['paid_date'],sun_invoice_reference=s['transaction_reference'],sun_line_description=s['line_description'],amount_agrees=v.close_amount(v.money(x['allocation_amount_numeric']),v.money(s['amount'])),account_agrees=bool(x['account']) and x['account']==s['account_code'],cost_center_agrees=bool(x['cost_center']) and x['cost_center']==s['cost_center'],vendor_agrees=v.identity_evidence(t,x,s)['agrees'],payment_agrees=v.payment_agrees(t,s),recorded_v6_1_candidate=v.row_key(s) in refs,selected_allocation_support=v.row_key(s) in {v.row_key(ref) for ref in a['matched_sun_rows']},day_group_hypothesis=hypotheses.get(v.row_key(s),{}),allocation_reason_codes=a['reason_codes'],parent_diagnosis=EXPLANATIONS[tid][2]))
    assert len(discrepancies)==21 and len(incomplete)==3
    metrics=dict(benchmark_semantics='POSITIVE_ONLY; filtered row-level support labels, with incomplete allocation populations for 3 parents; absence is not a negative label',benchmark_data_rows=87,gold_labelled_parents=76,uniquely_crosswalked_parents=len(parent_map),gold_allocation_lines=len(gold_ids),unique_allocation_crosswalks=len(gold_ids),complete_gold_parent_populations=73,incomplete_gold_parent_populations=len(incomplete),gold_supported_and_system_supported=len(mapped_parent_ids&system_parent_ids),gold_supported_but_system_review=len(mapped_parent_ids-system_parent_ids),strict_complete_gold_but_system_review=len((mapped_parent_ids-system_parent_ids)-set(incomplete)),system_supported_not_present_in_gold=sorted(system_parent_ids-mapped_parent_ids),parent_label_overlap_rate=len(mapped_parent_ids&system_parent_ids)/len(mapped_parent_ids),complete_parent_recall=len(mapped_parent_ids&system_parent_ids)/(len(mapped_parent_ids)-len(incomplete)),precision=None,precision_note='Not identifiable: positive-only file provides no labelled negatives or completeness guarantee',system_supported_allocation_lines=len(system_ids),allocation_overlap=len(gold_ids&system_ids),missed_gold_allocations=len(gold_ids-system_ids),extra_system_allocations=sorted(system_ids-gold_ids),allocation_recall=len(gold_ids&system_ids)/len(gold_ids),gold_allocations_under_fully_supported_parents=sum(len(p['allocations']) for p in july if p['sun_support_status']==v.SUPPORTED),gold_parent_clearing_status_counts=dict(Counter(p['cleared_status'] for p in bparents)),blank_date_parent_rows=sum(not p['date_cleared_raw'] for p in bparents),blank_date_supplemental_rows=sum(not p['date_cleared_raw'] for p in raw if p['row_kind']!='source_transaction'),discrepancy_classification_counts=dict(Counter(p['classification'] for p in discrepancies)),discrepancy_pattern_counts=dict(Counter(p['pattern'] for p in discrepancies)),benchmark_sanitizer_qa=qa)
    shadow_summaries=[];transitions=[]
    variants=[('CURRENT',{}),('PAYMENT_DAY_BUCKET',dict(day_group=True)),('DD_TO_ACH',dict(payment=True)),('INHERIT_ACCOUNT',dict(inherit_account=True)),('SIBLING_REFERENCE',dict(sibling_reference=True)),('DAY_PLUS_DD',dict(day_group=True,payment=True)),('COMBINED',dict(day_group=True,payment=True,inherit_account=True,sibling_reference=True))]
    for name,options in variants:
        results,derived=(current,[]) if not options else run_variant(transactions,sun,allocations,**options)
        summary=dict(variant=name,options=options,**comparison_metrics(results,current,mapped_parent_ids),derived_fields=derived)
        summary['monthly']=[dict(accounting_period=period,supported=sum(r['sun_support_status']==v.SUPPORTED for r in results if r['accounting_period']==period)) for period in sorted({r['accounting_period'] for r in results})]
        shadow_summaries.append(summary)
        for p in results:
            old=result_by_id[p['ims_transaction_id']]
            if p['sun_support_status']!=old['sun_support_status'] or p['reason_codes']!=old['reason_codes']:
                transitions.append(dict(variant=name,accounting_period=p['accounting_period'],original_parent_id=p['ims_transaction_id'],gold_present=p['ims_transaction_id'] in mapped_parent_ids if p['accounting_period']=='2026-07' else 'NO LABELS AVAILABLE',current_status=old['sun_support_status'],shadow_status=p['sun_support_status'],current_reasons=old['reason_codes'],shadow_reasons=p['reason_codes'],shadow_matched_sun_rows=p['matched_sun_rows']))
            p=dict(p,diagnostic_variant=name,diagnostic_only=bool(options))
        # Results already preserve original allocation records except explicitly
        # derived shadow Account fields, whose originals are in summary above.
        tagged=[dict(p,diagnostic_variant=name,diagnostic_only=bool(options)) for p in results]
        jsonl(out/f'{name.lower()}_results.jsonl',tagged)
    jsonl(out/'parent_crosswalk.jsonl',parent_crosswalk)
    jsonl(out/'allocation_crosswalk.jsonl',raw_allocation_rows)
    jsonl(out/'parent_comparison.jsonl',parent_rows)
    jsonl(out/'allocation_comparison.jsonl',allocation_rows)
    jsonl(out/'all_discrepancies.jsonl',discrepancies)
    jsonl(out/'sun_side_by_side.jsonl',candidate_rows)
    jsonl(out/'crosswalk_and_label_issues.jsonl',issues)
    jsonl(out/'shadow_transitions.jsonl',transitions)
    (out/'benchmark_metrics.json').write_text(json.dumps(metrics,indent=2,sort_keys=True)+'\n')
    (out/'shadow_summary.json').write_text(json.dumps(shadow_summaries,indent=2,sort_keys=True)+'\n')
    summary_rows=[dict(metric=k,value=value) for k,value in metrics.items() if k!='benchmark_sanitizer_qa']
    shadow_rows=[{k:value for k,value in r.items() if k not in ('monthly','derived_fields')} for r in shadow_summaries]
    notes=[dict(topic='Purpose',note='Positive-only benchmark diagnosis. No production rules changed. No false-positive/true-negative claims. A classification means candidate rule gap, not proof safe to promote.'),dict(topic='Benchmark row structure',note='76 Credit parents + 11 supplemental rows; all87 Backup Concur Report. 76 dated parents, zero blank parents, 11 blank supplemental dates.'),dict(topic='Allocation labels',note='All87 physical allocation lines crosswalk uniquely; locked sanitizer emits86 because filtered row20 is orphaned. Recovery uses global unique exact allocation signature, not adjacency.'),dict(topic='Parent semantics',note='73 complete allocation populations; three parents omit original unsupported components. 55/76 is parent-presence overlap; 55/73 is recall restricted to complete gold populations. The three partial labels cannot prove full-parent support.'),dict(topic='Date eligibility recommendation',note='This file supports actual-date parent eligibility only and provides no evidence for admitting blank parents. Child blanks must not determine eligibility. Prior explicit blank-parent authorization remains provisional; do not change production policy from absence of examples.'),dict(topic='Candidate evidence',note='SUN_Detail includes all exact-normalized-vendor rows and recorded candidates for each discrepant allocation, including original allocations absent from gold. Day-group columns describe a shadow hypothesis, not an approved match.'),dict(topic='Shadow isolation',note='Whole payment-day bucket, DD-to-ACH, account inheritance, sibling reference and combinations use isolated verifier modules and cloned allocations. Never fuzzy matching or arbitrary subsets. Check identity unchanged.'),dict(topic='Safety decision',note='No production promotion: no negative labels, no independent Jan–Jun labels, no verified payment-batch ID for day groups, payment policy pending Ascot, and account inheritance is one independent July parent.'),dict(topic='Inputs',note=str(BENCH)),dict(topic='Baseline rules',note=v.RULES_VERSION)]
    excel(out/'july_concur_benchmark_review.xlsx',[('Metrics',summary_rows),('Parent_Comparison',parent_rows),('Allocation_Comparison',allocation_rows),('All_Discrepancies',discrepancies),('SUN_Detail',candidate_rows),('Shadow_Summary',shadow_rows),('Shadow_Transitions',transitions),('Parent_Crosswalk',parent_crosswalk),('Allocation_Crosswalk',raw_allocation_rows),('Label_Issues',[dict(issue=json.dumps(issue,sort_keys=True)) for issue in issues]),('Read_Me',notes)])
    assert all(digest(path)==value for path,value in before.items())
    inputs=[BENCH,TRANSACTIONS,ALLOCATIONS,*SUN_FILES,SANITIZER,Path(v.__file__),Path(__file__),Path(__file__).with_name('shadow_variants.py')]
    generated=[p for p in out.rglob('*') if p.is_file()]
    audit=dict(baseline_rules_version=v.RULES_VERSION,production_rules_changed=False,benchmark_semantics=metrics['benchmark_semantics'],inputs=[dict(path=str(p),sha256=digest(p)) for p in inputs],outputs=[dict(path=str(p),sha256=digest(p)) for p in sorted(generated)],protected_files=before,protected_files_unchanged=True,normalization_adapter=['Actual Sheet1 aliased locally to locked AIC IMS reader','Fixed inspected July accounting period','Separate outputs','Correct actual source_sheet provenance to Sheet1 in adapter exports'])
    (out/'benchmark_manifest.json').write_text(json.dumps(audit,indent=2,sort_keys=True)+'\n')
    print('METRICS',json.dumps(metrics,indent=2))
    print('SHADOWS',json.dumps([{k:r[k] for k in ['variant','gold_recovered','gold_lost','july_supported','gold_overlap','newly_july_supported_not_in_gold','newly_ambiguous_parents','newly_reuse_conflict_parents','jan_jun_supported','jan_jun_newly_supported','jan_jun_lost_supported']} for r in shadow_summaries],indent=2))
    print('REVIEW WORKBOOK',(out/'july_concur_benchmark_review.xlsx').resolve())


if __name__=='__main__':
    main()
