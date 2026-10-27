"""Diagnostic whole-day netted-payment screen; never imported by production."""
import argparse
import importlib.util
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from src.ascot import verify_ims_sun as v
from .evaluate_source import actual_scope, digest, read_jsonl, jsonl, IMS, ALLOC, GOLD, SOURCE


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--baseline', type=Path, default=Path('data/validation/concur_new_july/processed/current_v6_2_rechecked_20261027'))
    cli.add_argument('--output-dir', type=Path, default=Path('data/validation/concur_new_july/processed/netted_payment_screen'))
    args = cli.parse_args()
    if args.output_dir.exists():
        raise FileExistsError(args.output_dir)
    protected = [p for root in ('src', 'data/raw') for p in Path(root).rglob('*') if p.is_file() and '__pycache__' not in str(p)]
    protected += [IMS, ALLOC, args.baseline/'new_concur_canonical.csv', args.baseline/'diagnostic_manifest.json']
    hashes = {str(p): digest(p) for p in protected}
    manifest = json.loads((args.baseline/'diagnostic_manifest.json').read_text())
    for item in manifest['inputs']:
        assert digest(item['path']) == item['sha256'], item['path']
    evidence = v.read_csv(args.baseline/'new_concur_canonical.csv')
    parents = [p for p in v.read_csv(IMS) if p['accounting_period'] == '2026-07']
    allocations = [a for a in v.read_csv(ALLOC) if a['accounting_period'] == '2026-07']
    spec = importlib.util.spec_from_file_location('netted_payment_shadow', Path(v.__file__))
    shadow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shadow)
    shadow.aic_population = actual_scope
    baseline = shadow.verify_transactions(parents, evidence, allocations)
    saved = read_jsonl(args.baseline/'new_source_results/verification_results.jsonl')
    def outcome(p):
        return (p['ims_transaction_id'], p['sun_eligible'], p['sun_support_status'], p['reason_codes'],
                p['matched_sun_rows'], [(a['ims_allocation_id'], a['sun_support_status'],
                a['reason_codes'], a['matched_sun_rows']) for a in p['allocations']])
    # CSV serialization changes null/text provenance types; decisions and evidence must reproduce.
    assert [outcome(p) for p in baseline] == [outcome(p) for p in saved], 'Baseline decisions must reproduce exactly'
    original = shadow.allocation_candidates
    observed = {}

    def candidates(parent, allocation, population):
        current, reason = original(parent, allocation, population)
        amount = v.money(allocation.get('allocation_amount_numeric'))
        account, center = allocation.get('account'), allocation.get('cost_center')
        vendor = allocation.get('allocation_description') or parent.get('source_description')
        if amount is None or not account or not center or not vendor:
            return current, reason
        groups = defaultdict(list)
        for r in population:
            # Literal name equality: no aliases, punctuation folding or fuzzy matching.
            if (r['accounting_period'] == parent['accounting_period'] and r.get('description') == vendor
                    and r.get('account_code') == account and r.get('cost_center') == center
                    and v.parsed_date(r.get('paid_date'))):
                key = tuple(r.get(k) for k in ('source_file', 'source_sheet', 'accounting_period',
                    'description', 'account_code', 'cost_center', 'paid_date', 'payment_type_raw', 'currency', 'debit_credit'))
                groups[key].append(r)
        seen = {tuple(sorted(v.row_key(r) for r in c['sun_rows'])) for c in current}
        for rows in groups.values():
            amounts = [v.money(r.get('amount')) for r in rows]
            if len(rows) < 2 or any(x is None for x in amounts):
                continue
            total = sum(amounts, Decimal(0))
            if not v.close_amount(total, amount):
                continue
            key = tuple(sorted(v.row_key(r) for r in rows))
            candidate = dict(sun_rows=[v.source_ref(r) for r in rows], sun_amount=str(total),
                method='DIAGNOSTIC_EXACT_VENDOR_COMPLETE_PAYMENT_DAY_BUCKET',
                identity_evidence=[v.identity_evidence(parent, allocation, r) for r in rows],
                vendor_agrees=True, payment_agrees=all(v.payment_agrees(parent, r) for r in rows),
                valid_sun_fields=all(r.get('currency') == 'USD' and r.get('debit_credit') == 'D' for r in rows))
            observed[(allocation['allocation_id'], key)] = dict(parent_id=parent['transaction_id'],
                allocation_id=allocation['allocation_id'], vendor=vendor, amount=str(amount),
                account=account, cost_center=center, concur_paid_date=rows[0]['paid_date'],
                ims_date_cleared=parent['date_cleared_raw'], ims_payment_type=parent['payment_type'],
                concur_payment_type=rows[0]['payment_type_raw'], payment_agrees=candidate['payment_agrees'],
                already_existing_candidate=key in seen, source_rows=rows)
            if key not in seen:
                current.append(candidate)
                seen.add(key)
        return current, None if current else reason

    shadow.allocation_candidates = candidates
    after = shadow.verify_transactions(parents, evidence, allocations)
    used = set()
    original_allocations = {a['allocation_id']: a for a in allocations}
    for p in after:
        for a in p['allocations']:
            assert a['ims_allocation'] == original_allocations[a['ims_allocation_id']]
        if p['sun_support_status'] == v.SUPPORTED:
            assert p['allocation_net_passed']
            for r in p['matched_sun_rows']:
                key = v.row_key(r)
                assert key not in used, 'Supported evidence reused'
                used.add(key)
    old = {p['ims_transaction_id']: p for p in baseline}
    new = {p['ims_transaction_id']: p for p in after}
    gold = {x['original_transaction_id'] for x in read_jsonl(GOLD/'parent_crosswalk.jsonl')}
    gold_lines = {x['canonical_allocation_id'] for x in read_jsonl(GOLD/'allocation_crosswalk.jsonl')}
    def metrics(results):
        supported = {p['ims_transaction_id'] for p in results if p['sun_support_status'] == v.SUPPORTED}
        lines = {a['ims_allocation_id'] for p in results for a in p['allocations'] if a['sun_support_status'] == v.SUPPORTED}
        return dict(eligible=sum(p['sun_eligible'] for p in results), supported=len(supported),
            supported_allocations=len(lines), gold_supported=len(gold & supported), gold_supported_allocations=len(gold_lines & lines),
            review_reasons=dict(Counter(p['reason_code'] for p in results if p['sun_eligible'] and p['sun_support_status'] == v.REVIEW)))
    gains = sorted(t for t in new if new[t]['sun_support_status'] == v.SUPPORTED and old[t]['sun_support_status'] != v.SUPPORTED)
    losses = sorted(t for t in new if old[t]['sun_support_status'] == v.SUPPORTED and new[t]['sun_support_status'] != v.SUPPORTED)
    for item in observed.values():
        p = new[item['parent_id']]
        a = next(a for a in p['allocations'] if a['ims_allocation_id'] == item['allocation_id'])
        item.update(allocation_status=a['sun_support_status'], allocation_reasons=a['reason_codes'],
            parent_status=p['sun_support_status'], parent_reasons=p['reason_codes'])
    report = dict(diagnostic_only=True, rules_version=v.RULES_VERSION, baseline=metrics(baseline),
        netted_screen=metrics(after), newly_supported_parents=gains, lost_supported_parents=losses,
        exact_vendor_comparison='Literal canonical text equality',
        grouping='Entire same-Concur-paid-date/vendor/account/cost-center/payment/currency/D-C/source bucket; at least two rows; no arbitrary subsets',
        date_policy='Concur rows share Paid Date; IMS Date Cleared displayed, not required equal (existing policy)',
        payment_policy='Unchanged; Direct Debit versus ACH remains conflict',
        candidate_allocations=len({x['allocation_id'] for x in observed.values()}))
    out = args.output_dir
    out.mkdir(parents=True)
    jsonl(out/'netted_candidates.jsonl', list(observed.values()))
    jsonl(out/'shadow_verification_results.jsonl', after)
    (out/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
    wb = Workbook(); ws = wb.active; ws.title = 'Netted candidates'
    ws.append(['IMS ID','Allocation ID','Exact vendor','IMS allocation amount','Account','Cost Center','Concur paid date','IMS Date Cleared','IMS payment','Concur payment','Payment agrees','Allocation result','Allocation reasons','Parent result','Concur rows','Concur amounts','Trans refs'])
    for x in observed.values():
        rows=x['source_rows']
        ws.append([x['parent_id'],x['allocation_id'],x['vendor'],x['amount'],x['account'],x['cost_center'],x['concur_paid_date'],x['ims_date_cleared'],x['ims_payment_type'],x['concur_payment_type'],x['payment_agrees'],x['allocation_status'],'; '.join(x['allocation_reasons']),x['parent_status'],', '.join(r['source_row'] for r in rows),' + '.join(r['amount'] for r in rows),'; '.join(r['transaction_reference'] or '' for r in rows)])
    detail=wb.create_sheet('Concur evidence');detail.append(['IMS allocation','Source file','Sheet','Row','Vendor','Amount','Account','Cost Center','Paid date','Trans ref','Payment type','Total Amount'])
    for x in observed.values():
        for r in x['source_rows']:
            detail.append([x['allocation_id'],*[r.get(k) for k in ('source_file','source_sheet','source_row','description','amount','account_code','cost_center','paid_date','transaction_reference','payment_type_raw','total_amount')]])
    for sheet in wb:
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        for c in sheet[1]:c.font=Font(bold=True)
        for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=min(65,max(16,max(len(str(c.value or '')) for c in col)+2))
    wb.save(out/'netted_payment_review.xlsx')
    assert all(digest(p)==h for p,h in hashes.items())
    (out/'manifest.json').write_text(json.dumps(dict(protected_files=hashes,protected_files_unchanged=True,
        script_sha256=digest(__file__),production_changed=False),indent=2)+'\n')
    print(json.dumps(report,indent=2))
    for x in observed.values():
        print(x['parent_id'],x['amount'],x['concur_paid_date'],[r['amount'] for r in x['source_rows']],x['allocation_reasons'])


if __name__ == '__main__':
    main()
