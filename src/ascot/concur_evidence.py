"""Concur facade: project vendor-first parent-payment evidence.

No exports, routing, overall decisions or alternate source adapters live here.
References are content-addressed keys into the returned in-memory dictionaries.
"""
from copy import deepcopy
import hashlib
import json
from decimal import Decimal
from typing import TypedDict

from . import verify_ims_sun as legacy
from .verification_records import SCHEMA_VERSION, EvidenceAttempt

SOURCE_ID = 'CONCUR'
AMBIGUITY_REASONS = frozenset(('MULTIPLE_DIRECT_ROWS', 'DIRECT_EVIDENCE_REUSE_CONFLICT', 'DIRECT_NETTED_EVIDENCE_REUSE_CONFLICT',
    'MULTIPLE_MATCHING_DATE_BUCKETS', 'NETTED_EVIDENCE_REUSE_CONFLICT', 'DIRECT_VERSUS_NETTED_INTERPRETATIONS'))


class ConcurEvidenceResult(TypedDict):
    attempts: list[EvidenceAttempt]
    relationships: dict[str, dict]
    detailed_results: dict[str, dict]
    legacy_results: list[dict]


def _content_ref(kind, value):
    serialized = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return f'{SOURCE_ID}:{kind}:' + hashlib.sha256(serialized.encode('utf-8')).hexdigest()


def _evidence_refs(rows):
    return [dict(zip(('source_file', 'source_sheet', 'source_row'), key))
            for key in sorted({legacy.row_key(r) for r in rows})]


def project_concur_results(results, sun_rows):
    """Project payment evidence independently of internal accounting controls."""
    lookup = {legacy.row_key(r): r for r in sun_rows}
    attempts, relationships, details = [], {}, {}
    for p in results:
        detail_ref = _content_ref('result', p)
        details[detail_ref] = p
        reasons = set(p['reason_codes'])
        if not p['sun_eligible']:
            status, coverage = 'NOT_APPLICABLE', 'NONE'
            if p.get('sun_exclusion_reason'): reasons.add(p['sun_exclusion_reason'])
        elif p['sun_support_status'] == legacy.SUPPORTED:
            status, coverage = 'SUPPORTED', 'FULL'
        else:
            status = 'AMBIGUOUS' if reasons & AMBIGUITY_REASONS else 'NOT_SUPPORTED'
            coverage = 'NONE'
        refs = []
        evidence = _evidence_refs(p['matched_sun_rows'])
        if status == 'SUPPORTED':
            rows = [deepcopy(lookup[legacy.row_key(r)]) for r in evidence]
            total = sum((legacy.money(r['amount']) for r in rows), Decimal(0))
            target = -legacy.money(p['ims_source']['source_signed_amount'])
            relationship = dict(schema_version=SCHEMA_VERSION, source_id=SOURCE_ID,
                source_rules_version=p['rules_version'], target_grain='IMS_PARENT_PAYMENT',
                ims_transaction_id=p['ims_transaction_id'], covered_allocation_ids=[],
                matching_method=p['matching_method'], evidence_refs=evidence, evidence_rows=rows,
                ims_amount=str(target), evidence_amount_sum=str(total), amount_difference=str(total-target),
                parent_source=deepcopy(p['ims_source']), parent_allocation_net=p['allocation_net'],
                parent_allocation_net_passed=p['allocation_net_passed'], detailed_result_ref=detail_ref)
            ref = _content_ref('relationship', relationship)
            relationships[ref] = relationship; refs.append(ref)
        attempts.append(EvidenceAttempt(schema_version=SCHEMA_VERSION,
            ims_transaction_id=p['ims_transaction_id'], source_id=SOURCE_ID,
            source_rules_version=p['rules_version'], attempted=p['sun_evidence_attempted'],
            applicable=p['sun_eligible'],
            execution_status='COMPLETED' if p['sun_evidence_attempted'] else 'SKIPPED',
            support_status=status, coverage=coverage, reason_codes=sorted(reasons),
            relationship_refs=refs, evidence_refs=evidence, detailed_result_ref=detail_ref))
    return ConcurEvidenceResult(attempts=attempts, relationships=relationships,
        detailed_results=details, legacy_results=results)


def verify_concur_evidence(ims_rows, sun_rows, allocations):
    """Run one parent-payment batch across ALL supplied IMS parents.

    An explicitly supplied empty evidence list means an available, empty dataset.
    Missing inputs and matcher errors raise; they never become NOT_SUPPORTED.
    No source loader or error-to-attempt policy is introduced in Step 1.
    """
    if sun_rows is None:
        raise TypeError('Canonical Concur evidence is required; None means unavailable, not an empty dataset')
    results = legacy.verify_transactions(ims_rows, sun_rows, allocations)
    return project_concur_results(results, sun_rows)
