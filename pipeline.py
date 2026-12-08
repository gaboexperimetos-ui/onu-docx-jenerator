"""Pipeline del position paper: spec -> contexto -> redacción -> GenOffice -> styp -> Google."""
import datetime
import html
import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import google_api
import mun_kb

STYP = os.environ.get("PP_STYP", "http://127.0.0.1:3100")
MODEL_BASE = os.environ.get("PP_BASE_URL", "http://127.0.0.1:8098/v1")
MODEL = os.environ.get("PP_MODEL", "bonsai")
OPENROUTER_BASE = "https://openrouter.ai/api/v1"
_OPENROUTER_CACHE = {"at": 0.0, "data": None}
DOCS_DIR = os.path.expanduser(os.environ.get("PP_DOCS_DIR", "~/Documentos"))
VAULT_RAG = os.path.expanduser("~/.hermes/scripts/vault-rag.py")
WORKDIR = "/tmp/opencode/pp-work"

SYSTEM = (
    "Eres un redactor experto de position papers para Modelos de Naciones Unidas "
    "(formato americano). Sigues la estructura pedida, eres preciso y diplomático, "
    "no inventas datos verificables y respondes SOLO con el documento en Markdown."
)


def sh(cmd, timeout=180, env=None):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)


def slugify(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:60] or "position-paper"


def first_heading(md):
    for line in (md or "").splitlines():
        m = re.match(r"^\s*#{1,3}\s+(.+)$", line)
        if m:
            return m.group(1).strip()
        if line.strip():
            return line.strip()[:90]
    return "Position Paper"


def _clean_title(raw):
    raw = re.split(r"\s*[/|]\s*", raw or "")[0]
    raw = re.split(r"\.\s+(?=[A-ZÁÉÍÓÚÑ])", raw)[0]
    raw = re.split(r"\s+(?:Conferencia|Idioma|Comit[eé]|Delegaci[oó]n)\s*[:=]", raw, flags=re.I)[0]
    return raw.strip(" .:-")[:90]


def derive_title(spec, md):
    for text in (spec, md):
        m = re.search(r"(?im)(?:^|\b)(?:tema|topic)\s*[:=]\s*(.+)$", text or "")
        if m:
            t = _clean_title(m.group(1))
            if t:
                return t
    return _clean_title(first_heading(md)) or "Position Paper"


def read_spec(text=None, path=None):
    notes = (text or "").strip()
    if path:
        p = os.path.expanduser(path)
        if not os.path.isfile(p):
            raise FileNotFoundError(p)
        ext = os.path.splitext(p)[1].lower()
        if ext in (".md", ".markdown", ".txt"):
            with open(p, encoding="utf-8", errors="replace") as f:
                content = f.read().strip()
        else:
            os.makedirs(WORKDIR, exist_ok=True)
            out = os.path.join(WORKDIR, "spec-convertido.md")
            r = sh(["genoffice", "convert", p, "--to", "md", "--out", out, "--force"])
            if r.returncode != 0:
                raise RuntimeError("No se pudo convertir el spec: " + (r.stderr.strip() or r.stdout.strip())[-400:])
            with open(out, encoding="utf-8", errors="replace") as f:
                content = f.read().strip()
        if notes:
            content += "\n\n=== NOTAS ADICIONALES ===\n" + notes
        return content, p
    if notes:
        return notes, "texto pegado"
    raise ValueError("Falta el documento de especificaciones.")


def _get_json(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def vault_context(query, k=5):
    if not os.path.isfile(VAULT_RAG):
        return ""
    r = sh(["python3", VAULT_RAG, "--context", "-k", str(k), (query or "")[:300]], timeout=90)
    return r.stdout.strip() if r.returncode == 0 else ""


def styp_context(query):
    items = []
    try:
        d = _get_json(f"{STYP}/api/search?q=" + urllib.parse.quote((query or "")[:120]))
        items = d.get("results") or []
    except Exception:
        items = []
    if not items:
        try:
            items = _get_json(f"{STYP}/api/notes").get("notes") or []
        except Exception:
            items = []
    lines = []
    for it in items[:8]:
        title = it.get("title") or it.get("slug") or ""
        summary = (it.get("summary") or "").strip().replace("\n", " ")
        if title:
            lines.append(f"- {title}" + (f": {summary[:200]}" if summary else ""))
    return "\n".join(lines)


NEWS_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)

