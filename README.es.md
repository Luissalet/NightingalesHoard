<img src="app-icon.png" width="96" alt="">

# Nightingale's Hoard

Banco de trabajo de datos local: ingesta, limpieza, validación, gráficos y modelos con pasos reversibles, más un conjunto de módulos de cálculo independientes. [English](README.md)

<img src="docs/media/dashboard.png" width="760" alt="Panel con gráficos e indicadores">

## Qué es

Nightingale's Hoard es la aplicación de datos de la familia Hoard. Carga un archivo, límpialo con pasos versionados que puedes deshacer, valídalo con reglas, crea gráficos y paneles, entrena un modelo y haz preguntas en lenguaje natural. El módulo de Datos también ofrece herramientas por MCP.

DuckDB almacena los datos del banco de trabajo y SQLite guarda los metadatos (fuentes, versiones, reglas de calidad, gráficos, paneles, modelos y el registro de análisis). El uso local no requiere una cuenta de la app. Las importaciones por URL, las integraciones con los Hoards y las funciones de modelo de lenguaje compartido se conectan a sus servicios.

Cada transformación aplicada crea una versión materializada. Deshacer vuelve a una versión anterior. Para las fuentes compatibles, actualizar reconstruye el historial a partir de los datos nuevos y reproduce los pasos hasta la versión seleccionada. Se detiene en el primer paso que ya no se puede aplicar.

La app incluye dos módulos activables, Datos y Cálculo. Ambos están desactivados en una instalación nueva y guardan su estado. Activa el que necesites desde Funciones; desde entonces la app abre en él, y Datos, en la tabla que cambió la última. Cálculo funciona por separado y abre su propio catálogo DuckDB en la primera operación con un conjunto de datos. Para consultar el banco de trabajo de Datos, hay que activarlo.

## Qué hace

### Ingesta
- CSV/TSV (incluidos los separados por punto y coma y con coma decimal, con BOM inicial y con finales de línea mezclados LF, CRLF o CR), Excel, Parquet, JSON/NDJSON, SQLite, un patrón de carpeta (apila archivos de un mismo formato por nombre de columna), una URL o texto pegado. Un fichero soltado en la página de Fuentes se importa al momento.
- Registros que devuelven las herramientas de otro Hoard o del Hoard Hub, aplanados a una fila por registro, con preajustes como los movimientos contables.
- Fuentes muestra las revisiones recibidas y abre cada revisión guardada. Desde ella se pueden comparar por clave las altas, bajas y cambios frente a la revisión anterior. `dataset_from_revision` importa el esquema, las unidades y la clave de fila del archivo exacto en Atlas.
- Las fuentes de la familia admiten listas de registros y entregas de tablas con nombres de columna y celdas ordenadas.
- Actualizar reingiere las fuentes de archivo, URL y Hoard compatibles, reproduce la receta y ejecuta las reglas de calidad guardadas. Los libros, las tablas SQLite y los patrones de carpeta se vuelven a importar a mano.
- Al borrar un conjunto se eliminan sus versiones, reglas, gráficos y modelos. Antes de confirmar, la app lista los gráficos, paneles y modelos que dependen de él. Los paneles se conservan, pero los elementos que usaban esos datos pueden dejar de funcionar.

