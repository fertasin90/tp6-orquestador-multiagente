"""CLI del TP6: ejecución, traza pública acotada y checkpoints SQLite locales."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.errors import GraphRecursionError

from configuracion import BASE_DIR, load_settings
from graph import build_graph, incomplete
from models import OpenAIModels
from offline_demo import OfflineModels
from state import initial_state


DEMO_QUESTION = "Investigá las tarifas para 120 envíos mensuales a CABA. Compará el costo mensual y recomendá la opción más económica con un plazo máximo de 3 días hábiles desde el despacho. Citá las fuentes."


async def run_request(question, models, settings, *, checkpointer=None, thread_id=None):
    thread_id = thread_id or "tp6-" + uuid4().hex
    usage_start = len(models.usage)
    graph = build_graph(models, settings, checkpointer)
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": settings.recursion_limit}
    try:
        result = await graph.ainvoke(initial_state(question), config)
    except GraphRecursionError:
        # El límite duro también debe devolver un resultado legible y persistirlo.
        snapshot = await graph.aget_state(config) if checkpointer else None
        state = snapshot.values if snapshot else {"question": question, "contributions": []}
        update = await incomplete({**state, "stop_reason": "Se alcanzó RECURSION_LIMIT; se interrumpió el recorrido sin más llamadas."})
        result = {**state, **update, "contributions": state.get("contributions", []) + update["contributions"]}
        if checkpointer:
            await graph.aupdate_state(config, update, as_node="incomplete")
    trace = {
        "schema_version": 1, "mode": models.mode,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "thread_id": thread_id, "question": question,
        "task_completed": result["task_completed"], "task": result.get("task"),
        "limits": {"supervisor_rounds": settings.max_supervisor_rounds,
                   "refinements_per_agent": settings.max_refinements_per_agent,
                   "recursion_limit": settings.recursion_limit,
                   "specialist_context_chars": settings.max_specialist_context_chars},
        "contributions": result.get("contributions", []),
        "research": result.get("research"), "analysis": result.get("analysis"),
        "final_answer": result["final_answer"], "usage": models.usage[usage_start:],
    }
    return result, trace


def write_trace(trace, path):
    path = Path(path).resolve()
    if not path.is_relative_to(BASE_DIR) or path.suffix != ".json":
        raise ValueError("La traza debe ser un archivo .json dentro de TP6.")
    # No permitir que un parámetro de CLI destruya las fuentes del ejercicio.
    if path.is_relative_to(BASE_DIR / "data"):
        raise ValueError("Guardá las trazas fuera de data, por ejemplo en trazas/.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


async def execute_cli(args):
    settings = load_settings()
    settings.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    if args.thread_id and not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", args.thread_id):
        raise ValueError("thread-id admite hasta 80 letras, números, guiones y puntos.")
    async with AsyncSqliteSaver.from_conn_string(str(settings.checkpoint_path)) as memory:
        if args.inspect:
            graph = build_graph(OfflineModels(), settings, memory)
            snapshot = await graph.aget_state({"configurable": {"thread_id": args.inspect}})
            if not snapshot.values:
                print("No hay checkpoints para ese hilo.")
                return 1
            print(f"Hilo recuperado desde SQLite: {args.inspect}")
            print(f"Contribuciones guardadas: {len(snapshot.values.get('contributions', []))}")
            print(snapshot.values.get("final_answer", "Ejecución todavía sin respuesta final."))
            return 0
        models = OpenAIModels(settings) if args.real else OfflineModels()
        print("Modo REAL: esta ejecución consume saldo de OpenAI." if args.real else "Modo LOCAL: doble de modelos, grafo y herramientas reales; sin llamadas a OpenAI.")
        result, trace = await run_request(args.question, models, settings, checkpointer=memory, thread_id=args.thread_id)
    for item in trace["contributions"]:
        print(f"[{item['agent']}] {item['action']}: {item['detail']}")
    print("\n" + result["final_answer"])
    filename = args.trace or ("trazas/" + trace["thread_id"] + ".json")
    saved = write_trace(trace, BASE_DIR / filename)
    print(f"\nTraza: {saved}")
    print(f"Hilo: {trace['thread_id']} | Resultado completo: {trace['task_completed']}")
    print(f"Llamadas reales registradas: {len(trace['usage'])}")
    return 0 if result["task_completed"] else 2


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="TP6: orquestador multiagente de tarifas ficticias.")
    parser.add_argument("--real", action="store_true", help="Usar OpenAI; consume saldo. Sin este flag usa un doble local.")
    parser.add_argument("--question", "--pregunta", default=DEMO_QUESTION)
    parser.add_argument("--thread-id", help="Identificador de solicitud. Una nueva ejecución reinicia el contexto activo de ese hilo.")
    parser.add_argument("--trace", help="Ruta .json de salida relativa a TP6, fuera de data/.")
    parser.add_argument("--inspect", dest="inspect", help="Leer un hilo de SQLite sin consultar modelos.")
    args = parser.parse_args()
    try:
        return asyncio.run(execute_cli(args))
    except Exception as error:
        print(f"No se pudo completar la ejecución ({type(error).__name__}). Revisá instalación, configuración o conexión. No se muestran secretos.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
