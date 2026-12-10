# Chat CiudadSana

Servicio FastAPI dedicado al chat en tiempo real. No contiene funciones de visión, YOLO ni conexión directa a PostgreSQL. La validación de sesión se delega al backend Kotlin mediante `GET /usuarios/me`.

## Inicio local en Windows

Desde la raíz del proyecto:

```powershell
cd chat-ciudadsana
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env  # solo la primera vez; conserva un .env existente
uvicorn app.main:app --reload --host 127.0.0.1 --port 8010
```

Configura `BACKEND_API_BASE_URL=http://localhost:8081` en `.env` para desarrollo local. `FRONTEND_ORIGINS` debe incluir el origen de Angular. No copies `APP_JWT_SECRET` aquí: el servicio valida el token preguntando al backend.

Comprueba `http://127.0.0.1:8010/health`; debe responder `{"status":"ok","service":"chat-ciudadsana"}`. En la web, cierra sesión y vuelve a iniciarla después de cambiar la clave JWT del backend; luego abre **Chat en tiempo real**. Mensajes y presencia viven en memoria y se borran al reiniciar el proceso.

Para producción, despliega esta carpeta como un servicio independiente, configura `BACKEND_API_BASE_URL` con la URL pública del backend y permite los orígenes de la web en `FRONTEND_ORIGINS`. El cliente debe usar `wss://` detrás de HTTPS.