### Limpieza y transformación
- 22 tipos de paso: filtrar, seleccionar, quitar, renombrar, convertir tipo, rellenar nulos, quitar duplicados, derivar, dividir columna, operaciones de texto, reemplazar, intervalos (por número o con límites explícitos), partes de fecha, agrupar (editor visual de agregaciones), pivotar, despivotar, unir, concatenar, ordenar, muestrear, ventana (lag/lead, sumas y medias móviles) y SQL directo.
- Todo paso se puede previsualizar antes de aplicarlo; aplicar crea una versión nueva.
- La receta es una lista que se edita: cambia, mueve o quita cualquier paso y los siguientes se calculan otra vez. Si alguno deja de valer, no cambia nada. Deshacer, rehacer, abrir una versión guardada o exportar la receta como un script SQL ejecutable.
- **Corregir** una tabla a mano en la pantalla del conjunto: escribir en una celda, añadir o quitar filas y deshacer el último cambio. Los números admiten coma decimal y las fechas, día/mes/año. Las ediciones seguidas son un solo paso, que se conserva al actualizar la fuente si la celda sigue teniendo allí el mismo valor. Arrastrando, con Mayús+clic o Mayús+flechas se elige un bloque: la línea bajo la tabla enseña recuento, suma y media, Ctrl+C lo copia y Ctrl+V pega desde esa celda un bloque de una hoja (tabuladores y saltos de línea); Ctrl+Z lo deshace.
- Al cambiar un paso (una fórmula, un filtro) se ve cuántas celdas y qué filas cambiarían antes de guardarlo.
- Al corregir se busca y se ordena por columna sin añadir pasos.
- Uniones con pares de columnas exactos y comprobación de coincidencias antes de aplicar.
- Comparación de dos versiones por perfil de columnas o por filas (solo en A / solo en B, contando filas repetidas).
- Frecuencias por columna con recuentos y porcentajes exactos, paginadas.
- Rejilla de datos formateada según el tipo de columna y el idioma de la interfaz, con el valor original a un paso con el ratón.
- Exportación de una versión a CSV, JSON, Parquet o XLSX, o de varios conjuntos como hojas de un XLSX nuevo con totales opcionales. En un XLSX importado, los cambios de celdas se guardan en una copia del libro original con las mismas dimensiones de hoja, también si se actualizan varias hojas. Si `data_export` devuelve un token de deshacer, pásalo a `data_export_undo` mientras los archivos exportados sigan coincidiendo con esa revisión.

### Tablas de otras apps
- Abre la lista que hay dentro de una cosa de cualquier app de la familia (las diapositivas de una presentación, los movimientos de un mes): pega su dirección en **Fuentes** o usa `table_open`. El conjunto recuerda dónde vive.
- Trabaja con ella como con cualquier otra y pulsa **Devolver los cambios**: su app recibe una propuesta con las celdas, las filas nuevas y las filas quitadas, y allí se conserva o se descarta cada una. **Actualizar** vuelve a leer la tabla y repite la receta.
- Las columnas que no existen en el original y los valores anidados se quedan aquí. Una tabla cuyos pasos ya no dejan una fila por id no puede volver.

### Propuestas
- Un agente puede trabajar en modo propuesta (`X-Hoard-Mode: propose`): lo que cambiaría en las celdas (`data_cells`), los pasos (`data_transform`) o las fórmulas (`data_recipe` con `edit`) se guarda aparte. Los cambios se listan en la pantalla del conjunto, con **Conservar** y **Descartar** uno a uno o todos a la vez, y deshacer.

### Reglas de calidad
- Nueve tipos de regla: no nulo, único, valores aceptados, rango, expresión regular, número de filas, frescura, integridad referencial y SQL personalizado.
- Se ejecutan a demanda con historial de aciertos y fallos. Una regla de no nulo puede comprobar varias columnas a la vez. Si falla una regla de unicidad, indica cuántos valores se repiten y cuántas filas quedarían tras eliminar duplicados.

### Gráficos y paneles
- Publica una figura desde un gráfico guardado para conservar su cálculo y las filas seleccionadas con una dirección de familia estable. Desde su ficha se puede enviar a una presentación, un texto, un expediente o una publicación, que se elige de la lista de esa app, y abrir el destino confirmado. En las presentaciones, los gráficos compatibles se pueden editar. Se puede compartir un enlace directo al cálculo o a las filas seleccionadas y publicar en la memoria central la ficha enlazada a su revisión de origen.
- `data_figure action=publish as_saved=true` publica un gráfico antiguo con la versión del conjunto vigente cuando se guardó. Si faltan las filas guardadas de una figura, se reconstruyen desde su revisión de origen exacta. Los enlaces de los bloques Markdown solo admiten `http(s)`, rutas propias y `#`; las comillas, `<>` y el acento grave de una dirección se codifican.
- Cuando cambia una tabla, cada figura publicada dice si sigue siendo correcta: su cálculo se rehace con la versión actual y se compara, así que una figura cuyas filas no han cambiado sigue al día. **Publicar con los datos actuales** (`data_figure action=refresh`) crea una figura nueva y deja la anterior como estaba. **Hecho con esta tabla** (`data_derivatives`) enumera las figuras, los relatos y los modelos de un conjunto, su versión y adónde se envió cada figura.
- Un gráfico antiguo ofrece **Publicar con los datos de entonces**.
- 11 tipos de gráfico agregados en SQL, dibujados mientras se configuran, interactivos (Vega-Lite) y en PNG, con filtro de filas opcional y «usar como punto de partida» para copiar un gráfico guardado.
- Los paneles combinan gráficos guardados con indicadores definidos por expresiones SQL. Cada cambio es una acción tipada y reversible, con deshacer/rehacer e historial.
- Paneles como código: un archivo YAML sobre una capa semántica de métricas y dimensiones con nombre, con filtros, pestañas, bucles, condiciones y métricas derivadas; validado con pistas, versionado, comparable e importable/exportable.

