"""RAG local (BM25) sobre la base MUN Quito: conferencias, comités, temas, ediciones y escuela."""
import json
import math
import os
import re
import unicodedata

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.environ.get(
    "PP_MUN_KB",
    os.path.join(BASE, "data", "mun_quito.json"),
)

_STOP = set(
    "de la el los las un una unos unas y o u en del al por para con sin que se su sus "
    "al como mas menos es son fue ser esta este esto ese esa eso lo le les ni si no "
    "the of and to in for on a an is are be this that with as at by from".split()
)

_DOCS = None
_HEADER = ""


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower()


def _tokens(s):
    out = []
    for t in re.findall(r"[a-z0-9]+", _norm(s)):
        if len(t) > 2 and t not in _STOP:
            out.append(t)
    return out


def _entries(data):
    for key, typ in (
        ("school", "escuela"),
        ("conferences", "conferencia"),
        ("committees", "comité"),
        ("topics", "tema"),
        ("editions", "edición"),
        ("sources", "fuente"),
        ("facts", "dato"),
    ):
        val = data.get(key)
        if isinstance(val, list):
            for it in val:
                if isinstance(it, dict):
                    yield typ, it
        elif isinstance(val, dict):
            yield typ, val


def _load():
    global _DOCS, _HEADER
    if _DOCS is not None:
        return _DOCS
    try:
        with open(PATH, encoding="utf-8", errors="replace") as f:
            data = json.load(f)
    except Exception:
        data = {}
    _HEADER = (data.get("meta") or {}).get("header") or ""

    docs = []
    for typ, it in _entries(data):
        title = it.get("title") or ""
        text = it.get("text") or ""
        tags = it.get("tags") or ""
        toks = _tokens(" ".join([title, title, text, tags]))
        docs.append({
            "type": typ,
            "title": title,
            "text": text,
            "source": it.get("source") or "",
            "url": it.get("url") or "",
            "tokens": toks,
        })

    n = len(docs) or 1
    df = {}
    for d in docs:
        for t in set(d["tokens"]):
            df[t] = df.get(t, 0) + 1
    idf = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in df}
    avg = (sum(len(d["tokens"]) for d in docs) / n) if docs else 0.0
    for d in docs:
        d["idf"] = idf
        d["avg"] = avg
    _DOCS = docs
    return docs


def context(query, limit=6):
    """Devuelve las entradas más relevantes para la consulta, con fuente y URL."""
    docs = _load()
    q = _tokens(query)
    if not docs or not q:
        return ""
    k1, b = 1.5, 0.75
    scored = []
    for d in docs:
        tf = {}
        for t in d["tokens"]:
            tf[t] = tf.get(t, 0) + 1
        length = len(d["tokens"]) or 1
        score = 0.0
        for t in q:
            if t not in tf:
                continue
            idf = d["idf"].get(t, 0.0)
            score += idf * (tf[t] * (k1 + 1)) / (
                tf[t] + k1 * (1 - b + b * length / (d["avg"] or 1))
            )
        if score > 0:
            scored.append((score, d))
    scored.sort(key=lambda x: -x[0])

    lines = []
    for _, d in scored[:limit]:
        line = f"- [{d['type']}] {d['title']}: {d['text']}"
        if d["url"]:
            line += f" — {d['url']}"
        elif d["source"]:
            line += f" (fuente: {d['source']})"
        lines.append(line)
    if _HEADER:
        return _HEADER + "\n" + "\n".join(lines)
    return "\n".join(lines)


def stats():
    docs = _load()
    by = {}
    for d in docs:
        by[d["type"]] = by.get(d["type"], 0) + 1
    return {"total": len(docs), "by_type": by, "path": PATH}


_MARKERS = (
    "Temas oficiales:",
    "Agenda de debate oficial:",
    "Topics:",
    "Temas:",
    "Casos oficiales:",
    "Casos:",
    "Situaciones:",
)
_STOPS = (" Presidencias:", " Presidencia:", " Contacto:", " No inventar")
_EN = re.compile(
    r"\b(the|of|and|to|with|for|on|in|measures|promoting|protection|prevention|"
    r"rights|women|children|international|against|through)\b",
    re.I,
)


def _is_english(text):
    return len(_EN.findall(text or "")) >= 2


def suggestions(limit=40):
    """Temas reales por edición y comité, listos para el composer (sin inventar)."""
    out = []
    seen = set()
    for d in _load():
        if d["type"] != "edición":
            continue
        m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*—\s*(.+)$", d["title"])
        if not m:
            continue
        conference, when, committee = (x.strip() for x in m.groups())
        year_m = re.search(r"(19|20)\d{2}", when)
        year = year_m.group(0) if year_m else ""

        text = d["text"]
        pos, marker = -1, ""
        for mk in _MARKERS:
            i = text.find(mk)
            if i >= 0 and (pos < 0 or i < pos):
                pos, marker = i, mk
        if pos < 0:
            continue
        rest = text[pos + len(marker):]
        for stop in _STOPS:
            j = rest.find(stop)
            if j >= 0:
                rest = rest[:j]

        parts = re.split(r"(?:^|\s)\d\)\s*", rest)
        items = [p for p in parts[1:]] if len(parts) > 1 else rest.split(";")
        if len(items) <= 1 and ";" in rest:
            items = rest.split(";")
        for raw in items:
            topic = re.sub(r"\s+", " ", raw).strip(" .;:-")
            if len(topic) < 12:
                continue
            key = (committee.lower(), topic.lower())
            if key in seen:
                continue
            seen.add(key)
            lang = "inglés" if _is_english(topic) else "español"
            conf = f"{conference} ({year})" if year else conference
            spec = (
                "Delegación: [elige un país]\n"
                f"Comité: {committee}\n"
                f"Tema: {topic}\n"
                f"Conferencia: {conf}\n"
                f"Idioma: {lang}\n"
                "Extensión: 1000 palabras"
            )
            out.append({
                "conference": conference,
                "year": year,
                "committee": committee,
                "topic": topic,
                "language": lang,
                "url": d.get("url") or "",
                "spec": spec,
            })

    out.sort(key=lambda s: -int(s["year"] or 0))

    buckets, order = {}, []
    for s in out:
        key = (s["conference"], s["committee"])
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(s)
    interleaved = []
    while any(buckets[k] for k in order):
        for k in order:
            if buckets[k]:
                interleaved.append(buckets[k].pop(0))
    return interleaved[:limit]


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "comités Quito"
    print(stats())
    print(context(q, limit=6))
