"""`uv run python tools/notify.py "<title>" "<body>"` (Step 11, B3): one ntfy notification to
https://ntfy.sh/$NTFY_TOPIC (the topic from the environment or `.env`; never printed). The body
is at most three lines and carries a gate number or a step name and a repo path, never a value
from a report, a key or a quote. A topic name is the only secret ntfy has: keep it out of logs.
Exit 0 on a 2xx answer, 1 otherwise."""
import pathlib
import sys
import urllib.request

REPO = pathlib.Path(__file__).resolve().parents[1]


def topic() -> str:
    import os
    val = os.environ.get("NTFY_TOPIC", "").strip()
    env = REPO / ".env"
    if not val and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("NTFY_TOPIC="):
                val = line.split("=", 1)[1].strip()
    return val


def main(title: str, body: str) -> int:
    t = topic()
    if not t:
        print("NTFY_TOPIC is not set (environment or .env)")
        return 1
    body = "\n".join(body.splitlines()[:3])
    req = urllib.request.Request(f"https://ntfy.sh/{t}", data=body.encode("utf-8"),
                                 headers={"Title": title.encode("ascii", "replace").decode()},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"ntfy: HTTP {r.status} | title {title!r} | {len(body.splitlines())} line(s)")
            return 0 if 200 <= r.status < 300 else 1
    except Exception as exc:
        print(f"ntfy: {type(exc).__name__}")
        return 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
