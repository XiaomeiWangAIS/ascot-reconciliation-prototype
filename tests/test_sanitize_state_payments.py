"""State Payments workbook normalization and source-preservation checks."""
from datetime import datetime
import json

import openpyxl
import pytest

from src.ascot.sanitize_state_payments import HEADERS,sanitize_workbook


def workbook(tmp_path,rows,headers=None,tail=None):
    path=tmp_path/'state.xlsx';book=openpyxl.Workbook();sheet=book.active;sheet.title='Sheet1'
    sheet.append(HEADERS if headers is None else headers)
    for r in rows:sheet.append(r)
    if tail:sheet.cell(tail,1).number_format='0.00'
    book.save(path)
    return path


def values(owed=100,fee=None,total=100,paid=datetime(2026,7,2)):
    return ['NY','AIC',paid,'Filing','CY','FINU',3023037,'ALL',owed,fee,total,'State Site',None,None,None]


def test_money_dates_fees_duplicates_signs_and_styled_tail(tmp_path):
    rows=[values(60,None,60),values(None,17.5,17.5),values(-5,None,-5,paid=None),values(60,None,60)]
    path=workbook(tmp_path,rows,tail=5000);before=path.read_bytes()
    records,qa=sanitize_workbook(path,accounting_period='2026-07')
    assert len(records)==4 and qa['formatting_only_rows']==1
    assert qa['last_populated_row']==5 and qa['declared_last_row']==5000
    assert qa['exact_duplicate_rows']==1 and qa['negative_rows']==1 and qa['undated_rows']==1
    assert records[1]['owed_amount']=='0.00' and records[1]['bank_fee']==records[1]['total']=='17.50'
    assert records[2]['total']=='-5.00' and records[2]['payment_date'] is None
    assert records[0]['payment_date']=='2026-07-02'
    assert records[0]['state_payment_row_id']!=records[3]['state_payment_row_id']
    assert json.loads(json.dumps(records))==records and path.read_bytes()==before


def test_excel_native_numeric_decoding_matches_inspected_cent_semantics(tmp_path):
    records,_=sanitize_workbook(workbook(tmp_path,[values(78899.1,None,78899.1)]),accounting_period='2026-07')
    assert records[0]['total']=='78899.10'
    assert 'xml_value' in records[0]['raw_cells_json']


@pytest.mark.parametrize('changes',[
    {10:100.001},{10:'NaN'},{10:None},{10:101},{0:None},{2:'not a date'},{2:datetime(2026,8,1)},
    {10:'=I2+J2'},{3:'#VALUE!'},{2:datetime(2026,7,2,12)}])
def test_malformed_populated_records_fail_instead_of_disappearing(tmp_path,changes):
    r=values()
    for n,value in changes.items():r[n]=value
    with pytest.raises(ValueError):sanitize_workbook(workbook(tmp_path,[r]),accounting_period='2026-07')


def test_schema_and_period_are_explicit(tmp_path):
    with pytest.raises(ValueError,match='headers'):
        sanitize_workbook(workbook(tmp_path,[values()],headers=['invented schema']),accounting_period='2026-07')
    with pytest.raises(ValueError,match='YYYY-MM'):
        sanitize_workbook(workbook(tmp_path,[values()]),accounting_period='July')
