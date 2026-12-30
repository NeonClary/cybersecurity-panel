"""
Centralized application configuration.

Reads ``config.yaml`` from the project root (two levels above this file) and
validates it with Pydantic models.  Every setting falls back to environment
variables when the YAML value is empty, so existing ``.env`` workflows keep
working.
"""

import os
import logging
import colorsys
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from colorhash import ColorHash

import httpx
import yaml
from pydantic import BaseModel, validator, Field, model_validator

from app.utils.avatar_helpers import get_bundled_avatar_path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class _IconValidatorMixin(BaseModel):
    """Validates that the ``icon`` field is a known Lucide icon name."""

    @model_validator(mode="after")
    def _validate_icon(self):
        from app.utils.lucide_icons import get_valid_icon_names

        valid = get_valid_icon_names()
        if valid and self.icon not in valid:
            raise ValueError(
                f"Unknown icon {self.icon!r}. "
                f"Must be a valid Lucide icon name."
            )
        return self


class FeatureConfig(_IconValidatorMixin):
    title: str = ""
    description: str = ""
    icon: str = "HelpCircle"


class UserAvatarOption(BaseModel):
    id: str
    icon: str = "User"
    color: str = "#2563EB"
    bg: str = "#EFF6FF"


class AppConfig(BaseModel):
    title: str = "Advisor Canvas"
    subtitle: str = "AI-Powered Guidance"
    primary_color: str = "#7C3AED"
    footer_text: str = ""
    user_avatars: List[UserAvatarOption] = []


class GuestGoalChip(BaseModel):
    title: str = ""
    detail: str = ""


class HomepageConfig(BaseModel):
    headline_prefix: str = "Get Guidance from"
    headline_highlight: str = "Advisor Personas"
    description: str = ""
    features_title: str = "Why Choose Our Advisory Panel?"
    features: List[FeatureConfig] = []
    guest_goals: Dict[str, GuestGoalChip] = {}


class AcademicStage(BaseModel):
    value: str = ""
    label: str = ""


class LoginConfig(BaseModel):
    subtitle: str = "Sign in to continue"
    signup_subtitle: str = "Create your account to get personalized guidance from expert advisors"
    academic_stages: List[AcademicStage] = []
    knowledge_levels: List[AcademicStage] = []
    timezones: List[AcademicStage] = []


class ExampleCategory(_IconValidatorMixin):
    title: str
    icon: str = "BookOpen"
    color: str = "#3B82F6"
    bg_color: str = "#EFF6FF"
    suggestions: List[str] = []


class IntakeChipConfig(BaseModel):
    id: str
    label: str
    prompt: str = ""
    free_text: bool = False


class IntakeConfig(BaseModel):
    greeting: str = "What cybersecurity problem should we work on first?"
    greeting_subheader: str = (
        "I can help with threats, controls, incidents, compliance, or your security career."
    )
    chips: List[IntakeChipConfig] = []
    # Optional persona-keyed chip lists for Explore-as-guest (personal|business|other)
    by_persona: Dict[str, List[IntakeChipConfig]] = {}


class ChatPageConfig(BaseModel):
    placeholder: str = "Ask your advisors anything..."
    examples: List[ExampleCategory] = []
    # Optional persona-keyed example grids for Explore-as-guest
    examples_by_persona: Dict[str, List[ExampleCategory]] = {}
    intake: IntakeConfig = IntakeConfig()


