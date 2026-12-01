# Xiaomi 1C Camera

[English](README.md) | 繁體中文

這是一個實驗性、非官方的 Xiaomi 1C／`dreame.vacuum.mc1808`（MR133）相機影像擷取與 Home Assistant 整合專案。

> **研究預覽版本。** 目前僅在一台執行 `4.3.3_1122` 韌體的掃地機器人上完成驗證。載入相機 probe 時會重新啟動原廠 AVA 導航程序；程式缺陷可能中斷導航，或需要手動復原。這是非官方社群專案，產品與專案名稱僅用來說明相容性。

## 加入 Home Assistant

適用於有應用程式商店的 Home Assistant OS。點下方按鈕會開啟你自己的 HA，並自動填好儲存庫網址。確認「加入」後，選擇 **Xiaomi 1C Camera → 安裝**。已安裝上一版的使用者可直接在原應用程式頁更新，既有 MJPEG 實體和卡片可繼續使用。

[![開啟 Home Assistant 並加入此 repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fhsiangenlinlin%2Fxiaomi-1c-camera)

1. 在應用程式的「設定」分頁填入掃地機的 IPv4 位址，並為內部相機串流設定一組帳號與密碼。
2. 啟動應用程式，開啟 Web UI。選擇可用來以 `root` 登入掃地機的既有、未加密 SSH 私鑰。程式會驗證私鑰，並以 `0600` 權限保存至 `/data/robot.id_rsa`。選項和日誌均不含私鑰內容。
3. 在 Web UI 開始觀看，確認能看到掃地機的灰階畫面。接下來可把同一個影像放進 HA 儀表板。

進階使用者也可以將金鑰手動放到 `/addon_configs/<repository>_xiaomi_1c_camera/robot.id_rsa`，重新啟動應用程式，確認連線成功後刪除該匯入副本。

## 把即時畫面加到 Dashboard

**第一步：建立相機實體。** 已有這台相機的 `camera.*` 實體可直接跳到第二步。首次設定請開啟 [MJPEG IP Camera 設定表單](https://my.home-assistant.io/redirect/config_flow_start/?domain=mjpeg)，或從「設定 → 裝置與服務 → 新增整合」搜尋 **MJPEG IP Camera**。

| 表單欄位 | 從上方按鈕安裝本專案時填入 |
|---|---|
| 名稱 | `Xiaomi 1C Camera` |
| MJPEG URL（即時串流） | `http://ba9ea687-xiaomi-1c-camera:8098/stream.mjpeg` |
| Still Image URL（快照） | `http://ba9ea687-xiaomi-1c-camera:8098/snapshot.jpg` |
| 使用者名稱、密碼 | 應用程式「設定」分頁裡設定的相機帳密 |

這兩個網址由 **HA 在內部網路**存取。若從 fork 或本機應用程式安裝，請在應用程式資訊頁的網址中找出以 `_xiaomi_1c_camera` 結尾的完整 ID，把底線換成連字號，再用它取代上表的主機名稱。送出後，打開整合的實體清單，記下實際的 `camera.*` 識別碼。

**第二步：加入卡片。** 打開要顯示影像的可編輯儀表板，按右上角的鉛筆，再按「新增卡片」（區段式儀表板請按區段內的 **＋**）。選 **Picture entity（圖片實體）**，選取剛建立的相機，將相機檢視設為 **Live（即時）**，按「儲存」及「完成」。也可選「手動」貼上下列 YAML，把 `entity` 改成上一步的實體識別碼。

```yaml
type: picture-entity
entity: camera.xiaomi_1c_camera
camera_view: live
show_state: false
```

重新開啟儀表板，卡片應直接顯示更新中的灰階畫面。若 Web UI 有畫面、卡片只有靜態圖，先確認卡片使用正確的實體及 `camera_view: live`。若整合無法連線，核對上表的內部主機名稱、連接埠和相機帳密；儀表板卡片只需要實體識別碼。[HA 卡片說明](https://www.home-assistant.io/dashboards/picture-entity/)

## 功能原理

- 在 AVA 原廠 `GetImageFrame` 成功回傳後，複製 640×480 灰階 Y plane。
- 不會再次開啟 `/dev/video0`，也不會重新設定 V4L2。
- 僅在掃地機器人的 tmpfs 保留最新影格，並在需要時透過 SSH 串流。
- 使用五秒租約；若觀看端失去連線，停靠時的 test-pattern 抑制會自動失效。
- 掃地機器人重新啟動後，只有在連續兩次觀察到 `docked` 或 `idle` 狀態時才可自動重新載入 probe。
- HA Web UI 與儀表板共用同一條影像來源。最後一個觀看端離開後，相機串流會在短暫寬限期後停止。

## 相容性與限制

| 項目 | 已驗證內容 |
|---|---|
| 掃地機器人 | Xiaomi 1C／STYTJ01ZHM |
| 內部型號 | `dreame.vacuum.mc1808` |
| 平台 | MR133、ARMv7 |
| 原廠韌體 | `4.3.3_1122` |
| 感測器／輸出 | OV7251、640×480 灰階 |
| 短時間停靠測試 | 約 9.97 fps |

## 隱私與安全

相機可能拍攝住家內部。本應用程式僅供本機使用、只在有人觀看時擷取影像，而且預設不錄影。SSH private key 具有掃地機器人的 root 權限，也會包含在應用程式備份中，請妥善保護備份。

內部 MJPEG、SSH 和 Valetudo 應只開放給可信任的區網。啟用自動準備相機前，請先閱讀 [SECURITY.md](SECURITY.md) 與應用程式文件。

## 開發

應用程式本身支援使用 `aarch64` 或 `amd64` 的 Home Assistant 主機。建置容器時，Zig 會將隨附的 helper 原始碼交叉編譯給掃地機器人端不同的 ARMv7／glibc 2.23 環境使用；repository 中不包含不透明的掃地機器人 binary。

在 repository 根目錄執行離線測試：

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile xiaomi_1c_camera/app/*.py xiaomi_1c_camera/robot/session.py
sh -n xiaomi_1c_camera/robot/supervisor.sh
```

測試使用合成影格與假的掃地機器人 API，不會連線到掃地機器人或 Home Assistant。

目前的證據與復現要求請參閱[逆向工程筆記](docs/REVERSE_ENGINEERING.md)、[驗證狀態](docs/VALIDATION.md)及[貢獻指南](CONTRIBUTING.md)。

## 授權

本 repository 的原創程式碼採用 MIT License。原廠韌體、binary、設定檔傾印、校正影像、音訊檔案、憑證及私人測試影像均刻意排除在外。
