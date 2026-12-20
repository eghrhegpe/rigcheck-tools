param([string]$Blender='C:/Program Files/Blender Foundation/Blender 5.2/blender.exe',[switch]$VoiceOnly)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'episode.ps1 需要 pwsh 7：PS 5.1 的 > 重定向会写成 UTF-16，episode.py 按 UTF-8 读 uv.log 会崩。请用 pwsh -File ren_film/episode.ps1' }
$root=Join-Path $PSScriptRoot '../..'
$work=Join-Path $root '.work/g01'
$dir=New-Item -ItemType Directory -Force $work
$voice=New-Object -ComObject SAPI.SpVoice
$voice.Voice=$voice.GetVoices('Name=Microsoft Huihui Desktop').Item(0)
$voice.Rate=3
$i=0
foreach ($line in Get-Content -Encoding utf8 "$PSScriptRoot/lines.txt"){
    $stream=New-Object -ComObject SAPI.SpFileStream
    $stream.Open((Join-Path $dir.FullName "$i.wav"),3,$false)
    $voice.AudioOutputStream=$stream
    [void]$voice.Speak($line.Replace('|',' '))
    $stream.Close()
    $i++
}
if (!$VoiceOnly) {
    & $Blender -b --factory-startup --python-exit-code 1 -P "$PSScriptRoot/source.py"
    Set-Location $root
    $obj=(Get-Item 'rigcheck-assets/*莲/常服/*/贴图*/*pbr.obj').FullName
    python '_rigcheck/tools/uv/uv_peek.py' $obj 2>&1 | Out-File -Encoding utf8 (Join-Path $work 'uv.log')
    python "$PSScriptRoot/episode.py"
}

if (!$VoiceOnly) { python "$PSScriptRoot/chapters.py" }
