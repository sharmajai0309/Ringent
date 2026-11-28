import inspect

from fastmcp import FastMCP
from mcp.types import ToolAnnotations

from api.mcp_server.instructions import RINGENT_MCP_INSTRUCTIONS
from api.mcp_server.tools.call_history import get_call_transcript, list_calls
from api.mcp_server.tools.catalog import (
    list_credentials,
    list_documents,
    list_recordings,
    list_tools,
)
from api.mcp_server.tools.create_workflow import create_workflow
from api.mcp_server.tools.docs_search import list_docs, read_doc, search_docs
from api.mcp_server.tools.get_workflow_code import get_workflow_code
from api.mcp_server.tools.node_types import get_node_type, list_node_types
from api.mcp_server.tools.save_workflow import save_workflow
from api.mcp_server.tools.tool_creation import create_tool
from api.mcp_server.tools.voice_prompting_guide import get_voice_prompting_guide
from api.mcp_server.tools.workflows import get_workflow, list_workflows

mcp = FastMCP("ringent", instructions=RINGENT_MCP_INSTRUCTIONS)


def _register(tool, **kwargs) -> None:
    """The whole docstring is the description the model reads. FastMCP 4.1 parses
    docstring sections and drops everything after a header such as "Example code:",
    which took the documented error codes with it."""
    mcp.tool(tool, description=inspect.cleandoc(tool.__doc__ or ""), **kwargs)


for _tool in (
    create_workflow,
    create_tool,
    get_call_transcript,
    get_node_type,
    get_workflow,
    get_workflow_code,
    list_calls,
    list_credentials,
    list_documents,
    list_node_types,
    list_recordings,
    list_tools,
    list_workflows,
    save_workflow,
):
    _register(_tool)

_GUIDE_TOOL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    idempotentHint=True,
    destructiveHint=False,
    openWorldHint=False,
)

_register(get_voice_prompting_guide, annotations=_GUIDE_TOOL_ANNOTATIONS)

_DOCS_TOOL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    idempotentHint=True,
    destructiveHint=False,
    openWorldHint=False,
)

for _tool in (list_docs, read_doc, search_docs):
    _register(_tool, annotations=_DOCS_TOOL_ANNOTATIONS)
