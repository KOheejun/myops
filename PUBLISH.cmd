@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set "GH=%ProgramFiles%\GitHub CLI\gh.exe"
set "OUT=docs\publish.txt"
rem remove temporary test folders (includes copies of sample recordings)
for %%D in (.runtime-check .runtime-demo .runtime-trial) do if exist %%D rmdir /s /q %%D
"%GH%" api user --jq .login > "%OUT%" 2>&1
findstr /b /c:"KOheejun" "%OUT%" >nul || (echo NOT_LOGGED_IN_AS_KOheejun>>"%OUT%" & type "%OUT%" & pause & exit /b 1)
if not exist .git git init -b main >>"%OUT%" 2>&1
git add -A >>"%OUT%" 2>&1
git ls-files >>"%OUT%"
git ls-files | findstr /b /c:"data/" /c:".runtime" >nul && (echo PRIVATE_FILE_STAGED>>"%OUT%" & type "%OUT%" & pause & exit /b 1)
git commit -m "MyOps: approval-gated AI operations workflows" >>"%OUT%" 2>&1
"%GH%" repo create KOheejun/myops --public --source . --remote origin --push >>"%OUT%" 2>&1
echo EXIT %errorlevel%>>"%OUT%"
type "%OUT%"
pause