_NEWS_LOCALES = {
    "es": ("es-419", "EC", "EC:es"),
    "en": ("en-US", "US", "US:en"),
}

_SEARCH_ENV_KEYS = {
    "BRAVE_API_KEY", "SERPER_API_KEY", "TAVILY_API_KEY",
    "PP_SEARCH_PROVIDER", "PP_SEARCH_KEY", "PP_SEARX_URL",
    "OPENROUTER_API_KEY",
}


def _load_search_env():
    """Carga claves de búsqueda desde ~/.hermes/.env si no están ya en el entorno."""
    path = os.path.expanduser(os.environ.get("PP_ENV_FILE", "~/.hermes/.env"))
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                if k in _SEARCH_ENV_KEYS and k not in os.environ:
                    os.environ[k] = v.strip().strip('"').strip("'")
    except Exception:
        pass


_load_search_env()


def search_status():
    """Qué proveedor de búsqueda web está activo y con qué respaldo."""
    _load_search_env()
    prov = (os.environ.get("PP_SEARCH_PROVIDER") or "").strip().lower()
    generic = bool((os.environ.get("PP_SEARCH_KEY") or "").strip())
    keys = {
        "brave": bool((os.environ.get("BRAVE_API_KEY") or (generic and prov == "brave") or "").strip()),
        "serper": bool((os.environ.get("SERPER_API_KEY") or (generic and prov == "serper") or "").strip()),
        "tavily": bool((os.environ.get("TAVILY_API_KEY") or (generic and prov == "tavily") or "").strip()),
    }
    active = [k for k, v in keys.items() if v]
    return {
        "providers": active,
        "searx": bool((os.environ.get("PP_SEARX_URL") or "").strip()),
        "api_key": bool(active),
        "fallback": ["Bing News", "Google News", "ONU (site:un.org)"],
    }


def openrouter_key():
    _load_search_env()
    return (os.environ.get("OPENROUTER_API_KEY") or "").strip()


def openrouter_models():
    """Devuelve una lista curada de modelos de OpenRouter (id con prefijo 'or:')."""
    key = openrouter_key()
    if not key:
        return []
    now = time.time()
    if _OPENROUTER_CACHE["data"] is not None and now - _OPENROUTER_CACHE["at"] < 3600:
        return _OPENROUTER_CACHE["data"]
    catalog = {}
    try:
        req = urllib.request.Request(OPENROUTER_BASE + "/models")
        with urllib.request.urlopen(req, timeout=8) as r:
            for m in json.loads(r.read().decode("utf-8", "replace")).get("data", []):
                mid = m.get("id")
                if mid:
                    catalog[mid] = m
    except Exception:
        catalog = {}
    out = []
    seen = set()
    # Solo modelos gratuitos (:free): son los únicos que funcionan con el key
    # aunque tenga límite de gasto 0. Nada de modelos de pago en el selector.
    for mid, m in catalog.items():
        if mid.endswith(":free") and mid not in seen:
            seen.add(mid)
            out.append({
                "id": "or:" + mid,
                "name": (m.get("name") or mid) + " (gratis)",
                "context_length": m.get("context_length") or 0,
            })
    _OPENROUTER_CACHE["data"] = out
    _OPENROUTER_CACHE["at"] = now
    return out


def runtime_info():
    """Procedencia del modelo y fuentes de contexto que usa la app."""
    return {
        "model": MODEL,
        "model_base": MODEL_BASE,
        "local": MODEL_BASE.startswith("http://127.0.0.1") or MODEL_BASE.startswith("http://localhost"),
        "docs_dir": DOCS_DIR,
        "styp": STYP,
        "vault": os.path.expanduser("~/SegundoCerebro"),
        "vault_rag": os.path.isfile(VAULT_RAG),
        "mun_kb": mun_kb.stats(),
        "search": search_status(),
    }


