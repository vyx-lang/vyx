param([Parameter(Mandatory=$true)][string]$VsRoot,[ValidateSet("17.0","18.0")][string]$VsVersion="17.0")
$ErrorActionPreference="Stop"
$msbuild=Join-Path $VsRoot "MSBuild\Current\Bin\MSBuild.exe"
$targets=Join-Path $VsRoot "MSBuild\Microsoft\VisualStudio\v$VsVersion\VSSDK\Microsoft.VsSDK.targets"
if(!(Test-Path $msbuild) -or !(Test-Path $targets)){throw "Visual Studio SDK or MSBuild missing"}
# VS 18.9's installed CreatePkgDef may lack System.Numerics.Vectors in its own lib.
# Use an isolated copy of the actual SDK tooling and its matching signed host dependency;
# never modify the Visual Studio installation.
$sdkArgs=@()
$oldSdkInstall=$env:VSSDKInstall
$srcTools=Join-Path $VsRoot "VSSDK\VisualStudioIntegration\Tools\bin"
if($VsVersion -eq "18.0" -and !(Test-Path (Join-Path $srcTools "lib\System.Numerics.Vectors.dll"))){
  $dependency=Join-Path $VsRoot "Common7\IDE\PublicAssemblies\System.Numerics.Vectors.dll"
  if(!(Test-Path $dependency)){throw "Installed VS 2026 SDK is missing System.Numerics.Vectors"}
  $staging=Join-Path $PSScriptRoot "obj\sdk-tools18"
  $bin=Join-Path $staging "VisualStudioIntegration\Tools\bin"
  New-Item -ItemType Directory -Force -Path $bin | Out-Null
  Copy-Item (Join-Path $srcTools "*") -Destination $bin -Recurse -Force
  Copy-Item $dependency (Join-Path $bin "lib\System.Numerics.Vectors.dll") -Force
  Copy-Item $dependency (Join-Path $bin "System.Numerics.Vectors.dll") -Force
  $sdkArgs+=@("/p:VsSDKInstall=$staging")
  $env:VSSDKInstall=$staging
}
try { & $msbuild (Join-Path $PSScriptRoot "Vyx.VisualStudio.csproj") @sdkArgs "/p:VsInstallRoot=$VsRoot" "/p:VSSDKTargets=$targets" "/p:VisualStudioVersion=$VsVersion" "/p:Configuration=Release" "/p:DeployExtension=false" "/m:2" "/t:Build"; $result=$LASTEXITCODE }
finally { $env:VSSDKInstall=$oldSdkInstall }
if($result -ne 0){exit $result}
