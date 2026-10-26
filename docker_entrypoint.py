from __future__ import annotations

import os


def main() -> None:
    data_dir = "/app/data"
    os.makedirs(data_dir, exist_ok=True)
    uid = int(os.getenv("PUID", "1000"))
    gid = int(os.getenv("PGID", "1000"))
    for root, directories, files in os.walk(data_dir):
        os.chown(root, uid, gid)
        for name in directories:
            os.chown(os.path.join(root, name), uid, gid)
        for name in files:
            os.chown(os.path.join(root, name), uid, gid)

    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)
    os.environ["HOME"] = "/tmp"
    os.execvp(
        "gunicorn",
        [
            "gunicorn",
            "--bind",
            "0.0.0.0:8000",
            "--workers",
            "1",
            "--threads",
            "4",
            "--timeout",
            "120",
            "--access-logfile",
            "-",
            "main:app",
        ],
    )


if __name__ == "__main__":
    main()
