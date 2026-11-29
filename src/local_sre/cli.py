import argparse
import asyncio
import json
from contextlib import nullcontext

from .maintenance import provision_guard

from .settings import Settings


def main():
    parser = argparse.ArgumentParser(description="Agentic SRE for Local AI")
    parser.add_argument("command", choices=["serve", "seed", "verify", "prepare", "preflight"])
    parser.add_argument("--lane", default="lane-1", choices=["lane-1", "lane-2", "lane-3"])
    args = parser.parse_args()
    asyncio.run(run(args))


async def run(args):
    if args.command == "serve":
        from .server import serve

        return await serve()
    from .runtime import create_runtime

    settings = Settings.environment()
    runtime = create_runtime(settings, temporary_preview=args.command in {"verify", "preflight"})
    guard = provision_guard(settings, runtime) if args.command in {"prepare", "seed"} else nullcontext()
    with guard:
        try:
            if args.command == "prepare":
                await runtime.reset(args.lane)
                print("Application containers prepared. Seed the fictional corpus next.")
            elif args.command == "seed":
                from .seed import seed

                print(json.dumps(await seed(runtime, args.lane)))
            elif args.command == "verify":
                result = await runtime.verify(args.lane)
                print(json.dumps(result))
                if not result["ok"]:
                    raise SystemExit(1)
            elif args.command == "preflight":
                from .agent import HermesAgent

                agent = HermesAgent(settings, None)
                try:
                    result = await agent.preflight()
                    print(json.dumps({"agent": result, "application": await runtime.verify(args.lane)}))
                finally:
                    await agent.close()
        finally:
            if hasattr(runtime, "close"):
                await runtime.close()


if __name__ == "__main__":
    main()
