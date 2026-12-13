<div align="center">

# 🤖 Multi-Tenant Agentic RAG

**Pregunta a tus documentos. Obtén respuestas con contexto y fuentes.**

Un proyecto de aprendizaje que combina búsqueda semántica, IA generativa y
un agente para explorar cómo construir un servicio RAG para múltiples empresas.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![Gemini](https://img.shields.io/badge/IA-Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Qdrant](https://img.shields.io/badge/Vectores-Qdrant-DC244C)
![Weaviate](https://img.shields.io/badge/Cloud-Weaviate-00A98F)
![Redis](https://img.shields.io/badge/Cach%C3%A9-Redis-DC382D?logo=redis&logoColor=white)
![LangGraph](https://img.shields.io/badge/Agente-LangGraph-1C3C3C)

[Inicio rápido](#-inicio-rápido) · [API](#-api) · [Arquitectura](#-cómo-funciona) · [Seguridad](#-seguridad-y-limitaciones)

</div>

---

## ✨ ¿Qué hace?

- **Ingiere documentos PDF**: extrae su texto, lo divide en fragmentos y genera embeddings con Gemini.
- **Busca por significado**: recupera fragmentos relevantes en la base vectorial configurada, filtrados por el identificador de empresa. Localmente usa Qdrant; el despliegue puede usar Weaviate Cloud.
- **Responde con contexto**: Gemini genera una respuesta a partir de los documentos recuperados y devuelve sus nombres como fuentes.
- **Orquesta un agente**: LangGraph dirige la consulta a la búsqueda de documentos o a una herramienta de auditoría simulada.
- **Reutiliza respuestas**: Redis guarda temporalmente las respuestas por empresa, pregunta y rol.
- **Ofrece una interfaz web**: permite seleccionar empresa y rol, subir un PDF y conversar desde el navegador.
- **Gestiona documentos por empresa**: muestra los fragmentos guardados y permite borrar un documento o limpiar la empresa seleccionada.
- **Expone una API interactiva**: FastAPI ofrece documentación y pruebas manuales desde el navegador.

> **Proyecto de demostración:** las cabeceras de empresa y rol no están autenticadas. No lo uses con datos sensibles ni como sistema multi-tenant de producción. Consulta [seguridad y limitaciones](#-seguridad-y-limitaciones).

## 🧭 Cómo funciona

```text
PDF → Extracción y fragmentación → Embeddings de Gemini → Base vectorial configurada
                                                             │
Pregunta → Caché Redis → Agente LangGraph → Búsqueda filtrada ┘
                                  │
                                  └─→ Auditoría simulada

Documentos recuperados + pregunta → Gemini → Respuesta y fuentes
```

### 🔀 Flujo de decisión del agente

```text
                    ┌─ Sí existe ─→ Devolver respuesta guardada
                    │
Pregunta → Redis ───┤
                    │
                    └─ No existe ─→ Agente
                                      │
                                      ├─ Pregunta sobre documentos
                                      │      └─ Buscar documentos → Gemini responde
                                      │
                                      └─ Pregunta sobre auditoría
                                             ├─ admin → Mostrar auditoría simulada
                                             └─ user  → Denegar acceso
```

1. **FastAPI** recibe los PDF y las preguntas, junto con el identificador de empresa.
2. **Ingesta:** extrae el texto del PDF, lo divide en fragmentos y usa Gemini para convertir cada fragmento en un vector.
3. **La base vectorial configurada** guarda los fragmentos, sus vectores y datos como el nombre del archivo y la empresa. Localmente se usa Qdrant; el despliegue puede usar Weaviate. **No se guarda el PDF completo** en este flujo.
4. **LangGraph y Gemini** determinan si la pregunta debe ir a la búsqueda de documentos o a la herramienta de auditoría simulada.
5. **Búsqueda RAG:** para una pregunta sobre documentos, se vectoriza la pregunta y la base configurada busca hasta cuatro fragmentos similares, filtrados por empresa. Gemini usa esos fragmentos para responder.
6. **Redis** guarda la respuesta durante una hora. Si llega la misma pregunta para la misma empresa y rol, con la misma revisión, puede devolverla sin llamar al agente ni buscar otra vez.

## 🧰 Tecnologías

| Herramienta | Función |
| --- | --- |
| **FastAPI** | API HTTP y documentación interactiva |
| **Google Gemini** | Embeddings, selección de herramienta y generación de respuestas |
| **LangGraph** | Flujo del agente |
| **Qdrant** | Almacenamiento vectorial local con Docker |
| **Weaviate Cloud** | Alternativa vectorial para el despliegue público |
| **Redis** | Caché de respuestas |
| **Docker Compose** | Servicios locales de Qdrant y Redis |

## 🚀 Inicio rápido

### Requisitos

- Python 3.10 o superior.
- Docker y Docker Compose.
- Una clave válida de la API de Gemini, con acceso a los modelos configurados y cuota disponible.

### 1. Clonar el repositorio

```powershell
git clone https://github.com/CarlosFreitasING/multi-tenant-agentic-rag.git
cd multi-tenant-agentic-rag
```

### 2. Preparar el entorno de Python

En PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Configurar la clave

```powershell
Copy-Item .env.example .env
```

Edita `.env` y añade tu clave en `GEMINI_API_KEY`. Las direcciones predeterminadas de Qdrant y Redis funcionan cuando la API se ejecuta en tu equipo.

**Nunca compartas ni subas tu clave.** `.env` y sus variantes están excluidos de Git; `.env.example` es únicamente una plantilla sin clave.

### 4. Iniciar los servicios y la API

```powershell
docker compose up -d
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Abre **[http://127.0.0.1:8000/](http://127.0.0.1:8000/)** para usar la interfaz o **[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)** para explorar la API. En local, Qdrant y Redis se publican solo en `localhost`.

En la interfaz, escribe un identificador como `empresa_a`, selecciona el rol de demostración, sube un PDF y haz preguntas. En la pestaña **Documentos en Qdrant** puedes ver sus fragmentos o borrarlos tras confirmar. El identificador no crea una cuenta. El historial se guarda en el navegador, separado por empresa y rol; no se envía al agente como contexto y se puede borrar desde la interfaz. Es visible para quien tenga acceso a ese navegador, así que no lo uses con información sensible.

La pestaña **Guía paso a paso** muestra la guía de pruebas dentro de la interfaz. El nombre de la pestaña de documentos refleja el proveedor vectorial activo.

La carpeta `documentos_ejemplo/` contiene dos PDF ficticios para `empresa_a` y dos para `empresa_b`. Selecciona el identificador correspondiente antes de subir cada archivo.

### Preparación para Vercel

Vercel puede ejecutar el backend FastAPI; `vercel.json` incluye la interfaz, la guía y los PDF de ejemplo. La aplicación selecciona el almacén vectorial mediante `VECTOR_DB_PROVIDER`: `qdrant` (predeterminado, local) o `weaviate` (remoto). En Vercel configura `VECTOR_DB_PROVIDER=weaviate`, `WEAVIATE_URL`, `WEAVIATE_API_KEY`, `GEMINI_API_KEY`, `REDIS_URL` y `PUBLIC_DEMO_TENANTS=empresa_a,empresa_b`. Elimina `PUBLIC_DEMO_TENANT` si estaba configurada. No guardes credenciales en el repositorio ni en el código del navegador.

Los contenedores de `docker-compose.yml` siguen siendo para desarrollo local y Qdrant continúa disponible para practicar con Docker. Para el despliegue sin añadir método de pago a Qdrant Cloud, se puede usar [Weaviate Cloud Free](https://docs.weaviate.io/cloud/manage-clusters/create) para vectores y [Upstash Redis Free](https://upstash.com/docs/redis/overall/billing) para la caché; revisa siempre las condiciones vigentes antes de crear recursos. Gemini genera los embeddings y Weaviate almacena los vectores que recibe.

Con `PUBLIC_DEMO_TENANTS=empresa_a,empresa_b`, la interfaz muestra un selector y el backend solo acepta esos identificadores. Esto demuestra el aislamiento de búsquedas por empresa, pero no es autenticación: cualquier visitante puede cambiar entre ambas y consultar, subir o borrar sus documentos. Usa solo archivos ficticios. Para volver a una sola empresa fija, configura `PUBLIC_DEMO_TENANT=demo` y elimina `PUBLIC_DEMO_TENANTS`. Esta demo no aplica límites de uso por visitante: al agotarse una cuota, algunas solicitudes pueden fallar. Las cuotas gratuitas no son un tope de gasto si activas facturación; revisa también los límites y condiciones de Vercel, Weaviate, Upstash y Gemini.

Para detener los contenedores cuando termines:

```powershell
docker compose down
```

Los volúmenes de datos se conservan; `docker compose down -v` también los elimina.

## 📡 API

| Método | Ruta | Descripción |
| --- | --- | --- |
| `GET` | `/health` | Comprueba la conexión con la base vectorial seleccionada y Redis. |
| `POST` | `/ingest` | Recibe un PDF y lo asocia al `X-Tenant-ID` indicado. |
| `POST` | `/query` | Responde una pregunta para el `X-Tenant-ID` indicado. |
| `GET` | `/documents` | Lista los archivos y fragmentos de la empresa indicada. |
| `DELETE` | `/documents/file` | Borra los fragmentos de un nombre de archivo de la empresa indicada. Recibe `{"filename": "archivo.pdf"}`. |
| `DELETE` | `/documents` | Borra todos los fragmentos de la empresa indicada. |

### Prueba rápida desde `/docs`

1. Abre `POST /ingest`, pulsa **Try it out**, indica `empresa_a` como `X-Tenant-ID` y selecciona un PDF de prueba con texto.
2. Abre `POST /query`, utiliza el mismo identificador y envía:

   ```json
   {
     "question": "¿Qué información contiene el documento?"
   }
   ```

3. Consulta la respuesta, las fuentes y el campo `cached`. Si repites exactamente la pregunta, puede responderse desde la caché.

`X-User-Role` es opcional: por defecto se trata como `user`; el valor `admin` permite acceder a la herramienta de auditoría **simulada** cuando el agente la selecciona. Esta cabecera no constituye autenticación.

## 🧪 Pruebas

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Las pruebas simulan las llamadas a Gemini; no sustituyen una prueba de integración con el servicio real.

## 🔒 Seguridad y limitaciones

- **Sin autenticación ni autorización reales:** cualquiera con acceso a la API puede cambiar `X-Tenant-ID` o indicar el rol `admin`. El filtrado por tenant en la base vectorial no basta para garantizar aislamiento entre empresas.
- **Privacidad y costes:** los textos y nombres de los documentos, las preguntas y los fragmentos recuperados pueden enviarse a Google. Utiliza solo contenido que tengas permiso para compartir; las llamadas pueden consumir cuota o generar costes.
- **Respuestas generadas:** las fuentes identifican los archivos recuperados, pero no garantizan que cada afirmación sea correcta.
- **Selección de herramienta:** Gemini puede interpretar incorrectamente la pregunta; el agente no garantiza clasificar todas las solicitudes de auditoría.
- **Alcance actual:** la auditoría es ficticia, no hay memoria de conversación y volver a ingerir un PDF crea nuevos puntos.
- **Historial local:** preguntas, respuestas y fuentes se guardan en el navegador, no en el servidor; borrar el historial local no borra documentos ni entradas de Redis.
- **Gestión de documentos:** borrar un nombre elimina todas las subidas con ese mismo nombre para la empresa; la base vectorial no almacena el PDF original ni el orden de sus fragmentos. El borrado no modifica archivos locales ni el historial del navegador.
- **Caché:** la coincidencia depende del texto de la pregunta, no de su significado. Si Redis falla durante la invalidación tras una ingesta, una respuesta anterior podría reaparecer hasta que caduque.

## 📚 Más información

La [guía del proyecto](GUIA_DEL_PROYECTO.md) explica paso a paso la infraestructura, la ingesta, el flujo RAG, la caché y el agente.
