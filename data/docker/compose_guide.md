# Docker Compose Guide

Modern Docker Compose uses the Compose Specification (`compose.yaml` or `docker-compose.yml`) without a top-level `version:` field.

## Core Concepts

### Services, Ports, and Environment

Each service defines an image or build context, port mappings (`HOST:CONTAINER`), environment variables, volumes, and networks. Load secrets from `.env` or `env_file` rather than hardcoding them in `compose.yaml`.

### Service Startup Order with Healthchecks

`depends_on` alone only waits for the container to start, not for the process inside to be ready. Combine `healthcheck` with `condition: service_healthy` so dependent services wait until the database accepts connections.

### Named Volumes, Networks, and Profiles

- **Named volumes** persist data across `docker compose down` and container recreations.
- **User-defined networks** provide automatic DNS resolution by service name (e.g., `postgres` resolves to the database container IP).
- **Profiles** (`profiles: ["debug"]`) keep optional services disabled unless started with `docker compose --profile debug up`.

## Complete `compose.yaml` for Spring Boot + PostgreSQL 17

```yaml
services:
  postgres:
    image: postgres:17-alpine
    restart: unless-stopped
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-orders}
      POSTGRES_USER: ${POSTGRES_USER:-appuser}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}
    ports:
      - "127.0.0.1:5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-appuser} -d ${POSTGRES_DB:-orders}"]
      interval: 5s
      timeout: 3s
      retries: 10
      start_period: 10s
    networks:
      - backend

  api:
    build:
      context: .
      dockerfile: Dockerfile
    restart: unless-stopped
    depends_on:
      postgres:
        condition: service_healthy
    environment:
      SPRING_DATASOURCE_URL: jdbc:postgresql://postgres:5432/${POSTGRES_DB:-orders}
      SPRING_DATASOURCE_USERNAME: ${POSTGRES_USER:-appuser}
      SPRING_DATASOURCE_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}
    ports:
      - "8080:8080"
    networks:
      - backend

volumes:
  pgdata:

networks:
  backend:
    driver: bridge
```

## Essential Compose Commands

```bash
# Start all services in the background and rebuild images if needed
docker compose up -d --build

# Follow logs for a specific service
docker compose logs -f --tail 100 api

# Check container status and health
docker compose ps

# Execute a command inside a running service
docker compose exec postgres psql -U appuser -d orders

# Stop and remove containers and networks (keeps named volumes)
docker compose down
```

### Destructive Volume Removal Warning

Running `docker compose down -v` **permanently deletes all named volumes** declared in the Compose file (including PostgreSQL database files in `pgdata`). Never run `down -v` against a stateful environment unless you intentionally want a clean wipe and have a verified backup.
