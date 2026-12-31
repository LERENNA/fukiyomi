# Installs or updates Fukiyomi in "<your user folder>\Manga Translator\App" and puts a shortcut on the desktop.
# Your library (the folder above App) is never touched. Run again after changing the code.
param([string]$To = (Join-Path $env:USERPROFILE 'Manga Translator\App'))
$ErrorActionPreference = 'Stop'; $from = $PSScriptRoot
if (Get-Process 'Fukiyomi', 'Manga Translator' -ErrorAction SilentlyContinue) { throw 'Fukiyomi is open. Close it, then run this again.' }
if (-not (Test-Path "$from\app\ui-dist\index.html")) { throw 'Build the interface first: cd app; npx vite build' }
function Copy-Tree($a, $b, [string[]]$more = @()) { robocopy $a $b /MIR /NFL /NDL /NJH /NJS /NP /R:2 /W:1 @more | Out-Null; if ($LASTEXITCODE -ge 8) { throw "Couldn't copy $a" }; $global:LASTEXITCODE = 0 }
Copy-Tree "$from\engine" "$To\engine" @('/XD', '__pycache__', 'tests')
Copy-Tree "$from\assets" "$To\assets"
Copy-Tree "$from\tools" "$To\tools"
Copy-Tree "$from\.venv" "$To\.venv" @('/XD', '__pycache__')
Copy-Tree "$from\app\electron" "$To\app\electron"
Copy-Tree "$from\app\ui-dist" "$To\app\ui-dist"
Copy-Item "$from\app\package.json" "$To\app\package.json" -Force
Copy-Tree "$from\app\node_modules\electron\dist" "$To\runtime"
Move-Item "$To\runtime\electron.exe" "$To\runtime\Fukiyomi.exe" -Force
foreach ($m in 'layout', 'hayai', 'siglip2-config', 'cuda') { Copy-Tree "$from\models\$m" "$To\models\$m" }
New-Item -ItemType Directory -Force "$To\models\lama" | Out-Null
Copy-Item "$from\models\lama\lama-manga.safetensors" "$To\models\lama\" -Force
Copy-Item "$from\NOTICE.md", "$from\README.md", "$from\LICENSE" $To -Force
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Fukiyomi.lnk'))
$s.TargetPath = "$To\runtime\Fukiyomi.exe"; $s.Arguments = "`"$To\app`""; $s.WorkingDirectory = $To; $s.IconLocation = "$To\app\electron\icon.ico"; $s.Description = 'Translate and read manga'; $s.Save()
Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Manga Translator.lnk') -ErrorAction SilentlyContinue      # the shortcut under the old name
'Installed in ' + $To + ' ({0:N1} GB)' -f ((Get-ChildItem $To -Recurse -File | Measure-Object Length -Sum).Sum / 1GB)
