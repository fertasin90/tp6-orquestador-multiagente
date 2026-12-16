# Cómo hicimos el TP6 y para qué sirve cada parte

Esta guía acompaña el código. Podés releerla desde VS Code y seguir el recorrido
sin hacer consultas nuevas a OpenAI. En el README están los comandos exactos.

## 1. Pasamos de un agente a un equipo coordinado

En TP5 teníamos un agente que podía usar herramientas y recordar una conversación.
En TP6 repartimos el trabajo: un supervisor organiza, un investigador obtiene
datos y un analista los procesa. Cada especialista conserva una responsabilidad
concreta y tiene herramientas adecuadas a esa responsabilidad.

No son tres computadoras ni tres claves diferentes. Son roles ejecutados por
nuestro programa, con instrucciones y contextos separados. Pueden usar el mismo
modelo de OpenAI. LangGraph organiza los pasos y comparte los resultados.

## 2. Elegimos una pregunta que necesita dos especialidades

La pregunta de demostración pide comparar 120 envíos mensuales a CABA, con
entrega en un máximo de tres días hábiles desde el despacho.

Primero hay que encontrar tarifas, abonos y plazos. Después hay que calcular
cuánto costaría cada alternativa y excluir las que incumplan el plazo. Esto
permite demostrar investigación, cómputo y una síntesis con una recomendación.

Usamos tres empresas ficticias. Los archivos dentro de `data/fuentes/` explican
sus tarifas y `data/tarifas.json` guarda esas mismas condiciones como datos
estructurados. Es una base local consultable, permitida por la consigna. No
estamos ofreciendo precios comerciales ni consultando una web en tiempo real.

## 3. Preparamos TP6 como proyecto independiente

`.venv` contiene su propio entorno de Python. Evita mezclar versiones de
herramientas con los trabajos anteriores. `pyproject.toml` declara el proyecto
y las dependencias directas con versiones fijas. `requirements.txt` indica que
se instale ese proyecto en modo editable: al modificar el código en VS Code,
se usa la versión local sin tener que copiarlo a otro lugar.

`requirements-lock.txt` registra las versiones transitivas comprobadas en este
entorno. Es una ayuda de reproducción para Windows y Python 3.12; no convierte
la aplicación en un programa independiente de Python.

La clave reutilizada está únicamente en `.env`. `.env.example` es una plantilla
vacía y `.gitignore` evita subir la clave, el entorno virtual o la base SQLite.

## 4. Definimos el estado compartido en state.py

Imaginá una carpeta de trabajo que pasa por diferentes personas. En vez de que
cada una anote datos sueltos, definimos dónde debe escribir cada resultado.

`OrchestratorState` hereda de `MessagesState`. Tiene campos para la pregunta,
los parámetros de la tarea, la investigación, el análisis, el próximo agente,
los intentos y la respuesta final. También guarda `task_completed`, que permite
distinguir una comparación completada de un cierre por falta de información.

Las clases Pydantic validan los resultados al entrar al sistema. Por ejemplo:

- `TaskSpec`: destino, cantidad y plazo solicitado.
- `ResearchResult`: tarifas con identificadores, fuentes y extractos.
- `AnalysisResult`: costos exactos y opciones que cumplen las condiciones.
- `SupervisorDecision`: próximo nodo e instrucción específica.

`contributions` registra quién hizo cada aporte. Su reducer suma las nuevas
contribuciones a las anteriores, en lugar de reemplazarlas. Es útil para seguir
el recorrido y revisar qué herramienta se ejecutó realmente.

## 5. Creamos la herramienta del investigador

`buscar_tarifas` está definida con `@tool`. Su descripción explica cuándo
usarla, qué recibe, qué devuelve y qué no permite hacer. El modelo ve esa
descripción y el esquema de sus argumentos cuando vinculamos la herramienta.

La herramienta consulta la base local para el destino solicitado. Devuelve
todos los proveedores documentados de esa zona, junto con sus IDs, tarifas,
abonos, plazos y referencias. Comprueba que los extractos existan en los
documentos fuente. Una búsqueda sin resultados se informa como tal.

Por ejemplo, no hay tarifas para Uruguay en el catálogo. Eso significa que no
podemos hacer esa comparación con las fuentes disponibles. No significa que
hayamos demostrado que ninguna empresa real del mundo envía a Uruguay.

## 6. Creamos la herramienta del analista

`comparar_costos` recibe los identificadores que recuperó investigación. No
permite inventar uno, omitir un proveedor o cambiar la cantidad de la tarea.

Los cálculos los hace Python. Guardamos los importes en centavos enteros para
evitar errores de unidades y de precisión:

```text
Rápido Sur:
120 × 390.000 centavos + 6.000.000 centavos
= 52.800.000 centavos
= 528.000,00 ARS
```

La conversión para mostrar pesos también se hace en Python. Recordamos así el
problema del TP5, donde una respuesta del modelo había convertido mal centavos
a pesos. El texto generado por el LLM no sustituye el resultado de la herramienta.

El analista además marca qué proveedores cumplen el plazo y conserva todos los
empatados en el menor costo elegible. Si ninguno cumple, lo indica explícitamente.

## 7. Armamos un ciclo ReAct para cada especialista

En `agents/common.py` hay un pequeño grafo reutilizable:

```text
Modelo → herramienta → modelo → finalizar
```