### Modelos y Lab
- Aprendizaje supervisado con detección automática de la tarea y validación cruzada, k-means, PCA, detección de anomalías con isolation forest y previsión de series temporales. Las previsiones usan Holt-Winters cuando procede y, en caso contrario, aplican una previsión ingenua estacional. Los resultados van a un conjunto nuevo por defecto.
- Lab, una página aparte con siete pestañas (Explorar, Modelos, Diagnóstico, Optimizar, Comparar y deriva, Canalización, Informe):
  - EDA: correlaciones, patrones de nulos con vista previa de imputación, valores atípicos, sugerencias de codificación y una puntuación de calidad de 0 a 100.
  - Registro de modelos (lineal, ridge, logística, bosque aleatorio, gradient boosting, extra trees, k-NN, MLP, proceso gaussiano y, opcionalmente, XGBoost y LightGBM) con modelos versionados y persistentes.
  - Diagnósticos (residuos, predicho frente a real, calibración, ROC), ajuste de hiperparámetros, explicaciones SHAP o por permutación, optimización bayesiana y frentes de Pareto.
  - Detección de deriva, comparación de curvas, informe PDF y editor visual de canalizaciones que comparte el motor de pasos de Conjuntos de datos.
- Optuna y SHAP tienen métodos alternativos. XGBoost y LightGBM requieren sus paquetes opcionales. Véase [docs/LAB.md](docs/LAB.md).

### Relato con los datos
- Convierte un conjunto de datos en una lista ordenada de hallazgos (tendencia, diferencia entre grupos, atípicos, concentración, cambio entre periodos), cada uno con su gráfico, una frase con la cifra exacta y la consulta que lo produce. Los hallazgos que no superan su umbral estadístico se descartan.
- Los hallazgos se pueden reordenar, quitar y editar; un modelo de lenguaje solo puede reformular una frase si no aparece ningún número nuevo.
- Abre las filas de ejemplo de un hallazgo para ver sus valores y la consulta que los seleccionó. La numeración empieza en 1 dentro de la versión analizada, antes de filtrar. Los relatos antiguos o sin una muestra verificable conservan la consulta agregada.
- Tras actualizar el conjunto, abre el relato y pulsa **Recalcular en una copia**. La copia compara los hallazgos con los guardados y permite volver al original, que conserva su texto, orden, cifras y muestras.
- Se exporta como un único HTML autónomo o se crea y abre una presentación a través del Hub cuando Cicero's Hoard está disponible.

### Pregunta a tus datos
- Un modelo de lenguaje compartido escribe una consulta SQL a partir de una pregunta en lenguaje natural. Nightingale ejecuta la consulta en modo de solo lectura y la muestra con el resultado. Si falta un servicio de modelo configurado, la app lo indica.

