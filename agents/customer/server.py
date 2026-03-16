"""A2A server for the Customer agent on port 9000."""

import sys
from pathlib import Path

import uvicorn
from a2a.server.apps.rest import A2ARESTFastAPIApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentSkill, TransportProtocol

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import agentlog
from agents.customer.executor import CustomerExecutor

PORT = 9000


def build_app():
    agentlog.register("Customer Agent", "blue")

    agent_card = AgentCard(
        name="Dorian's Assistant",
        description="Personal assistant that discovers and talks to other A2A agents on behalf of its human.",
        url=f"http://localhost:{PORT}/",
        version="1.0.0",
        preferredTransport=TransportProtocol.http_json,
        capabilities=AgentCapabilities(streaming=False),
        defaultInputModes=["text/plain"],
        defaultOutputModes=["text/plain"],
        skills=[
            AgentSkill(
                id="agent_orchestration",
                name="Agent Orchestration",
                description="Discover and communicate with other A2A agents to fulfill requests",
                tags=["orchestration", "a2a"],
            ),
        ],
    )

    handler = DefaultRequestHandler(
        agent_executor=CustomerExecutor(),
        task_store=InMemoryTaskStore(),
    )

    app = A2ARESTFastAPIApplication(
        agent_card=agent_card,
        http_handler=handler,
    ).build()

    return app


def main():
    app = build_app()
    print(f"  Customer Agent ready on http://localhost:{PORT}")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
