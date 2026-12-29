$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$root = Join-Path $PSScriptRoot '..\scribe\samples'
[void][System.IO.Directory]::CreateDirectory($root)
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$voices = @($speaker.GetInstalledVoices().VoiceInfo | Where-Object { $_.Culture.Name -eq "zh-CN" } | Select-Object -ExpandProperty Name -Unique)
if (!$voices.Count) {throw "Chinese voice missing"}
$cases = Get-Content (Join-Path $root 'cases.json') -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($case in $cases) {
    $speaker.SetOutputToWaveFile((Join-Path $root ($case.id+'.wav')), $format)
    $n = 0
    foreach($phrase in $case.lines){
        $speaker.SelectVoice($voices[$n % $voices.Count])
        $speaker.Speak($phrase)
        $n++
    }
    $speaker.SetOutputToNull()
}
$speaker.Dispose()