### Términos de negocio de la memoria central
- Cuando la memoria central de la familia está en marcha, describir un conjunto (`data_profile` en modo `profile` o `eda`) y proponer su modelo semántico (`data_dashboard` con `semantic_suggest`) añaden un bloque `ontology` hecho solo con lo que una persona ha ratificado en la ontología de la memoria: columnas reconocidas como un término de negocio por nombre, alias o significado, con su definición corta (y la unidad cuando la ontología la indica); las tablas de otras apps a las que se parece el conjunto; uniones con esas tablas y los conjuntos locales que podrían ocupar el otro lado (listas para `data_join_preview`), y consultas SQL revisadas que le son aplicables, adaptadas a los nombres locales cuando cada tabla que leen tiene equivalente local. No se aplica nada ni se escribe nada en la memoria central.
- `data_terms` lista los términos que aplican a un conjunto, busca en qué conjuntos locales aparece un término o lista todos los términos ratificados. HTTP: `GET /data/api/datasets/{name}/ontology`, `GET /data/api/knowledge/terms`.
- Ajuste `knowledge.ontology`: `suggest` (por defecto) u `off`, en `<carpeta de datos>/knowledge.json` (`PUT /data/api/knowledge/settings`) o en `NIGHTINGALE_KNOWLEDGE_ONTOLOGY`. Cada consulta espera como mucho 1,5 s, las listas ratificadas se guardan en memoria 5 minutos y tras un fallo no se reintenta en 30 s. Si la memoria va lenta, está parada o no existe, las herramientas responden como antes y el bloque dice `unavailable` con el motivo.
- El panel de memoria del Hub lee Nightingale por `x-family.status_path` (`/data/api/health`), cuyo bloque `knowledge` tiene dos carriles: `ontology` (lectura de los términos ratificados: `backend` `mopple`, o `local` con el ajuste desactivado; consultas servidas, errores, último error, si la memoria respondió y cuánto tardó la última lectura, y cuántos términos ratificados tiene) y `publish` (fichas de conjuntos y figuras enviadas con `data_publish` o desde la ficha de la figura: envíos aceptados desde que arrancó la app, escrituras en espera en el buzón de la familia y direcciones cuyo último envío se rechazó, que se limpian con un envío aceptado posterior). Solo recuentos y tiempos, nunca un término, una columna ni un valor.
- En la pantalla **Conjuntos de datos**, una marca discreta junto a cada columna reconocida (cabeceras de la tabla y pestaña Perfil) muestra el término; su definición corta aparece al pasar el ratón o al llegar con el teclado (Escape la oculta). La sección plegable **Términos de negocio** enumera las uniones sugeridas y las métricas aplicables, o avisa de que la memoria no está disponible. En **Ajustes** está el conmutador de `knowledge.ontology` (Sugerir / Desactivado); desactivado, no hay marcas.
- Relacionado en la familia: en la pantalla **Conjuntos de datos**, junto a Términos de negocio, una sección plegable muestra lo que saben del dataset las otras aplicaciones de la familia, agrupado por aplicación; cada entrada abre el sitio exacto en su aplicación. La página solo nombra el dataset (`GET /data/api/datasets/{name}/related`, `.../related/open`; el elemento en `/data/api/family/related.js`); el servidor arma la consulta con el nombre del dataset y los nombres de las columnas que la ontología reconoce como términos (nunca valores ni filas; a la memoria solo llegan el nombre y hasta 8 palabras distintivas), pregunta siempre en la esfera personal (se ignora lo que la página mande como `title`, `text` o `scope`) y deja fuera al propio Nightingale. Sigue el ajuste `knowledge.ontology`: con `off` no aparece la sección ni se consulta la memoria (`{ok: false, reason: "off"}`). Si la memoria está caída o tarda, aparece en 1,5 s un aviso discreto con botón para reintentar.
- Enlaces de la familia: las direcciones `hoard://app/tipo/id` escritas en un relato (titular, resumen, frases de los hallazgos) o en el título de un elemento de un panel se convierten en enlaces compactos «app · título» que abren el sitio exacto en la app dueña (rutas del módulo de datos: `GET`/`POST /data/api/family/open`, `GET /data/api/family/open/describe`, `GET /data/api/family/uri-links.js`). Una dirección bajo `/data/…` abierta con el módulo Datos apagado llega a la página de funciones, que la conserva (`?resume=`) y la abre, con su almohadilla, en cuanto se activa el módulo. El encabezado del panel «Relacionado» usa la sans de la app como las secciones vecinas. Una dirección de familia puede citarse en un hallazgo. Su identificador queda fuera de la comprobación de cifras.
- Abrir por URI: un resultado de la memoria central abre aquí el elemento exacto. El manifiesto declara `x-family.open`: `hoard://nightingale/chart/{id}` → `/data/#/charts/{id}` (ese gráfico marcado y a la vista), `dashboard/{slug}` → `/data/#/dashboards-code/{slug}`, y `dataset/{id}` (el id numérico) y `term/{sha256}` (un término de la capa semántica) → `/data/#/open?uri=`, que pregunta a `GET /data/api/open?uri=` (solo lectura) y salta a `#/datasets/<nombre>` o a la capa semántica con la línea del término seleccionada (`#/dashboards-code?view=semantic&model=&role=&name=`). Con el módulo Datos apagado se abre el armazón de módulos.
- Nightingale se declara ante la memoria central. El bloque `x-knowledge` del manifiesto enumera sus propias tablas de `{DATA_DIR}/nightingale-meta.sqlite` (fuentes, conjuntos, versiones, reglas y resultados de calidad, gráficos, paneles, modelos, relatos y registro de análisis) con todos los nombres, rutas, textos libres y columnas JSON ocultos, de modo que el catálogo de la memoria solo lee claves, códigos, recuentos y fechas. Los conjuntos del usuario cambian sin parar, así que se ofrecen aparte: `data_terms` con `action="catalog"` (o `GET /data/api/knowledge/catalog`) los describe como fuente de catálogo, una tabla por conjunto con sus columnas actuales y el tipo inferido, nunca filas ni valores, junto con la declaración para la fuente `nightingale-datasets`; `export=true` (o `POST /data/api/knowledge/catalog/export`) escribe ese SQLite solo de esquema y la declaración en `<carpeta de datos>/knowledge/`. Registra la declaración del catálogo desde la memoria central. Para publicar la ficha de un conjunto, usa Exportar datos o `data_publish`. La ficha incluye su dirección de familia, versión y esquema de columnas (véase [docs/KNOWLEDGE.md](docs/KNOWLEDGE.md)).

