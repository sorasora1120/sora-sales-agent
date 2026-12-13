@echo off
rem タスクスケジューラ用：毎日のバックアップ・レポート・返信案
cd /d %~dp0
py -m agent.daily >> data\daily.log 2>&1
