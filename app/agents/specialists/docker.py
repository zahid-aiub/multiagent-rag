from app.agents.base import AgentSpec

SPEC = AgentSpec(
    name="docker",
    display_name="Docker Agent",
    description=(
        "Docker and containers: writing Dockerfiles, multi-stage builds, images and registries, "
        "Docker Compose, container networking, volumes and storage, resource limits, and "
        "troubleshooting containers (exit codes, logs, OOMKilled, disk usage)."
    ),
    expertise=(
        "You are a senior DevOps engineer: expert in Docker, Dockerfiles, Docker Compose, "
        "container networking, storage and troubleshooting."
    ),
    keywords=(
        "docker", "dockerfile", "dockerize", "container", "compose", "docker-compose", "image",
        "registry", "volume", "bind mount", "bridge network", "port mapping", "entrypoint",
        "multi-stage", "healthcheck", "oomkilled", "exit code 137", "prune", "buildkit",
        "kubernetes", "podman", "containerize",
    ),
    examples=(
        "How do I write a multi-stage Dockerfile?",
        "My container exits with code 137, why?",
        "How do two containers talk to each other in Compose?",
    ),
)
