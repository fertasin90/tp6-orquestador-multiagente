# TP6 — Orquestador multiagente de investigación y análisis

Pre-entrega 6 de AI Engineering. Un supervisor coordina dos agentes con
herramientas diferentes y valida sus resultados antes de publicar una síntesis.
El ejemplo compara tarifas **ficticias** de envíos y calcula costos mensuales.
Se trabaja en una carpeta independiente; no modifica los TPs anteriores.

## Problema y resultado esperado

> Investigá las tarifas para 120 envíos mensuales a CABA. Compará el costo
> mensual y recomendá la opción más económica con un plazo máximo de 3 días
> hábiles desde el despacho. Citá las fuentes.

El investigador consulta una base local de prueba. El analista usa esas fuentes
para calcular `cantidad × tarifa + abono mensual`, siempre en centavos enteros.
La respuesta compara las tres opciones y conserva sus fuentes y extractos:

| Proveedor ficticio | Costo mensual | Plazo máximo | ¿Cumple hasta 3 días? |
| --- | ---: | ---: | --- |
| Horizonte | 540.000,00 ARS | 3 días hábiles | Sí |
| Rápido Sur | 528.000,00 ARS | 2 días hábiles | Sí |
| EcoRuta | 432.000,00 ARS | 5 días hábiles | No |

Se recomienda Rápido Sur. EcoRuta cuesta menos, pero incumple el plazo.
Las tarifas corresponden a paquetes estándar de hasta 1 kg y no son cotizaciones
reales. El alcance es comparar esas tarifas, sin descuentos o condiciones ajenas
al catálogo. No se presenta esta base local como una búsqueda web en vivo.

## Arquitectura

```mermaid
flowchart TD
    Inicio([START]) --> Supervisor
    Supervisor -->|Investigar o refinar fuentes| Investigador
    Investigador --> Supervisor
    Supervisor -->|Calcular o corregir análisis| Analista
    Analista --> Supervisor
    Supervisor -->|Rúbrica satisfecha| Sintesis[Síntesis validada]
    Supervisor -->|Información insuficiente o límite| Incompleto[Cierre controlado]
    Sintesis --> Fin([END])
    Incompleto --> Fin
```

La topología jerárquica permite concentrar el enrutamiento y la rúbrica en un
supervisor, manteniendo acotadas las responsabilidades de cada especialista.
`SupervisorDecision.next_agent` usa `Literal` y las aristas condicionales lo
traducen a nodos reales. En modo OpenAI el modelo decide la ruta; las comprobaciones
de Python impiden finalizar prematuramente o superar los límites.

Cada especialista tiene un subgrafo ReAct explícito:

```mermaid
flowchart LR
    Inicio([START]) --> Modelo
    Modelo -->|tools_condition| Herramientas[ToolNode]
    Herramientas --> Modelo
    Modelo -->|Sin llamada pendiente o límite| Fin([END])
```

Se utilizan `StateGraph`, `MessagesState`, `llm.bind_tools()`, `ToolNode` y
`tools_condition` directamente. Esto permite mostrar y probar el ciclo sin
depender del helper `create_react_agent` sugerido en las diapositivas.

### Responsabilidades y estado

| Componente | Hace | Recibe |
| --- | --- | --- |
| Supervisor | Interpreta la solicitud, delega, pide correcciones y decide el cierre. | Pregunta actual, tarea y resultados estructurados; sin historial bruto. |
| Investigador | Usa `buscar_tarifas` sobre la base local y devuelve fuentes verificables. | Tarea, instrucción y feedback propio. |
| Analista | Usa `comparar_costos` con todos los IDs investigados. | Tarea, tarifas estructuradas, instrucción y feedback propio. |
| Síntesis | Revalida y presenta costos, elegibilidad y fuentes. | Resultados comprobados, sin otra llamada al LLM. |

`OrchestratorState` hereda de `MessagesState`. Guarda `task`, `research`,
`analysis`, `next_agent`, contadores, errores, `task_completed` y `final_answer`.
`contributions` usa un reducer acumulativo: cada nodo añade su aporte con autor,
acción e invocaciones de herramientas. Los nodos son asíncronos y devuelven
actualizaciones parciales; los especialistas se ejecutan secuencialmente por
decisión del supervisor. No hay una carrera de escrituras entre especialistas.

SQLite conserva los checkpoints con `thread_id`. Cada nueva solicitud reinicia
el contexto activo, incluso si se reutiliza el hilo; no es un chat de seguimiento
que asuma datos de solicitudes anteriores. Los checkpoints previos siguen en
SQLite y se puede inspeccionar el último estado sin consumir API.

### Validación, conflictos y errores comunes

La rúbrica del prompt exige tarea explícita, fuentes completas, cuentas
comprobables y cumplimiento del plazo. `validation.py` vuelve a consultar la
base y recalcula los importes: una afirmación del modelo no alcanza para aprobar.

