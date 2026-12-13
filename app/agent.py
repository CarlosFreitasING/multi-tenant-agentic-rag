import logging
from typing import Literal
from typing_extensions import NotRequired, TypedDict

import httpx
from google import genai
from google.genai import errors, types
from langgraph.graph import END, START, StateGraph

from app.config import GEMINI_API_KEY
from app.retrieval import ANSWER_MODEL, answer_question

logger = logging.getLogger(__name__)
DENIED_MESSAGE = "Lo siento, necesitas el rol de administrador para consultar la auditoría."
SIMULATED_AUDIT = "Auditoría simulada: el servicio se inició correctamente."


class AgentServiceError(Exception):
    pass


class AgentState(TypedDict):
    question: str
    tenant_id: str
    user_role: str
    tool: NotRequired[str]
    answer: NotRequired[str]
    sources: NotRequired[list[str]]


def select_tool(state: AgentState) -> dict:
    if not GEMINI_API_KEY:
        raise AgentServiceError("Falta configurar GEMINI_API_KEY.")

    tools = types.Tool(function_declarations=[
        types.FunctionDeclaration(
            name="search_docs",
            description="Buscar en los documentos de la empresa para responder una pregunta.",
        ),
        types.FunctionDeclaration(
            name="get_system_audit",
            description="Consultar registros o logs de auditoría del sistema.",
        ),
    ])
    try:
        with genai.Client(api_key=GEMINI_API_KEY) as client:
            response = client.models.generate_content(
                model=ANSWER_MODEL,
                contents=state["question"],
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "Selecciona get_system_audit si se solicitan registros de auditoría "
                        "o logs del sistema. Para preguntas sobre documentos, selecciona "
                        "search_docs. No respondas directamente; selecciona una herramienta."
                    ),
                    tools=[tools],
                    tool_config=types.ToolConfig(
                        function_calling_config=types.FunctionCallingConfig(
                            mode="ANY",
                            allowed_function_names=["search_docs", "get_system_audit"],
                        )
                    ),
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                ),
            )
    except (errors.APIError, httpx.HTTPError) as exc:
        logger.warning("Agent routing failed: %s", type(exc).__name__)
        raise AgentServiceError("No se pudo seleccionar la herramienta con Gemini.") from exc

    calls = response.function_calls
    if not calls or len(calls) != 1 or calls[0].name not in ("search_docs", "get_system_audit"):
        raise AgentServiceError("Gemini no seleccionó una herramienta válida.")
    return {"tool": calls[0].name}


def route_tool(state: AgentState) -> Literal["search_docs", "get_system_audit", "deny_audit"]:
    if state["tool"] == "get_system_audit":
        return "get_system_audit" if state["user_role"] == "admin" else "deny_audit"
    if state["tool"] == "search_docs":
        return "search_docs"
    raise AgentServiceError("La herramienta seleccionada no es válida.")


def search_docs(state: AgentState) -> dict:
    return answer_question(state["question"], state["tenant_id"])


def get_system_audit(state: AgentState) -> dict:
    if state["user_role"] != "admin":
        raise AgentServiceError("Acceso a auditoría denegado.")
    return {"answer": SIMULATED_AUDIT, "sources": []}


def deny_audit(_state: AgentState) -> dict:
    return {"answer": DENIED_MESSAGE, "sources": []}


builder = StateGraph(AgentState)
builder.add_node("select_tool", select_tool)
builder.add_node("search_docs", search_docs)
builder.add_node("get_system_audit", get_system_audit)
builder.add_node("deny_audit", deny_audit)
builder.add_edge(START, "select_tool")
builder.add_conditional_edges("select_tool", route_tool)
builder.add_edge("search_docs", END)
builder.add_edge("get_system_audit", END)
builder.add_edge("deny_audit", END)
agent = builder.compile()


def run_agent(question: str, tenant_id: str, user_role: str) -> dict:
    state = agent.invoke({"question": question, "tenant_id": tenant_id, "user_role": user_role})
    return {"answer": state["answer"], "sources": state["sources"]}