### Herramientas de análisis
- **Conciliar**: compara dos conjuntos fila a fila por pares de columnas clave, con claves sugeridas, tolerancias y normalización; cada fila y celda se clasifica y el resultado se puede guardar o descargar.
- **Libros de Excel como cálculo.** Compila un `.xlsx` o `.xlsm`, ejecuta las fórmulas compatibles con valores nuevos, traza resultados y contrástalos con los valores guardados por Excel. Examina la sensibilidad y las unidades o compara escenarios con nombre. Verificar casos nuevos requiere Excel en Windows o LibreOffice. Exporta un módulo Python autónomo o una calculadora web local. Véanse [docs/WORKBOOK-COMPILER.es.md](docs/WORKBOOK-COMPILER.es.md) y [docs/WORKBOOK-EXPORT.es.md](docs/WORKBOOK-EXPORT.es.md).
- **Escenarios**: simulación de eventos discretos con semilla de una operación (llegadas, estaciones, turnos, colas, costes, existencias) con réplicas, intervalos al 95 %, comparación de variantes y barridos de parámetros.
- **Migrar**: ensaya una migración a tablas destino tipadas, con filas rechazadas y su motivo, idempotencia de la segunda carga, pruebas de ida y vuelta, totales y consultas funcionales, y DDL y archivo SQLite descargables.
- **Proceso.** Descubre un proceso a partir de un registro de eventos, comprueba la conformidad y ensaya cambios. Examina las incidencias del registro con sus filas de origen, calibra un modelo editable con llegadas estacionales opcionales, valídalo con casos reservados y exporta una receta reutilizable.
- **Presupuestos de fabricación.** Crea presupuestos con unidades a partir de parámetros con nombre y partidas con fórmula. Compara escenarios y costes reales, calibra tarifas con trabajos pasados, importa medidas de trayectorias y revisa avisos de inspección.
- **Experimentos**: ajusta un modelo dinámico interpretable de una serie temporal (gemelo); diseña y analiza experimentos factoriales, de composición central e hipercubos latinos; estima el efecto de un cambio (diferencias en diferencias, series temporales interrumpidas y otros) con ajuste por grafo causal y pruebas de refutación.

### Módulo de cálculo
- Aritmética exacta, matemática simbólica, unidades, fechas y estadística, con cuaderno e historial de cálculo. Registra archivos para SQL, crea gráficos de los resultados y guarda o vuelve a ejecutar informes de datos. Véase [docs/FUSION.md](docs/FUSION.md).

### Registro de análisis
- Abre el registro de análisis de Datos para escribir y ejecutar SQL de solo lectura sobre las versiones actuales. El editor muestra hasta 200 filas y puede cargar una consulta completa del registro para editarla.
- Las operaciones registradas reciben un id como `N-000123`, con su entrada, resumen, duración y si se ejecutaron desde la interfaz o a través de un agente. El registro guarda las operaciones por separado de los conjuntos de datos.

## Cómo ejecutarlo

Requiere Python 3.11+ y Node 22.13+ para compilar las interfaces web. Compila Datos desde la raíz del repositorio. Para volver a compilar la interfaz de Cálculo incluida, usa `fusion/calculation-ui`.

