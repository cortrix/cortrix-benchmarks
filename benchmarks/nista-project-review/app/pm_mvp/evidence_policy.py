"""Recognize complete disclosure-withholding notices without rewriting sources."""
import re
import unicodedata
from .contracts import ReviewResult


def named_assessment_authorities(text):
    patterns={'IPA':r'\bIPA\b|\bInfrastructure Projects? Authority\b',
        'SRO':r'\bSRO\b|\bSenior Responsible Owner\b',
        'NISTA':r'\bNISTA\b|\bNational Infrastructure and Service Transformation Authority\b'}
    return [name for name,pattern in patterns.items() if re.search(pattern,text,re.I)]


def is_exemption_notice(text):
    normalized=''.join(char for char in text if unicodedata.category(char)!='Cf').strip()
    return bool(re.fullmatch(
        r'Exempt under Section \d+(?:\s*\([\dA-Za-z]+\))?'
        r'(?:\s*\(Commercial interests\)|\s*[-–—]\s*Commercial interests)?\.?',
        normalized,re.I))


def withheld_evidence_result(evidence):
    # This is a disclosed source-availability status, not a generated review finding.
    if not evidence or any(not is_exemption_notice(item['quote_en']) for item in evidence):
        raise ValueError('All retrieved excerpts must be complete withholding notices')
    references=list(dict.fromkeys(item['evidence_id'] for item in evidence))
    groups=[references[index:index+8] for index in range(0,len(references),8)]
    claims=[{'kind':'disclosed',
        'text_zh':('来源可用性检查：本次取得的叙述' if len(groups)==1 else
                   f'来源可用性检查（引用组 {index+1}/{len(groups)}）：本组叙述')+
                  '均为公开披露豁免说明，未提供可用于复检的具体内容。',
        'evidence_ids':group,'fact_refs':[]} for index,group in enumerate(groups)]
    result={'claims':claims,
        'unknowns':['本次检索材料不足，无法据此判断项目的具体交付条件或发现问题。'],
        'suggested_actions':['请提供经授权可披露的进度、成本与效益材料，再进行复检。']}
    ReviewResult.model_validate(result)
    return {**result,'evidence':evidence,'result_origin':'deterministic_source_availability_check'}
