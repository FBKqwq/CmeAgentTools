from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_host: str = "0.0.0.0"
    app_port: int = 19386
    cmeagent_state_tool_token: str = ""

    cmeagent_db_host: str = "127.0.0.1"
    cmeagent_db_port: int = 3306
    cmeagent_db_name: str = "agent"
    cmeagent_db_user: str = ""
    cmeagent_db_password: str = ""
    cmeagent_db_charset: str = "utf8mb4"
    cmeagent_db_connect_timeout: int = 5
    cmeagent_db_read_timeout: int = 10
    cmeagent_db_write_timeout: int = 10

    # 知识工具可使用独立的只读账号；未配置时兼容回退到通用数据库配置。
    cmeagent_knowledge_db_host: str = ""
    cmeagent_knowledge_db_port: int = 0
    cmeagent_knowledge_db_name: str = ""
    cmeagent_knowledge_db_user: str = ""
    cmeagent_knowledge_db_password: str = ""

    # 开方 Agent 使用独立 Neo4j 只读账号。URI、账号和密码只允许由环境变量注入。
    cmeagent_neo4j_uri: str = ""
    cmeagent_neo4j_user: str = ""
    cmeagent_neo4j_password: str = ""
    cmeagent_neo4j_database: str = "neo4j"
    cmeagent_neo4j_connection_timeout: float = 5.0
    cmeagent_neo4j_read_timeout: float = 8.0
    cmeagent_neo4j_max_pool_size: int = 20

    similar_case_url: str = "http://172.18.1.120:30117/api/symptom/match"
    similar_case_timeout: float = 1.2

    tcm_base_url: str = "http://172.18.1.120:32406"
    tcm_rescatalog_id: str = "2069243916358475776"
    syndrome_match_url: str = "http://172.18.1.120:30117/api/query"

    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_model: str = "qwen-plus"

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-v4-flash"

    @property
    def db_config(self) -> dict[str, object]:
        return {
            "host": self.cmeagent_db_host,
            "port": self.cmeagent_db_port,
            "user": self.cmeagent_db_user,
            "password": self.cmeagent_db_password,
            "database": self.cmeagent_db_name,
            "charset": self.cmeagent_db_charset,
            "connect_timeout": self.cmeagent_db_connect_timeout,
            "read_timeout": self.cmeagent_db_read_timeout,
            "write_timeout": self.cmeagent_db_write_timeout,
        }

    @property
    def knowledge_db_config(self) -> dict[str, object]:
        return {
            "host": self.cmeagent_knowledge_db_host or self.cmeagent_db_host,
            "port": self.cmeagent_knowledge_db_port or self.cmeagent_db_port,
            "user": self.cmeagent_knowledge_db_user or self.cmeagent_db_user,
            "password": (
                self.cmeagent_knowledge_db_password or self.cmeagent_db_password
            ),
            "database": self.cmeagent_knowledge_db_name or self.cmeagent_db_name,
            "charset": self.cmeagent_db_charset,
            "connect_timeout": self.cmeagent_db_connect_timeout,
            "read_timeout": self.cmeagent_db_read_timeout,
            "write_timeout": self.cmeagent_db_write_timeout,
        }

    @property
    def tcm_diagnosis_url(self) -> str:
        return (
            f"{self.tcm_base_url.rstrip('/')}"
            "/sunsheen_system/service/data/TCMDiagnosis.json"
        )

    @property
    def standard_symptom_url(self) -> str:
        return (
            f"{self.tcm_base_url.rstrip('/')}"
            "/sunsheen_system/service/data/QueryDataByRescatalogId.json"
            f"?rescatalog_id={self.tcm_rescatalog_id}"
            "&dataId=QueryByrestId.getDataByLabel&label=症状"
        )

    @property
    def neo4j_configured(self) -> bool:
        return bool(
            self.cmeagent_neo4j_uri
            and self.cmeagent_neo4j_user
            and self.cmeagent_neo4j_password
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
