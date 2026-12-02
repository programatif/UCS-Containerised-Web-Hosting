"""Set up or run the backend on a host with local Docker access."""
import argparse
import os
import sys

from hosting.config import Config, PACKAGE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "prepare", "serve", "edge-stop"])
    action = parser.parse_args().command
    cfg = Config.from_env()
    if action == "init":
        cfg.initialise()
        print(f"Private API key is ready at {cfg.key_file}")
        print(f"User directories will be created under {cfg.users}")
        return
    from hosting.runtime import Runtime, prepare
    if action == "prepare":
        prepare()
        print("Hosting images are ready.")
        return
    cfg.read_key()
    runtime = Runtime(cfg.state, cfg.edge_port)
    if action == "edge-stop":
        runtime.stop_edge()
        return
    runtime.ensure_edge()
    args = [sys.executable, "-m", "gunicorn", "--bind", f"127.0.0.1:{cfg.api_port}",
            "--workers", "1", "--threads", "4", "--timeout", "180", "--no-control-socket",
            "--umask", "077", "--forwarded-allow-ips", "", "hosting.api:from_env()"]
    env = dict(os.environ)
    if sys.platform == "darwin":
        # Docker access uses a Unix socket and needs no macOS proxy discovery.
        env.update(no_proxy="*", NO_PROXY="*")
    os.chdir(PACKAGE)
    print(f"Backend API: http://127.0.0.1:{cfg.api_port}/api", flush=True)
    os.execve(sys.executable, args, env)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
