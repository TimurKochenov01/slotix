import io,csv,zipfile
from django.http import HttpResponse
from django.core.files.uploadedfile import SimpleUploadedFile

def export(section,fields,rows):
    from openpyxl import Workbook
    from .constructor_views import export_csv
    data=export_csv(section,fields,rows).content.decode('utf-8-sig')
    wb=Workbook()
    sheet=wb.active
    sheet.title='Данные'
    for row in csv.reader(io.StringIO(data),delimiter=';'): sheet.append(row)
    sheet.freeze_panes='B2'
    sheet.auto_filter.ref=sheet.dimensions
    for col in sheet.columns: sheet.column_dimensions[col[0].column_letter].width=22
    out=io.BytesIO()
    wb.save(out)
    res=HttpResponse(out.getvalue(),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    res['Content-Disposition']=f'attachment; filename="section_{section.pk}.xlsx"'
    return res

def convert(file):
    from openpyxl import load_workbook
    if not file or not file.name.lower().endswith('.xlsx'): return file
    if file.size>1024*1024: raise ValueError('Максимум 1 МБ для Excel.')
    try:
        with zipfile.ZipFile(file) as z:
            if sum(x.file_size for x in z.infolist())>8000000: raise ValueError()
        file.seek(0)
        wb=load_workbook(file,read_only=True,keep_links=False)
        try:
            ws=wb.active
            if (ws.max_column or 0)>43 or (ws.max_row or 0)>201: raise ValueError()
            out=io.StringIO()
            w=csv.writer(out,delimiter=';')
            for i,row in enumerate(ws.iter_rows()):
                if i>200 or len(row)>43 or any(c.data_type=='f' for c in row): raise ValueError()
                w.writerow([c.value for c in row])
            return SimpleUploadedFile('import.csv',out.getvalue().encode())
        finally: wb.close()
    except Exception as exc: raise ValueError('Проверьте XLSX. До 200 строк данных, без формул.') from exc
