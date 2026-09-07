"""单元测试 — 配置加载 (src/core/settings.py)"""

from __future__ import annotations

import json

import pytest

from src.core.settings import Settings, _resolve_env_vars, validate_phase_k_release_mode


class TestResolveEnvVars:
    """环境变量占位符解析测试"""

    def test_simple_var(self, monkeypatch):
        monkeypatch.setenv("TEST_KEY", "hello")
        assert _resolve_env_vars("${TEST_KEY}") == "hello"

    def test_var_with_default(self):
        result = _resolve_env_vars("${NONEXISTENT_VAR:fallback_value}")
        assert result == "fallback_value"

    def test_nested_dict(self, monkeypatch):
        monkeypatch.setenv("DB_HOST", "192.168.1.1")
        data = {"database": {"host": "${DB_HOST}", "port": "${DB_PORT:3306}"}}
        resolved = _resolve_env_vars(data)
        assert resolved["database"]["host"] == "192.168.1.1"
        assert resolved["database"]["port"] == "3306"

    def test_list(self, monkeypatch):
        monkeypatch.setenv("ITEM", "test")
        data = ["${ITEM}", "static"]
        resolved = _resolve_env_vars(data)
        assert resolved == ["test", "static"]

    def test_non_string_passthrough(self):
        assert _resolve_env_vars(42) == 42
        assert _resolve_env_vars(True) is True


class TestSettings:
    """Settings 模型测试"""

    def test_defaults(self):
        s = Settings()
        assert s.llm.text_model == "qwen3-max"
        assert s.agents.score_weights.price == 0.4
        assert s.database.port == 3306
        assert s.mcp.transport == "stdio"

    def test_custom_values(self):
        s = Settings(
            llm={"provider": "openai", "text_model": "gpt-4"},
            agents={"top_k": 5},
        )
        assert s.llm.provider == "openai"
        assert s.agents.top_k == 5

    def test_database_urls(self):
        s = Settings(database={"host": "db.example.com", "password": "secret"})
        assert "db.example.com" in s.database.async_url
        assert "aiomysql" in s.database.async_url
        assert "pymysql" in s.database.sync_url

    def test_enforce_mode_fails_closed_without_release_report(self, tmp_path):
        settings = Settings(
            phase_k={"enabled": True, "mode": "enforce"},
            harness={"release_report_path": "phase_k.json"},
        )
        with pytest.raises(RuntimeError, match="valid_release_report"):
            validate_phase_k_release_mode(settings, project_root=tmp_path)

    def test_enforce_mode_requires_passed_live_contract(self, tmp_path):
        report_path = tmp_path / "phase_k.json"
        report_path.write_text(
            json.dumps(
                {
                    "can_enforce": True,
                    "live_contract_status": "not_run_missing_credentials",
                }
            ),
            encoding="utf-8",
        )
        settings = Settings(
            phase_k={"enabled": True, "mode": "enforce"},
            harness={"release_report_path": "phase_k.json"},
        )
        with pytest.raises(RuntimeError, match="passed_live_contract"):
            validate_phase_k_release_mode(settings, project_root=tmp_path)

    def test_enforce_mode_accepts_approved_release_report(self, tmp_path):
        report_path = tmp_path / "phase_k.json"
        report_path.write_text(
            json.dumps({"can_enforce": True, "live_contract_status": "passed"}),
            encoding="utf-8",
        )
        settings = Settings(
            phase_k={"enabled": True, "mode": "enforce"},
            harness={"release_report_path": "phase_k.json"},
        )
        validate_phase_k_release_mode(settings, project_root=tmp_path)
