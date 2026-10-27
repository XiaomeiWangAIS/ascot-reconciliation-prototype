"""Isolated alternative-source diagnostic for the inspected ConcurSUNNewJuly.

Does not change production normalization/matching. Actual Sheet1 provenance and
missing Bank Account Code are preserved. The sole verifier binding adaptation
is the source-population gate: exact actual Company + Bank Account Name + sheet.
The unlabeled G date column must be independently validated against the old
source's Paid Date using unique non-date evidence identities before use.
"""
import argparse
import hashlib
import importlib.util
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from openpyxl import load_workbook
from src.ascot import verify_ims_sun as production
from src.ascot.sanitize_sun_jnl import normalize, json_value

SOURCE=Path('data/raw/ConcurSUNNewJuly.xlsx')
OLD=Path('data/processed/sun_jnl/sun_jnl_2026-07.csv')
IMS=Path('data/processed/aic_ims_all_months_transactions.csv')
ALLOC=Path('data/processed/aic_ims_all_months_allocations.csv')
GOLD=Path('data/validation/july_concur_benchmark/processed/evaluation_confirmed')
# Exact inspected headers; G and R are genuinely unlabeled, not guessed aliases.
HEADERS=('Account','Description','CCY ','Amount','Total Amount','D/C',None,'Trans Ref',
         'Period','T0 YOA','T1 Trust Fund','T3 Cost Center','LOC','Company',
         'Bank Account Name (Custom 9)','Line Description','Payment Type',None)
MAPPING={0:'account_code',1:'description',2:'currency',3:'amount',4:'total_amount',
         5:'debit_credit',6:'paid_date',7:'transaction_reference',8:'period',9:'year_of_account',
         10:'trust_fund',11:'cost_center',12:'location',13:'company',14:'bank_account_name',
         15:'line_description',16:'payment_type_raw'}
COMPARE_FIELDS=['account_code','description','currency','amount','total_amount','debit_credit',
                'paid_date','transaction_reference','cost_center','company','bank_account_name',
                'line_description','payment_type_raw']


