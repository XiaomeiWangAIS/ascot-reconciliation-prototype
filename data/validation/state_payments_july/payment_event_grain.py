"""Offline natural-obligation/payment-grain diagnostics; no production imports.

All grouping keys and identity hypotheses below are independent of IMS amounts.
Exact Filing is an obligation candidate, not an asserted bank-payment identifier.
"""
from collections import Counter, defaultdict
import csv
from datetime import datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import subprocess

from design_diagnostic import ROOT, GOLD, SOURCE, CANONICAL, read_workbook, extract, money, digest, table

OUT = ROOT / 'docs/state_payments_payment_event_grain'
REPORT = ROOT / 'docs/STATE_PAYMENTS_PAYMENT_EVENT_GRAIN_DIAGNOSTIC.md'

# Bounded July identity hypotheses. No amount, date proximity, row number, GL or
# gold membership participates in these selectors. Tier 2/3 need approval;
# reporting a deterministic expansion is not claiming a verified legal payee.
IDENTITIES = {
    'City of Chicago': dict(tier=1, patterns=[r'\bcity of chicago\b'],
        basis='Exact City of Chicago phrase occurs in IMS and Filing; IL source corroborates jurisdiction.'),
    'Joliet Fire Department': dict(tier=1, patterns=[r'\bjoliet\b'],
        basis='Exact Joliet local-authority name in IMS and Filing within IL; Fire Department vs Foreign Fire Tax is compatible purpose, not text equality of full payee.'),
    'Compensation Advisory Org of Michigan (CAOM)': dict(tier=1, patterns=[r'\bcaom\b'],
        basis='IMS explicitly supplies parenthetical CAOM; source supplies Q3 CAOM Assessment within MI.'),
    'West Virginia Life and Health Insurance Guaranty Association': dict(tier=2, patterns=[r'\blhiga\b'],
        basis='Deterministic initials Life Health Insurance Guaranty Association -> LHIGA, omitting and/state; source LHIGA Class A Assessment. Proposed expansion, not externally validated.'),
    'Michigan Workers Compensation Placement Facility': dict(tier=2, patterns=[r'\bwcpf\b'],
        basis='Deterministic initials Workers Compensation Placement Facility -> WCPF, omitting state; source Q3 WCPF Assessment. MACP remains a separate acronym.'),
    'Kentucky Workers’ Compensation Funding Commission': dict(tier=3, patterns=[r'\bwc\b',r'\bfunding\b'],
        basis='Explicit proposed Workers Compensation -> WC abbreviation plus shared Funding purpose; Q2 WC Funding Premium Report. Program alias requires business confirmation.'),
    'Arizona Automobile Theft Authority': dict(tier=3, patterns=[r'\bauto theft\b'],
        basis='Explicit proposed Automobile -> Auto abbreviation with shared Theft purpose; 1st Half Auto Theft Assess. Controlled purpose alias, not fuzzy similarity.'),
}

# Mapping and grouping hypotheses declared before inspecting any target totals.
RULES = {
    'STATE_DATE_BASELINE': ('state','payment_date'),
    'STATE_DATE_FILING_EXACT': ('state','payment_date','filing'),
    'STATE_DATE_FILING_NORMALIZED': ('state','payment_date','filing_identity'),
    'STATE_DATE_FILING_PAY_TYPE': ('state','payment_date','filing_identity','pay_type'),
    'STATE_DATE_PAY_TYPE_COMPARATOR': ('state','payment_date','pay_type'),
    'STATE_DATE_GL_REJECTED_COMPARATOR': ('state','payment_date','gl_account'),
    'LITERAL_IDENTITY_FILING': ('state','payment_date','filing_identity','pay_type'),
    'PLUS_DERIVED_ACRONYMS_FILING': ('state','payment_date','filing_identity','pay_type'),
    'PLUS_CONTROLLED_PURPOSE_ALIASES_FILING': ('state','payment_date','filing_identity','pay_type'),
}
TIERS = {'LITERAL_IDENTITY_FILING':1,'PLUS_DERIVED_ACRONYMS_FILING':2,
    'PLUS_CONTROLLED_PURPOSE_ALIASES_FILING':3}


def normalize_filing(value):
    """Case and repeated whitespace only; retain program/year/location words."""
    return ' '.join(str(value or '').casefold().split())


def write_csv(name, rows):
    with (OUT/name).open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)


def load_inputs():
    raw, source_audit=read_workbook(SOURCE)
    original, gold_audit=read_workbook(GOLD)
    with CANONICAL.open(encoding='utf-8-sig',newline='') as stream:
        canonical=list(csv.DictReader(stream))
    source=[]
    for n,r in enumerate(raw,2):
        assert r[0] and r[1]=='AIC' and isinstance(r[10],(int,float))
        assert r[2] is None or isinstance(r[2],datetime)
        assert money(r[8])+money(r[9])==money(r[10])
        source.append(dict(source_row=n,state=r[0],company=r[1],payment_date=r[2].date().isoformat() if r[2] else '',
            filing=r[3],filing_identity=normalize_filing(r[3]),pay_type=r[11],owed_amount=money(r[8]),
            bank_fee=money(r[9]),total=money(r[10]),gl_account=str(r[6]),cost_center=r[5],
            business_units=r[7],expense_year=r[4],reference=str(r[12] or '')))
    gold=[]
    for n,r in enumerate(original,2):
        assert r[4]==r[10] and money(r[6])<0 and not money(r[5])
        pp=[p for p in canonical if p['transaction_datetime']==r[0].date().isoformat()
            and p['source_description'].strip()==r[4].strip() and money(p['source_signed_amount'])==money(r[6])]
        assert len(pp)==1
        p=pp[0];name,code,trigger,pattern,failure,note=extract(r[4])
        gold.append(dict(ims_transaction_id=p['transaction_id'],ims_description=r[4],ims_amount=-money(r[6]),
            extracted_state=code,extracted_state_name=name,gold_source_row=n,trigger_text=trigger,
            extraction_pattern=pattern,extraction_failure=failure,extraction_note=note,
            transaction_date=r[0].date().isoformat(),date_cleared=r[7],displayed_allocation_amount=money(r[11])))
    assert len(gold)==28 and len({p['ims_transaction_id'] for p in gold})==28
    return gold,source,source_audit,gold_audit


