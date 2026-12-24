#pragma once

#include <algorithm>
#include <condition_variable>
#include <cstddef>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>
#include <utility>
#include <vector>

// Bounded native worker pool. Local submissions go to the emitting worker;
// idle workers steal the oldest available callback from another deque. Only
// callbacks which have not begun execution may move between worker threads.
class worker_pool : public std::enable_shared_from_this<worker_pool> {
    using job = std::function<void()>;
    std::mutex lock_;
    std::condition_variable changed_;
    std::condition_variable stopped_;
    std::vector<std::deque<job>> queues_;
    std::size_t started_ = 0, alive_ = 0, active_ = 0, pending_ = 0, next_ = 0;
    bool closed_ = false;
    inline static thread_local worker_pool* current_ = nullptr;
    inline static thread_local std::size_t index_ = 0;

    job take(std::size_t own) {
        auto& local = queues_[own];
        if (!local.empty()) {
            job result = std::move(local.back());
            local.pop_back();
            return result;
        }
        for (std::size_t offset = 1; offset < queues_.size(); ++offset) {
            auto& other = queues_[(own + offset) % queues_.size()];
            if (!other.empty()) {
                job result = std::move(other.front());
                other.pop_front();
                return result;
            }
        }
        return {};
    }

    void run(std::size_t own) noexcept {
        current_ = this;
        index_ = own;
        std::unique_lock<std::mutex> lock(lock_);
        for (;;) {
            changed_.wait(lock, [&] { return closed_ || pending_ != 0; });
            if (!pending_) { if (closed_) break; continue; }
            auto work = take(own);
            --pending_;
            ++active_;
            lock.unlock();
            // The callable may own the last external reference to a run;
            // destroy it outside the queue lock as well.
            work();
            work = {};
            lock.lock();
            --active_;
        }
        --alive_;
        stopped_.notify_all();
        current_ = nullptr;
    }

public:
    explicit worker_pool(std::size_t workers) : queues_(workers) {}
    bool on_worker() const noexcept { return current_ == this; }

    bool post(job work) {
        std::lock_guard guard(lock_);
        if (closed_) return false;
        const auto slot = on_worker() ? index_ : next_++ % queues_.size();
        queues_[slot].push_back(std::move(work));
        ++pending_;
        // Start native threads lazily. If creation fails after any worker
        // started, accepted work can still be drained by the existing pool.
        if (started_ < queues_.size() && pending_ + active_ > started_) {
            const auto own = started_;
            try {
                std::thread worker([self = shared_from_this(), own] { self->run(own); });
                ++started_;
                ++alive_;
                worker.detach();
            } catch (...) {
                if (!started_) {
                    queues_[slot].pop_back();
                    --pending_;
                    return false;
                }
            }
        }
        changed_.notify_one();
        return true;
    }

    void close() noexcept {
        std::lock_guard guard(lock_);
        closed_ = true;
        changed_.notify_all();
    }

    // The owning thread may request a draining close. Never invoke this
    // from one of this pool's workers.
    void wait_stopped() {
        std::unique_lock<std::mutex> lock(lock_);
        stopped_.wait(lock, [&] { return alive_ == 0; });
    }
};

inline int native_parallelism() noexcept {
    const auto count = std::thread::hardware_concurrency();
    return count ? static_cast<int>(std::min(count, static_cast<unsigned>(2147483647))) : 1;
}
