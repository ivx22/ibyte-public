"""Start the dashboard server."""

import argparse

import uvicorn

parser = argparse.ArgumentParser(description="iByte dashboard server")
parser.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 keeps it on this Mac; 0.0.0.0 opens it to the network")
parser.add_argument("--port", type=int, default=8090)
args = parser.parse_args()
uvicorn.run("server.app:app", host=args.host, port=args.port, log_level="warning")
