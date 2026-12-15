"""Lossless annual snapshots and deterministic evidence documents."""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATA = Path(os.environ.get('PM_DATA_DIR', 'pm-data')).resolve()
SOURCES = {
    '2024-25': {'sha256':'cac14ed4e6a90a81486bdc24295ea40996e7fd6fcd3834e3ffad8a2685f8c8b3',
        'url':'https://assets.publishing.service.gov.uk/media/6895fbb63080e72710b2e2ef/nista_annual_report_data_2425.csv',
        'snapshot_date':'2025-03-31','count':213,'id_column':'GMPP ID'},
    '2025-26': {'sha256':'434e3667308157be0539f4ce85f208e7b69af373a2638df457f40c1197d8524e',
        'url':'https://assets.publishing.service.gov.uk/media/6a4fb28da6586e258d371bfd/NISTA_Major_Projects_Annual_Report_2025-2026_Data.csv',
        'snapshot_date':'2026-03-31','count':189,'id_column':'Major Projects ID'},
}
NARRATIVES = ['Project Description','Departmental Commentary on Delivery Confidence Assessment Rating',
              'Schedule Narrative','In Year Variance Narrative','Costs Narrative','Benefits Narrative']


def sha(value):
    return hashlib.sha256(value if isinstance(value,bytes) else value.encode()).hexdigest()


def dumps(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def connect():
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA.parent/'evidence').mkdir(exist_ok=True)
    db=sqlite3.connect(DATA/'app.sqlite',timeout=20)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=ON')
    return db