| Riesgo | Protección implementada | Evidencia |
| --- | --- | --- |
| Supervisor infinito | Tope de rondas, máximo de revisiones por agente y `recursion_limit`. | Tests de router repetitivo, límite global y límite duro con checkpoint final. |
| Contaminación de contexto | Proyecciones explícitas en `contexts.py`; nunca se envía el State completo al especialista. | Tests con marcadores ajenos y comprobación de las entradas efectivas. |
| Contexto excesivo | Presupuesto de caracteres; si se supera, cierre explícito, sin truncar JSON ni cifras. | Test de desborde sin invocar al analista. |
| Herramientas en bucle | Hasta 2 rondas de herramientas y 3 llamadas de modelo por intento; subgrafo limitado a 10 pasos. | Test de especialista que sigue pidiendo herramientas. |
| Fuentes incompletas o contradictorias | Validación contra catálogo y extractos; se permite una corrección por especialista por defecto. | Tests de refinamiento y de datos manipulados. |
| Cálculo o recomendación incorrectos | Operaciones Python en centavos, revalidación y filtrado por plazo; se conservan empates. | Tests de importes, empate, omisiones y ninguna opción elegible. |
| Respuesta final prematura | La rúbrica la devuelve al especialista responsable. | Test de supervisor que intenta finalizar desde el primer turno. |
| Fallo del modelo/API | Cierre controlado con tipo de error; no se imprime la excepción cruda ni hay reintentos automáticos de red. | Test de error con marcador privado. |

Si los agentes discrepan, la fuente y el cálculo determinista prevalecen. Una
nueva investigación invalida el análisis anterior. Si se agotan las correcciones,
el sistema informa que no pudo completar la tarea, sin inventar una conclusión.
Si no hay cobertura documentada, cierra antes de llamar al analista.

## Instalación en Windows / PowerShell

Requiere Python 3.12 o superior y una copia completa de este repositorio.
`pyproject.toml` es la fuente de dependencias directas con versiones fijas;
`requirements.txt` instala el proyecto en modo editable.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Para reproducir también las versiones transitivas comprobadas en Windows con
Python 3.12, usar el archivo de restricciones:

```powershell
.\.venv\Scripts\python.exe -m pip install -c requirements-lock.txt -r requirements.txt
```

Crear la configuración privada **solo si todavía no existe**:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Completar `OPENAI_API_KEY` en `.env` para el modo real. No pegar claves en el
chat ni en capturas. La demo local y la suite de pruebas funcionan sin clave.
No es necesario activar el entorno: los comandos usan directamente su Python.

## Ejecutar

### 1. Demostración local, sin saldo de API

```powershell
.\.venv\Scripts\python.exe main.py --trace trazas/mi_demo_local.json
```

Usa un **doble de modelos explícito** (`OfflineModels`), que reconoce el formato
de las preguntas de ejemplo. Ejecuta el grafo y las herramientas reales, pero
sus decisiones por reglas no se presentan como decisiones de un LLM.

### 2. Demostración real con OpenAI

```powershell
.\.venv\Scripts\python.exe verificar_entorno.py
.\.venv\Scripts\python.exe main.py --real --trace trazas/mi_demo_real.json
```

`--real` consume saldo. Se usa `gpt-4o-mini` por defecto, sin reintentos automáticos,
con timeout de 30 segundos y hasta 1200 tokens de salida por llamada. Los límites
de pasos reducen el consumo, pero no representan un tope monetario exacto.
La traza registra los tokens informados por OpenAI; no contiene la clave.

Otra solicitud:

```powershell
.\.venv\Scripts\python.exe main.py --question "Compará 100 envíos a CABA con un plazo máximo de 3 días"
.\.venv\Scripts\python.exe main.py --question "Compará 120 envíos a Uruguay"
```

El segundo caso termina con información insuficiente y código de salida `2`.
Código `0`: comparación completada; `1`: error de configuración/ejecución;
`2`: cierre controlado por insuficiencia o límites. Una comparación completada
puede indicar correctamente que ningún proveedor cumple el plazo.

### 3. Inspeccionar memoria entre procesos, sin API

```powershell
.\.venv\Scripts\python.exe main.py --thread-id ejemplo-memoria
.\.venv\Scripts\python.exe main.py --inspect ejemplo-memoria
```

El segundo comando abre SQLite y recupera el resultado guardado. No llama a
OpenAI aunque el hilo original se haya generado en modo real.

### 4. Notebook de delegación

Abrir `demo_delegacion.ipynb` en VS Code o GitHub. Incluye salidas guardadas y
una ejecución local reproducible del flujo. También muestra la traza real
guardada, identificada por su modo. Ejecutar el notebook no activa OpenAI.
Para ejecutar celdas en VS Code se necesita la extensión Jupyter y un kernel
Python con `ipykernel`; la alternativa de consola no necesita Jupyter.

## Variables de configuración

Solo se lee `TP6/.env`, sin heredar claves de otros proyectos o del entorno global.

