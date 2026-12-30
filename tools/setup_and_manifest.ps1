# Phase A bootstrap: (1) SHA-256 manifest of every original project file, (2) isolated venv.
# Read-only with respect to original files. Writes only inside unified_trader\.
$ErrorActionPreference = "Stop"
$Root = Resolve-Path "$PSScriptRoot\..\.."
$UT = Join-Path $Root "unified_trader"
New-Item -ItemType Directory -Force -Path "$UT\audit" | Out-Null
$log = "$UT\audit\setup_log.txt"
"START $(Get-Date -Format o)" | Out-File $log -Encoding utf8

$files = Get-ChildItem -Path $Root -Recurse -File | Where-Object {
  $_.FullName -notmatch '\\(\.venv_research|unified_trader|__pycache__)\\' -and $_.FullName -notmatch '\\review_tools\\vendor\\'
}
$rows = foreach ($f in $files) {
  $h = Get-FileHash -Algorithm SHA256 -LiteralPath $f.FullName
  [pscustomobject]@{ relative_path = $f.FullName.Substring($Root.Path.Length + 1); bytes = $f.Length; last_write_utc = $f.LastWriteTimeUtc.ToString("o"); sha256 = $h.Hash }
}
$rows | Sort-Object relative_path | Export-Csv -NoTypeInformation -Encoding utf8 "$UT\audit\ORIGINAL_FILE_MANIFEST_SHA256.csv"
"MANIFEST_DONE files=$($rows.Count) $(Get-Date -Format o)" | Out-File $log -Append -Encoding utf8

if (-not (Test-Path "$UT\.venv\Scripts\python.exe")) { python -m venv "$UT\.venv" }
& "$UT\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q numpy pandas pytest 2>&1 | Out-File $log -Append -Encoding utf8
& "$UT\.venv\Scripts\python.exe" -c "import sys,numpy,pandas,pytest;print('VENV_OK',sys.version.split()[0],numpy.__version__,pandas.__version__,pytest.__version__)" 2>&1 | Out-File $log -Append -Encoding utf8
"END $(Get-Date -Format o)" | Out-File $log -Append -Encoding utf8
