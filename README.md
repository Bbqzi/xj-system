# 新能源检查工作台

Windows 2.4.1 与 Android 1.4.2 支持在可信局域网内手动同步。电脑负责项目、年度计划和复核，手机可离线检查、拍照并提交整改反馈。

[Windows 安装包](https://github.com/Bbqzi/xj-system/releases/download/v2.4.1/EnergyDesk_Setup_2.4.1.exe) · [安卓 APK](downloads/EnergyField-1.4.2.apk) · [无线同步操作说明](无线同步说明.md) · [备份与恢复](备份恢复与设备连接.md) · [更新记录](CHANGELOG.md)

## 首次连接

1. 电脑先备份，退出托盘程序后覆盖安装。手机保存草稿，导出已完成检查，再覆盖更新 APK。不要卸载或清除应用数据。
2. 在电脑选择工作空间，打开「手机设备连接」，选择局域网 IP，开启服务并刷新配对码。
3. 手机打开「我的 → 扫码连接电脑」。核对两端显示的八位码，电脑允许连接，再为该设备开启同步。授权范围包括该空间全部项目、联系人和整改历史。
4. 手机下载项目与整改进度，现场检查提交后上传检查与照片。在「我的」点「立即同步」，核对目标空间，确认转入需要的手机新项目。电脑台账自动更新，也可点击「刷新台账」。服务重启后需重新开启同步。

断网可继续沿用 [JSON 和 ZIP 文件交换](现场检查操作手册.md)。旧版本见 [历史下载](downloads/) 和 [升级前源码](https://github.com/Bbqzi/xj-system/tree/be123aa6b030925babac1f2a1a13b46b0e6d485b)。

## 开发

运行环境为 Windows x64 和 Python 3.12。安装 requirements.txt 依赖后运行 python start.py。迁移前阅读 [数据管理说明](第二阶段数据管理说明.md)。另见 [Windows 构建](windows/README.md) 和 [安卓构建](android/README.md)。请勿提交运行数据或签名材料。
