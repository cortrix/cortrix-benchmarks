"""Mechanical answer metrics: list-price cost and the share of numbers, dates and ratings that occur in the source files."""
from __future__ import annotations

import re

INPUT_CNY_PER_MILLION = 2
OUTPUT_CNY_PER_MILLION = 8
# Dates (31/12/2028, 16/08/28), numbers with separators or decimals, and the delivery confidence ratings.
LITERAL = re.compile(r'\b\d{1,2}/\d{1,2}/\d{2,4}\b|(?<![\w.])\d[\d,]*\.?\d*%?(?![\w])|\b(?:GREEN|AMBER/GREEN|AMBER/RED|AMBER|RED)\b')


def list_price_micros(input_tokens: int, output_tokens: int) -> int:
    """Micro-CNY at list price: input (cache hits counted at full price) and output tokens. 2 and 8 CNY per million tokens."""
    return input_tokens * INPUT_CNY_PER_MILLION + output_tokens * OUTPUT_CNY_PER_MILLION


def literal_counts(answer: str, source_text: str) -> tuple[int, int]:
    """(distinct literals of the answer that occur verbatim in the source files, distinct literals of the answer)."""
    literals = {m.group(0).rstrip('.,') for m in LITERAL.finditer(answer)}
    literals = {x for x in literals if x}
    return sum(x in source_text for x in literals), len(literals)
