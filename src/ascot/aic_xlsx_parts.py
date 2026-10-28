"""Small OOXML helpers for preserving a large original workpaper package.

Original unedited ZIP members are streamed byte-for-byte at the XML/content
level. These helpers never load/re-save the base workbook with openpyxl.
"""
from copy import deepcopy
import io
import posixpath
import re
from xml.etree import ElementTree as ET

MAIN='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
OFFICE_REL='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_REL='http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT='http://schemas.openxmlformats.org/package/2006/content-types'
N='{'+MAIN+'}'
ET.register_namespace('',MAIN)
ET.register_namespace('r',OFFICE_REL)


def fragment(node):return ET.tostring(node,encoding='utf-8')


def target_part(target,base='xl/workbook.xml'):
    return target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(base),target))


def sheet_parts(archive):
    workbook=ET.fromstring(archive.read('xl/workbook.xml'))
    relationships=ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
    rels={r.attrib['Id']:target_part(r.attrib['Target']) for r in relationships}
    return {s.attrib['name']:dict(part=rels[s.attrib['{'+OFFICE_REL+'}id']],
        sheet_id=s.attrib['sheetId'],rel_id=s.attrib['{'+OFFICE_REL+'}id']) for s in workbook.find(N+'sheets')}


def replace_element(data,tag,replacement,*,before=None):
    pattern=rb'<(?:[A-Za-z_][\w.-]*:)?'+tag.encode()+rb'\b[^>]*(?:/>|>.*?</(?:[A-Za-z_][\w.-]*:)?'+tag.encode()+rb'\s*>)'
    matches=list(re.finditer(pattern,data,re.S))
    if len(matches)>1:raise ValueError('Multiple '+tag+' elements in package part')
    if matches:
        m=matches[0];return data[:m.start()]+replacement+data[m.end():]
    if before:
        m=re.search(rb'<(?:[A-Za-z_][\w.-]*:)?'+before.encode()+rb'\b',data)
        if m:return data[:m.start()]+replacement+data[m.start():]
    m=re.search(rb'</[^>]+>\s*$',data)
    if not m:raise ValueError('Cannot insert '+tag)
    return data[:m.start()]+replacement+data[m.start():]


def append_root_child(data,node):
    child=fragment(node)
    m=re.search(rb'</[^>]+>\s*$',data)
    if m:return data[:m.start()]+child+data[m.start():]
    root=ET.fromstring(data);root.append(node);return fragment(root)


def merge_styles(base_data,source_data):
    """Append remapped source styles; never renumber existing base styles."""
    base=ET.fromstring(base_data);source=ET.fromstring(source_data);sections={}
    def section(root,name):
        found=root.find(N+name)
        return found if found is not None else ET.Element(N+name)
    def merge(name,transform=lambda node:None):
        existing=deepcopy(section(base,name));index={fragment(node):i for i,node in enumerate(existing)};mapping={}
        for i,original in enumerate(section(source,name)):
            node=deepcopy(original);transform(node);key=fragment(node)
            if key not in index:index[key]=len(existing);existing.append(node)
            mapping[i]=index[key]
        existing.set('count',str(len(existing)));sections[name]=existing
        return mapping
    existing=deepcopy(section(base,'numFmts'))
    formats={r.attrib['formatCode']:int(r.attrib['numFmtId']) for r in existing}
    num_map={};next_id=max([163]+[int(r.attrib['numFmtId']) for r in existing])+1
    for original in section(source,'numFmts'):
        code=original.attrib['formatCode']
        if code not in formats:
            node=deepcopy(original);node.set('numFmtId',str(next_id));formats[code]=next_id;existing.append(node);next_id+=1
        num_map[int(original.attrib['numFmtId'])]=formats[code]
    existing.set('count',str(len(existing)))
    if len(existing):sections['numFmts']=existing
    fonts=merge('fonts');fills=merge('fills');borders=merge('borders')
    def mapped_xf(node):
        for attr,mapping in [('fontId',fonts),('fillId',fills),('borderId',borders)]:
            if attr in node.attrib:node.set(attr,str(mapping[int(node.attrib[attr])]))
        if 'numFmtId' in node.attrib:
            old=int(node.attrib['numFmtId']);node.set('numFmtId',str(num_map.get(old,old)))
    style_xfs=merge('cellStyleXfs',mapped_xf)
    def cell_xf(node):
        mapped_xf(node)
        if 'xfId' in node.attrib:node.set('xfId',str(style_xfs[int(node.attrib['xfId'])]))
    cells=merge('cellXfs',cell_xf)
    patched=base_data
    for name,node in sections.items():
        patched=replace_element(patched,name,fragment(node),before='fonts' if name=='numFmts' else None)
    return patched,cells


