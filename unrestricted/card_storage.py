"""Persist the native result without dropping evidence to fit Git blob limits."""
import gzip
import hashlib
import json

LIMIT = 90 * 1024 * 1024


def save_card(path, result, *, exclusive=False):
    raw = (json.dumps(result, separators=(",", ":")) + "\n").encode()
    if len(raw) > LIMIT:
        digest = hashlib.sha256(raw).hexdigest()
        archive = path.parent / "evidence" / path.stem / (digest + ".json.gz")
        archive.parent.mkdir(parents=True, exist_ok=True)
        compressed = gzip.compress(raw, compresslevel=5, mtime=0)
        if len(compressed) > LIMIT:
            raise ValueError("Compressed native evidence exceeds safe Git blob size")
        if not archive.exists():
            with archive.open("xb") as stream:
                stream.write(compressed)
        if gzip.decompress(archive.read_bytes()) != raw:
            raise ValueError("Native evidence round trip failed")
        # Keep the issued legs, identity receipts, G7 revision inputs and final decisions.
        summary = {k: v for k, v in result.items() if k not in ("evaluated", "gate_trace")}
        summary["gate_trace"] = {k: result["gate_trace"][k] for k in ("G7", "G10")}
        summary["full_result"] = {"path": str(archive), "sha256_uncompressed": digest,
                                  "encoding": "gzip", "bytes": len(raw)}
        raw = (json.dumps(summary, separators=(",", ":")) + "\n").encode()
        if len(raw) > LIMIT:
            raise ValueError("Issued card summary exceeds safe Git blob size")
    with path.open("xb" if exclusive else "wb") as stream:
        stream.write(raw)
