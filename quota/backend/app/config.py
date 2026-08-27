import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
# 容器部署时通过 DATA_DIR 环境变量指定数据目录(如 /app/data),
# 否则默认使用项目根下的 data 目录(宿主机开发布局)
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))

# 自动加载 .env 文件
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    with open(_env_file) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("'\"")
            if not os.environ.get(key):  # 仅当 env 未设置时写入
                os.environ[key] = value

DATABASE_URL = f"sqlite+aiosqlite:///{DATA_DIR}/quota.db"

JWT_SECRET = os.environ.get("JWT_SECRET", "dev-jwt-secret-key")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 8760  # 365 days - 开发环境长期有效

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-v4-flash")
LLM_SUPPORTS_REASONING = os.environ.get("LLM_SUPPORTS_REASONING", "true").lower() in ("true", "1", "yes")
LLM_MATCH_ENABLED = True

UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
