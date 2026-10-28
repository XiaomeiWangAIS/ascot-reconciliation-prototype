"""Accountant-facing file contract: original package + flags + exact evidence."""
from copy import deepcopy
from datetime import datetime
import hashlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl
from openpyxl.styles import Font,PatternFill
from openpyxl.workbook.defined_name import DefinedName
import pytest

from src.ascot.assemble_aic_workpaper import assemble_aic_workpaper
from src.ascot.aic_source_workbooks import monthly_identity
from src.ascot.aic_xlsx_parts import sheet_parts,N
from src.ascot.route_ims_evidence import ReviewPolicyRequired
from src.ascot.sanitize_state_payments import HEADERS


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def files(tmp_path):
    base=tmp_path/'August 2026 Resource Pro Cash.xlsx'
    wb=openpyxl.Workbook();wb.active.title='AIC WF';ws=wb.create_sheet('AIC IMS');other=wb.create_sheet('Other')
    ws.append(['TransactionDate','CheckOrRef','Method','PaymentType','Description','Debit','Credit','Date Cleared','Account','Cost Center','Description',' Amount','Backup'])
    ws.append([datetime(2026,7,31),'','Z','','Balance Forward','',-999,None,None,None,None,None,None])
    for amount,name in ((100,'Vendor Inc'),(200,'New York agency'),(300,'Unresolved'),(10,'Void parent')):
        ws.append([datetime(2026,8,1),'','O','Direct Debit',name,None,-amount,'2026/08/03','100','FINU','=E'+str(ws.max_row+1),amount,None])
    ws.cell(7,11,'Supplemental');ws.cell(7,12,100)
    ws['M1'].font=Font(bold=True,color='FFFFFF');ws['M1'].fill=PatternFill('solid',fgColor='0055AA')
    ws['G3'].number_format='#,##0.00';ws.column_dimensions['G'].width=19;ws.row_dimensions[3].height=27
    ws.auto_filter.ref='A1:M7';ws.auto_filter.add_filter_column(3,['Direct Debit']);ws.freeze_panes='I3'
    other['A1']='=SUM(1,2)';other.sheet_state='hidden';wb.active=1
    wb.defined_names.add(DefinedName('LocalName',attr_text="'Other'!$A$1",localSheetId=2))
    wb.save(base);wb.close()
    concur=tmp_path/'concur.xlsx';wb=openpyxl.Workbook();ws=wb.active;ws.title='Sheet1'
    ws.append(['Account','Description','Original extra','Date','Amount','Unused original column'])
    ws.append(['100','Vendor Inc','keep me',datetime(2026,8,2),100.00000000000001,'last column'])
    ws.append(['200','UNUSED','exclude',datetime(2026,8,3),900,'not accepted'])
    ws['D2'].number_format='yyyy-mm-dd';ws['E2'].number_format='#,##0.00';ws['A1'].font=Font(bold=True)
    ws['F2']='=B2'  # No cached result; backup must not create relocated formula.
    wb.save(concur);wb.close()
    state=tmp_path/'state.xlsx';wb=openpyxl.Workbook();ws=wb.active;ws.title='Sheet1';ws.append(HEADERS)
    ws.append(['NY','AIC',datetime(2026,8,2),'Accepted','CY','FINU',100,'ALL',200,None,200,'State Site',None,None,None])
    ws.append(['NY','AIC',datetime(2026,8,3),'UNUSED','CY','FINU',100,'ALL',900,None,900,'State Site',None,None,None])
    wb.save(state);wb.close()
    def ref(path,n):return dict(source_file=str(path),source_sheet='Sheet1',source_row=str(n),source_sha256=digest(path))
    cr=ref(concur,2);sr=dict(ref(state,2),state_payment_row_id='S2')
    records=[]
    for index,owner in enumerate(('CONCUR','STATE_PAYMENTS',None,None),3):
        records.append(dict(ims_transaction_id='P'+str(index),ims_source=dict(source_workbook=base.name,source_sheet='AIC IMS',source_row=str(index)),
            source_owner=owner,needs_human_review=index==5,concur_attempt=dict(support_status='SUPPORTED' if owner=='CONCUR' else 'NOT_SUPPORTED'),
            state_payments_result=dict(support_status='SUPPORTED_BY_STATE_PAYMENTS') if owner=='STATE_PAYMENTS' else None,
            evidence_refs=[cr] if owner=='CONCUR' else [sr] if owner=='STATE_PAYMENTS' else []))
    routing=dict(records=records,concur_evidence_refs=[cr],state_payment_evidence_refs=[sr])
    return base,concur,state,routing


