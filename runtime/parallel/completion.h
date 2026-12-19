#pragma once

#include "parallel.h"
#include <mutex>

// One owner registers one completion notification. Serialize registration,
// cancellation and publication, including the already-completed case.
class completion_signal {
    std::mutex lock_;
    vyx_parallel_notify notify_ = nullptr;
    void* context_ = nullptr;
    bool done_ = false;
public:
    void subscribe(vyx_parallel_notify notify, void* context) {
        std::lock_guard guard(lock_);
        if (done_) notify(context);
        else { notify_ = notify; context_ = context; }
    }
    template<class Publish>
    void finish(Publish publish) {
        std::lock_guard guard(lock_);
        done_ = true;
        if (notify_) notify_(context_);
        // A native join also permits the owner to free context_.
        publish();
    }
    template<class Cancel>
    bool cancel(Cancel request) {
        std::lock_guard guard(lock_);
        return !done_ && request();
    }
};
