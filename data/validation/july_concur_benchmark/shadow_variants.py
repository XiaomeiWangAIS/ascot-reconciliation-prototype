"""Diagnostic-only variants. Never imported by production matching modules."""
import importlib.util
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

VERIFIER = Path('src/ascot/verify_ims_sun.py')


def isolated_verifier():
    """Historical v6.2 experiments stay reproducible after production migration."""
    import subprocess
    from types import ModuleType
    revision = 'b1e40b61013a061adbd55c09933080409d132465'
    source = subprocess.check_output(['git', 'show', f'{revision}:src/ascot/verify_ims_sun.py'])
    module = ModuleType('historical_v6_2_shadow')
    exec(compile(source, f'{revision}:verify_ims_sun.py', 'exec'), module.__dict__)
    return module


def run_variant(parents, sun, allocations, *, payment=False, day_group=False,
                inherit_account=False, sibling_reference=False):
    """Return results and derived fields; inputs and production bindings untouched.

    Whole SUN payment-day buckets are investigatory batch hypotheses, NOT proof
    of a common payment. There is no subset search or benchmark-specific logic.
    """
    module = isolated_verifier()
    lines = deepcopy(allocations)
    linked = defaultdict(list)
    by_id = {p['transaction_id']: p for p in parents}
    for a in lines:
        linked[a['transaction_id']].append(a)
    derived = []
    if inherit_account:
        for tid, rows in linked.items():
            p = by_id[tid]
            account = p.get('account_raw')
            nonempty = {a['account'] for a in rows if a['account']}
            values = [module.money(a['allocation_amount_numeric']) for a in rows]
            signed = module.money(p.get('source_signed_amount'))
            balanced = (signed is not None and all(v is not None for v in values)
                        and abs(signed + sum(values, Decimal(0))) <= module.PRECISION_TOLERANCE)
            if not account or nonempty != {account} or not balanced:
                continue
            vendor = module.identity(p.get('workpaper_description_raw') or p.get('source_description'))
            for a in rows:
                if (not a['account'] and a['allocation_position'] != 'source_row'
                        and a['source_workbook'] == p['source_workbook'] and a['source_sheet'] == p['source_sheet']
                        and vendor and module.identity(a['allocation_description']) == vendor):
                    derived.append(dict(allocation_id=a['allocation_id'], original_account=a['account'], derived_account=account))
                    a['account'] = account
    if payment:
        original_payment = module.payment_agrees
        module.payment_agrees = lambda p, s: (original_payment(p, s) or
            (module.identity(p.get('payment_type')) == 'directdebit'
             and module.identity(s.get('payment_type_raw')) == 'ach'))
    original_candidates = module.allocation_candidates

    def candidates(parent, allocation, population):
        current, reason = original_candidates(parent, allocation, population)
        if day_group and allocation.get('account') and allocation.get('cost_center'):
            groups = defaultdict(list)
            for s in population:
                if (s['accounting_period'] == parent['accounting_period']
                        and s['account_code'] == allocation['account'] and s['cost_center'] == allocation['cost_center']
                        and module.parsed_date(s['paid_date']) and module.identity(s['description'])):
                    key = (s['source_file'], s['source_sheet'], s['accounting_period'],
                           module.identity(s['description']), s['account_code'], s['cost_center'],
                           s['paid_date'], s['payment_type_raw'], s['currency'], s['debit_credit'])
                    groups[key].append(s)
            seen = {tuple(sorted(module.row_key(r) for r in c['sun_rows'])) for c in current}
            for rows in groups.values():
                values = [module.money(s['amount']) for s in rows]
                if len(rows) < 2 or any(v is None for v in values):
                    continue
                total = sum(values, Decimal(0))
                key = tuple(sorted(module.row_key(s) for s in rows))
                if key in seen or not module.close_amount(total, module.money(allocation['allocation_amount_numeric'])):
                    continue
                evidence = [module.identity_evidence(parent, allocation, s) for s in rows]
                current.append(dict(sun_rows=[module.source_ref(s) for s in rows], sun_amount=str(total),
                    method='SHADOW_COMPLETE_PAYMENT_DAY_BUCKET', identity_evidence=evidence,
                    vendor_agrees=all(e['agrees'] for e in evidence),
                    payment_agrees=all(module.payment_agrees(parent,s) for s in rows),
                    valid_sun_fields=all(s['currency']=='USD' and s['debit_credit']=='D' for s in rows)))
                seen.add(key)
        if sibling_reference:
            plausible = [c for c in current if c['vendor_agrees']]
            if len(plausible) > 1:
                references = []
                for other in linked[parent['transaction_id']]:
                    if other['allocation_id'] == allocation['allocation_id']:
                        continue
                    other_candidates, _ = original_candidates(parent, other, population)
                    other_plausible = [c for c in other_candidates if c['vendor_agrees'] and c['valid_sun_fields']]
                    if len(other_plausible) == 1:
                        ref = {e.get('sun_invoice_reference','').strip() for e in other_plausible[0]['identity_evidence']}
                        if len(ref) == 1 and '' not in ref:
                            references.append(ref)
                if references:
                    anchors = set.intersection(*references)
                    consistent = [c for c in plausible if {e.get('sun_invoice_reference','').strip() for e in c['identity_evidence']} == anchors and len(anchors)==1]
                    if len(consistent) == 1:
                        # Only explicit sibling invoice identity resolves this
                        # shadow's repeated fee; no date/proximity tie-break.
                        current = [c for c in current if not c['vendor_agrees']] + consistent
        return current, None if current else reason

    module.allocation_candidates = candidates
    return module.verify_transactions(parents, sun, lines), derived
