"""Grafo jerárquico asíncrono: el supervisor es el único router entre especialistas."""

from typing import Literal

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph

from agents.analyst_agent import make_analyst
from agents.research_agent import make_researcher
from agents.supervisor import make_supervisor
from contexts import ContextTooLarge
from state import AnalysisResult, Contribution, OrchestratorState, ResearchResult
from validation import inspect_evidence


def route_supervisor(state: OrchestratorState) -> Literal["researcher", "analyst", "synthesis", "incomplete"]:
    return state["next_agent"]


def guarded_specialist(node, role):
    async def guarded(state):
        try:
            return await node(state)
        except ContextTooLarge:
            return {"stop_reason": "El contexto seleccionado excedió el límite configurado.",
                    "contributions": [Contribution(agent=role, action="limite_contexto", detail="Sin llamada al modelo con contexto excesivo.").model_dump()]}
        except Exception as error:
            # Nunca volcar excepciones de proveedores: podrían incluir datos privados.
            errors = {**state.get("specialist_errors", {}), role: f"Falló el especialista ({type(error).__name__}); se requiere revisión."}
            update = {"analysis": None, "specialist_errors": errors,
                      "contributions": [Contribution(agent=role, action="error",
                          detail=f"Intento sin resultado válido ({type(error).__name__}); vuelve al supervisor.").model_dump()]}
            if role == "researcher":
                update["research"] = None
            return update
    return guarded


def render_answer(state):
    research = ResearchResult.model_validate(state["research"])
    analysis = AnalysisResult.model_validate(state["analysis"])
    lines = ["Comparación con tarifas ficticias de prueba (ARS, paquetes estándar de hasta 1 kg).",
             f"Destino: {analysis.zone}. Envíos mensuales: {analysis.shipments}.",
             "Plazo: " + (f"hasta {analysis.max_delivery_days} días hábiles desde el despacho." if analysis.max_delivery_days is not None else "sin restricción solicitada."),
             "", "| Proveedor | Costo mensual | Plazo máximo hábil | Cumple plazo |", "| --- | ---: | ---: | --- |"]
    for row in analysis.rows:
        lines.append(f"| {row.provider} | {row.total_ars} | {row.delivery_days} días | {'Sí' if row.eligible else 'No'} |")
    recommended = [r for r in analysis.rows if r.quote_id in analysis.recommended_ids]
    if recommended:
        names = ", ".join(r.provider for r in recommended)
        lines.extend(["", f"Menor costo que cumple el plazo: {names}, por {recommended[0].total_ars} al mes."])
    else:
        lines.extend(["", "Ningún proveedor documentado cumple el plazo solicitado; no hay una opción elegible."])
    lines.extend(["", "Cálculo: cantidad de envíos × tarifa por envío + abono mensual (una vez).", "", "Fuentes verificadas:"])
    for quote in research.quotes:
        lines.append(f"- [{quote.quote_id}] {quote.source}: {quote.excerpt}")
    return "\n".join(lines)


async def synthesis(state):
    # Segunda barrera antes de publicar; no delegar números finales al LLM.
    if inspect_evidence(state):
        return await incomplete({**state, "stop_reason": "La validación final detectó evidencia insuficiente o inconsistente."})
    answer = render_answer(state)
    return {"final_answer": answer, "task_completed": True,
            "messages": [AIMessage(content=answer, name="synthesis")],
            "contributions": [Contribution(agent="synthesis", action="finalizar", detail="Fuentes y cálculos revalidados antes de responder.").model_dump()]}


async def incomplete(state):
    reason = state.get("stop_reason") or "No se obtuvo evidencia suficiente."
    answer = "No puedo completar la comparación: " + reason + " No se inventaron tarifas ni resultados."
    return {"final_answer": answer, "task_completed": False,
            "messages": [AIMessage(content=answer, name="incomplete")],
            "contributions": [Contribution(agent="incomplete", action="cerrar", detail=reason).model_dump()]}


def build_graph(models, settings, checkpointer=None, *, specialist_nodes=None):
    supervisor = make_supervisor(models, settings)

    async def safe_supervisor(state):
        try:
            return await supervisor(state)
        except Exception as error:
            return {"next_agent": "incomplete", "stop_reason": f"No se pudo validar la decisión del supervisor ({type(error).__name__})."}

    custom = specialist_nodes or {}
    builder = StateGraph(OrchestratorState)
    builder.add_node("supervisor", safe_supervisor)
    builder.add_node("researcher", guarded_specialist(custom.get("researcher", make_researcher(models, settings)), "researcher"))
    builder.add_node("analyst", guarded_specialist(custom.get("analyst", make_analyst(models, settings)), "analyst"))
    builder.add_node("synthesis", synthesis)
    builder.add_node("incomplete", incomplete)
    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges("supervisor", route_supervisor,
        {"researcher": "researcher", "analyst": "analyst", "synthesis": "synthesis", "incomplete": "incomplete"})
    builder.add_edge("researcher", "supervisor")
    builder.add_edge("analyst", "supervisor")
    builder.add_edge("synthesis", END)
    builder.add_edge("incomplete", END)
    return builder.compile(checkpointer=checkpointer)