def _http_get(url, timeout=20):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": NEWS_UA,
            "Accept": "application/rss+xml,application/xml,text/xml",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _rss_items(xml_text):
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return []
    out = []
    for it in root.findall(".//item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        desc = it.findtext("description") or ""
        desc = re.sub(r"<[^>]+>", " ", html.unescape(desc))
        desc = re.sub(r"\s+", " ", desc).strip()
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None else ""
        date = (it.findtext("pubDate") or "").strip()
        out.append({
            "title": title, "link": link, "desc": desc,
            "source": source, "date": date,
        })
    return out


def _google_news(query, lang):
    hl, gl, ceid = _NEWS_LOCALES.get(lang, _NEWS_LOCALES["es"])
    url = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote((query or "")[:200])
        + f"&hl={hl}&gl={gl}&ceid={ceid}"
    )
    try:
        return _rss_items(_http_get(url))
    except Exception:
        return []


def _bing_news(query):
    url = (
        "https://www.bing.com/news/search?format=rss&q="
        + urllib.parse.quote((query or "")[:200])
    )
    try:
        return _rss_items(_http_get(url))
    except Exception:
        return []


def _resolve(url, timeout=8):
    if not url or "bing.com" not in url:
        return url
    try:
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        direct = (params.get("url") or [""])[0]
        if direct.startswith("http"):
            return direct
    except Exception:
        pass
    try:
        req = urllib.request.Request(url, headers={"User-Agent": NEWS_UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.geturl() or url
    except Exception:
        return url


def detect_lang(text):
    t = (text or "").lower()
    es = len(re.findall(
        r"\b(el|la|los|las|de|que|y|en|para|con|por|del|una|un|es|son|"
        r"niñas?|educación|país|comité|tema|delegación)\b", t))
    en = len(re.findall(
        r"\b(the|of|and|to|in|for|with|on|is|are|girls?|education|"
        r"country|committee|topic|delegation)\b", t))
    return "en" if en > es else "es"


_STOP = set(
    "de la las el los y en a para por con del al un una unos unas que como "
    "the of and in for to on with from by is are was were".split()
)


def _stems(text):
    words = re.findall(r"[a-záéíóúñü0-9]+", (text or "").lower())
    return {w[:5] for w in words if len(w) > 3 and w not in _STOP}


def _relevant(query, title, extract, min_overlap=1):
    q = _stems(query)
    if not q:
        return True
    return len(q & _stems(title + " " + extract)) >= min_overlap


def _domain_source(url):
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _brave_search(query, lang, key):
    params = {"q": query, "count": 10, "search_lang": "es" if lang == "es" else "en"}
    req = urllib.request.Request(
        "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode(params),
        headers={"Accept": "application/json", "X-Subscription-Token": key, "User-Agent": NEWS_UA},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode("utf-8", "replace") or "{}")
    out = []
    for it in ((d.get("web") or {}).get("results") or []):
        url = it.get("url") or ""
        out.append({
            "title": it.get("title") or "", "link": url,
            "desc": it.get("description") or "",
            "source": (it.get("profile") or {}).get("name") or _domain_source(url),
            "date": it.get("age") or "",
        })
    return out


def _serper_search(query, lang, key):
    body = json.dumps({
        "q": query, "num": 10,
        "hl": "es" if lang == "es" else "en",
        "gl": "ec" if lang == "es" else "us",
    }).encode()
    req = urllib.request.Request(
        "https://google.serper.dev/search", data=body,
        headers={"X-API-KEY": key, "Content-Type": "application/json", "User-Agent": NEWS_UA},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode("utf-8", "replace") or "{}")
    out = []
    for it in (d.get("organic") or []):
        url = it.get("link") or ""
        out.append({
            "title": it.get("title") or "", "link": url,
            "desc": it.get("snippet") or "",
            "source": _domain_source(url),
            "date": it.get("date") or "",
        })
    return out


def _tavily_search(query, lang, key):
    body = json.dumps({
        "api_key": key, "query": query, "max_results": 10,
        "search_depth": "basic", "include_answer": False,
    }).encode()
    req = urllib.request.Request(
        "https://api.tavily.com/search", data=body,
        headers={"Content-Type": "application/json", "User-Agent": NEWS_UA},
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode("utf-8", "replace") or "{}")
    out = []
    for it in (d.get("results") or []):
        url = it.get("url") or ""
        out.append({
            "title": it.get("title") or "", "link": url,
            "desc": it.get("content") or "",
            "source": _domain_source(url),
            "date": it.get("published_date") or "",
        })
    return out


def _searx_search(query, lang, base):
    url = base.rstrip("/") + "/search?" + urllib.parse.urlencode({
        "q": query, "format": "json",
        "language": "es" if lang == "es" else "en",
    })
    req = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": NEWS_UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode("utf-8", "replace") or "{}")
    out = []
    for it in (d.get("results") or []):
        link = it.get("url") or ""
        out.append({
            "title": it.get("title") or "", "link": link,
            "desc": it.get("content") or "",
            "source": it.get("engine") or _domain_source(link),
            "date": it.get("publishedDate") or "",
        })
    return out


def _search_api(query, lang):
    """Búsqueda real vía API key (Brave/Serper/Tavily) o SearXNG local. [] si no hay."""
    prov = (os.environ.get("PP_SEARCH_PROVIDER") or "").strip().lower()
    generic = (os.environ.get("PP_SEARCH_KEY") or "").strip()
    keys = {
        "brave": (os.environ.get("BRAVE_API_KEY") or (generic if prov == "brave" else "")).strip(),
        "serper": (os.environ.get("SERPER_API_KEY") or (generic if prov == "serper" else "")).strip(),
        "tavily": (os.environ.get("TAVILY_API_KEY") or (generic if prov == "tavily" else "")).strip(),
    }
    order = [prov] if prov in keys else ["brave", "serper", "tavily"]
    for name in order:
        key = keys.get(name) or ""
        if not key:
            continue
        try:
            if name == "brave":
                return _brave_search(query, lang, key)
            if name == "serper":
                return _serper_search(query, lang, key)
            if name == "tavily":
                return _tavily_search(query, lang, key)
        except Exception:
            continue
    searx = (os.environ.get("PP_SEARX_URL") or "").strip()
    if searx:
        try:
            return _searx_search(query, lang, searx)
        except Exception:
            pass
    return []


def web_context(query, lang="es", limit=10):
    """Busca noticias y fuentes oficiales actuales (Bing News + Google News + ONU)."""
    if not (query or "").strip():
        return ""
    candidates = []
    api = _search_api(query, lang)
    if api:
        candidates += api
    candidates += _bing_news(query)
    candidates += _google_news(f"{query} site:un.org", lang)
    candidates += _google_news(query, lang)
    candidates += _google_news(query, "en" if lang == "es" else "es")

    picked = []
    seen = set()
    for it in candidates:
        key = re.sub(r"\W+", "", it["title"].lower())[:70]
        if not key or key in seen:
            continue
        if not _relevant(query, it["title"], it["desc"]):
            continue
        seen.add(key)
        picked.append(it)
        if len(picked) >= limit:
            break

    resolved = 0
    for it in picked:
        if "bing.com" in it["link"] and resolved < 8:
            it["link"] = _resolve(it["link"])
            resolved += 1
        if not it["source"]:
            it["source"] = _domain_source(it["link"])

    lines = []
    for it in picked:
        src = f"[{it['source']}] " if it["source"] else ""
        date = f" ({it['date'][:16]})" if it["date"] else ""
        lines.append(
            f"- {src}{it['title']}{date}: {it['desc'][:240]} — {it['link']}"
        )
    return "\n".join(lines)


KINDS = {
    "paper": {
        "label": "Position paper",
        "instructions": [
            "Redacta un POSITION PAPER completo en formato Modelo de Naciones Unidas (americano).",
            "Estructura obligatoria:",
            "1) Encabezado: Delegación/País, Comité, Tema, Conferencia.",
            "2) Antecedentes del tema.",
            "3) Acciones internacionales y de la ONU previas.",
            "4) Política y posición del país.",
            "5) Propuestas y recomendaciones.",
            "6) Fuentes consultadas (solo si aparecen en el contexto).",
            "Reglas: Markdown con encabezados #; escribe en el MISMO IDIOMA que las "
            "especificaciones; tono diplomático y formal; 800-1200 palabras; no inventes "
            "datos verificables que no estén en el contexto; si hay CONTEXTO WEB, úsalo "
            "para datos y antecedentes actuales y cita cada fuente con su URL en la "
            "sección de Fuentes.",
        ],
    },
    "speech": {
        "label": "Discurso (GSL)",
        "instructions": [
            "Redacta un DISCURSO DE APERTURA para la Lista de Oradores (GSL) que el "
            "delegado pueda leer en comité.",
            "Estructura: 1) Saludo protocolar (presidencia y delegaciones). "
            "2) Presentación del país y del tema. 3) Posición oficial y acciones previas. "
            "4) Dos o tres propuestas concretas. 5) Llamado a la acción y cierre.",
            "Reglas: Markdown; 350-500 palabras; primera persona del plural "
            "(\"la delegación de...\"); prosa para leer en voz alta, no listas largas; "
            "mismo idioma de las especificaciones; no inventes datos verificables; usa "
            "el contexto y cita cifras con su fuente entre paréntesis.",
        ],
    },
    "press": {
        "label": "Preguntas de prensa",
        "instructions": [
            "Prepara al delegado para una rueda de prensa hostil del comité.",
            "Estructura: 8-10 preguntas realistas y difíciles, cada una con una respuesta "
            "modelo de 2-4 frases en tono diplomático. Formato exacto: '### P: ...' "
            "seguido de 'R: ...'.",
            "Reglas: Markdown; mismo idioma de las especificaciones; 700-1000 palabras; "
            "las respuestas deben defender la posición del país sin contradecir el "
            "contexto; no inventes datos verificables.",
        ],
    },
    "clauses": {
        "label": "Cláusulas de resolución",
        "instructions": [
            "Redacta cláusulas para un PROYECTO DE RESOLUCIÓN del comité indicado.",
            "Estructura: encabezado (Comité, Tema, Delegación); 5-7 cláusulas "
            "preambulatorias en cursiva que empiecen con 'Recordando', 'Reafirmando', "
            "'Observando', 'Destacando'; luego 8-12 cláusulas operativas numeradas que "
            "empiecen con verbos de acción en presente ('Insta', 'Recomienda', 'Solicita', "
            "'Alienta', 'Decide').",
            "Reglas: formato ONU; Markdown; mismo idioma de las especificaciones; "
            "700-1000 palabras; cada cláusula debe ser concreta (quién actúa, cómo se "
            "financia y cómo se mide); no inventes datos verificables.",
        ],
    },
}


def build_prompt(spec, vault, styp, web="", mun="", kind="paper"):
    spec_block = KINDS.get(kind, KINDS["paper"])
    parts = list(spec_block["instructions"]) + ["", "=== ESPECIFICACIONES ===", spec]
    if mun:
        parts += ["", "=== BASE MUN QUITO (conferencias, comités y temas; RAG local) ===", mun[:5000]]
    if web:
        parts += ["", "=== CONTEXTO WEB (prensa y fuentes oficiales; verifica fechas) ===", web[:9000]]
    if vault:
        parts += ["", "=== CONTEXTO: VAULT ===", vault[:6000]]
    if styp:
        parts += ["", "=== CONTEXTO: NOTAS STYP ===", styp[:3000]]
    return "\n".join(parts)


def draft(spec, vault, styp, web="", on_token=None, model=None, mun="", kind="paper"):
    chosen = model or MODEL
    headers = {"Content-Type": "application/json"}
    if isinstance(chosen, str) and chosen.startswith("or:"):
        chosen = chosen[3:]
        base = OPENROUTER_BASE
        key = openrouter_key()
        if key:
            headers["Authorization"] = "Bearer " + key
            headers["HTTP-Referer"] = "http://127.0.0.1:3120"
            headers["X-Title"] = "position-paper-web"
    else:
        base = MODEL_BASE
    payload = {
        "model": chosen,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": build_prompt(spec, vault, styp, web, mun, kind)},
        ],
        "temperature": 0.6,
        "max_tokens": 4096,
        "stream": True,
    }
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers=headers,
    )
    out = []
    with urllib.request.urlopen(req, timeout=600) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
                delta = obj["choices"][0].get("delta", {}).get("content")
            except Exception:
                continue
            if delta:
                out.append(delta)
                if on_token:
                    on_token(delta)
    return "".join(out).strip()


