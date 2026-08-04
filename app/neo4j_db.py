from __future__ import annotations

import atexit
from functools import lru_cache
from typing import Any

from app.config import get_settings

try:
    from neo4j import GraphDatabase, Query, READ_ACCESS
except ImportError:  # pragma: no cover - dependency preflight reports this cleanly
    GraphDatabase = None  # type: ignore[assignment]
    Query = None  # type: ignore[assignment]
    READ_ACCESS = "READ"  # type: ignore[assignment]

class Neo4jConfigurationError(RuntimeError):
    """Neo4j 只读连接尚未配置。"""


@lru_cache(maxsize=1)
def get_driver():
    settings = get_settings()
    if GraphDatabase is None:
        raise Neo4jConfigurationError("neo4j driver is not installed")
    if not settings.neo4j_configured:
        raise Neo4jConfigurationError("neo4j readonly connection is not configured")
    return GraphDatabase.driver(
        settings.cmeagent_neo4j_uri,
        auth=(settings.cmeagent_neo4j_user, settings.cmeagent_neo4j_password),
        connection_timeout=settings.cmeagent_neo4j_connection_timeout,
        max_connection_pool_size=settings.cmeagent_neo4j_max_pool_size,
    )


def query_readonly(
    cypher: str,
    parameters: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """在 Neo4j READ_ACCESS 事务中执行服务端固定的参数化查询。"""
    settings = get_settings()
    driver = get_driver()
    query = Query(cypher, timeout=settings.cmeagent_neo4j_read_timeout)

    with driver.session(
        database=settings.cmeagent_neo4j_database,
        default_access_mode=READ_ACCESS,
    ) as session:
        # Query 对象的 timeout 由 session.run 支持；READ_ACCESS 会把事务固定为只读路由。
        result = session.run(query, parameters or {})
        return [record.data() for record in result]


def verify_connectivity() -> None:
    get_driver().verify_connectivity()


def close_driver() -> None:
    if get_driver.cache_info().currsize:
        get_driver().close()
        get_driver.cache_clear()


atexit.register(close_driver)
