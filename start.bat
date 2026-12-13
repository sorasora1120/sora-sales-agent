@echo off
rem Sora Sales Agent を起動する（この PC だけで開く）。iPhone から開くときは README の「iPhone から開く」
cd /d %~dp0
start "" http://127.0.0.1:8765
py -m agent.server
