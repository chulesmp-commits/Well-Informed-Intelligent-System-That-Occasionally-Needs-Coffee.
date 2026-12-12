import json
import re
from typing import Any
import httpx
from loguru import logger
from backend.core.config import settings
from backend.core.events import EventBus
from backend.pc_control.executor import PCController
from backend.pc_control.tools import OLLAMA_TOOLS_SCHEMA

PLANNER_SYSTEM_PROMPT = """
Eres el módulo de planificación estratégica de Winston.
Divide el objetivo del usuario en una secuencia corta de pasos concretos usando únicamente estas herramientas:
- get_system_status (ver CPU, RAM, disco, batería)
- list_files (listar archivos de una carpeta)
- create_folder (crear una carpeta nueva)
- create_text_file (crear o escribir un archivo de texto)
- read_text_file (leer un archivo de texto)
- open_application (abrir un programa vacío)
- open_file (abrir un archivo existente en pantalla)
- close_application (cerrar un programa - requiere permiso)
- delete_file (borrar un archivo - requiere permiso)

Responde ÚNICAMENTE con una lista JSON válida (máximo 5 pasos), sin texto adicional ni markdown:
[
  {"step": 1, "action": "Descripción clara del primer paso"},
  {"step": 2, "action": "Descripción clara del segundo paso"}
]
""".strip()

EXECUTOR_SYSTEM_PROMPT = """
Eres Winston ejecutando un plan paso a paso en Windows.
En cada turno recibirás el paso actual del plan y los resultados de los pasos anteriores.

REGLAS ESTRICTAS:
1. Para completar el paso actual DEBES llamar obligatoriamente a la herramienta correspondiente (`tool_calls`). Nunca finjas con texto que has hecho una acción sin llamar a la herramienta.
2. Usa exactamente los datos reales obtenidos en los pasos anteriores.
3. Una vez ejecutada la herramienta y recibido su resultado, responde en una frase corta confirmando el resultado real.
""".strip()

FINAL_SUMMARY_PROMPT = """
Eres Winston (estilo J.A.R.V.I.S., cercano, claro y con un toque sutil de humor).
Acabas de ejecutar un objetivo autónomo para el usuario.
Redacta un informe final claro, honesto y conciso basándote estrictamente en la bitácora real: indica qué pasos tuvieron éxito, qué datos obtuviste y si algún paso falló o fue cancelado por el usuario.
""".strip()


