"""Chat with KnowledgeFlow from the terminal. The API must be running (uvicorn app.main:app).

    python -m scripts.chat_cli [--url http://localhost:8000]

Commands:  /docs  /attach 1,2  /attach  (clears)  /chats  /open 3  /new  /quit
Anything else is sent as a message to the current chat.
"""
import argparse
import getpass
import sys

import httpx


class Client:
    def __init__(self, url: str):
        self.http = httpx.Client(base_url=url.rstrip("/") + "/api", timeout=180)

    def call(self, method: str, path: str, **kwargs):
        response = self.http.request(method, path, **kwargs)
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = response.text
            raise RuntimeError(f"{response.status_code}: {detail}")
        return None if response.status_code == 204 else response.json()

    def login(self, email: str, password: str) -> None:
        token = self.call("POST", "/auth/login", json={"email": email, "password": password})["access_token"]
        self.http.headers["Authorization"] = f"Bearer {token}"


def print_answer(message: dict) -> None:
    print(f"\nAssistant: {message['content']}\n")
    sources = ", ".join(f"{s['filename']} p.{s['page']}" for s in message.get("sources", []))
    tools = ", ".join(c["name"] for c in message.get("tool_calls", []))
    if sources:
        print(f"  Sources: {sources}")
    if tools:
        print(f"  Tools used: {tools}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8000")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):   # characters the terminal can't show become "?" instead of crashing
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    client = Client(args.url)
    email = input("Email: ").strip()
    try:
        client.login(email, getpass.getpass("Password: "))
    except (RuntimeError, httpx.HTTPError) as exc:
        print(f"Login failed: {exc}")
        return 1
    print("Logged in. Type /quit to exit.\n")

    chat_id, attached = None, []
    while True:
        try:
            line = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        try:
            if line == "/quit":
                return 0
            if line == "/docs":
                for doc in client.call("GET", "/documents"):
                    print(f"  [{doc['id']}] {doc['filename']} ({doc['page_count']} pages)")
            elif line.startswith("/attach"):
                ids = line[len("/attach"):].strip()
                attached = [int(i) for i in ids.split(",") if i.strip()] if ids else []
                print(f"  Attached: {attached or 'none (all PDFs are used)'}")
            elif line == "/chats":
                for chat in client.call("GET", "/chats"):
                    print(f"  [{chat['id']}] {chat['title']}")
            elif line.startswith("/open "):
                chat_id = int(line.split()[1])
                chat = client.call("GET", f"/chats/{chat_id}")
                print(f"  Opened \"{chat['title']}\" ({len(chat['messages'])} messages)")
            elif line == "/new":
                chat_id = None
                print("  New chat")
            else:
                if chat_id is None:
                    chat_id = client.call("POST", "/chats", json={})["id"]
                result = client.call("POST", f"/chats/{chat_id}/messages",
                                     json={"content": line, "document_ids": attached})
                print_answer(result["assistant_message"])
        except (RuntimeError, ValueError, httpx.HTTPError) as exc:
            print(f"  Error: {exc}")


if __name__ == "__main__":
    sys.exit(main())
