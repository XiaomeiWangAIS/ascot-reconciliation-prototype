"""Offline positive-gold July design analysis; imports no production verifier.

The separated IMS workbook is a validation fixture, never a production schema.
Canonical IMS is read only to attach existing parent IDs and lifecycle metadata.
"""
from collections import Counter, defaultdict
import csv
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'docs/state_payments_july'
GOLD = ROOT / 'data/raw/ims_supported_by_statepayment_july2026.xlsx'
SOURCE = ROOT / 'data/raw/statepayments_backup_forIMS_july2026.xlsx'
CANONICAL = ROOT / 'data/processed/aic_ims_all_months_transactions.csv'

# Only phrases actually present in July. Unknown agency names stay unknown.
NAMES = {
    'New York': 'NY', 'Kentucky': 'KY', 'District of Columbia': 'DC',
    'West Virginia': 'WV', 'Utah': 'UT', 'Louisiana': 'LA', 'Illinois': 'IL',
    'Arizona': 'AZ', 'Michigan': 'MI', 'Nevada': 'NV', 'Colorado': 'CO',
    'Maine': 'ME', 'Massachusetts': 'MA',
}
CODE_NAMES = {code: name for name, code in NAMES.items()}
CODE_NAMES.update(MS='Mississippi', MN='Minnesota')
ABBREVIATIONS = {
    'MS Department of Revenue': ('MS', 'MS'),
    'MN Dept of Labor & Industry-Financial Services': ('MN', 'MN'),
}
CITY_ALIASES = {
    'City of Chicago': ('IL', 'City of Chicago', 16),
    'Joliet Fire Department': ('IL', 'Joliet', 75),
}
UNSAFE = {
    'NAIC SERFF': ('STATE_NOT_EXTRACTABLE', 'National/platform wording; no state identity in Description.'),
    'The Bank of Nova Scotia ': ('STATE_NOT_EXTRACTABLE', 'Nova Scotia is a Canadian province; the bank name supplies no US state identity.'),
    'State Comptroller': ('STATE_AMBIGUOUS', 'Generic office name; no jurisdiction in Description.'),
    'Division of Workers Compensation': ('STATE_AMBIGUOUS', 'Generic department; no state. Apostrophe spelling cannot identify jurisdiction.'),
    "Division of Workers' Compensation": ('STATE_AMBIGUOUS', 'Generic department; no state. Apostrophe spelling cannot identify jurisdiction.'),
    'Melrose Park Fire Department': ('STATE_NOT_EXTRACTABLE', 'Source says Melrose in IL (row 76), not Melrose Park. No fuzzy alias approved; exact identity remains unproven.'),
    'Office of Commissioner, Attn: IFO Division': ('STATE_NOT_EXTRACTABLE', 'No jurisdiction in Description. An equal amount in GA does not identify the state.'),
}


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def money(value):
    result = Decimal(str(value or 0))
    assert result.is_finite() and result == result.quantize(Decimal('.01')), value
    return result.quantize(Decimal('.01'))


def csv_write(name, rows):
    assert rows
    with (OUT / name).open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def table(headers, rows):
    def cell(value):
        return str(value).replace('|', ' / ').replace('\n', ' ')
    return ('| ' + ' | '.join(headers) + ' |\n| ' + ' | '.join('---' for _ in headers) + ' |\n'
            + ''.join('| ' + ' | '.join(map(cell, row)) + ' |\n' for row in rows))


def read_workbook(path):
    """Stream formatting-only tails; inspect all rows before bounding the read."""
    import openpyxl
    from zipfile import ZipFile
    from xml.etree import ElementTree as ET
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    last_populated = populated = formatting_only = 0
    formulas, errors, merged = [], [], []
    with ZipFile(path) as archive:
        # Both inspected inputs contain exactly one worksheet, Sheet1.
        with archive.open('xl/worksheets/sheet1.xml') as stream:
            for event, element in ET.iterparse(stream, events=('start', 'end')):
                if event == 'start' and element.tag == ns+'sheetData':
                    sheet_data = element
                if event != 'end':
                    continue
                if element.tag == ns+'mergeCell':
                    merged.append(element.attrib['ref'])
                if element.tag != ns+'row':
                    continue
                meaningful = False
                for cell in element:
                    value = cell.find(ns+'v')
                    formula = cell.find(ns+'f')
                    inline = cell.find(ns+'is')
                    if formula is not None:
                        formulas.append(cell.attrib['r'])
                    if cell.attrib.get('t') == 'e':
                        errors.append(cell.attrib['r'])
                    if (value is not None and value.text is not None) or formula is not None or inline is not None:
                        meaningful = True
                if meaningful:
                    populated += 1
                    last_populated = int(element.attrib['r'])
                else:
                    formatting_only += 1
                element.clear()
                sheet_data.clear()
    cached = openpyxl.load_workbook(path, data_only=True, read_only=True)
    assert cached.sheetnames == ['Sheet1']
    sheet = cached['Sheet1']
    rows = list(sheet.iter_rows(max_row=last_populated, values_only=True))
    audit = dict(sheets=cached.sheetnames, max_row=sheet.max_row, max_column=sheet.max_column,
        last_populated_row=last_populated, populated_rows=populated,
        formatting_only_rows=formatting_only, header_row=1, headers=list(rows[0]),
        merged_ranges=merged, formula_cells=formulas, excel_error_cells=errors)
    cached.close()
    return rows[1:], audit


