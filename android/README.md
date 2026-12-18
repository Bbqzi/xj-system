# 安卓离线版 1.0.0

包名 `cn.xny.fielddesk`，最低 API 26，目标 API 35。内置页面与脚本位于 assets/index.html，使用 IndexedDB 保存台账、草稿和照片。Main.java 处理系统文件选择、拍照和保存，PhotoProvider.java 为相机提供临时写入地址，Archive.java 分块生成 ZIP。没有联网权限。

## 自行构建

在 Windows PowerShell 7 下使用 JDK 17、Android SDK Platform 35 和 Build Tools 35。将三个工具目录放在本目录，按 build.ps1 的默认目录名 jdk17.0.21_1、android-35 和 android-15 放置，或修改脚本路径。运行 `./build.ps1`，输出 release.apk。

首次构建会生成自己的 release.p12 和绑定当前 Windows 用户的 signing.dpapi。请私下备份，切勿提交。自行生成的证书无法覆盖安装仓库发行版。换包或卸载前先导出数据并在电脑核对。