def test_filename_month_and_original_not_overwritten(files,tmp_path):
    base,concur,state,routing=files;before={p:digest(p) for p in (base,concur,state)}
    qa=assemble_aic_workpaper(base,concur,state,routing,tmp_path/'out',last_data_row=7)
    assert Path(qa['output_path']).name=='August 2026 Resource Pro Cash_concur_state.xlsx'
    assert qa['identity']['month']=='August' and qa['identity']['year']==2026
    assert all(digest(p)==h for p,h in before.items())
    assert monthly_identity('July 2026 Resource Pro Cash.xlsx')['output_filename']=='July 2026 Resource Pro Cash_concur_state.xlsx'


def test_preservation_flags_order_and_full_original_evidence_columns(files,tmp_path):
    base,concur,state,routing=files
    qa=assemble_aic_workpaper(base,concur,state,routing,tmp_path/'out',last_data_row=7)
    output=Path(qa['output_path']);wb=openpyxl.load_workbook(output,read_only=True,data_only=False)
    assert wb.sheetnames==['AIC WF','AIC IMS','concur payments + August','state payments + August','Other']
    assert wb['Other'].sheet_state=='hidden' and wb['Other']['A1'].value=='=SUM(1,2)'
    ws=wb['AIC IMS'];assert ws.max_column==14 and ws['N1'].value=='unverified'
    assert [ws.cell(row,14).value for row in range(2,8)]==[None,None,None,'unverified',None,None]
    assert ws['K3'].value=='=E3' and ws['G3'].number_format=='#,##0.00'
    assert sum(v=='unverified' for v in next(ws.iter_rows(max_row=1,values_only=True)))==1
    for original,title,columns in ((concur,'concur payments + August',6),(state,'state payments + August',15)):
        source=openpyxl.load_workbook(original,read_only=True,data_only=True)
        backup=wb[title]
        assert backup.max_column==columns and backup.max_row==2
        for row in (1,2):
            assert [backup.cell(row,c).value for c in range(1,columns+1)]==[source['Sheet1'].cell(row,c).value for c in range(1,columns+1)]
        source.close()
    assert wb['concur payments + August']['F2'].data_type!='f'
    wb.close()
    # Unrelated original package parts remain exactly intact, not reserialized.
    with ZipFile(base) as a,ZipFile(output) as b:
        for name in a.namelist():
            if name not in qa['changed_original_parts']:assert a.read(name)==b.read(name),name
        p=sheet_parts(b)['AIC IMS']['part'];root=ET.fromstring(b.read(p))
        assert root.find(N+'autoFilter').attrib['ref']=='A1:N7'
        assert root.find(N+'autoFilter').find(N+'filterColumn') is not None
        names=ET.fromstring(b.read('xl/workbook.xml')).find(N+'definedNames')
        local=next(n for n in names if n.attrib['name']=='LocalName')
        assert local.attrib['localSheetId']=='4' and local.text=="'Other'!$A$1"


def test_rerun_replaces_backups_and_reuses_exactly_one_flag_column(files,tmp_path):
    base,concur,state,routing=files
    first=assemble_aic_workpaper(base,concur,state,routing,tmp_path/'first',last_data_row=7)
    second=assemble_aic_workpaper(first['output_path'],concur,state,routing,tmp_path/'second',last_data_row=7)
    assert second['unverified']['reused_existing_column']
    wb=openpyxl.load_workbook(second['output_path'],read_only=True)
    assert wb.sheetnames.count('concur payments + August')==wb.sheetnames.count('state payments + August')==1
    assert wb['AIC IMS'].max_column==14
    wb.close()
    with pytest.raises(FileExistsError):assemble_aic_workpaper(base,concur,state,routing,tmp_path/'first')
    with pytest.raises(ValueError,match='not be overwritten'):
        assemble_aic_workpaper(first['output_path'],concur,state,routing,Path(first['output_path']).parent,overwrite_output=True)


@pytest.mark.parametrize('error',['duplicate_evidence','double_owner','pending_review'])
def test_invalid_ownership_or_pending_policy_fails_without_publication(files,tmp_path,error):
    base,concur,state,routing=files;routing=deepcopy(routing)
    if error=='duplicate_evidence':routing['records'][0]['evidence_refs']*=2
    elif error=='double_owner':routing['records'][0]['state_payments_result']=dict(support_status='SUPPORTED_BY_STATE_PAYMENTS')
    else:routing['records'][0]['needs_human_review']=None
    with pytest.raises(ValueError):assemble_aic_workpaper(base,concur,state,routing,tmp_path/'bad')
    assert not (tmp_path/'bad'/'August 2026 Resource Pro Cash_concur_state.xlsx').exists()
