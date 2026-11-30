import argparse
import asyncio
import getpass

from app.core.errors import AppError
from app.modules.accounts import service as accounts


async def reset_password(username: str):
    password = getpass.getpass("新密码（至少 8 位）: ")
    confirm = getpass.getpass("再次输入新密码: ")
    if len(password) < 8 or password != confirm:
        raise SystemExit("密码需要至少 8 位且两次输入一致")
    try:
        await accounts.reset_password(username, password)
    except AppError as error:
        raise SystemExit(error.message) from None
    print("密码已重置，原有登录会话已吊销")


def main():
    parser = argparse.ArgumentParser(prog="app")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset-password")
    reset.add_argument("username")
    args = parser.parse_args()
    if args.command == "reset-password":
        asyncio.run(reset_password(args.username))


if __name__ == "__main__":
    main()
