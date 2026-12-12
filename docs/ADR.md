# Registro de Decisiones Arquitectónicas (ADR) - Proyecto Winston

## ADR-001: Stack Tecnológico Base
- **Estado:** Aprobado
- **Decisión:** Python 3.12 + FastAPI + SQLite + Interfaz Web/HUD local.

## ADR-002: Motor de IA Inicial Local (Ollama)
- **Estado:** Aprobado
- **Decisión:** Ollama (`http://localhost:11434`) con el modelo local `qwen3.5:9b`.

## ADR-003: Núcleo Asíncrono y Bus de Eventos (Fase 2)
- **Estado:** Aprobado
- **Decisión:** Implementar `EventBus` asíncrono y `WinstonCore` desacoplado de la interfaz.

## ADR-004: Sistema de Memoria Persistente en SQLite (Fase 3)
- **Estado:** Aprobado
- **Decisión:** SQLite (`data/winston_memory.db`) con clasificación permanente/temporal y extracción automática de hechos relevantes.

## ADR-005: Control de Windows y Autonomía Supervisada (Fase 4)
- **Estado:** Aprobado
- **Decisión:** Herramientas nativas de Windows (`psutil`, `taskkill`, `pathlib`) divididas en niveles `SAFE` y `REQUIRES_APPROVAL` con bloqueo obligatorio hasta recibir autorización explícita del usuario.

## ADR-006: Agente Autónomo Planificador (Fase 5)
- **Estado:** Aprobado
- **Decisión:** Implementar `AutonomousAgent` con arquitectura *Planificar → Ejecutar paso a paso → Verificar → Sintetizar*, activable tanto por lenguaje natural como explícitamente vía `/agente`.

## ADR-007: Motor de Voz Híbrido Local/Neural (Fase 6)
- **Estado:** Aprobado
- **Decisión:** STT local mediante `faster-whisper` (`base`, int8) con detección de silencio en `sounddevice`, combinado con TTS neuronal masculino (`es-ES-AlvaroNeural` vía `edge-tts` y `pygame`) y modo manos libres continuo.

## ADR-008: Interfaz Gráfica HUD en Tiempo Real (Fase 7)
- **Estado:** Aprobado
- **Decisión:** Implementar servidor FastAPI + WebSockets (`backend/api/server.py`) conectado a un HUD reactivo (`frontend/index.html`) lanzado como ventana dedicada de escritorio (`--app`), con visualización de estado del núcleo, panel de memoria SQLite, controles de voz y modal de autorización supervisada.