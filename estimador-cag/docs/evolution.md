# Evolución del estimador-cag

Cronología de las funcionalidades y cambios de arquitectura del estimador-cag. La tabla registra cuándo se introdujo cada cambio, si sigue vigente y, cuando se retiró o sustituyó, en qué sesión ocurrió.

| Columna | Significado |
|---|---|
| Entró en | Rama o evento en el que aterrizó el cambio |
| Vigente | `[x]` si el cambio (o su sucesor directo e inequívoco) sigue en el estado actual. `[]` si se retiró o se sustituyó por otro contrato |
| Cambio | Qué se añadió o cambió |
| Retirado en | Solo si `Vigente` es `[]`: rama o evento que lo quitó |

Nombres de evento (como en las ramas, salvo `v2` y `sesion-02`, que no fueron rama propia):

- `sesion-02` — primer commit + prototipo + FastAPI (`f15d32b` … `e59ca40`)
- `v2` — `v2 ready` / `v2 revised` (`cd9145e`, `5a5da23`)
- `sesion_03_entrega_20260921` — Streamlit y niveles CAG del ejercicio
- `sesion_03_post` — port de la sesión 3 (LiteLLM, Redis, SSE, Compose)
- `sesion_03_forense` — endurecimiento del port
- `pre_sesion_04` — templates Jinja, contrato tipado, Streamlit HTTP, limpieza SSE
- `session_04_forense` — port live de la sesión 4 (Instructor, guardrails, caches, historial)
- `pre_sesion_05` — path conversational (sesiones in-memory, Camino B, window, metadata)
- `session_05_forense` — port live de la sesión 5 (inspect, compression, tier/v3, ACB; luego mejoras de totales / rates / prime)
- `pre_sesion_06` — golden evals + `TurnObservation` + stress (rama `pre-session-06`)
- `session_06_forense` — port live de la sesión 6 (catálogo, ingesta HTTP, cleaning/PII off-path)
- `pre_sesion_07` — pipeline de embeddings in-memory (rama `session-07/pre-exercise`)
- `session_07_forense` — port live de la sesión 7 (lab de chunking, historial de comparaciones, Ajustes)
- `pre_sesion_08` — persistencia pgvector + búsqueda semántica (rama `pre-session-08`)
- `session_08_forense` — port live de la sesión 8 (índices HNSW/halfvec de operador, tuning de compose, SELECT halfvec, scripts de lab)
- `pre_sesion_09` — diagnóstico arquitectónico RAG (doc; sin cambio de producto)
- `session_09_forense` — port live de la sesión 9 (RAG estimation, API protegida, wizard Streamlit e historial)
- `pre_sesion_10` — mejora del retrieval RAG: búsqueda híbrida, reranking y evaluación (rama `session-10/pre-work`)
- `session_10_forense` — integración live de la sesión 10 (wizard de horas, recuperación avanzada y ajustes)
- `pre_sesion_11` — citación verificable por tarea y evaluación de generación con RAGAS (rama `session-11/pre-work`)
- `pre_sesion_12` — agente manual de estimación completa por transcripción (rama `session-12/pre-work`)
- `sesion_12_forense` — adaptación de `session_12_live`: Agent Console, perfiles guardados y flujo de dos fases integrado en el RAG Wizard
- `pre_sesion_13` — grafo LangGraph secuencial de cinco nodos para estimar desde una transcripción (rama `session-13/pre-work`)
- `sesion_13_forense` — adaptación de `session_13_live`: grafo multiagente con dos gates humanos, progreso en vivo y propuesta opcional
- `pre_sesion_14` — supervisor multiagente con herramientas acotadas por especialista y revisión humana (rama `session-14/pre-work`)

No entra `session1/` (ejercicios sueltos, no son el estimador).