def extract(description):
    hits = [(name, code) for name, code in NAMES.items()
            if re.search(r'\b' + re.escape(name) + r'\b', description, re.I)]
    if len(hits) == 1:
        name, code = hits[0]
        match = re.search(r'\b' + re.escape(name) + r'\b', description, re.I)
        return name, code, match.group(), 'FULL_NAME_IN_AGENCY_OR_ORGANIZATION', '', ''
    if len(hits) > 1:
        return '', '', '', 'MULTIPLE_GEOGRAPHIC_TOKENS', 'STATE_AMBIGUOUS', 'Multiple distinct observed state phrases.'
    if description in ABBREVIATIONS:
        code, trigger = ABBREVIATIONS[description]
        return CODE_NAMES[code], code, trigger, 'EXACT_AGENCY_ABBREVIATION_CONTEXT', '', ''
    if description in CITY_ALIASES:
        code, trigger, source_row = CITY_ALIASES[description]
        return CODE_NAMES[code], code, trigger, 'EXACT_OBSERVED_CITY_ALIAS', '', f'Jurisdiction corroborated by explicit source Filing at row {source_row}; no amount inference.'
    reason, note = UNSAFE[description]
    return '', '', '', 'CANNOT_DETERMINE_SAFELY', reason, note


def complete_groups(source):
    groups = defaultdict(list)
    for r in source:
        if r['payment_date']:
            groups[(r['state'], r['payment_date'])].append(r)
    return {key: sorted(rows, key=lambda r: r['source_row']) for key, rows in sorted(groups.items())}


def classify(gold, groups, malformed_states=()):
    candidates, claims = {}, defaultdict(set)
    for g in gold:
        keys = [key for key, rows in groups.items() if key[0] == g['state_code']
                and sum((r['total'] for r in rows), Decimal(0)) == g['ims_payment_amount']] if g['unique_mapping'] else []
        candidates[g['ims_transaction_id']] = sorted(keys)
        for key in keys:
            claims[key].add(g['ims_transaction_id'])
    results = []
    for g in sorted(gold, key=lambda g: g['gold_source_row']):
        keys = candidates[g['ims_transaction_id']]
        reuse = any(len(claims[key]) > 1 for key in keys)
        reason = g['extraction_failure']
        if not reason and g['state_code'] in malformed_states:
            reason = 'DATA_STRUCTURE_OTHER'
        if not reason:
            reason = ('MULTIPLE_DATE_GROUP_MATCHES' if len(keys) > 1 else
                      'EVIDENCE_REUSE_CONFLICT' if reuse else
                      'NO_STATE_PAYMENT_AMOUNT_MATCH' if not keys else 'STATE_DATE_GROUP_AMOUNT')
        results.append(dict(g, classification=reason,
            candidate_groups='|'.join(f'{s}:{d}' for s, d in keys),
            reuse_conflict=reuse, competing_ims_ids='|'.join(sorted({owner for key in keys for owner in claims[key]} - {g['ims_transaction_id']}))))
    return results


