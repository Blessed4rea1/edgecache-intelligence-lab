// Native core for EdgeCache, exposed to Python with pybind11.
//
//   simulate(policy, keys, capacity) -> hits      policy in {"lru", "fifo", "sieve"}
//   stack_distances(keys) -> int64[n]              LRU stack distances, -1 = cold miss
//   shards_mask(keys, threshold, modulus) -> bool[n]
//
// Keys are uint64. Data structures are index-based (no per-node heap
// allocation) and the hash map is pre-reserved, so the hot loops stay
// cache-friendly. Results are bit-for-bit identical to the Python reference
// implementations, which the test suite checks.
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <cstdint>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

namespace py = pybind11;
using u64 = std::uint64_t;
using i64 = std::int64_t;
static constexpr std::int32_t NIL = -1;

static inline u64 splitmix64(u64 x) {
    x += 0x9E3779B97F4A7C15ULL;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

// Doubly linked list over a slot pool: slot i stores key[i], prev[i], next[i].
struct SlotList {
    std::vector<u64> key;
    std::vector<std::int32_t> prev, next;
    std::vector<std::uint8_t> visited;
    std::int32_t head = NIL, tail = NIL;  // head = newest, tail = oldest
    explicit SlotList(std::size_t cap) : key(cap), prev(cap, NIL), next(cap, NIL), visited(cap, 0) {}

    void push_head(std::int32_t i) {
        prev[i] = NIL;          // prev points to the newer neighbour
        next[i] = head;         // next points to the older neighbour
        if (head != NIL) prev[head] = i;
        head = i;
        if (tail == NIL) tail = i;
    }
    void unlink(std::int32_t i) {
        if (prev[i] != NIL) next[prev[i]] = next[i]; else head = next[i];
        if (next[i] != NIL) prev[next[i]] = prev[i]; else tail = prev[i];
        prev[i] = next[i] = NIL;
    }
};

static i64 simulate_list(const u64* k, std::size_t n, std::size_t cap, int mode) {
    // mode 0 = LRU, 1 = FIFO, 2 = SIEVE
    if (cap == 0) throw std::invalid_argument("capacity must be positive");
    std::unordered_map<u64, std::int32_t> where;
    where.reserve(cap * 2);
    SlotList L(cap);
    std::size_t used = 0;
    std::int32_t hand = NIL;
    i64 hits = 0;
    for (std::size_t t = 0; t < n; ++t) {
        auto it = where.find(k[t]);
        if (it != where.end()) {
            ++hits;
            if (mode == 0) { L.unlink(it->second); L.push_head(it->second); }
            else if (mode == 2) L.visited[it->second] = 1;
            continue;
        }
        std::int32_t slot;
        if (used < cap) {
            slot = static_cast<std::int32_t>(used++);
        } else {
            if (mode == 2) {
                std::int32_t o = hand != NIL ? hand : L.tail;
                while (L.visited[o]) {
                    L.visited[o] = 0;
                    o = L.prev[o] != NIL ? L.prev[o] : L.tail;  // move toward newer, wrap to oldest
                }
                hand = L.prev[o];
                slot = o;
            } else {
                slot = L.tail;
            }
            where.erase(L.key[slot]);
            L.unlink(slot);
        }
        L.key[slot] = k[t];
        L.visited[slot] = 0;
        L.push_head(slot);
        where.emplace(k[t], slot);
    }
    return hits;
}

static i64 simulate(const std::string& policy, py::array_t<u64, py::array::c_style | py::array::forcecast> keys,
                    std::size_t capacity) {
    auto b = keys.request();
    const u64* k = static_cast<const u64*>(b.ptr);
    std::size_t n = static_cast<std::size_t>(b.size);
    int mode;
    if (policy == "lru") mode = 0;
    else if (policy == "fifo") mode = 1;
    else if (policy == "sieve") mode = 2;
    else throw std::invalid_argument("native policies: lru, fifo, sieve");
    py::gil_scoped_release release;
    return simulate_list(k, n, capacity, mode);
}

static py::array_t<i64> stack_distances(py::array_t<u64, py::array::c_style | py::array::forcecast> keys) {
    auto b = keys.request();
    const u64* k = static_cast<const u64*>(b.ptr);
    const std::size_t n = static_cast<std::size_t>(b.size);
    py::array_t<i64> out(static_cast<py::ssize_t>(n));
    i64* o = static_cast<i64*>(out.request().ptr);
    {
        py::gil_scoped_release release;
        std::vector<std::int32_t> bit(n + 1, 0);
        auto add = [&](std::size_t i, int v) { for (++i; i <= n; i += i & (~i + 1)) bit[i] += v; };
        auto prefix = [&](std::size_t i) { i64 s = 0; for (++i; i > 0; i -= i & (~i + 1)) s += bit[i]; return s; };
        std::unordered_map<u64, std::size_t> last;
        last.reserve(n / 2 + 16);
        for (std::size_t i = 0; i < n; ++i) {
            auto it = last.find(k[i]);
            if (it == last.end()) {
                o[i] = -1;
                last.emplace(k[i], i);
            } else {
                const std::size_t p = it->second;
                o[i] = (i ? prefix(i - 1) : 0) - prefix(p) + 1;
                add(p, -1);
                it->second = i;
            }
            add(i, 1);
        }
    }
    return out;
}

static py::array_t<bool> shards_mask(py::array_t<u64, py::array::c_style | py::array::forcecast> keys,
                                     u64 threshold, u64 modulus) {
    auto b = keys.request();
    const u64* k = static_cast<const u64*>(b.ptr);
    py::array_t<bool> out(b.size);
    bool* o = static_cast<bool*>(out.request().ptr);
    for (py::ssize_t i = 0; i < b.size; ++i) o[i] = (splitmix64(k[i]) % modulus) < threshold;
    return out;
}

PYBIND11_MODULE(_native, m) {
    m.doc() = "EdgeCache native core (C++17)";
    m.def("simulate", &simulate, py::arg("policy"), py::arg("keys"), py::arg("capacity"),
          "Replay keys through a cache; returns the number of hits.");
    m.def("stack_distances", &stack_distances, py::arg("keys"),
          "LRU stack distance per access (-1 for cold misses).");
    m.def("shards_mask", &shards_mask, py::arg("keys"), py::arg("threshold"), py::arg("modulus"),
          "SHARDS spatial sampling mask using splitmix64.");
    m.def("splitmix64", &splitmix64);
}
