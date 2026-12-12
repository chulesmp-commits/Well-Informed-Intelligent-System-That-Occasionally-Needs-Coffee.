# W.I.N.S.T.O.N.
**Well-Informed Intelligent System That Occasionally Needs Coffee**

Asistente personal de inteligencia artificial 100 % local para Windows, inspirado en J.A.R.V.I.S., con control por voz, visión de pantalla, automatización web y memoria persistente.

---

## ✨ Funciones principales

* **🎙️ Voz e Interfaz HUD:** Activación por palabra clave (*"Winston"*), síntesis de voz neural, consola de mando directa e indicador visual reactivo en pantalla (reborde + esfera flotante).
* **👁️ Visión Artificial e Interacción Visual:** Captura y analiza lo que ocurre en tu pantalla en tiempo real y hace clic sobre botones, carpetas o textos visibles en cualquier ventana de Windows.
* **🖥️ Control del PC y Audio:** Ajuste exacto del volumen maestro (ej. *"pon el volumen al 50"*), control global de ratón y teclado, apertura/cierre de programas y gestión de archivos bajo **Autonomía Supervisada** (pide autorización antes de acciones sensibles).
* **🌐 Automatización Web:**
  * **Google Classroom, Docs y Gemini:** Revisa tareas pendientes y envía enunciados directamente a Gemini o a un documento nuevo de Google Docs.
  * **YouTube:** Busca canales o vídeos y pulsa el que le indiques por su posición (*"haz clic en el segundo vídeo"*).
  * **WhatsApp Web supervisado:** Abre chats y redacta borradores de mensajes sin pulsar *Enviar* por su cuenta.
  * **Búsqueda rápida en internet:** Consulta el tiempo y datos actuales en segundo plano.
* **🧠 Memoria Persistente:** Guarda recuerdos temporales o permanentes en base de datos local (`SQLite`).
* **🎮 Modo Juego (GPU):** Descarga el modelo de la tarjeta gráfica al instante para liberar toda la VRAM al jugar.
* **🔄 Auto-actualización en 1 clic:** Detecta nuevas versiones en GitHub al iniciar y las instala manteniendo intactos tus recuerdos y sesiones.

---

## 📥 Instalación rápida (Para usuarios y testers)

1. **Instala Ollama:** Descárgalo desde [ollama.com](https://ollama.com) e instálalo en Windows.
2. **Descarga el modelo neuronal:** Abre una terminal (CMD o PowerShell) y ejecuta:
   ```bash
   ollama pull qwen3.5:9b
   ```
3. **Descarga W.I.N.S.T.O.N.:** Ve a la sección [Releases](https://github.com/chulesmp-commits/Well-Informed-Intelligent-System-That-Occasionally-Needs-Coffee/releases/latest) de este repositorio y descarga el archivo **`WINSTON-v1.0.0.zip`** (o la versión más reciente).
4. **Descomprime y ejecuta:** Extrae toda la carpeta en una ruta fija (por ejemplo, `C:\WINSTON`) y haz doble clic en **`WINSTON.exe`**.

> **Actualizaciones automáticas:** Cada vez que se publique una nueva versión en GitHub, aparecerá un aviso verde en la parte superior de Winston con el botón **"Actualizar ahora"**. Púlsalo para actualizar automáticamente sin perder tus recuerdos ni tus sesiones iniciadas.

---

## 🛠️ Instalación para desarrollo (Código fuente)

Si quieres editar el código o colaborar en el proyecto:

```bash
git clone [https://github.com/chulesmp-commits/Well-Informed-Intelligent-System-That-Occasionally-Needs-Coffee.git](https://github.com/chulesmp-commits/Well-Informed-Intelligent-System-That-Occasionally-Needs-Coffee.git)
cd Well-Informed-Intelligent-System-That-Occasionally-Needs-Coffee
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
python -m backend.main
```

### Cómo compilar una nueva versión distribuible
1. Actualiza el número de versión en `backend/core/version.py` (ej. `"1.0.1"`).
2. Ejecuta `python build_exe.py` para compilar `WINSTON.exe` y generar el `.zip` limpio en `dist/` listo para subir a GitHub Releases.

---

## 🚀 Primeros pasos y comandos de ejemplo

### Configuración inicial de cuentas (solo se hace una vez)
Para que Winston pueda revisar tus clases o preparar mensajes, inicia sesión una vez en su navegador persistente:
* Dile: **"Winston, abre Google Classroom"** e inicia sesión con tu cuenta.
* Dile: **"Winston, abre WhatsApp"** y escanea el código QR si deseas usar borradores de mensajes.

### Ejemplos de órdenes por voz o chat
* *"Winston, dime el tiempo en Granada hoy"*
* *"Winston, mira mi pantalla y dime qué error aparece"*
* *"Winston, busca en YouTube el canal de Vegetta777"* → *"Haz clic en el segundo vídeo"*
* *"Winston, pon el volumen al 50"*
* *"Winston, revisa mis tareas en Google Classroom y pásamelas a Gemini"*
* *"Winston, recuerda que mañana tengo examen"*
* *"Winston, activa el modo juego"*