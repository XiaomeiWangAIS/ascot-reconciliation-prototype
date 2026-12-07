"""Exact permitted H1 delta to the historically frozen IMS sanitizer."""
def expected_epoch_aware_sanitizer(original):
    text = original.decode()
    text = text.replace('def excel_serial_to_iso(\n    value,', 'def excel_serial_to_iso(\n    value,\n    epoch=datetime(1899, 12, 30),')
    start = text.index('    excel_origin = datetime(', text.index('def excel_serial_to_iso'))
    end = text.index('\n\n    converted =', start)
    text = text[:start] + '    excel_origin = epoch' + text[end:]
    text = text.replace('    raw_rows = read_aic_ims_rows(', '    # Workbook metadata is the sole authority for Excel serial dates.\n    with zipfile.ZipFile(workbook_path) as archive:\n        workbook_xml = ET.fromstring(archive.read("xl/workbook.xml"))\n    properties = workbook_xml.find(\n        "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}workbookPr"\n    )\n    date1904 = properties.get("date1904", "0") if properties is not None else "0"\n    if date1904 not in {"0", "1", "false", "true"}:\n        raise ValueError(f"Unsupported Excel date1904 value: {date1904!r}")\n    excel_epoch = (datetime(1904, 1, 1) if date1904 in {"1", "true"}\n                   else datetime(1899, 12, 30))\n\n    raw_rows = read_aic_ims_rows(')
    text = text.replace('excel_serial_to_iso(\n                    transaction_date\n', 'excel_serial_to_iso(\n                    transaction_date, epoch=excel_epoch\n')
    return text.encode()