| Entró en                   | Vigente | Cambio | Retirado en        |
| -------------------------- | ------- | --- | ------------------ |
| sesion-02                  | [x]     | Scaffold del servicio: `pyproject.toml`, Settings, layout FastAPI (`main`, routers, services) |                    |
| sesion-02                  | [x]     | `GET /health` y `POST /api/v1/estimate` |                    |
| sesion-02                  | []      | Contrato de entrada `transcription` (acta de reunión) y salida markdown libre | pre_sesion_04      |
| sesion-02                  | []      | Few-shot CAG en Python (`src/context/examples.py`) inyectado en el system prompt | session_04_forense |
| sesion-02                  | []      | Llamada LiteLLM directa desde `llm_service` (Anthropic) | sesion_03_post     |
| sesion-02                  | [x]     | FastAPI “de verdad”: Pydantic Settings, structlog, lifespan, schemas propios |                    |
| sesion-02                  | []      | Knobs de request CAG: `preprocessing` (none / inline_cleaning / two_phase), `example_format`, `num_examples`, `use_examples`, override de modelo | pre_sesion_04      |
| v2                         | []      | Catálogo canónico de ejemplos (dataclass + markdown/json/narrative) y two-phase (`extract_requirements` + estimación) | session_04_forense |
| v2                         | []      | `evaluation.py` / `StructureCheck`: score estructural del markdown (título, tabla, totales) | session_04_forense |
| v2                         | []      | CORS abierto (`allow_origins=["*"]` + `allow_credentials=True`) | sesion_03_forense  |
| sesion_03_entrega_20260921 | [x]     | Primera UI Streamlit de estimación (`streamlit_app.py`) |                    |
| sesion_03_entrega_20260921 | []      | Streamlit in-process: la UI llama al LLM/SDK en el mismo proceso (`EstimationTokenStream`, luego `streamlit_inprocess.py`) | pre_sesion_04      |
| sesion_03_entrega_20260921 | []      | `simple_chat.py` (playground Streamlit, no el formulario) | session_04_forense |
| sesion_03_entrega_20260921 | []      | Niveles 1–2–3 CAG (`build_cag_context`, sidebar con el system prompt activo) | session_04_forense |
| sesion_03_post             | [x]     | Wrapper LiteLLM único (`LLMWrapper`) en lugar de SDKs sueltos |                    |
| sesion_03_post             | [x]     | Timeout configurable (`LLM_TIMEOUT`) |                    |
| sesion_03_post             | []      | Retries configurables (`LLM_RETRIES`) en el wrapper de texto | session_04_forense |
| sesion_03_post             | []      | Fallback automático `PRIMARY_MODEL` → `FALLBACK_MODEL` | session_04_forense |
| sesion_03_post             | [x]     | Cache exact-match en Redis (fail-open, TTL). La clave original era hash del prompt |                    |
| sesion_03_post             | []      | `cost_usd` en la respuesta (tabla de precios; luego `None` si el modelo no está) | session_04_forense |
| sesion_03_post             | []      | `POST /api/v1/estimate/stream` (SSE) y `complete_stream` | pre_sesion_04      |
| sesion_03_post             | []      | Streaming consciente de cache (hit = un chunk; miss = stream y persistir) | pre_sesion_04      |
| sesion_03_post             | []      | Demo HTML SSE (`/static/sse_demo.html`) | pre_sesion_04      |
| sesion_03_post             | [x]     | Streamlit como cliente HTTP de la API (deja de ser el runtime del LLM) |                    |
| sesion_03_post             | [x]     | Docker Compose: servicio `estimator` + Redis |                    |
| sesion_03_forense          | [x]     | La API arranca sin API keys; `/health` siempre 200 con `llm_configured`; `/estimate` → 503 si faltan |                    |
| sesion_03_forense          | [x]     | Fallos de proveedor genéricos en el borde HTTP (502, `detail` fijo; bugs a 500; sin `except Exception`) |                    |
| sesion_03_forense          | [x]     | Frontera de prompt: el user es dato; delimitador por request (`prompt_boundary`) |                    |
| sesion_03_forense          | []      | `cost_usd: null` si el modelo no está en la tabla de precios (el campo luego desaparece) | session_04_forense |
| sesion_03_forense          | []      | `max_length=50_000` en `transcription` | pre_sesion_04      |
| sesion_03_forense          | [x]     | CORS abierto desactivado (middleware comentado; no hay cliente browser cross-origin) |                    |
| sesion_03_forense          | [x]     | Handler de `/estimate` síncrono (`def`): LiteLLM no bloquea el event loop |                    |
| pre_sesion_04              | [x]     | Templates Jinja2 `prompts/estimation/v1/` + loader (`render_estimation_prompt`). Sigue en one-shot |                    |
| pre_sesion_04              | [x]     | Contrato tipado: `description` (20–2000) + `project_type` / `detail_level` / `output_format` |                    |
| pre_sesion_04              | []      | Salida libre `{ text, prompt_version }` | session_04_forense |
| pre_sesion_04              | [x]     | Streamlit pasa a formulario HTTP (`st.form` → `POST /estimate`) |                    |
| pre_sesion_04              | [x]     | Prompt v2 (`prompts/estimation/v2/`) y query `?prompt_version=` (default `v1` en one-shot) |                    |
| pre_sesion_04              | [x]     | Reorden: `session2/estimador-cag/` → `estimador-cag/` en la raíz del repo |                    |
| session_04_forense         | [x]     | `EstimationResult` + Instructor: `/estimate` devuelve `{ result, prompt_version, cached }` validado |                    |
| session_04_forense         | [x]     | Guardrails de entrada (moderación, injection, PII → 400) y de salida (filtro out-of-scope) |                    |
| session_04_forense         | [x]     | Cache exact-match recableado a clave `estimation:v2:` sobre el request tipado (one-shot; conversational no lo usa) |                    |
| session_04_forense         | [x]     | Cache semántico (bucket + cosine, Redis Stack / RediSearch) (one-shot; conversational no lo usa) |                    |
| session_04_forense         | [x]     | Historial persistente en Postgres + pestaña Recent (one-shot; conversational no escribe) |                    |
| session_04_forense         | [x]     | Espera “flashy” en Streamlit: rota etiquetas de fase mientras `/estimate` está en vuelo (no es SSE) |                    |
| session_04_forense         | [x]     | Limpieza del path vivo: fuera leftovers CAG/`transcription` (`examples.py`, `evaluation.py`, `simple_chat`, `complete()` de texto). Queda FastAPI + Streamlit HTTP |                    |
| pre_sesion_05              | [x]     | `POST /sessions`: sesión vacía in-memory (dict de proceso; se pierde al reiniciar) |                    |
| pre_sesion_05              | [x]     | `POST /sessions/{id}/estimate` multipart + Camino B (PDF/DOCX local; 415/422). Caches off; no Postgres |                    |
| pre_sesion_05              | [x]     | Pestaña Conversational en Streamlit |                    |
| pre_sesion_05              | [x]     | `project_metadata` + extractor fail-open (segunda llamada Instructor) |                    |
| pre_sesion_05              | [x]     | Sliding window ≤6 pares; system prompt se reconstruye cada turno |                    |
| pre_sesion_05              | []      | Overflow: `append` recorta (drop oldest) | session_05_forense |
| pre_sesion_05              | []      | Conversational usa `render_estimation_prompt` (query default v2). One-shot lo sigue usando (default v1) | session_05_forense |
| pre_sesion_05              | []      | Diagrama conversational extraído a `docs/conversational-sequence.mmd` + `.svg` | session_05_forense |
| session_05_forense         | [x]     | `append` solo guarda el transcript enriquecido; `CompressionPolicy` pela overflow |                    |
| session_05_forense         | [x]     | Overflow → anchors verbatim o summary acumulativo (`COMPRESSION_MODEL`, fail-open) |                    |
| session_05_forense         | [x]     | `GET /sessions/{id}` inspect (404 `session_not_found`; no LLM) |                    |
| session_05_forense         | [x]     | Audience tier + `render_conversational_prompt` (default v3). One-shot sigue en `render_estimation_prompt` / v1 |                    |
| session_05_forense         | [x]     | `POST /sessions/{id}/estimate-acb` (Actor-Critic-Boss) |                    |
| session_05_forense         | [x]     | UI Conversational: inspect, tier override, Review trail |                    |
| session_05_forense         | [x]     | One-shot sequence a `docs/oneshot-sequence.mmd`+`.svg`; conversational queda inline |                    |
| session_05_forense         | [x]     | `EstimationResult`: `total_cost_eur` y `total_duration_weeks` se sobrescriben con la suma de fases (secuencial, clamp 104) |                    |
| session_05_forense         | [x]     | Tarjeta única `rates.py` (`T × W × DEV_WEEK_EUR`) inyectada en los prompts |                    |
| session_05_forense         | [x]     | Critic: fuera `math_error`; ya no audita aritmética |                    |
| session_05_forense         | [x]     | `prime_metadata_if_empty` antes del primer estimate (fail-open). El extractor de después se conserva |                    |
| pre_sesion_06              | [x]     | Golden evals CLI (`evals.run`, 16 casos, `--mode actor\|acb`). TestClient o `--http`. Pega a `/sessions`, no al one-shot |                    |
| pre_sesion_06              | [x]     | Wrapper: `tokens_in` / `tokens_out` / `cost_usd` desde usage real (`create_with_completion`) |                    |
| pre_sesion_06              | [x]     | `TurnObservation` en `POST /sessions/{id}/estimate` (`response.observation`). ACB lo deja `None` |                    |
| pre_sesion_06              | [x]     | Stress CAG: `evals.stress` (3 escenarios × tamaños de adjunto × repeats → CSV). No pytest |                    |
| session_06_forense         | [x]     | Esquema via Alembic (no `create_all`). Compose: `alembic upgrade head` al arrancar |                    |
| session_06_forense         | [x]     | Tablas `ingestion_jobs` + `pseudonym_mappings`. `estimations` pasa al mismo `Base` |                    |
| session_06_forense         | [x]     | Compose: Postgres `postgres:16-alpine` → `pgvector/pgvector:pg16`. Monta `alembic/` + `data/` |                    |
| session_06_forense         | [x]     | Catálogo YAML al boot (fail-open: `catalog_load_failed`, no tumba la API) |                    |
| session_06_forense         | [x]     | `POST /api/v1/ingestion/runs` + `GET /api/v1/ingestion/jobs/{id}`: 202 + job; BackgroundTask; documentos solo en memoria. 404 unknown / 400 not-include / 503 no DB. El POST no limpia ni seudonimiza |                    |
| session_06_forense         | [x]     | Parsers registrados: json + txt. No hay parser xlsx |                    |
| session_06_forense         | [x]     | Cleaning + Pandera (`valid` / `quarantined` / `discarded`): librería + demo host, no va en el POST |                    |
| session_06_forense         | [x]     | PII Presidio + HMAC/Faker (`pseudonym_mappings`): librería + demo host, no va en el POST |                    |
| session_06_forense         | [x]     | CLI `ingestion.architecture`: CAG viable = AND de 4 constraints → `CAG` / `Hybrid` / `RAG`. No está en el POST |                    |
| pre_sesion_07              | []      | `POST /embeddings/ingest`: body `{budgets}` → chunk estructural + embed OpenAI → `chunks` + `stats`. Nada se persiste. No lee `data/seed/` ni llama a ingesta | pre_sesion_08      |
| pre_sesion_07              | [x]     | `compare.py`: cosine a mano entre dos textos (reusa `OpenAIEmbedder`). Compose monta `scripts/` |                    |
| session_07_forense         | [x]     | Lab de chunking: ocho estrategias sobre el mismo corpus (`POST /embeddings/compare` + pestaña Chunking Lab: stats y playground a ojo). El corpus lo manda el cliente. CLI `compare_chunkers.py` |                    |
| session_07_forense         | [x]     | Historial de comparaciones: se guarda el run y se reabre sin volver a ejecutarlo |                    |
| session_07_forense         | [x]     | Ajustes: cambiar los modelos LLM en caliente. Embeddings no se tocan. Cambiar el primary no recicla la caché semántica de otro modelo |                    |
| pre_sesion_08              | [x]     | `POST /embeddings/ingest` persiste un presupuesto por petición (`source_path`, `document_type`, `content`) en Postgres + pgvector. Una transacción; 409 si ya estaba. Respuesta: ids + `stats`, no vectores |                    |
| pre_sesion_08              | [x]     | `POST /search`: k-NN por distancia coseno sobre el corpus persistido. Sin índice vectorial |                    |
| pre_sesion_08              | [x]     | `query_examples.py`: ingesta idempotente del sample + 5 queries (match directo, reformulación, fuera de dominio, ambigua, específica). `compare.py` se queda |                    |
| pre_sesion_08              | [x]     | Schema: tablas `documents` + `chunks`, metadata JSONB, `embedding` nullable `vector(1536)`, sin índice vectorial |                    |
| session_08_forense         | [x]     | Compose `postgres`: `shm_size` + flags de maintenance para builds HNSW |                    |
| session_08_forense         | [x]     | Índices de operador (SQL en caliente, no Alembic): `chunks_embedding_idx` (HNSW vector) + `chunks_embedding_halfvec_idx` (expresión halfvec) |                    |
| session_08_forense         | [x]     | Lab: scripts `s08/*_s08.py` + `sql_s08/` (baseline, sweep, compare, report, sintéticos, revert) |                    |
| session_08_forense         | [x]     | `ChunkStore.search` / `POST /search` ordena por el cast halfvec para poder usar `chunks_embedding_halfvec_idx` |                    |
| pre_sesion_09              | [x]     | Diagnóstico RAG en `arquitectura-actual.md` (raíz del repo): trace, cinco fallos, propuesta. Sin cambio de producto |                    |
| session_09_forense         | [x]     | Pipeline RAG: reformulación a brief estructurado con fallback → retrieval filtrado (threshold, sector, año y tipo) → assembler `<source>` → `Estimate` fundamentado (módulos → tareas, engineer-days) |                    |
| session_09_forense         | [x]     | HTTP: `POST /v1/retrieval/search` y `POST /v1/estimate/from-transcript` idempotente |                    |
| session_09_forense         | []      | HTTP: contrato de ejecuciones persistidas en `POST /v1/estimate/runs` para el wizard en días, con etapas de recuperación y ensamblado | session_10_forense |
| session_09_forense         | [x]     | Seguridad RAG: `ESTIMATE_API_KEY` / `RETRIEVAL_API_KEY`, rate limit por API key y `X-Request-ID` |                    |
| session_09_forense         | []      | Streamlit RAG Wizard en días: recuperación y ensamblado guiados, verificación humana e historial de esas ejecuciones | session_10_forense |
| session_09_forense         | [x]     | Corpus opcional de tareas históricas (`historical_task_breakdown`) para retrieval a granularidad módulo → tarea |                    |
| pre_sesion_10              | [x]     | Retrieval RAG híbrido: combina búsqueda semántica y léxica, manteniendo los filtros estructurales existentes |                    |
| pre_sesion_10              | [x]     | Reranking opcional de candidatos, seleccionable por ejecución desde la API y el wizard de Streamlit |                    |
| pre_sesion_10              | [x]     | Evaluación con consultas etiquetadas para comparar búsqueda vectorial/híbrida, con y sin reranking, por precisión@5 y latencia |                    |
| session_10_forense         | [x]     | Wizard Streamlit y API de ejecuciones: generación de estructura de módulos y tareas, revisión humana y estimación posterior en horas |                    |
| session_10_forense         | [x]     | Estimación de horas por tarea a partir de tareas históricas similares, con vecinos, distancia e indicador de similitud y acuerdo; también disponible mediante API independiente |                    |
| session_10_forense         | [x]     | Confirmación y corrección de horas y tarifas por tarea, con cálculo de totales e historial de ejecuciones del nuevo wizard |                    |
| session_10_forense         | [x]     | Corpus sintético ampliado de tareas históricas para la estimación de horas y ejemplos de transcripciones y documentación técnica para recuperación |                    |
| session_10_forense         | [x]     | API de búsqueda avanzada en presupuestos, transcripciones y documentación técnica: selección de colecciones, filtros y combinación de resultados |                    |
| session_10_forense         | [x]     | Recuperación avanzada con transformación de consultas y ponderación opcional por antigüedad, además de búsqueda híbrida y reranking |                    |
| session_10_forense         | [x]     | Ajustes de recuperación en caliente desde Streamlit y API, con valores globales y opciones por estimación o consulta |                    |
| session_10_forense         | [x]     | Evaluación ampliada de recuperación: comparación de configuraciones A–H por precisión y latencia sobre las distintas colecciones |                    |
| pre_sesion_11              | [x]     | Cada tarea de la estimación fundamentada identifica el presupuesto histórico que la respalda y muestra el fragmento concreto usado como evidencia |                    |
| pre_sesion_11              | [x]     | Las tareas sin respaldo se señalan como datos insuficientes y quedan sin esfuerzo estimado, sin inventar cifras ni representar la falta de datos con cero |                    |
| pre_sesion_11              | [x]     | Comprobación de que las fuentes citadas estaban entre los fragmentos realmente entregados al modelo, no entre los descartados; distingue tareas fundamentadas, citas inexistentes y tareas sin datos |                    |
| pre_sesion_11              | [x]     | Corrección automática de citas inexistentes: un intento de reparación y, si persisten, advertencia y confianza baja sin rechazar la respuesta |                    |
| pre_sesion_11              | [x]     | Seguimiento de las citas de la estimación inicial y final mediante el identificador de petición, también cuando se regenera la respuesta para corregirla |                    |
| pre_sesion_11              | [x]     | Panel Streamlit de estimación fundamentada: transcripción, tareas, esfuerzo, fuentes y evidencia; separado del Wizard de horas existente |                    |
| pre_sesion_11              | [x]     | Cinco consultas de evaluación de generación con respuestas de referencia, conservando el conjunto anterior de evaluación de recuperación |                    |
| pre_sesion_11              | [x]     | Evaluación RAGAS de fidelidad de la respuesta, relevancia, precisión del contexto y cobertura del contexto, con resultados por consulta y promedios |                    |
| pre_sesion_11              | [x]     | Respuestas y fuentes guardadas para repetir la evaluación sin regenerar las estimaciones; los resultados incompletos o inválidos no se convierten en una tabla aparentemente correcta |                    |
| pre_sesion_12              | [x]     | Agente manual de una sola ejecución: descompone la transcripción, busca referencias por componente, calcula horas de forma determinista y valida; conserva una traza y sigue disponible por CLI |                    |
| sesion_12_forense          | [x]     | Agent Console en Streamlit y API para ejecutar el agente de estimación completa y revisar el resultado y su traza |                    |
| sesion_12_forense          | [x]     | Perfiles de agente con alta, edición y borrado; guardan modelo, esfuerzo, límites de búsqueda, instrucciones, avatar opcional y perfil predeterminado en PostgreSQL |                    |
| sesion_12_forense          | [x]     | Selección de perfil en Agent Console y RAG Wizard: aplica modelo, esfuerzo, instrucciones y límites de búsqueda a las etapas compatibles |                    |
| sesion_12_forense          | [x]     | Flujo agéntico de dos fases en el RAG Wizard: genera una estructura para revisión humana y recupera de nuevo solo tareas sin match, contradictorias o con baja fiabilidad |                    |
| sesion_12_forense          | [x]     | Recuperación de horas basada en referencias históricas verificadas y cálculo determinista; conserva las tareas sin evidencia como pendientes y muestra la traza de búsqueda |                    |
| pre_sesion_13              | []      | Grafo activo de cinco pasos: extrae requisitos, clasifica componentes, busca referencias históricas, calcula la estimación y valida el resultado. Los nodos de prework se conservan, pero quedan sin cablear | sesion_13_forense |
| pre_sesion_13              | []      | `POST /v1/estimate/graph` síncrono devuelve el resultado terminal del grafo secuencial, estado, artefactos intermedios y traza por nodo | sesion_13_forense |
| pre_sesion_13              | []      | Pestaña LangGraph de Streamlit para ejecutar el flujo secuencial y revisar su estimación y traza | sesion_13_forense |
| pre_sesion_13              | [x]     | Checkpointer LangGraph con `DATABASE_URL` y `thread_id` por estimación; fallback `MemorySaver` sin base de datos |                    |
| pre_sesion_13              | [x]     | Spans de observabilidad por nodo con Logfire cuando hay token configurado |                    |
| sesion_13_forense          | [x]     | Grafo multiagente: clasifica complejidad y reformula el brief, genera módulos/tareas y pausa en un primer gate para que una persona edite y apruebe la estructura |                    |
| sesion_13_forense          | [x]     | Tras aprobar la estructura, `Send` estima horas por tarea en paralelo reutilizando RAG; un join reutiliza la recuperación agéntica S12 para casos débiles y ensambla totales |                    |
| sesion_13_forense          | [x]     | Agente de análisis informa confianza, cobertura y puntos débiles; un segundo gate permite revisar/completar horas, recalcula totales y fija el estado de validación |                    |
| sesion_13_forense          | [x]     | Propuesta comercial opcional, generada desde una estimación validada en el grafo o bajo demanda después; Streamlit permite descargarla como Markdown |                    |
| sesion_13_forense          | [x]     | API del grafo para inicio, resume, consulta de estado y ejecución en background con polling de actividad por agente; la actividad es local al proceso |                    |
| sesion_13_forense          | [x]     | La pestaña LangGraph de Streamlit pasa al flujo de dos gates, muestra progreso en vivo, permite reabrir por ID y conserva Agent Console/RAG Wizard como opciones separadas |                    |
| pre_sesion_14              | [x]     | Supervisor coordina agentes especializados para extraer requisitos, buscar presupuestos, generar y validar la estimación; registra decisiones de enrutamiento y aplica comprobaciones de legalidad, fallback determinista y límite de pasos |                    |
| pre_sesion_14              | [x]     | Acceso a herramientas acotado por especialidad: búsqueda, cálculo y validación usan solo su herramienta asignada; el extractor no recibe herramientas de negocio |                    |
| pre_sesion_14              | [x]     | Gate de revisión humana pausa ante baja confianza, estimación fuera de rango o grounding insuficiente; permite aprobar, ajustar o rechazar y reanudar la ejecución |                    |
| pre_sesion_14              | [x]     | API protegida para iniciar, recuperar estado y reanudar ejecuciones del supervisor; usa IDs `s14:` con el checkpointer compartido para aislar sus checkpoints del grafo secuencial |                    |
| pre_sesion_14              | [x]     | Pestaña Supervisor de Streamlit para iniciar y recuperar ejecuciones, revisar/ajustar/aprobar/rechazar resultados y consultar el historial de rutas y contribuciones de agentes |                    |
| sesion_14_forense          | [x]     | Competición optativa entre estimadores conservador y agresivo, síntesis de horquilla en días de ingeniero y penalización de confianza según divergencia |                    |
| sesion_14_forense          | [x]     | Guardas optativas para `save_estimate`: permisos por agente, identidad de ejecución, aprobación humana antes de la acción irreversible y sink demostrativo en memoria |                    |
| sesion_14_forense          | [x]     | Registro auditable de acciones diferidas o denegadas con digest y argumentos redactados; la demostración no añade persistencia duradera ni aislamiento del sistema operativo |                    |
| sesion_14_forense          | [x]     | Transcripciones de casos límite y reproducciones de fallos de enrutamiento, colisión de estado paralelo y reanudación con un thread distinto, con pruebas focalizadas |                    |
