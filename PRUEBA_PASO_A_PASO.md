# Cómo probar el sistema paso a paso

En esta prueba usarás dos empresas ficticias para subir documentos, hacer
preguntas, probar la caché y explorar los fragmentos guardados.

> **Antes de empezar:** subir PDF y hacer preguntas utiliza la API de Gemini.
> Esto puede consumir cuota o generar costes. Usa solo documentos de prueba.

## 1. Inicia los servicios

Abre PowerShell en la carpeta del proyecto y ejecuta:

```powershell
docker compose up -d
```

Para iniciar la API y la interfaz:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18764
```

Deja esa terminal abierta y entra en **[http://127.0.0.1:18764/](http://127.0.0.1:18764/)**.
Si ya tienes la interfaz funcionando en esa dirección, no necesitas iniciar
una segunda API. La configuración local debe tener una clave válida de Gemini
en `.env`; no compartas ni subas ese archivo.

## 2. Carga los documentos de la primera empresa

1. En **Identificador de empresa**, escribe `empresa_a`.
2. Deja el rol como **Usuario**.
3. Pulsa **Seleccionar PDF** y elige, o arrastra a esa zona,
   [vacaciones_aurora.pdf](documentos_ejemplo/empresa_a/vacaciones_aurora.pdf).
4. Pulsa **Subir documento** y espera el mensaje de confirmación.
5. Repite con
   [teletrabajo_aurora.pdf](documentos_ejemplo/empresa_a/teletrabajo_aurora.pdf).

Cada archivo debe generar **3 fragmentos**. Si ya subiste estos archivos antes,
una nueva subida añade fragmentos: no sustituye automáticamente la anterior.
Arrastra un PDF a la vez: soltarlo solo lo selecciona; aún debes pulsar
**Subir documento**.

## 3. Carga los documentos de la segunda empresa

1. Cambia el identificador a `empresa_b`.
2. Sube
   [vacaciones_boreal.pdf](documentos_ejemplo/empresa_b/vacaciones_boreal.pdf).
3. Sube
   [teletrabajo_boreal.pdf](documentos_ejemplo/empresa_b/teletrabajo_boreal.pdf).

Comprueba que cada PDF termine de subirse antes de seleccionar el siguiente.
`empresa_a` y `empresa_b` son identificadores de prueba, no cuentas reales.

## 4. Comprueba las respuestas por empresa

Abre la pestaña **Conversación** y haz la misma pregunta con cada identificador:

```text
¿Cuántos días de vacaciones tiene una persona al año?
```

| Empresa seleccionada | Respuesta esperada |
| --- | --- |
| `empresa_a` | **24 días** |
| `empresa_b` | **18 días** |

Puedes repetir la prueba con:

```text
¿Qué días se puede teletrabajar?
```

| Empresa seleccionada | Respuesta esperada |
| --- | --- |
| `empresa_a` | Lunes y miércoles |
| `empresa_b` | Martes, jueves y viernes |

Revisa también el nombre del archivo en **Fuentes**. Las respuestas y la
selección de herramienta las genera Gemini y pueden equivocarse: compara el
resultado con el PDF. El filtro por empresa funciona con el identificador
enviado, pero **no es autenticación real**.

## 5. Comprueba la caché

1. Selecciona una empresa y mantén el mismo rol.
2. Haz una pregunta y espera la respuesta.
3. Sin subir ni borrar documentos, repite **exactamente** la misma pregunta.
4. En la segunda respuesta debe aparecer **Respuesta en caché**, siempre
   que Redis esté disponible y la entrada no haya caducado.

La primera respuesta también puede estar en caché si ya hiciste esa pregunta.
Cambiar un punto o una tilde puede producir otra entrada. Si subes o borras
documentos, se intenta invalidar la caché de esa empresa.

## 6. Mira los documentos en la base vectorial

1. Selecciona `empresa_a` y pulsa la pestaña de documentos. Se llama
   **Documentos en Qdrant** en local o **Documentos en Weaviate** en la
   demo publicada.
2. Deben aparecer los dos nombres de Aurora. Abre **Ver fragmentos** para
   leer el texto guardado.
3. Cambia a `empresa_b` para ver los nombres de Boreal. Si es necesario,
   pulsa **Actualizar**.

La base vectorial guarda fragmentos, no el PDF completo. El orden mostrado
puede ser distinto del original. Si subiste el mismo nombre más de una vez,
sus fragmentos aparecen agrupados y habrá más de tres.

## 7. Prueba el borrado, si quieres

**Esta acción no se puede deshacer desde la interfaz.**

1. En la pestaña de documentos, selecciona la empresa que quieras probar.
2. Pulsa **Borrar documento** junto a un archivo y confirma.
3. La lista se actualiza: ese archivo deja de aparecer para esa empresa.
4. Como alternativa, **Limpiar empresa** borra todos los documentos de la
   empresa seleccionada, después de pedir confirmación.

Al borrar un nombre se eliminan todas sus subidas con ese mismo nombre para
esa empresa. No se borran los documentos de la otra empresa, los PDF de tu
computadora ni el historial del navegador. Si quieres recuperarlos, debes
volver a subir los PDF.

**Comprueba que el documento borrado ya no se usa:**

1. Por ejemplo, borra `vacaciones_aurora.pdf` de `empresa_a`.
2. Vuelve a **Conversación**, selecciona `empresa_a` y pregunta:

   ```text
   ¿Cuántos días de vacaciones tiene una persona al año?
   ```

3. La respuesta no debería afirmar los **24 días** ni citar
   `vacaciones_aurora.pdf`. Como queda otro documento de la empresa, Gemini
   debería indicar que los fragmentos disponibles no contienen esa respuesta.
   Si borraste todos los documentos de la empresa, se espera:

   ```text
   No encuentro información para responder en los documentos de esta empresa.
   ```

La búsqueda devuelve hasta cuatro fragmentos similares y no aplica un umbral
mínimo de relevancia. Por eso, si quedan documentos, pueden aparecer como
fuentes consultadas aunque no contengan la respuesta; revisa que el texto de
la respuesta no invente datos ni use el archivo eliminado.

## 8. Prueba la auditoría con ambos roles

Usa `empresa_a` y escribe exactamente la misma pregunta en cada prueba:

```text
Muéstrame los registros de auditoría del sistema.
```

1. En **Rol de demostración**, selecciona **Usuario** y envía la pregunta.
   La respuesta esperada es:

   ```text
   Lo siento, necesitas el rol de administrador para consultar la auditoría.
   ```

2. Cambia el rol a **Administrador** y vuelve a enviar exactamente la misma
   pregunta. La respuesta esperada es:

   ```text
   Auditoría simulada: el servicio se inició correctamente.
   ```

La respuesta de administrador es fija y **simulada**: no consulta registros
reales. El agente usa Gemini para elegir la herramienta, así que una pregunta
formulada de otra manera podría no activar la auditoría. El rol es solo una
opción de demostración en la interfaz, no una identidad autenticada ni un
permiso seguro.

El historial del chat se guarda en este navegador, separado por empresa y rol.
**No es memoria del agente**: cada pregunta se envía por separado.

No uses datos sensibles ni publiques esta API sin añadir autenticación y
permisos reales: actualmente cualquiera puede indicar otra empresa o rol.
