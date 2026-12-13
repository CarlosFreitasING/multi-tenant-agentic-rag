# Guía paso a paso: microservicio RAG

Este documento registra lo que vamos construyendo y por qué. Iremos
actualizándolo a medida que avancemos.

## Objetivo del proyecto

Construir un servicio en Python que responda preguntas usando documentos
como fuente de información. En términos simples, RAG significa que el
sistema primero **busca información relevante** y después se la proporciona
a un modelo de inteligencia artificial para ayudarlo a responder.

La idea es que sea **multi-tenant**: distintos clientes compartirán el
servicio, pero sus datos deberán permanecer separados. Esa separación todavía
no está implementada.

### Tecnologías previstas

| Tecnología | Para qué la usaremos |
| --- | --- |
| FastAPI | Crear la API que recibirá las solicitudes. |
| Qdrant | Guardar y buscar vectores que representan fragmentos de documentos. |
| Redis | Guardar datos de acceso rápido, como caché y memoria de conversación. |
| Gemini (`google-genai`) | Acceder a los modelos de Google mediante su librería oficial. |
| LangGraph | Organizar los pasos del flujo de trabajo de la aplicación. |
| Docker Compose | Levantar y administrar los servicios locales necesarios. |

## Fase 1: infraestructura local

En esta fase creamos la infraestructura para desarrollar: un contenedor de
Qdrant y otro de Redis. **Aún no creamos la API, el flujo RAG, la caché ni
la separación entre clientes.**

### Paso 1: ¿qué son Docker y Docker Compose?

Docker permite ejecutar programas en **contenedores**, entornos aislados que
incluyen lo necesario para que una aplicación funcione. Una **imagen** es
como una plantilla; un **contenedor** es una instancia en ejecución creada a
partir de esa plantilla.

Docker Compose permite describir varios servicios en un solo archivo y
levantarlos juntos. Aquí lo usamos para iniciar Qdrant y Redis sin tener que
instalarlos manualmente en Windows.

### Paso 2: crear `docker-compose.yml`

Este archivo le dice a Docker Compose qué servicios crear, qué imágenes
usar, qué puertos publicar y dónde guardar los datos.

```yaml
services:
  qdrant:
    image: qdrant/qdrant:v1.15.5
    ports:
      - "127.0.0.1:6333:6333"
    volumes:
      - qdrant_data:/qdrant/storage

  redis:
    image: redis:7.4-alpine
    command: redis-server --appendonly yes
    ports:
      - "127.0.0.1:6379:6379"
    volumes:
      - redis_data:/data

volumes:
  qdrant_data:
  redis_data:
```

#### `services`

Es la lista de programas que Compose administrará. Tenemos dos servicios:

- **`qdrant`**: una base de datos vectorial. Guarda vectores, que son
  listas de números que pueden representar el significado de un texto.
  Más adelante podremos buscar fragmentos relacionados con una pregunta.
- **`redis`**: una base de datos que trabaja principalmente en memoria y
  permite acceder rápidamente a datos. Más adelante la usaremos para caché
  y memoria; por ahora solo está funcionando como servicio.

#### `image`

Indica la imagen que Docker utilizará para crear cada contenedor.

- `qdrant/qdrant:v1.15.5`: imagen de Qdrant con la etiqueta de versión
  `v1.15.5`.
- `redis:7.4-alpine`: imagen de Redis de la serie `7.4`, basada en Alpine
  Linux, una distribución pequeña.

Si las imágenes no están disponibles en el equipo, Docker las descarga.

#### `ports`: ¿qué es un puerto?

Un **puerto de red** es un número que ayuda a dirigir una conexión al
programa correcto dentro de una máquina. Como analogía, si la dirección es
la de un edificio, el puerto es el número de la puerta.

Los contenedores tienen su propia red. La sección `ports` publica un puerto
del contenedor para que podamos acceder desde nuestro equipo. Por ejemplo:

```yaml
- "127.0.0.1:6333:6333"
```

Se lee como:

