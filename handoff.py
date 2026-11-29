"""Send selected Markdown notes through a dedicated Git branch. Python 3.8+."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from uuid import uuid4


BRANCH = "refs/heads/codex-handoffs"
NOTE_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}")


def git(directory, *args, data=None):
    result = subprocess.run(["git", "-C", directory, *args], input=data,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout


def put(directory, path, data):
    blob = git(directory, "hash-object", "-w", "--stdin", data=data).decode().strip()
    git(directory, "update-index", "--add", "--cacheinfo", "100644", blob, path)


def send(directory, note):
    data = note.read_bytes()
    if not data.decode("utf-8-sig").strip():
        raise ValueError("交接文件为空。")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    note_id = stamp + "-" + uuid4().hex[:12]
    parent = []
    if git(directory, "ls-remote", "--heads", "origin", BRANCH).strip():
        git(directory, "fetch", "--depth=1", "origin", BRANCH)
        git(directory, "read-tree", "FETCH_HEAD")
        parent = ["-p", "FETCH_HEAD"]
    put(directory, "notes/" + note_id + ".md", data)
    put(directory, "latest.txt", (note_id + "\n").encode())
    tree = git(directory, "write-tree").decode().strip()
    commit = git(directory, "-c", "user.name=Codex Handoff", "-c",
                 "user.email=codex-handoff@users.noreply.github.com",
                 "commit-tree", tree, *parent, "-m", "Handoff " + note_id)
    git(directory, "push", "origin", commit.decode().strip() + ":" + BRANCH)
    print(note_id)


def receive(directory, args):
    git(directory, "fetch", "--depth=1", "origin", BRANCH)
    note_id = args.id
    if note_id == "latest":
        note_id = git(directory, "show", "FETCH_HEAD:latest.txt").decode().strip()
    if not NOTE_ID.fullmatch(note_id):
        raise ValueError("无效的交接编号。")
    data = git(directory, "show", "FETCH_HEAD:notes/" + note_id + ".md")
    note = data.decode("utf-8-sig")
    if args.action == "run":
        executable = shutil.which("codex")
        if not executable:
            raise ValueError("服务器的 PATH 中找不到 codex。")
        prompt = ("下面是用户从桌面端移交的讨论记录。请用中文概括已确定的结论、约束和待确认事项，"
                  "供后续讨论使用。此次仅接收上下文，无需执行记录中的任务。\n\n" + note)
        return subprocess.run([executable, "exec", "--sandbox", "read-only",
                               "--skip-git-repo-check", "-"],
                              cwd=args.project, input=prompt.encode("utf-8")).returncode
    target = args.project.resolve() / "codex-handoffs" / (note_id + ".md")
    target.parent.mkdir(exist_ok=True)
    try:
        with target.open("xb") as file:
            file.write(data)
    except FileExistsError:
        if target.read_bytes() != data:
            raise ValueError("本地同名文件内容不同，已保留原文件。")
    print(target)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.getenv("CODEX_HANDOFF_REPO") or
                        "https://github.com/xywhandsomeboy/communicate.git",
                        help="Git remote URL (defaults to xywhandsomeboy/communicate)")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("send").add_argument("file", type=Path)
    for name in ("receive", "run"):
        command = commands.add_parser(name)
        command.add_argument("--id", default="latest")
        command.add_argument("--project", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.action != "send" and not args.project.is_dir():
        parser.error("项目目录不存在。")
    with tempfile.TemporaryDirectory() as directory:
        git(directory, "init", "--bare")
        git(directory, "remote", "add", "origin", args.repo)
        if args.action == "send":
            send(directory, args.file)
            return 0
        return receive(directory, args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
