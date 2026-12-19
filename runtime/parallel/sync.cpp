#include "sync.h"
#include "completion.h"

#include <oneapi/tbb/info.h>
#include <oneapi/tbb/mutex.h>
#include <oneapi/tbb/rw_mutex.h>
#include <oneapi/tbb/task_arena.h>

#include <atomic>
#include <condition_variable>
#include <cstddef>
#include <cstdlib>
#include <future>
#include <limits>
#include <memory>
#include <mutex>
#include <thread>
#include <utility>

namespace {
using mutex_type = oneapi::tbb::mutex;
using rw_type = oneapi::tbb::rw_mutex;
using condition_type = std::condition_variable_any;
using atomic_type = std::atomic<uint64_t>;

struct reference_counts {
    std::atomic<std::size_t> strong{1};
    // The strong group contributes one weak reference of its own.
    std::atomic<std::size_t> weak{1};
};

constexpr auto reference_limit = std::numeric_limits<std::size_t>::max() / 2;

void retain_reference(std::atomic<std::size_t>& count) {
    if (count.fetch_add(1, std::memory_order_relaxed) >= reference_limit) std::abort();
}

struct work_state {
    vyx_sync_entry entry;
    void* context;
    std::atomic<bool> started{false};
    std::promise<int32_t> completion;
    completion_signal signal;
    std::shared_future<int32_t> result{completion.get_future()};

    work_state(vyx_sync_entry callback, void* data) : entry(callback), context(data) {}

    void run() noexcept {
        if (started.exchange(true)) return;
        int32_t status = 0;
        try { entry(context); }
        catch (...) { status = VYX_PARALLEL_RUNTIME_ERROR; }
        signal.finish([&] { completion.set_value(status); });
    }

    void cancel_start() {
        if (started.exchange(true)) result.wait();
    }
};

using pool_handle = std::shared_ptr<oneapi::tbb::task_arena>;

struct join_handle {
    std::shared_ptr<work_state> work;
    pool_handle pool;
    std::thread thread;

    join_handle(vyx_sync_entry entry, void* context) : work(std::make_shared<work_state>(entry, context)) {}

    int32_t join() {
        if (thread.joinable()) thread.join();
        // Nested waits can claim work inline. Wait on an active job without
        // taking an additional slot in its arena.
        if (pool && !work->started.load()) {
            try { pool->execute([this] { work->run(); }); }
            catch (...) { /* The enqueued callback can still finish the job. */ }
        }
        return work->result.get();
    }
};

template<class T, class... Args>
void* make_handle(Args&&... args) noexcept {
    try { return new T(std::forward<Args>(args)...); }
    catch (...) { return nullptr; }
}
}

void* vyx_sync_require_handle(void* handle) {
    if (!handle) std::abort();
    return handle;
}

int32_t vyx_sync_parallelism() { return oneapi::tbb::info::default_concurrency(); }
void vyx_sync_yield() { std::this_thread::yield(); }

void* vyx_sync_spawn(vyx_sync_entry entry, void* context) try {
    auto handle = std::make_unique<join_handle>(entry, context);
    handle->thread = std::thread([work = handle->work] {
        try {
            oneapi::tbb::task_arena arena(1, 1);
            arena.execute([&] { work->run(); });
        } catch (...) {
            if (!work->started.exchange(true))
                work->signal.finish([&] { work->completion.set_value(VYX_PARALLEL_RUNTIME_ERROR); });
        }
    });
    return handle.release();
} catch (...) { return nullptr; }

void* vyx_sync_pool_new(int32_t workers) try {
    if (workers < 1) return nullptr;
    auto arena = std::make_shared<oneapi::tbb::task_arena>(workers, 0);
    arena->initialize();
    return new pool_handle(std::move(arena));
} catch (...) { return nullptr; }

void vyx_sync_pool_release(void* handle) { delete static_cast<pool_handle*>(handle); }

int32_t vyx_sync_enqueue(void* pool, vyx_sync_entry entry, void* context) try {
    auto arena = *static_cast<pool_handle*>(pool);
    arena->enqueue([arena, entry, context] { entry(context); });
    return 0;
} catch (...) { return VYX_PARALLEL_RUNTIME_ERROR; }

void* vyx_sync_submit(void* pool, vyx_sync_entry entry, void* context) try {
    auto handle = std::make_unique<join_handle>(entry, context);
    handle->pool = *static_cast<pool_handle*>(pool);
    try {
        handle->pool->enqueue([work = std::weak_ptr<work_state>(handle->work)] {
            if (auto queued = work.lock()) queued->run();
        });
    } catch (...) {
        handle->work->cancel_start();
        return nullptr;
    }
    return handle.release();
} catch (...) { return nullptr; }

int32_t vyx_sync_join(void* handle) try {
    return static_cast<join_handle*>(handle)->join();
} catch (...) { std::abort(); }

