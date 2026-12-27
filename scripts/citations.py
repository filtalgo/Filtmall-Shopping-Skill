"""出处：补上原文网址，编号连续，正文角标和清单一一对应。只整理数据，不联网。"""
import re

REF = re.compile(r'\s*\[(\d{1,2})\]')
SOURCE_LINE = re.compile(r'^\s*(?:[-*]\s+)?\[?(\d{1,2})[\].、:：]\s*\[([^\]]+)\]\((https://[^\s)]+)\)', re.M)


def pairs(text):
    """相邻两个字一组，用来比两句话像不像。"""
    clean = re.sub(r'[\W_]+', '', str(text or '').lower())
    return {clean[at:at + 2] for at in range(len(clean) - 1)}


def alike(one, other):
    """两句话重合多少，按短的那句算，0 到 1。"""
    a, b = pairs(one), pairs(other)
    return len(a & b) / min(len(a), len(b)) if a and b else 0


def same_code(one, other):
    """标题里有同一个证号或备案号。"""
    return bool(set(re.findall(r'[A-Z]{0,4}\d{8,}', one or '')) & set(re.findall(r'[A-Z]{0,4}\d{8,}', other or '')))


def covered(text, shown):
    """text 有多少已经在 shown 里说过，0 到 1。"""
    a = pairs(text)
    return len(a & pairs(shown)) / len(a) if a else 1


def fill_urls(model, answer):
    """卡片数据里的出处常常没带网址，正文末尾的“参考资料”里却有。编号相同、标题也像，才认作同一条。"""
    listed = {int(number): (title, url) for number, title, url in SOURCE_LINE.findall(answer or '')}
    rows = model.get('citations') if isinstance(model, dict) else None
    if not listed or not isinstance(rows, list):
        return model
    out = []
    for at, row in enumerate(rows, 1):
        if isinstance(row, dict) and not row.get('url'):
            title, url = listed.get(row.get('index') or at, ('', ''))
            if alike(title, row.get('title')) >= 0.35 or same_code(title, row.get('title')):
                row = {**row, 'url': url}
        out.append(row)
    return {**model, 'citations': out}


def _walk(value, change, skip=('citations', 'url', 'thumbnail')):
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [_walk(one, change, skip) for one in value]
    if isinstance(value, dict):
        return {key: one if key in skip else _walk(one, change, skip) for key, one in value.items()}
    return value


def align(model, normalize):
    """重排编号：正文没引用的出处不列，正文引用了但没有这条出处的角标去掉，剩下的从 1 连续排。

    normalize 是 cards._normalize_citations。返回（改好编号的 model，出处清单）。
    """
    rows = {}
    for row in normalize(model.get('citations')):
        rows.setdefault(row['index'], row)
    used = set()
    _walk(model, lambda text: used.update(int(n) for n in REF.findall(text)) or text)
    keep = sorted(set(rows) & used) or ([] if used else sorted(rows))
    order = {old: new for new, old in enumerate(keep, 1)}
    fixed = _walk(model, lambda text: REF.sub(lambda found: '[%d]' % order[int(found.group(1))] if int(found.group(1)) in order else '', text))
    return fixed, [{**rows[old], 'index': order[old]} for old in keep]
