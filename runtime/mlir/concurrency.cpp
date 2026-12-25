#include "mlir-c/IR.h"
#include "mlir-c/Pass.h"
#include "mlir/CAPI/Pass.h"
#include "mlir/IR/Operation.h"
#include "mlir/Pass/PassInstrumentation.h"
#include "llvm/Support/ThreadPool.h"
#include "llvm/Support/Threading.h"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <set>
#include <thread>

// Local, bounded pool per context. No global worker pool or shared IR.
extern "C" int vyx_mlir_parallel_setup(MlirContext context, void **storage, int has_passes, int requested) {
    *storage = nullptr;
    if (!has_passes) return 1;
    if (requested < 0 || requested > 64) return 0;
    unsigned jobs = requested ? unsigned(requested) : 2;
    if (!requested) if (const char *env = std::getenv("VYX_MLIR_JOBS")) {
        jobs = 0;
        for (const char *p = env; *p; ++p) {
            if (*p < '0' || *p > '9' || jobs > 64) { jobs = 0; break; }
            jobs = jobs * 10 + unsigned(*p - '0');
        }
        if (jobs == 0 || jobs > 64) {
            std::fputs("vyxc: VYX_MLIR_JOBS must be an integer from 1 to 64\n", stderr);
            return 0;
        }
    }
    auto strategy = llvm::hardware_concurrency(jobs);
    strategy.Limit = true;
    const unsigned actual = strategy.compute_thread_count();
    if (actual > 1) {
        auto *pool = new llvm::ThreadPool(strategy);
        mlirContextSetThreadPool(context, MlirLlvmThreadPool{pool});
        *storage = pool;
    }
    if (std::getenv("VYX_MLIR_TRACE"))
        std::fprintf(stderr, "vyx.mlir workers=%u requested=%u\n", actual, jobs);
    return 1;
}
extern "C" void vyx_mlir_parallel_destroy(MlirContext context, void *storage) {
    // MLIR requires the externally supplied pool to outlive its context.
    mlirContextDestroy(context);
    delete static_cast<llvm::ThreadPool *>(storage);
}
// Optional proof of actual function-pass concurrency. Normal builds and the
// timing-only trace path do not pay per-pass instrumentation overhead.
class FunctionWorkerTrace final : public mlir::PassInstrumentation {
    std::mutex lock;
    std::map<std::thread::id, unsigned> active;
    std::set<std::thread::id> seen;
    size_t peak = 0, count = 0;
    static bool isFunction(mlir::Operation *op) {
        auto name = op->getName().getStringRef();
        return name == "func.func" || name == "llvm.func";
    }
    void completed(mlir::Operation *op) {
        if (!isFunction(op)) return;
        std::lock_guard<std::mutex> guard(lock);
        auto current = active.find(std::this_thread::get_id());
        if (current != active.end() && --current->second == 0) active.erase(current);
    }
public:
    void runBeforePass(mlir::Pass *, mlir::Operation *op) override {
        if (!isFunction(op)) return;
        std::lock_guard<std::mutex> guard(lock);
        auto id = std::this_thread::get_id();
        ++active[id]; seen.insert(id); ++count;
        if (active.size() > peak) peak = active.size();
    }
    void runAfterPass(mlir::Pass *, mlir::Operation *op) override { completed(op); }
    void runAfterPassFailed(mlir::Pass *, mlir::Operation *op) override { completed(op); }
    void report() {
        std::lock_guard<std::mutex> guard(lock);
        std::fprintf(stderr, "vyx.mlir function_threads=%zu peak_function_threads=%zu function_passes=%zu\n", seen.size(), peak, count);
    }
};
extern "C" MlirLogicalResult vyx_mlir_parallel_run(MlirPassManager manager, MlirOperation operation) {
    const char *mode = std::getenv("VYX_MLIR_TRACE");
    FunctionWorkerTrace *workers = nullptr;
    if (mode && std::strcmp(mode, "workers") == 0) {
        auto trace = std::make_unique<FunctionWorkerTrace>();
        workers = trace.get();
        unwrap(manager)->addInstrumentation(std::move(trace));
    }
    const auto start = std::chrono::steady_clock::now();
    const auto result = mlirPassManagerRunOnOp(manager, operation);
    if (mode) {
        const double elapsed = std::chrono::duration<double, std::milli>(
            std::chrono::steady_clock::now() - start).count();
        std::fprintf(stderr, "vyx.mlir pass_ms=%.3f success=%d\n", elapsed,
                     mlirLogicalResultIsSuccess(result) ? 1 : 0);
    }
    if (workers) workers->report();
    return result;
}
