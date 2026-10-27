"""Normalize the inspected State Payments Sheet1 without grouping/filtering.

Undated records, signed Total, raw cell values and exact row provenance survive.
Streaming XML avoids materializing a million formatting-only spreadsheet rows.
"""
import argparse
from collections import Counter
import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl
from openpyxl.cell.read_only import ReadOnlyCell
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
from openpyxl.utils.datetime import from_excel

SCHEMA_VERSION = '1.0'
HEADERS = ['State','Company','Date','Filing','PY/CY Expense','Cost Center','GL Account',
    'Business Unit(s)','Owed Amount','Bank Fee','Total','Pay Type','CK# ','Notes/Comments',None]
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def decimal_cents(value, *, blank_zero=False):
    """Exact cents after normal Excel-native numeric decoding; never tolerance."""
    if value is None or (isinstance(value,str) and not value.strip()):
        if blank_zero: return Decimal('0.00')
        raise ValueError('Missing amount')
    if isinstance(value,bool): raise ValueError('Boolean is not money')
    try:
        result=Decimal(str(value).strip())
        if not result.is_finite() or result != result.quantize(Decimal('.01')):
            raise ValueError('Amount must be finite exact cents')
        return result.quantize(Decimal('.01'))
    except (InvalidOperation,ValueError) as exc:
        raise ValueError(f'Invalid exact-cent amount: {value!r}') from exc


def source_ref(row):
    return {k:row[k] for k in ('state_payment_row_id','source_file','source_sheet','source_row','source_sha256')}


def _raw_json(value):
    if isinstance(value,(date,datetime)): return value.isoformat()
    raise TypeError(type(value).__name__)


def _decoded_row(element,sheet,epoch):
    values=[None]*15; cells={}
    for cell in element:
        coordinate=cell.attrib.get('r','')
        if not coordinate: raise ValueError('Missing cell coordinate')
        letters,number=coordinate_from_string(coordinate)
        column=column_index_from_string(letters)
        token=cell.find(NS+'v');formula=cell.find(NS+'f');inline=cell.find(NS+'is')
        meaningful=token is not None and token.text is not None or formula is not None or inline is not None
        if not meaningful: continue
        if formula is not None or cell.attrib.get('t')=='e':
            raise ValueError(f'{coordinate}: formula/Excel error in State Payments source')
        if column>15: raise ValueError(f'{coordinate}: populated column outside inspected schema')
        kind=cell.attrib.get('t','n');raw=token.text if token is not None else None
        if kind=='s': value=sheet._shared_strings[int(raw)]
        elif kind=='inlineStr': value=''.join(node.text or '' for node in inline.iter(NS+'t'))
        elif kind in ('str','d'): value=raw
        elif kind=='b': value=bool(int(raw))
        elif kind=='n':
            value=float(raw) if any(ch in raw for ch in '.Ee') else int(raw)
            decoded=ReadOnlyCell(sheet,number,column,value,'n',int(cell.attrib.get('s',0)))
            if decoded.is_date: value=from_excel(value,epoch)
        else: raise ValueError(f'{coordinate}: unsupported cell type {kind}')
        values[column-1]=value
        cells[coordinate]=dict(type=kind,xml_value=raw,style=cell.attrib.get('s'))
    return values,cells


