"""Manage LinkedIn posts from a terminal (until the dashboard exists):

    python -m app.social.cli list
    python -m app.social.cli approve 3                    # publish post #3 now
    python -m app.social.cli approve 3 --at "2026-12-18 09:30"
    python -m app.social.cli cancel 3

Approving asks you to retype the post number in an interactive terminal, so an
agent running commands cannot approve a post by itself.
"""
import argparse
import sys

from app.retrieval.temporal import fmt
from app.social import posts as P
from app.storage.db import connect


def _confirm(post: dict, at) -> bool:
    if not sys.stdin.isatty():
        print("Approval needs an interactive terminal.", file=sys.stderr)
        return False
    print(P.approval_text(post, at))
    return input(f"\nType {post['id']} to approve: ").strip() == str(post["id"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LinkedIn posts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    a = sub.add_parser("approve")
    a.add_argument("post_id", type=int)
    a.add_argument("--at", default="", help='"YYYY-MM-DD HH:MM" in your time zone; empty = now')
    c = sub.add_parser("cancel")
    c.add_argument("post_id", type=int)
    args = ap.parse_args(argv)
    conn = connect()
    try:
        if args.cmd == "list":
            for p in P.listing(conn):
                when = p["published_at_local"] or p["scheduled_at_local"] or p["created_at_local"]
                print(f"#{p['id']:<4} {p['status']:<10} {when}  {p['text'][:60]!r}")
            return 0
        if args.cmd == "cancel":
            print(f"Post #{P.cancel(conn, args.post_id)['id']} cancelled.")
            return 0
        post = P.get(conn, args.post_id)
        if post is None:
            raise P.PostError(f"No post #{args.post_id}.")
        at = P.parse_when(args.at)
        if not _confirm(post, at):
            print("Not approved.")
            return 1
        P.approve(conn, post["id"], at, via="cli")
        if at:
            print(f"Approved for {fmt(at)}. The publish_due_posts cron job will post it.")
            return 0
        p = P.publish(conn, post["id"])
        print(f"{p['status']}: {p.get('url') or p.get('error')}")
        return 0 if p["status"] == "published" else 1
    except P.PostError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())