def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def jsonl(path,rows):path.write_text(''.join(json.dumps(r,sort_keys=True,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
def read_jsonl(path):return [json.loads(s) for s in Path(path).read_text().splitlines()]
def comparable(value,field):
    if value is None or str(value).strip()=='':return None
    if field in ('amount','total_amount'):return Decimal(str(value))
    return str(value).strip()


def actual_scope(rows):
    return sorted([r for r in rows if r.get('source_sheet')=='Sheet1'
        and r.get('company')=='AIC' and r.get('bank_account_name')=='AIC Disbursements (2693)'],
        key=production.row_key)


def adapt(old_population):
    cached=load_workbook(SOURCE,read_only=True,data_only=True)
    formulas=load_workbook(SOURCE,read_only=True,data_only=False)
    assert cached.sheetnames==formulas.sheetnames==['Sheet1']
    sheet=cached['Sheet1'];raw_sheet=formulas['Sheet1']
    assert tuple(next(sheet.iter_rows(min_row=1,max_row=1,values_only=True)))==HEADERS
    records=[];excluded=[];formula_rows=[];blank_rows=0
    for n,(cells,formula_cells) in enumerate(zip(sheet.iter_rows(min_row=2),raw_sheet.iter_rows(min_row=2)),2):
        values=[c.value for c in cells];raw=[c.value for c in formula_cells]
        if not any(v is not None for v in raw):blank_rows+=1;continue
        if values[13]!='AIC' or values[14]!='AIC Disbursements (2693)':
            excluded.append(dict(source_row=n,cached_values=values,raw_values=raw));continue
        item=dict(source_file=str(SOURCE),source_sheet='Sheet1',source_row=str(n),accounting_period='2026-07',
            bank_account_code=None,raw_values_json=json.dumps(values,default=json_value,ensure_ascii=False),
            raw_formula_values_json=json.dumps(raw,default=json_value,ensure_ascii=False),
            total_amount_raw=values[4])
        for col,field in MAPPING.items():
            value=normalize(values[col],field)
            item[field]=str(value) if isinstance(value,Decimal) else value
        # Cached Amount values are read as supplied; formulas are NOT evaluated
        # or copied from Total Amount by this adapter. Missing caches stay null.
        formula_fields={c.coordinate:c.value for c in formula_cells if c.data_type=='f'}
        item['source_formulas_json']=json.dumps(formula_fields,sort_keys=True)
        if any(c.data_type=='e' for c in formula_cells[:17]):raise ValueError(f'Excel error in detail row {n}')
        if formula_fields:formula_rows.append(dict(source_row=n,formulas=formula_fields,cached_amount=item['amount']))
        records.append(item)
    max_row=sheet.max_row
    cached.close();formulas.close()
    # Establish the unlabeled G column's semantics from independently identified
    # old rows, without using G or overwriting any new date/amount/reference.
    strict=[k for k in COMPARE_FIELDS if k not in ('paid_date','amount','line_description')]
    fallback=[k for k in COMPARE_FIELDS if k not in ('paid_date','transaction_reference','line_description')]
    indices=[]
    for fields in (strict,fallback):
        ix=defaultdict(list)
        for s in old_population:ix[tuple(comparable(s.get(k),k) for k in fields)].append(s)
        indices.append(ix)
    crosswalk=[];consumed=set()
    for r in records:
        choices=indices[0].get(tuple(comparable(r.get(k),k) for k in strict),[])
        method='NONDATE_REFERENCE_TOTAL_ACCOUNTING_IDENTITY'
        if len(choices)!=1:
            choices=indices[1].get(tuple(comparable(r.get(k),k) for k in fallback),[])
            method='NONDATE_AMOUNT_TOTAL_ACCOUNTING_IDENTITY'
        if len(choices)!=1:raise ValueError(f'Cannot independently validate date column for row {r["source_row"]}')
        previous=choices[0];key=production.row_key(previous)
        if key in consumed:raise ValueError('Alternative-source crosswalk not one-to-one')
        consumed.add(key)
        if r['paid_date']!=previous['paid_date']:raise ValueError('Unlabeled date column differs from validated Paid Date')
        differences={field:dict(old=previous.get(field),new=r.get(field)) for field in COMPARE_FIELDS
                     if comparable(previous.get(field),field)!=comparable(r.get(field),field)}
        crosswalk.append(dict(old_source=production.source_ref(previous),new_source=production.source_ref(r),
                             date_validation_method=method,paid_date_agrees=True,differences=differences))
    assert len(records)==len(old_population)==len(consumed)==190
    scope=dict(physical_rows_including_header=max_row,physical_rows_after_header=max_row-1,
        raw_nonempty_rows_after_header=len(records)+len(excluded),raw_concur_detail_rows=len(records),
        aic_scope_rows=len(actual_scope(records)),excluded_summary_annotation_rows=len(excluded),blank_rows=blank_rows,
        company_counts=dict(Counter(r['company'] for r in records)),bank_name_counts=dict(Counter(r['bank_account_name'] for r in records)),
        actual_aic_filter={'company':'AIC','bank_account_name':'AIC Disbursements (2693)','source_sheet':'Sheet1'},
        absent_bank_account_code='Preserved null; never derived from name',
        unlabeled_G_date_column_validation=dict(validated=len(crosswalk),disagreements=0,
            methods=dict(Counter(r['date_validation_method'] for r in crosswalk))),
        formula_amount_rows=[x for x in formula_rows if any(k.startswith('D') for k in x['formulas'])],
        field_difference_counts=dict(Counter(k for r in crosswalk for k in r['differences'])))
    return records,scope,crosswalk,excluded


def metrics(rows,scope):
    eligible=[p for p in rows if p['sun_eligible']]
    supported=[p for p in eligible if p['sun_support_status']==production.SUPPORTED]
    review=[p for p in eligible if p['sun_support_status']==production.REVIEW]
    allocations=[a for p in eligible for a in p['allocations']]
    reuse_alloc=[a for a in allocations if 'SUN_ROW_REUSE_CONFLICT' in a['reason_codes']]
    reused={production.row_key(c['sun_row']) for a in allocations for c in a['evidence_reuse_conflicts']}
    return dict(total_parents=len(rows),eligible_parents=len(eligible),supported_parents=len(supported),review_parents=len(review),
        support_rate=len(supported)/len(eligible),eligible_linked_allocations=len(allocations),
        supported_allocations=sum(a['sun_support_status']==production.SUPPORTED for a in allocations),
        review_allocations=sum(a['sun_support_status']==production.REVIEW for a in allocations),
        allocation_support_rate=sum(a['sun_support_status']==production.SUPPORTED for a in allocations)/len(allocations),
        backup_proposals=sum(len(p['allocations']) for p in supported),je_evidence_rows=sum(len(p['matched_sun_rows']) for p in supported),
        reuse_conflict_parents=sum('SUN_ROW_REUSE_CONFLICT' in p['reason_codes'] for p in review),
        reuse_conflict_allocations=len(reuse_alloc),reuse_conflict_source_rows=len(reused),
        ambiguous_parents=sum('MULTIPLE_PLAUSIBLE_MATCHES' in p['reason_codes'] for p in review),
        ambiguous_allocations=sum('MULTIPLE_PLAUSIBLE_MATCHES' in a['reason_codes'] for a in allocations),
        primary_review_reasons=dict(Counter(p['reason_code'] for p in review)),
        any_review_reasons=dict(Counter(reason for p in review for reason in p['reason_codes'])),aic_source_rows=scope)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=Path('data/validation/concur_new_july/processed/current_v6_2'))
    out=parser.parse_args().output_dir
    if out.exists():raise FileExistsError(f'Refusing to overwrite {out}')
    protected=[p for root in [Path('src'),Path('docs'),Path('tests'),Path('data/raw'),Path('data/processed'),
               Path('data/validation/new_july_2026/processed'),GOLD] for p in root.rglob('*') if p.is_file() and '__pycache__' not in str(p)]
    hashes={str(p):digest(p) for p in protected}
    m=json.loads((GOLD/'benchmark_manifest.json').read_text())
    for name in ['parent_crosswalk.jsonl','allocation_crosswalk.jsonl','crosswalk_and_label_issues.jsonl']:
        p=GOLD/name;entry=next(x for x in m['outputs'] if x['path']==str(p));assert digest(p)==entry['sha256']
    for item in m['inputs']:
        if item['path'] in (str(IMS),str(ALLOC),'data/raw/AIC IMS Concur Payments July 2026.xlsx'):assert digest(item['path'])==item['sha256']
    parents=[p for p in production.read_csv(IMS) if p['accounting_period']=='2026-07']
    allocations=[a for a in production.read_csv(ALLOC) if a['accounting_period']=='2026-07']
    old_sun=production.read_csv(OLD);old_population=production.aic_population(old_sun)
    records,scope,crosswalk,excluded=adapt(old_population)
    spec=importlib.util.spec_from_file_location('new_concur_diagnostic_verifier',Path(production.__file__))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    original_binding=production.aic_population
    module.aic_population=actual_scope
    assert not actual_scope([dict(records[0],company='AAIC')])
    assert not actual_scope([dict(records[0],bank_account_name='Unrelated account')])
    before=production.verify_transactions(parents,old_sun,allocations)
    after=module.verify_transactions(parents,records,allocations)
    assert production.aic_population is original_binding
    old_by={p['ims_transaction_id']:p for p in before};new_by={p['ims_transaction_id']:p for p in after}
    detail_by_old={production.row_key(r['old_source']):r for r in crosswalk}
    transitions=Counter();changes=[];reason_changes=[]
    for tid,p in new_by.items():
        previous=old_by[tid]
        assert p['sun_eligible']==previous['sun_eligible']
        if not p['sun_eligible']:
            assert not p['sun_evidence_attempted'] and not p['matched_sun_rows'];continue
        old_ok=previous['sun_support_status']==production.SUPPORTED;new_ok=p['sun_support_status']==production.SUPPORTED
        kind='supported_both' if old_ok and new_ok else 'old_only' if old_ok else 'new_only' if new_ok else 'review_both'
        transitions[kind]+=1
        item=dict(ims_transaction_id=tid,vendor=p['ims_source']['source_description'],signed_amount=p['ims_source']['source_signed_amount'],old_status=previous['sun_support_status'],new_status=p['sun_support_status'],old_reasons=previous['reason_codes'],new_reasons=p['reason_codes'])
        if old_ok!=new_ok:changes.append(item)
        if previous['reason_codes']!=p['reason_codes']:reason_changes.append(item)
    old_alloc={a['ims_allocation_id']:a for p in before for a in p['allocations']}
    new_alloc={a['ims_allocation_id']:a for p in after for a in p['allocations']}
    allocation_changes=[]
    for aid,a in new_alloc.items():
        old=old_alloc[aid]
        if old['sun_support_status']==a['sun_support_status']:continue
        x=a['ims_allocation']
        allocation_changes.append(dict(ims_transaction_id=a['ims_transaction_id'],allocation_id=aid,ims_source_row=x['source_row'],
            ims_amount=x['allocation_amount_numeric'],ims_account=x['account'],ims_cost_center=x['cost_center'],vendor=x['allocation_description'],
            old_status=old['sun_support_status'],new_status=a['sun_support_status'],old_reasons=old['reason_codes'],new_reasons=a['reason_codes'],
            old_matched_sun_rows=old['matched_sun_rows'],source_differences=[detail_by_old[production.row_key(r)] for r in old['matched_sun_rows']]))
    gold={p['original_transaction_id'] for p in read_jsonl(GOLD/'parent_crosswalk.jsonl')}
    ga={a['canonical_allocation_id'] for a in read_jsonl(GOLD/'allocation_crosswalk.jsonl')}
    incomplete={x['transaction_id'] for x in read_jsonl(GOLD/'crosswalk_and_label_issues.jsonl') if x['type']=='ORIGINAL_ALLOCATION_OMITTED_FROM_GOLD'}
    def gold_metrics(rows):
        supported={p['ims_transaction_id'] for p in rows if p['sun_support_status']==production.SUPPORTED}
        supported_a={a['ims_allocation_id'] for p in rows for a in p['allocations'] if a['sun_support_status']==production.SUPPORTED}
        return dict(gold_parents=len(gold),supported_gold_parents=len(supported&gold),complete_gold_supported=len(supported&(gold-incomplete)),
            complete_gold_total=len(gold-incomplete),supported_gold_rows=len(supported_a&ga),gold_rows=len(ga),
            review_gold_parents=len(gold-supported),parent_recall=len(supported&gold)/len(gold),allocation_recall=len(supported_a&ga)/len(ga),precision=None)
    summary=dict(rules_version=production.RULES_VERSION,diagnostic_only=True,new_source_scope=scope,
        old=metrics(before,len(old_population)),new=metrics(after,len(records)),eligible_parent_transitions=dict(transitions),
        changed_parent_statuses=changes,changed_parent_reasons=reason_changes,changed_allocation_statuses=allocation_changes,
        old_gold=gold_metrics(before),new_gold=gold_metrics(after),
        gold_parent_support_gained=[c for c in changes if c['ims_transaction_id'] in gold and c['new_status']==production.SUPPORTED],
        gold_parent_support_lost=[c for c in changes if c['ims_transaction_id'] in gold and c['old_status']==production.SUPPORTED])
    out.mkdir(parents=True)
    production.write_csv(out/'new_concur_canonical.csv',records,list(records[0]))
    jsonl(out/'source_crosswalk_and_differences.jsonl',crosswalk)
    jsonl(out/'excluded_nondetail_rows.jsonl',excluded)
    jsonl(out/'changed_parent_statuses.jsonl',changes)
    jsonl(out/'changed_allocation_statuses.jsonl',allocation_changes)
    production.export_results(out/'old_source_results',before,old_sun,[IMS,ALLOC,OLD])
    module.export_results(out/'new_source_results',after,records,[IMS,ALLOC,SOURCE])
    # Correct only this generated DIAGNOSTIC manifest's historical schema scope
    # constants. Actual source fields/provenance were never aliased or invented.
    mp=out/'new_source_results/verification_manifest.json';manifest=json.loads(mp.read_text())
    manifest.update(source_sheet='Sheet1',aic_entity_account=['AIC','AIC Disbursements (2693)',None],
        diagnostic_adapter_only=True,scope_adapter=scope['actual_aic_filter'],bank_account_code_present=False,
        schema_note='G date column empirically validated, no header inferred into source; null missing bank code; actual Sheet1 provenance',
        formula_policy='Use only stored cached workbook values; retain formulas; never evaluate/infer missing caches')
    mp.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
    (out/'comparison_summary.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n')
    lookup={a['allocation_id']:a for a in allocations};used=set()
    for p in after:
        for a in p['allocations']:assert a['ims_allocation']==lookup[a['ims_allocation_id']]
        if p['sun_support_status']!=production.SUPPORTED:continue
        assert p['allocation_net_passed']
        for ref in p['matched_sun_rows']:
            key=production.row_key(ref);assert key not in used;used.add(key)
    assert all(digest(p)==h for p,h in hashes.items())
    inputs=[SOURCE,OLD,IMS,ALLOC,Path(production.__file__),Path('src/ascot/sanitize_sun_jnl.py'),Path(__file__)]
    audit=dict(rules_version=production.RULES_VERSION,diagnostic_only=True,production_logic_changed=False,
        inputs=[dict(path=str(p),sha256=digest(p)) for p in inputs],
        outputs=[dict(path=str(p),sha256=digest(p)) for p in sorted(out.rglob('*')) if p.is_file()],
        protected_files=hashes,protected_files_unchanged=True,source_schema_mapping={str(k+1):f for k,f in MAPPING.items()},scope=scope)
    (out/'diagnostic_manifest.json').write_text(json.dumps(audit,indent=2,sort_keys=True)+'\n')
    print(json.dumps(summary,indent=2,sort_keys=True))
    print('ARTIFACT DIRECTORY:',out.resolve())


if __name__=='__main__':main()