class PersonaItemConfig(_IconValidatorMixin):
    id: str
    name: str
    enabled: bool = True
    role: str = ""
    summary: str = ""
    color: Optional[str] = None
    bg_color: Optional[str] = None
    dark_color: Optional[str] = None
    dark_bg_color: Optional[str] = None
    icon: str = "HelpCircle"
    avatar: Optional[str] = None
    temperature: int = 5
    persona_prompt: str = ""

    @model_validator(mode='after')
    def _auto_generate_colors(self):
        if self.color is None:
            generated = generate_persona_colors(self.name)
            self.color = generated["color"]
            self.bg_color = generated["bg_color"]
            self.dark_color = generated["dark_color"]
            self.dark_bg_color = generated["dark_bg_color"]
        return self

    def _resolve_image(self) -> str:
        """Resolve the persona's visual representation as a URI string.

        Returns the avatar as a URI the frontend can dispatch on by scheme:

        - ``https://…`` / ``http://…`` - external image URL
        - ``/api/avatars/bundled/…`` - server-relative path for a bundled file
        - ``icon://<LucideIconName>`` - render a Lucide icon component

        Falls back to ``icon://`` when a bundled avatar name doesn't match a
        file on disk or when an external URL is unreachable.
        """
        if self.avatar is None:
            return f"icon://{self.icon}"
        if self.avatar.startswith(("http://", "https://")):
            try:
                resp = httpx.head(self.avatar, timeout=5, follow_redirects=True)
                if resp.is_success:
                    return self.avatar
                logger.warning(
                    "Avatar URL %r returned status %d for persona %r, falling back to icon.",
                    self.avatar, resp.status_code, self.id,
                )
            except httpx.HTTPError as exc:
                logger.warning(
                    "Avatar URL %r unreachable for persona %r (%s), falling back to icon.",
                    self.avatar, self.id, exc,
                )
            return f"icon://{self.icon}"
        if get_bundled_avatar_path(self.avatar) is None:
            logger.warning(
                "Bundled avatar %r not found for persona %r, falling back to icon.",
                self.avatar, self.id,
            )
            return f"icon://{self.icon}"
        # Default to empty string (→ relative URL) so single-origin Spaces
        # deployments serve avatars off the same host as the SPA. Local
        # ``npm start`` development setups can still set REACT_APP_API_URL
        # explicitly to point at the backend on a different port.
        base = os.getenv("REACT_APP_API_URL", "").rstrip("/")
        return f"{base}/api/avatars/bundled/{self.avatar}"

    def to_frontend_config(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "summary": self.summary,
            "color": self.color,
            "bg_color": self.bg_color,
            "dark_color": self.dark_color,
            "dark_bg_color": self.dark_bg_color,
            "image": self._resolve_image(),
            }


class PersonasConfig(BaseModel):
    base_prompt: str = ""
    personas_dir: str = ""
    config_dir: str = ""
    items: List[PersonaItemConfig] = []

    @model_validator(mode='after')
    def _load_personas_from_directory(self):
        if self.personas_dir:
            dir_path = Path(self.personas_dir)
            if not dir_path.is_absolute() and self.config_dir:
                dir_path = Path(self.config_dir) / dir_path
            loaded = load_personas_from_dir(str(dir_path))
            if loaded:
                self.items = loaded
                logger.info(f"Loaded {len(loaded)} personas.")
            else:
                logger.warning(f"No personas found in {self.personas_dir}. falling back to personas.items config")
        return self


class OrchestratorConfig(BaseModel):
    min_words_without_keywords: int = 6
    conversation_history_token_threshold: int = 4000
    specific_keywords: List[str] = []
    # Advisor always included in the responding panel (the required lead).
    required_advisor: str = "jerry_huaute"
    # Advisor pulled to the front when an active incident (triage) is detected.
    triage_advisor: str = "incident_responder"
    # Number of generated follow-up chips after each panel response (0 = off).
    followup_count: int = 3
    # Per-advisor generation cap so one hung model cannot stall the panel.
    persona_response_timeout_seconds: float = 90.0
    clarification_questions: List[str] = [
            "Could you provide more details about what you need help with?"]
    clarification_suggestions: List[str] = [
            "Provide more details about your question."]

    @model_validator(mode="after")
    def validate_clarificaiton_questions(self):
        if len(self.clarification_questions) < 1:
            raise ValueError("At least one clarification question is required.")
        return self


class AuthConfig(BaseModel):
    jwt_secret: str = Field(default=os.getenv("JWT_SECRET_KEY", ""))
    algorithm: str = "HS256"
    token_expiry_minutes: int = 43200  # 30 days

    @model_validator(mode="after")
    def _validate_jwt_secret(self):
        if not self.jwt_secret:
            logger.warning(
                    "Insecure default JWT secret will be used. "
                    "Set auth.jwt_secret in config.yaml for production use.")
            self.jwt_secret = "your-secret-key-change-me"
        return self


class MongoDBConfig(BaseModel):
    connection_string: str = Field(default=os.getenv("MONGODB_CONNECTION_STRING")) 
    database_name: str = "phd_advisor"

    @model_validator(mode="after")
    def _warn_connection_envvar(self):
        if os.getenv("MONGODB_CONNECTION_STRING"):
            if self.connection_string != os.getenv("MONGODB_CONNECTION_STRING"):
                logger.warning(
                    "MONGODB_CONNECTION_STRING envvar is overridden in "
                    "config.yaml"
                )
            else:
                logger.warning(
                    "MongoDB connection string not set in config.yaml. "
                    "Falling back to MONGODB_CONNECTION_STRING envvar."
                )
        return self


