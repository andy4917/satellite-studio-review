"""Generate a test workbook on demand. No project data or templates are copied."""
from pathlib import Path
from datetime import date,timedelta
from .settlement_data import (_write_sheets,_worksheet,REGISTRY_HEADERS,
                              RECORD_HEADERS,INPUT_SIGN_KEY)


def write_survey_fixture(destination):
    start=date(2020,1,1)
    registry=[REGISTRY_HEADERS]
    sheets=[]
    for i in range(120):
        key=f"TEST-{i:03}"
        x,y=(None,None) if i>=115 else (128+(i%12)*.001,36+(i//12)*.001)
        registry.append((key,key,"Simulation",x,y,str(start),"Synthetic"))
        records=[RECORD_HEADERS]
        for j in range(48):
            records.append((str(start+timedelta(days=30*j)),-round(j*(1.+(i%12)/10.),3),"Synthetic"))
        sheets.append((key,_worksheet(records,dates=(0,),widths=(16,22,35))))
    return _write_sheets(Path(destination),[("항목","내용"),(INPUT_SIGN_KEY,"up")],registry,sheets)
