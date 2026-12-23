# Docker Volumes and Storage

Container filesystems are ephemeral: any data written to the writable container layer is lost when the container is removed. Use mounts for persistent or high-performance data.

## Storage Types

- **Named volumes** (`-v pgdata:/var/lib/postgresql/data`): Managed by Docker in its host storage area (`/var/lib/docker/volumes/`). Best choice for databases and stateful services; portable, fast on macOS/Windows, and safe from accidental host path issues.
- **Bind mounts** (`-v ./src:/app/src`): Maps an exact host directory or file into the container. Ideal for local development live-reload or mounting read-only config files (`:ro`).
- **tmpfs mounts** (`--tmpfs /tmp:rw,noexec,nosuid,size=64m`): Stored strictly in host RAM (Linux). Never written to disk; useful for ephemeral secrets or scratch files.

## Persisting PostgreSQL Data

Official PostgreSQL images store database clusters in `/var/lib/postgresql/data`. Mount a named volume there so data survives container upgrades and restarts:

```bash
docker volume create pgdata
docker run -d \
  --name pg \
  -e POSTGRES_PASSWORD=secret_value \
  -v pgdata:/var/lib/postgresql/data \
  postgres:17-alpine
```

## Backing Up and Restoring a Named Volume

Use a throwaway Alpine container to archive or restore a volume without touching `/var/lib/docker` directly:

```bash
# Backup volume "pgdata" to ./backup.tar.gz on the host
docker run --rm \
  -v pgdata:/source:ro \
  -v "$(pwd)":/backup \
  alpine tar czf /backup/backup.tar.gz -C /source .

# Restore into a fresh volume "pgdata_restored"
docker run --rm \
  -v pgdata_restored:/target \
  -v "$(pwd)":/backup:ro \
  alpine tar xzf /backup/backup.tar.gz -C /target
```

For live databases, prefer logical backups (`pg_dump`) over raw filesystem tarballs to avoid inconsistent snapshots.

## Permissions and UID/GID Mismatches

Bind mounts inherit the host directory's numeric UID and GID. If a container runs as a non-root user (e.g., UID 1001) and the host folder is owned by UID 1000, writes fail with `Permission denied`. Fix by aligning the container's `--user $(id -u):$(id -g)` in development or setting ownership on the mounted directory.

## Managing Volumes

```bash
docker volume ls
docker volume inspect pgdata
docker volume rm pgdata
```

### Warning on `docker volume prune`

`docker volume prune` removes every anonymous and named volume not currently attached to a running or stopped container. In newer Docker versions, `docker volume prune -a` deletes **all** unused named volumes as well. Always inspect with `docker volume ls -f dangling=true` before pruning.
