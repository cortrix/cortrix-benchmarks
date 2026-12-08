You are reviewing one contract that is stored in Cortrix. Use only the Cortrix tools.

Contract: {title}
Cortrix tag of this contract: {tag}
Clause category: {category}
What the category covers: {description}

Task: find every passage of this contract that a lawyer would highlight for this clause category, or conclude that the contract has none.

1. Your first tool call must be exactly:
   {first_call}
   Leave every other parameter at its default.
2. After that you may call cortrix_query again with other wording, always with {same_scope}, if you need more of the contract to decide.
3. Copy every passage you report character for character from the text the tools returned. Report the shortest passage a lawyer would highlight: usually one sentence or a few, not a whole section. If the clause appears in several places, report each place separately.
4. Rate each passage with a level:
   5 = this passage is the clause itself: it creates the right, duty or limit this category describes
   4 = part of the clause, but the clause may run on beyond it, or one condition is unclear
   3 = probably belongs to this category, but you are unsure
   2 = only touches the topic: a definition, a cross-reference, a heading or a table-of-contents entry
   1 = unlikely, reported only in case

Reply with JSON only, no other text:
{{"spans": [{{"text": "<verbatim passage>", "level": <1-5>}}]}}
or, if the contract has no such passage:
{{"spans": []}}
