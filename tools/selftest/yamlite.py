"""Tiny reader for the subset of YAML used by NEW-STICK-SELFTEST.yaml:
top-level mappings, a list of mappings (`  - id: X`), scalar values
(plain, double-quoted with \\" and \\\\ escapes, single-quoted), flow lists like [A, B].
Falls back to PyYAML if installed."""
def _scalar(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        body = s[1:-1]
        out, i = [], 0
        while i < len(body):
            ch = body[i]
            if ch == "\\" and i + 1 < len(body):
                n = body[i + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(n, "\\" + n))
                i += 2
                continue
            out.append(ch); i += 1
        return "".join(out)
    if s == "": return ""
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1].replace("''", "'")
    if s.startswith("[") and s.endswith("]"):
        return [x.strip().strip("'\"") for x in s[1:-1].split(",") if x.strip()]
    return s

def _kv(text):
    key, sep, val = text.partition(":")
    if not sep:
        raise ValueError("bad line: " + text)
    return key.strip(), _scalar(val)

def safe_load(f):
    try:
        import yaml  # real PyYAML wins if present
        return yaml.safe_load(f)
    except ImportError:
        pass
    doc, cur_top, item = {}, None, None
    for raw in f.read().splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()
        if indent == 0:
            k, v = _kv(line)
            doc[k] = v if v != "" else {}
            cur_top = doc[k]; item = None
        elif line.startswith("- "):
            if not isinstance(cur_top, list):
                if isinstance(cur_top, dict) and not cur_top:
                    # top key was `checks:` -> convert to list
                    for key, val in doc.items():
                        if val is cur_top:
                            doc[key] = cur_top = []
            item = {}
            cur_top.append(item)
            k, v = _kv(line[2:])
            item[k] = v
        else:
            k, v = _kv(line)
            (item if item is not None else cur_top)[k] = v
    return doc
