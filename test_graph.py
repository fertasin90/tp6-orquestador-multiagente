"""Flujo, revisión, parada, evidencia y aislamiento; ningún test requiere clave."""

import json
import tempfile
from pathlib import Path
import unittest

from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.checkpoint.memory import InMemorySaver

from agents.common import run_specialist
from configuracion import Settings
from graph import build_graph
from main import DEMO_QUESTION, run_request
from offline_demo import OfflineModels
from state import SupervisorDecision, TaskSpec, initial_state
from tools import calculate_costs, research_tool, research_zone
from validation import inspect_evidence


class TestGraph(unittest.IsolatedAsyncioTestCase):
    async def test_flujo_completo_delega_dos_dominios_y_sintetiza(self):
        models = OfflineModels()
        result, trace = await run_request(DEMO_QUESTION, models, Settings())
        self.assertTrue(result["task_completed"])
        self.assertEqual([c["agent"] for c in trace["contributions"]], ["supervisor", "researcher", "supervisor", "analyst", "supervisor", "synthesis"])
        self.assertEqual([c["name"] for item in trace["contributions"] for c in item["tool_calls"]], ["buscar_tarifas", "comparar_costos"])
        self.assertIn("528.000,00 ARS", result["final_answer"])
        self.assertEqual(trace["usage"], [])

    async def test_finalizacion_prematura_se_envia_a_especialistas(self):
        class Premature(OfflineModels):
            async def decide(self, context):
                decision = await super().decide(context)
                return decision.model_copy(update={"next_agent": "synthesis"})
        result, _ = await run_request(DEMO_QUESTION, Premature(), Settings())
        self.assertTrue(result["task_completed"])
        self.assertEqual(result["attempts"], {"researcher": 1, "analyst": 1})

    async def test_supervisor_que_repite_termina_por_maximo_de_revisiones(self):
        class Repeating(OfflineModels):
            async def decide(self, context):
                decision = await super().decide(context)
                return decision.model_copy(update={"next_agent": "researcher"})
        result, _ = await run_request(DEMO_QUESTION, Repeating(), Settings())
        self.assertFalse(result["task_completed"])
        self.assertEqual(result["attempts"]["researcher"], 2)
        self.assertIn("revisiones", result["final_answer"])

    async def test_maximo_global_cierra_antes_de_otra_llamada(self):
        models = OfflineModels()
        result, _ = await run_request(DEMO_QUESTION, models, Settings(max_supervisor_rounds=1))
        self.assertFalse(result["task_completed"])
        self.assertIn("rondas", result["final_answer"])
        self.assertEqual(len([c for c in models.contexts if c[0] == "supervisor"]), 1)

    async def test_revisiones_cero_no_permite_reintento(self):
        class Repeating(OfflineModels):
            async def decide(self, context):
                return (await super().decide(context)).model_copy(update={"next_agent": "researcher"})
        result, _ = await run_request(DEMO_QUESTION, Repeating(), Settings(max_refinements_per_agent=0))
        self.assertEqual(result["attempts"]["researcher"], 1)
        self.assertFalse(result["task_completed"])

    async def test_investigacion_incompleta_se_refina_antes_del_analisis(self):
        attempts = []
        async def initially_incomplete(state):
            attempts.append(1)
            research = research_zone(state["task"]["zone"]).model_dump()
            if len(attempts) == 1:
                research["quotes"] = research["quotes"][:1]
            return {"research": research, "analysis": None}
        graph = build_graph(OfflineModels(), Settings(), specialist_nodes={"researcher": initially_incomplete})
        result = await graph.ainvoke(initial_state(DEMO_QUESTION), {"recursion_limit": 20})
        self.assertTrue(result["task_completed"])
        self.assertEqual(len(attempts), 2)
        self.assertEqual(len(result["research"]["quotes"]), 3)

    async def test_sin_cobertura_cierra_sin_analista(self):
        result, _ = await run_request("Compará 120 envíos a Uruguay", OfflineModels(), Settings())
        self.assertFalse(result["task_completed"])
        self.assertIn("URUGUAY", result["final_answer"])
        self.assertEqual(result["attempts"]["analyst"], 0)

    async def test_sin_cantidad_no_inventa_parametros(self):
        result, _ = await run_request("Compará envíos a CABA", OfflineModels(), Settings())
        self.assertFalse(result["task_completed"])
        self.assertIsNone(result["task"])

    async def test_decision_invalida_cierra_sin_exponer_error_crudo(self):
        class Invalid(OfflineModels):
            async def decide(self, context):
                raise RuntimeError("CANARIO_SECRETO")
        result, trace = await run_request(DEMO_QUESTION, Invalid(), Settings())
        self.assertFalse(result["task_completed"])
        self.assertNotIn("CANARIO_SECRETO", json.dumps(trace))

    async def test_no_se_permite_cambiar_cantidad_a_mitad_de_tarea(self):
        class Changing(OfflineModels):
            async def decide(self, context):
                decision = await super().decide(context)
                if json.loads(context)["task"]:
                    decision.task.shipments = 999
                return decision
        result, _ = await run_request(DEMO_QUESTION, Changing(), Settings())
        self.assertFalse(result["task_completed"])
        self.assertEqual(result["task"]["shipments"], 120)

    async def test_limite_duro_devuelve_resultado_y_checkpoint_final(self):
        with tempfile.TemporaryDirectory() as directory:
            async with AsyncSqliteSaver.from_conn_string(str(Path(directory) / "memory.db")) as memory:
                result, _ = await run_request(DEMO_QUESTION, OfflineModels(), Settings(recursion_limit=1), checkpointer=memory, thread_id="limit")
                self.assertFalse(result["task_completed"])
                self.assertIn("RECURSION_LIMIT", result["final_answer"])
                graph = build_graph(OfflineModels(), Settings(), memory)
                snapshot = await graph.aget_state({"configurable": {"thread_id": "limit"}})
                self.assertEqual(snapshot.next, ())
                self.assertEqual(snapshot.values["final_answer"], result["final_answer"])

    async def test_contexto_excesivo_cierra_sin_invocar_especialista(self):
        models = OfflineModels()
        result, _ = await run_request(DEMO_QUESTION, models, Settings(max_specialist_context_chars=1000))
        self.assertFalse(result["task_completed"])
        self.assertIn("contexto", result["final_answer"])
        self.assertFalse(any(role == "analyst" for role, _ in models.contexts))

    async def test_checkpoint_sobrevive_a_cerrar_y_reabrir_conexion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "memory.db")
            async with AsyncSqliteSaver.from_conn_string(path) as memory:
                original, _ = await run_request(DEMO_QUESTION, OfflineModels(), Settings(), checkpointer=memory, thread_id="persistent")
            async with AsyncSqliteSaver.from_conn_string(path) as memory:
                graph = build_graph(OfflineModels(), Settings(), memory)
                snapshot = await graph.aget_state({"configurable": {"thread_id": "persistent"}})
                self.assertEqual(snapshot.values["analysis"], original["analysis"])
                self.assertEqual(len(snapshot.values["contributions"]), 6)

    async def test_hilos_y_nuevas_solicitudes_no_mezclan_contextos(self):
        models = OfflineModels()
        memory = InMemorySaver()
        await run_request(DEMO_QUESTION, models, Settings(), checkpointer=memory, thread_id="A")
        result, _ = await run_request("Compará 10 envíos a GBA", models, Settings(), checkpointer=memory, thread_id="A")
        other, _ = await run_request("Compará 20 envíos a CABA", models, Settings(), checkpointer=memory, thread_id="B")
        self.assertEqual(result["task"]["zone"], "GBA")
        self.assertEqual(result["task"]["shipments"], 10)
        self.assertEqual(len(result["messages"]), 2)
        self.assertEqual(len(result["contributions"]), 6)
        self.assertEqual(other["task"]["shipments"], 20)

    async def test_especialista_que_no_para_tiene_tope_local(self):
        class Endless(OfflineModels):
            async def specialist(self, role, messages, tools):
                return AIMessage(content="", tool_calls=[{"name": tools[0].name, "args": {"zone": "CABA"}, "id": "test-call"}])
        with self.assertRaisesRegex(ValueError, "límite"):
            await run_specialist("researcher", "Investigá", '{"task": {"zone": "CABA"}}',
                                 [research_tool(TaskSpec(zone="CABA", shipments=120))], Endless(), 12000)

    async def test_contaminacion_no_alcanza_los_modelos_especialistas(self):
        models = OfflineModels()
        state = initial_state(DEMO_QUESTION)
        state["extra"] = "CANARIO_PRIVADO"
        graph = build_graph(models, Settings())
        await graph.ainvoke(state, {"recursion_limit": 20})
        for role, payload in models.contexts:
            if role in {"researcher", "analyst"}:
                self.assertNotIn("messages", payload)
                self.assertNotIn("contributions", payload)
                self.assertNotIn("CANARIO_PRIVADO", json.dumps(payload))


class TestValidation(unittest.TestCase):
    def test_rubrica_detecta_calculo_alterado(self):
        task = TaskSpec(zone="CABA", shipments=120)
        research = research_zone("CABA")
        analysis = calculate_costs(task, research, [q.quote_id for q in research.quotes]).model_dump()
        analysis["rows"][0]["total_cents"] = 1
        self.assertIn("analyst", inspect_evidence({"task": task.model_dump(), "research": research.model_dump(), "analysis": analysis}))


if __name__ == "__main__":
    unittest.main()
