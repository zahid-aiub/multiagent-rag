# Spring Boot Service Handbook

How we build backend services with **Spring Boot 3.x** (Spring Framework 6, Jakarta EE namespaces, Java 17+ baseline; we run Java 21). Most guidance also applies to Spring Boot 4.

## Dependency Injection

### Stereotype annotations

Spring creates and wires beans found by component scanning, which starts from the package of the `@SpringBootApplication` class and covers its sub-packages.

| Annotation | Purpose |
|---|---|
| `@Component` | generic Spring-managed bean |
| `@Service` | business logic layer (semantic specialisation of `@Component`) |
| `@Repository` | persistence layer; also enables exception translation to `DataAccessException` |
| `@Controller` / `@RestController` | web layer; `@RestController` = `@Controller` + `@ResponseBody` |
| `@Configuration` | class declaring `@Bean` factory methods |

### Constructor injection

Always use constructor injection with `final` fields. If a class has a single constructor, `@Autowired` is not needed. Avoid field injection: it hides dependencies and makes testing harder.

```java
@Service
public class OrderService {
    private final OrderRepository orders;
    private final PaymentClient payments;

    public OrderService(OrderRepository orders, PaymentClient payments) {
        this.orders = orders;
        this.payments = payments;
    }
}
```

Beans are **singletons** by default (one instance per application context). Use `@Qualifier("name")` or `@Primary` when several beans match a type.

## Configuration and Profiles

### Externalised configuration

Configuration is read from `application.properties` or `application.yml`, environment variables and command-line arguments. Command-line arguments override environment variables, which override the files. Relaxed binding maps `SPRING_DATASOURCE_URL` to `spring.datasource.url`. Bind groups of settings to a type-safe record:

```java
@ConfigurationProperties(prefix = "billing")
public record BillingProperties(String currency, Duration timeout, int retries) {}
// enable with @ConfigurationPropertiesScan on the application class
```

### Profiles

Profile-specific files `application-{profile}.yml` override the base file. Activate profiles with `spring.profiles.active`:

```bash
java -jar app.jar --spring.profiles.active=prod
SPRING_PROFILES_ACTIVE=dev,local ./mvnw spring-boot:run
```

Beans can be limited to a profile with `@Profile("dev")`. The default profile is named `default`.

## Transactions

### How @Transactional works

`@Transactional` is implemented with an **AOP proxy**. Callers get the proxy; it opens a transaction, invokes the real method, then commits or rolls back.

Key semantics:

- **Default propagation is `REQUIRED`**: join an existing transaction or start a new one. `REQUIRES_NEW` suspends the current transaction and starts an independent one.
- **Rollback rules**: by default the transaction rolls back on **unchecked exceptions** (`RuntimeException` and `Error`) only. A **checked exception does not trigger rollback** unless configured: `@Transactional(rollbackFor = Exception.class)`.
- Default isolation is `Isolation.DEFAULT`, meaning the database's own default (READ COMMITTED on PostgreSQL).
- `@Transactional(readOnly = true)` is a hint that lets Hibernate skip dirty checking and lets the driver route to replicas.

### The self-invocation pitfall

Because the proxy wraps the bean from the outside, calling a `@Transactional` method **from another method of the same class** (`this.method()`) bypasses the proxy, so **no transaction is started**. The same applies to `@Async` and `@Cacheable`.

```java
@Service
public class ReportService {
    public void generateAll() {
        for (long id : ids) {
            generate(id);    // self-invocation: @Transactional is IGNORED
        }
    }

    @Transactional
    public void generate(long id) { /* ... */ }
}
```

Fix it by moving `generate` to a separate bean, or by injecting the bean into itself. Also note `@Transactional` on `private` methods has no effect with proxy-based AOP.

## Spring Data JPA

Declare an interface and Spring generates the implementation, including queries derived from method names:

```java
@Entity
@Table(name = "customers")
public class Customer {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;
    @Column(nullable = false, unique = true)
    private String email;
    @Version
    private long version;   // optimistic locking
}

public interface CustomerRepository extends JpaRepository<Customer, Long> {
    Optional<Customer> findByEmail(String email);
    List<Customer> findByCreatedAtAfterOrderByCreatedAtDesc(Instant since);

    @Query("select c from Customer c where lower(c.email) like lower(concat('%', :q, '%'))")
    Page<Customer> search(@Param("q") String q, Pageable pageable);
}
```

`@OneToMany` and `@ManyToMany` associations are **LAZY** by default; `@ManyToOne` and `@OneToOne` are **EAGER** by default, so mark them `fetch = FetchType.LAZY` explicitly. Set `spring.jpa.open-in-view=false` (it defaults to `true` and logs a warning) so lazy loading cannot leak into the web layer.

## Connecting to PostgreSQL

Add `org.postgresql:postgresql` (runtime) and `spring-boot-starter-data-jpa`. Configure the datasource in `application.yml`:

```yaml
spring:
  datasource:
    url: jdbc:postgresql://localhost:5432/orders
    username: orders_app
    password: ${DB_PASSWORD}
    hikari:
      maximum-pool-size: 10
      minimum-idle: 10
      connection-timeout: 30000
      max-lifetime: 1800000
  jpa:
    hibernate:
      ddl-auto: validate
    open-in-view: false
```

Never use `ddl-auto: update` or `create-drop` outside local development; manage schemas with Flyway (`spring-boot-starter-flyway` / `flyway-core` plus `flyway-database-postgresql`). Scripts live in `src/main/resources/db/migration`.

### HikariCP defaults

HikariCP is Spring Boot's default connection pool. Its defaults:

| Property (`spring.datasource.hikari.*`) | Default |
|---|---|
| `maximum-pool-size` | 10 |
| `minimum-idle` | same as maximum-pool-size |
| `connection-timeout` | 30000 ms (30 s) |
| `idle-timeout` | 600000 ms (10 min) |
| `max-lifetime` | 1800000 ms (30 min) |

When all connections are busy, a caller waits up to `connection-timeout` and then gets `SQLTransientConnectionException: Connection is not available, request timed out after 30000ms`. A bigger pool is rarely the fix; find the slow queries or long transactions first.

## Actuator and Health Checks

Add `spring-boot-starter-actuator`. Over HTTP only `/actuator/health` is exposed by default. Expose more explicitly:

```yaml
management:
  endpoints:
    web:
      exposure:
        include: health,info,metrics,prometheus
  endpoint:
    health:
      show-details: when-authorized
      probes:
        enabled: true
```

- `/actuator/health` returns `{"status":"UP"}` with HTTP 200, or HTTP **503** when `DOWN`.
- `/actuator/health/liveness` and `/actuator/health/readiness` are the Kubernetes probe groups (auto-enabled when running on Kubernetes).
- The `db` health indicator runs a validation query against the datasource.

## Building an Executable Jar

The Spring Boot Maven plugin repackages the application into an executable "fat" jar with all dependencies nested under `BOOT-INF/lib`:

```bash
./mvnw clean package            # produces target/<artifact>-<version>.jar
java -jar target/orders-1.0.0.jar
./gradlew bootJar                # Gradle equivalent, output in build/libs
./mvnw spring-boot:build-image   # OCI image with Cloud Native Buildpacks
```

For Docker images, extract layers for better caching with `java -Djarmode=tools -jar app.jar extract --layers --launcher` (Boot 3.3+). The default server port is **8080**, changed with `server.port`. Enable graceful shutdown with `server.shutdown=graceful` (the default in Boot 3.4+), which waits up to `spring.lifecycle.timeout-per-shutdown-phase` (30 s) for in-flight requests.
