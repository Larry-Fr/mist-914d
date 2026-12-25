"""Optional observation checks and read-only reconciliation of labelled tables."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import math
import re


def check_membership(eligible, used, *, label="analysis"):
    """Compare two iterables at the same grain, including repeated/composite keys."""
    def key(x):
        if isinstance(x, (tuple, list)) and x:
            return tuple(map(key, x))
        if isinstance(x, str) and x.strip():
            return x
        if type(x) is int or (type(x) is float and math.isfinite(x)):
            return x
        raise ValueError(f"stage 3 {label}: need nonempty, finite observation keys")

    if any(isinstance(x, (str, bytes)) for x in (eligible, used)):
        raise ValueError("pass a sequence of IDs, not one string")
    expected, actual = (Counter(map(key, rows)) for rows in (eligible, used))
    if expected != actual:
        missing, extra = expected - actual, actual - expected
        raise ValueError(f"stage 3 {label}: missing {missing.total()} {list(missing)[:3]}, "
                         f"extra {extra.total()} {list(extra)[:3]}. Check filters and join keys.")
    return {"n": actual.total(), "distinct": len(actual)}


ALIASES = {"mean":"mean", "均值":"mean", "平均值":"mean", "value":"value", "数值":"value",
           "n":"n", "样本量":"n", "p":"p", "p_value":"p", "p_adj":"p_adj",
           "unit":"unit", "单位":"unit", "endpoint":"endpoint", "指标":"endpoint",
           "group":"group", "组别":"group", "组":"group", "分组":"group", "median":"median",
           "中位数":"median", "sample sd":"sd", "样本标准差":"sd"}


def _tables(text):
    """Conservative Markdown subset. Guessing units or table identity can invent failures."""
    def split(line):
        return [cell.strip().strip("*").strip() for cell in line.strip().strip("|").split("|")]
    lines = text.splitlines()
    for i, sep in enumerate(lines[1:], 1):
        if "|" not in sep or not all(re.fullmatch(r":?-+:?", s) for s in split(sep)):
            continue
        fields, units = [], {}
        header = split(lines[i-1])
        if len(header) != len(split(sep)):
            continue
        for j, cell in enumerate(header):
            name, unit = re.fullmatch(r"(.*?)(?:\s*[(（]([^()（）]*)[)）])?", cell).groups()
            field = ALIASES.get(name.strip().lower(), f"_{j}")
            fields.append(field)
            if unit:
                units[field] = unit.strip()
        if "group" not in fields and fields[0].startswith("_"):
            fields[0] = "label"
        if not ({"group","label"} & set(fields) and {"mean","value","median","p","p_adj"} & set(fields)):
            continue
        rows = []
        for line in lines[i+1:]:
            if "|" not in line or re.fullmatch(r"[\s|:-]+", line):
                break
            cells = split(line)
            if len(cells) != len(fields):
                break
            rows.append(dict(zip(fields, cells)))
        if rows:
            yield rows, units, len(fields) == len(set(fields))


def _match(text, expected, field, unit, display):
    """Return True, False, or None for uncertain semantic mappings."""
    if type(expected) not in (int, float) or (type(expected) is float and not math.isfinite(expected)):
        return None
    text = text.replace("−", "-").strip()
    prob = field in {"p", "p_adj"}
    goal = Decimal(str(expected))
    if field not in {"n","p","p_adj"}:
        if text.endswith("%"):
            if display and display != "%":
                return None
            display, text = "%", text[:-1].strip()
        if display == "%" and unit == "fraction":
            goal *= 100
        elif display and unit and display != unit:
            return None
        elif display == "%" and not unit:
            return None
    op = text[0] if text and text[0] in "<>" else ""
    if op and not prob:
        return None
    raw = text[1:].strip() if op else text
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", raw):
        return None
    try:
        shown = Decimal(raw)
        if op:
            return goal < shown if op == "<" else goal > shown
        if field == "n" or (prob and shown == 0):
            return goal == shown
        exponent = shown.as_tuple().exponent
        if not -320 <= exponent <= 308:
            return None
        return abs(goal - shown) <= Decimal("0.5").scaleb(exponent)
    except InvalidOperation:
        return None


def check_report(text, result):
    """Return contradictions and review notes. Restrict hard failures to complete keys."""
    raw = result.get("groups") or result.get("group_stats")
    if isinstance(raw, dict):
        if any(str(v.get("group", k)) != str(k) for k, v in raw.items() if isinstance(v, dict)):
            return [], ["verify conflicting group keys in results"]
        records = [dict(v, group=k) for k, v in raw.items() if isinstance(v, dict)]
    elif isinstance(raw, list):
        records = [v for v in raw if isinstance(v, dict) and "group" in v]
    else:
        return [], []
    if not records:
        return [], []
    tables = list(_tables(text))
    if not tables:
        return [], []
    review = ["verify table identity, group/endpoint labels and units manually"]
    if len(tables) != 1:
        return [], review
    rows, units, unique = tables[0]
    def identity(row):
        key = str(row.get("group", row.get("label", "")))
        return str(row["endpoint"]) + "/" + key if "endpoint" in row else key
    lookup = {identity(v): v for v in records}
    if not unique or len(lookup) != len(records) or len(records) != len(raw):
        return [], review
    keys = []
    for row in rows:
        label = identity(row)
        keys.append(label if label in lookup else label.partition(" (")[0])
    if Counter(keys) != Counter(lookup.keys()):
        return [], review
    errors, notes, uncertain = [], [], False
    for row, name in zip(rows, keys):
        ref = lookup[name]
        for field in ("n", "mean", "sd", "median", "value", "p", "p_adj"):
            source = "p_value" if field == "p" and field not in ref else field
            if field not in row or source not in ref:
                continue
            unit = ref.get("unit") or result.get("value_unit") or result.get("unit")
            display = row.get("unit") or units.get(field)
            if field in units and display != units[field]:
                uncertain = True
                continue
            ok = _match(row[field], ref[source], field, unit, display)
            if ok is None:
                uncertain = True
                if display == "%" or row[field].endswith("%"):
                    # Even if units are unspecified, a mix-up may fit neither scale.
                    if all(_match(row[field], ref[source], field, u, display) is False
                           for u in ("fraction", "%")):
                        notes.append(f"verify stage 5 {name} {field}: check percentage scale or group")
            elif not ok:
                message = f"stage 5 {name} {field}: report {row[field]!r}, result {ref[source]!r}"
                if "label" in row or name != identity(row):
                    notes.append("verify " + message)
                else:
                    errors.append(message)
    return errors, notes + (review if uncertain else [])
