import ast
import operator

from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.sqlite import SqliteSaver


def safe_calculate(expression):
    allowed = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
        ast.Mod: operator.mod,
    }

    def evaluate(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in allowed:
            return allowed[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in allowed:
            return allowed[type(node.op)](evaluate(node.operand))
        raise ValueError("Only basic arithmetic expressions are allowed.")

    parsed = ast.parse(expression, mode="eval")
    return evaluate(parsed.body)


def build_agent(conn, retriever, api_key, model_name):
    llm = ChatOpenAI(
        model=model_name,
        api_key=api_key,
        base_url="https://openrouter.ai/api/v1",
        temperature=0,
        max_retries=2,
        default_headers={
            "HTTP-Referer": "http://localhost:8501",
            "X-Title": "AI Document Assistant Agent",
        },
    )

    @tool
    def search_documents(query: str) -> str:
        """Search the current user's uploaded documents for information relevant to a query."""
        if retriever is None:
            return "Your document library is empty. Upload and index a document first."
        matches = retriever.invoke(query)
        if not matches:
            return "No relevant information was found in your uploaded documents."
        return "\n\n".join(
            f"[Source: {doc.metadata.get('source', 'Unknown')}, "
            f"page: {doc.metadata.get('page', 'Unknown')}]\n{doc.page_content}"
            for doc in matches
        )

    @tool
    def calculator(expression: str) -> str:
        """Calculate a basic arithmetic expression, such as (1250 / 5) + 10."""
        try:
            return str(safe_calculate(expression))
        except Exception as exc:
            return f"Calculation error: {exc}"

    checkpointer = SqliteSaver(conn)
    checkpointer.setup()

    return create_react_agent(
        model=llm,
        tools=[search_documents, calculator],
        prompt=(
            "You are an AI document assistant. For questions about uploaded files, "
            "use search_documents. Base document-specific answers on retrieved text, "
            "do not invent missing facts, and cite the filename and page. "
            "For arithmetic, use calculator. If the documents do not contain the answer, "
            "say that clearly. You may use general model knowledge for general questions, "
            "but distinguish it from information found in the documents."
        ),
        checkpointer=checkpointer,
    )
