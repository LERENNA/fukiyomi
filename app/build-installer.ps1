# Makes the installer that other people download: build\installer\Fukiyomi-Setup-<version>.exe
# It holds the app, its own Python and 7-Zip. Models aren't inside: the app downloads them the first time it opens.
$ErrorActionPreference = 'Stop'; Set-Location $PSScriptRoot
$root = Split-Path $PSScriptRoot; $stage = "$root\build\stage"; $cache = "$root\build\cache"
$py = (& "$root\.venv\Scripts\python.exe" -c "import platform; print(platform.python_version())").Trim()
New-Item -ItemType Directory -Force $stage, $cache | Out-Null
function Copy-Tree($a, $b, [string[]]$more = @()) { robocopy $a $b /MIR /MT:8 /NFL /NDL /NJH /NJS /NP /R:2 /W:1 @more | Out-Null; if ($LASTEXITCODE -ge 8) { throw "Couldn't copy $a" }; $global:LASTEXITCODE = 0 }

# Python from python.org, in the small form made for apps
$zip = "$cache\python-$py-embed-amd64.zip"
if (-not (Test-Path $zip)) { Invoke-WebRequest "https://www.python.org/ftp/python/$py/python-$py-embed-amd64.zip" -OutFile $zip -UseBasicParsing }
if (Test-Path "$stage\python") { Get-ChildItem "$stage\python" -File | Remove-Item }
Expand-Archive $zip "$stage\python" -Force
$sig = Get-AuthenticodeSignature "$stage\python\python.exe"
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'The downloaded Python is not signed by the Python Software Foundation' }
$tag = 'python' + (($py -split '\.')[0..1] -join '')
[IO.File]::WriteAllLines("$stage\python\$tag._pth", @("$tag.zip", '.', 'Lib\site-packages', '..\engine'))
# Left out: HEIC and JPEG XL support, whose parts have a stricter licence (GPL) than Fukiyomi's own, and packages the app doesn't use
# Microsoft's C++ files, which a new PC may not have
foreach ($d in 'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_atomic_wait.dll', 'concrt140.dll', 'vcomp140.dll', 'vcruntime140_threads.dll') { if (Test-Path "$env:WINDIR\System32\$d") { Copy-Item "$env:WINDIR\System32\$d" "$stage\python" } }
Copy-Tree "$root\.venv\Lib\site-packages" "$stage\python\Lib\site-packages" @('/XD', '__pycache__', 'pip', 'pytest', '_pytest', 'pip-*', 'pytest-*', 'pyflakes*', 'pillow_heif*', 'pillow_jxl*', 'inflate64*', 'multivolumefile*', 'pybcj*', 'bcj*', 'pyppmd*', 'Crypto', 'pycryptodome*', 'pluggy*', 'iniconfig*', "$root\.venv\Lib\site-packages\torch\include", "$root\.venv\Lib\site-packages\torch\test", '/XF', '*.lib', '*.pdb', '*.pyi', '_pillow_heif*', 'libx265*', 'libheif*', 'libde265*')
Copy-Tree "$root\engine\mangatl" "$stage\engine\mangatl" @('/XD', '__pycache__')
Copy-Tree "$root\assets" "$stage\assets"
Copy-Tree "$root\tools" "$stage\tools"
Copy-Item "$root\LICENSE", "$root\NOTICE.md", "$root\README.md" $stage
$gpl = Get-ChildItem "$stage\python\Lib\site-packages\*.dist-info\METADATA" | Where-Object { Select-String -Path $_ -Pattern '^License(-Expression)?:.*\bA?GPL|^Classifier: License :: .*GNU (Affero )?General Public' -Quiet }
if ($gpl) { throw "GPL parts in the installer: $($gpl.Directory.Name)" }
& "$stage\python\python.exe" -X utf8 -c "import mangatl.server, mangatl.vision, mangatl.clean, mangatl.lama, torch, onnxruntime, transformers, cv2, keyring; print('Python copy works:', torch.__version__, onnxruntime.__version__)"
if ($LASTEXITCODE) { throw 'The Python copy does not work' }
'{0:N0} MB before packing' -f ((Get-ChildItem $stage -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
npx vite build | Select-Object -Last 1
npx electron-builder --win nsis --x64
if ($LASTEXITCODE) { throw 'electron-builder failed' }
Get-ChildItem "$root\build\installer\*.exe" | ForEach-Object { '{0}  {1:N0} MB' -f $_.FullName, ($_.Length / 1MB) }