def identity_link(parent,row,limit=3):
    if not parent['extracted_state'] or parent['extracted_state']!=row['state']:
        return None
    hypothesis=IDENTITIES.get(parent['ims_description'])
    if hypothesis and hypothesis['tier']<=limit and all(re.search(p,row['filing_identity']) for p in hypothesis['patterns']):
        return hypothesis
    return None


def event_id(rule,key):
    return rule+':'+hashlib.sha256(json.dumps(key).encode()).hexdigest()[:14]


def build_groups(source,rule):
    groups=defaultdict(list)
    fields=RULES[rule]
    for row in source:
        key=tuple(row[field] for field in fields)
        groups[key].append(row)
    return {key:sorted(rows,key=lambda r:r['source_row']) for key,rows in sorted(groups.items())}


def run_rule(gold,source,rule):
    groups=build_groups(source,rule);fields=RULES[rule]
    assert sum(len(rows) for rows in groups.values())==len(source)
    equal,claims,blocked={},defaultdict(set),{}
    for p in gold:
        tid=p['ims_transaction_id']; keys=[];bad=[]
        for key,rows in groups.items():
            first=rows[0]
            if not p['extracted_state'] or first['state']!=p['extracted_state'] or not first['payment_date']:
                continue
            if rule in TIERS and not identity_link(p,first,TIERS[rule]):
                continue
            if sum((r['total'] for r in rows),Decimal(0))!=p['ims_amount']:
                continue
            keys.append(key);claims[key].add(tid)
            # Missing dates invalidate only the same proposed non-date identity.
            # Filing-specific scope is a hypothesis being tested, not a repair
            # silently applied to the earlier state-only diagnostic.
            if any(not r['payment_date'] and all(r[f]==first[f] for f in fields if f!='payment_date') for r in source):
                bad.append(key)
        equal[tid]=keys;blocked[tid]=bad
    results=[]
    for p in sorted(gold,key=lambda p:p['gold_source_row']):
        tid=p['ims_transaction_id'];keys=equal[tid]
        conflict=any(len(claims[key])>1 for key in keys)
        if p['extraction_failure']:
            reason=p['extraction_failure']
        elif rule in TIERS and not any(identity_link(p,r,TIERS[rule]) for r in source):
            reason='DESCRIPTION_FILING_IDENTITY_NOT_ESTABLISHED'
        elif blocked[tid]: reason='UNDATED_RELEVANT_EVENT_COMPONENT'
        elif len(keys)>1:reason='MULTIPLE_EVENT_GROUP_MATCHES'
        elif conflict:reason='EVIDENCE_REUSE_CONFLICT'
        elif not keys:reason='NO_EVENT_AMOUNT_MATCH'
        else:reason='RECOVERED'
        selected=groups[keys[0]] if reason=='RECOVERED' else []
        results.append(dict(ims_transaction_id=tid,ims_description=p['ims_description'],ims_amount=p['ims_amount'],
            extracted_state=p['extracted_state'],rule=rule,result=reason,
            candidate_event_ids='|'.join(event_id(rule,key) for key in keys),candidate_count=len(keys),
            source_rows='|'.join(str(r['source_row']) for r in selected),
            group_total=str(sum((r['total'] for r in selected),Decimal(0))) if selected else '',
            source_dates='|'.join(sorted({r['payment_date'] for r in selected})),
            filings=' | '.join(dict.fromkeys(r['filing'] for r in selected)),
            component_count=len(selected),evidence_reuse_conflict=conflict,
            blocked_equal_group_count=len(blocked[tid])))
    used=[n for r in results if r['result']=='RECOVERED' for n in r['source_rows'].split('|')]
    assert len(used)==len(set(used)),(rule,'accepted reuse')
    return results,groups


def relationship(parent,row):
    link=identity_link(parent,row)
    if link:
        return {1:'EXPLICIT_SHARED_NAME_OR_ACRONYM',2:'PROPOSED_MECHANICAL_INITIALISM',3:'PROPOSED_CONTROLLED_PURPOSE_ALIAS'}[link['tier']],link['basis']
    description=parent['ims_description']
    if not parent['extracted_state']:
        if description=='Melrose Park Fire Department' and re.search(r'\bmelrose\b',row['filing_identity']):
            return 'PARTIAL_LOCATION_UNAPPROVED','Melrose lacks Park; not an approved identity or state extraction.'
        if description in ('Division of Workers Compensation',"Division of Workers' Compensation") and re.search(r'\bwc\b|workers compensation',row['filing_identity']):
            return 'BROAD_WC_THEME_NO_JURISDICTION','Multiple states/programs have WC filings; no independent jurisdiction or specific obligation.'
        return 'NO_INDEPENDENT_JURISDICTION_OR_PAYEE_LINK','All-state inspection only, not an eligible candidate or amount-based mapping.'
    if description=='District of Columbia Life and Health Insurance Guaranty Association':
        return 'SHARED_HEALTH_THEME_NOT_SAME_PROGRAM_PROVED','Health Benefits Plan assessment is not text proof of guaranty-association identity.'
    if description=='MN Dept of Labor & Industry-Financial Services':
        return 'AGENCY_TO_SCF_OR_AUDIT_PROGRAM_UNPROVEN','Description does not name SCF or the audit fee; different Filings/channels separate source obligations.'
    if description=='Industrial Commission of Arizona':
        return 'AGENCY_TO_WC_PROGRAM_UNPROVEN','Description does not name WC estimated payments; source has no payee/agency field.'
    return 'STATE_AND_BROAD_AGENCY_ONLY','Same jurisdiction is known, but Description does not independently select this Filing/purpose; equality is not identity.'


