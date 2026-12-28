"""Real LSP completion for standard math operators and dtype-specific MMA."""
import argparse
import os
from pathlib import Path
import tempfile
from lsp import Client
from lsp_autoimport import position

ROOT=Path(__file__).resolve().parents[1]
BASE="""module math_completion;
use std.math;
fn main()->i32 {
    let a=Matrix<f32,17,35>::zeros();
    let packed=Matrix<u8,17,35>::zeros();
    let wide=Matrix<f64,17,35>::zeros();
    let v=Vector<f32,37>::zeros();
    return 0;
}
"""
MANIFEST='''[project]
name="math_completion"
default="app"
[dependencies]
math="std:math"
[targets.app]
kind="exe"
sources=["main.vyx"]
deps=["math"]
'''


def verify(compiler,root,env):
    file=root/"main.vyx";file.write_text(BASE,encoding="utf-8");(root/"Vyx.toml").write_text(MANIFEST,encoding="utf-8")
    uri=file.as_uri();version=1;counter=0;client=Client(str(compiler),root,env)
    def request(method,params=None):
        nonlocal counter
        counter+=1;return client.request(counter,method,params)
    def complete(receiver,prefix=""):
        nonlocal version
        expr=receiver+"."+prefix
        source=BASE.replace("    return 0;","    "+expr+";\n    return 0;")
        version+=1;client.notify("textDocument/didChange",{"textDocument":{"uri":uri,"version":version},"contentChanges":[{"text":source}]})
        client.diagnostics(uri,version)
        reply=request("textDocument/completion",{"textDocument":{"uri":uri},"position":position(source,expr),
             "context":{"triggerKind":1 if prefix else 2,**({} if prefix else {"triggerCharacter":"."})}})
        items=reply["result"];items=items["items"] if isinstance(items,dict) else items
        return {item["label"]:item for item in items}
    try:
        request("initialize",{"rootUri":root.as_uri(),"capabilities":{"textDocument":{"completion":{"completionItem":{"snippetSupport":True,"labelDetailsSupport":True}}}}})
        client.notify("initialized",{});client.notify("textDocument/didOpen",{"textDocument":{"uri":uri,"languageId":"vyx","version":version,"text":BASE}})
        assert client.diagnostics(uri,version)==[]
        items=complete("a")
        wanted={"matmul","matmul_add","matvec","dot_last","sum_last","min_last","max_last","mean_last","norm_last","normalize",
                "abs","sqrt","sigmoid","silu","gelu_tanh","sin","cos","exp","log","pow","sin_into","exp_into","add_into","transpose_into","softmax_warp_into",
                "layer_norm_warp_into","rms_norm_warp_into","mma_tf32_into","mma_fp16_into","mma_bf16_into","mma_fp8_e4m3_into"}
        assert wanted<=set(items),(wanted-set(items),items)
        assert "mma_fp8_e4m3_packed_into" not in items,items
        partial=complete("a","mma_fp16")
        assert "mma_fp16_into" in partial,partial
        item=partial["mma_fp16_into"];assert "35" in item["detail"] and "17" in item["detail"] and "acc" in item["detail"],item
        assert "acc" in item["insertText"] and "out" in item["insertText"],item
        packed=complete("packed","mma_")
        assert {"mma_fp8_e4m3_packed_into","mma_fp8_e5m2_packed_into","mma_fp8_e4m3_e5m2_packed_into","mma_fp8_e5m2_e4m3_packed_into"}<=set(packed),packed
        assert not any(k in packed for k in ("mma_fp16_into","mma_tf32_into")),packed
        wide=complete("wide");assert "matmul" in wide and "normalize" in wide and "mma_fp16_into" not in wide,wide
        vector=complete("v");assert {"dot","norm","sum","min","max","mean","norm_value","normalize","outer","outer_into","dot_into","softmax_warp_into","sin","cos","log","exp","sin_into","pow_into"}<=set(vector),vector
        print("Real LSP Matrix/Vector method completion and dtype-correct explicit MMA snippets PASS",flush=True)
    finally:
        if client.proc.poll() is None:
            try:request("shutdown");client.notify("exit");assert client.proc.wait(timeout=10)==0
            finally:client.close()


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--compiler",type=Path,required=True);p.add_argument("--clang");a=p.parse_args()
    env=dict(os.environ,VYX_LSP_WORKERS="1",VYX_FRONTEND_JOBS="1",VYX_MLIR_JOBS="1")
    env.setdefault("VYX_STDLIB",str(ROOT/"stdlib"))
    if a.clang:env["VYX_CLANG"]=a.clang
    with tempfile.TemporaryDirectory(prefix="vyx-math-completion-") as tmp:verify(a.compiler.resolve(),Path(tmp),env)