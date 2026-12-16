"""Genera y ejecuta el notebook de delegación sin Jupyter y sin consultas a API."""

import ast
import asyncio
from contextlib import redirect_stdout
import inspect
import io
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def markdown(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}


def code(text):
    return {"cell_type": "code", "metadata": {}, "source": text.splitlines(keepends=True),
            "execution_count": None, "outputs": []}


cells = [
    markdown("""# TP6: demostración del flujo de delegación

Este notebook demuestra el grafo con dos especialistas y una síntesis final.
Las tarifas son ficticias. Las celdas ejecutables usan un doble local y no
consumen OpenAI. Al final se inspecciona una traza real previamente guardada.
"""),
    code("""from pathlib import Path
import sys
import json

project = Path.cwd()
if not (project / 'main.py').exists() and (project / 'TP6' / 'main.py').exists():
    project = project / 'TP6'
if not (project / 'main.py').exists():
    raise RuntimeError('Abrí el notebook desde la carpeta TP6.')
sys.path.insert(0, str(project))

from configuracion import Settings
from main import DEMO_QUESTION, run_request
from offline_demo import OfflineModels
from graph import build_graph

print('Pregunta:', DEMO_QUESTION)
print('Modo de esta ejecución: doble local explícito, sin API.')
"""),
    markdown("""## 1. Ejecutar el orquestador

El modelo doble evita consumo. El StateGraph y las herramientas son los mismos
del modo real. Observamos aportes para comprobar la ida y vuelta al supervisor.
"""),
    code("""models = OfflineModels()
result, local_trace = await run_request(DEMO_QUESTION, models, Settings())
for contribution in local_trace['contributions']:
    print(f"{contribution['agent']} -> {contribution['action']}: {contribution['detail']}")
print('Completado:', result['task_completed'])
"""),
    markdown("""## 2. Comprobar herramientas y resultado

No alcanza con que el texto diga que hubo delegación: comprobamos las llamadas
a las herramientas reales y los importes calculados.
"""),
    code("""tool_calls = [call for item in local_trace['contributions'] for call in item['tool_calls']]
assert [call['name'] for call in tool_calls] == ['buscar_tarifas', 'comparar_costos']
assert result['analysis']['recommended_ids'] == ['R-CABA']
assert result['analysis']['rows'][1]['total_cents'] == 52800000
for call in tool_calls:
    print(call['name'], call['args'])
print()
print(result['final_answer'])
"""),
    markdown("""## 3. Verificar un cierre por falta de fuentes

No hay tarifas documentadas para Uruguay. El flujo debe reconocer esa falta y
terminar sin inventar una comparación ni llamar al analista.
"""),
    code("""missing, missing_trace = await run_request('Compará 120 envíos a Uruguay', OfflineModels(), Settings())
assert not missing['task_completed']
assert missing['attempts']['analyst'] == 0
print(missing['final_answer'])
"""),
    markdown("""## 4. Inspeccionar evidencia real de OpenAI sin volver a llamar a la API

Esta celda solo lee `trazas/demo_real.json`. La traza identifica el modo, las
contribuciones, herramientas y tokens. No contiene la clave ni razonamiento
privado del modelo.
"""),
    code("""real_trace = json.loads((project / 'trazas' / 'demo_real.json').read_text(encoding='utf-8'))
assert real_trace['mode'] == 'openai'
assert real_trace['task_completed']
print('Modo de la evidencia:', real_trace['mode'])
print('Fecha UTC:', real_trace['created_at_utc'])
for item in real_trace['contributions']:
    print(f"{item['agent']} -> {item['action']}: {item['detail']}")
print('Llamadas reales registradas:', len(real_trace['usage']))
print('Tokens informados:', sum(item['tokens'].get('total_tokens', 0) for item in real_trace['usage']))
"""),
    markdown("""## 5. Diagrama del grafo ejecutable

El texto Mermaid se obtiene del grafo compilado. El README incluye una versión
rotulada en español. No hace falta usar un servicio externo de imágenes.
"""),
    code("""print(build_graph(OfflineModels(), Settings()).get_graph().draw_mermaid())
"""),
]


async def generate():
    scope = {"__name__": "__notebook__"}
    count = 0
    for index, cell in enumerate(cells):
        cell["id"] = f"tp6-cell-{index:02d}"
        if cell["cell_type"] != "code":
            continue
        count += 1
        output = io.StringIO()
        source = "".join(cell["source"])
        compiled = compile(source, f"notebook-cell-{index}", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        with redirect_stdout(output):
            result = eval(compiled, scope)
            if inspect.isawaitable(result):
                await result
        cell["execution_count"] = count
        cell["outputs"] = [{"output_type": "stream", "name": "stdout", "text": output.getvalue().splitlines(keepends=True)}]
    notebook = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3 (TP6)", "language": "python", "name": "python3"},
                 "language_info": {"name": "python", "version": "3.12.14"}}, "nbformat": 4, "nbformat_minor": 5}
    (ROOT / "demo_delegacion.ipynb").write_text(json.dumps(notebook, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Notebook generado y ejecutado: {count} celdas de código; sin llamadas a API.")


if __name__ == "__main__":
    asyncio.run(generate())
