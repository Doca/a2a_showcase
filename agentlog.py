"""Shared colored logging for all agents — one stream, different colors per agent."""

from datetime import datetime

from rich.console import Console
from rich.markup import escape

_console = Console(stderr=True)

# Color palette — each agent gets a unique color
_PALETTE = ["magenta", "cyan", "green", "yellow", "red", "blue"]
_agent_colors: dict[str, str] = {}
_next_color = 0


def _color_for(agent: str) -> str:
    global _next_color
    if agent not in _agent_colors:
        _agent_colors[agent] = _PALETTE[_next_color % len(_PALETTE)]
        _next_color += 1
    return _agent_colors[agent]


def register(agent: str, color: str | None = None):
    """Pre-register an agent with a specific color."""
    if color:
        _agent_colors[agent] = color
    else:
        _color_for(agent)


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _prefix(agent: str) -> str:
    color = _color_for(agent)
    return f"[dim]{_ts()}[/dim] [bold {color}]{agent:<20}[/bold {color}]"


def log(agent: str, markup: str):
    """Print a colored log line: [timestamp] [agent] message."""
    _console.print(f"{_prefix(agent)} {markup}")


def incoming(agent: str, text: str):
    log(agent, f"[green]<< IN[/green]   {escape(text)}")


def outgoing(agent: str, text: str):
    log(agent, f"[red]>> OUT[/red]  {escape(text)}")


def llm_call(agent: str, num_messages: int):
    log(agent, f"[cyan]~~ LLM[/cyan]  [dim]calling Ollama ({num_messages} messages)[/dim]")


def llm_reply(agent: str, text: str):
    log(agent, f"[cyan]~~ LLM[/cyan]  {escape(text)}")


def state(agent: str, new_state: str, reason: str = ""):
    color = "green" if new_state == "completed" else "yellow" if new_state == "input-required" else "red"
    suffix = f" [dim]({escape(reason)})[/dim]" if reason else ""
    log(agent, f"[bold {color}]** {new_state}[/bold {color}]{suffix}")


def a2a_send(agent: str, target: str, text: str):
    log(agent, f"[cyan]>> A2A -> {escape(target)}:[/cyan] {escape(text)}")


def a2a_recv(agent: str, source: str, recv_state: str, text: str):
    log(agent, f"[yellow]<< A2A <- {escape(source)}[/yellow] [dim]({recv_state})[/dim] {escape(text)}")


def info(agent: str, text: str):
    log(agent, f"[dim]{escape(text)}[/dim]")


def phase(agent: str, name: str):
    log(agent, f"[bold]--- {escape(name)} ---[/bold]")
