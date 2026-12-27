param(
 [Parameter(Mandatory=$true)][string]$VsRoot,
 [ValidateSet("17.0","18.0")][Parameter(Mandatory=$true)][string]$VsVersion,
 [Parameter(Mandatory=$true)][string]$Compiler,
 [Parameter(Mandatory=$true)][string]$Clang
)
$ErrorActionPreference="Stop"
$plugin=Split-Path $PSScriptRoot
$repo=Split-Path (Split-Path $plugin)
$bin=Join-Path $plugin "bin\VS$VsVersion\Release"
$build=Join-Path $plugin "obj\VS$VsVersion\Release"
$csc=Join-Path $VsRoot "MSBuild\Current\Bin\Roslyn\csc.exe"
$bridge=Join-Path $build "Bridge.exe"
& $csc /nologo /target:exe /r:System.ComponentModel.Composition.dll "/out:$bridge" (Join-Path $PSScriptRoot "Bridge.cs")
if($LASTEXITCODE){exit $LASTEXITCODE}
$env:VYX_TEST_VS_IDE=Join-Path $VsRoot "Common7\IDE"
$env:VYX_TEST_VS_DLL=Join-Path $bin "Vyx.VisualStudio.dll"
$env:VYX_COMPILER=(Resolve-Path $Compiler).Path
$env:VYX_CLANG=(Resolve-Path $Clang).Path
$env:VSINSTALLDIR=$VsRoot.TrimEnd('\')+'\'
$env:PATH=(Split-Path $env:VYX_CLANG)+';'+$env:PATH
foreach($test in @("lsp.py","lsp_polish.py","lsp_workspace_alias.py")){
 $args=@((Join-Path $repo "tests\$test"),"--compiler",$bridge)
 if($test -ne 'lsp_workspace_alias.py'){$args+=@("--clang",$env:VYX_CLANG)}
 & python @args
 if($LASTEXITCODE){exit $LASTEXITCODE}
}
Write-Host "All actual LSP suites passed against VS $VsVersion SDK Connection."
