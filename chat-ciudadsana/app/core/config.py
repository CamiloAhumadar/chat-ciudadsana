from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8010
    yolo_model_path: str = ""
    yolo_confidence_threshold: float = 0.35
    yolo_image_max_bytes: int = 10 * 1024 * 1024
    backend_api_base_url: str = "https://backendciudadsana.onrender.com"
    backend_auth_timeout_seconds: float = 5.0
    frontend_origins: str = "http://localhost:4200,http://127.0.0.1:4200"


settings = Settings()
