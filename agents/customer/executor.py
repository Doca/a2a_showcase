"""Customer AgentExecutor — LLM-driven agent loop that talks to remote agents via A2A."""

import asyncio
import sys
from pathlib import Path
from uuid import uuid4

import httpx

from a2a.client import ClientConfig, ClientFactory
from a2a.client.card_resolver import A2ACardResolver
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import (
    AgentCard,
    Message,
    Part,
    TextPart,
    TransportProtocol,
)
from a2a.utils import new_agent_text_message

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import agentlog
from llm import chat

NAME = "Customer Agent"

CUSTOMER_PROFILE = (Path(__file__).resolve().parent.parent.parent / "data" / "customer_profile.md").read_text()

REMOTE_AGENT_URLS = ["http://localhost:9100", "http://localhost:9200"]

# The LLM decides what to do — talk to a remote agent or talk to the human.
# SEND:<name> routes a message to a remote agent, HUMAN: routes to the human.
SYSTEM_PROMPT = (
    f"{CUSTOMER_PROFILE}\n\n"
    "To message an agent write SEND:<agent name> on one line then your message on the next line.\n"
    "To reply to your human write HUMAN: then your message.\n"
    "Collect available appointments from ALL agents before reporting to your human.\n"
    "When an agent asks a question and you know the answer from your profile, SEND the answer back to that agent. Only ask your human when you truly do not know.\n"
    "Only do ONE action per reply."
)


def _make_message(text: str, context_id: str | None = None) -> Message:
    return Message(
        message_id=str(uuid4()),
        role="user",
        parts=[Part(root=TextPart(text=text))],
        **({"context_id": context_id} if context_id else {}),
    )


async def _send_and_collect(client, message):
    """Send a message to an A2A agent and collect the response."""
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


