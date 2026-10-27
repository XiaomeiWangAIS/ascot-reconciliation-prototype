"""Current production acceptance against the clean July positive benchmark.

No raw/generated files are committed. Historical diagnostic is an independent
oracle; frozen v6.2 is not an acceptance target.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from src.ascot import verify_ims_sun as production, concur_evidence
from .benchmark_vendor_first_payments import load_inputs, reconstruct
from .evaluate_source import IMS, ALLOC, SOURCE


def evaluate():
    gold, rows, scope = load_inputs()
    oracle, _ = reconstruct(gold, rows)
    ids = {p['ims_transaction_id'] for p in gold}
    parents = [p for p in production.read_csv(IMS) if p['transaction_id'] in ids]
    allocations = [a for a in production.read_csv(ALLOC) if a['transaction_id'] in ids]
    result = concur_evidence.verify_concur_evidence(parents, rows, allocations)
    actual = {r['ims_transaction_id']: r for r in result['legacy_results']}
    assert set(actual) == ids and len(ids) == 76
    for expected in oracle:
        r = actual[expected['ims_transaction_id']]
        assert r['matching_method'] == expected['match_method'], r['ims_transaction_id']
        assert r['payment_relationship'] == expected['selected_relationship'], r['ims_transaction_id']
        assert r['reason_codes'] == sorted(expected['ambiguity_reasons']), r['ims_transaction_id']
    attempts = result['attempts']
    supported = [a for a in attempts if a['support_status'] == 'SUPPORTED']
    ambiguous = sorted(a['ims_transaction_id'] for a in attempts if a['support_status'] == 'AMBIGUOUS')
    methods = Counter(actual[a['ims_transaction_id']]['matching_method'] for a in supported)
    summary = dict(rules_version=production.RULES_VERSION, gold_parents=len(ids),
        supported=len(supported), direct=methods['DIRECT_VENDOR_AMOUNT'],
        same_date_netted=methods['VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT'],
        ambiguous=len(ambiguous), ambiguous_ids=ambiguous,
        other_unresolved=len(attempts)-len(supported)-len(ambiguous),
        independent_diagnostic_agrees=True, precision=None, scope=scope)
    assert (summary['supported'],summary['direct'],summary['same_date_netted'],summary['ambiguous'],summary['other_unresolved']) == (74,60,14,2,0), summary
    assert ambiguous == ['IMS-2026-07-R154','IMS-2026-07-R42']
    used = [production.row_key(r) for a in supported for r in a['evidence_refs']]
    assert len(used) == len(set(used)) == 99
    summary['accepted_evidence_rows'] = len(used)
    assert result == concur_evidence.verify_concur_evidence(parents,list(reversed(rows)),list(reversed(allocations)))
    reversed_result = concur_evidence.verify_concur_evidence(list(reversed(parents)),list(reversed(rows)),list(reversed(allocations)))
    assert {a['ims_transaction_id']:a for a in result['attempts']} == {a['ims_transaction_id']:a for a in reversed_result['attempts']}
    summary['input_order_independent'] = True
    return summary, result


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output-dir',type=Path,required=True)
    out=cli.parse_args().output_dir
    if out.exists(): raise FileExistsError(out)
    summary,result=evaluate()
    out.mkdir(parents=True)
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    (out/'production_results.jsonl').write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in result['legacy_results']))
    inputs=[SOURCE,Path('data/raw/AIC IMS Concur Payments July 2026.xlsx'),IMS,ALLOC,
        Path(production.__file__),Path(concur_evidence.__file__),Path('src/ascot/concur_payments.py')]
    (out/'manifest.json').write_text(json.dumps(dict(inputs=[dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in inputs]),indent=2)+'\n')
    print(json.dumps(summary,indent=2))


if __name__=='__main__': main()