def main():
    assert subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip()=='feature/state-payment-verification'
    protected={str(p.relative_to(ROOT)):digest(p) for base in ('src','tests') for p in (ROOT/base).rglob('*') if p.is_file() and '__pycache__' not in str(p)}
    protected.update({str(p.relative_to(ROOT)):digest(p) for p in (GOLD,SOURCE,CANONICAL)})
    gold,source,source_audit,gold_audit=load_inputs()
    OUT.mkdir(parents=True,exist_ok=True)
    write_csv('source_rows.csv',source)
    write_csv('gold_parents.csv',gold)
    links=[dict(ims_description=d,tier=h['tier'],filing_patterns=' AND '.join(h['patterns']),basis=h['basis'],
        amount_used_for_identity=False) for d,h in IDENTITIES.items()]
    write_csv('identity_hypotheses.csv',links)
    results=[];inventories=[];summaries=[];all_results={}
    for rule in RULES:
        rr,groups=run_rule(gold,source,rule)
        assert rr==run_rule(list(reversed(gold)),list(reversed(source)),rule)[0]
        all_results[rule]=rr;results.extend(rr)
        for key,rows in groups.items():
            first=rows[0]
            inventories.append(dict(rule=rule,event_id=event_id(rule,key),group_key=json.dumps(dict(zip(RULES[rule],key))),
                state=first['state'],payment_date=first['payment_date'],component_count=len(rows),
                component_rows='|'.join(str(r['source_row']) for r in rows),
                component_amounts='|'.join(str(r['total']) for r in rows),group_total=sum((r['total'] for r in rows),Decimal(0)),
                filings=' | '.join(dict.fromkeys(r['filing'] for r in rows)),
                filing_count=len({r['filing_identity'] for r in rows}),pay_types='|'.join(sorted({r['pay_type'] for r in rows})),
                date_valid=bool(first['payment_date'])))
        counts=Counter(r['result'] for r in rr)
        summaries.append(dict(rule=rule,gold_parents=28,recovered=counts['RECOVERED'],
            ambiguous=counts['MULTIPLE_EVENT_GROUP_MATCHES']+counts['EVIDENCE_REUSE_CONFLICT'],
            unresolved=28-counts['RECOVERED']-counts['MULTIPLE_EVENT_GROUP_MATCHES']-counts['EVIDENCE_REUSE_CONFLICT'],
            evidence_reuse_conflict_parents=sum(r['evidence_reuse_conflict'] for r in rr),
            multirow_recoveries=sum(r['component_count']>1 for r in rr if r['result']=='RECOVERED'),
            dated_group_count=sum(bool(rows[0]['payment_date']) for rows in groups.values()),
            multi_filing_dated_groups=sum(bool(rows[0]['payment_date']) and len({r['filing_identity'] for r in rows})>1 for rows in groups.values()),
            recall=counts['RECOVERED']/28))
    write_csv('rule_results_all_gold.csv',results)
    write_csv('group_inventory.csv',inventories)
    write_csv('rule_summary.csv',summaries)
    source_groups=build_groups(source,'STATE_DATE_FILING_PAY_TYPE')
    fee_records=[]
    for key,rows in source_groups.items():
        principal=[r for r in rows if r['owed_amount']!=0]
        fee=[r for r in rows if r['bank_fee']!=0]
        if not fee:continue
        fee_records.append(dict(state=key[0],payment_date=key[1],filing_identity=key[2],pay_type=key[3],
            principal_rows='|'.join(str(r['source_row']) for r in principal),
            principal_amount=sum((r['owed_amount'] for r in principal),Decimal(0)),
            fee_rows='|'.join(str(r['source_row']) for r in fee),fee_amount=sum((r['bank_fee'] for r in fee),Decimal(0)),
            group_total=sum((r['total'] for r in rows),Decimal(0)),
            same_cost_center=len({r['cost_center'] for r in rows})==1,
            principal_gl_accounts='|'.join(sorted({r['gl_account'] for r in principal})),
            fee_gl_accounts='|'.join(sorted({r['gl_account'] for r in fee})),
            status='PRINCIPAL_PLUS_FEE_OBLIGATION' if principal else 'FEE_ONLY_NO_PRINCIPAL_IN_SOURCE'))
    write_csv('principal_fee_groups.csv',fee_records)
    comparisons=[]
    for p in gold:
        # Unknown-state cases inspect the entire source without promoting any
        # state inferred from an amount or a plausible theme.
        relevant=[r for r in source if r['state']==p['extracted_state']] if p['extracted_state'] else source
        for r in relevant:
            relation,note=relationship(p,r)
            key=tuple(r[f] for f in RULES['STATE_DATE_FILING_PAY_TYPE'])
            comparisons.append(dict(ims_transaction_id=p['ims_transaction_id'],ims_description=p['ims_description'],
                ims_amount=p['ims_amount'],extracted_state=p['extracted_state'],state_payment_date=r['payment_date'],
                source_row=r['source_row'],filing=r['filing'],pay_type=r['pay_type'],owed_amount=r['owed_amount'],
                bank_fee=r['bank_fee'],total=r['total'],gl_account=r['gl_account'],cost_center=r['cost_center'],
                description_filing_relationship=relation,candidate_payment_event=event_id('STATE_DATE_FILING_PAY_TYPE',key),
                source_state=r['state'],scope='KNOWN_STATE_ALL_ROWS' if p['extracted_state'] else 'ALL_STATES_DIAGNOSTIC_ONLY',notes=note))
    write_csv('description_filing_all_relevant_rows.csv',comparisons)
    # Diagnostic invariants, including negative cases, never production rules.
    assert sum(r['bank_fee']!=0 for r in source)==17
    assert all(r['gl_account']=='1020862' for r in source if r['bank_fee'])
    assert all(r['same_cost_center'] for r in fee_records if r['status']=='PRINCIPAL_PLUS_FEE_OBLIGATION')
    assert len({tuple(v for k,v in r.items() if k!='source_row') for r in source})==len(source)
    assert len([r for r in source if not r['payment_date']])==4
    assert not any(r['owed_amount'] and r['bank_fee'] for r in source)
    synthetic=[dict(gold[0],ims_transaction_id='X1',extracted_state='XX',extraction_failure='',ims_amount=Decimal(10),gold_source_row=1),
        dict(gold[0],ims_transaction_id='X2',extracted_state='XX',extraction_failure='',ims_amount=Decimal(10),gold_source_row=2)]
    row=dict(source[0],state='XX',payment_date='2026-07-01',filing='Independent',filing_identity='independent',total=Decimal(10))
    assert all(r['result']=='EVIDENCE_REUSE_CONFLICT' for r in run_rule(synthetic,[row],'STATE_DATE_FILING_EXACT')[0])
    assert run_rule(synthetic[:1],[row,dict(row,source_row=999,total=Decimal(1))],'STATE_DATE_FILING_EXACT')[0][0]['result']=='NO_EVENT_AMOUNT_MATCH'
    assert run_rule(synthetic[:1],[row,dict(row,source_row=999,payment_date='2026-07-02')],'STATE_DATE_FILING_EXACT')[0][0]['result']=='MULTIPLE_EVENT_GROUP_MATCHES'
    stats=dict(source_rows=len(source),dated_rows=sum(bool(r['payment_date']) for r in source),
        undated_rows=sum(not r['payment_date'] for r in source),principal_only_rows=sum(bool(r['owed_amount']) and not r['bank_fee'] for r in source),
        fee_only_rows=sum(bool(r['bank_fee']) and not r['owed_amount'] for r in source),
        principal_and_fee_same_row=sum(bool(r['bank_fee']) and bool(r['owed_amount']) for r in source),
        fee_groups_with_principal=sum(r['status']=='PRINCIPAL_PLUS_FEE_OBLIGATION' for r in fee_records),
        fee_groups_without_principal=sum(r['status']=='FEE_ONLY_NO_PRINCIPAL_IN_SOURCE' for r in fee_records),
        normalization_changes_partition=False,precision=None,rules=summaries,source_audit=source_audit,gold_audit=gold_audit)
    # Check normalization and Pay Type do not change this sample's Filing partitions.
    def partition(rule):
        return {tuple(r['source_row'] for r in rows) for rows in build_groups(source,rule).values()}
    assert partition('STATE_DATE_FILING_EXACT')==partition('STATE_DATE_FILING_NORMALIZED')==partition('STATE_DATE_FILING_PAY_TYPE')
    (OUT/'summary.json').write_text(json.dumps(stats,indent=2)+'\n')
    report(gold,source,all_results,summaries,inventories,fee_records,stats)
    assert all(digest(ROOT/path)==sha for path,sha in protected.items()),'Protected source/production file changed'
    manifest=dict(branch='feature/state-payment-verification',head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        inputs={str(p.relative_to(ROOT)):digest(p) for p in (GOLD,SOURCE,CANONICAL)},
        scripts={str(p.relative_to(ROOT)):digest(p) for p in (Path(__file__),ROOT/'data/validation/state_payments_july/design_diagnostic.py')},
        report_sha256=digest(REPORT),outputs={p.name:digest(p) for p in sorted(OUT.iterdir()) if p.is_file() and p.name!='manifest.json'},
        protected_source_and_production_files_unchanged=True,
        validation=['Every source row retained in each grouping inventory','All 28 parents retained in every rule','No accepted evidence reuse within a rule',
            'Reversed inputs produce identical results','Exact/normalized Filing partitions agree','Principal/fee arithmetic','Synthetic reuse, competing dates and no-subset cases'],
        scope='Positive gold diagnostic only; structural recovery is not independent Description/Filing identity validation')
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({k:v for k,v in stats.items() if not k.endswith('_audit')},indent=2))


