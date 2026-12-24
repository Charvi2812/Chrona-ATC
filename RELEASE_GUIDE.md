# Windows release guide

## Local build

Use Windows x64, Python 3.13 x64 and Inno Setup 6. From the source root in PowerShell run the following commands. Replace the public values before production builds.

~~~powershell
winget install --id JRSoftware.InnoSetup --exact --source winget --scope user
py -3.13 -m venv companion\.venv
.\companion\.venv\Scripts\python.exe -m pip install -r companion\requirements.txt
Push-Location companion
.\.venv\Scripts\python.exe -B -m unittest discover -q
Pop-Location
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\companion\Build.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\companion\Release.ps1 -Version 1.0.0 -TestBuild
$env:CHRONA_WEB_ORIGIN='https://your-site.vercel.app'
$env:CHRONA_ASSISTANT_API='https://your-api.onrender.com'
$env:CHRONA_RELEASE_REPOSITORY='OWNER/REPO'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\companion\Release.ps1 -Version 1.0.0
~~~

Build.ps1 emits the developer PyInstaller directory. Release.ps1 rebuilds that directory with public configuration, checks the packaged logo and startup, and wraps it in Inno Setup. The separate dist\test installer is loopback only. Never publish it. The production output is companion\dist\production\Chrona-ATC-Setup.exe with a matching .sha256. Optional signing uses CHRONA_SIGN_THUMBPRINT and a usable code-signing certificate in CurrentUser\My. Keep signing material outside source. Verify the executable and installer signatures before publishing.

## GitHub Actions and distribution

1. Push reviewed source including .github/workflows/windows.yml to the source repository. Set repository Actions variables CHRONA_WEB_ORIGIN, CHRONA_ASSISTANT_API and CHRONA_RELEASE_REPOSITORY. For private source create an initialized public releases-only repository and use its OWNER/REPO. Do not copy private source to that repository.
2. Protect the workflow, version tags and public-release environment. Require reviewer approval for publication. For another repository set DISTRIBUTION_TOKEN in the public-release environment with Contents write access only to the distribution repository. For the same public repository the job uses github.token. Optional Actions secrets WINDOWS_PFX_BASE64 and WINDOWS_PFX_PASSWORD enable signing on the disposable Windows runner. Use only trusted branches and restrict access to signing keys.
3. A v1.0.0 style tag or a manual dispatch builds an artifact. For a public release manually select the intended source revision, enter the three-part version without v and explicitly select publish. Verify the release repository, tag, checksum, signature and architecture. Never overwrite an existing version. The public assets must retain their exact names.
4. Set NEXT_PUBLIC_COMPANION_VERSION=1.0.0 and NEXT_PUBLIC_COMPANION_DOWNLOAD_URL=https://github.com/OWNER/REPO/releases/latest/download/Chrona-ATC-Setup.exe in Vercel and rebuild. Verify an anonymous download from the deployed site.
5. For each update bump the version, keep origins, application identity and repository stable, build and test privately, publish and update Vercel. The client checks the configured GitHub repository on launch, daily and via the tray. It offers the official release page when a newer version with the installer exists. No downloaded binary executes automatically. The following manual check detects corruption. Compare against a trusted checksum and independently verify the publisher. A checksum on a compromised release page cannot authenticate the publisher.

~~~powershell
Get-FileHash .\Chrona-ATC-Setup.exe -Algorithm SHA256
Get-AuthenticodeSignature .\Chrona-ATC-Setup.exe
~~~

## Validation before distribution

Use a clean Windows profile or VM without the project toolchain. Test mic and wake consent, startup, network loss, model recovery, device switching, screen capture consent, preserved settings on a real version upgrade and uninstall. Test the deployed OAuth redirect and Gmail sending using an explicitly approved test recipient. Run the Linux backend tests from a virtual environment with requirements.txt installed and a local mongod and openssl available. Run bash backend-python/linux_check.sh from the root. For the browser test build frontend-next with local routing, install Python Playwright and Chromium, then run python tests/assistant_browser.py from frontend-next.

Review licenses and package the applicable notices before public distribution, including Qt/PySide, bundled native codecs, fonts and model dependencies. The installer downloads pinned [Whisper small](https://huggingface.co/Systran/faster-whisper-small) and [sherpa-onnx keyword assets](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models) directly. Verify the upstream model terms for your use. Do not mirror or redistribute weights without permission. Changing the model requires updating the revision, size, hashes and compatibility test together.
