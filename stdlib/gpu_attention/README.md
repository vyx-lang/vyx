# std:gpu_attention — tiled online attention for NVIDIA GPU

该设备标准库使用 Vyx 原生 Warp、动态 shared memory、SM80+ PTX 7.0 的硬件 cp.async，支持 1/2/3-stage K/V 异步流水。无需 CUDA C++/第三方数学库。GPU Kernel ABI 用法：

    [dependencies]
    attn="std:gpu_attention"

    [targets.gpu]
    kind="nvptx"
    sources=["kernel.vyx"]
    deps=["attn"]
    kernels=["attention"]

    [platforms."nvptx64-nvidia-cuda"]
    cpu="sm_120"
    toolchain_args=["--cuda-feature=+ptx87"]
    ptxas="ptxas"

参考 [Vyx kernel 示例](../../tests/gpu_attention.vyx)。

flash_attention_f32(out,query,key,value,mask,batches,queries,keys,d,scale,causal,stages) 是设备函数。Q/输出按 [B,Q,D]、K/V 按 [B,K,D] 连续 f32 排布。mask 可传 null 表示无 mask 或传 [B,Q,K] 连续 u8，零值屏蔽、非零值允许。如 causal=true 则与左上对齐的 k<=q 因果约束相交。D 支持 1..128（非32对齐也可），K 可为0，尾部和全屏蔽行得到正确零值。D、数据容量和 batch/sequence 相乘不能溢出 usize；输入、scale 及计算中间量应为有限数；输出不得和任何输入重叠。

每个 CTA 恰好32个线程（一 Warp），grid 至少 B*Q 个 CTA，多余 CTA 安全退出。动态 shared memory launch 参数为：

    shared_bytes = 2 * 8 * D * stages * 4

每个 stage 有一个8×D K tile 和一个8×D V tile。stages=1..3，循环提交未来 tile 的真实 cp.async group，按剩余 group 数等待当前最旧的 tile；消费期间下一 stage 可在途，尾部使用 zero-fill。每条 query 的在线 softmax 通过分块最大值与归一化分母合并，保留每 lane 8 个当前 tile 分数及最多4个累积分量，不物化 Q×K 分数矩阵。FP32 向量积、在线归一化及输出。一个 CTA 只负责一个 query，此 FP32 路径不使用 Tensor Core，另有以下显式 FP16 TC 路径；两条路径均不覆盖 backward、dropout、GQA、块稀疏及 KV cache 分页。stage 数字须按实际硬件和 shape 实测调优，不预设越大越快。

[独立双精度参考和真机 oracle](../../tests/cuda/attention.c) 与 [回归入口](../../tests/gpu_attention.py) 验证 ragged D/K、多 batch、极值、causal/任意 mask、空 key、输出哨兵及三种流水级的数字一致性。默认不执行 GPU；传 --hardware sm_120 或 --hardware sm_80 须匹配实际 GPU 架构。


## 显式混合精度 Tensor Core forward

flash_attention_fp16_tc(out,query,key,value,mask,batches,queries,keys,d,scale,causal) 使用相同输入布局与掩码契约，但将 Q/K/V 及未归一化 tile 概率 P 转为 FP16 RN-even，QK 和 P×V 使用真实 mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32；在线最大值/归一化分母以及 numerator 保持 FP32。分母使用未量化的 FP32 P，避免意外重新定义归一化。该算子的输出明确不是 FP32 路径的同精度结果；用户需要高精度时使用 flash_attention_f32。

每个 CTA 恰好32线程（一个 Warp），每 CTA 负责16个 query。grid 至少 B*ceil(Q/16)，动态共享字节恒为 16*16*4 = 1024。每个 K tile 16个 key：两次16×8分片 MMA 计算16×16 QK 分数（沿 D 分片累加），Warp 的各4-lane 组在线处理两条 query 的 max/sum，原地复用同一16×16 shared tile 存放 P，再使用 P×V MMA 按 D 的8列分片累加海量输出。不存在外部 Q×K 中间矩阵，尾块采用 zero-padding/predication。Q/K/V 必须在 FP16 可表示的有限范围内，中间 FP32 计算不得溢出；D 支持1..128。该基准路径共享内存只使用1 KiB score/P scratch；也不等同完整 FlashAttention-2/3 的性能优化，仍不支持 backward、dropout、GQA 或分页 KV cache。

[Tensor Core attention oracle](../../tests/cuda/tensor_attention.c) 用独立的 double 数值参考及精确 FP16 round-to-nearest-even 建模 Q/K/V 与每 tile P 的量化；同时报告相对于未量化输入的数值损失，以区分数值取舍与 kernel 错误。

flash_attention_fp16_tc_staged 在相同接口末尾增加 stages:usize 参数，支持 1/2/3 阶段真实 K/V cp.async ring。grid 与 block 不变。动态共享字节为 2*16*D*stages*4，当 D<16 时另加1024。D>=16 时 QK 的两组 MMA 输出先保留在线程私有分片中，在整个 Warp 完成 QK 后将当前已消费的 K tile 原地复用为 score/P，并保留该 stage 的 V 直到 PV 完成。这样 D=128 三阶段恰好49152字节，不需要依赖 CUDA 超48KiB的动态共享 opt-in。stages 超出1..3或不合法 shape 时设备函数返回 false 且不写输出。直接 TC、staged TC 和 FP32 是独立公开路径；调优仍应依据实际 GPU、shape 及精度预算。