def migrate():
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS project_snapshot (
          record_key TEXT PRIMARY KEY, project_key TEXT NOT NULL, external_id TEXT,
          report_year TEXT NOT NULL, source_revision TEXT NOT NULL, record_ordinal INTEGER NOT NULL,
          project_name TEXT NOT NULL, department TEXT NOT NULL, category TEXT NOT NULL,
          ipa_rating TEXT NOT NULL, sro_rating TEXT NOT NULL, snapshot_date TEXT NOT NULL,
          start_raw TEXT, end_raw TEXT, start_iso TEXT, end_iso TEXT, date_status_json TEXT,
          raw_row_json TEXT NOT NULL, namespace TEXT NOT NULL, document_sha256 TEXT NOT NULL,
          document_path TEXT NOT NULL, source_url TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS narrative_fields (
          record_key TEXT NOT NULL REFERENCES project_snapshot, source_column TEXT NOT NULL,
          verbatim_text TEXT NOT NULL, text_sha256 TEXT NOT NULL,
          PRIMARY KEY(record_key,source_column));
        CREATE TABLE IF NOT EXISTS financial_values (
          record_key TEXT NOT NULL REFERENCES project_snapshot, source_column TEXT NOT NULL,
          raw_value TEXT NOT NULL, decimal_text TEXT, value_status TEXT NOT NULL,
          unit TEXT NOT NULL, price_basis TEXT NOT NULL, basis_source TEXT NOT NULL,
          PRIMARY KEY(record_key,source_column));
        CREATE TABLE IF NOT EXISTS project_links (
          from_record TEXT NOT NULL, to_record TEXT NOT NULL, method TEXT NOT NULL,
          status TEXT NOT NULL, evidence TEXT NOT NULL, PRIMARY KEY(from_record,to_record));
        CREATE TABLE IF NOT EXISTS dataset_sets (
          dataset_set_id TEXT PRIMARY KEY, revisions_json TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS ingest (
          record_key TEXT PRIMARY KEY REFERENCES project_snapshot, document_sha256 TEXT NOT NULL,
          task_id TEXT, document_id TEXT, state TEXT NOT NULL, last_error TEXT);
        ''')
        # A percentage is dimensionless; a missing currency price year is not a defect in it.
        db.execute("UPDATE financial_values SET price_basis='not_applicable' WHERE unit='percent' AND price_basis='unspecified'")


def date_value(raw):
    if not raw.strip():
        return None,'missing'
    try:
        return datetime.strptime(raw.strip(),'%d/%m/%Y').date().isoformat(),'parsed'
    except ValueError:
        return None,'unparsed'


def financial(raw):
    if not raw.strip():
        return None,'missing'
    try:
        number=Decimal(raw.strip().replace(',',''))
        if not number.is_finite():
            return None,'non_numeric'
        return str(number),'numeric'
    except InvalidOperation:
        return None,'non_numeric'


def source_rows(report_year=None):
    for year, source in SOURCES.items():
        if report_year is not None and year!=report_year:continue
        path=DATA/f'nista-{year}.csv'
        if sha(path.read_bytes())!=source['sha256']:
            raise ValueError('Source revision mismatch: '+year)
        with path.open(encoding='utf-8-sig',newline='') as file:
            rows=list(csv.DictReader(file))
        if len(rows)!=source['count'] or any(len(row)!=21 or None in row for row in rows):
            raise ValueError('Invalid CSV shape: '+year)
        for ordinal,row in enumerate(rows,1):
            yield year,source,ordinal,row


def record_identity(year,source,ordinal,row):
    external=row[source['id_column']].strip()
    project=external or f"missing:{source['sha256']}:{ordinal}"
    record=f"{year}-{sha(project)[:16]}-{source['sha256'][:12]}"
    return external,project,record


def document(record,project,year,source,ordinal,row):
    header=[f"# {row['Project Name']}",f'Record key: {record}',f'Project ID: {project}',
        f"Department: {row['Department']}",f'Report year: {year}',
        f"Snapshot date: {source['snapshot_date']}",
        f"IPA rating: {row['IPA Delivery Confidence Assessment']}",
        f"SRO rating: {row['SRO Delivery Confidence Assessment']}",
        f"Source URL: {source['url']}",f"Source SHA256: {source['sha256']}",f'Record ordinal: {ordinal}']
    return '\n'.join(header)+'\n\n'+'\n\n'.join('## '+col+'\n\n'+row[col] for col in NARRATIVES)+'\n'


def normalize(sample=False,report_year=None):
    if report_year is not None and report_year not in SOURCES:raise ValueError('Unknown report year')
    migrate()
    folder=DATA/'documents'
    folder.mkdir(exist_ok=True)
    counts={}
    for year,source in SOURCES.items():
        if report_year is not None and year!=report_year:continue
        selected=list(source_rows(year))
        with connect() as db:
            for _,_,ordinal,row in selected:
                external,project,record=record_identity(year,source,ordinal,row)
                if sample and not (external=='MOJ_0050_2122-Q3' or (external=='MOJ_0060_2122-Q3' and year=='2025-26')):
                    continue
                text=document(record,project,year,source,ordinal,row)
                path=folder/(record+'.md')
                path.write_text(text,encoding='utf-8')
                start,ss=date_value(row['Start Date']);end,es=date_value(row['End Date'])
                values=(record,project,external or None,year,source['sha256'],ordinal,row['Project Name'],
                    row['Department'],row['Annual Report Category'],row['IPA Delivery Confidence Assessment'],
                    row['SRO Delivery Confidence Assessment'],source['snapshot_date'],row['Start Date'],row['End Date'],
                    start,end,dumps({'start':ss,'end':es}),dumps(row),f"pm_gmpp_{year.replace('-','_')}_{source['sha256'][:8]}",
                    sha(text),str(path),source['url'])
                existing=db.execute('SELECT raw_row_json,document_sha256 FROM project_snapshot WHERE record_key=?',(record,)).fetchone()
                if existing and (existing['raw_row_json']!=dumps(row) or existing['document_sha256']!=sha(text)):
                    raise ValueError('Immutable source snapshot conflict')
                db.execute('INSERT OR IGNORE INTO project_snapshot VALUES ('+','.join('?'*len(values))+')',values)
                for col in NARRATIVES:
                    db.execute('INSERT OR IGNORE INTO narrative_fields VALUES (?,?,?,?)',(record,col,row[col],sha(row[col])))
                for col,raw in row.items():
                    if '£m' in col or col=='Financial Year Variance (%)':
                        number,status=financial(raw)
                        basis=('not_applicable' if col=='Financial Year Variance (%)' else
                            '2024/25 real prices' if '2024/25 Real Prices' in col else 'unspecified')
                        db.execute('INSERT OR IGNORE INTO financial_values VALUES (?,?,?,?,?,?,?,?)',
                            (record,col,raw,number,status,'GBP million' if '£m' in col else 'percent',basis,col))
                counts[year]=counts.get(year,0)+1
    with connect() as db:
        db.execute('''INSERT OR IGNORE INTO project_links
          SELECT a.record_key,b.record_key,'exact_nonempty_id','confirmed',a.external_id
          FROM project_snapshot a JOIN project_snapshot b ON a.external_id=b.external_id
          WHERE a.external_id IS NOT NULL AND a.report_year<>b.report_year''')
        revisions={year:source['sha256'] for year,source in SOURCES.items()}
        bundle=sha(dumps(revisions))
        db.execute('INSERT OR IGNORE INTO dataset_sets VALUES (?,?,0)',(bundle,dumps(revisions)))
    (DATA/'source-manifest.json').write_text(dumps(SOURCES))
    report={'sample':sample,'counts':counts,'dataset_set_id':bundle,'published':False}
    (DATA/'normalize-report.json').write_text(dumps(report))
    return report


def snapshot(record):
    with connect() as db:
        row=db.execute('SELECT * FROM project_snapshot WHERE record_key=?',(record,)).fetchone()
        if row is None:
            raise KeyError('Unknown snapshot')
        result=dict(row)
        result['raw_fields']=json.loads(result.pop('raw_row_json'))
        result['financial_values']=[dict(v) for v in db.execute('SELECT * FROM financial_values WHERE record_key=?',(record,))]
        result['linked_record_keys']=[r[0] for r in db.execute('SELECT to_record FROM project_links WHERE from_record=?',(record,))]
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--sample',action='store_true')
    print(dumps(normalize(parser.parse_args().sample)))
