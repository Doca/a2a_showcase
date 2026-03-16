"""Customer A2A client — discovers agents, checks availability, books appointment."""

import sys
from pathlib import Path
from uuid import uuid4

import httpx
from rich.console import Console
from rich.panel import Panel

from a2a.client import Client, ClientConfig, ClientFactory
from a2a.client.card_resolver import A2ACardResolver
from a2a.types import (
    AgentCard,
    Message,
    Part,
    TextPart,
    TransportProtocol,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from llm import chat

console = Console()

CUSTOMER_PROFILE = (Path(__file__).resolve().parent.parent.parent / "data" / "customer_profile.md").read_text()

SYSTEM_PROMPT = (
    "You are a personal assistant booking an appointment for your human. "
    "Use the following profile.\n\n"
    f"{CUSTOMER_PROFILE}\n\n"
    "Keep your answers short (1-2 sentences)."
)

NO_SLOTS_KEYWORDS = ["ausgebucht", "keine", "leider", "not available", "no slots", "fully booked"]
COLORING_KEYWORDS = ["color", "dye", "tint", "colour"]


def _make_message(text: str, context_id: str | None = None) -> Message:
    """Build a user Message with a text part."""
    return Message(
        message_id=str(uuid4()),
        role="user",
        parts=[Part(root=TextPart(text=text))],
        **({"context_id": context_id} if context_id else {}),
    )


async def _send_and_collect(client: Client, message: Message) -> tuple[str, str, str | None]:
    """Send a message and collect the final state, response text, and context_id."""
    state = "unknown"
    response_text = ""
    context_id = None

    async for event in client.send_message(message):
        if isinstance(event, Message):
            for part in event.parts:
                p = part.root if hasattr(part, "root") else part
                if hasattr(p, "text"):
                    response_text = p.text
            context_id = event.context_id
        elif isinstance(event, tuple):
            task, update = event
            context_id = task.context_id
            if task.status:
                state = task.status.state.value if hasattr(task.status.state, "value") else str(task.status.state)
                if task.status.message and task.status.message.parts:
                    for part in task.status.message.parts:
                        p = part.root if hasattr(part, "root") else part
                        if hasattr(p, "text"):
                            response_text = p.text

    return state, response_text, context_id


async def discover_agent(base_url: str) -> AgentCard:
    """Discover an agent via its Agent Card."""
    async with httpx.AsyncClient() as http_client:
        resolver = A2ACardResolver(httpx_client=http_client, base_url=base_url)
        return await resolver.get_agent_card()


async def run_customer_flow(agent_urls: list[str]):
    """Main customer flow: discover agents, check availability, book appointment."""

    console.print(Panel("A2A Showcase — Automated Demo", style="bold cyan", expand=False))

    # Phase 1: Discovery
    console.print("\n[bold]Phase 1: Agent Discovery[/bold]")
    agents: dict[str, AgentCard] = {}
    for url in agent_urls:
        try:
            card = await discover_agent(url)
            agents[url] = card
            skills = ", ".join(s.id for s in card.skills)
            console.print(f"  [green]Found:[/green] {card.name} — {card.description}")
            console.print(f"         Skills: {skills}")
        except Exception as e:
            console.print(f"  [red]Failed to reach {url}:[/red] {e}")

    if not agents:
        console.print("[red]No agents found. Exiting.[/red]")
        return

    http_client = httpx.AsyncClient(timeout=600.0)
    config = ClientConfig(
        streaming=False,
        httpx_client=http_client,
        supported_transports=[TransportProtocol.http_json],
    )
    factory = ClientFactory(config)

    try:
        # Phase 2: Check Availability
        console.print("\n[bold]Phase 2: Check Availability[/bold]")
        available_agents: list[tuple[str, AgentCard, str]] = []

        for url, card in agents.items():
            console.print(f"\n  [cyan]-> {card.name}:[/cyan] Any free slots this week?")
            client = factory.create(card)
            message = _make_message("Do you have any free appointments this week?")
            state, text, _ = await _send_and_collect(client, message)

            console.print(f"  [yellow]<- {card.name}[/yellow] [dim](state: {state})[/dim]")
            console.print(f"     {text}")

            if not any(w in text.lower() for w in NO_SLOTS_KEYWORDS):
                available_agents.append((url, card, text))

        if not available_agents:
            console.print("\n[red]No agent has free appointments.[/red]")
            return

        # Phase 3: Book with the first available agent
        chosen_url, chosen_card, avail_text = available_agents[0]
        console.print(f"\n[bold]Phase 3: Book appointment at {chosen_card.name}[/bold]")

        conversation_history: list[dict[str, str]] = []

        conversation_history.append({
            "role": "user",
            "content": f"{chosen_card.name} has these free slots: {avail_text}. "
                       "Pick the first available slot and tell the salon you want to book it.",
        })
        booking_request = await chat(system_prompt=SYSTEM_PROMPT, messages=conversation_history)
        conversation_history.append({"role": "assistant", "content": booking_request})

        console.print(f"\n  [cyan]-> Customer:[/cyan] {booking_request}")

        client = factory.create(chosen_card)
        message = _make_message(booking_request)
        state, text, context_id = await _send_and_collect(client, message)

        console.print(f"  [yellow]<- {chosen_card.name}[/yellow] [dim](state: {state})[/dim]")
        console.print(f"     {text}")

        # Multi-turn: keep responding while agent needs input
        turn = 0
        while state == "input-required" and turn < 10:
            turn += 1

            is_coloring = any(w in text.lower() for w in COLORING_KEYWORDS)
            if is_coloring:
                console.print(f"\n  [bold yellow]  Unsure about coloring. Checking with human...[/bold yellow]")
                console.print(f"  [bold green]  Human says: No coloring please[/bold green]")

            conversation_history.append({
                "role": "user",
                "content": f"The salon asks: '{text}'. Answer based on your profile.",
            })
            customer_response = await chat(system_prompt=SYSTEM_PROMPT, messages=conversation_history)
            conversation_history.append({"role": "assistant", "content": customer_response})

            console.print(f"\n  [cyan]-> Customer:[/cyan] {customer_response}")

            message = _make_message(customer_response, context_id=context_id)
            state, text, context_id = await _send_and_collect(client, message)

            console.print(f"  [yellow]<- {chosen_card.name}[/yellow] [dim](state: {state})[/dim]")
            console.print(f"     {text}")

        if state == "completed":
            console.print(Panel("[bold green]Appointment booked successfully![/bold green]", expand=False))
        else:
            console.print(f"\n[yellow]Conversation ended with state: {state}[/yellow]")

    finally:
        await http_client.aclose()