def report(gold,source,all_results,summaries,inventory,fees,stats):
    by_rule={r['rule']:r for r in summaries}
    raw=all_results['STATE_DATE_FILING_EXACT']
    strongest=all_results['PLUS_CONTROLLED_PURPOSE_ALIASES_FILING']
    by_id={p['ims_transaction_id']:p for p in gold}
    # Explicit known counterexamples are defined by source programme/city
    # identities, not sums. Multi-Filing groups elsewhere are not automatically
    # false (LA/MA are the important opposite examples).
    contexts = {
        'UT estimated payment + fraud': ('UT','2026-07-23',{'q2 est pmt','fraud assessment'}),
        'MI CAOM + WCPF': ('MI','2026-07-21',{'q3 caom assessment','q3 wcpf assessment'}),
        'IL Joliet + Melrose': ('IL','2026-07-23',{'foreign fire tax local gov - joliet','foreign fire tax local gov - melrose'}),
        'CO estimated payment + WC surcharge': ('CO','2026-07-22',{'q2 est pmt','1st half wc surcharge form'}),
    }
    witnesses=[]
    for group in inventory:
        for label,(state,day,filings) in contexts.items():
            observed={normalize_filing(x) for x in group['filings'].split(' | ')}
            if group['state']==state and group['payment_date']==day and filings <= observed:
                witnesses.append(dict(rule=group['rule'],counterexample=label,event_id=group['event_id'],
                    source_rows=group['component_rows'],filings=group['filings'],group_total=group['group_total'],
                    interpretation='Combines separately identifiable obligations; not proof of one payment event'))
    write_csv('known_overaggregation_witnesses.csv',witnesses)
    witness_table=table(['Rule','Known overaggregation context','Combined rows','Total'],
        [(r['rule'],r['counterexample'],r['source_rows'],r['group_total']) for r in witnesses])
    lines=['# State Payments payment-event grain: July diagnostic',
        '**Diagnostic only.** Branch `feature/state-payment-verification`; inherited Concur feature `911b67cc1efbd6b94f621565b79acf97dd3a2ca9` unchanged. No production verifier, sanitizer, routing, workbook update, commit or merge. Inputs are the updated `statepayments_backup_forIMS_july2026.xlsx` and positive-only `ims_supported_by_statepayment_july2026.xlsx`; canonical IMS is read only to attach existing parent IDs. No Concur run.',
        '## Findings',
        f'**Filing is a useful obligation identity, but is not established as a universal bank-payment identity.** Exact State + Date + Filing produces **{by_rule["STATE_DATE_FILING_EXACT"]["recovered"]}/28 structurally unique amount matches** (60.71%). It splits the known Utah, Michigan, Joliet and Colorado overaggregations without selecting amounts to form groups. It also splits two known multi-Filing gold payments (LA and MA), so no single tested source key consistently equals an IMS payment.',
        '**Description identity is much less complete than structural amount recovery.** Literal shared city/acronym evidence supports 3/28 under a strict identity gate. Two transparent derived initialisms raise that to 5/28; adding two controlled purpose-abbreviation hypotheses raises it to 7/28. These are nested diagnostic tiers, not three additive support populations. The 17 structural matches must not be described as 17 independently identified agency/Filing relationships. No precision estimate is possible.',
        'State extraction remains **20/28**; none of the eight previously unsafe descriptions gains a safe jurisdiction from independent Filing evidence. No fuzzy matching, generic geographic dictionary or amount-to-state inference was added. Positive gold labels are preserved for all 28 cases; gold membership is not a production criterion.',
        '## Actual source and missing dates',
        f'The updated workbook contains **{stats["source_rows"]} populated components**, 117 dated and four undated (NJ row 119, OR 120, CT 121, MN 122). The declared range reaches row {stats["source_audit"]["max_row"]}; a streaming scan verifies the last populated row is 122 and ignores formatting-only rows. All 121 records are retained in each group inventory; undated groups are never eligible for dated support. There is one Company, AIC. No event/remittance/bank-debit ID or recipient-agency field exists for electronic payments. Filing is an obligation label; Pay Type is a channel; GL/Cost Center/Business Units are accounting classifications.',
        'The earlier state/date baseline conservatively blocked MN because its new undated row might belong to any MN date. Under a **proposed Filing-specific** scope, dated `1st Half SCF Assessment` and undated `Q2 Indirect Desk Audit Fee` / Check are distinct named obligations. Thus the SCF source group is structurally testable again without ignoring the audit-fee row. This is an explicit grain hypothesis, not a correction silently applied to the earlier report. The IMS agency-to-SCF identity still lacks independent proof.',
        '## Observable grouping hypotheses, defined before amount comparison',
        table(['Key / field','Pre-amount rationale','Observed limitation'],[
            ('State + Date','Same jurisdiction/day; baseline only','Combines multiple obligations/programs/local authorities; date is not a payment ID.'),
            ('State + Date + exact Filing','Repeats the same named obligation and due-period wording; naturally retains associated fee/GL components','Can split one bank payment across different obligations; repeated same-Filing payments on one day cannot be ruled out.'),
            ('State + Date + normalized Filing','Only casefold and whitespace collapse; retains years, periods, cities, programme tokens','No additional collisions or mergers occur in July; semantic families are not inferred.'),
            ('State + Date + Filing + Pay Type','Named obligation plus channel consistency; prevents future cross-channel merging','No partition change in July; Pay Type does not identify a transfer.'),
            ('State + Date + Pay Type','A channel/day batch hypothesis, tested as comparator','Still combines UT estimated payment/fraud, MI CAOM/WCPF and IL Joliet/Melrose; not a general event identity.'),
            ('State + Date + GL Account','Rejected accounting-key comparator','Splits principal from bank fees and can combine unrelated programmes with the same GL; not an economic payment identity.'),
            ('Check reference','An explicit payment instrument identifier when populated','31 populated check references are unique; three new Check rows lack references and all electronic rows lack this identifier. No gold parent is a Check.'),
            ('Cost Center / Business Units / PY-CY','Useful classification/corroboration','Most candidate payments share FINU; WV same-Filing rows span GL/business units. LA obligations differ in business-unit scope yet one parent pays both.'),
            ('Adjacent source rows','Observed corroboration of fee splits','Adjacency also joins UT, MI, IL and CO unrelated obligations; reordering does not change any result. Never a group key.'),
            ('Filing family/common programme','Could bridge several legal obligations if documented in a payment instruction','No explicit family/remittance identifier exists for LA Fraud + LIR or MA PTF + SF. No family constructed from their sums or gold outcomes.')]),
        'For each hypothesis the source partition is constructed globally before reading any target amount; all rows in a group are summed, with signed Total. Every admissible group is considered before assignment. Exact equality confirms a candidate; it never chooses component membership. No date proximity, arbitrary subset search, mixed-date grouping, fuzzy names or first-match assignment is used.',
        '## Principal and fee structure',
        f'**{stats["principal_only_rows"]} principal-only rows, {stats["fee_only_rows"]} fee-only rows, {stats["principal_and_fee_same_row"]} rows containing both.** Total equals Owed Amount + Bank Fee on all 121 rows. All 17 fee rows post to GL 1020862. Sixteen fee rows have principal counterpart(s) under the same State + Date + exact Filing + Pay Type; these sixteen groups also have one Cost Center each. One is a fee-only obligation with no principal in this source. No exact duplicate record was found.',
        'Fee attachment is to the complete named obligation, not necessarily one principal row. WV July 14 Q2 Est Pmt has two principal rows, 5608.00 + 10749.00, and one 17.50 fee; assigning that fee to a single principal would be arbitrary. HI July 8 June Est Pmt has only a 17.50 fee: absence of a principal row cannot be repaired by inventing an amount. A fee can be a legitimate whole bank charge, but this positive sample cannot establish completeness for that fee-only obligation.',
        table(['State/date','Filing identity','Principal rows / sum','Fee rows / sum','Complete obligation total','Structure'],[(f"{r['state']} {r['payment_date']}",r['filing_identity'],f"{r['principal_rows']} / {r['principal_amount']}",f"{r['fee_rows']} / {r['fee_amount']}",r['group_total'],r['status']) for r in fees]),
        'Named successful structures: NY rows 12–13 = 3070.75 + 17.50 = 3088.25; DC 4–5 = 100.00 + 17.50 = 117.50; WV 20–21 = 400.00 + 1.59 = 401.59. These are single-Filing obligations. LA 59–60 = 6629.67 + 1.50 = 6631.17 and 61–62 = 61535.22 + 1.50 = 61536.72 are **two** natural obligation groups; their complete state/day sum 68167.89 agrees with the gold payment. The source does not explicitly identify their joint remittance. MA rows 66–67 are two principal-only Filings, 2891.73 + 1006.27 = 3898.00, also one gold parent. These are counterexamples to equating one Filing with one bank payment.',
        '## Description ↔ Filing evidence',
        'The all-row comparison CSV contains the requested IMS and source columns, relationship classification and candidate event ID. For a known state it includes **all** records for that state, including other dates and undated rows. For each unsafe-state description it includes **all 121 source rows**, labelled all-state inspection only; no amount-derived jurisdiction is filled in.',
        table(['IMS Description','Filing selector','Tier','Independent identifying evidence / limitation'],[(d,' AND '.join(h['patterns']),h['tier'],h['basis']) for d,h in IDENTITIES.items()]),
        'Tier 1 uses literally shared distinctive names/acronyms. Tier 2 uses a mechanically derived programme initialism within the already extracted state, with no fuzzy expansion. Tier 3 uses enumerated abbreviation/purpose aliases whose business meaning needs confirmation. These configuration entries contain no amounts, target dates or source row IDs. A deterministic string transform does not by itself prove legal payee identity.',
        'Most other descriptions name a broad agency while Filing names a tax or programme. The source lacks a payee/recipient field to bridge them. Examples: NY Financial Services vs Fire Insurance Fee/MVLEF/WC surcharge; MS Revenue vs estimated payment/WC annual assessment; MN Labor & Industry vs SCF/audit; Illinois Insurance vs IC operations surcharge; NV Taxation vs estimated payment/fraud. Same jurisdiction plus an equal amount is not independent proof of a specific purpose. DC guaranty-association wording and Health Benefits Plan assessment share health context, but their programme identities are not established as equal.',
        '## Diagnostic results on all 28 gold parents',
        table(['Rule','Recovered','Ambiguous relationships','Other unresolved','Reuse-conflict parents','Multirow recoveries','Dated groups','Groups combining Filings'],[(r['rule'],r['recovered'],r['ambiguous'],r['unresolved'],r['evidence_reuse_conflict_parents'],r['multirow_recoveries'],r['dated_group_count'],r['multi_filing_dated_groups']) for r in summaries]),
        witness_table,
        'No tested Filing-based group combines distinct raw obligation names in these four contexts; nevertheless a repeated same-name obligation on one date could represent separate payments, which this positive sample cannot rule out. Multi-Filing counts are structural flags, not false-positive counts: LA and MA demonstrate legitimate multi-obligation gold payments. The GL comparator can also overcombine fee components from separate obligations.\n\n'
        'The first six rows measure structural amount coincidences under each preformed partition, **not independent Description/Filing identity confirmation**. The GL row is explicitly rejected as an event definition even if some sums coincide. The final three rows require identity selectors in addition to the same natural Filing/channel group. Ambiguity counts cover multiple equal candidate groups or competing parent claims; unresolved includes unsafe state and missing identity. No evidence is reused within any rule; alternative rules are separate experiments, never pooled or allowed to own the same parent simultaneously.',
        table(['IMS ID','Description','Amount','State','Exact-Filing structural result','Literal identity','+ initialisms','+ purpose aliases'],[(p['ims_transaction_id'],p['ims_description'],p['ims_amount'],p['extracted_state'] or 'UNRESOLVED',
            next(r['result'] for r in raw if r['ims_transaction_id']==p['ims_transaction_id']),
            next(r['result'] for r in all_results['LITERAL_IDENTITY_FILING'] if r['ims_transaction_id']==p['ims_transaction_id']),
            next(r['result'] for r in all_results['PLUS_DERIVED_ACRONYMS_FILING'] if r['ims_transaction_id']==p['ims_transaction_id']),
            next(r['result'] for r in strongest if r['ims_transaction_id']==p['ims_transaction_id'])) for p in gold]),
        '## Known overaggregation examples',
        '### Utah — a natural split, but agency/purpose linkage remains unproved',
        '`Utah State Tax Commission`, IMS 33447.00, is structurally recovered by row 71 `Q2 Est Pmt` on July 23. Row 72 `Fraud Assessment` 925.00 is a different exact Filing before either amount is examined. Both use State Site, FINU and the same date, so channel/adjacency cannot separate them. This validates the obligation split. The broad agency Description alone does not prove it refers only to the estimated payment rather than an assessment administered by the same jurisdiction; no programme-specific selector is claimed.',
        '### Michigan — explicit programme identities separate CAOM, WCPF and MACP',
        'July 21 row 42 `Q3 CAOM Assessment` 926.45 matches the **literal CAOM acronym in IMS**. Row 43 `Q3 WCPF Assessment` 900.99 is a transparent initialism hypothesis for Workers Compensation Placement Facility. Row 46 `Annual MACP Assess` 100868.00 is a third programme, not a fee or continuation. CAOM and WCPF share State Site, FINU, GL 3024020, PY expense and WCLU; even those fields together still combine the two. Filing/explicit programme identity is needed. MACP is not rewritten as CAOM or WCPF. The state/date/channel sum of CAOM + WCPF is 1827.44, not either payment.',
        '### Illinois — Joliet has literal city identity; Melrose Park does not',
        'July 23 row 75 `Foreign Fire Tax LOCAL GOV - Joliet` 242.60 and row 76 `Foreign Fire Tax LOCAL GOV - Melrose` 172.14 are distinct local authorities in Filing. Exact Joliet occurs in IMS and the source before amount comparison, so that group is a strong candidate. No amount-driven subset was formed: every row of the Joliet Filing is retained. Melrose Park → Melrose lacks independent alias proof and remains unresolved; even with that alias, the Melrose amount differs from IMS 172.15 by 0.01. Do not add tolerance.',
        '### Colorado — two independent obligations, each with a fee',
        'July 22 `Q2 Est Pmt` rows 49–50 total 61668.50 (61651.00 + 17.50), channel Optins. `1st Half WC Surcharge Form` 51–52 totals 15905.15 (15904.15 + 1.00), channel State Site. Exact Filing independently separates the principal/fee pairs; channel corroborates the split here. It is not a general channel rule because UT/MI/IL contradict it. Colorado Divison of Insurance matches the first obligation amount, but the Description contains no estimated-tax/programme term. The generic Division of Workers Compensation description coincides with the second amount but does not independently identify CO. Both agency/programme bridges need business evidence.',
        '### Arizona — 0.21 discrepancy remains unexplained',
        '`Industrial Commission of Arizona`: IMS 5266.07. The relevant source obligation candidate is row 48, July 22 `Q2 WC Est Pmt`, Owed Amount 5266.28, Bank Fee blank/zero, Total 5266.28, GL 3023037, FINU, WCLU, CY, State Site, no reference. It is a single principal-only Filing; no same-Filing fee or other component explains 0.21. Other AZ programmes are Auto Theft 15.00 + 17.50 on July 21 and a Premium Tax Credit 85000.00 on July 30; mixing those is unjustified. Source and IMS error are both possible, but neither is proved. Classify the arithmetic discrepancy **unresolved**, with no tolerance or invented fee; the agency-to-WC purpose link also needs confirmation.',
        '## Remaining failures: every parent not independently recovered under the broadest identity hypothesis',
        'The table below covers all 21 failures under the exploratory tier-3 identity gate, including the 11 failures of the ungated exact-Filing structural experiment. For every known state the following group inventory is exhaustive across dates and includes undated groups. For unknown states there is no safe relevant jurisdiction; all-state source detail is retained in the CSV. Mathematical relationships are diagnostic explanations only, never retroactive identity evidence.']
    for outcome in strongest:
        if outcome['result']=='RECOVERED':continue
        p=by_id[outcome['ims_transaction_id']]
        structural=next(r for r in raw if r['ims_transaction_id']==p['ims_transaction_id'])
        lines.extend([f"### {p['ims_transaction_id']} — {p['ims_description']}",
            f"IMS **{p['ims_amount']}**; state **{p['extracted_state'] or 'not safe'}**; Transaction Date {p['transaction_date']}; Date Cleared {p['date_cleared']}. Exact-Filing structural result: **{structural['result']}**"+(f" (rows {structural['source_rows']}; {structural['filings']})" if structural['result']=='RECOVERED' else '')+f". Identity-gated result: **{outcome['result']}**."])
        relevant=[r for r in inventory if r['rule']=='STATE_DATE_FILING_PAY_TYPE' and r['state']==p['extracted_state']] if p['extracted_state'] else []
        if relevant:
            lines.append(table(['State','Date','Filing','Pay Type','All rows','All amounts','Total'],[(r['state'],r['payment_date'] or 'UNDATED',r['filings'],r['pay_types'],r['component_rows'],r['component_amounts'],r['group_total']) for r in relevant]))
            lines.append('The IMS Description lacks a sufficiently specific independently evidenced purpose/agency-to-Filing bridge.' if p['ims_description'] not in IDENTITIES else 'A proposed identity exists, but no complete event group reconciles uniquely.')
        else:
            lines.append(p['extraction_note']+' No source recipient-agency field supplies the missing jurisdiction. No amount-based state mapping is accepted.')
        row=p['gold_source_row']
        if row in (2,14):lines.append('No Filing or other supplied field contains NAIC or SERFF. National filing-platform identity is not a state. No deterministic platform-to-jurisdiction/payment bridge is available; retain both gold positives unresolved.')
        if row==9:lines.append('No Filing identifies The Bank of Nova Scotia; a bank name/province is not a US jurisdiction or tax-purpose identifier. Source has Bank Fee but no bank/payee beneficiary field.')
        if row==11:lines.append('Natural same-Filing groups are Fraud Assessment 6631.17 (59–60) and LIR Assessment 61536.72 (61–62). Their combined 68167.89 is the gold parent. Shared state/date/channel and GL/Cost Center do not establish a general remittance identity; no cross-Filing merge is approved.')
        if row==13:lines.append('State Comptroller does not identify TX by text. Parent Credit is 575225.01; displayed allocation is only 8998.17. Source 8998.17 and 566226.84 span July 23/24 and arithmetically sum to the parent, but matching those amounts is not independent jurisdiction evidence or an admissible same-date event. TX July 24 also contains a separate 9865.00 auto-theft Filing. Request a payee/jurisdiction/remittance reference.')
        if row in (16,20):lines.append('Workers Compensation / WC appears in multiple state Filings; punctuation/apostrophe variation cannot select jurisdiction. FL WCATF & SDTF 21959.99 and CO WC surcharge 15905.15 are amount/purpose leads only. They do not prove which generic Division issued either debit. No state improvement is safe.')
        if row==21:lines.append('The partial location token Melrose is insufficient to assert Melrose Park → IL. Source amount 172.14 also differs from parent 172.15. Neither the amount nor the known gold label resolves the alias.')
        if row==24:lines.append('No Filing names Office of Commissioner, IFO Division or an equivalent explicit agency identity. GA County/Municipal Premium Tax rows 100–101 total 728326.70, but that equality must not be used to infer GA. A payee/agency reference is required.')
        if row==15:lines.append('SCF Assessment is a dated obligation, audit fee a distinct undated Filing/channel. This allows source event completeness under the Filing hypothesis, but does not independently prove MN Labor & Industry → SCF. Source-state evidence improves completeness, not the Description/Filing alias.')
        if row==29:lines.append('PTF Assessment 2891.73 and SF Assessment 1006.27 are distinct Filings, same date/channel/GL/CC/PY-CY, and sum to the parent 3898.00. Neither PTF nor SF is expanded in the supplied fields, and IMS Department of Industrial Accidents supplies no explicit family key. Request an assessment schedule/remittance identity before treating them as one programme/payment family.')
    lines.extend(['## Whether state extraction improves',
        'It does not safely improve on 20/28 using these files alone. Programme evidence strengthens links for already state-named CAOM/WCPF/WV/KY/AZ examples, but no new jurisdiction can be derived for the eight unsafe descriptions. An exact programme or agency alias with independently established jurisdiction could be considered later; the source lacks those anchors for NAIC SERFF, bank payee, generic Comptroller, generic WC divisions and IFO. Partial Melrose geography remains an unapproved alias. No state is inferred from an amount or from a successful match.',
        '## Candidate rules worth considering, not production rules',
        '1. **Obligation candidate construction:** within the existing company/period scope, group by exact State + source Date + normalized Filing identity + Pay Type. Normalize only case/whitespace. Retain all signed Total components; keep principal/fee/GL detail and explicit date-validity status. A missing date is not filled from adjacency. Undated rows are a blocker for a candidate only if they share its proposed non-date obligation identity; this narrower scope itself requires business acceptance.',
        '2. **Independent identity gate:** require a reviewed Description-to-programme/local-authority/agency alias before accepting amount equality as verification. Start with literal Chicago, Joliet and CAOM; separately review mechanical LHIGA/WCPF and controlled WC-Funding/Auto-Theft expansions. Candidate groups and purpose selectors are built without target amounts. Broad agency names and same-state membership do not by themselves supply a Filing selector.',
        '3. **Confirmation and ownership:** exact amount equality and a unique unclaimed complete dated obligation group can confirm a candidate. Evaluate all competing parents/groups simultaneously; retain multiple groups, unresolved rivals and shared evidence as ambiguous. No arbitrary subsets, closest-date winner, cross-date sum, cent tolerance or reuse. The future upstream Concur ownership exclusion remains locked; it was not rerun here.',
        '4. **Multi-obligation remittances:** do not define an automatic Filing-family merge from July sums. LA and MA prove that a payment may cover multiple named obligations, but an explicit remittance ID, recipient/payee, payment instruction or independently approved programme-family schedule is required to define which obligations belong together. State/date/channel/GL/CC/adjacency alone fail counterexamples.',
        '## Business clarification still required',
        'Establish the meaning and ownership of Filing (obligation vs payment), evidence of electronic remittance boundaries, whether identical Filing/date/channel can recur for separate payments, authority/agency-to-programme aliases, expansion of SCF/PTF/SF/LIR and IFO, whether LA/MA components were jointly remitted, meaning of undated rows (unpaid vs missing dates), and source-vs-IMS correction evidence for AZ 0.21 and Melrose 0.01. Refund signs remain inconsistent (NH +6300 versus ID −95 and FL −19.98); preserve source signs rather than guessing reversals. Positive-only data does not supply false-positive/negative labels or precision.',
        '## Artifacts and reproducibility',
        'Run `.venv/bin/python data/validation/state_payments_july/payment_event_grain.py`. The standalone diagnostic reads the raw files through the prior streaming reader, imports no production code, preserves every source row and all gold parents, validates fee arithmetic/non-reuse/ordering, and exercises synthetic no-subset/multiple-group/competing-claim cases. Previous diagnostic Markdown is left intact. Generated artifacts are under `docs/state_payments_payment_event_grain/`:',
        '- [Description/Filing comparison — all relevant rows](state_payments_payment_event_grain/description_filing_all_relevant_rows.csv)\n- [Source rows](state_payments_payment_event_grain/source_rows.csv) and [gold parents](state_payments_payment_event_grain/gold_parents.csv)\n- [Independent identity hypotheses](state_payments_payment_event_grain/identity_hypotheses.csv)\n- [Every source group under each key](state_payments_payment_event_grain/group_inventory.csv)\n- [All 28 results under every rule](state_payments_payment_event_grain/rule_results_all_gold.csv) and [rule summary](state_payments_payment_event_grain/rule_summary.csv)\n- [Known overaggregation witnesses](state_payments_payment_event_grain/known_overaggregation_witnesses.csv)\n- [Principal/fee structures](state_payments_payment_event_grain/principal_fee_groups.csv)\n- [Summary](state_payments_payment_event_grain/summary.json) and [input/output hash manifest](state_payments_payment_event_grain/manifest.json)',
        'No production files, Concur feature, IMS sanitizer or data-routing pipeline were modified. No commit or merge was made.'])
    REPORT.write_text('\n\n'.join(lines)+'\n')


if __name__=='__main__':
    main()
