"""Immutable draft evidence, validated against the draft's own saved facts."""
import json
from .data import dumps,sha,NARRATIVES


class EvidenceMismatch(ValueError):
    pass


def setup(db):
    if 'evidence_manifest_sha256' not in {r[1] for r in db.execute('PRAGMA table_info(drafts)')}:
        db.execute('ALTER TABLE drafts ADD COLUMN evidence_manifest_sha256 TEXT')
    db.execute('''CREATE TABLE IF NOT EXISTS draft_evidence (
      draft_id TEXT NOT NULL REFERENCES drafts(draft_id), evidence_id TEXT NOT NULL,
      ordinal INTEGER NOT NULL CHECK(ordinal>=0), record_key TEXT NOT NULL,
      source_column TEXT NOT NULL, source_revision TEXT NOT NULL,
      quote_en TEXT NOT NULL, quote_sha256 TEXT NOT NULL, payload_json TEXT NOT NULL,
      PRIMARY KEY(draft_id,evidence_id), UNIQUE(draft_id,ordinal))''')


def validate(items,revisions,facts):
    if not isinstance(items,list):raise EvidenceMismatch('Invalid evidence collection')
    seen=set()
    for item in items:
        if not isinstance(item,dict):raise EvidenceMismatch('Invalid evidence item')
        record=item.get('record_key');column=item.get('source_column');quote=item.get('quote_en')
        identifier=item.get('evidence_id')
        if not all(isinstance(v,str) and v for v in (record,column,quote,identifier)):
            raise EvidenceMismatch('Missing evidence identity')
        if identifier in seen or record not in revisions or record not in facts:
            raise EvidenceMismatch('Evidence is duplicate or outside the saved scope')
        seen.add(identifier)
        fact=facts[record]
        if column not in NARRATIVES or not isinstance(fact,dict) or not isinstance(fact.get('raw_fields'),dict):
            raise EvidenceMismatch('Invalid saved source column')
        raw=fact.get('raw_fields',{}).get(column)
        if not isinstance(raw,str) or quote not in raw or sha(quote)!=item.get('quote_sha256'):
            raise EvidenceMismatch('Evidence quote does not match saved facts')
        if (item.get('source_revision')!=revisions[record] or fact.get('source_revision')!=revisions[record]
            or item.get('report_year')!=fact.get('report_year') or item.get('source_url')!=fact.get('source_url')
            or item.get('record_ordinal')!=fact.get('record_ordinal')
            or item.get('evidence_kind')!='chunk' or identifier!=sha(dumps([record,column,quote]))[:32]):
            raise EvidenceMismatch('Evidence provenance does not match the saved revision')


def freeze(db,draft,items,revisions,facts):
    validate(items,revisions,facts)
    for ordinal,item in enumerate(items):
        db.execute('INSERT INTO draft_evidence VALUES (?,?,?,?,?,?,?,?,?)',
            (draft,item['evidence_id'],ordinal,item['record_key'],item['source_column'],item['source_revision'],
             item['quote_en'],item['quote_sha256'],dumps(item)))
    manifest=sha(dumps(items))
    db.execute('UPDATE drafts SET evidence_manifest_sha256=? WHERE draft_id=?',(manifest,draft))
    return manifest


def _read(db,row):
    embedded=json.loads(row['evidence_json'])
    manifest=row['evidence_manifest_sha256']
    if manifest is None:
        # Existing saved drafts retain their original representation, without backfill.
        return embedded,'embedded'
    rows=list(db.execute('SELECT * FROM draft_evidence WHERE draft_id=? ORDER BY ordinal',(row['draft_id'],)))
    items=[]
    for ordinal,saved in enumerate(rows):
        item=json.loads(saved['payload_json'])
        if saved['ordinal']!=ordinal or any(saved[key]!=item.get(key) for key in
            ('evidence_id','record_key','source_column','source_revision','quote_en','quote_sha256')):
            raise EvidenceMismatch('Saved evidence columns disagree')
        items.append(item)
    content=json.loads(row['content_json'])
    from .structural import validate_saved
    validate_saved(content['review_result'],content.get('fact_snapshots',{}))
    if manifest!=sha(dumps(items)) or manifest!=sha(dumps(embedded)) or manifest!=sha(dumps(content['review_result']['evidence'])):
        raise EvidenceMismatch('Saved evidence manifest mismatch')
    validate(items,json.loads(row['source_revisions']),content.get('fact_snapshots',{}))
    return items,'normalized'


def read(db,row):
    try:return _read(db,row)
    except (ValueError,KeyError,TypeError,AttributeError) as exc:
        raise EvidenceMismatch('Saved evidence integrity check failed') from None
