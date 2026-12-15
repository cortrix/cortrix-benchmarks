"""UI-only translations; never input to retrieval or the business Agent."""
import json
import re
from pathlib import Path
from .data import connect,sha

HERE=Path(__file__).parent


def catalog():
    data=json.loads((HERE/'translations.json').read_text())
    approvals=json.loads((HERE/'translation-reviews.json').read_text())
    groups={g['group_id']:g for g in data['groups']}
    snapshots={}
    items=[]
    with connect() as db:
        for item in data['items']:
            record=item['record_key']
            if record not in snapshots:
                row=db.execute('SELECT raw_row_json,source_revision FROM project_snapshot WHERE record_key=?',(record,)).fetchone()
                if not row:continue
                snapshots[record]=(json.loads(row[0]),row[1])
            raw,revision=snapshots[record]
            if revision!=item['source_revision'] or raw.get(item['source_column'])!=item['source_en']:continue
            if sha(item['source_en'])!=item['source_sha256'] or sha(item['text_zh'])!=item['translation_sha256']:continue
            approval=approvals.get(item['group_id'],{})
            group=groups[item['group_id']]
            # An AI-assisted review has a distinct status; it is never a personal human receipt.
            bound=(approval.get('review_id')==data['review_id'] and approval.get('accepted') is True
                and approval.get('source_set_sha256')==group['source_set_sha256']
                and approval.get('translation_set_sha256')==group['translation_set_sha256'])
            human=bound and approval.get('review_method','human_receipt')=='human_receipt' and bool(
                re.fullmatch('[a-f0-9]{64}',approval.get('receipt_sha256','')))
            assisted=bound and approval.get('review_method')=='ai_assisted_review' and approval.get('reviewer')=='AI review assistant'
            status='human_verified' if human else 'ai_reviewed' if assisted else 'pending_human_review'
            label=('团队已人工核验的中文译文' if human else '经 AI 辅助复核的中文译文' if assisted
                else 'AI 辅助中文译文 · 待人工核验')
            items.append({**item,'review_status':status,'review_label_zh':label})
    return {'review_id':data['review_id'],'items':items,'use':'display_only'}
