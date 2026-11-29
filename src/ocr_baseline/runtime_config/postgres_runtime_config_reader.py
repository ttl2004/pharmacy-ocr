"""Đọc nhóm cấu hình "ocr" từ PostgreSQL của backend qua view chỉ đọc `ocr_settings`.

Tài khoản trong DSN chỉ thuộc role `ocr_config_reader` (SELECT trên view), không có quyền trên bảng nào khác.
Pool mở không chờ (`open(wait=False)`) nên service vẫn khởi động khi DB hoặc migration chưa sẵn sàng.
"""
import logging

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

from .parse_runtime_config_rows import parse_runtime_config_rows
from .runtime_config_types import RuntimeConfig, RuntimeConfigUnavailableError

_QUERY = "SELECT key, value FROM ocr_settings"
_WAIT_SECONDS = 3
_RECONNECT_SECONDS = 30  # chặn backoff của pool để DB có lại thì nhận job sớm, không chờ vài phút

# Pool tự log WARNING ở mỗi lần nối lại thất bại; trạng thái mất / có lại đã được worker log một lần.
logging.getLogger("psycopg.pool").setLevel(logging.ERROR)


class PostgresRuntimeConfigReader:
    def __init__(self, dsn: str, max_connections: int):
        self._pool = ConnectionPool(
            dsn,
            min_size=1,
            max_size=max_connections,
            open=False,
            reconnect_timeout=_RECONNECT_SECONDS,
            # Bỏ kết nối chết (vd. PostgreSQL vừa restart) trước khi giao cho nơi gọi.
            check=ConnectionPool.check_connection,
            kwargs={
                "connect_timeout": _WAIT_SECONDS,
                "autocommit": True,
                "options": f"-c statement_timeout={_WAIT_SECONDS * 1000}",
            },
        )

    def open(self) -> None:
        self._pool.open(wait=False)

    def close(self) -> None:
        self._pool.close()

    def load(self) -> RuntimeConfig:
        """Một truy vấn cho cả nhóm. Lỗi kết nối/SQL (kể cả view chưa có) -> RuntimeConfigUnavailableError.

        Chỉ nêu tên lớp lỗi: message gốc của driver có thể chứa host, user của DSN.
        """
        try:
            with self._pool.connection(timeout=_WAIT_SECONDS) as conn:
                rows = conn.execute(_QUERY).fetchall()
        except (psycopg.Error, PoolTimeout) as e:
            raise RuntimeConfigUnavailableError(f"Không đọc được cấu hình OCR: {type(e).__name__}") from e
        return parse_runtime_config_rows({key: value for key, value in rows})