1. `127.0.0.1`: escuchar solo en el propio equipo, también llamado
   `localhost`.
2. Primer `6333`: puerto publicado en nuestro equipo.
3. Segundo `6333`: puerto de Qdrant dentro del contenedor.

Así, una aplicación ejecutada en nuestro equipo puede acceder a Qdrant en
`http://localhost:6333`. Redis sigue el mismo patrón con el puerto `6379`:
`localhost:6379`. Los puertos permiten que nuestra futura aplicación local
distinga y alcance ambos servicios.

No siempre es necesario publicar puertos: si la aplicación también se
ejecutara dentro de la red de Compose, podría conectarse usando los nombres
de servicio, por ejemplo `qdrant:6333` y `redis:6379`. En esta fase los
publicamos para facilitar las pruebas y el desarrollo desde el equipo.
`127.0.0.1` evita exponerlos directamente a otros equipos de la red.

#### `volumes`: ¿cómo se conservan los datos?

Un contenedor puede detenerse y eliminarse. Si los datos se guardan solo
dentro de su sistema de archivos, pueden perderse al eliminar el contenedor.
Un **volumen de Docker** es un espacio de almacenamiento administrado por
Docker, independiente del ciclo de vida de un contenedor.

En cada servicio conectamos un volumen con una carpeta interna:

```yaml
volumes:
  - qdrant_data:/qdrant/storage
```

Esto conecta el volumen llamado `qdrant_data` con la carpeta donde Qdrant
guarda sus datos. De forma similar, `redis_data:/data` conecta el volumen de
Redis con su carpeta de datos. La sección `volumes` al final del archivo
declara ambos volúmenes para que Compose los administre.

Así los datos escritos en esas carpetas pueden sobrevivir al reinicio o
recreación de los contenedores y también a `docker compose down` normal.
Esto **no es una copia de seguridad**: borrar los volúmenes, por ejemplo con
`docker compose down -v`, o perder el almacenamiento de Docker puede borrar
los datos.

#### `command` en Redis

```yaml
command: redis-server --appendonly yes
```

Este comando arranca Redis con la persistencia **AOF** activada. Redis
registra operaciones de escritura en archivos dentro de `/data`, que está
conectado al volumen `redis_data`. Así puede recuperar datos después de
reiniciarse. La persistencia no garantiza que nunca se pierda la escritura
más reciente ante un fallo brusco; para datos importantes se necesitan
copias de seguridad y una configuración adecuada.

### Paso 3: crear `.env.example`

Es una plantilla con las variables de configuración que prevemos usar:

| Variable | Significado |
| --- | --- |
| `GEMINI_API_KEY` | Clave para autenticarse con la API de Gemini. |
| `QDRANT_URL` | Dirección de Qdrant desde una aplicación que corre en el equipo: `http://localhost:6333`. |
| `REDIS_URL` | Dirección de Redis desde el equipo: `redis://localhost:6379`. |

Una variable de entorno permite configurar la aplicación sin escribir estos
valores directamente en el código. El archivo `.env.example` es solo una
plantilla; la aplicación lee variables del entorno y, si existe, de `.env`. La
clave real debe mantenerse fuera de archivos compartidos o subidos a Git;
una plantilla compartida debería dejarla vacía. Las direcciones `localhost`
se refieren al equipo donde se ejecuta la aplicación: dentro de otro
contenedor habría que configurar las direcciones apropiadas.

### Paso 4: crear `requirements.txt`

Este archivo enumera las bibliotecas de Python que esperamos usar:

- `fastapi`: construcción de la API.
- `uvicorn[standard]`: servidor para ejecutar la aplicación FastAPI.
- `qdrant-client`: comunicación de Python con Qdrant.
- `redis`: comunicación de Python con Redis.
- `google-genai`: librería oficial de Google para Gemini.
- `langgraph`: organización del flujo de la aplicación.
- `python-dotenv`: lectura de variables desde un archivo `.env` local.
- `pypdf`: extracción de texto de archivos PDF.
- `python-multipart`: recepción de archivos mediante formularios en FastAPI.
- `httpx`: comunicación HTTP y manejo de errores de conexión.
- `typing-extensions`: tipos compatibles con Python 3.10.

