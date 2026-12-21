"""تحميل الإعدادات: ملف JSON + متغيرات البيئة.

مفيش أي سر في الكود أو في الملف اللي بيتعمله كوميت. المفاتيح بتتقري من
متغيرات البيئة، أو من ملف إعدادات محلي مستقل (config.json) مغطى بالـ.gitignore.
"""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

# امتدادات الملفات النصية اللي بتتقري من الخزنة
TEXT_EXTENSIONS = [
    ".md", ".markdown", ".txt", ".csv", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".env", ".html", ".htm", ".xml", ".sql", ".py", ".js", ".jsx",
    ".ts", ".tsx", ".css", ".scss", ".sh", ".ps1", ".bat", ".java", ".php", ".rb",
    ".go", ".rs", ".c", ".h", ".cpp", ".cs", ".kt", ".swift", ".dart", ".vue", ".svelte", ".canvas",
]

DEFAULT_EXCLUDE_DIRS = [
    ".obsidian", ".trash", ".git", "node_modules", "__pycache__",
    ".venv", "venv", "dist", "build", ".idea", ".vscode",
]

CONFIG_SEARCH_PATHS = [
    "config.json",
    "config.local.json",
    os.path.expanduser("~/.config/vault-notion-analyzer/config.json"),
]


@dataclass
class AiConfig:
    """إعدادات موديل الذكاء الاصطناعي (Gemini)."""

    model: str = "gemini-2.5-flash"
    api_key_env: str = "GEMINI_API_KEY"
    api_base: str = "https://generativelanguage.googleapis.com/v1beta"
    temperature: float = 0.2
    max_chars_per_chunk: int = 60000
    max_output_tokens: int = 8192
    timeout_seconds: int = 180
    retries: int = 3


@dataclass
class ObsidianConfig:
    """إعدادات قراءة الخزنة."""

    vault_path: str = ""
    reports_dir: str = "_reports"
    include_extensions: List[str] = field(default_factory=lambda: list(TEXT_EXTENSIONS))
    exclude_dirs: List[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_DIRS))
    max_file_chars: int = 40000


@dataclass
class NotionConfig:
    """إعدادات Notion. التوكن بيتقري من متغير بيئة أو من ملف الإعدادات المحلي."""

    token_env: str = "NOTION_TOKEN"
    token: str = ""
    pages: List[str] = field(default_factory=list)
    databases: List[str] = field(default_factory=list)
    search_query: str = ""
    max_items: int = 20
    max_blocks_per_page: int = 2000
    api_base: str = "https://api.notion.com/v1"
    version: str = "2022-06-28"


@dataclass
class ProjectConfig:
    """إعدادات مشروع واحد: منين نجيب ملفاته."""

    source: str = "both"  # obsidian | notion | both
    folder: str = ""
    tags: List[str] = field(default_factory=list)
    path_contains: List[str] = field(default_factory=list)
    notion_pages: List[str] = field(default_factory=list)
    notion_databases: List[str] = field(default_factory=list)
    notion_search: str = ""


