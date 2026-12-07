"""The production entrypoint takes three source workbooks, never gold labels."""
from datetime import datetime
from pathlib import Path
import json
import subprocess

import openpyxl
import pytest

from src.ascot.run_aic_workpaper import run_month
from src.ascot.sanitize_state_payments import HEADERS
from src.ascot.aic_source_workbooks import read_concur_workbook


def test_three_real_monthly_inputs_end_to_end_without_gold(tmp_path):
    base=tmp_path/'August 2026 Resource Pro Cash.xlsx'
    book=openpyxl.Workbook();book.active.title='AIC WF';sheet=book.create_sheet('AIC IMS');book.create_sheet('Original other')
    sheet.append(['TransactionDate','CheckOrRef','Method','PaymentType','Description','Debit','Credit','Date Cleared','Account','Cost Center','Description',' Amount','Backup'])
    sheet.append([datetime(2026,7,31),'','Z','','Balance Forward','',-999,None,None,None,None,None,None])
    sheet.append([datetime(2026,8,1),'','O','Direct Debit','Vendor Inc',None,-100,'2026/08/03',100,'FINU','Vendor Inc',100,None])
    sheet.append([datetime(2026,8,1),'','O','Direct Debit','New York agency',None,-200,'2026/08/03',100,'FINU','New York agency',200,None])
    sheet.append([datetime(2026,8,1),'','O','ACH','Unresolved',None,-300,'2026/08/03',100,'FINU','Unresolved',300,None])
    book.save(base);book.close()
    concur=tmp_path/'Paid Invoices for SUN JNL August 2026.xlsx';book=openpyxl.Workbook();sheet=book.active;sheet.title='Page1_1'
    sheet.append(['Account','Description','CCY','Amount','Total Amount','D/C','Paid Date','Trans Ref','Company','Bank Account Name','Bank Account Code','T3 Cost Center','Payment Type','Original extra'])
    sheet.append([100,'Vendor Inc','USD',100,100,'D',datetime(2026,8,2),'invoice','AIC','AIC Disbursements (2693)','13012085','FINU','ACH','keep original'])
    book.save(concur);book.close()
    state=tmp_path/'August State Payments.xlsx';book=openpyxl.Workbook();sheet=book.active;sheet.title='Sheet1';sheet.append(HEADERS)
    sheet.append(['NY','AIC',datetime(2026,8,2),'Purpose','CY','FINU',100,'ALL',200,None,200,'State Site',None,None,None])
    book.save(state);book.close()
    result=run_month(base,concur,state,tmp_path/'result')
    assert result['month']=='August' and result['year']==2026
    assert result['ownership']=={'CONCUR':1,'STATE_PAYMENTS':1,'NONE':1}
    assert result['review']=={'flagged':1,'blank':2,'pending':0}
    assert result['workbook']['concur_backup']['backup_rows']==result['workbook']['state_backup']['backup_rows']==1
    assert result['workbook']['preservation_qa']['workbook_opens']
    workbook=openpyxl.load_workbook(result['workbook']['output_path'],read_only=True,data_only=True)
    assert [workbook['AIC IMS'].cell(n,14).value for n in (3,4,5)]==[None,None,'unverified']
    assert workbook['concur payments + August']['N2'].value=='keep original'
    workbook.close()
    assert set(result['inputs'])=={'resource_pro','concur','state'}
    assert not list(tmp_path.rglob('*gold*'))


def test_frozen_matchers_and_ims_sanitizer_unchanged():
    base='910be6e7cc4ab4f9635180bcbc8702b2d7264c5f'
    for name in ('verify_ims_sun.py','concur_payments.py','concur_evidence.py','verify_ims_transactions.py',
                 'verify_state_payments.py','state_payments_state.py','sanitize_state_payments.py','sanitize_aic_ims.py'):
        path=Path('src/ascot')/name
        expected = subprocess.check_output(['git','show',base+':'+str(path)])
        if name == 'sanitize_aic_ims.py':
            from hardening_source_contract import expected_epoch_aware_sanitizer
            expected = expected_epoch_aware_sanitizer(expected)
        if name == 'verify_ims_sun.py':
            from test_native_concur_input import expected_filename_independent_verifier
            expected = expected_filename_independent_verifier(expected)
        assert path.read_bytes() == expected