class GeminiConfig(BaseModel):
    api_key: str = Field(default=os.getenv("GEMINI_API_KEY"))
    model: str = "gemini-2.5-flash"

    @model_validator(mode="after")
    def _warn_gemini_envvar(self):
        if os.getenv("GEMINI_API_KEY"):
            if self.api_key != os.getenv("GEMINI_API_KEY"):
                logger.warning(
                    "GEMINI_API_KEY envvar is overridden in config.yaml"
                )
            else:
                logger.warning(
                    "Gemini API key not set in config.yaml. "
                    "Falling back to GEMINI_API_KEY environment variable."
                )
        return self


class OllamaConfig(BaseModel):
    model: str = "llama3.2:1b"
    # TODO: Drop support for `OLLAMA_BASE_URL` envvar handling
    base_url: str = Field(default=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))


class QwenVllmConfig(BaseModel):
    """Large Neon vLLM host. Separate from the smaller BrainForge endpoint."""

    api_url: str = "https://rtx6000blackwell-1.neonaiservices2.com/vllm0"
    model_id: str = "Qwen/Qwen3.5-122B-A10B-GPTQ-Int4"
    label: str = "Qwen 3.5 122B on Neon"


class VllmConfig(BaseModel):
    api_url: str = ""
    api_key: str = Field(default=os.getenv("VLLM_API_KEY", ""))
    api_username: str = Field(default=os.getenv("VLLM_API_USERNAME", ""))
    model_id: str = ""
    neon_persona_orchestrator: str = "vanilla"
    neon_persona_advisors: str = "CybersecurityExpert"
    qwen: QwenVllmConfig = QwenVllmConfig()


class OpenAIConfig(BaseModel):
    api_key: str = Field(default=os.getenv("OPENAI_API_KEY", ""))
    model: str = "gpt-5.4"
    orchestrator_reasoning_effort: str = "low"
    persona_reasoning_effort: str = "none"


class ResilientConfig(BaseModel):
    race_timeout_seconds: float = 3.0


class LLMConfig(BaseModel):
    provider: str = "gemini"
    gemini: GeminiConfig = GeminiConfig()
    ollama: OllamaConfig = OllamaConfig()
    vllm: VllmConfig = VllmConfig()
    openai: OpenAIConfig = OpenAIConfig()
    resilient: ResilientConfig = ResilientConfig()


class RAGConfig(BaseModel):
    embedding_model: str = "all-MiniLM-L6-v2"
    chroma_collection: str = "phd_advisor_documents"


class ToolsConfig(BaseModel):
    model_config = {"extra": "allow"}

    def get_enabled_names(self) -> List[str]:
        """Return tool names whose config has ``enabled: true``."""
        return [
            name
            for name, cfg in self.__pydantic_extra__.items()
            if isinstance(cfg, dict) and cfg.get("enabled", True)
        ]

    def get_tool_config(self, name: str) -> Dict[str, Any]:
        """Return the raw config dict for a single tool, or ``{}``."""
        cfg = self.__pydantic_extra__.get(name, {})
        return cfg if isinstance(cfg, dict) else {}


class VoiceConfig(BaseModel):
    stt_endpoint: str = "https://whisper.neonaiservices.com"
    tts_endpoint: str = "https://coqui.neonaiservices.com"


class UserKnowledgeConfig(BaseModel):
    short_summary_max_tokens: int = 150
    long_summary_max_tokens: int = 600
    small_model_context_budget: int = 4096
    extract_on_every_message: bool = True
    # Providers that receive the short summary (small context window).
    small_context_providers: List[str] = ["vllm", "ollama"]


class AppSettings(BaseModel):
    """Top-level container that mirrors the YAML structure."""
    app: AppConfig = AppConfig()
    homepage: HomepageConfig = HomepageConfig()
    login: LoginConfig = LoginConfig()
    chat_page: ChatPageConfig = ChatPageConfig()
    personas: PersonasConfig = PersonasConfig()
    orchestrator: OrchestratorConfig = OrchestratorConfig()
    auth: AuthConfig = AuthConfig()
    mongodb: MongoDBConfig = MongoDBConfig()
    llm: LLMConfig = LLMConfig()
    rag: RAGConfig = RAGConfig()
    tools: ToolsConfig = ToolsConfig()
    voice: VoiceConfig = VoiceConfig()
    user_knowledge: UserKnowledgeConfig = UserKnowledgeConfig()

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def content_version(self) -> str:
        """Short hash of persona config and response-shaping code; changes whenever answers would."""
        digest = hashlib.sha256(
            json.dumps(self.personas.dict(), sort_keys=True, default=str).encode("utf-8")
        )
        shaping_code = Path(__file__).resolve().parent / "models" / "persona.py"
        if shaping_code.is_file():
            digest.update(shaping_code.read_bytes())
        return digest.hexdigest()[:12]

    def get_frontend_config(self) -> dict:
        """Return the subset of configuration safe to expose to the frontend
        via ``GET /api/config``.  Secrets are excluded."""
        return {
            "content_version": self.content_version(),
            "app": self.app.dict(),
            "homepage": self.homepage.dict(),
            "login": self.login.dict(),
            "chat_page": self.chat_page.dict(),
            "personas": {
                "items": [p.to_frontend_config() for p in self.personas.items],
            },
            "user_knowledge": {
                "short_summary_max_tokens": self.user_knowledge.short_summary_max_tokens,
                "long_summary_max_tokens": self.user_knowledge.long_summary_max_tokens,
                "small_model_context_budget": self.user_knowledge.small_model_context_budget,
            },
        }


