# Windows x64. Gyan.FFmpeg 9.1 full, SHA-256 from the WinGet manifest.
$ErrorActionPreference = "Stop"
$version = '9.1'
$expected = 'f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48'
$dir = Join-Path $PSScriptRoot '.cache\ffmpeg'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$archive = Join-Path $dir "ffmpeg-$version-full_build.zip"
if (-not (Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
    curl.exe --fail --location --retry 2 --output $archive "https://github.com/GyanD/codexffmpeg/releases/download/$version/ffmpeg-$version-full_build.zip"
    if ($LASTEXITCODE -ne 0) { throw 'FFmpeg download failed' }
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) { throw 'FFmpeg SHA-256 mismatch' }
tar.exe -xf $archive -C $dir --strip-components 2 "ffmpeg-$version-full_build/bin/ffmpeg.exe" "ffmpeg-$version-full_build/bin/ffprobe.exe"
if ($LASTEXITCODE -ne 0) { throw 'FFmpeg extraction failed. Close the app and try again.' }
foreach ($tool in 'ffmpeg.exe','ffprobe.exe') {
    $lines = & (Join-Path $dir $tool) -version
    if ($LASTEXITCODE -ne 0) { throw "Cannot run $tool" }
    Write-Output $lines[0]
}