def sanitize_workbook(path, *, accounting_period):
    """Return JSON-serializable canonical rows and QA for one source snapshot.

    accounting_period is supplied explicitly: undated rows never inherit dates.
    A malformed populated record fails the batch rather than disappearing.
    """
    path=Path(path)
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',accounting_period):
        raise ValueError('Expected explicit YYYY-MM accounting_period')
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    workbook=openpyxl.load_workbook(path,read_only=True,data_only=False)
    rows=[]; signatures=Counter(); formatting=0; header=False; last=0
    try:
        if workbook.sheetnames!=['Sheet1']: raise ValueError('Expected inspected single Sheet1 layout')
        sheet=workbook['Sheet1']
        dimension=sheet.max_row
        with ZipFile(path) as archive, archive.open('xl/worksheets/sheet1.xml') as stream:
            for event,element in ET.iterparse(stream,events=('start','end')):
                if event=='start' and element.tag==NS+'sheetData': sheet_data=element
                if event!='end' or element.tag!=NS+'row': continue
                # Empty styled cells have no children; inspect all rows but
                # decode only populated records. No data-range cutoff.
                if not any(len(cell) for cell in element):
                    formatting+=1; element.clear(); sheet_data.clear(); continue
                number=int(element.attrib['r'])
                values,cells=_decoded_row(element,sheet,workbook.epoch)
                element.clear();sheet_data.clear()
                if not any(v is not None and str(v).strip() for v in values):
                    formatting+=1;continue
                last=number
                if not header:
                    if number!=1 or values!=HEADERS: raise ValueError('State Payments headers differ from inspected schema')
                    header=True;continue
                state=str(values[0] or '').strip().upper();company=str(values[1] or '').strip()
                if not re.fullmatch('[A-Z]{2}',state) or not company:
                    raise ValueError(f'Row {number}: missing/invalid State or Company')
                raw_date=values[2]
                if raw_date is None or isinstance(raw_date,str) and not raw_date.strip(): payment_date=None
                elif isinstance(raw_date,(date,datetime)):
                    if isinstance(raw_date,datetime) and raw_date.time()!=datetime.min.time():
                        raise ValueError(f'Row {number}: non-midnight payment date')
                    payment_date=raw_date.date().isoformat() if isinstance(raw_date,datetime) else raw_date.isoformat()
                else:
                    try: payment_date=date.fromisoformat(str(raw_date).strip()).isoformat()
                    except ValueError as exc: raise ValueError(f'Row {number}: invalid payment Date') from exc
                if payment_date and payment_date[:7]!=accounting_period:
                    raise ValueError(f'Row {number}: payment date outside declared accounting period')
                owed=decimal_cents(values[8],blank_zero=True);fee=decimal_cents(values[9],blank_zero=True)
                total=decimal_cents(values[10])
                if total!=owed+fee: raise ValueError(f'Row {number}: Total != Owed Amount + Bank Fee')
                raw=json.dumps(values,default=_raw_json,ensure_ascii=False)
                signatures[raw]+=1
                rows.append(dict(schema_version=SCHEMA_VERSION,
                    state_payment_row_id=f'STATEPAYMENTS:{sha}:Sheet1:R{number}',
                    source_file=str(path),source_sheet='Sheet1',source_row=str(number),source_sha256=sha,
                    accounting_period=accounting_period,state=state,company=company,payment_date=payment_date,
                    date_status='DATED' if payment_date else 'UNDATED',
                    filing=values[3],expense_year=values[4],cost_center=values[5],
                    gl_account=str(values[6]) if values[6] is not None else None,business_units=values[7],
                    owed_amount=str(owed),bank_fee=str(fee),total=str(total),pay_type=values[11],
                    check_reference=str(values[12]) if values[12] is not None else None,notes=values[13],
                    raw_values_json=raw,raw_cells_json=json.dumps(cells,sort_keys=True)))
        if not header: raise ValueError('Missing State Payments header')
    finally:
        workbook.close()
    return rows,dict(schema_version=SCHEMA_VERSION,source_file=str(path),source_sha256=sha,
        accounting_period=accounting_period,source_sheet='Sheet1',declared_last_row=dimension,last_populated_row=last,
        formatting_only_rows=formatting,sanitized_rows=len(rows),undated_rows=sum(r['payment_date'] is None for r in rows),
        negative_rows=sum(decimal_cents(r['total'])<0 for r in rows),
        exact_duplicate_rows=sum(n-1 for n in signatures.values()),
        company_counts=dict(Counter(r['company'] for r in rows)),
        semantics='Unaggregated components; duplicates and signs retained; no inferred dates or payment identities')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook',type=Path);parser.add_argument('--accounting-period',required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args()
    if args.output_dir.exists(): raise FileExistsError(args.output_dir)
    rows,qa=sanitize_workbook(args.workbook,accounting_period=args.accounting_period)
    args.output_dir.mkdir(parents=True)
    (args.output_dir/'state_payments.jsonl').write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in rows))
    (args.output_dir/'qa.json').write_text(json.dumps(qa,indent=2)+'\n')
    print(json.dumps(qa,indent=2))


if __name__=='__main__': main()
