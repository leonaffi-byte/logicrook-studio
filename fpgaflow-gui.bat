@echo off
setlocal
set "BIN=%~dp0gui\target\release\fpgaflow-studio.exe"
if exist "%BIN%" (
    start "" "%BIN%" %*
    exit /b 0
)
echo LogicRook Studio binary not found at "%BIN%".
echo Build it once with:
echo     cargo build --locked --release --manifest-path "%~dp0gui\Cargo.toml"
pause
exit /b 1
