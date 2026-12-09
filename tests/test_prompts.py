"""The / commands: the API lists and fills in the MCP server's prompts through the gateway."""
from app.mcp_client import MCPToolError, MCPUnavailable
from tests.conftest import register

PROMPTS = [{"name": "quiz", "title": "Quiz me", "description": "Practice questions",
            "arguments": [{"name": "topic", "description": "", "required": False}]}]


def test_commands_need_a_signed_in_user(client):
    assert client.get("/api/prompts").status_code == 401
    assert client.post("/api/prompts/quiz", json={}).status_code == 401


def test_commands_are_listed_and_filled_in(client, gateway):
    headers = register(client)
    gateway.prompts = PROMPTS
    assert client.get("/api/prompts", headers=headers).json() == PROMPTS
    response = client.post("/api/prompts/quiz", headers=headers, json={"arguments": {"topic": "  tax  "}})
    assert response.status_code == 200
    assert response.json() == {"text": "quiz: {'topic': 'tax'}"}
    assert gateway.prompt_calls == [("quiz", {"topic": "tax"})]


def test_bad_command_names_and_long_arguments_are_refused(client, gateway):
    headers = register(client)
    assert client.post("/api/prompts/Bad-Name", headers=headers, json={}).status_code == 422
    long = client.post("/api/prompts/quiz", headers=headers, json={"arguments": {"topic": "x" * 501}})
    assert long.status_code == 422
    assert gateway.prompt_calls == []


def test_command_errors_are_clear(client, gateway):
    headers = register(client)
    gateway.prompt_error = MCPToolError("Could not use the /compare command: missing second")
    response = client.post("/api/prompts/compare", headers=headers, json={"arguments": {}})
    assert response.status_code == 400 and "missing second" in response.json()["detail"]
    gateway.prompt_error = MCPUnavailable()
    assert client.get("/api/prompts", headers=headers).status_code == 503
