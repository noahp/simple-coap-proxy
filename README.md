# Simple CoAP Proxy

Very simple and application-specific CoAP proxy implementation in Python using
the `aiocoap` library.

Supports forwarding custom CoAP options as HTTP headers.

Example usage:

```bash
uv run main.py --option-map 65001:X-Custom-Header --option-map 65002:Another-Header
```