def remap_sheet_styles(data,mapping,raw_numeric_cells=None):
    root=ET.fromstring(data)
    for cell in root.iter(N+'c'):
        old=int(cell.attrib.get('s',0));cell.set('s',str(mapping[old]))
        if raw_numeric_cells and cell.attrib['r'] in raw_numeric_cells:
            token=cell.find(N+'v')
            if token is None:token=ET.SubElement(cell,N+'v')
            token.text=raw_numeric_cells[cell.attrib['r']]
    for col in root.iter(N+'col'):
        if 'style' in col.attrib:col.set('style',str(mapping[int(col.attrib['style'])]))
    for row in root.iter(N+'row'):
        if 's' in row.attrib:row.set('s',str(mapping[int(row.attrib['s'])]))
    return fragment(root)


def copy_backup_sheet(mini,title,path,refs,*,source_sheet,header_row=1):
    """Copy original cached cell values and source formatting into a small book.

    Cached formula VALUES are frozen so compacted source rows cannot turn their
    old relative references into different evidence. Base IMS formulas/caches
    are never passed through this conversion.
    """
    from copy import copy
    from zipfile import ZipFile
    import openpyxl
    from openpyxl.utils import get_column_letter
    accepted=sorted(int(ref['source_row']) for ref in refs)
    if len(accepted)!=len(set(accepted)):raise ValueError('Duplicate accepted source rows')
    book=openpyxl.load_workbook(path,read_only=True,data_only=True)
    ws=mini.create_sheet(title)
    try:
        sheet=book[source_sheet];columns=sheet.max_column
        wanted=[header_row]+accepted
        if any(number<=header_row for number in accepted):raise ValueError('Header/preamble cannot be accepted payment evidence')
        destination={number:i+1 for i,number in enumerate(wanted)}
        date_targets=set();raw_numeric={}
        for number,cells in enumerate(sheet.iter_rows(min_row=1,max_row=max(wanted),max_col=columns),1):
            if number not in destination:continue
            for column,cell in enumerate(cells,1):
                target=ws.cell(destination[number],column,cell.value)
                if getattr(cell,'is_date',False):date_targets.add(target.coordinate)
                if getattr(cell,'has_style',False):
                    for attr in ('font','fill','border','alignment','protection'):
                        setattr(target,attr,copy(getattr(cell,attr)))
                    target.number_format=cell.number_format
        with ZipFile(path) as archive:
            part=sheet_parts(archive)[source_sheet]['part']
            with archive.open(part) as stream:
                for event,node in ET.iterparse(stream,events=('start','end')):
                    if event=='end' and node.tag==N+'col':
                        for column in range(int(node.attrib['min']),min(int(node.attrib['max']),columns)+1):
                            dim=ws.column_dimensions[get_column_letter(column)]
                            if 'width' in node.attrib:dim.width=float(node.attrib['width'])
                            if 'hidden' in node.attrib:dim.hidden=node.attrib['hidden']=='1'
                    if event=='start' and node.tag==N+'row':
                        number=int(node.attrib['r'])
                        if number in destination and 'ht' in node.attrib:
                            ws.row_dimensions[destination[number]].height=float(node.attrib['ht'])
                        if number>max(wanted):break
                    if event=='end' and node.tag==N+'c':
                        reference=node.attrib.get('r','')
                        number=int(re.search(r'\d+$',reference).group())
                        token=node.find(N+'v')
                        if number in destination and token is not None and token.text is not None and node.attrib.get('t','n')=='n':
                            letters=re.match('[A-Z]+',reference).group();target=f'{letters}{destination[number]}'
                            if target not in date_targets or book.epoch==mini.epoch:raw_numeric[target]=token.text
                    if event=='end' and node.tag==N+'row':node.clear()
        ws.auto_filter.ref=f'A1:{get_column_letter(columns)}{len(wanted)}'
        return dict(source_sheet=source_sheet,source_header_row=header_row,column_count=columns,
            source_rows=accepted,backup_rows=len(accepted),_raw_numeric_cells=raw_numeric)
    finally:book.close()
