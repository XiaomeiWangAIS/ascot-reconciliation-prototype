"""July workbook replication test for allocation-level SUN rules.

Preserves all prior validation/historical outputs. Uses only the previously
inspected footer exclusion and period assignment in an isolated sanitizer module.
Run: python -m data.validation.new_july_2026.run_july_allocation_validation
"""
import argparse
import hashlib
import importlib.util
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.ascot import verify_ims_sun as v
from .run_july_holdout import SOURCE, SANITIZER, SUN, business_key

ROOT = SOURCE.parent
OUTPUT = ROOT / ('processed/allocation_v' + v.RULES_VERSION.replace('.', '_'))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def unique_map(rows, key):
    mapped = defaultdict(list)
    for row in rows:
        mapped[key(row)].append(row)
    if any(len(values) != 1 for values in mapped.values()):
        raise ValueError('Business identity is not unique; cannot pair by source order')
    return {key: values[0] for key, values in mapped.items()}


def outcome(parent):
    return {k: parent[k] for k in ('sun_support_status', 'sun_eligible', 'reason_codes',
                                   'allocation_total', 'allocation_net', 'allocation_net_passed')}


def allocation_signature(line):
    return dict(account=line['account'], cost_center=line['cost_center'],
                amount=str(v.money(line['allocation_amount_numeric'])),
                description=line['allocation_description'])


