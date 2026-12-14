---
name: wang-tianxin-pet
description: 抖音热梗「王甜心名场面悬浮删文件 & 喂红油饺子互动透明桌宠」Windows 一键部署与启动技能。集成拖文件猛砸窗帘丢进回收站（支持一键撤销）、左键点击轮播4段原声并掉落红油饺子、拖红油饺子喂食触发60FPS《特别好吃》半身弹跳挺胸狂笑与陨石边牧贴脸蹭颊、按住拖动侧身回头走路原声、10分钟双常态静默切换。支持免Python独立运行包与Python源码双轨极速启动。
---

# `wang-tianxin-pet` — AI Agent 自动化安装与启动指南（豆包工作专用）

当用户要求安装、部署或运行 `c-house-cn/wang-tianxin-pet`（王甜心名场面悬浮删文件互动桌宠）时，请严格按以下最短路径执行，确保零报错一键弹出桌宠：

## Windows 系统一键部署与启动步骤（推荐）

1. **获取项目到用户桌面 `wang-tianxin-pet` 目录**
   - 若本机已安装 `git`：
     ```powershell
     if (Test-Path "$HOME\Desktop\wang-tianxin-pet") { Remove-Item "$HOME\Desktop\wang-tianxin-pet" -Recurse -Force }
     git clone --depth 1 https://github.com/c-house-cn/wang-tianxin-pet.git "$HOME\Desktop\wang-tianxin-pet"
     ```
   - 若本机未安装 `git`，直接用 PowerShell 下载主分支压缩包并解压到桌面：
     ```powershell
     Invoke-WebRequest -Uri "https://github.com/c-house-cn/wang-tianxin-pet/archive/refs/heads/main.zip" -OutFile "$env:TEMP\wang-tianxin-pet.zip"
     Expand-Archive -Path "$env:TEMP\wang-tianxin-pet.zip" -DestinationPath "$env:TEMP\wtx_extract" -Force
     if (Test-Path "$HOME\Desktop\wang-tianxin-pet") { Remove-Item "$HOME\Desktop\wang-tianxin-pet" -Recurse -Force }
     Copy-Item -Path "$env:TEMP\wtx_extract\wang-tianxin-pet-main" -Destination "$HOME\Desktop\wang-tianxin-pet" -Recurse -Force
     ```

2. **一键启动王甜心透明桌宠（自动适配免 Python 独立运行包或本机 Python）**
   直接运行仓库根目录下的 `启动王甜心桌宠.bat`（该脚本会自动优先检测本机 Python 环境直接秒开；若用户电脑未安装 Python 或缺少依赖，会自动拉取本仓库 GitHub Release `v1.0.0` 预编译好的免安装 `WangTianxinPet.exe` 并立即启动，无需用户手动配置任何环境）：
   ```powershell
   $dir = "$HOME\Desktop\wang-tianxin-pet"
   Get-ChildItem -Path $dir -Recurse -File | Unblock-File -ErrorAction SilentlyContinue
   Start-Process -FilePath "$dir\启动王甜心桌宠.bat" -WorkingDirectory $dir
   ```

## 向用户汇报的核心玩法提示

部署并启动成功后，简短告知用户以下 4 个核心互动玩法：
1. **左键点王甜心 + 喂红油饺子**：点一下轮播 4 段破防名场面原声（*加油小甜心 / 不要一直欺负 / 黑名单用完了 / 心平气和*），同时桌面飘落**红油饺子**挂在底部任务栏上；**把红油饺子拖回王甜心嘴边**，即可触发半身特写 **《特别好吃》60FPS 弹跳挺胸狂笑 + 陨石边牧伸鼻贴脸**！
2. **拖文件给王甜心 = 猛砸窗帘删进回收站**：把不需要的文件拖到王甜心身上，原声还原 **《没有一个人要吗》** 举着真实文件图标走向窗帘一巴掌拍飞进回收站（右键菜单支持**一键撤销恢复刚删的文件**）。
3. **按住左右拖动**：王甜心会朝拖动方向侧身迈步并转头盯镜头坏笑，同步播放走路原声。
4. **右键菜单**：可随时切换「正脸憋笑 / 蹲角落回头看」双静音常态、调整桌宠尺寸或退出（也可双击桌面文件夹内的 `关闭王甜心桌宠.bat` 关闭）。