Windows:

```powershell
git clone https://github.com/Luissalet/NightingalesHoard.git
cd NightingalesHoard
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
npm install
npm run build
venv\Scripts\python -m nightingale --demo   # http://127.0.0.1:5189
```

Linux y macOS:

```sh
git clone https://github.com/Luissalet/NightingalesHoard.git
cd NightingalesHoard
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
npm install
npm run build
venv/bin/python -m nightingale --demo   # http://127.0.0.1:5189
```

Los extras de Lab (unos 2 GB) se instalan aparte, con `pip install -r requirements-lab.txt` en el mismo entorno. La interfaz de Cálculo ya va compilada. Para volver a compilarla:

```sh
npm --prefix fusion/calculation-ui install
npm --prefix fusion/calculation-ui run build
```

Los extras de Lab (unos 2 GB) se instalan aparte, con `pip install -r requirements-lab.txt` en el mismo entorno. La interfaz de Cálculo ya va compilada. Para volver a compilarla:

```sh
npm --prefix fusion/calculation-ui install
npm --prefix fusion/calculation-ui run build
```

Abre la URL que aparece al arrancar (normalmente `http://127.0.0.1:5189`). En Funciones, activa Datos (`/data/`) o Cálculo (`/calculation/`). Los ajustes de los módulos permiten elegir español o inglés. `--demo` usa `data-demo/` por defecto y carga ejemplos inventados al activar un módulo. Omite la opción para usar la carpeta de datos habitual.

- `python scripts/launch.py` abre la app en el navegador y la arranca si hace falta. `python -m nightingale` solo abre el navegador con `--browser`.
- `python scripts/dev.py` ejecuta el servidor independiente de Datos con recarga de uvicorn y Vite. Vite usa `VITE_PORT` (por defecto, `5173`).

| Variable | Por defecto | Significado |
| --- | --- | --- |
| `NIGHTINGALE_PORT` | `5189` | Puerto preferido para `python -m nightingale`. Usa `--port` para cambiarlo. Los scripts de arranque y desarrollo también leen `PORT` como alternativa. |
| `PORT_STRICT` | Desactivado | Ponlo a `1` para exigir el puerto preferido. Con el valor por defecto, si otro programa lo ocupa, el arranque normal busca entre los 20 puertos siguientes. |
| `NIGHTINGALE_DATA_DIR` | `<repo>/data` | Carpeta de datos (`--data-dir` la sustituye). Cálculo usa por defecto la subcarpeta `calculation/`. |
| `NIGHTINGALE_DEMO` | Desactivado | Activa los ejemplos. La carpeta por defecto en este modo es `<repo>/data-demo`. |
| `NIGHTINGALE_LANG` | `es` en la primera ejecución | Fija al arrancar el idioma por defecto de la API de Datos (`es` o `en`) por encima del guardado. |
| `NIGHTINGALE_ALLOWED_HOSTS` | Vacío | Patrones de nombres de host adicionales, separados por comas, para el servidor independiente de Datos que se usa en desarrollo. |
| `NIGHTINGALE_SOFFICE` / `NIGHTINGALE_NO_EXCEL` | Detección automática | Eligen un ejecutable de LibreOffice o desactivan la verificación con Excel, respectivamente. |
| `NIGHTINGALE_VULCAN_URL` | `http://127.0.0.1:5186` | Origen por defecto para la importación opcional de geometría de fabricación. |

El servidor de dos módulos escucha en `127.0.0.1` por defecto y comprueba que el nombre de host sea de bucle local (`localhost`, `127.0.0.1`, `[::1]`). Datos incluye un manifiesto web y un service worker bajo `/data/`.

## Conexión con Faustus y el Hoard Hub

