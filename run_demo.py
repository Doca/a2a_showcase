"""A2A Showcase — starts all agents and runs the demo flow or interactive chat."""

import asyncio
import multiprocessing
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def run_salon_server(data_file: str, port: int):
    """Run a salon A2A server in a separate process."""
    from agents.salon.server import build_app
    import uvicorn

    app, salon_name = build_app(data_file, port)
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")


def run_customer_server():
    """Run the Customer A2A server in a separate process."""
    from agents.customer.server import build_app
    import uvicorn

    app = build_app()
    uvicorn.run(app, host="0.0.0.0", port=9000, log_level="warning")


async def wait_for_server(url: str, timeout: float = 10.0):
    """Wait until a server responds."""
    import httpx

    start = time.time()
    while time.time() - start < timeout:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(url, timeout=2.0)
                if resp.status_code == 200:
                    return True
        except Exception:
            pass
        await asyncio.sleep(0.5)
    return False


async def start_agents():
    """Start all three agents and wait for them to be ready. Returns the process list."""
    project_root = Path(__file__).resolve().parent

    servers = [
        ("Schnipp Schnapp", multiprocessing.Process(
            target=run_salon_server,
            args=(str(project_root / "data" / "schnipp_schnapp.md"), 9100),
            daemon=True,
        )),
        ("Haar Magie", multiprocessing.Process(
            target=run_salon_server,
            args=(str(project_root / "data" / "haar_magie.md"), 9200),
            daemon=True,
        )),
        ("Customer Agent", multiprocessing.Process(
            target=run_customer_server,
            daemon=True,
        )),
    ]

    print("Starting A2A agents...")
    for name, proc in servers:
        proc.start()
        print(f"  Started {name} (PID {proc.pid})")

    ready_checks = [
        ("Schnipp Schnapp", "http://localhost:9100/.well-known/agent-card.json"),
        ("Haar Magie", "http://localhost:9200/.well-known/agent-card.json"),
        ("Customer Agent", "http://localhost:9000/.well-known/agent-card.json"),
    ]

    for name, url in ready_checks:
        if await wait_for_server(url):
            print(f"  {name} ready")
        else:
            print(f"  WARNING: {name} not responding at {url}")

    print()
    return servers


async def main():
    auto = "--auto" in sys.argv

    servers = await start_agents()

    try:
        if auto:
            from agents.customer.client import run_customer_flow
            await run_customer_flow(["http://localhost:9100", "http://localhost:9200"])
        else:
            from interactive_client import main as interactive_main
            sys.argv = ["interactive_client.py", "http://localhost:9000"]
            await interactive_main()
    except KeyboardInterrupt:
        pass
    finally:
        print("\nShutting down agents...")
        for name, proc in servers:
            proc.terminate()
            proc.join(timeout=3)
            print(f"  Stopped {name}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