class CustomerExecutor(AgentExecutor):
    def __init__(self):
        self._agents: dict[str, AgentCard] = {}
        self._discovered = False
        self._history: dict[str, list[dict[str, str]]] = {}
        self._agent_contexts: dict[str, str] = {}

    async def _discover(self):
        """Discover all remote agents via their Agent Cards (concurrently)."""
        agentlog.phase(NAME, "Agent Discovery")

        async def _fetch(url: str):
            agentlog.info(NAME, f"GET {url}/.well-known/agent-card.json")
            try:
                async with httpx.AsyncClient() as http_client:
                    resolver = A2ACardResolver(httpx_client=http_client, base_url=url)
                    card = await resolver.get_agent_card()
                    self._agents[url] = card
                    skills = ", ".join(s.name for s in card.skills)
                    agentlog.a2a_recv(NAME, card.name, "discovered", f"Skills: {skills}")
            except Exception as e:
                agentlog.log(NAME, f"[red]Failed: {url} — {e}[/red]")

        await asyncio.gather(*[_fetch(url) for url in REMOTE_AGENT_URLS])
        self._discovered = True

    def _agent_summary(self) -> str:
        """Summary of known agents for the LLM context."""
        lines = []
        for url, card in self._agents.items():
            skills = ", ".join(s.name for s in card.skills)
            lines.append(f"- {card.name}: {card.description} (skills: {skills})")
        return "\n".join(lines)

    def _find_agent(self, name: str) -> tuple[str, AgentCard] | None:
        """Find a remote agent by name (fuzzy match)."""
        name_lower = name.strip().lower()
        for url, card in self._agents.items():
            if name_lower in card.name.lower() or card.name.lower() in name_lower:
                return url, card
        return None

    async def _broadcast_to_all(self, text: str) -> str:
        """Send a message to ALL agents concurrently. Returns a summary of responses."""
        async def _query(url: str) -> tuple[str, str, str]:
            card = self._agents[url]
            state, response = await self._send_to_agent(url, text)
            return card.name, state, response

        results = await asyncio.gather(*[_query(url) for url in self._agents])
        lines = []
        for name, state, response in results:
            lines.append(f"- {name} ({state}): {response}")
        return "\n".join(lines)

    async def _send_to_agent(self, url: str, text: str) -> tuple[str, str]:
        """Send a message to a remote agent via A2A. Returns (state, response_text)."""
        card = self._agents[url]
        agentlog.a2a_send(NAME, card.name, text)

        async with httpx.AsyncClient(timeout=600.0) as http_client:
            config = ClientConfig(
                streaming=False,
                httpx_client=http_client,
                supported_transports=[TransportProtocol.http_json],
            )
            client = ClientFactory(config).create(card)

            ctx = self._agent_contexts.get(url)
            if ctx:
                agentlog.info(NAME, f"Continuing conversation with {card.name}")
            msg = _make_message(text, context_id=ctx)
            state, response, new_ctx = await _send_and_collect(client, msg)

            if new_ctx:
                self._agent_contexts[url] = new_ctx

            agentlog.a2a_recv(NAME, card.name, state, response)
            return state, response

    def _parse_action(self, llm_reply: str) -> tuple[str, str, str]:
        """Parse LLM reply into (action, target, message).

        action: 'send' or 'human'
        target: agent name (for send) or '' (for human)
        message: the actual text
        """
        lines = llm_reply.strip().split("\n", 1)
        first = lines[0].strip()
        rest = lines[1].strip() if len(lines) > 1 else ""

        if first.upper().startswith("SEND:"):
            target = first[5:].strip()
            return "send", target, rest or target
        elif first.upper().startswith("HUMAN:"):
            msg = first[6:].strip()
            if rest:
                msg = f"{msg}\n{rest}" if msg else rest
            return "human", "", msg.strip()

        # Fallback: treat entire reply as message to human
        return "human", "", llm_reply.strip()

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.start_work()

        user_input = context.get_user_input()
        ctx_id = context.context_id

        agentlog.incoming(NAME, user_input)
        agentlog.info(NAME, f"task={context.task_id[:8]}  ctx={ctx_id[:8]}")

        if ctx_id not in self._history:
            self._history[ctx_id] = []

        if not self._discovered:
            await self._discover()

        agent_info = self._agent_summary()
        is_first_message = len(self._history[ctx_id]) == 0

        if is_first_message and self._agents:
            # Broadcast to all agents concurrently on first message
            agentlog.phase(NAME, "Checking all agents")
            responses = await self._broadcast_to_all(user_input)
            self._history[ctx_id].append({
                "role": "user",
                "content": f"[Known agents]\n{agent_info}\n\n[Your human says]\n{user_input}\n\n[Agent responses]\n{responses}",
            })
        else:
            self._history[ctx_id].append({
                "role": "user",
                "content": f"[Known agents]\n{agent_info}\n\n[Your human says]\n{user_input}",
            })

        # Agent loop: LLM decides, we route, repeat
        max_turns = 16
        for turn in range(max_turns):
            agentlog.llm_call(NAME, len(self._history[ctx_id]))
            llm_reply = await chat(
                system_prompt=SYSTEM_PROMPT,
                messages=self._history[ctx_id],
            )
            agentlog.llm_reply(NAME, llm_reply)
            self._history[ctx_id].append({"role": "assistant", "content": llm_reply})

            action, target, message = self._parse_action(llm_reply)

            if action == "human":
                agentlog.state(NAME, "input-required", "responding to human")
                agentlog.outgoing(NAME, message)
                await updater.requires_input(message=new_agent_text_message(message))
                return

            # action == "send" → route to remote agent
            match = self._find_agent(target)
            if not match:
                self._history[ctx_id].append({
                    "role": "user",
                    "content": f"[System] No agent found matching '{target}'. Known agents:\n{agent_info}",
                })
                continue

            url, card = match
            state, response = await self._send_to_agent(url, message)

            self._history[ctx_id].append({
                "role": "user",
                "content": f"[{card.name} replied (state: {state})]\n{response}",
            })

        # Safety: max turns reached
        agentlog.state(NAME, "input-required", "max turns reached")
        await updater.requires_input(
            message=new_agent_text_message("Sorry, I couldn't complete the request. Please try again.")
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        agentlog.state(NAME, "cancelled")
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.cancel()