def main():
    assert GOLD.exists() and SOURCE.exists() and CANONICAL.exists()
    OUT.mkdir(parents=True, exist_ok=True)
    fingerprints = {str(p.relative_to(ROOT)): digest(p) for p in (GOLD, SOURCE, CANONICAL)}
    raw_gold, gold_audit = read_workbook(GOLD)
    raw_source, source_audit = read_workbook(SOURCE)
    assert gold_audit['headers'] == ['TransactionDate','CheckOrRef','Method','PaymentType','Description','Debit','Credit','Date Cleared','Account','Cost Center','Description',' Amount','Backup']
    assert source_audit['headers'] == ['State','Company','Date','Filing','PY/CY Expense','Cost Center','GL Account','Business Unit(s)','Owed Amount','Bank Fee','Total','Pay Type','CK# ','Notes/Comments',None]
    assert not source_audit['merged_ranges'] and not source_audit['excel_error_cells']
    source = []
    for n, r in enumerate(raw_source, 2):
        assert r[0] and r[1] == 'AIC' and isinstance(r[10], (int, float))
        assert r[2] is None or isinstance(r[2], datetime), ('Invalid date type', n)
        assert (r[2] is None or r[2].strftime('%Y-%m') == '2026-07') and not any(r[13:])
        assert money(r[8]) + money(r[9]) == money(r[10])
        source.append(dict(source_row=n, state=r[0], company=r[1], payment_date=r[2].date().isoformat() if r[2] else '',
            filing=r[3], expense_year=r[4], cost_center=r[5], gl_account=r[6], business_units=r[7],
            owed_amount=money(r[8]), bank_fee=money(r[9]), total=money(r[10]),
            pay_type=r[11], check_reference=r[12] or '', notes=r[13] or ''))
    groups = complete_groups(source)
    undated = [r for r in source if not r['payment_date']]
    malformed_states = {r['state'] for r in undated}
    assert len(source) == sum(len(rr) for rr in groups.values()) + len(undated)
    assert len({r['source_row'] for rr in groups.values() for r in rr}) + len(undated) == len(source)
    for _, (code, trigger, source_row) in CITY_ALIASES.items():
        corroboration = next(r for r in source if r['source_row'] == source_row)
        assert corroboration['state'] == code and trigger in corroboration['filing']
    with CANONICAL.open(encoding='utf-8-sig', newline='') as f:
        canonical = list(csv.DictReader(f))
    gold = []
    for n, r in enumerate(raw_gold, 2):
        assert r[4] == r[10] and isinstance(r[0], datetime)
        assert money(r[6]) < 0 and not money(r[5]), ('Unexpected parent structure', n)
        matches = [p for p in canonical if p['transaction_datetime'] == r[0].date().isoformat()
            and p['source_description'].strip() == r[4].strip()
            and money(p['source_signed_amount']) == money(r[6])]
        assert len(matches) == 1, ('Cannot attach unique canonical parent', n)
        p = matches[0]
        assert p['payment_type'] == r[3] and p['date_cleared_raw'] == r[7]
        state, code, trigger, pattern, failure, note = extract(r[4])
        dates = re.findall(r'\b\d{4}/\d{2}/\d{2}\b', r[7] or '')
        valid_clearing = p['cleared_status'] in ('cleared', 'multiple_cleared_dates') and bool(dates)
        eligible = r[3] == 'Direct Debit' and valid_clearing
        gold.append(dict(ims_transaction_id=p['transaction_id'], raw_description=r[4],
            extracted_state=state, state_code=code, trigger_text=trigger, mapping_pattern=pattern,
            unique_mapping=bool(code), notes=note, gold_source_row=n,
            ims_payment_amount=-money(r[6]), ims_signed_credit=money(r[6]),
            displayed_allocation_amount=money(r[11]), payment_type=r[3],
            transaction_date=r[0].date().isoformat(), date_cleared=r[7],
            canonical_workbook=p['source_workbook'], canonical_row=p['source_row'],
            canonical_lifecycle=p['cleared_status'], observed_payment_lifecycle_eligible=eligible,
            concur_ownership_basis='Supplied positive State Payments label; not rerun or independently audited',
            extraction_failure=failure))
    assert len({g['ims_transaction_id'] for g in gold}) == len(gold) == 28
    results = classify(gold, groups, malformed_states)
    assert results == classify(list(reversed(gold)), complete_groups(list(reversed(source))), malformed_states)
    successful = [g for g in results if g['classification'] == 'STATE_DATE_GROUP_AMOUNT']
    assert len({g['candidate_groups'] for g in successful}) == len(successful)
    # Claim-audit checks are diagnostic invariants, not a production verifier.
    synthetic = [dict(gold[0], ims_transaction_id='A', gold_source_row=1, unique_mapping=True,
        state_code='XX', ims_payment_amount=Decimal(1), extraction_failure=''),
        dict(gold[0], ims_transaction_id='B', gold_source_row=2, unique_mapping=True,
        state_code='XX', ims_payment_amount=Decimal(1), extraction_failure='')]
    assert all(g['classification']=='EVIDENCE_REUSE_CONFLICT' for g in classify(synthetic, {('XX','2026-07-01'):[{'total':Decimal(1)}]}))
    assert classify(synthetic[:1], {('XX','2026-07-01'):[{'total':Decimal(1)}],('XX','2026-07-02'):[{'total':Decimal(1)}]})[0]['classification']=='MULTIPLE_DATE_GROUP_MATCHES'
    assert classify(synthetic[:1], {('XX','2026-07-01'):[{'total':Decimal(1)},{'total':Decimal(2)}]})[0]['classification']=='NO_STATE_PAYMENT_AMOUNT_MATCH'
    csv_write('description_state_mapping.csv', [{k:g[k] for k in ('ims_transaction_id','raw_description','extracted_state','state_code','trigger_text','mapping_pattern','unique_mapping','notes')} for g in gold])
    csv_write('gold_parent_results.csv', results)
    csv_write('state_payment_source_rows.csv', source)
    if undated:
        csv_write('undated_source_rows.csv', undated)
    group_rows = [dict(state=s, payment_date=d, component_count=len(rr),
        component_rows='|'.join(str(r['source_row']) for r in rr), component_amounts='|'.join(str(r['total']) for r in rr),
        group_total=sum((r['total'] for r in rr), Decimal(0)),
        filings=' | '.join(dict.fromkeys(r['filing'] for r in rr)), pay_types='|'.join(sorted({r['pay_type'] for r in rr})))
        for (s,d),rr in groups.items()]
    csv_write('state_date_groups.csv', group_rows)
    dates = []
    for g in successful:
        sd = date.fromisoformat(g['candidate_groups'].split(':')[1])
        for token in g['date_cleared'].split(', '):
            cleared = date.fromisoformat(token.replace('/', '-'))
            dates.append(dict(ims_transaction_id=g['ims_transaction_id'], transaction_date=g['transaction_date'],
                date_cleared=cleared, state_payment_date=sd,
                transaction_minus_payment_days=(date.fromisoformat(g['transaction_date'])-sd).days,
                cleared_minus_payment_days=(cleared-sd).days))
    csv_write('successful_date_relationships.csv', dates)
    failures = [g for g in results if g not in successful]
    failure_groups = []
    for g in failures:
        relevant = [r for r in group_rows if r['state'] == g['state_code']] if g['state_code'] else []
        for group in relevant or [dict.fromkeys(group_rows[0], '')]:
            failure_groups.append(dict(ims_transaction_id=g['ims_transaction_id'], raw_description=g['raw_description'],
                extracted_state=g['extracted_state'], ims_payment_amount=g['ims_payment_amount'],
                transaction_date=g['transaction_date'], date_cleared=g['date_cleared'],
                classification=g['classification'], **group))
    csv_write('failure_state_date_groups.csv', failure_groups)
    patterns = Counter(g['mapping_pattern'] for g in gold)
    counts = Counter(g['classification'] for g in results)
    duplicates = len(raw_source)-len(set(raw_source))
    repeated = Counter((r['state'],r['payment_date'],r['filing']) for r in source)
    summary = dict(gold_parents=len(gold), observed_payment_lifecycle_eligible=sum(g['observed_payment_lifecycle_eligible'] for g in gold),
        ownership_basis='Positive source labels only; no Concur run', unique_state_extraction=sum(g['unique_mapping'] for g in gold),
        extraction_rate=sum(g['unique_mapping'] for g in gold)/len(gold), extraction_failures=sum(not g['unique_mapping'] for g in gold),
        unique_matches=len(successful), ambiguous_matches=counts['MULTIPLE_DATE_GROUP_MATCHES']+counts['EVIDENCE_REUSE_CONFLICT'],
        state_ambiguous=counts['STATE_AMBIGUOUS'], unresolved_excluding_match_ambiguity=len(failures)-counts['MULTIPLE_DATE_GROUP_MATCHES']-counts['EVIDENCE_REUSE_CONFLICT'],
        not_recovered=len(failures), gold_recall=len(successful)/len(gold), precision=None,
        source_rows=len(source), dated_source_rows=len(source)-len(undated), undated_source_rows=len(undated),
        states_with_undated_rows=sorted(malformed_states), provisional_dated_group_matches=sum(bool(g['candidate_groups']) for g in results),
        data_structure_failures=counts['DATA_STRUCTURE_OTHER'], state_date_groups=len(groups), states=len({r['state'] for r in source}),
        patterns=dict(patterns), classifications=dict(counts), exact_duplicate_rows=duplicates,
        repeated_state_date_filing_keys=sum(n>1 for n in repeated.values()),
        source_pay_types=dict(Counter(r['pay_type'] for r in source)),
        transaction_minus_payment_days=dict(Counter(r['transaction_minus_payment_days'] for r in dates)),
        cleared_minus_payment_days=dict(Counter(r['cleared_minus_payment_days'] for r in dates)),
        gold_workbook_audit=gold_audit, source_workbook_audit=source_audit,
        source_sign_counts=dict(Counter('negative' if r['total']<0 else 'zero' if r['total']==0 else 'positive' for r in source)))
    (OUT/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    report(results, source, group_rows, dates, summary)
    assert all(digest(ROOT/p)==h for p,h in fingerprints.items())
    manifest = dict(branch=subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip(),
        inherited_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        inputs=fingerprints, script_sha256=digest(Path(__file__)),
        report_sha256=digest(ROOT/'docs/STATE_PAYMENTS_IMS_JULY_DESIGN_DIAGNOSTIC.md'),
        outputs={p.name:digest(p) for p in sorted(OUT.iterdir()) if p.is_file() and p.name!='manifest.json'},
        constraints='Diagnostic only; no Concur run; no production imports, routing, sanitizer or workbook writes',
        checks=['unique canonical parent crosswalk','all component arithmetic','all row conservation','input order independence',
                'unique accepted evidence groups','synthetic competing/multiple-group/no-subset checks'])
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if not k.endswith('_audit')},indent=2))


