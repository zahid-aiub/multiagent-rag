# Java Concurrency Handbook

This handbook describes how our team writes concurrent Java code on **Java 21 LTS** (and later, including Java 25 LTS). It covers platform threads, executors, `CompletableFuture`, virtual threads, locking, the Java Memory Model and concurrent collections.

## Threads and the Java Memory Model

### Platform threads

A platform thread (`java.lang.Thread`) is a thin wrapper around an operating-system thread. Each one reserves a native stack (1 MB by default on 64-bit Linux, configurable with `-Xss`), so creating tens of thousands of them is expensive. Never create raw threads in application code; use an `ExecutorService` instead.

```java
Thread t = Thread.ofPlatform().name("worker-", 0).start(() -> doWork());
t.join(); // wait for completion
```

### Happens-before

The Java Memory Model (JMM, JLS chapter 17) defines visibility in terms of the **happens-before** relation. If action A happens-before action B, then B sees all writes made by A. The most important rules:

- **Program order**: each action in a thread happens-before every later action in that same thread.
- **Monitor lock**: an unlock of a monitor happens-before every subsequent lock of the same monitor.
- **Volatile**: a write to a `volatile` field happens-before every subsequent read of that field.
- **Thread start**: `Thread.start()` happens-before any action in the started thread.
- **Thread join**: all actions in a thread happen-before another thread returns from `join()` on it.
- **Transitivity**: if A hb B and B hb C, then A hb C.

Without a happens-before edge, the JIT and CPU may reorder or cache writes, and another thread may never see them.

### volatile

`volatile` guarantees **visibility and ordering**, but **not atomicity**. `count++` on a volatile `int` is still a read-modify-write race. Use `volatile` for flags and safely published references:

```java
private volatile boolean running = true;

public void stop() { running = false; }

public void loop() {
    while (running) { processNextItem(); }
}
```

## Executors

### ExecutorService

`ExecutorService` decouples task submission from thread management. Common factory methods in `java.util.concurrent.Executors`:

| Factory | Behaviour |
|---|---|
| `newFixedThreadPool(n)` | `n` threads, unbounded `LinkedBlockingQueue` |
| `newCachedThreadPool()` | grows on demand, idle threads die after 60 seconds |
| `newSingleThreadExecutor()` | one thread, tasks run sequentially |
| `newScheduledThreadPool(n)` | delayed and periodic tasks |
| `newVirtualThreadPerTaskExecutor()` | a new virtual thread per task (Java 21+) |

Since Java 19, `ExecutorService` implements `AutoCloseable`; `close()` calls `shutdown()` and waits for submitted tasks to finish. Prefer try-with-resources:

```java
try (ExecutorService pool = Executors.newFixedThreadPool(8)) {
    Future<Integer> f = pool.submit(() -> compute());
    System.out.println(f.get(5, TimeUnit.SECONDS));
} // close() waits for all tasks
```

For CPU-bound work size the pool to `Runtime.getRuntime().availableProcessors()`. For production pools we construct `ThreadPoolExecutor` directly with a **bounded** queue and a rejection policy, because the unbounded queue of `newFixedThreadPool` can exhaust the heap under load.

### Shutting down correctly

`shutdown()` stops accepting new tasks and lets queued tasks run. `shutdownNow()` interrupts running tasks and returns the list of tasks that never started. Always follow with `awaitTermination(timeout, unit)`.

## CompletableFuture

`CompletableFuture` composes asynchronous steps without blocking. Methods without an `Executor` argument run on `ForkJoinPool.commonPool()`, whose parallelism defaults to `availableProcessors() - 1`. Always pass our own executor for blocking I/O.

```java
CompletableFuture<Order> order = CompletableFuture
    .supplyAsync(() -> userClient.fetch(id), ioPool)
    .thenCompose(user -> CompletableFuture.supplyAsync(() -> orderClient.latest(user), ioPool))
    .orTimeout(2, TimeUnit.SECONDS)
    .exceptionally(ex -> Order.empty());

CompletableFuture.allOf(f1, f2, f3).join(); // wait for all
```

- `thenApply` transforms a value (like `map`); `thenCompose` flattens a nested future (like `flatMap`).
- `thenCombine` merges two independent futures.
- `exceptionally` recovers from failure; `handle` sees both value and exception.
- `join()` throws unchecked `CompletionException`; `get()` throws checked `ExecutionException`.

