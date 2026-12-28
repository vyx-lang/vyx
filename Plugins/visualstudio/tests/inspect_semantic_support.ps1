param([Parameter(Mandatory=$true)][string]$VsRoot)
$ErrorActionPreference='Stop'
$tool='C:\Program Files (x86)\Microsoft SDKs\Windows\v10.0A\bin\NETFX 4.8 Tools\x64\ildasm.exe'
if(!(Test-Path $tool)){throw 'Installed .NET SDK ildasm.exe is required'}
$dir=Join-Path $VsRoot 'Common7\IDE\CommonExtensions\Microsoft\LanguageServer'
$client=Join-Path $dir 'Microsoft.VisualStudio.LanguageServer.Client.dll'
$impl=Join-Path $dir 'Microsoft.VisualStudio.LanguageServer.Client.Implementation.dll'
$provider=(& $tool /text /nobar '/item:Microsoft.VisualStudio.LanguageServer.Client.SemanticTokensClassificationTaggerProvider' $impl | Out-String -Width 4096)
$base=(& $tool /text /nobar '/item:Microsoft.VisualStudio.LanguageServer.Client.CodeRemoteContentDefinition' $client | Out-String -Width 4096)
$tagger=(& $tool /text /nobar '/item:Microsoft.VisualStudio.LanguageServer.Client.SemanticTokensTaggerBase' $impl | Out-String -Width 4096)
# Validate Microsoft's installed provider and the content-type inheritance we consume.
foreach($term in @('Microsoft.VisualStudio.Text.Tagging.ITaggerProvider','ContentTypeAttribute','languageserve','r-base','SemanticTokensHybridClassificationTagger')){
 if(!$provider.Contains($term)){throw "Missing native editor semantic provider metadata: $term"}
}
foreach($term in @('languageserver-base','code-languageserver-base','code-languageserver-preview','CodeRemoteTextMateColorizationContentTypeDefinition','BaseDefinitionAttribute')){
 if(!$base.Contains($term)){throw "Missing native content type metadata: $term"}
}
foreach($term in @('get_SemanticTokensOptions','get_Legend','get_TokenTypes','get_TokenModifiers','ClassificationTypeNameForTokenType','SemanticTokensFullRequestFactory')){
 if(!$tagger.Contains($term)){throw "Missing native token classification metadata: $term"}
}
Write-Host 'PASS installed native semantic classification provider, languageserver-base inheritance and full tokens legend reader'
