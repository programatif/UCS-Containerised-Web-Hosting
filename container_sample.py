

import docker
from docker.errors import DockerException


def main() -> int:
    container = None
    client = None

    try:
        # Connect to the local Docker Engine 
        client = docker.from_env()
        client.ping()
        print("Connected to Docker.")

     
        image = "alpine:latest"
        client.images.pull(image)

        container = client.containers.create(
            image=image,
            command=["echo", "Hello!"],
        )
        print(f"Created container: {container.short_id}")

        container.start()
        result = container.wait()
        print(container.logs().decode("utf-8", errors="replace").strip())
        return result["StatusCode"]

    except DockerException as error:
        print(f"Docker error: {error}")
        return 1

    finally:
        #if container is not None:
         #container.remove(force=True)
        if client is not None:
            client.close()


if __name__ == "__main__":
    raise SystemExit(main())
