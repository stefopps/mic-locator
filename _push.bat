@echo off
cd /d "%~dp0"
git init
git add -A
git commit -m "Mic Locator - audio Geiger counter, stereo spatial radar, recording, dark GUI"
git branch -M main
gh repo create mic-locator --source . --public --push --remote origin
del "%~f0"
