"""A2A server for a salon agent. Run with: python -m agents.salon.server --data-file data/schnipp_schnapp.md --port 9100"""

import argparse
import sys
from pathlib import Path

import uvicorn
from a2a.server.apps.rest import A2ARESTFastAPIApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentSkill, TransportProtocol

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import agentlog
from agents.salon.executor import SalonExecutor

# Distinct colors per salon — assigned at startup
_SALON_COLORS = {"Schnipp Schnapp": "magenta", "Haar Magie": "green"}


def parse_args():
    parser = argparse.ArgumentParser(description="Salon A2A Agent Server")
    parser.add_argument("--data-file", required=True, help="Path to salon info .md file")
    parser.add_argument("--port", type=int, required=True, help="Port to listen on")
    return parser.parse_args()


def extract_name(content: str) -> str:
    """Extract name from the first markdown heading."""
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return "Agent"


def build_app(data_file: str, port: int):
    salon_info = Path(data_file).read_text()
    salon_name = extract_name(salon_info)

    agent_card = AgentCard(
        name=salon_name,
        description=f"A2A agent powered by LLM. Knowledge loaded from {Path(data_file).name}.",
        url=f"http://localhost:{port}/",
        version="1.0.0",
        preferredTransport=TransportProtocol.http_json,
        capabilities=AgentCapabilities(streaming=False),
        defaultInputModes=["text/plain"],
        defaultOutputModes=["text/plain"],
        skills=[
            AgentSkill(
                id="conversation",
                name="Conversation",
                description="Answer questions and handle requests based on loaded knowledge",
                tags=["general"],
            ),
        ],
    )

    agentlog.register(salon_name, _SALON_COLORS.get(salon_name))
    executor = SalonExecutor(salon_info=salon_info, salon_name=salon_name)

    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
    )

    app = A2ARESTFastAPIApplication(
        agent_card=agent_card,
        http_handler=handler,
    ).build()

    return app, salon_name


def main():
    args = parse_args()
    app, salon_name = build_app(args.data_file, args.port)
    print(f"  {salon_name} A2A Agent ready on http://localhost:{args.port}")
    print(f"  Agent Card: http://localhost:{args.port}/.well-known/agent-card.json")
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