void vyx_sync_on_finish(void* handle, vyx_parallel_notify notify, void* context) {
    static_cast<join_handle*>(handle)->work->signal.subscribe(notify, context);
}

void vyx_sync_join_release(void* handle) {
    std::unique_ptr<join_handle> owner(static_cast<join_handle*>(handle));
    vyx_sync_join(owner.get());
}

void* vyx_sync_ref_new() { return make_handle<reference_counts>(); }

void vyx_sync_ref_retain(void* handle) {
    retain_reference(static_cast<reference_counts*>(handle)->strong);
}

int32_t vyx_sync_ref_try_retain(void* handle) {
    auto& strong = static_cast<reference_counts*>(handle)->strong;
    auto current = strong.load(std::memory_order_relaxed);
    while (current != 0) {
        if (current >= reference_limit) std::abort();
        if (strong.compare_exchange_weak(current, current + 1, std::memory_order_acquire,
                                         std::memory_order_relaxed)) return 1;
    }
    return 0;
}

void vyx_sync_ref_weak_retain(void* handle) {
    retain_reference(static_cast<reference_counts*>(handle)->weak);
}

void vyx_sync_ref_weak_release(void* handle) {
    auto* counts = static_cast<reference_counts*>(handle);
    if (counts->weak.fetch_sub(1, std::memory_order_acq_rel) == 1) delete counts;
}

int32_t vyx_sync_ref_release(void* handle) {
    auto* counts = static_cast<reference_counts*>(handle);
    if (counts->strong.fetch_sub(1, std::memory_order_acq_rel) != 1) return 0;
    // The caller destroys its Vyx payload. It only needs the separate data allocation.
    vyx_sync_ref_weak_release(handle);
    return 1;
}

void* vyx_sync_mutex_new() { return make_handle<mutex_type>(); }
void vyx_sync_mutex_delete(void* mutex) { delete static_cast<mutex_type*>(mutex); }
void vyx_sync_mutex_lock(void* mutex) { static_cast<mutex_type*>(mutex)->lock(); }
int32_t vyx_sync_mutex_try_lock(void* mutex) { return static_cast<mutex_type*>(mutex)->try_lock(); }
void vyx_sync_mutex_unlock(void* mutex) { static_cast<mutex_type*>(mutex)->unlock(); }

void* vyx_sync_rw_new() { return make_handle<rw_type>(); }
void vyx_sync_rw_delete(void* mutex) { delete static_cast<rw_type*>(mutex); }
void vyx_sync_rw_read(void* mutex) { static_cast<rw_type*>(mutex)->lock_shared(); }
void vyx_sync_rw_write(void* mutex) { static_cast<rw_type*>(mutex)->lock(); }
int32_t vyx_sync_rw_try_read(void* mutex) { return static_cast<rw_type*>(mutex)->try_lock_shared(); }
int32_t vyx_sync_rw_try_write(void* mutex) { return static_cast<rw_type*>(mutex)->try_lock(); }
void vyx_sync_rw_read_unlock(void* mutex) { static_cast<rw_type*>(mutex)->unlock_shared(); }
void vyx_sync_rw_write_unlock(void* mutex) { static_cast<rw_type*>(mutex)->unlock(); }

void* vyx_sync_condition_new() { return make_handle<condition_type>(); }
void vyx_sync_condition_delete(void* handle) { delete static_cast<condition_type*>(handle); }
void vyx_sync_condition_wait(void* handle, void* locked_mutex) try {
    std::unique_lock<mutex_type> lock(*static_cast<mutex_type*>(locked_mutex), std::adopt_lock);
    static_cast<condition_type*>(handle)->wait(lock);
    lock.release();
} catch (...) { std::abort(); }
void vyx_sync_condition_one(void* handle) { static_cast<condition_type*>(handle)->notify_one(); }
void vyx_sync_condition_all(void* handle) { static_cast<condition_type*>(handle)->notify_all(); }

void* vyx_sync_atomic_new(uint64_t value) { return make_handle<atomic_type>(value); }
void vyx_sync_atomic_delete(void* handle) { delete static_cast<atomic_type*>(handle); }
uint64_t vyx_sync_atomic_load(void* handle) { return static_cast<atomic_type*>(handle)->load(); }
void vyx_sync_atomic_store(void* handle, uint64_t value) { static_cast<atomic_type*>(handle)->store(value); }
uint64_t vyx_sync_atomic_exchange(void* handle, uint64_t value) { return static_cast<atomic_type*>(handle)->exchange(value); }
int32_t vyx_sync_atomic_compare(void* handle, uint64_t* expected, uint64_t value) {
    return static_cast<atomic_type*>(handle)->compare_exchange_strong(*expected, value);
}
uint64_t vyx_sync_atomic_add(void* handle, uint64_t delta) { return static_cast<atomic_type*>(handle)->fetch_add(delta); }
