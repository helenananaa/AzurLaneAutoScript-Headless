"""Generate the EN ARM64 observer server from reviewed ANGLE NULL inputs."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


def map_server(source: bytes) -> str:
    # This transformation only applies to the audited protocol implementation.
    if hashlib.sha256(source).hexdigest() != "e1bbfb822ff07c0f531286ea9b9d1d9b567fe0748f1c9649c4c761a19da13e2e":
        raise ValueError("review the new ObserverServer.cpp before porting EN map requests")
    server = source.decode("utf-8").replace('"alas.g3."', '"alas.g3.arm64."')
    # Exclude storage and retirement. Leave the shared parser and geometry
    # implementation in charge of both local maps and the world map.
    server = server[:server.index("    float storageX =")] + server[server.index("    float mapX ="):]
    return (server[:server.index("    } else if (storageInputRequest")]
            + server[server.index("    } else if (projectionRequest"):])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    code = map_server(args.source.read_bytes())
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(code)
