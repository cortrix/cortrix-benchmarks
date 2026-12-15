"""Preserve disclosed GBP magnitudes and units without inferred conversions."""
import re
from decimal import Decimal

NUMBER=r'[+-]?\d[\d,]*(?:\.\d+)?'
UNIT=r'百万|千万|亿|万|千|billion|million|thousand|bn|[mkb]'
PREFIX=re.compile(r'(?:£|GBP\s*)\s*('+NUMBER+r')(?:\s*('+UNIT+r')(?![A-Za-z]))?',re.I)
SUFFIX=re.compile(r'('+NUMBER+r')\s*[（(]?\s*('+UNIT+r')?\s*(?:英镑|GBP|pounds)\s*[）)]?',re.I)
POST_CURRENCY=re.compile(r'('+NUMBER+r')\s*[（(]?\s*(?:英镑|GBP|pounds)\s*[（(]?\s*('+UNIT+r')\s*[）)]?',re.I)
SCALES={'':1,'k':1000,'thousand':1000,'千':1000,'万':10000,'m':1000000,'million':1000000,
    '百万':1000000,'千万':10000000,'亿':100000000,'bn':1000000000,'b':1000000000,'billion':1000000000}


def literal_money_annotations(text):
    """Describe explicit GBP notation without guessing the author's intended scale."""
    result=[]
    for match in PREFIX.finditer(text):
        suffix=match.group(2) or ''
        result.append({'literal':match.group(0).strip(),'currency':'GBP',
            'number':match.group(1),'explicit_scale_suffix':suffix or None,
            'literal_multiplier':SCALES[suffix.lower()],
            'price_basis':'not_determined_by_currency_or_suffix',
            'interpretation':'Literal notation only; no missing multiplier or comparability is inferred.'})
    return result


def amount_tokens(text):
    result=[]
    for pattern in (PREFIX,SUFFIX,POST_CURRENCY):
        for match in pattern.finditer(text):
            number=Decimal(match.group(1).replace(',',''))
            scale=SCALES[(match.group(2) or '').lower()]
            result.append((number,scale))
    return result


def source_amounts(excerpts,facts):
    amounts=set()
    for text in excerpts:amounts.update(amount_tokens(text))
    for column,value in facts.items():
        if '£m' not in column:continue
        raw=value.strip().replace(',','')
        if re.fullmatch(r'[+-]?\d+(?:\.\d+)?',raw):amounts.add((Decimal(raw),1000000))
    return amounts


def validate_money(text,excerpts,facts):
    allowed=source_amounts(excerpts,facts)
    # Preserve the source's magnitude and unit independently. Even a numerically
    # equivalent conversion is disallowed, avoiding inferred source units.
    if any(amount not in allowed for amount in amount_tokens(text)):
        raise ValueError('Monetary amount or unit is not supported by cited sources')