@dataclass
class Config:
    obsidian: ObsidianConfig = field(default_factory=ObsidianConfig)
    notion: NotionConfig = field(default_factory=NotionConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    projects: Dict[str, ProjectConfig] = field(default_factory=dict)
    source_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("source_path", None)
        return data


def _as_list(value: Any) -> List[str]:
    """يحول أي قيمة لقائمة نصوص (بيتعامل مع نص مفرد أو None)."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [v.strip() for v in value.replace("،", ",").split(",")]
    return [str(v).strip() for v in value if str(v).strip()]


def _update_dataclass(obj: Any, data: Dict[str, Any]) -> None:
    for key, value in data.items():
        if not hasattr(obj, key):
            continue
        current = getattr(obj, key)
        if key in ("tags", "path_contains", "pages", "databases", "include_extensions", "exclude_dirs"):
            setattr(obj, key, _as_list(value))
        elif isinstance(value, dict):
            continue
        elif current is not None and not isinstance(current, (dict, list)):
            setattr(obj, key, type(current)(value))
        else:
            setattr(obj, key, value)


def _load_project(data: Any) -> ProjectConfig:
    project = ProjectConfig()
    if isinstance(data, str):
        # شكل مختصر: "Projects/med-cmms" معناه فولدر
        project.folder = data
        return project
    if isinstance(data, dict):
        _update_dataclass(project, data)
    return project


def load_config(path: Optional[str] = None) -> Config:
    """يقرا ملف الإعدادات (لو موجود) ويطبق القيم فوق القيم الافتراضية."""
    config = Config()
    candidate: Optional[Path] = None

    if path:
        candidate = Path(path).expanduser()
        if not candidate.exists():
            raise FileNotFoundError(f"ملف الإعدادات مش موجود: {candidate}")
    else:
        for item in CONFIG_SEARCH_PATHS:
            p = Path(item).expanduser()
            if p.exists():
                candidate = p
                break

    if candidate is None:
        return config

    with open(candidate, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    config.source_path = str(candidate)
    for section, target in (("obsidian", config.obsidian), ("notion", config.notion), ("ai", config.ai)):
        if isinstance(raw.get(section), dict):
            _update_dataclass(target, raw[section])

    projects = raw.get("projects") or {}
    if isinstance(projects, dict):
        for name, value in projects.items():
            config.projects[str(name)] = _load_project(value)

    return config


def resolve_gemini_key(config: Config) -> Optional[str]:
    """مفتاح Gemini من متغير البيئة اللي في الإعدادات، أو من GEMINI_API_KEY."""
    for env_name in (config.ai.api_key_env, "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if env_name:
            value = os.environ.get(env_name, "").strip()
            if value:
                return value
    return None


def resolve_notion_token(config: Config) -> Optional[str]:
    """توكن Notion من متغير البيئة، أو من ملف الإعدادات المحلي."""
    for env_name in (config.notion.token_env, "NOTION_TOKEN", "NOTION_API_KEY"):
        if env_name:
            value = os.environ.get(env_name, "").strip()
            if value:
                return value
    token = (config.notion.token or "").strip()
    return token or None


def merge_cli_overrides(config: Config, args: Any) -> Config:
    """يطبق قيم سطر الأوامر فوق الإعدادات (من غير ما يعدل الملف)."""
    config = copy.deepcopy(config)
    if getattr(args, "vault", None):
        config.obsidian.vault_path = args.vault
    if getattr(args, "model", None):
        config.ai.model = args.model
    if getattr(args, "max_chars", None):
        config.ai.max_chars_per_chunk = int(args.max_chars)
    if getattr(args, "max_file_chars", None):
        config.obsidian.max_file_chars = int(args.max_file_chars)
    if getattr(args, "api_base", None):
        config.ai.api_base = args.api_base
    if getattr(args, "output_dir", None):
        config.obsidian.reports_dir = args.output_dir
    return config


def config_summary(config: Config) -> str:
    """نص مختصر للإعدادات الحالية (من غير أي أسرار)."""
    lines = []
    lines.append(f"ملف الإعدادات: {config.source_path or 'مفيش (القيم الافتراضية)'}")
    lines.append(f"مسار الخزنة: {config.obsidian.vault_path or 'مش محدد'}")
    lines.append(f"فولدر التقارير: {config.obsidian.reports_dir}")
    lines.append(f"الموديل: {config.ai.model}")
    lines.append(f"حد القطعة: {config.ai.max_chars_per_chunk} حرف")
    lines.append(f"مفتاح Gemini: {'موجود' if resolve_gemini_key(config) else 'مش موجود'}")
    lines.append(f"توكن Notion: {'موجود' if resolve_notion_token(config) else 'مش موجود'}")
    if config.projects:
        lines.append("المشاريع:")
        for name, project in config.projects.items():
            parts = [f"source={project.source}"]
            if project.folder:
                parts.append(f"folder={project.folder}")
            if project.tags:
                parts.append("tags=" + ",".join(project.tags))
            if project.path_contains:
                parts.append("path=" + ",".join(project.path_contains))
            if project.notion_pages:
                parts.append(f"notion_pages={len(project.notion_pages)}")
            if project.notion_databases:
                parts.append(f"notion_databases={len(project.notion_databases)}")
            if project.notion_search:
                parts.append(f"notion_search={project.notion_search}")
            lines.append(f"  - {name}: " + " | ".join(parts))
    return "\n".join(lines)
