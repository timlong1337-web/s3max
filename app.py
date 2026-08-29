#!/usr/bin/env python3
"""S3X application entry point.

    python app.py [--host 127.0.0.1] [--port 5000] [--debug]
"""

import argparse

from s3x import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="S3X — S3 management platform")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--config", default=None, help="Path to config JSON")
    args = parser.parse_args()

    app = create_app(config_path=args.config)
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True,
            use_reloader=False)


if __name__ == "__main__":
    main()