# ---------------------------------------------------------------------------
# Singleton loader
# ---------------------------------------------------------------------------

_settings: Optional[AppSettings] = None


def load_settings(config_path: Optional[str] = None) -> AppSettings:
    """Load and validate ``config.yaml``, returning an ``AppSettings`` object.

    The result is cached as a module-level singleton so subsequent calls are
    free.  Pass *config_path* to override the auto-detected location (useful
    for tests).
    """
    global _settings
    if _settings is not None:
        return _settings

    config_path = config_path or os.getenv("CONFIG_PATH")
    if not config_path:
        logger.warning("No CONFIG_PATH specified. Using default values")
        raw = {}
    else:
        path = Path(config_path)
        if not path.exists():
            raise FileNotFoundError(f"Configuration file not found at {config_path}")
        logger.info(f"Loading configuration from {path}")
        with open(path, "r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}

    personas_cfg = raw.setdefault("personas", {})

    if config_path:
        personas_cfg["config_dir"] = str(Path(config_path).parent)

    _settings = AppSettings(**raw)
    logger.info(f"Configuration loaded: app.title={_settings.app.title}")
    return _settings


def get_settings() -> AppSettings:
    """Return the cached settings singleton (loads on first call)."""
    return load_settings()


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------


def load_personas_from_dir(personas_dir: str) -> List[PersonaItemConfig]:
    """Load persona configs from individual YAML files in a directory.
    
    Each file is validated independently — invalid files are skipped with a
    warning.  Duplicate ids/names and disabled personas are filtered out.
    """

    dir_path = Path(personas_dir)
    if not dir_path.is_dir():
        logger.warning(f"Personas directory not found: {personas_dir}")
        return []

    personas: List[PersonaItemConfig] = []
    seen_ids: dict[str, str] = {}     # id -> filename that defined it
    seen_names: dict[str, str] = {}   # name -> filename that defined it

    # sorting files alphabetically ensures consistent and predictable loading order
    for filepath in sorted(dir_path.glob("*.yaml")):
        try:
            with open(filepath, "r", encoding="utf-8") as fh:
                raw = yaml.safe_load(fh) or {}
            persona = PersonaItemConfig(**raw)
        except Exception as exc:
            logger.warning(f"Skipping invalid persona file {filepath.name}: {exc}")
            continue

        if not persona.enabled:
            logger.info(f"Persona '{persona.id}' is disabled, skipping")
            continue

        if persona.id in seen_ids:
            logger.warning(
                f"Duplicate persona id '{persona.id}' in {filepath.name} "
                f"(already defined in {seen_ids[persona.id]}), skipping"
            )
            continue

        if persona.name in seen_names:
            logger.warning(
                f"Duplicate persona name '{persona.name}' in {filepath.name} "
                f"(already defined in {seen_names[persona.name]}), skipping"
            )
            continue

        seen_ids[persona.id] = filepath.name
        seen_names[persona.name] = filepath.name
        personas.append(persona)

    logger.info(f"Loaded {len(personas)} persona(s) from {personas_dir}")
    return personas


def generate_persona_colors(name: str) -> dict:
    """Deterministically generate four theme colors from a persona name."""

    ch = ColorHash(name.lower(), lightness=[0.55], saturation=[0.65])
    hue = ch.hsl[0]  # grab the hue colorhash picked
    h = hue / 360

    def hsl_to_hex(h, s, l):
        r, g, b = colorsys.hls_to_rgb(h, l, s)
        return f"#{int(r*255):02X}{int(g*255):02X}{int(b*255):02X}"

    return {
        "color":         hsl_to_hex(h, 0.65, 0.55),
        "bg_color":      hsl_to_hex(h, 0.60, 0.95),
        "dark_color":    hsl_to_hex(h, 0.70, 0.70),
        "dark_bg_color": hsl_to_hex(h, 0.65, 0.25),
    }
