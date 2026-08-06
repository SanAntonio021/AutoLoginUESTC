# 为什么需要自动登录

## 遇到的问题

成电教学区的有线校园网需要网页登录。电脑重启后，要再登录一次。

实验室电脑经常放在办公室里长期运行。电脑在晚上或假期自动重启时，Windows 可以正常
启动，校园网还停在登录页面。ToDesk 需要联网，这时也连不上。人在校外，只能等别人到
电脑前帮忙登录。

AutoLoginUESTC 会接手这一步。Windows 开机后，程序检查校园网状态，需要登录时自动
登录。

## 学校的上网指南

UESTC Net Union 在 2024 年 9 月 21 日发布了[清水河校区上网指南](https://netunion.org/2024/uestc-internet/)。
其中写着：

> 教学区有线网络：同一个账号同时只能登录一台设备，如果您的账号在另一台设备上
> 登录了，会导致之前的设备下线。重新启动电脑也必须重新登录。

指南给出的教学区登录地址是 `aaa.uestc.edu.cn`。原文也保存在
[NetUnion/netunion.org](https://github.com/NetUnion/netunion.org/blob/main/source/_posts/uestc-internet.md)。

## 成电用户的实际做法

一位成电用户写过[《定时开机、自动登录 Microsoft 账户、自动连接校园网（UESTC）》](https://blog.csdn.net/qq_19242959/article/details/128623535)。
这位用户寒假离校后还要远程使用教研室台式机，所以设置了定时开机和开机自动连接校园网。

这篇文章发布于 2023 年 1 月 10 日。2026 年 8 月 6 日查看时，页面显示约 4.5 千次阅读、
16 个点赞和 39 次收藏。

## GitHub 上的相关项目

| 项目 | 用法 |
| --- | --- |
| [uestc-network-manager](https://github.com/ehds/uestc-network-manager) | Linux 开机后自动运行 |
| [AutoLoginUESTC](https://github.com/b71db892/AutoLoginUESTC) | 掉线后自动登录，也是本项目的上游 |
| [AutoLoginUESTCDocker](https://github.com/YangYY-Liu/AutoLoginUESTCDocker) | 用 Docker 自动运行 |
| [AutoConnectToInternetUESTC](https://github.com/MuziIsabel/AutoConnectToInternetUESTC) | 后台检查，掉线后重新登录 |
| [UESTCwebsite-Autologin](https://github.com/SingleLCH/UESTCwebsite-Autologin) | Windows 图形界面和开机启动 |
| [uestc-shenlan](https://github.com/leo2www/uestc-shenlan) | 开机启动和自动重试 |
| [UESTC_srun_login](https://github.com/binbla/UESTC_srun_login) | 网线重新连接后自动登录 |
| [UESTC-Net-Guardian](https://github.com/eliyahgan/UESTC-Net-Guardian) | Windows 后台检查和重新登录 |

2026 年 8 月 6 日查看时，上游 AutoLoginUESTC 有 53 个 Star 和 11 个 Fork。

## 这个版本做了什么

这个版本面向 Windows 11。用户安装程序，打开中文界面，填写学号和密码。程序用 Windows
加密功能保存密码，开机后在后台检查校园网。

目前适配教学区有线校园网：`aaa.uestc.edu.cn`、`ac_id=1`、账号域 `@dx-uestc`。
宿舍区和 UESTC-WiFi 使用其他登录方式。测试进度见 README 的“当前状态”。

资料查询日期：2026 年 8 月 6 日。