- `faustus-plugin.json` es el manifiesto del plugin. El descubrimiento MCP lee el catálogo incluido sin arrancar la app ni sus motores. Arranca la app desde Hoard Hub y activa el módulo que necesites.
- El puente por stdio (`mcp_server.py`) llama a `POST /api/agent/call` en la app en marcha con un token Bearer. Configura `NIGHTINGALE_URL` para otro puerto y `NIGHTINGALE_TOKEN_FILE` para un archivo de token personalizado. Por defecto, el archivo está en `<carpeta de datos>/mcp-token`. Los clientes HTTP pueden descubrir las herramientas con `GET /api/agent/tools`. La carcasa sirve `GET /api/health` y `GET /api/modules`. Las API de los módulos usan `/data/api/` y `/calculation/api/`.
- [docs/MCP.md](docs/MCP.md) recoge las herramientas de Datos y Cálculo y los controles de módulos `nightingale_modules` y `nightingale_set_module`. `data_query` puede limitar una consulta de solo lectura a la versión de ingesta de un conjunto. Las tres herramientas de Cálculo que coinciden con las de Datos se publican como `laplace_data_list`, `laplace_data_query` y `laplace_data_chart`.
- El relevo de producción del manifiesto admite un encargo y puede entregar un gráfico o una tabla. `data_handoff` devuelve filas y CSV con su procedencia (conjunto, versión, consulta, fuente y huella de las filas), además de una dirección de familia estable en `provenance.uri` para consumidores como Cicero y Writer. Desde Exportar datos también se puede copiar la dirección del conjunto.
- El puente pide a los agentes que previsualicen las transformaciones, que listen los conjuntos antes de usar sus nombres y que citen el id de análisis o cálculo devuelto.
- El botón de Faustus abre el panel compartido del asistente con el contexto de la vista actual. Al terminar el turno, el banco de datos actualiza sus listas y conserva las ediciones sin guardar.
- Cuando hay entradas en la colección local de skills, el puente las ofrece como prompts y mediante `skills_list`, `skill_read`, `skills_library` y `skills_assign`.
- Otros documentos: [docs/API.md](docs/API.md), [docs/TRANSFORM-OPERATIONS.es.md](docs/TRANSFORM-OPERATIONS.es.md), [docs/DASHBOARD-ACTIONS.md](docs/DASHBOARD-ACTIONS.md), [docs/DASHBOARDS_AS_CODE.md](docs/DASHBOARDS_AS_CODE.md).

## Pantallas

<details>
<summary>Capturas</summary>

<img src="docs/media/datasets-workbench.png" width="420" alt="Banco de conjuntos de datos"> <img src="docs/media/charts.png" width="420" alt="Gráficos">
<img src="docs/media/models.png" width="420" alt="Modelos"> <img src="docs/media/mobile-datasets.png" width="200" alt="Conjuntos de datos en móvil">
<img src="docs/media/lab-explore.png" width="420" alt="Lab Explorar"> <img src="docs/media/lab-models.png" width="420" alt="Lab Modelos">
<img src="docs/media/lab-diagnose.png" width="420" alt="Lab Diagnóstico"> <img src="docs/media/lab-optimize.png" width="420" alt="Lab Optimizar">
<img src="docs/media/lab-compare.png" width="420" alt="Lab Comparar y deriva"> <img src="docs/media/lab-pipeline.png" width="420" alt="Lab Canalización">
<img src="docs/media/lab-report.png" width="420" alt="Lab Informe"> <img src="docs/media/lab-explore-mobile.png" width="200" alt="Lab Explorar en móvil"> <img src="docs/media/lab-pipeline-mobile.png" width="200" alt="Lab Canalización en móvil">

</details>

## Estructura del proyecto

| Ruta | Contenido |
| --- | --- |
| `nightingale/` | Paquete Python: API, motor del banco, Lab, paneles como código, relato, escenarios, minería de procesos y el resto de herramientas |
| `client/` | Interfaz React/Vite |
| `fusion/` | Carcasa de módulos, catálogo estático de herramientas y código de la interfaz de Cálculo |
| `laplaces_hoard/` | API y motores de Cálculo |
| `mcp_server.py` | Puente MCP por stdio |
| `faustus-plugin.json` | Manifiesto del plugin de Faustus |
| `scripts/` | `launch.py`, `dev.py` |
| `tests/` | Pruebas |
| `docs/` | Documentación de referencia y capturas |
| `data/` | Carpeta por defecto de datos locales, con ajustes de módulos, bases, exportaciones y gráficos |

## Desarrollo

Instala las dependencias de pruebas de `requirements-dev.txt` en el mismo entorno.

```bash
venv/bin/python -m pytest -q     # Windows: venv\Scripts\python -m pytest -q
```

Licencia [MIT](LICENSE).

La herramienta de solo lectura `nightingale_link_health` acepta una llamada HTTP autenticada sin argumentos. Devuelve el ID y el estado de la app sin abrir conjuntos de datos ni activar los módulos de datos o cálculo.