## Virtual Threads (Java 21)

Virtual threads (JEP 444, final in Java 21) are lightweight threads scheduled by the JVM onto a small pool of carrier platform threads (a `ForkJoinPool` sized to the number of cores by default). When a virtual thread blocks on I/O, it unmounts from its carrier, so millions of virtual threads are feasible.

```java
try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
    IntStream.range(0, 10_000).forEach(i ->
        executor.submit(() -> {
            Thread.sleep(Duration.ofSeconds(1));
            return i;
        }));
} // all 10,000 tasks finish in roughly one second

Thread vt = Thread.ofVirtual().name("vt-1").start(task);
Thread.startVirtualThread(task);
```

### Rules for virtual threads

- **Do not pool them.** They are cheap; create one per task.
- Use them for **I/O-bound** work. They give no speed-up for CPU-bound computation.
- Limit concurrent access to scarce resources with a `Semaphore`, not with a small pool.
- Avoid huge `ThreadLocal` values; with a million threads, a million copies exist.

### Pinning

A virtual thread is **pinned** to its carrier when it blocks while it cannot unmount. In Java 21 this happens inside a `synchronized` block or method and during native calls. A pinned thread blocks the carrier, reducing throughput. Detect it with `-Djdk.tracePinnedThreads=full` (Java 21–23) or the JFR event `jdk.VirtualThreadPinned`. On Java 21 replace `synchronized` around blocking I/O with `ReentrantLock`. JEP 491 (Java 24) removed pinning for `synchronized`, so on Java 25 LTS this is mostly a native-call concern.

## Locking

### synchronized vs ReentrantLock

| Feature | `synchronized` | `ReentrantLock` |
|---|---|---|
| Reentrant | yes | yes |
| Release | automatic at block exit | must call `unlock()` in `finally` |
| Try with timeout | no | `tryLock(timeout, unit)` |
| Interruptible wait | no | `lockInterruptibly()` |
| Fairness option | no | `new ReentrantLock(true)` |
| Multiple conditions | one wait set | `newCondition()` many times |

```java
private final ReentrantLock lock = new ReentrantLock();

public void transfer() {
    lock.lock();
    try {
        // critical section
    } finally {
        lock.unlock();
    }
}
```

`ReadWriteLock` (`ReentrantReadWriteLock`) allows many readers or one writer. `StampedLock` adds optimistic reads but is **not** reentrant.

## Concurrent Collections and Atomics

### ConcurrentHashMap

`ConcurrentHashMap` allows fully concurrent reads and highly concurrent updates using CAS and per-bin locking (since Java 8 there are no segments). It does **not** allow `null` keys or values. Use atomic compound operations instead of check-then-act:

```java
ConcurrentHashMap<String, LongAdder> hits = new ConcurrentHashMap<>();
hits.computeIfAbsent(path, k -> new LongAdder()).increment();
counts.merge(word, 1, Integer::sum);
```

Its iterators are **weakly consistent**: they never throw `ConcurrentModificationException`.

### Atomic classes

`java.util.concurrent.atomic` provides lock-free variables built on compare-and-set: `AtomicInteger`, `AtomicLong`, `AtomicBoolean`, `AtomicReference`. Under heavy write contention prefer `LongAdder`, which spreads updates across cells and sums them on read.

```java
AtomicInteger counter = new AtomicInteger();
counter.incrementAndGet();
counter.updateAndGet(x -> Math.max(x, observed));
```

## Deadlock Avoidance

A deadlock requires four conditions: mutual exclusion, hold-and-wait, no preemption and circular wait. Break at least one:

1. **Lock ordering**: always acquire locks in a global order (e.g. by account id).
2. **Timeouts**: use `tryLock(100, TimeUnit.MILLISECONDS)` and back off.
3. **Minimise scope**: never call alien methods or perform I/O while holding a lock.
4. **Prefer higher-level tools**: concurrent collections, executors, immutable objects.

Diagnose a live deadlock with a thread dump: `jcmd <pid> Thread.print` or `jstack <pid>`; the output ends with a "Found one Java-level deadlock" section.