def make_docs(markdown, title):
    slug = slugify(title)
    outdir = os.path.join(DOCS_DIR, slug)
    os.makedirs(outdir, exist_ok=True)
    md_path = os.path.join(outdir, slug + ".md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(markdown)
    docx = os.path.join(outdir, slug + ".docx")
    pdf = os.path.join(outdir, slug + ".pdf")
    errors = []
    docx_ok = sh(["genoffice", "create", "--type", "docx", "--from", md_path, "--out", docx, "--force"]).returncode == 0
    if not docx_ok:
        errors.append("docx: no se pudo crear")
    pdf_ok = False
    r = sh(["genoffice", "create", "--type", "pdf", "--from", md_path, "--out", pdf, "--force"])
    if r.returncode == 0:
        pdf_ok = True
    elif docx_ok:
        r2 = sh(["genoffice", "convert", docx, "--to", "pdf", "--out", pdf, "--force"])
        pdf_ok = r2.returncode == 0
        if not pdf_ok:
            errors.append("pdf: " + (r2.stderr.strip() or r.stderr.strip())[-300:])
    else:
        errors.append("pdf: " + (r.stderr.strip() or "")[-300:])
    return {
        "dir": outdir,
        "md": md_path,
        "docx": docx if docx_ok else None,
        "pdf": pdf if pdf_ok else None,
        "errors": errors,
    }


def _post(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def styp_publish(title, markdown, topic):
    res = {}
    try:
        res["note"] = _post(f"{STYP}/api/notes", {
            "title": title,
            "content": markdown,
            "tags": "position-paper," + slugify(topic)[:40],
        })
    except Exception as e:
        res["note"] = {"error": str(e)}
    today = datetime.date.today().isoformat()
    try:
        res["annotation"] = _post(f"{STYP}/api/calendar/annotations", {
            "date": today,
            "title": title,
            "body": "Position paper generado: " + (topic or "")[:200],
            "category": "academic",
        })
    except Exception as e:
        res["annotation"] = {"error": str(e)}
    due = (datetime.datetime.utcnow() + datetime.timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        res["reminder"] = _post(f"{STYP}/api/reminders", {
            "title": "Revisar/enviar: " + title,
            "body": "Position paper listo en Drive/Gmail.",
            "due_at": due,
        })
    except Exception as e:
        res["reminder"] = {"error": str(e)}
    return res


def google_publish(title, markdown, pdf_path):
    out = {}
    try:
        out["doc"] = google_api.create_google_doc(markdown, title)
    except Exception as e:
        out["doc"] = {"error": str(e)}
    if pdf_path and os.path.isfile(pdf_path):
        try:
            out["pdf"] = google_api.upload_file(pdf_path, title + ".pdf", "application/pdf")
        except Exception as e:
            out["pdf"] = {"error": str(e)}
    link = (out.get("doc") or {}).get("webViewLink", "")
    body = f"{title}\n\nPosition paper generado automáticamente."
    if link:
        body += f"\n\nGoogle Doc: {link}"
    if pdf_path and os.path.isfile(pdf_path):
        body += "\n\nAdjunto el PDF."
    try:
        out["draft"] = google_api.create_draft(
            subject=title,
            body_text=body,
            attachment_path=pdf_path if pdf_path and os.path.isfile(pdf_path) else None,
            attachment_name=title + ".pdf",
        )
    except Exception as e:
        out["draft"] = {"error": str(e)}
    return out


def count_words(md):
    return len(re.findall(r"\S+", md or ""))


def extract_urls(text, limit=12):
    out, seen = [], set()
    for u in re.findall(r"https?://[^\s)\]<>\"']+", text or ""):
        u = u.rstrip(".,;:")
        if u not in seen:
            seen.add(u)
            out.append(u)
        if len(out) >= limit:
            break
    return out


def verify_links(urls, timeout=5):
    """Comprueba que cada enlace citado responda; no bloquea el pipeline."""
    def one(u):
        try:
            req = urllib.request.Request(u, method="HEAD", headers={"User-Agent": NEWS_UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return {"url": u, "ok": r.status < 400, "status": r.status}
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 405, 429):
                return {"url": u, "ok": True, "status": e.code, "note": "bloquea bots"}
            return {"url": u, "ok": False, "status": e.code}
        except Exception as e:
            return {"url": u, "ok": False, "status": 0, "error": str(e)[:80]}

    if not urls:
        return []
    with ThreadPoolExecutor(max_workers=6) as ex:
        return list(ex.map(one, urls))


def run(data, emit):
    spec, source = read_spec(data.get("spec_text"), data.get("spec_path"))
    kind = (data.get("kind") or "paper").strip().lower()
    if kind not in KINDS:
        kind = "paper"
    emit({"type": "step", "name": "spec", "status": "done", "detail": source})

    topic = (data.get("topic") or "").strip() or derive_title(spec, spec)
    emit({"type": "step", "name": "context", "status": "start"})
    vc = vault_context(topic)
    sc = styp_context(topic)
    try:
        mun = mun_kb.context(topic, limit=8)
    except Exception:
        mun = ""
    emit({"type": "step", "name": "context", "status": "done",
          "detail": f"vault {len(vc)} · styp {len(sc)} · base MUN {len(mun)} car"})

    web = ""
    if data.get("web", True):
        emit({"type": "step", "name": "web", "status": "start"})
        web = web_context(topic, detect_lang(spec))
        emit({"type": "step", "name": "web", "status": "done",
              "detail": f"{len(web)} car"})

    model = (data.get("model") or "").strip() or MODEL
    emit({"type": "step", "name": "draft", "status": "start", "detail": model})
    md = draft(spec, vc, sc, web, on_token=lambda t: emit({"type": "token", "text": t}),
               model=model, mun=mun, kind=kind)
    if not md:
        raise RuntimeError("El modelo no devolvió texto.")
    title = (data.get("title") or "").strip() or derive_title(spec, md)
    if kind != "paper":
        title = f"{title} — {KINDS[kind]['label']}"
    emit({"type": "step", "name": "draft", "status": "done", "detail": f"{len(md)} car"})

    emit({"type": "step", "name": "verify", "status": "start"})
    words = count_words(md)
    checks = verify_links(extract_urls(md))
    dead = [c for c in checks if not c["ok"]]
    emit({"type": "step", "name": "verify", "status": "done",
          "detail": f"{words} palabras · {len(checks)} enlaces"
                    + (f" · {len(dead)} caídos" if dead else " verificados")})

    emit({"type": "step", "name": "genoffice", "status": "start"})
    docs = make_docs(md, title)
    emit({"type": "step", "name": "genoffice", "status": "done", "detail": docs})

    emit({"type": "step", "name": "styp", "status": "start"})
    st = styp_publish(title, md, topic)
    emit({"type": "step", "name": "styp", "status": "done", "detail": st})

    emit({"type": "step", "name": "google", "status": "start"})
    g = google_publish(title, md, docs.get("pdf"))
    emit({"type": "step", "name": "google", "status": "done", "detail": g})

    emit({"type": "result", "data": {
        "title": title,
        "kind": kind,
        "markdown": md,
        "model": model,
        "docs": docs,
        "styp": st,
        "google": g,
        "sources": {"mun": mun, "web": web},
        "checks": {"words": words, "links": checks},
    }})
