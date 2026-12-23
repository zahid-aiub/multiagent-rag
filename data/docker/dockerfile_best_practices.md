# Dockerfile Best Practices

## Layer Caching Order

Docker builds images layer by layer and reuses cached layers when inputs have not changed. Order instructions from least frequently changing to most frequently changing so dependency downloads are cached across source-code edits.

1. Base image (`FROM`)
2. OS packages and runtime tools
3. Build descriptors (`pom.xml`, `build.gradle`, `package-lock.json`, `pyproject.toml`)
4. Dependency download step
5. Application source copy (`COPY src ./src`)
6. Compilation and packaging

## Multi-Stage Builds

Multi-stage builds separate build-time toolchains (JDK, Maven, compilers) from the minimal runtime image. This shrinks image size, reduces attack surface, and keeps build secrets out of the final image.

### Complete Multi-Stage Dockerfile for a Spring Boot Maven App

```dockerfile
# Stage 1: Build with JDK 21 and Maven
FROM maven:3.9.9-eclipse-temurin-21 AS builder
WORKDIR /workspace

# Cache dependencies first
COPY pom.xml .
RUN mvn -B -q dependency:go-offline

# Build the executable JAR
COPY src ./src
RUN mvn -B -DskipTests package

# Stage 2: Minimal JRE 21 runtime
FROM eclipse-temurin:21-jre-alpine AS runtime
WORKDIR /app

# Create a dedicated non-root user and group
RUN addgroup -S appgroup && adduser -S appuser -G appgroup

COPY --from=builder /workspace/target/*.jar app.jar
RUN chown appuser:appgroup app.jar

USER appuser
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD wget -qO- http://localhost:8080/actuator/health || exit 1

# Use exec form so Java receives SIGTERM directly as PID 1
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=75.0", "-jar", "/app/app.jar"]
```

## Using `.dockerignore`

Always maintain a `.dockerignore` file next to the Dockerfile to keep the build context small and prevent leaking secrets or local artifacts:

```text
.git
.env
target/
build/
.idea/
*.log
```

## Non-Root Users

Containers run as `root` (UID 0) by default. Always create and switch to an unprivileged user via `USER appuser` (or numeric UID such as `USER 1001:1001` for Kubernetes `runAsNonRoot` validation) before the `ENTRYPOINT` or `CMD`.

## ENTRYPOINT Exec Form vs Shell Form

- **Exec form (recommended):** `ENTRYPOINT ["java", "-jar", "/app/app.jar"]` starts the process directly as PID 1 without spawning `/bin/sh -c`. Signals like `SIGTERM` during `docker stop` reach the JVM immediately for graceful shutdown.
- **Shell form (avoid):** `ENTRYPOINT java -jar /app/app.jar` runs `/bin/sh -c`, which does not forward `SIGTERM` to child processes. Docker waits 10 seconds and then sends `SIGKILL` (exit code 137).

## Pinning Image Tags and Digests

Avoid mutable tags like `:latest`. Pin an explicit minor/patch tag (e.g., `eclipse-temurin:21.0.5_11-jre-alpine`) or an immutable SHA-256 digest (`eclipse-temurin:21-jre-alpine@sha256:...`) for reproducible builds.

## Image Size Reduction

- Prefer `-jre` over `-jdk` in the final stage.
- Use slim or Alpine variants (`-jammy`, `-alpine`) or distroless images (`gcr.io/distroless/java21-debian12`).
- Combine `apt-get update && apt-get install -y --no-install-recommends ... && rm -rf /var/lib/apt/lists/*` into a single `RUN` layer.
- Avoid `ADD` for local files when `COPY` suffices; `ADD` implicitly extracts tarballs and fetches remote URLs.