El modelo recibe su tarea y decide si llama a una herramienta mediante
`bind_tools()`. `ToolNode` ejecuta la llamada y devuelve un mensaje con el
resultado. `tools_condition` decide si quedan herramientas por ejecutar.

El investigador solo dispone de la herramienta de investigación. El analista
solo dispone de la de cálculo. Cada intento crea su propio historial local y
tiene un tope de llamadas. No puede quedar consultando indefinidamente.

## 8. Separamos el contexto en serio

El estado completo contiene información de coordinación que no necesita cada
especialista. Enviar todo a todos encarece las consultas y puede confundirlos.

`contexts.py` construye entradas con campos permitidos. El investigador recibe
su tarea y su feedback. El analista recibe su tarea y las tarifas estructuradas,
sin los mensajes antiguos ni la narración del investigador. No confiamos solo
en decirle al modelo que ignore información: esa información no se le envía.

También medimos el tamaño. Si excede el límite, el programa cierra indicando
el problema; no corta un JSON a la mitad ni elimina números silenciosamente.
Las pruebas comprueban las entradas efectivas de los adaptadores.

## 9. Implementamos el supervisor

El supervisor usa una salida estructurada para escoger `researcher`, `analyst`,
`synthesis` o `incomplete`. Su prompt incluye una rúbrica: debe haber parámetros
claros, fuentes completas y cálculos correctos antes de finalizar.

Esto sigue siendo una decisión dinámica del modelo en modo real. Python añade
protecciones: si quiere concluir antes de investigar, se lo devuelve al
especialista necesario. Si cambia los parámetros a mitad del proceso, se
detiene. Si pide corregir, la revisión tiene un máximo configurado.

El supervisor no calcula los importes ni busca las tarifas por su cuenta.
Organiza el trabajo y evalúa si los aportes son suficientes.

## 10. Conectamos el grafo principal

En `graph.py` registramos los nodos y las aristas. Después de cada especialista
se vuelve al supervisor. Por eso puede pedir una corrección antes de terminar.
La respuesta final se genera después de una nueva validación.

Hay dos salidas explícitas:

- Síntesis: hay una comparación comprobada, incluso si ninguna opción cumple.
- Cierre incompleto: faltan datos o fuentes, hubo un error o se agotó un límite.

La síntesis usa una plantilla para presentar exactamente los importes, la
elegibilidad y las fuentes verificadas. No necesita otra llamada a OpenAI.

## 11. Evitamos el supervisor infinito

Tenemos varios límites que actúan en lugares diferentes:

- `MAX_SUPERVISOR_ROUNDS`: cantidad de decisiones del supervisor.
- `MAX_REFINEMENTS_PER_AGENT`: correcciones adicionales por especialista.
- `RECURSION_LIMIT`: tope duro de pasos del grafo principal.
- Límites propios del subgrafo de cada especialista.

Los límites por defecto dejan hacer el recorrido completo y una revisión por
especialista. No equivalen a un presupuesto monetario exacto, porque cada
llamada puede usar distinta cantidad de tokens.

## 12. Conservamos los resultados con SQLite

`AsyncSqliteSaver` guarda checkpoints. `thread_id` identifica una solicitud.
`CHECKPOINTS_DB` indica la ubicación de la memoria y está documentada en el
README, incorporando la corrección del profesor del TP5.

Cerrar Python y volver a abrirlo no borra el resultado. Con `--inspect` se
recupera desde otro proceso sin llamar al modelo. Cuando se inicia una nueva
pregunta, se limpian los resultados y mensajes activos de la anterior, aunque
se use el mismo hilo. Esto mantiene el ejemplo acotado y evita contaminación.

## 13. Probamos primero sin gastar API

`OfflineModels` es un doble de prueba con decisiones por reglas. Sirve para
ejecutar y probar el grafo y las herramientas sin conexión ni saldo. Está
identificado como doble: no presentamos esa ejecución como una decisión real
de OpenAI.

La suite verifica importes, fuentes, empates, falta de cobertura, revisiones,
límites, persistencia, errores y separación de contexto. Incluye un supervisor
que insiste en repetir y otro que quiere terminar prematuramente.

## 14. Ejecutamos una demostración real y guardamos evidencia

La demostración real usa `OpenAIModels`, la clave privada autorizada y el modelo
configurado. La traza de `trazas/demo_real.json` muestra las decisiones y las
herramientas ejecutadas, junto con los resultados y tokens informados.

Son decisiones públicas breves y eventos observables. No es una transcripción
del razonamiento privado interno de la IA.

`demo_delegacion.ipynb` permite ver la delegación y reproducir el modo local.
También lee la evidencia real ya guardada sin gastar nuevamente en OpenAI.
Esto cubre la demostración en notebook exigida por la consigna.

## 15. Qué revisar al abrirlo en VS Code

1. Leer el ejemplo y el diagrama del README.
2. Abrir `state.py` para ubicar los resultados que circulan.
3. Mirar `tools.py` y seguir la fórmula de un proveedor.
4. Revisar `agents/supervisor.py` y sus decisiones posibles.
5. Ejecutar `main.py` en modo local y observar el orden de los nodos.
6. Abrir el notebook y la traza real para comparar evidencia.

El repositorio de entrega debe incluir código, fuentes, tests, README, notebook
y trazas. La clave, SQLite y el entorno virtual permanecen en tu computadora.