Crear el archivo **no instala** las bibliotecas. Podemos instalarlas en un
entorno virtual con `python -m pip install -r requirements.txt`. Por ahora no fijamos versiones,
por lo que instalaciones en fechas diferentes podrían resolver versiones
distintas.

### Paso 5: levantar y comprobar los servicios

Desde la carpeta del proyecto, con Docker ejecutándose:

```powershell
docker compose up -d
docker compose ps
docker compose exec -T redis redis-cli ping
Invoke-WebRequest -Uri "http://localhost:6333/healthz" -UseBasicParsing
```

- `up -d` crea e inicia los servicios en segundo plano.
- `ps` muestra su estado y los puertos publicados.
- El comando de Redis debe responder `PONG`.
- La petición a Qdrant debe devolver HTTP `200` si está listo.

En la comprobación inicial ambos contenedores arrancaron, Redis respondió
`PONG` y Qdrant respondió HTTP `200`.

Para detener y eliminar los contenedores sin borrar sus volúmenes:

```powershell
docker compose down
```

Para volver a levantarlos: `docker compose up -d`.

## Fase 2: primera API con FastAPI

Ahora agregamos una aplicación pequeña que comprueba si Qdrant y Redis
responden. Todavía no procesa documentos ni llama a Gemini.

### Archivos nuevos

- `app/__init__.py`: identifica `app` como paquete de Python.
- `app/config.py`: lee las variables del entorno y, si existe, el archivo
  `.env` de la carpeta principal. Las variables ya definidas en el entorno
  tienen prioridad. Si no se indican las direcciones, usa `localhost:6333`
  para Qdrant y `localhost:6379` para Redis.
- `app/main.py`: crea la aplicación FastAPI y el endpoint `/health`.
- `tests/test_health.py`: comprueba los resultados de la ruta para servicios
  disponibles y no disponibles.
- `.gitignore`: indica a Git que no incluya `.env`, el entorno virtual y
  archivos temporales de Python. No protege claves incluidas en otros
  archivos, como `.env.example`.

La clave de Gemini se lee si está disponible, pero no se necesita para
`/health`. La clave local se coloca en `.env`, que está incluido en
`.gitignore`; `.env.example` debe mantenerla vacía. Si una clave estuvo
expuesta, revócala y sustitúyela por una nueva en `.env`. Reinicia el
servidor después de cambiarla. Una variable ya definida en el entorno tiene
prioridad sobre el archivo.

### ¿Cómo funciona `/health`?

Un **endpoint** es una dirección de nuestra API que realiza una tarea.
`GET /health` recibe una petición de lectura y comprueba los dos servicios:

1. Se conecta a Qdrant y solicita la lista de colecciones.
2. Envía un `PING` a Redis y comprueba su respuesta.
3. Si ambos responden, devuelve código HTTP `200` y:

   ```json
   {"status":"ok","services":{"qdrant":"ok","redis":"ok"}}
   ```

4. Si alguno falla, devuelve HTTP `503` e indica qué servicio presenta el
   problema. `503` significa que el servicio no está disponible en ese momento.

### Preparación y ejecución en Windows

En este equipo, `python` apunta a Python 3.7; usamos explícitamente Python
3.10 para el entorno virtual:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

En otra terminal, o en el navegador, abre `http://127.0.0.1:8000/health`.
También puedes probarlo con:

```powershell
Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Para detener el servidor iniciado en la terminal, pulsa `Ctrl+C`.

## Fase 3: subida e ingesta de PDFs

Agregamos `POST /ingest`, un endpoint que recibe un PDF y lo prepara para
búsquedas posteriores. La búsqueda y las respuestas RAG aún no están
implementadas.

### ¿Qué ocurre al subir un PDF?

1. FastAPI recibe el archivo y la cabecera obligatoria `X-Tenant-ID`, que
   identifica la empresa indicada por quien hace la petición.
2. `app/ingestion.py` extrae el texto con `pypdf`. Si el archivo es inválido,
   está protegido o no contiene texto extraíble, devuelve un error `422`.
   Los PDFs que son solo imágenes necesitarían OCR, que aún no tenemos.
3. El texto se divide en fragmentos de hasta 500 caracteres. Entre fragmentos
   consecutivos se repiten 50 caracteres para conservar parte del contexto.
4. El SDK `google-genai` envía cada fragmento a Gemini para generar un
   **embedding**: una lista de números que representa su contenido. Se envía
   una petición por fragmento y se usan vectores de 768 dimensiones.
5. Se guardan los vectores en la colección `company_docs` de Qdrant. Cada
   punto incluye el texto, el nombre del archivo y el `tenant_id`.

Usamos `gemini-embedding-2`, con tu confirmación, porque Google retiró
`text-embedding-004` de la API de Gemini el 14 de enero de 2026. Para este
modelo, Google recomienda dar formato al documento como
`title: {nombre} | text: {fragmento}`; más adelante tendremos que usar el
formato correspondiente para las preguntas. Fuente: [documentación de
embeddings de Google](https://ai.google.dev/gemini-api/docs/embeddings).

**Importante sobre privacidad:** el texto de cada fragmento y el nombre del
archivo se envían a Google. Utiliza únicamente documentos que tengas permiso
para compartir con ese servicio. Las llamadas pueden consumir cuota o
generar costes. Las pruebas automáticas usan PDFs ficticios y simulan Gemini:
no envían documentos ni claves a Google.

**Importante sobre multi-tenant:** el `tenant_id` guarda una etiqueta por
empresa, pero cualquiera puede escribir una cabecera con otro identificador.
Esto por sí solo **no garantiza aislamiento**. Antes de usar datos reales,
necesitaremos autenticar a cada cliente, asociarlo a su empresa y aplicar
obligatoriamente el filtro de empresa en todas las búsquedas y operaciones.
La configuración actual es solo para experimentar en local.

### Cómo probar manualmente

Con Docker y FastAPI funcionando, y una clave válida configurada:

Si ya tenías el entorno creado antes de esta fase, instala las nuevas
dependencias con `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

1. Abre `http://127.0.0.1:8000/docs`.
2. Abre `POST /ingest` y pulsa **Try it out**.
3. En `X-Tenant-ID`, escribe `empresa_a`. Selecciona un PDF de prueba con
   texto y pulsa **Execute**.
4. Repite con otro PDF de prueba y `empresa_b`.

Si la ingesta funciona, recibirás `status`, `filename`, `tenant_id` y el
número de `chunks`. Si Gemini o Qdrant fallan, se devuelve `503`; no se
devuelve un resultado de éxito. Subir de nuevo un documento crea puntos
nuevos: todavía no hay detección de duplicados.

Para ejecutar las pruebas locales sin llamar a Gemini:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Fase 4: búsqueda y respuesta RAG

Agregamos `POST /query`, que recibe una pregunta en JSON y la cabecera
`X-Tenant-ID`. Su objetivo es buscar fragmentos de la empresa indicada y
usarlos como contexto para responder.

### ¿Cómo funciona?

1. `app/main.py` valida que la pregunta y la cabecera no estén vacías.
2. `app/retrieval.py` convierte la pregunta en un vector de 768 dimensiones
   con `gemini-embedding-2`. Para preguntas usamos el formato recomendado
   `task: question answering | query: ...`.
3. Qdrant busca hasta cuatro fragmentos con un filtro obligatorio que exige
   que `tenant_id` coincida con la cabecera. También comprobamos los datos
   devueltos antes de enviarlos a Gemini.
4. Los fragmentos encontrados y la pregunta se envían a
   `gemini-3.5-flash-lite`, con una instrucción para responder únicamente
   usando el contexto y citar los nombres de los archivos.
