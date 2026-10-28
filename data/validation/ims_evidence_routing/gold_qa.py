"""Optional positive-label QA AFTER a full production run; never an input adapter."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path

import openpyxl


def compare_gold(routing,concur_gold,state_gold):
    records=routing['records'];by_id={r['ims_transaction_id']:r for r in records}
    index={}
    for result in records:
        p=result['ims_source'];key=(p['source_description'].strip(),p['transaction_datetime'][:10],Decimal(p['source_signed_amount']))
        index.setdefault(key,[]).append(result['ims_transaction_id'])
    comparisons=[];summaries={}
    for expected,path in (('CONCUR',concur_gold),('STATE_PAYMENTS',state_gold)):
        book=openpyxl.load_workbook(path,read_only=True,data_only=True)
        cases=[]
        try:
            for number,row in enumerate(book['Sheet1'].iter_rows(min_row=2,values_only=True),2):
                debit=Decimal(str(row[5] or 0));credit=Decimal(str(row[6] or 0))
                if not debit and not credit:continue
                day=row[0].date().isoformat() if isinstance(row[0],datetime) else str(row[0])
                key=(str(row[4]).strip(),day,debit+credit);matches=index.get(key,[])
                if len(matches)>1:
                    # QA parent identity only: duplicate vendor/date/amount
                    # parents may have different preserved clearing statuses.
                    # Never choose using actual owner or verification outcome.
                    matches=[tid for tid in matches if str(by_id[tid]['ims_source'].get('date_cleared_raw') or '').strip()==str(row[7] or '').strip()
                        and str(by_id[tid]['ims_source'].get('payment_type') or '').strip()==str(row[3] or '').strip()]
                if len(matches)!=1:raise ValueError(f'Gold QA crosswalk not unique: {path}:{number}')
                result=by_id[matches[0]]
                cases.append(dict(ims_transaction_id=matches[0],description=result['ims_source']['source_description'],
                    amount=str(-(debit+credit)),expected_source=expected,actual_source=result['source_owner'],
                    needs_human_review=result['needs_human_review'],gold_file=str(path),gold_row=number))
        finally:book.close()
        if len({c['ims_transaction_id'] for c in cases})!=len(cases):raise ValueError('Duplicate gold parent')
        summaries[expected]=dict(gold_parents=len(cases),recovered_by_expected_source=sum(c['actual_source']==expected for c in cases),
            supported_by_either_source=sum(c['actual_source'] is not None for c in cases),
            remaining_unverified=sum(c['needs_human_review'] is True for c in cases),
            ownership_disagreements=sum(c['actual_source'] is not None and c['actual_source']!=expected for c in cases))
        comparisons.extend(cases)
    return dict(summaries=summaries,cases=comparisons,
        ownership_disagreements=[c for c in comparisons if c['actual_source'] is not None and c['actual_source']!=c['expected_source']],
        gold_remaining_unverified=[c for c in comparisons if c['needs_human_review'] is True],
        semantics='Positive gold only; unlisted IMS parents are not negatives; no matcher/source ownership rules changed')
