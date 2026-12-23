# Java Collections Framework Guide

This guide summarises how the Java Collections Framework is organised, how the most-used implementations work internally, and how we choose between them. Examples target Java 21.

## The Interface Hierarchy

### Core interfaces

- `Iterable<E>` is the root: anything usable in an enhanced `for` loop.
- `Collection<E>` extends `Iterable` and adds `size`, `add`, `remove`, `contains`.
- `List<E>`: ordered, index-based, allows duplicates.
- `Set<E>`: no duplicate elements (as defined by `equals`).
- `Queue<E>` / `Deque<E>`: FIFO / double-ended processing.
- `Map<K,V>`: key-value pairs. **`Map` does not extend `Collection`.**

Java 21 added **sequenced collections** (JEP 431): `SequencedCollection`, `SequencedSet` and `SequencedMap` with `getFirst()`, `getLast()`, `addFirst()`, `addLast()` and `reversed()`. `List`, `Deque`, `LinkedHashSet`, `LinkedHashMap` and `TreeMap` implement them.

```java
List<String> names = new ArrayList<>(List.of("a", "b", "c"));
String last = names.getLast();          // "c" (Java 21)
List<String> rev = names.reversed();    // view: [c, b, a]
```

## Lists

### ArrayList vs LinkedList

`ArrayList` is backed by a resizable array. Its default capacity is 10 (allocated lazily on the first add) and it grows by 50% (`newCapacity = old + old >> 1`). `LinkedList` is a doubly linked list that also implements `Deque`.

| Operation | ArrayList | LinkedList |
|---|---|---|
| `get(i)` | O(1) | O(n) |
| `add(e)` at end | amortised O(1) | O(1) |
| `add(0, e)` at front | O(n) | O(1) |
| `remove(i)` in middle | O(n) | O(n) to find, O(1) to unlink |
| `contains(e)` | O(n) | O(n) |
| Memory per element | reference only | node with 2 extra pointers |

In practice `ArrayList` wins almost every benchmark because of CPU cache locality. **Our rule: use `ArrayList` for lists and `ArrayDeque` for queues/stacks; do not use `LinkedList`.**

## HashMap Internals

### Buckets, capacity and load factor

`HashMap` stores entries in an array of buckets ("table").

- **Default initial capacity: 16** buckets. The capacity is always a power of two.
- **Default load factor: 0.75**. The map resizes (doubles) when `size > capacity * loadFactor`, i.e. after the 13th entry with defaults (threshold 12).
- The bucket index is `(n - 1) & hash`, where `hash = h ^ (h >>> 16)` spreads the high bits of `hashCode()`.

### Treeification

Collisions are stored as a linked list in the bucket. Since Java 8, when one bucket's list reaches **TREEIFY_THRESHOLD = 8** entries *and* the table has at least **MIN_TREEIFY_CAPACITY = 64** buckets, the list is converted into a red-black tree, making worst-case lookup O(log n) instead of O(n). If the table is smaller than 64, the map resizes instead. A tree shrinks back to a list when it drops to **UNTREEIFY_THRESHOLD = 6**.

`HashMap` permits one `null` key and any number of `null` values. It is **not thread-safe**; use `ConcurrentHashMap` for shared mutable maps.

```java
// Pre-size to avoid rehashing when the expected size is known (Java 19+)
Map<String, User> byId = HashMap.newHashMap(10_000);
```

## The equals/hashCode Contract

Every object placed in a hash-based collection must obey the contract from `Object`:

1. If `a.equals(b)` is true, then `a.hashCode() == b.hashCode()` **must** be true.
2. Equal hash codes do **not** imply equality (collisions are allowed).
3. `equals` must be reflexive, symmetric, transitive, consistent, and `x.equals(null)` must return false.
4. `hashCode` must return the same value while the fields used by `equals` are unchanged.

Overriding `equals` without `hashCode` breaks `HashMap` and `HashSet`: two equal objects land in different buckets. Never mutate a field used by `hashCode` while the object is a key in a map. Records generate a correct `equals`/`hashCode` automatically:

```java
public record Point(int x, int y) {}   // equals, hashCode, toString generated

public final class Money {
    private final long cents; private final String currency;
    @Override public boolean equals(Object o) {
        return o instanceof Money m && cents == m.cents && currency.equals(m.currency);
    }
    @Override public int hashCode() { return Objects.hash(cents, currency); }
}
```

## Sorted Collections

### TreeMap and TreeSet

`TreeMap` is a red-black tree: `get`, `put`, `remove` and `containsKey` are **O(log n)**. Keys are ordered by natural ordering (`Comparable`) or a supplied `Comparator`. It does not allow `null` keys with natural ordering. As a `NavigableMap` it offers range queries:

```java
TreeMap<Integer, String> grades = new TreeMap<>(Map.of(50, "E", 60, "D", 70, "C", 80, "B", 90, "A"));
grades.floorEntry(77).getValue();   // "C"
grades.headMap(70);                 // keys < 70
grades.ceilingKey(81);              // 90
```

`TreeSet` is backed by a `TreeMap`. `LinkedHashMap` keeps insertion order (or access order with `new LinkedHashMap<>(16, 0.75f, true)`, the basis of an LRU cache via `removeEldestEntry`).

## Immutable Collections

`List.of`, `Set.of` and `Map.of` (Java 9) create **unmodifiable** collections:

- Any mutator (`add`, `put`, `remove`) throws `UnsupportedOperationException`.
- They **reject `null`** elements, keys and values with `NullPointerException`.
- `Set.of` and `Map.of` throw `IllegalArgumentException` on duplicate elements/keys.
- `Map.of` accepts up to 10 key-value pairs; use `Map.ofEntries(...)` for more.
- `List.copyOf(coll)` creates an unmodifiable copy; `Stream.toList()` (Java 16) also returns an unmodifiable list.

`Collections.unmodifiableList(list)` is only a **view**: changes to the backing list remain visible through it.

## Fail-Fast Iterators

Iterators of `ArrayList`, `HashMap` and other non-concurrent collections are **fail-fast**: they track a `modCount` and throw `ConcurrentModificationException` if the collection is structurally modified during iteration by anything other than the iterator itself. This is best-effort detection, not a thread-safety guarantee.

```java
// WRONG: throws ConcurrentModificationException
for (String s : list) { if (s.isBlank()) list.remove(s); }

// RIGHT
list.removeIf(String::isBlank);
```

Concurrent collections (`ConcurrentHashMap`, `CopyOnWriteArrayList`) have weakly consistent or snapshot iterators that never throw this exception.

## Choosing a Collection

| Need | Use |
|---|---|
| Indexed list | `ArrayList` |
| Stack or FIFO queue | `ArrayDeque` |
| Priority ordering | `PriorityQueue` (binary heap, O(log n) offer/poll) |
| Fast key lookup | `HashMap` |
| Keys in insertion order | `LinkedHashMap` |
| Sorted keys / range queries | `TreeMap` |
| Unique elements | `HashSet` |
| Enum keys | `EnumMap` / `EnumSet` (bit-vector, very fast) |
| Shared between threads | `ConcurrentHashMap`, `CopyOnWriteArrayList`, `LinkedBlockingQueue` |
| Constant data | `List.of`, `Set.of`, `Map.of` |

Declare variables by interface (`List<String> xs = new ArrayList<>()`) so the implementation can change without touching callers.
