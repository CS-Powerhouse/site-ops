@echo off

echo Checking Python dependencies...
set "REQUIREMENTS=requirements.txt"
if exist requirements-estate.txt set "REQUIREMENTS=requirements-estate.txt"
python -m src.config.requirements_check %REQUIREMENTS%
if %errorlevel% neq 0 (
    echo Installing from %REQUIREMENTS%...
    python -m pip install -r %REQUIREMENTS%
)

if not exist config\.env (
    echo Initializing workspace configurations...
    python manage.py init
)

where npm >nul 2>nul
if errorlevel 1 (
    rem No Node: the dashboard ships built in static\, which is all a person who installed Site Ops needs.
    if not exist static\index.html echo No Node.js and no built dashboard here; run the installer instead.
    goto serve
)
echo Building frontend assets...
pushd frontend
if not exist node_modules call npm ci
call npm run build
popd
:serve

python manage.py runserver --no-debug