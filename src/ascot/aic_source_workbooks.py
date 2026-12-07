"""Monthly workbook adapters. No gold files, matching, or workbook rebuilding."""
from datetime import datetime
from decimal import Decimal
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import openpyxl

from . import sanitize_sun_jnl, verify_ims_sun

NATIVE_HEADERS=('Account','Description','CCY ','Amount','Total Amount','D/C',None,'Trans Ref',
    'Period','T0 YOA','T1 Trust Fund','T3 Cost Center','LOC','Company',
    'Bank Account Name (Custom 9)','Line Description','Payment Type',None)
NATIVE_FIELDS={0:'account_code',1:'description',2:'currency',3:'amount',4:'total_amount',
    5:'debit_credit',6:'paid_date',7:'transaction_reference',8:'period',9:'year_of_account',
    10:'trust_fund',11:'cost_center',12:'location',13:'company',14:'bank_account_name',
    15:'line_description',16:'payment_type_raw'}


def monthly_identity(path):
    match=re.fullmatch(r'([A-Za-z]+) (\d{4}) Resource Pro Cash(?:_concur_state)?\.xlsx',Path(path).name,re.I)
    if not match: raise ValueError('Expected <Month> <Year> Resource Pro Cash.xlsx')
    period=datetime.strptime(' '.join(match.groups()),'%B %Y')
    month=period.strftime('%B');year=period.year
    return dict(accounting_period=period.strftime('%Y-%m'),month=month,year=year,
        output_filename=f'{month} {year} Resource Pro Cash_concur_state.xlsx',
        concur_sheet=f'concur payments + {month}',state_sheet=f'state payments + {month}')


def read_ims_workbook(path,canonical_dir):
    """Run the unchanged sanitizer in an isolated process/output directory.

    Only its output-root configuration is set; no sanitizer parsing, allocation
    linkage, lifecycle or sign algorithm is reimplemented or patched.
    """
    path=Path(path).resolve();canonical_dir=Path(canonical_dir).resolve()
    canonical_dir.mkdir(parents=True,exist_ok=True)
    script=('from pathlib import Path; import sys; '
        'from src.ascot import sanitize_aic_ims as s; '
        's.PROCESSED_FOLDER=Path(sys.argv[2]); '
        's.sanitize_one_workbook(Path(sys.argv[1]),1)')
    run=subprocess.run([sys.executable,'-c',script,str(path),str(canonical_dir)],
        cwd=Path(__file__).resolve().parents[2],capture_output=True,text=True)
    if run.returncode: raise RuntimeError('IMS sanitizer failed: '+run.stderr+run.stdout)
    folder=canonical_dir/path.stem
    def csv_rows(name):
        with (folder/name).open(encoding='utf-8-sig',newline='') as stream:return list(csv.DictReader(stream))
    qa=json.loads((folder/'aic_ims_validation.json').read_text())
    qa['sanitizer_log']=run.stdout
    return csv_rows('aic_ims_rows.csv'),csv_rows('aic_ims_transactions.csv'),csv_rows('aic_ims_allocations.csv'),qa


def read_concur_workbook(path,accounting_period, *, source_snapshot_period=None):
    """Read existing canonical Page1_1 or the inspected native Sheet1 layout.

    Native inputs require a separate source_snapshot_period assertion.
    Native G is the Paid Date column established by the prior source inspection;
    the production run needs no old export or gold workbook to re-prove it.
    Source provenance and the absent native bank code remain truthful.
    """
    if source_snapshot_period is not None and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", source_snapshot_period):
        raise ValueError('Invalid Concur source snapshot period; expected YYYY-MM')
    if source_snapshot_period is not None and source_snapshot_period != accounting_period:
        raise ValueError('Concur source snapshot period disagrees with target accounting period')
    path=Path(path)
    source_sha=hashlib.sha256(path.read_bytes()).hexdigest()
    cached=openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:
        names=cached.sheetnames
        if 'Page1_1' in names:
            rows,qa=sanitize_sun_jnl.sanitize_workbook(path)
            if qa['accounting_period']!=accounting_period:raise ValueError('Concur/source period disagrees with Resource Pro')
            for row in rows:
                for key,value in tuple(row.items()):
                    if isinstance(value,Decimal):row[key]=str(value)
                row['source_sha256']=source_sha
            return rows,dict(qa,header_row=qa['header_row'])
        if names!=['Sheet1']:raise ValueError('Unsupported Concur workbook layout')
        if source_snapshot_period is None:
            raise ValueError('Native Concur requires an explicit source snapshot period assertion; supply --period YYYY-MM')
        sheet=cached['Sheet1']
        if tuple(next(sheet.iter_rows(max_row=1,values_only=True)))!=NATIVE_HEADERS:
            raise ValueError('Native Concur headers differ from inspected layout')
        rows=[];excluded=[]
        for number,values in enumerate(sheet.iter_rows(min_row=2,values_only=True),2):
            if not any(v is not None and str(v).strip() for v in values):continue
            # Full calendar Period metadata is authoritative; unsupported nonblank
            # representations fail closed rather than being silently ignored.
            native_period = values[8]
            if native_period is not None and str(native_period).strip():
                if isinstance(native_period, datetime):
                    metadata_period = native_period.strftime('%Y-%m')
                else:
                    text = str(native_period).strip()
                    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
                        metadata_period = text
                    elif re.fullmatch(r"\d{4}(0[1-9]|1[0-2])", text):
                        metadata_period = text[:4] + '-' + text[4:]
                    else:
                        raise ValueError(f'Concur row {number}: unsupported authoritative Period metadata; expected YYYY-MM or YYYYMM')
                if metadata_period != source_snapshot_period:
                    raise ValueError(f'Concur row {number}: authoritative Period conflicts with source snapshot period')
            if values[13]!='AIC' or values[14]!='AIC Disbursements (2693)':
                excluded.append(number);continue
            row=dict(source_file=str(path),source_sheet='Sheet1',source_row=str(number),
                accounting_period=accounting_period,bank_account_code=None,source_sha256=source_sha,
                raw_values_json=json.dumps(values,default=sanitize_sun_jnl.json_value,ensure_ascii=False))
            for column,field in NATIVE_FIELDS.items():
                value=sanitize_sun_jnl.normalize(values[column],field)
                row[field]=str(value) if isinstance(value,Decimal) else value
            if not row['paid_date']:
                raise ValueError(f'Concur row {number}: missing Paid Date')
            if sanitize_sun_jnl.normalize(values[3],'amount') is None:
                raise ValueError(f'Concur row {number}: missing cached Amount')
            rows.append(row)
        if not rows:
            raise ValueError('Native Concur workbook contains no rows in the AIC company/bank scope')
        # Retain the exact entity/bank acceptance gate without a filename allowlist.
        if len(verify_ims_sun.aic_population(rows))!=len(rows):
            raise ValueError('Native Concur workbook is outside the locked verifier source scope')
        return rows,dict(source_file=str(path),source_sha256=source_sha,source_sheet='Sheet1',header_row=1,
            accounting_period=accounting_period,source_snapshot_period=source_snapshot_period,
            column_count=sheet.max_column,detail_rows=len(rows),excluded_source_rows=excluded,
            adapter='Inspected native layout; G=Paid Date; source bank code remains absent')
    finally:cached.close()
