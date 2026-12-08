# position-paper-web

Web local con chat estilo GPT especializada en **position papers** (formato Modelo de Naciones Unidas, americano). Tú pegas las especificaciones o adjuntas un documento; la app redacta el paper y lo publica en tres sitios:

1. **GenOffice** → genera `.docx` y `.pdf` en `~/Documentos/<tema>/` (y opcionalmente los abre).
2. **styp** → crea nota, anotación de calendario y recordatorio (`127.0.0.1:3100`).
3. **Google** → crea un Google Doc en Drive y un **borrador de Gmail** con el PDF adjunto (nunca envía).

Solo escucha en `127.0.0.1` (uso local).

## Búsqueda web

Antes de redactar, la app busca fuentes reales y actuales. Orden de preferencia:

1. **API key** (opcional, la más fiable): **Brave**, **Serper** (Google) o **Tavily**.
2. **SearXNG local** (`PP_SEARX_URL`), si lo tienes.
3. **Sin key**: **Bing News** + **Google News** + noticias/oficinas de la **ONU** (`site:un.org`).

Resuelve los enlaces a la URL directa del medio (UNESCO, UNICEF, UN News, Prensa Latina, El Universo…), filtra resultados irrelevantes y pasa títulos, fecha, medio y enlace al modelo. Así el paper no depende del conocimiento (posiblemente desactualizado) del modelo local, y la sección de Fuentes cita enlaces reales. Se puede desactivar con la casilla **Buscar en la web**.

### Poner una API key

Añade una línea a `~/.hermes/.env` (la app la lee sola) o expórtala antes de arrancar:

```bash
BRAVE_API_KEY=...      # https://api.search.brave.com  (plan gratis)
SERPER_API_KEY=...     # https://serper.dev           (2500 gratis)
TAVILY_API_KEY=...     # https://tavily.com           (1000 gratis)
```

Si usas una clave genérica: `PP_SEARCH_PROVIDER=brave|serper|tavily` y `PP_SEARCH_KEY=...`.
Para un SearXNG local: `PP_SEARX_URL=http://127.0.0.1:8888`.
Sin clave, sigue funcionando con el respaldo RSS.

## RAG híbrido (base MUN Quito)

Además del vault, styp y la web, el pipeline consulta una **base de conocimiento local curada** (`data/mun_quito.json`) con recuperación **BM25** (`mun_kb.py`). Contiene:

- **Conferencias** del circuito de Quito/Ecuador: CAMINU (Colegio Americano, THIMUN), SPELLMUN (Cardenal Spellman), La Dolorosa, JEZREEL, IMUN Ecuador, AIMUN, NEWTONU, HACIA (Harvard), NMUN Latin America.
- **Comités** habituales: Consejo de Seguridad, Asamblea General (DISEC, ECOFIN, SOCHUM, SPECPOL), ECOSOC, ONU Mujeres, ACNUR, UNICEF, UNESCO, PNUMA, OMS, OEA, HRC, CIJ, CESCR, OIT, Consejo de Europa.
- **Temas** frecuentes: seguridad y desarme, financiamiento climático, género y STEM, migración, salud mental, ciberseguridad, desinformación, ODS, patrimonio e IA.
- **Escuela Álamos**: Club de Diplomacia Arrayalamos, modelo propio **CAA MNU** y participación documentada en **CAMINU XXV (2019)–XXIX**, **TOMONU XXI** y **AIMUN Ibarra 2023**.
- **37 fichas de edición**: comités, temas, presidencias y contacto de **CAMINU XXV (2019)**, **CAMINU XXIX (2023)** y **CAMINU XXXI (2025)**, más las participaciones de Álamos en TOMONU XXI y AIMUN 2023.
- **54 fuentes** listas para citar: sistema ONU (ONU, Carta, AG, Consejo de Seguridad, ECOSOC, ODS, UNFCCC, ACNUR, UNICEF, UNESCO, PNUMA, OMS, OEA, OHCHR, OIT, FAO, PMA, PNUD, UNODA, UIT, UNODC, OIM, CIJ, Noticias ONU), Ecuador (Cancillería, INEC, BCE, Planificación, Salud, Educación, Defensa, ONU Ecuador, gob.ec), guías y conferencias MUN (THIMUN, UNA-USA, Best Delegate, mymun, CAMINU, SPELLMUN, AIMUN, HACIA) y datos/prensa (CIA Factbook, Banco Mundial, FMI, SIPRI, IPCC, IDH, El Universo, El Comercio, Primicias, BBC, DW, France 24).

Cada entrada lleva fuente y URL. En cada generación se recuperan las entradas relevantes al tema (conferencias, comités, temas, **ediciones** y **fuentes**) y se suman al contexto del modelo junto con el vault y la búsqueda web: eso es el **RAG híbrido con búsqueda web adicional**. Se puede cambiar el corpus con `PP_MUN_KB=/ruta/otro.json`.

> Lo que sigue sin estar público es la asignación exacta de comité, país y tema de cada delegado de Álamos por edición. Para completar eso hay que cargar los programas/guías de cada conferencia o los registros internos del club en el JSON.

## Requisitos

- Python 3 (solo librería estándar; sin pip).
- Router local OpenAI-compatible en `http://127.0.0.1:8098/v1` con el modelo `bonsai` (configurable).
- `genoffice` en el `PATH` (`~/.local/bin/genoffice`).
- styp corriendo en `http://127.0.0.1:3100`.
- Credenciales Google de los MCP en `~/.config/mcp-google-{gmail,drive,docs}/credentials.json`.

## Arrancar

```bash
cd ~/proyectos/position-paper-web
./run.sh
# abre http://127.0.0.1:3120
```

## Variables de entorno

| Variable | Por defecto | Uso |
|---|---|---|
| `PP_HOST` | `127.0.0.1` | Interfaz de escucha |
| `PP_PORT` | `3120` | Puerto |
| `PP_BASE_URL` | `http://127.0.0.1:8098/v1` | Router del modelo |
| `PP_MODEL` | `bonsai` | Modelo para redactar |
| `PP_DOCS_DIR` | `~/Documentos` | Carpeta de salida |
| `PP_STYP` | `http://127.0.0.1:3100` | Base de styp |

## Endpoints

- `GET /` — interfaz de chat.
- `GET /api/status` — estado de styp, modelo y cuenta Google.
- `GET /api/suggestions?n=40` — temas reales por edición y comité (CAMINU/TOMONU/AIMUN) para el composer.
- `POST /api/upload` — `{name, data_b64}` → guarda el spec en `/tmp/opencode/pp-uploads/` y devuelve `path`.
- `POST /api/position-paper` — `{spec_text | spec_path, title?, topic?, kind?, model?, web?}` → SSE con pasos, tokens y resultado. `kind`: `paper` (default), `speech` (GSL), `press` (preguntas de prensa) o `clauses` (cláusulas de resolución).
- `POST /api/open` — `{path}` → abre el documento en GenOffice.

## Servicio systemd (opcional)

`~/.config/systemd/user/position-paper-web.service`:

```ini
[Unit]
Description=position-paper-web
After=network.target

[Service]
WorkingDirectory=%h/proyectos/position-paper-web
ExecStart=/usr/bin/env python3 %h/proyectos/position-paper-web/server.py
Restart=on-failure

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now position-paper-web
```

## Notas

- El borrador de Gmail se crea sin destinatario; se envía a mano desde Gmail.
- Si Google falla, el documento local y styp se completan igualmente y el error se muestra en el resultado.
- No hay dependencias externas de Python.
