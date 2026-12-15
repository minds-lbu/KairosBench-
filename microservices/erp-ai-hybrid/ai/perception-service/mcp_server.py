"""
perception-mcp — the MCP facade over the belief read model (runtime plane).

Consumed only by the C3 escalation agent inside rag-service (TOOL_TRANSPORT=mcp), i.e.
from inside the AI layer — never by an ERP service (invariant #2).

Tools are read-only except ``request_modality``, whose only effect is physical and
bounded (perception.commands). There is deliberately no ERP write tool anywhere in the
runtime plane: the escalation agent's output IS the proposal, and iot-ingest posts it.

Stateless Streamable HTTP: any replica answers any call, so the server scales like the
rest of the service. The tool bodies live in tools.py, shared with the REST transport.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from tools import PerceptionTools

INSTRUCTIONS = (
    "Shelf sensor fusion for inventory discrepancies. Use `explain` for the small "
    "multimodal model's view (action probabilities, which sensor carried the evidence, "
    "whether sensors disagree), `history` for the raw recent readings, and "
    "`request_modality` to wake a dormant sensor briefly when evidence is insufficient. "
    "Nothing here changes ERP stock."
)


def build_mcp(tools: PerceptionTools) -> MCPServer:
    mcp = MCPServer("perception", instructions=INSTRUCTIONS)

    @mcp.tool()
    def explain(sku: str, believed_units: float, persisted_s: float = 0.0) -> dict:
        """The small model's decision for a shelf: action probabilities, each sensor's share
        of the evidence, the sensor-conflict score, and which sensors are live."""
        return tools.explain(sku, believed_units, persisted_s)

    @mcp.tool()
    def history(sku: str, n: int = 16) -> dict:
        """Recent raw readings for a shelf, oldest first, with the load cell and the fill
        sensor converted to units of stock."""
        return tools.history(sku, n)

    @mcp.tool()
    def request_modality(sku: str, modality: str, seconds: int = 5) -> dict:
        """Wake a dormant sensor (tof, imu, audio, camera) on a shelf for a few seconds.
        Rate-limited per shelf. Has no effect on ERP stock."""
        return tools.request_modality(sku, modality, seconds)

    return mcp