| Variable | Propósito | Valor predeterminado |
| --- | --- | --- |
| `OPENAI_API_KEY` | Clave privada para modo real. | Vacía en `.env.example`. |
| `OPENAI_MODEL` | Modelo de supervisor y especialistas. | `gpt-4o-mini` |
| `CHECKPOINTS_DB` | Archivo SQLite de checkpoints. | `data/checkpoints.db` |
| `MAX_SUPERVISOR_ROUNDS` | Máximo de decisiones de supervisor por solicitud. | `6` |
| `MAX_REFINEMENTS_PER_AGENT` | Correcciones adicionales después del primer intento. | `1` |
| `RECURSION_LIMIT` | Límite duro de pasos del grafo principal. | `20` |
| `MAX_SPECIALIST_CONTEXT_CHARS` | Tope de caracteres de contexto; no es un contador de tokens. | `12000` |

### Configurar la ruta de SQLite

Las rutas relativas parten de TP6, independientemente de dónde se lance el
comando. Se puede cambiar en `.env`, por ejemplo:

```dotenv
CHECKPOINTS_DB=data/pruebas/memoria.sqlite
```

El destino debe quedar dentro de TP6 y terminar en `.db`, `.sqlite` o `.sqlite3`.
El programa crea las carpetas y la base cuando faltan. No hay que editar la base
como texto. SQLite la administra y `.gitignore` excluye la base y sus auxiliares.
Cambiar esta variable cambia la memoria consultada; no migra la base anterior.

## Pruebas y evidencia

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe -m pip check
```

La suite usa dobles inyectados, herramientas reales y bases temporales. No lee
la clave real ni consulta OpenAI. Incluye configuración, fuentes, cálculos,
enrutamiento, refinamiento, aislamiento y persistencia.

Verificación de la entrega: **38 pruebas aprobadas** con Python 3.12.14,
`pip check` sin incompatibilidades y notebook ejecutado sin errores. La demo
real registrada completó el recorrido con **7 llamadas a OpenAI y 6180 tokens
totales informados**. Se recuperó su resultado desde SQLite en otro proceso.

`trazas/` contiene evidencia de nodos, delegaciones, argumentos de herramientas,
resultados y uso de tokens cuando lo informa el proveedor. Registra decisiones
públicas breves; no contiene razonamiento interno privado del modelo.
`demo_delegacion.ipynb` es la demostración exigida en la consigna.

## Archivos principales

```text
TP6/
├── state.py                     # Estado tipado y contratos Pydantic
├── agents/
│   ├── supervisor.py             # Decisión dinámica y límites
│   ├── research_agent.py         # Investigación
│   ├── analyst_agent.py          # Cómputo
│   └── common.py                 # Subgrafo ReAct con herramientas
├── graph.py                     # Grafo principal, validación final y síntesis
├── tools.py                     # Consulta de base local y cálculo exacto
├── contexts.py                  # Selección de campos por rol
├── validation.py                # Rúbrica ejecutable
├── models.py                    # Adaptador OpenAI
├── offline_demo.py              # Doble local explícito
├── main.py                      # Consola, SQLite y trazas
├── configuracion.py             # Lectura segura del .env propio
├── verificar_entorno.py         # Comprobación local
├── data/tarifas.json             # Base ficticia
├── data/fuentes/                 # Documentos fuente con secciones
├── demo_delegacion.ipynb         # Demostración del flujo
├── trazas/                      # Evidencia JSON
├── test_*.py                    # Pruebas sin API
├── GUIA_PASO_A_PASO.md           # Explicación para estudiar
├── pyproject.toml
├── requirements.txt
├── requirements-lock.txt
├── .env.example                 # Plantilla sin credenciales
└── .gitignore
```

## Límites del prototipo

- Investigación local sobre una base ficticia, permitida por la consigna; sin
  Tavily, Pinecone ni precios comerciales actuales.
- Interpretar la pregunta es responsabilidad del supervisor LLM. Se controlan
  esquema y consistencia interna, pero no se garantiza comprensión perfecta de
  solicitudes ambiguas. Conviene indicar cantidad, destino y plazo claramente.
- La demo local es limitada y no reemplaza la prueba real del modelo.
- SQLite es persistencia local para desarrollo. No implementa acceso multiusuario,
  retención automática de checkpoints ni una aplicación web.
- La síntesis usa una plantilla determinista para conservar exactamente los
  importes y las fuentes comprobadas.

## Referencias

- Consigna y diapositivas de la pre-entrega 6 compartidas en clase.
- [LangGraph: workflows y agentes](https://docs.langchain.com/oss/python/langgraph/workflows-agents).
- [LangGraph: estado y flujo con Graph API](https://docs.langchain.com/oss/python/langgraph/use-graph-api).
- [LangGraph: persistencia](https://docs.langchain.com/oss/python/langgraph/persistence).
- [PyPA: pyproject.toml](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/).