def main():
    global OUTPUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=OUTPUT)
    OUTPUT = parser.parse_args().output_dir
    if OUTPUT.exists():
        raise FileExistsError(f'Refusing to overwrite validation run: {OUTPUT}')
    if v.RULES_VERSION not in ('6', '6.1', '6.2'):
        raise ValueError('This validation runner supports allocation rules 6, 6.1 and 6.2')
    protected = [p for p in Path('data/processed').rglob('*') if p.is_file()]
    protected += [p for p in (ROOT/'processed').rglob('*') if p.is_file()]
    protected += [SOURCE, SANITIZER, Path('src/ascot/sanitize_sun_jnl.py'), Path(v.__file__)]
    before = {str(p): digest(p) for p in protected}
    previous_manifest = json.loads((ROOT/'processed/adapter_manifest.json').read_text())
    assert digest(SOURCE) == previous_manifest['source_sha256']
    assert digest(SANITIZER) == previous_manifest['sanitizer_sha256']
    assert digest(SUN) == previous_manifest['sun_sha256']
    spec = importlib.util.spec_from_file_location('allocation_validation_sanitizer', SANITIZER)
    sanitizer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sanitizer)
    original_reader = sanitizer.read_aic_ims_rows
    excluded = []

    def read_without_footer(path):
        rows = original_reader(path)
        footer = [(n, cells) for n, cells in rows if n == 154]
        assert len(footer) == 1
        cells = footer[0][1]
        assert cells.get(7, {}).get('formula_text', '').startswith('SUM(')
        assert all(cell.get('value') in (None, '') for col, cell in cells.items() if col != 7)
        excluded.append(dict(source_row=154, source_column='G', **cells[7]))
        return [(n, cells) for n, cells in rows if n != 154]

    sanitizer.read_aic_ims_rows = read_without_footer
    sanitizer.accounting_period_label = lambda path: '2026-07'
    sanitizer.PROCESSED_FOLDER = OUTPUT/'canonical'
    _, _, _, qa = sanitizer.sanitize_one_workbook(SOURCE, 1)
    for field in ('ambiguous_supplemental_block_count', 'source_continuation_inheritance_ambiguity_count',
                  'allocation_reconciliation_mismatch_count', 'unexpected_row_count', 'formula_cells_outside_K_L'):
        assert qa[field] == 0, (field, qa[field])
    canonical = OUTPUT/'canonical'/SOURCE.stem
    transaction_path = canonical/'aic_ims_transactions.csv'
    allocation_path = canonical/'aic_ims_allocations.csv'
    transactions, allocations, sun = v.read_csv(transaction_path), v.read_csv(allocation_path), v.read_csv(SUN)
    assert len(transactions) == 136 and len(allocations) == 151
    assert sum(bool(v.clearing_dates(p)) for p in transactions) == 117  # Actual-date evidence only.
    assert all(str(p['source_row']) != '154' for p in transactions)
    # Check fresh normalization against previously validated canonical data.
    previous_canonical = ROOT/'processed'/SOURCE.stem
    assert transactions == v.read_csv(previous_canonical/'aic_ims_transactions.csv')
    assert allocations == v.read_csv(previous_canonical/'aic_ims_allocations.csv')
    results = v.verify_transactions(transactions, sun, allocations)
    assert sum(r['sun_eligible'] for r in results) == 117  # This workbook contains no blank statuses.
    v.export_results(OUTPUT/'verification', results, sun, [SOURCE, transaction_path, allocation_path, SUN])
    historical_paths = [Path('data/processed/aic_ims_all_months_transactions.csv'),
                        Path('data/processed/aic_ims_all_months_allocations.csv')]
    historic_transactions, historic_allocations = (
        [r for r in v.read_csv(p) if r['accounting_period'] == '2026-07'] for p in historical_paths)
    # Separate calls: old and new populations never compete for evidence.
    historical = v.verify_transactions(historic_transactions, sun, historic_allocations)
    old_map = unique_map(historical, lambda r: business_key(r['ims_source']))
    new_map = unique_map(results, lambda r: business_key(r['ims_source']))
    comparisons = []
    allocation_comparisons = []
    for key in sorted(old_map.keys() | new_map.keys()):
        old, new = old_map.get(key), new_map.get(key)
        kind = 'ADDED' if old is None else 'REMOVED' if new is None else 'UNCHANGED'
        if old and new:
            old_refs = sorted(v.row_key(ref) for ref in old['matched_sun_rows'])
            new_refs = sorted(v.row_key(ref) for ref in new['matched_sun_rows'])
            if outcome(old) != outcome(new) or old_refs != new_refs:
                sun_fields = ('sun_support_status', 'sun_eligible', 'reason_codes')
                if (not old['sun_eligible'] and not new['sun_eligible']
                        and all(old[k] == new[k] for k in sun_fields) and old_refs == new_refs):
                    kind = 'EXCLUDED_ALLOCATION_DIAGNOSTIC_CHANGED'
                else:
                    kind = 'OUTCOME_OR_EVIDENCE_CHANGED'
            old_lines = unique_map(old['allocations'], lambda r: r['ims_allocation']['allocation_sequence'])
            new_lines = unique_map(new['allocations'], lambda r: r['ims_allocation']['allocation_sequence'])
            for sequence in sorted(old_lines.keys() | new_lines.keys()):
                a, b = old_lines.get(sequence), new_lines.get(sequence)
                changed = a is None or b is None
                if a and b:
                    changed = (allocation_signature(a['ims_allocation']) != allocation_signature(b['ims_allocation'])
                               or a['sun_support_status'] != b['sun_support_status'] or a['reason_codes'] != b['reason_codes']
                               or sorted(v.row_key(ref) for ref in a['matched_sun_rows']) != sorted(v.row_key(ref) for ref in b['matched_sun_rows']))
                allocation_comparisons.append(dict(comparison='CHANGED' if changed else 'UNCHANGED',
                    historical_allocation=a, validation_allocation=b))
        comparisons.append(dict(comparison=kind, historical_result=old, validation_result=new))
    for filename, rows in [('parent_comparison.jsonl',comparisons), ('allocation_comparison.jsonl',allocation_comparisons)]:
        (OUTPUT/filename).write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in rows),encoding='utf-8')
    voids = [r for r in results if r['ims_source']['cleared_status']=='same_month_void']
    assert len(voids) == 6 and all(r['ims_internal_control']['status']=='PASSED' for r in voids)
    for r in results:
        if not r['sun_eligible']:
            assert r['sun_support_status'] == v.NOT_APPLICABLE and not r['matched_sun_rows']
            assert all(not a['candidate_combinations'] and not a['evidence_reuse_conflicts'] for a in r['allocations'])
        else:
            assert r['allocation_net_passed']
    supported = [r for r in results if r['sun_support_status']==v.SUPPORTED]
    used = [v.row_key(ref) for r in supported for ref in r['matched_sun_rows']]
    assert len(used) == len(set(used))
    updates = v.read_csv(OUTPUT/'verification/aic_ims_backup_updates.csv')
    backup = v.read_csv(OUTPUT/'verification/matched_sun_je_backup.csv')
    supported_ids = {r['ims_transaction_id'] for r in supported}
    assert all(r['ims_transaction_id'] in supported_ids for r in updates+backup)
    assert len(updates) == sum(len(r['allocations']) for r in supported)
    assert len(backup) == len(used)
    for item in json.loads((OUTPUT/'verification/verification_manifest.json').read_text())['outputs']:
        assert digest(item['path']) == item['sha256']
    assert all(digest(path)==value for path,value in before.items())
    summary = dict(validation_summary=v.summarize(results), historical_summary=v.summarize(historical),
                   parent_comparison_counts=dict(Counter(r['comparison'] for r in comparisons)),
                   allocation_comparison_counts=dict(Counter(r['comparison'] for r in allocation_comparisons)),
                   eligible_parent_outcome_or_evidence_changes=sum(r['comparison'] == 'OUTCOME_OR_EVIDENCE_CHANGED' for r in comparisons if (r['historical_result'] or r['validation_result'])['sun_eligible']),
                   eligible_allocation_changes=sum(r['comparison'] == 'CHANGED' for r in allocation_comparisons if (r['historical_allocation'] or r['validation_allocation'])['sun_support_status'] != v.NOT_APPLICABLE),
                   shared_parent_row_id_shifts=sum(r['historical_result']['ims_transaction_id'] != r['validation_result']['ims_transaction_id'] for r in comparisons if r['historical_result'] and r['validation_result']),
                   source_status_counts=dict(Counter(p['cleared_status'] for p in transactions)),
                   canonical_transactions=len(transactions), canonical_allocations=len(allocations),
                   canonical_reproduces_previous_validation=True, protected_files_unchanged=True)
    (OUTPUT/'comparison_summary.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    generated=[p for p in OUTPUT.rglob('*') if p.is_file()]
    manifest=dict(rules_version=v.RULES_VERSION, excluded_footer=excluded,
        adaptations=['Previously inspected SUM footer R154 exclusion','Accounting period 2026-07','Isolated validation output routing'],
        inputs=[dict(path=str(p),sha256=digest(p)) for p in [SOURCE,SANITIZER,Path(v.__file__),Path(__file__),SUN,*historical_paths]],
        outputs=[dict(path=str(p),sha256=digest(p)) for p in sorted(generated)],
        protected_files=before, protected_files_unchanged=True,
        payment_policy='Production enforced; no diagnostic bypass',
        limitation='Replication of substantially shared July business population, not an independent statistical holdout')
    (OUTPUT/'validation_manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    print(json.dumps(summary,indent=2,sort_keys=True))


if __name__=='__main__':
    main()
