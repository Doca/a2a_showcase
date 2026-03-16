"""Salon AgentExecutor — LLM-powered receptionist using salon info from .md file."""

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.utils import new_agent_text_message

import agentlog
from llm import chat

BOOKING_CONFIRMED_MARKER = "BOOKING_CONFIRMED"


class SalonExecutor(AgentExecutor):
    def __init__(self, salon_info: str, salon_name: str):
        self.salon_info = salon_info
        self.salon_name = salon_name
        self.system_prompt = (
            f"You are the receptionist at {salon_name}. "
            f"Use the following information to answer customer questions.\n\n"
            f"{salon_info}\n\n"
            f"IMPORTANT: When you have all booking details and confirm the appointment, "
            f"write '{BOOKING_CONFIRMED_MARKER}' at the end of your reply."
        )
        self._conversations: dict[str, list[dict[str, str]]] = {}

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        name = self.salon_name
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.start_work()

        user_input = context.get_user_input()
        ctx_id = context.context_id

        agentlog.incoming(name, user_input)

        if ctx_id not in self._conversations:
            self._conversations[ctx_id] = []
            agentlog.info(name, f"New conversation  task={context.task_id[:8]}  ctx={ctx_id[:8]}")
        else:
            turn = len(self._conversations[ctx_id]) // 2 + 1
            agentlog.info(name, f"Turn {turn}  task={context.task_id[:8]}  ctx={ctx_id[:8]}")

        self._conversations[ctx_id].append({"role": "user", "content": user_input})

        agentlog.llm_call(name, len(self._conversations[ctx_id]))

        response = await chat(
            system_prompt=self.system_prompt,
            messages=self._conversations[ctx_id],
        )

        agentlog.llm_reply(name, response)

        self._conversations[ctx_id].append({"role": "assistant", "content": response})

        is_confirmed = BOOKING_CONFIRMED_MARKER in response
        clean_response = response.replace(BOOKING_CONFIRMED_MARKER, "").strip()
        has_question = "?" in clean_response

        if is_confirmed:
            agentlog.state(name, "completed", "booking confirmed marker found")
            await updater.complete(message=new_agent_text_message(clean_response))
        elif not has_question:
            agentlog.state(name, "completed", "no question in response")
            await updater.complete(message=new_agent_text_message(clean_response))
        else:
            agentlog.state(name, "input-required", "question mark detected")
            await updater.requires_input(message=new_agent_text_message(clean_response))

        agentlog.outgoing(name, clean_response)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        agentlog.state(self.salon_name, "cancelled")
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.cancel()
