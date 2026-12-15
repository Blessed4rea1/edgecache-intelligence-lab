// High-performance O(1) LRU cache + Zipf benchmark in C++17.
// Mirrors edgecache.policies.LRU so Python and native hit ratios can be
// cross-checked, and shows the speed-up of a native implementation.
//
// Build:  cmake -S cpp -B build && cmake --build build && ./build/lru_bench
#include <algorithm>
#include <cstdlib>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <list>
#include <random>
#include <unordered_map>
#include <vector>

template <typename K>
class LRUCache {
public:
    explicit LRUCache(std::size_t capacity) : cap_(capacity) { map_.reserve(capacity * 2); }

    // Returns true on hit; on miss the key is admitted (evicting the LRU key).
    bool access(const K& key) {
        auto it = map_.find(key);
        if (it != map_.end()) {
            order_.splice(order_.begin(), order_, it->second);
            return true;
        }
        if (order_.size() == cap_) {
            map_.erase(order_.back());
            order_.pop_back();
        }
        order_.push_front(key);
        map_[key] = order_.begin();
        return false;
    }
    std::size_t size() const { return order_.size(); }
    bool contains(const K& key) const { return map_.count(key) != 0; }

private:
    std::size_t cap_;
    std::list<K> order_;
    std::unordered_map<K, typename std::list<K>::iterator> map_;
};

static std::vector<std::uint32_t> zipf_trace(std::size_t n, std::uint32_t keyspace,
                                             double alpha, unsigned seed) {
    std::vector<double> w(keyspace);
    for (std::uint32_t i = 0; i < keyspace; ++i) w[i] = 1.0 / std::pow(i + 1.0, alpha);
    std::discrete_distribution<std::uint32_t> dist(w.begin(), w.end());
    std::mt19937 rng(seed);
    std::vector<std::uint32_t> t(n);
    for (auto& k : t) k = dist(rng);
    return t;
}

// CHECK stays active in Release builds (unlike assert, which NDEBUG removes).
#define CHECK(cond) do { if (!(cond)) { std::cerr << "self-test failed: " #cond "\n"; std::exit(1); } } while (0)

static void self_test() {
    LRUCache<char> c(2);
    CHECK(!c.access('a'));
    CHECK(!c.access('b'));
    CHECK(c.access('a'));
    CHECK(!c.access('c'));  // evicts b
    CHECK(c.contains('a') && c.contains('c') && !c.contains('b'));
    CHECK(c.size() == 2);
}

int main(int argc, char** argv) {
    self_test();
    std::size_t n = argc > 1 ? std::stoul(argv[1]) : 2000000;
    const std::uint32_t keyspace = 100000;
    auto trace = zipf_trace(n, keyspace, 1.0, 42);
    std::cout << "capacity,hit_ratio,Mops_per_sec\n";
    for (std::size_t cap : {1000u, 5000u, 20000u}) {
        LRUCache<std::uint32_t> cache(cap);
        std::size_t hits = 0;
        auto t0 = std::chrono::steady_clock::now();
        for (auto k : trace) hits += cache.access(k);
        double s = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        std::cout << cap << "," << static_cast<double>(hits) / n << "," << n / s / 1e6 << "\n";
    }
    return 0;
}
