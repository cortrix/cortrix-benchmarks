"""Read-only lexical baselines over the exact persisted Core child chunks."""
import json
import re
import sqlite3
import time
from pathlib import Path
from .data import DATA,connect,dumps,sha
from .data import NARRATIVES
from .relation_policy import coverage_groups

MODES={'core','vector','strong_rag','fulltext','keyword'}
STOPWORDS=set('a an the is are was were be been being to of in on at by for from with and or as it its this that these those what which how why when where who do does did have has had can could would should will all any each both than then into through about across'.split())


def freeze():
    target=DATA/'baseline-chunks.sqlite'
    if target.exists():raise RuntimeError('Baseline corpus is already built')
    output=sqlite3.connect(target)
    output.executescript('''CREATE TABLE chunks(child_id TEXT PRIMARY KEY,record_key TEXT,namespace TEXT,doc_id TEXT,content TEXT,metadata_json TEXT,content_sha256 TEXT);
      CREATE VIRTUAL TABLE lexical USING fts5(content,content='chunks',content_rowid='rowid',tokenize='porter unicode61');''')
    with connect() as db:records=list(db.execute("SELECT p.*,i.document_id FROM project_snapshot p JOIN ingest i USING(record_key) WHERE i.state='completed'"))
    manifest=[]
    for record in records:
        path=DATA/'core/units'/('unit-'+record['namespace'])/'store.db'
        source=sqlite3.connect(f'file:{path}?mode=ro',uri=True);source.row_factory=sqlite3.Row
        rows=list(source.execute("SELECT child_id,content_text FROM blocks WHERE doc_id=? AND child_id IS NOT NULL AND child_id<>'' AND content_text IS NOT NULL ORDER BY chunk_index",(record['document_id'],)))
        source.close()
        for row in rows:
            metadata={'doc_id':record['document_id'],'record_key':record['record_key'],'source_revision':record['source_revision']}
            output.execute('INSERT INTO chunks VALUES (?,?,?,?,?,?,?)',(row['child_id'],record['record_key'],record['namespace'],record['document_id'],row['content_text'],dumps(metadata),sha(row['content_text'])))
            manifest.append([row['child_id'],record['record_key'],sha(row['content_text'])])
    output.execute("INSERT INTO lexical(lexical) VALUES ('rebuild')")
    output.commit();output.close()
    evidence={'documents':len(records),'chunks':len(manifest),'chunk_manifest_sha256':sha(dumps(sorted(manifest))),
        'database_sha256':sha(target.read_bytes()),'source':'Pinned Core persisted child chunks, copied read-only; no regenerated chunks or gold answers',
        'fulltext':'SQLite FTS5 porter unicode61 OR query, BM25 ordering, exact project scope',
        'keyword':'Case-insensitive whole-word OR matching, distinct query-term count ranking, exact project scope',
        'stopwords':sorted(STOPWORDS),'top_k_per_year':5,'frozen_at':time.time()}
    (DATA.parent/'evidence/baseline-corpus.json').write_text(dumps(evidence))
    print(dumps(evidence))


def retain_source_lists(fact, ranked, candidates, top_k):
    """Keep literal list companions inside the existing result budget, never as hidden context."""
    record = fact['record_key']
    by_id = {row['child_id']: row for row in candidates}
    evidence = [{'evidence_id': row['child_id'], 'record_key': record,
                 'source_column': column, 'quote_en': row['content']}
                for row in candidates for column in NARRATIVES]
    groups = coverage_groups({record: fact}, evidence)
    selected, seen, expansions = [], set(), []
    rank = {row['child_id']: index for index, row in enumerate(ranked)}
    for seed in ranked:
        seed_id = seed['child_id']
        if seed_id in seen:
            continue
        bundle = [seed_id]
        matched = []
        for group in groups:
            if not any(seed_id in item['evidence_ids'] for item in group['items']):
                continue
            # A companion must contain the exact item in an actual persisted child chunk.
            if any(not item['evidence_ids'] for item in group['items']):
                continue
            for item in group['items']:
                if not (seen | set(bundle)).intersection(item['evidence_ids']):
                    ref = min(item['evidence_ids'], key=lambda key: (rank.get(key, len(rank)), key))
                    bundle.append(ref)
            matched.append(group['group_id'])
        fits = len(selected) + len(bundle) <= top_k
        chosen = bundle if fits else [seed_id]
        for ref in chosen:
            if ref not in seen and len(selected) < top_k:
                selected.append(by_id[ref])
                seen.add(ref)
        if matched:
            expansions.append({'seed_child_id': seed_id, 'group_ids': matched,
                               'selected_child_ids': chosen, 'complete_within_top_k': fits})
        if len(selected) == top_k:
            break
    return selected, expansions


def retrieve(fact,query,top_k,mode):
    terms=sorted({word.lower() for word in re.findall(r'[A-Za-z0-9]+',query) if word.lower() not in STOPWORDS})
    with sqlite3.connect(f'file:{DATA}/baseline-chunks.sqlite?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        candidates=list(db.execute('SELECT * FROM chunks WHERE record_key=?',(fact['record_key'],)))
        if not terms:ranked=[]
        elif mode=='fulltext':
            expression=' OR '.join('"'+word+'"' for word in terms)
            ranked=list(db.execute('''SELECT c.*,bm25(lexical) AS rank FROM lexical JOIN chunks c ON c.rowid=lexical.rowid
              WHERE lexical MATCH ? AND record_key=? ORDER BY rank,child_id''',(expression,fact['record_key'])))
        elif mode=='keyword':
            scored=[(len(set(re.findall(r'[a-z0-9]+',r['content'].lower())) & set(terms)),r) for r in candidates]
            ranked=[r for score,r in sorted(scored,key=lambda pair:(-pair[0],pair[1]['child_id'])) if score>0]
        else:raise ValueError('Unknown lexical baseline')
        rows,groups=retain_source_lists(fact,ranked,candidates,top_k)
    return {'meta':{'coverage_ratio':1,'namespaces_failed':[],'warnings':[],
                   'retrieval_context_policy':'literal_source_lists_within_top_k',
                   'base_ranked_child_ids':[row['child_id'] for row in ranked[:top_k]],
                   'list_groups':groups},'results':[
        {'child_id':row['child_id'],'namespace':row['namespace'],'evidence_kind':'chunk','content':row['content'],
         'metadata':json.loads(row['metadata_json']),'score':None} for row in rows]}


if __name__=='__main__':freeze()
