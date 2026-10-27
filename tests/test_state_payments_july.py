"""Integration with the current clean July positive-gold workbooks."""
from pathlib import Path
import pytest


def test_actual_july_production_benchmark():
    from data.validation.state_payments_july.validate_production import SOURCE,GOLD,PARENTS,evaluate
    from src.ascot.sanitize_state_payments import sanitize_workbook
    from src.ascot.verify_state_payments import DIRECT,GLOBAL_DIRECT,GROUP,GLOBAL_GROUP
    if not all(p.exists() for p in (SOURCE,GOLD,PARENTS)):
        pytest.skip('Local July raw workbooks/canonical parent crosswalk required')
    rows,qa=sanitize_workbook(SOURCE,accounting_period='2026-07')
    results,summary,_=evaluate(rows)
    assert (qa['sanitized_rows'],qa['undated_rows'],qa['negative_rows'])==(121,4,2)
    assert summary['gold_parents']==summary['eligible']==28
    assert summary['by_method']=={DIRECT:11,GLOBAL_DIRECT:1,GROUP:7,GLOBAL_GROUP:1}
    assert (summary['supported'],summary['ambiguous'],summary['unresolved'],summary['evidence_reuse_conflicts'])==(20,0,8,0)
    assert summary['accepted_evidence_rows']==30
    by_id={r['ims_transaction_id']:r for r in results}
    assert by_id['IMS-2026-07-R139']['match_method']==GLOBAL_DIRECT
    assert by_id['IMS-2026-07-R139']['state_payment_state']=='FL'
    assert by_id['IMS-2026-07-R139']['extracted_state'] is None
    for tid in ('IMS-2026-07-R146','IMS-2026-07-R144','IMS-2026-07-R150'):
        assert by_id[tid]['support_status']=='UNRESOLVED'

    office=by_id['IMS-2026-07-R147']
    assert office['match_method']==GLOBAL_GROUP
    assert (office['state_payment_state'],office['state_payment_date'],office['state_payment_group_sum'])==('GA','2026-07-27','728326.70')
    assert office['state_extraction_status']=='STATE_NOT_IDENTIFIED' and office['extracted_state'] is None
    assert {ref['source_row'] for ref in office['evidence_source_rows']}=={'100','101'}