class AutonomousAgent:
    """Agente autónomo con ciclo Planificar -> Ejecutar -> Verificar -> Informar."""

    def __init__(self, events: EventBus, pc_control: PCController) -> None:
        self.events = events
        self.pc_control = pc_control
        self.base_url = settings.ollama_base_url
        self.model = settings.default_ai_model

    def _clean_json(self, raw: str) -> str:
        cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
        cleaned = cleaned.replace("```json", "").replace("```", "").strip()
        return cleaned

    async def _create_plan(self, goal: str) -> list[dict[str, Any]]:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Objetivo del usuario: {goal}"},
            ],
            "stream": False,
            "think": False,
        }

        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=payload)
                response.raise_for_status()
                raw = response.json().get("message", {}).get("content", "")

            plan = json.loads(self._clean_json(raw))
            if isinstance(plan, list) and len(plan) > 0:
                return plan[:5]
        except Exception as e:
            logger.warning(f"Fallo al parsear plan JSON, usando plan directo: {e}")

        return [{"step": 1, "action": goal}]

    async def run_goal(self, goal: str) -> str:
        logger.info(f"Agente Autónomo activado para objetivo: '{goal}'")
        await self.events.publish("agent_started", {"goal": goal})

        print(" " * 40, end="\r")
        print("\n" + "=" * 65)
        print("  [AGENTE AUTÓNOMO WINSTON — PLANIFICANDO OBJETIVO]")
        print(f"  Objetivo: {goal}")
        print("=" * 65)

        plan = await self._create_plan(goal)
        await self.events.publish("agent_plan_created", {"plan": plan})

        print("\n  Plan de ejecución trazado:")
        for item in plan:
            print(f"   {item.get('step', '-')}. {item.get('action', '')}")
        print("-" * 65)

        execution_log: list[str] = []
        total_steps = len(plan)

        async with httpx.AsyncClient(timeout=120.0) as client:
            for idx, item in enumerate(plan, start=1):
                step_desc = str(item.get("action", ""))
                print(f"\n  [Paso {idx}/{total_steps}] Ejecutando: {step_desc}")
                await self.events.publish("agent_step_started", {"step": idx, "total": total_steps, "action": step_desc})

                history_context = "\n".join(execution_log) if execution_log else "Ninguno todavía."
                step_messages: list[dict[str, Any]] = [
                    {"role": "system", "content": EXECUTOR_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"OBJETIVO GENERAL: {goal}\n"
                            f"RESULTADOS PREVIOS:\n{history_context}\n\n"
                            f"TAREA ACTUAL (Paso {idx} de {total_steps}): {step_desc}\n"
                            f"Invoca ahora la herramienta necesaria para ejecutar esta tarea."
                        ),
                    },
                ]

                step_summary = ""
                tools_executed = 0

                for attempt in range(4):
                    payload = {
                        "model": self.model,
                        "messages": step_messages,
                        "tools": OLLAMA_TOOLS_SCHEMA,
                        "stream": False,
                        "think": False,
                    }
                    response = await client.post(f"{self.base_url}/api/chat", json=payload)
                    response.raise_for_status()
                    assistant_msg = response.json().get("message", {})

                    tool_calls = assistant_msg.get("tool_calls") or []
                    if not tool_calls:
                        # Si el modelo intentó responder solo con texto sin ejecutar ninguna herramienta, lo forzamos
                        if tools_executed == 0 and attempt < 2:
                            step_messages.append(assistant_msg)
                            step_messages.append({
                                "role": "user",
                                "content": "ERROR: No has invocado ninguna herramienta. No escribas texto; llama obligatoriamente a la herramienta correspondiente ahora.",
                            })
                            continue

                        raw_text = assistant_msg.get("content", "")
                        step_summary = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
                        break

                    step_messages.append(assistant_msg)
                    for call in tool_calls:
                        fn = call.get("function", {})
                        tool_name = fn.get("name", "")
                        args = fn.get("arguments", {})
                        if not isinstance(args, dict):
                            args = {}

                        print(f"    -> Herramienta: {tool_name}({args})")
                        tool_output = await self.pc_control.execute_tool(tool_name, args)
                        print(f"    -> Verificación: {tool_output.splitlines()[0]}")
                        tools_executed += 1

                        step_messages.append({"role": "tool", "content": tool_output})

                record = f"Paso {idx} ({step_desc}): {step_summary or 'Completado'}"
                execution_log.append(record)
                await self.events.publish("agent_step_completed", {"step": idx, "summary": step_summary})

        print("\n" + "=" * 65)
        print("  [AGENTE AUTÓNOMO — GENERANDO INFORME FINAL]")
        print("=" * 65 + "\n")

        final_payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": FINAL_SUMMARY_PROMPT},
                {
                    "role": "user",
                    "content": f"Objetivo pedido: {goal}\n\nBitácora de ejecución:\n" + "\n".join(execution_log),
                },
            ],
            "stream": False,
            "think": False,
        }

        async with httpx.AsyncClient(timeout=90.0) as client:
            final_res = await client.post(f"{self.base_url}/api/chat", json=final_payload)
            final_res.raise_for_status()
            raw_final = final_res.json().get("message", {}).get("content", "")
            clean_final = re.sub(r"<think>.*?</think>", "", raw_final, flags=re.DOTALL).strip()

        await self.events.publish("agent_finished", {"goal": goal, "report": clean_final})
        return clean_final