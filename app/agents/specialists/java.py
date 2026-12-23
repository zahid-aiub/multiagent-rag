from app.agents.base import AgentSpec

SPEC = AgentSpec(
    name="java",
    display_name="Java Agent",
    description=(
        "Core Java language and APIs, the JVM (memory, garbage collection, tuning, "
        "troubleshooting), concurrency (threads, executors, CompletableFuture, virtual threads), "
        "collections, build tools, and the Spring / Spring Boot ecosystem (DI, Spring Data JPA, "
        "transactions, configuration)."
    ),
    expertise=(
        "You are a senior Java engineer: expert in modern Java (21+), the JVM, concurrency, "
        "the collections framework, and Spring Boot."
    ),
    keywords=(
        "java", "jvm", "jdk", "jre", "spring", "spring boot", "springboot", "hibernate", "jpa",
        "maven", "gradle", "thread", "executor", "completablefuture", "virtual thread",
        "synchronized", "hashmap", "arraylist", "collection", "stream api", "lambda",
        "garbage collect", "gc", "heap", "metaspace", "record", "sealed", "optional",
        "bean", "@transactional", "autowired", "classpath", "jar", "kotlin",
    ),
    examples=(
        "How do virtual threads differ from platform threads?",
        "Why is my @Transactional method not rolling back?",
        "What is the default load factor of HashMap?",
    ),
)
