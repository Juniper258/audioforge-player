# Building AudioForge Player for Windows

This procedure builds the Windows x64 package. The Windows package version
is read from packaging/windows/VERSION. Linux builds continue to use the
version in the repository root.

## Prepare the runtime on Linux

1. Use a Git checkout of the release branch. If you downloaded a source ZIP,
   initialize the extracted folder with git init and stage the sources with
   git add . before running the packaging scripts.
2. Install Git, Bash, Python 3 with pip, curl, rsync, unzip, and 7-Zip.
3. Run packaging/windows/build.sh with an output directory outside the
   checkout. It verifies the Python, mpv, and FFmpeg archives against
   runtime.lock and collects CPython 3.13 wheels for Windows x64.
4. Transfer the checkout and the extracted Windows package to a Windows
   machine, virtual machine, or CI runner. Keep the runtime directory and
   app-icon.ico together.

## Build the native launcher

From the checkout in Windows PowerShell:

    powershell -NoProfile -ExecutionPolicy Bypass -File .\packaging\windows\Build-Native.ps1 -RuntimePackage C:\build\runtime-package -OutDir C:\build\audioforge-windows

Use an output directory that does not exist yet. The script copies the
application sources and runtime, compiles AudioForge Player.exe with the
Windows .NET Framework C# compiler, and runs the application self-check.
Distribute the entire output directory as a ZIP. The executable needs the
adjacent app and runtime directories.

## Install and test on Windows

Extract the package and run Install AudioForge.cmd. It checks Visual C++
and WebView2, uses WinGet for missing system components, installs the
application for the current user, creates shortcuts, and launches it.
Install AudioForge.cmd -CheckOnly validates the extracted package without
installing it.

On native Windows, verify that the window opens, the folder picker opens,
and a local track can be played, paused, and resumed. Check the album grid
and playback buttons with a larger library. Change the interface font
while the song list is visible and check spacing and scrolling.

Startup logs are under %LOCALAPPDATA%\AudioForge Player\logs. The server
log is %LOCALAPPDATA%\audioforge-player\cache\logs\player.log.

## Instructions for a Linux-based coding agent

> Prepare the Windows x64 runtime with packaging/windows/build.sh. Use a
> Windows machine, VM, or CI runner to run Build-Native.ps1 against the
> modified checkout, then run the installer and UI checks on Windows.
> Package the output directory as a ZIP. Report which checks ran on
> native Windows. Keep Linux release files and the Linux update channel
> unchanged.
