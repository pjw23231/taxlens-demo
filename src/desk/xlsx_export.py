"""Local, in-memory spreadsheet of reviewed entries. No photos, formulas or unverified candidates."""
from io import BytesIO
from zipfile import ZIP_DEFLATED,ZipFile
from xml.sax.saxutils import escape
from .records import Invalid,id_ok

MIME="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
S="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P="http://schemas.openxmlformats.org/package/2006/relationships"
EXT="application/vnd.openxmlformats-officedocument.spreadsheetml."
STATUS={"ready":"우선 입력","done":"입력 완료"}
HEAD=["증빙 종류","처리 상태","공급자 사업자등록번호","공급가액(원)","부가세(원)","공급받는 자 등록번호","작성일"]

def entries(items):
    for x in items:
        if not (x.get("confirmed") and x.get("verified") and x.get('status') in STATUS
                and x.get("kind") in ("receipt","invoice") and not x.get("blocked")):
            continue
        v=x['values']
        invoice=x['kind']=='invoice'
        if not id_ok(v.get('business','')):
            raise Invalid("확인한 사업자등록번호를 다시 점검하세요.")
        if any(not str(v.get(key,'')).isascii() or not str(v[key]).isdigit() or len(str(v[key]))>15
               for key in ('supply','vat')):
            raise Invalid("확인한 금액을 다시 점검하세요.")
        yield (["세금계산서" if invoice else "영수증",STATUS[x['status']],v['business'],
                int(v['supply']),int(v['vat'])]+([v['buyer'],v['date']] if invoice else ['','']))

def cell(column,i,v):
    ref=chr(65+column)+str(i)
    if isinstance(v,int):
        return f'<c r="{ref}" s="2"><v>{v}</v></c>'
    return f'<c r="{ref}" s="{1 if i==1 else 0}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'

def build(items):
    lines=[HEAD,*entries(items)]
    if len(lines)==1:
        raise Invalid("원문 대조를 마치고 ‘우선 입력’으로 옮긴 자료가 없습니다.")
    rows=''.join(f'<row r="{i}" ht="24" customHeight="1">'+
                 ''.join(cell(j,i,v) for j,v in enumerate(row))+'</row>' for i,row in enumerate(lines,1))
    cols=''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i,w in
                 enumerate((17,17,32,21,20,31,18),1))
    stream=BytesIO()
    with ZipFile(stream,'w',ZIP_DEFLATED) as z:
        def add(name,text):
            z.writestr(name,'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+text)
        add('[Content_Types].xml',f'''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="{EXT}sheet.main+xml"/>
<Override PartName="/xl/styles.xml" ContentType="{EXT}styles+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{EXT}worksheet+xml"/></Types>''')
        add('_rels/.rels',f'<Relationships xmlns="{P}"><Relationship Id="rId1" Type="{R}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        add('xl/_rels/workbook.xml.rels',f'''<Relationships xmlns="{P}">
<Relationship Id="rId1" Type="{R}/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="{R}/styles" Target="styles.xml"/></Relationships>''')
        add('xl/workbook.xml',f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets><sheet name="확인한 증빙" sheetId="1" r:id="rId1"/></sheets></workbook>')
        add('xl/styles.xml',f'''<styleSheet xmlns="{S}">
<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="맑은 고딕"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF0B4D4D"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3"><xf xfId="0" numFmtId="49" fontId="0" fillId="0" borderId="0" applyNumberFormat="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf xfId="0" numFmtId="0" fontId="1" fillId="2" borderId="0" applyFill="1" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf xfId="0" numFmtId="3" fontId="0" fillId="0" borderId="0" applyNumberFormat="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>''')
        add('xl/worksheets/sheet1.xml',f'''<worksheet xmlns="{S}"><dimension ref="A1:G{len(lines)}"/>
<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>
<cols>{cols}</cols><sheetData>{rows}</sheetData><autoFilter ref="A1:G{len(lines)}"/></worksheet>''')
    return stream.getvalue()
