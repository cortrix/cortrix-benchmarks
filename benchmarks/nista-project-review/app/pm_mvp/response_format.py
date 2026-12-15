"""One conservative syntax fixup; never creates fields, references or assertions."""
import json
import re


def original_task(messages):
    for message in messages:
        if message.get('role')!='user':continue
        content=message.get('content','')
        if not isinstance(content,(str,list)):return None
        text=content if isinstance(content,str) else '\n'.join(
            part.get('text','') for part in content if isinstance(part,dict) and part.get('type')=='text')
        match=re.search(r'\nTask: ([\s\S]{1,2000}?)\nAllowed snapshot keys:',text)
        return match.group(1) if match else None
    return None


def finish(parsed,fixup):
    # Null extension markers carry no assertion. Never discard non-null content
    # or supply a missing required field when correcting the output shape.
    if isinstance(parsed,dict):
        extras=set(parsed)-{'claims','unknowns','suggested_actions'}
        if extras and len(extras)<=5 and all(parsed[key] is None for key in extras):
            parsed={key:value for key,value in parsed.items() if key not in extras}
            fixup={'kind':'remove_null_root_extensions','removed_keys':sorted(extras),'syntax_fixup':fixup}
    return parsed,fixup


def parse_response(text):
    cleaned=text.strip()
    fence=False
    if cleaned.startswith('```json') and cleaned.endswith('```'):
        cleaned=cleaned[7:-3].strip();fence=True
    try:
        return finish(json.loads(cleaned),({'kind':'remove_json_fence'} if fence else None))
    except json.JSONDecodeError as original:
        # A completed root object may omit the final array bracket. Correct only
        # this single, unambiguous delimiter; never complete a truncated string.
        stack=[];quoted=False;escaped=False;closing_array=False
        for index,char in enumerate(cleaned):
            if quoted:
                if escaped:escaped=False
                elif char=='\\':escaped=True
                elif char=='"':quoted=False
                continue
            if char=='"':quoted=True
            elif char in '[{':stack.append(char)
            elif char in ']}':
                expected='[' if char==']' else '{'
                if not stack or stack[-1]!=expected:
                    closing_array=(char=='}' and index==len(cleaned)-1 and stack==['{','['] and cleaned[:index].rstrip().endswith('"'))
                    break
                stack.pop()
        if closing_array:
            candidate=cleaned[:-1]+']}'
            try:parsed=json.loads(candidate)
            except json.JSONDecodeError:pass
            else:return finish(parsed,{'kind':'close_final_array','position':len(cleaned)-1,'fence_removed':fence})
        output=[];inside=False;escaped=False;positions=[]
        for index,char in enumerate(cleaned):
            if not inside:
                output.append(char)
                if char=='"':inside=True
                continue
            if escaped:
                output.append(char);escaped=False;continue
            if char=='\\':
                output.append(char);escaped=True;continue
            if char=='"':
                following=cleaned[index+1:].lstrip()
                if following and following[0] not in ',:]}':
                    output.append('\\"');positions.append(index)
                    continue
                inside=False
            output.append(char)
        if not positions:raise original
        try:parsed=json.loads(''.join(output))
        except json.JSONDecodeError:raise original
        return finish(parsed,{'kind':'escape_embedded_quotes','positions':positions,'fence_removed':fence})
