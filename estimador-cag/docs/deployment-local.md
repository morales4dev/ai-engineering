# Despliegue local con Compose

El Compose de desarrollo (`docker-compose.yml`) se conserva sin cambios: publica
FastAPI, Redis y Postgres para facilitar la depuración. Para el modo estricto,
usa `docker-compose.production.yml`: Streamlit es el único servicio publicado
al host. FastAPI, Redis y Postgres solo se alcanzan dentro de la red de Compose.

FastAPI y Streamlit se construyen como imágenes de aplicación separadas. Ambas
usan Python 3.11 slim; cada contenedor ejecuta un solo proceso. El contenedor
Streamlit llama a FastAPI mediante `http://ai-service:8000`, no mediante
`localhost`.

## Arranque

Desde `estimador-cag/`:

```bash
if [ ! -f .env ]; then
  cp .env.example .env
fi
```

Si ya tienes `.env`, **no lo sobrescribas**: añade o actualiza las variables
necesarias. Configura al menos una clave del proveedor LLM, `AI_SERVICE_TOKEN`
(genera un valor aleatorio con `openssl rand -hex 32`), y las claves de API que
uses para los endpoints RAG. No publiques `.env`; el `.gitignore` raíz ya lo
excluye. La clave del proveedor LLM solo se inyecta en el contenedor FastAPI.

```bash
docker compose -f docker-compose.production.yml build
docker compose -f docker-compose.production.yml up
```

La interfaz queda disponible en <http://localhost:8501>. El puerto se enlaza a
la interfaz loopback del host. **No arranques este Compose a la vez que el
Compose de desarrollo**: ambos usan los mismos volúmenes persistentes de
Postgres y Redis. Alterna entre ellos; `docker compose down` conserva los datos:

```bash
# Pasar de desarrollo a estricto
docker compose down
docker compose -f docker-compose.production.yml up

# Volver a desarrollo
docker compose -f docker-compose.production.yml down
docker compose up
```

## Comprobaciones

1. **Servicios y salud**

   ```bash
   docker compose -f docker-compose.production.yml ps
   ```

   Deben aparecer `streamlit`, `ai-service`, `postgres` y `redis` en ejecución;
   los cuatro tienen healthcheck.

2. **Streamlit responde desde el host**

   ```bash
   curl -fsS http://localhost:8501/_stcore/health
   curl -I http://localhost:8501
   ```

3. **Solo Streamlit publica un puerto**

   `docker compose ... ps` debe mostrar únicamente `127.0.0.1:8501` publicado.
   Desde el host, FastAPI y las bases de datos no deben responder:

   ```bash
   curl --max-time 3 http://localhost:8000/health
   ```

   Que esta última llamada falle es el resultado esperado. Dentro de la red,
   Streamlit sí alcanza FastAPI mediante `ai-service:8000`.

4. **Estimación end-to-end**

   Lanza una estimación desde Streamlit. La petición debe incluir
   `X-Service-Token`; FastAPI valida ese token antes de procesar las rutas y
   conserva además las claves `X-API-Key` específicas de algunos endpoints.
   `/health` y la documentación quedan exentos del token; el endpoint de salud
   no llama al LLM.

5. **Persistencia tras reiniciar**

   ```bash
   docker compose -f docker-compose.production.yml down
   docker compose -f docker-compose.production.yml up -d
   docker compose -f docker-compose.production.yml ps
   ```

   Las estimaciones, el índice vectorial y la caché se conservan en los
   volúmenes con nombre. No uses `down -v` salvo que quieras borrarlos.

Este Compose reduce la superficie de red para el ejercicio local; no es por sí
solo una configuración de producción cloud (por ejemplo, no añade TLS ni un
gestor de secretos).
