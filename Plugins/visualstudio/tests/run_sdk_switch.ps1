param([Parameter(Mandatory=$true)][string]$VsRoot,[Parameter(Mandatory=$true)][ValidateSet("17.0","18.0")][string]$VsVersion,[Parameter(Mandatory=$true)][string]$OldCompiler,[Parameter(Mandatory=$true)][string]$NewCompiler)
$ErrorActionPreference="Stop"
$plugin=Split-Path $PSScriptRoot
$ide=Join-Path $VsRoot 'Common7\IDE'
$csc=Join-Path $VsRoot 'MSBuild\Current\Bin\Roslyn\csc.exe'
$obj=Join-Path $plugin "obj\VS$VsVersion\Release"
$dll=Join-Path $plugin "bin\VS$VsVersion\Release\Vyx.VisualStudio.dll"
$probe=Join-Path $obj 'SdkSwitchProbe.exe'
$bad=Join-Path $obj 'BadSdk.exe'
$code=Join-Path $obj 'BadSdk.cs'
' class BadSdk {static int Main(){System.Console.WriteLine("not an LSP server");return 1;}}' | Set-Content -Encoding utf8 $code
& $csc /nologo /platform:x64 "/out:$bad" $code
if($LASTEXITCODE){exit $LASTEXITCODE}
& $csc /nologo /platform:x64 /r:System.ComponentModel.Composition.dll /r:System.Web.Extensions.dll "/r:$ide\CommonExtensions\Microsoft\LanguageServer\Microsoft.VisualStudio.LanguageServer.Client.dll" "/r:$ide\PublicAssemblies\Microsoft.VisualStudio.Threading.17.x\Microsoft.VisualStudio.Threading.dll" "/out:$probe" (Join-Path $PSScriptRoot 'SdkSwitchProbe.cs')
if($LASTEXITCODE){exit $LASTEXITCODE}
$root=Join-Path $obj ('switch-prefs-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$env:VSINSTALLDIR=$VsRoot.TrimEnd('\')+'\'
& $probe $ide $dll $root (Resolve-Path $OldCompiler).Path (Resolve-Path $NewCompiler).Path $bad
exit $LASTEXITCODE
