from app.config import Settings


def test_settings_read_dotenv_and_environment(tmp_path, monkeypatch):
    values = {
        "DATABASE_URL": "sqlite:///test.db",
        "LLM_PROVIDER": "openai-compatible",
        "LLM_MODEL": "mock-model",
        "LLM_BASE_URL": "https://example.invalid/v1",
        "LLM_API_KEY": "mock-llm-key",
        "LLM_TIMEOUT_SECONDS": "12",
        "SERPAPI_KEY": "mock-serpapi-key",
        "MAX_EVALUATIONS_PER_RUN": "17",
        "SESSION_SECRET": "mock-session-secret",
    }
    for key in values:
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(key.lower(), raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "\n".join(f"{key}={value}" for key, value in values.items()), encoding="utf-8"
    )

    settings = Settings()
    assert settings.database_url == values["DATABASE_URL"]
    assert settings.llm_provider == values["LLM_PROVIDER"]
    assert settings.llm_model == values["LLM_MODEL"]
    assert settings.llm_base_url == values["LLM_BASE_URL"]
    assert settings.llm_api_key.get_secret_value() == values["LLM_API_KEY"]
    assert settings.llm_timeout_seconds == 12
    assert settings.serpapi_key.get_secret_value() == values["SERPAPI_KEY"]
    assert settings.max_evaluations_per_run == 17
    assert settings.session_secret.get_secret_value() == values["SESSION_SECRET"]

    monkeypatch.setenv("MAX_EVALUATIONS_PER_RUN", "23")
    assert Settings().max_evaluations_per_run == 23
