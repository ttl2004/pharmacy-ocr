"""Cấu hình runtime nhóm "ocr": đọc từ PostgreSQL của backend theo từng job / request (xem plans PHA-45)."""
from .parse_runtime_config_rows import parse_runtime_config_rows
from .postgres_runtime_config_reader import PostgresRuntimeConfigReader
from .runtime_config_types import RuntimeConfig, RuntimeConfigInvalidError, RuntimeConfigUnavailableError

__all__ = [
    "PostgresRuntimeConfigReader",
    "RuntimeConfig",
    "RuntimeConfigInvalidError",
    "RuntimeConfigUnavailableError",
    "parse_runtime_config_rows",
]