def report(results, source, groups, dates, summary):
    matches = [g for g in results if g['classification']=='STATE_DATE_GROUP_AMOUNT']
    failures = [g for g in results if g not in matches]
    lines = ['# State Payments → IMS: July design diagnostic',
        '**Diagnostic only; not a production verifier or a locked production rule.** Branch `feature/state-payment-verification` inherits finalized Concur commit `911b67cc1efbd6b94f621565b79acf97dd3a2ca9`. No Concur matching was rerun and no Concur, sanitizer or production routing code was imported or modified.',
        '## Findings',
        f'**{summary["gold_parents"]} positive gold parents; {summary["observed_payment_lifecycle_eligible"]} observed Direct Debit/lifecycle-eligible; {summary["unique_state_extraction"]} uniquely mapped states ({summary["extraction_rate"]:.2%}); {summary["unique_matches"]} validated unique state/date/amount recoveries ({summary["gold_recall"]:.2%} gold recall); {summary["not_recovered"]} not recovered.** There are {summary["ambiguous_matches"]} multiple-date-group/evidence-reuse match ambiguities. Failure counts: '+', '.join(f'{k}={v}' for k,v in summary['classifications'].items() if k!='STATE_DATE_GROUP_AMOUNT')+'. Precision cannot be calculated from positive labels only.',
        'The rule is deterministic enough to specify and reproduce as a conservative diagnostic, but **not systematic enough to pin as a comprehensive State Payments verification design**. A state/date often contains several independent obligations/payments. Description identity and the natural payment grouping need business clarification; do not force 100% recall.',
        '## Inputs and gold interpretation',
        'Primary files: `data/raw/ims_supported_by_statepayment_july2026.xlsx` and `data/raw/statepayments_backup_forIMS_july2026.xlsx`. Both have only `Sheet1`, headers in row 1. Gold is a manually separated positive-label fixture, never the future production input schema. All 28 physical gold data rows have nonzero negative Credit and are parents; there are no supplemental rows. The future pipeline still starts with the complete canonical IMS population.',
        'Gold has no IMS ID column. Existing IDs and canonical lifecycle statuses were attached by a unique exact Description (outer whitespace trimmed), TransactionDate and signed-credit crosswalk to `data/processed/aic_ims_all_months_transactions.csv`. All 28 crosswalk uniquely; Payment Type and Date Cleared agree. IDs are scoped to that canonical workbook snapshot, not portable row-number identifiers across edited workbooks. The two Description columns agree. No independent vendor/payee field is available.',
        'Use negative signed parent Credit as the positive payment target, not column L (` Amount`), which is a displayed allocation amount. State Comptroller is the important discrepancy: parent 575225.01 versus displayed allocation 8998.17. Every gold parent remains a positive case in the denominator, including unsafe identities and this allocation discrepancy.',
        '## Eligibility and source ownership',
        'All 28 have Payment Type **Direct Debit**, 27 canonical `cleared` and one `multiple_cleared_dates` (NAIC SERFF, gold row 2). No Same Month Void, Outstanding, returned, void or unknown-status gold transaction occurs; all have actual valid clearing dates. Thus the observed payment/lifecycle gate holds for 28/28, with no deviations. No gold parent was excluded.',
        '**Not already Concur-supported is supplied by the manually separated labels, not independently proved by this file.** The gold workbook contains no Concur ownership ledger. Per instruction no Concur matching or stale-results reclassification was performed. This is label-conditioned eligibility, not a full-production ownership audit. In production, remove every upstream Concur-supported parent before any State Payments search, even if independent IMS internal controls prevent overall VERIFIED. Never double-own a parent. Preserve existing lifecycle/status semantics; there is no basis here to expand explicit excluded statuses or define a new blank-date rule.',
        '## Empirical Description → State mapping',
        'Only the state names actually present in July are mapped, plus the two observed agency-abbreviation contexts and two exact description-specific city aliases. No generic 50-state scanner, fuzzy inference, amount-based state extraction or LLM name completion is used. **16** descriptions have a full state name embedded in an agency/department/organization, **2** use MS/MN agency prefixes, **2** use corroborated city names, and **8** remain unsafe.',
        'Full-name triggers include New York, Kentucky, District of Columbia, West Virginia, Utah, Louisiana, Illinois, Arizona, Michigan, Nevada, Colorado, Maine and Massachusetts. DC is retained as a jurisdiction, though not a state. West Virginia is one phrase; do not also treat it as Virginia. No observed description names multiple distinct US states. `CAOM` is an organization acronym, not a CA trigger; `Nova Scotia` is non-US geography. The observed `Divison` typo does not affect the explicit Colorado trigger.',
        '`MS Department of Revenue` supplies MS → Mississippi; `MN Dept of Labor & Industry-Financial Services` supplies MN → Minnesota. Restrict abbreviation matching to these observed contexts, not arbitrary two-letter substrings.',
        '`City of Chicago → IL` is corroborated by source row 16 Filing `City of Chicago Foreign Fire Tax`; `Joliet Fire Department → IL` by source row 75 Filing `Foreign Fire Tax LOCAL GOV - Joliet`. These are deterministic observed city aliases, not a universal city dictionary. `Melrose Park` versus source `Melrose` is not a proven exact identity and is left unresolved. No state-less agency-only alias was safely established. Generic Comptroller/Workers Compensation/Commissioner wording does not identify a jurisdiction.',
        table(['IMS ID','Raw Description','State / code','Exact trigger','Mapping pattern','Unique?'], [(g['ims_transaction_id'],g['raw_description'],f"{g['extracted_state']} {g['state_code']}".strip() or 'UNRESOLVED',g['trigger_text'],g['mapping_pattern'],g['unique_mapping']) for g in results]),
        'The exact requested columns are in [description_state_mapping.csv](state_payments_july/description_state_mapping.csv), including notes for each unsafe identity.',
        '## Every gold parent: payment and dates',
        table(['IMS ID','Gold row','Payment Type','Parent payment','Displayed allocation','Transaction Date','Date Cleared','Outcome'], [(g['ims_transaction_id'],g['gold_source_row'],g['payment_type'],g['ims_payment_amount'],g['displayed_allocation_amount'],g['transaction_date'],g['date_cleared'],g['classification']) for g in results]),
        '## Actual State Payments source structure',
        f'`Sheet1` has **{summary["source_rows"]} populated data rows**, **{summary["states"]} state/DC codes**, one company (AIC), and **{summary["state_date_groups"]} dated state/date groups** formed from {summary["dated_source_rows"]} dated components. The declared worksheet range extends through row {summary["source_workbook_audit"]["max_row"]}; the last populated row is {summary["source_workbook_audit"]["last_populated_row"]}. Streaming inspection skipped {summary["source_workbook_audit"]["formatting_only_rows"]} formatting-only rows without dropping any populated row. Column O is empty; no merged cells, formula cells, Excel errors or subtotal/control records were found. **{summary["undated_source_rows"]} populated rows lack Date**; their jurisdictions are '+', '.join(summary['states_with_undated_rows'])+'. They are retained in the source-row inventory and `undated_source_rows.csv`; dates are not filled down or inferred.',
        table(['Field','Observed role'], [('State','Two-letter jurisdiction code'),('Company','AIC on every row'),('Date','July business/payment date used for grouping; four populated rows have no date; no separate cleared/settled date'),('Total','Signed component amount to sum, not a parent-payment identifier'),('Owed Amount / Bank Fee','Separate principal and fee components; their row sum equals Total on all populated rows'),('Filing','Obligation/tax/assessment description, not a unique payment reference'),('GL Account / Cost Center / Business Unit(s) / PY/CY Expense','Accounting or filing classification'),('Pay Type','State Site, Optins, Check, ACH/Concur, REFUND, Sircon, Premium Pro/TriTech'),('CK# ','Check reference on check rows; blank on electronic rows'),('Notes/Comments','Empty')]),
        '**One row is a filing/accounting amount component**, often principal or a bank fee posted to a separate GL. It is not reliably one IMS payment. For example NY rows 12–13 are 3070.75 principal + 17.50 fee; LA rows 59–62 include two obligations and two fees, all one date and one successfully recovered parent. Conversely a complete state/date can combine several independent payments.',
        f'Exact duplicate full rows: **{summary["exact_duplicate_rows"]}**. There are **{summary["repeated_state_date_filing_keys"]}** repeated state/date/Filing keys; these are duplicate-looking obligation/GL/fee components, not permission to deduplicate. All repeated components are preserved. Source pay-type counts: '+', '.join(f'{k}={v}' for k,v in sorted(summary['source_pay_types'].items()))+'.',
        f'Signs: **{summary["source_sign_counts"].get("positive",0)} positive, {summary["source_sign_counts"].get("negative",0)} negative, {summary["source_sign_counts"].get("zero",0)} zero-amount rows**. REFUND rows: NH row 2 **+6300.00**, ID row 40 **−95.00**, FL row 41 **−19.98**. The inconsistent NH refund sign needs business explanation. No row explicitly marked reversal was found; do not assert that every negative is a reversal. Preserve signs rather than abs() each component. `Total = Owed Amount + Bank Fee` on every populated row; summing Total and its constituent columns again would double count.',
        'Check and ACH/Concur evidence coexists with State Site evidence. For this proposed rule every row in the state/date group is retained regardless of Pay Type, Filing, GL, expense year or business units. No payment-channel filter was authorized, and an ACH/Concur label in this source cannot override parent source ownership.',
        '## Exact diagnostic relationship tested',
        'For each uniquely mapped gold parent, select all supplied AIC July rows with that exact state. Group **all** of those rows by the source Date. Sum signed Total using exact decimal cents and compare against the positive parent cash outflow. No IMS date filter, subset selection, fee dropping, deduplication, tolerance adjustment or competing-group tie-breaker is used. Exactly one matching group supports `STATE_DATE_GROUP_AMOUNT` only if no other gold parent claims it. Multiple groups or multiple claimants remain ambiguous; candidates are computed before assignment, not first-match-wins.',
        f'All {summary["source_rows"]} populated rows are conserved: {summary["dated_source_rows"]} components across {summary["state_date_groups"]} dated groups and {summary["undated_source_rows"]} undated components held separately. [state_date_groups.csv](state_payments_july/state_date_groups.csv) records each group, every component row and amount, total, filings and pay types. [state_payment_source_rows.csv](state_payments_july/state_payment_source_rows.csv) supplies complete row-level detail. Refunds and checks are not silently removed.',
        f'**Source completeness gate:** {summary["provisional_dated_group_matches"]} gold parents have a unique equal-amount dated group, but {summary["data_structure_failures"]} mapped parent(s) are blocked by undated evidence for their state. The undated component might belong to the matching date, so a complete group cannot safely be established. This is DATA_STRUCTURE_OTHER, not an amount mismatch. The state/date/amount matching rule and description map are unchanged.',
        '## Successful groups and date relationship',
        table(['IMS ID','State/date','IMS payment','Component rows','Component amounts'], [(g['ims_transaction_id'],g['candidate_groups'],g['ims_payment_amount'],next(r['component_rows'] for r in groups if f"{r['state']}:{r['payment_date']}"==g['candidate_groups']),next(r['component_amounts'] for r in groups if f"{r['state']}:{r['payment_date']}"==g['candidate_groups'])) for g in matches]),
        table(['IMS ID','IMS Transaction Date','IMS Date Cleared','State Payments date','Transaction − payment days','Cleared − payment days'], [list(r.values()) for r in dates]),
        'Successful source dates precede IMS Transaction Dates by **'+str(min(r['transaction_minus_payment_days'] for r in dates))+'–'+str(max(r['transaction_minus_payment_days'] for r in dates))+' days**, and IMS clearing by **'+str(min(r['cleared_minus_payment_days'] for r in dates))+'–'+str(max(r['cleared_minus_payment_days'] for r in dates))+' days** (calendar days). No successful source date equals either IMS date. Date equality is therefore not supported. These observed ranges are not production date windows. The multi-cleared NAIC parent was not recovered, so it establishes no successful multi-date rule.',
        '## Every failure',
        '[failure_state_date_groups.csv](state_payments_july/failure_state_date_groups.csv) gives every group and component amount for each safely extracted failure state, with no date filter. For unsafe descriptions there is no justified state slice; the complete all-state inventory remains available. Amount-only equal groups below are diagnostic leads after failure, never state extraction or support. No arbitrary subset-sum was run.']
    for g in failures:
        lines.extend([f"### {g['ims_transaction_id']} — {g['raw_description']}",
            f"Description: `{g['raw_description']}`. Extracted state: **{g['extracted_state'] or 'not safe'}**. IMS payment: **{g['ims_payment_amount']}**; Transaction Date: **{g['transaction_date']}**; Date Cleared: **{g['date_cleared']}**. Failure: **{g['classification']}**. {g['notes']}"])
        relevant = [r for r in groups if r['state']==g['state_code']] if g['state_code'] else []
        if relevant:
            lines.append(table(['State','Source date','All component rows','All component amounts','Complete total','Filings'], [(r['state'],r['payment_date'],r['component_rows'],r['component_amounts'],r['group_total'],r['filings']) for r in relevant]))
            lines.append('A dated group equals the amount, but undated rows for this state prevent proving completeness; retain DATA_STRUCTURE_OTHER.' if g['classification']=='DATA_STRUCTURE_OTHER' else 'No complete state/date group equals this parent amount. Individual obligation/component coincidences cannot confer support.')
            undated = [r for r in source if r['state']==g['state_code'] and not r['payment_date']]
            if undated:
                lines.append(table(['Undated source row','State','Filing','Total','Pay Type'], [(r['source_row'],r['state'],r['filing'],r['total'],r['pay_type']) for r in undated]))
        else:
            lines.append('No safe state can be selected from Description, so state-scoped groups cannot be tested for support. See the complete 71-group CSV rather than inventing a jurisdiction.')
            equal = [r for r in groups if r['group_total']==g['ims_payment_amount']]
            lines.append('Whole-group amount-only leads (not support): '+('; '.join(f"{r['state']} {r['payment_date']} = {r['group_total']}; rows {r['component_rows']}" for r in equal) or 'none')+'.')
        row = g['gold_source_row']
        if row == 10: lines.append('UT July 23 totals 34372.00 = 33447.00 estimated tax + 925.00 fraud assessment. The individual 33447.00 row is not the complete date group.')
        if row == 13: lines.append('Parent Credit is −575225.01, while displayed allocation is 8998.17. Source TX row 78 is 8998.17 on July 23; TX July 24 totals 576091.84. The apparent arithmetic 566226.84 + 8998.17 = 575225.01 spans dates and is only a diagnostic observation, not an allowed group or a state mapping. TX July 24 also includes 9865.00. This suggests multi-date/payment-allocation structure needing business evidence.')
        if row in (19,22): lines.append('MI July 21 combines CAOM 926.45 + WCPF 900.99 + ACH/Concur MACP 100868.00 = 102695.44. No convenient component or channel may be removed to match either individual IMS payment.')
        if row == 20: lines.append('CO July 22 contains a WC surcharge 15904.15 + 1.00 = 15905.15 and a separate estimated-tax filing; this is a diagnostic filing coincidence only. Description still does not identify CO, and the complete CO/date group totals 77573.65.')
        if row == 21: lines.append('Even if Melrose Park → IL were independently approved, IL July 23 combines Joliet 242.60 and Melrose 172.14 = 414.74. Melrose also differs from the IMS amount by 0.01; no tolerance is introduced.')
        if row == 23: lines.append('AZ July 22 source is 5266.28 versus IMS 5266.07: 0.21 discrepancy. Dates alone cannot fix this and no tolerance is introduced.')
        if row == 26: lines.append('IL July 23 combines Joliet 242.60 and Melrose 172.14 = 414.74. Joliet alone agrees but is not the complete state/date group.')
        if row == 27: lines.append('CO July 22 combines estimated tax 61651.00 + 17.50 = 61668.50 with WC surcharge 15904.15 + 1.00 = 15905.15; complete total 77573.65. Filing-specific subsets are not the tested rule.')
    lines.extend(['## Decision and business-rule questions',
        'Keep this as an empirical diagnostic. The evidence supports exact full-name and explicit MS/MN agency triggers, a limited source-corroborated city map, decimal Total sums including fee rows, explicit complete-source-date grouping and non-reuse. It does not validate a universal description map or establish state/date as the natural grain of every payment.',
        'Resolve these business questions before production: (1) approved jurisdiction identities for generic offices/departments, national platforms and Melrose Park; (2) how independently identifiable payment events are represented when multiple payments share one state/date, without authorizing arbitrary subsets; (3) how a single parent spanning source dates should be treated; (4) AZ 0.21 and Melrose 0.01 discrepancies; (5) refund sign conventions; (6) ownership/claims over the full canonical residual population. Do not weaken the current diagnostic or invent a new grouping key from these observations alone.',
        'Future exclusive ownership remains locked: full canonical IMS → completed Concur decisions → remove Concur-supported parents → apply Direct Debit and existing lifecycle exclusions → State Payments verification → remove State Payments-supported parents. A source row/group may support only one independent parent. This report neither implements that routing nor changes any existing lifecycle policy.',
        '## Reproducibility and artifact checks',
        'Run `.venv/bin/python data/validation/state_payments_july/design_diagnostic.py` from the repository root. It reads the two July workbooks and canonical parent metadata only; it imports no production module and runs neither Concur nor State Payments production matching. Parent crosswalk, component arithmetic, input-order independence, source-row conservation and no accepted group reuse are checked. Synthetic diagnostic checks exercise competing group claims, multiple candidate dates and rejection of a convenient subset.',
        'Diagnostic artifacts: [mapping](state_payments_july/description_state_mapping.csv), [all gold fields/results](state_payments_july/gold_parent_results.csv), [complete source rows](state_payments_july/state_payment_source_rows.csv), [all groups](state_payments_july/state_date_groups.csv), [every failure group](state_payments_july/failure_state_date_groups.csv), [successful timing](state_payments_july/successful_date_relationships.csv), [undated components](state_payments_july/undated_source_rows.csv), [summary](state_payments_july/summary.json), [input/output hashes](state_payments_july/manifest.json). No workbook output was created. No production code, sanitizer, Concur feature, architecture or routing was modified. No commit or merge is part of this diagnostic.'])
    (ROOT/'docs/STATE_PAYMENTS_IMS_JULY_DESIGN_DIAGNOSTIC.md').write_text('\n\n'.join(lines)+'\n')


if __name__ == '__main__':
    main()