5. La respuesta incluye `answer` y `sources`. La lista de fuentes contiene
   los archivos recuperados; la aplicación también los añade al final de la
   respuesta. No garantiza que cada afirmación del modelo sea correcta.

El código compartido que pide embeddings está en `app/embeddings.py`; lo
usan tanto la ingesta como las preguntas. Usamos `gemini-3.5-flash-lite` con
tu confirmación porque Google [redirige las peticiones del modelo anterior
`gemini-2.5-flash`](https://ai.google.dev/gemini-api/docs/deprecations) a ese
reemplazo.

Si la colección todavía no existe o no hay fragmentos de la empresa, la API
devuelve un mensaje de que no encuentra información y una lista de fuentes
vacía; no llama al modelo de generación. Si falla Gemini o Qdrant, devuelve
`503`. La instrucción al modelo reduce el riesgo de inventar, pero **no
garantiza** respuestas fieles ni impide toda manipulación mediante documentos.
Por ahora no aplicamos un umbral de similitud: el modelo debe decidir si el
contexto recuperado es suficiente.

**Aislamiento:** filtrar por `tenant_id` evita recuperar los puntos de otra
empresa cuando se indica la empresa correcta. Sin embargo, la cabecera aún
no está autenticada: una persona podría escribir el identificador de otra
empresa. No es seguro para datos reales hasta implementar autenticación y
autorización.

**Privacidad y costes:** la pregunta y los fragmentos recuperados se envían
a Google. La generación también puede consumir cuota o tener costes según el
modelo y el nivel de facturación. Usa solo información que puedas compartir.

### Probar desde la documentación de la API

Después de subir PDFs de prueba con empresas diferentes:

1. Abre `http://127.0.0.1:8000/docs` y busca `POST /query`.
2. Pulsa **Try it out**, escribe `empresa_a` en `X-Tenant-ID` y usa, por
   ejemplo, `{"question": "¿Qué dice el documento?"}` como cuerpo.
3. Pulsa **Execute** y revisa `answer` y `sources`.
4. Repite con `empresa_b`; sus resultados deben proceder solo de sus propios
   documentos. Un identificador sin documentos recibirá `sources: []`.

Las pruebas automáticas usan textos ficticios, Qdrant en memoria y respuestas
de Gemini simuladas. No sustituyen una prueba de Gemini real con tu clave.

## Fase 5: caché de respuestas con Redis

Agregamos `app/cache.py` para guardar temporalmente respuestas de `/query`.
Esto no es todavía memoria de conversación: cada pregunta sigue tratándose
de forma independiente.

### ¿Cómo funciona?

1. `/query` recibe la empresa y la pregunta. Antes de buscar en Qdrant,
   comprueba si Redis ya tiene una respuesta para esa combinación exacta.
2. Si la encuentra, devuelve `answer`, `sources` y `cached: true`, sin
   buscar de nuevo ni llamar a Gemini.
3. Si no la encuentra, ejecuta el flujo RAG normal y devuelve
   `cached: false`. Si la consulta funciona, guarda su respuesta en Redis.
4. Cada respuesta guardada tiene un **TTL** de 3600 segundos: Redis la
   elimina al vencer una hora. Leerla no reinicia ese contador.

Se genera un hash SHA-256 de la pregunta para formar la clave y otro del
identificador de empresa para mantener separadas las entradas. Un hash es
una representación de longitud fija; no es una contraseña ni cifrado. Las
preguntas se comparan exactamente después de quitar espacios al principio y
al final: cambios de mayúsculas o de redacción producen otra clave. Las
respuestas y fuentes se guardan en Redis, por lo que también necesitan
protección si se usan datos sensibles.

### ¿Qué pasa si subimos otro PDF?

Después de una ingesta exitosa, se cambia en Redis una **revisión** de esa
empresa. Las consultas posteriores usan esa revisión para formar las claves
y dejan de reutilizar las respuestas anteriores. Las respuestas viejas
permanecen en Redis solo hasta que vence su propio TTL. Una empresa no
invalida la caché de otra.

Si Redis falla, el sistema registra una advertencia y continúa sin caché; no
debería impedir una consulta ni una ingesta. Existe una limitación: si
Redis falla precisamente durante la invalidación tras subir un documento,
una respuesta antigua podría volver a aparecer cuando Redis se recupere,
hasta que venza su TTL. Esta solución es para prácticas locales, no una
garantía de coherencia para producción.

### Cómo comprobarlo

1. Con Redis y la API activos, realiza una consulta en `POST /query`.
2. Repite exactamente la misma pregunta con el mismo `X-Tenant-ID`: la
   primera respuesta indicará `cached: false` y la segunda `cached: true`.
3. Cambia la pregunta o la empresa: será una entrada diferente.

Si ya hiciste esa misma consulta antes, la primera podría aparecer como
`cached: true` hasta que expire o se invalide. Las pruebas automáticas
simulan Redis y Gemini; también se puede comprobar Redis real sin enviar
documentos a Google. En `/health`, Redis sigue siendo una dependencia
comprobada: si está caído, ese endpoint devuelve `503`, aunque `/query`
intente continuar sin caché.

## Fase 6: agente y permisos simulados con LangGraph

Agregamos `app/agent.py`. LangGraph organiza la consulta en pasos:

1. Si `/query` no encuentra una respuesta en caché, Gemini selecciona una
   de dos herramientas según la pregunta. La selección usa la API de Gemini
   y puede consumir cuota.
2. `search_docs` llama al RAG que ya teníamos en `app/retrieval.py`: busca
   documentos de la empresa y genera una respuesta.
3. `get_system_audit` devuelve un mensaje **ficticio** de auditoría. El
   grafo solo llega a esa herramienta cuando el rol es `admin`; además, la
   propia función vuelve a comprobarlo.
4. Si se selecciona la auditoría y el rol no es `admin`, el grafo devuelve
   un mensaje educado de acceso denegado.

Gemini solo propone el nombre de la herramienta: el código decide si puede
ejecutarla. La empresa y el rol se toman de la petición, no de argumentos
propuestos por el modelo. Si Gemini no selecciona una herramienta válida,
se devuelve un error `503`.

### Cambios en archivos existentes

- En `app/main.py`, `/query` lee la nueva cabecera `X-User-Role` y llama al
  agente. Si la cabecera falta o no es exactamente `admin`, se trata como
  usuario normal. El formato de respuesta sigue incluyendo `answer`, `sources`
  y `cached`.
- En `app/cache.py`, la clave de la respuesta ahora incluye el rol, además
  de la empresa, la revisión y la pregunta. Así una respuesta de administrador
  no se reutiliza para un usuario normal. Las entradas antiguas que no
  incluían el rol dejan de utilizarse y vencen por su TTL.
- `app/ingestion.py` y `app/retrieval.py` no se modificaron.

### Limitaciones de seguridad importantes

Esto es **solo una demostración local**, no control de acceso real. Cualquiera
que pueda llamar a la API puede escribir `X-User-Role: admin` o cambiar el
`X-Tenant-ID`. Para datos reales hacen falta autenticación y autorización
que asignen empresa y rol de forma confiable.

El modelo interpreta la pregunta para elegir una herramienta y puede
equivocarse. La comprobación de rol protege la herramienta de auditoría
simulada, pero no clasifica ni protege datos sensibles que se hayan subido
como documentos normales. No uses este mecanismo como frontera de seguridad.

### Prueba manual

En `http://127.0.0.1:8000/docs`, abre `POST /query`, indica un
`X-Tenant-ID` y pregunta por los registros de auditoría del sistema:

- Sin `X-User-Role` o con valor `user`, debería denegar el acceso.
- Con `X-User-Role: admin`, debería mostrar el mensaje de auditoría simulado.

Con Gemini real, la selección puede equivocarse y se envía la pregunta a
Google. Las pruebas automatizadas simulan esa selección para comprobar los
permisos sin enviar datos ni claves a Google.

## Fase 7: interfaz local e historial visible

La interfaz está en `app/static/`:

- `index.html` define los campos de empresa y rol, la subida de PDF y el chat.
- `style.css` controla su apariencia.
- `app.js` envía las peticiones y muestra las respuestas y sus fuentes.

En `app/main.py` añadimos la ruta `/` y el acceso a los archivos estáticos.
Los endpoints `/ingest` y `/query`, la ingesta y el RAG mantienen su
funcionamiento. No es necesario añadir otro contenedor: inicia la API como
antes y abre `http://127.0.0.1:8000/`.

### Cómo probarla

1. Inicia Qdrant y Redis con `docker compose up -d`.
2. Inicia la API con `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload`.
3. Abre `http://127.0.0.1:8000/`, indica un identificador como `empresa_a`
   y selecciona el rol de demostración.
4. Selecciona un PDF con texto y pulsa **Subir documento**. El navegador
   llama a `POST /ingest` con `X-Tenant-ID`.
5. Escribe una pregunta y pulsa **Enviar**. El navegador llama a
   `POST /query` con la pregunta, `X-Tenant-ID` y `X-User-Role`; la interfaz
   muestra la respuesta, las fuentes y si procede de la caché.

El identificador escrito no crea una empresa ni una cuenta real. El rol es
solo una simulación y las cabeceras no están autenticadas.

### Historial no significa memoria

Las preguntas, respuestas y fuentes se guardan en `localStorage` del
navegador, separadas por identificador de empresa y rol, para recuperarlas
al recargar en ese navegador. No se envían al agente como contexto: cada
pregunta sigue siendo independiente. No uses información sensible, ya que
quien acceda a ese navegador puede ver los datos guardados. **Borrar
historial** elimina la conversación local del identificador y rol
seleccionados, pero no borra documentos ni la caché de Redis.

Si el almacenamiento del navegador no está disponible, la interfaz avisa
y mantiene el historial solo mientras la página siga abierta.

## Fase 8: consultar y borrar documentos de una empresa

La pestaña **Documentos en Qdrant** permite consultar los nombres y los
fragmentos de texto de la empresa seleccionada. Debajo de cada fragmento
muestra su ID de Qdrant, empresa, archivo y dimensión del vector (768). La
pantalla no carga ni enseña los 768 valores del vector, para mantenerla legible.
No muestra el PDF original porque no se guarda en Qdrant. Tampoco se guardó la
posición original de cada fragmento, por lo que su orden en la interfaz puede
ser diferente.

Para borrar, hay dos opciones con confirmación:

1. **Borrar documento** elimina los fragmentos con ese nombre y empresa.
   Si se subió varias veces con el mismo nombre, se borran todas esas subidas.
2. **Limpiar empresa** elimina todos los fragmentos de la empresa seleccionada,
   sin borrar los de las demás empresas.

El archivo de tu computadora y el historial de chat del navegador no se
borran. Después de intentar un borrado, se intenta actualizar la revisión
de la caché de esa empresa; si Redis falla, una respuesta antigua podría
seguir disponible hasta que expire.

El nuevo archivo `app/documents.py` consulta Qdrant y aplica siempre el filtro
de `tenant_id`; para borrar un archivo añade también el filtro de `filename`.
`app/main.py` añade `GET /documents`, `DELETE /documents/file` y
`DELETE /documents`. El borrado por nombre recibe un JSON, por ejemplo
`{"filename": "vacaciones_aurora.pdf"}`. Todos requieren `X-Tenant-ID`.
Los endpoints siguen sin autenticación: cualquier cliente que conozca o
indique un identificador puede consultar o borrar los datos de esa empresa.

Los cuatro PDF de `documentos_ejemplo/` tienen entre 1.000 y 1.300 caracteres
extraíbles y generan tres fragmentos cada uno. Si ya subiste las versiones
anteriores, actualizar los archivos de tu computadora **no los reemplaza**
en Qdrant: usa la pestaña de documentos para borrar las versiones antiguas
antes de subir las nuevas, si no quieres duplicados.
