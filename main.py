# /// script
# dependencies = ["aiocoap", "aiohttp", "requests"]
# ///


import argparse
import asyncio
import logging
import signal

import aiohttp
from aiocoap import *
from aiocoap import resource
from aiocoap.numbers.codes import Code

logging.basicConfig(level=logging.INFO)


class CoapHttpProxy(resource.Resource):
    """A CoAP forward proxy that bridges to HTTP(S) using Proxy-Uri or Proxy-Scheme."""

    def __init__(self, option_mappings=None):
        """
        Initialize the proxy with optional CoAP option to HTTP header mappings.

        Args:
            option_mappings: Dict mapping CoAP option numbers (int) to HTTP header names (str)
        """
        super().__init__()
        self.option_mappings = option_mappings or {}

    async def render(self, request):
        proxy_uri = request.opt.proxy_uri
        proxy_scheme = request.opt.proxy_scheme

        if not proxy_uri and not proxy_scheme:
            logging.warning("Received non-proxy request (no Proxy-Uri or Proxy-Scheme)")
            return Message(
                code=Code.ProxyingNotSupported, payload=b"Proxy-Uri required"
            )

        # Build the HTTP target URL
        if proxy_uri:
            target_url = proxy_uri
        else:
            scheme = proxy_scheme
            host = request.opt.uri_host or "localhost"
            path = "/".join(request.opt.uri_path or [])
            query = "&".join(request.opt.uri_query or [])
            target_url = f"{scheme}://{host}/{path}"
            if query:
                target_url += f"?{query}"

        logging.info(
            f"Forwarding CoAP->{request.code.name} to {target_url}, len={len(request.payload)}"
        )

        # CoAP → HTTP method mapping
        method_map = {
            Code.GET: "GET",
            Code.POST: "POST",
            Code.PUT: "PUT",
            Code.DELETE: "DELETE",
        }
        http_method = method_map.get(request.code, "GET")

        # Custom header forwarding
        headers = {}
        for option_num, header_name in self.option_mappings.items():
            if option_values := request.opt.get_option(option_num):
                option_value = option_values[0].value.decode("utf-8")
                logging.info(f"Adding custom header {header_name} = {option_value}")
                headers[header_name] = option_value

        try:
            async with aiohttp.ClientSession() as session:
                async with session.request(
                    http_method,
                    target_url,
                    data=request.payload or None,
                    headers={"Content-Type": "application/octet-stream", **headers},
                ) as resp:
                    payload = await resp.read()
                    logging.info(f"HTTP {resp.status} -> CoAP response")
                    return Message(
                        code=Code.CONTENT if resp.status < 400 else Code.BAD_GATEWAY,
                        payload=payload,
                    )
        except Exception as e:
            logging.exception("HTTP forwarding failed")
            return Message(code=Code.BadGateway, payload=str(e).encode())


def parse_option_mapping(mapping_str):
    """Parse option mapping string like '65000,Memfault-Project-Key' into (int, str) tuple."""
    try:
        option_num_str, header_name = mapping_str.split(",", 1)
        option_num = int(option_num_str)
        return option_num, header_name.strip()
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"Invalid option mapping format: {mapping_str}. Expected: number,header-name"
        )


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="CoAP to HTTP forward proxy with configurable option mappings"
    )
    parser.add_argument(
        "-o",
        "--option-map",
        type=parse_option_mapping,
        action="append",
        dest="option_mappings",
        help="Map CoAP option number to HTTP header (format: number,header-name). Can be used multiple times.",
    )
    return parser.parse_args()


async def main():
    args = parse_args()

    # Convert list of tuples to dict
    option_mappings = {}
    if args.option_mappings:
        for option_num, header_name in args.option_mappings:
            option_mappings[option_num] = header_name
            logging.info(f"Configured option mapping: {option_num} -> {header_name}")

    root = resource.Site()
    proxy = CoapHttpProxy(option_mappings)
    root.add_resource(("",), proxy)
    # also respond on /proxy if you like
    root.add_resource(("proxy",), proxy)

    await Context.create_server_context(root, bind=("::", 5683))
    logging.info("CoAP->HTTP forward proxy running on coap://[::]:5683")
    logging.info("Press Ctrl+C to stop the server")

    # Set up signal handlers for graceful shutdown
    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()

    def signal_handler():
        logging.info("Received shutdown signal, stopping server...")
        shutdown_event.set()

    # Register signal handlers
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, signal_handler)

    try:
        # Wait for shutdown signal
        await shutdown_event.wait()
    except KeyboardInterrupt:
        logging.info("Received Ctrl+C, stopping server...")
    finally:
        logging.info("Server stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass  # Graceful shutdown already handled in main()
