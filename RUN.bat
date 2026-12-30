@echo off

echo Launching OpenAI Endpoint Server...
start "OpenAI Endpoint Server" "D:\Custom API endpoint\OpenAI Endpoint Server.bat"

echo.
echo Starting INFINITY...
call "GUI.bat"

pause