# 區網快傳 LAN DROP

讓 **Mac、Windows 或 Linux 電腦當分享主機**。在主機的網頁選檔、拖入檔案，或貼上檔案／資料夾路徑，產生區網下載網址與 QR Code。相同 Wi-Fi／區網的手機、平板或電腦掃碼下載，不需要安裝接收端 App。

介面與 QR Code 不使用外部 CDN；首次安裝套件後，即可在沒有網際網路的區網使用。

## Mac 當主機

### 從 Git clone 執行

先安裝 Python 3.10 以上版本，在 Mac 終端機執行：

```bash
git clone <倉庫網址> lan_file_share
cd lan_file_share
./start.command
```

啟動檔會自動建立 Mac 專用虛擬環境、安裝套件並開啟管理網頁。第一次安裝需要網際網路，之後可離線使用區網分享。Git 已記錄啟動檔的執行權限；也可以用 `bash start.command` 啟動。

更新已 clone 的版本：先在原本的程式視窗按 `Control+C`，再執行 `git pull --ff-only` 與 `./start.command`。

### 從 ZIP 執行

1. 將 `lan_file_share_mac.zip` 搬到 Mac 並解壓縮。需要 Python 3.10 以上版本；沒有安裝時，可從 [Python 官方網站](https://www.python.org/downloads/macos/) 安裝。
2. 雙擊 `start.command`。首次啟動會建立獨立的 `.venv-mac` 並安裝 QR Code 套件，需要網際網路。
3. 如果提示沒有執行權限，開啟「終端機」，輸入 `bash `（包含後方空白），將 `start.command` 拖入終端機，再按 Enter 執行。也可在專案資料夾執行 `chmod +x start.command`，之後再雙擊。
4. 瀏覽器會開啟 `http://127.0.0.1:8765`，這是主機管理頁。如果沒有自動開啟，手動輸入此網址。
5. 加入檔案後，讓手機掃描產生的 QR Code。手機應開啟 `http://Mac的區網IP:8765/s/隨機權杖`，不要在手機輸入 `127.0.0.1`。
6. 保持 Mac 喚醒、終端機與網路連線開啟。關閉瀏覽器分頁不會停止服務；在終端機按 `Control+C` 可停止分享。

程式會優先使用 Mac 預設網路介面的 IPv4，再列出其他網卡。若使用 VPN 或有多張網卡，請在網頁選擇與手機相同網段的 IP。

## 貼上 Mac 檔案／資料夾路徑

1. 在 Finder 選取檔案或資料夾，按 `Option + Command + C` 複製路徑。
2. 貼入網頁的「檔案或資料夾的完整路徑」，點擊「分享路徑」。

例子：

```text
/Users/alex/Downloads/報告.pdf
/Users/alex/Desktop/旅行照片
~/Downloads/報告.pdf
```

- **單一檔案：** 直接從原始檔案提供下載，不額外複製。停止分享、連結到期、關閉程式都不會刪除原始檔案。檔案被修改、移動或刪除後，請重新分享。
- **資料夾：** 在主機暫存區建立 ZIP 快照，保留子資料夾、中文檔名與空資料夾。下載者取得一個 `.zip`。打包需時間與約一份資料夾大小的可用磁碟空間。
- 打包會略過巢狀符號連結與特殊裝置檔；一般檔案（包括隱藏檔）會包含在 ZIP 中。分享前請確認資料夾內容。
- 接受一般絕對路徑、成對引號包住的路徑、`~` 開頭的家目錄路徑與本機 `file://` 網址。路徑當成檔案名稱處理，不會當成 shell 指令執行。
- 路徑必須位於執行 Python 的主機上。這項功能由本機 Python 讀檔，因此不受瀏覽器禁止憑路徑直接讀檔的限制。
- 若 Mac 提示終端機／Python 要存取「桌面、文件、下載項目」等資料夾，需自行允許所需資料夾的存取。仍可透過瀏覽器選檔或拖入單一／多個檔案。

## Windows 當主機

1. 安裝 Python 3.10 以上版本，安裝時勾選「Add Python to PATH」。
2. 雙擊 `start.bat`，自動開啟相同的管理網頁。首次啟動會建立 `.venv` 並安裝套件。
3. 選檔、拖入檔案，或貼上 `C:\Users\你的名字\Downloads\檔案.pdf` 之類的完整路徑。

## Linux 當主機

先安裝 Python 3.10 以上版本及 venv 支援（Ubuntu / Debian 通常需安裝 `python3-venv`），在專案資料夾執行：

```bash
bash start.sh
```

啟動檔會自動建立 `.venv-linux` 並安裝套件，首次安裝需要網際網路。啟動後開啟 `http://127.0.0.1:8765` 管理頁；若瀏覽器沒有自動開啟，可手動輸入網址。在終端機按 `Ctrl+C` 停止分享。

也可執行 `chmod +x start.sh`，之後使用 `./start.sh`。啟動參數會傳給程式，例如指定區網 IP、連接埠或不自動開啟瀏覽器：

```bash
bash start.sh --ip 192.168.1.20 --port 8766 --no-browser
```

若無法偵測區網 IP，可用 `--ip` 手動指定。若 Linux 啟用防火牆，請允許接收裝置連入使用的 TCP 連接埠（預設為 8765）。

`.venv`（Windows）、`.venv-mac`（Mac）與 `.venv-linux`（Linux）分開建立。不要跨電腦搬移已建立的虛擬環境，請搬移原始檔或使用提供的 ZIP。

### VMware 裡的 Linux 找不到 IP

程式會優先讀取 Linux 網卡上的 IPv4，並將有預設路由的網卡放在前面；不需要主機名稱能解析出區網 IP。若缺少 `ip` 指令，會改試 `hostname -I`。

在 Linux 終端機執行 `ip -4 addr`，確認 `ens33`、`ens160` 或 `eth0` 等網卡有 `inet` 位址。`127.x.x.x` 是本機回環，`169.254.x.x` 是連結本機位址，不能當作一般區網分享 IP。若網卡沒有可用 IPv4，請先確認 VMware 網路介面卡已勾選「Connected」與「Connect at power on」，並確認 Linux 網路連線已啟用且取得位址。

要讓同 Wi-Fi 的手機直接存取虛擬機，請使用 **Bridged（橋接）**，橋接至主機正在使用的實體網卡。NAT 模式下，外部裝置通常不能直接連入虛擬機，需要額外設定轉送；Host-only 則用於主機與虛擬機之間的私人網路。參考 [VMware 網路模式說明](https://knowledge.broadcom.com/external/article?legacyId=1006480)。

若 Linux 有 IP，但程式仍無法自動選取，可先手動指定（請換成虛擬機實際的 IPv4）：

```bash
bash start.sh --ip 192.168.1.20
```

`--ip` 只設定分享網址使用的位址，不會替虛擬機配置網路。切換網路模式或 IP 後，請重新啟動程式。

## 網路設定與排解

- 主機與接收裝置連接相同 Wi-Fi／區網，並選擇相同網段的 IP。切換網卡選項後，QR Code 和網址會一起更新。
- Mac 若出現防火牆的連入連線詢問，允許提供服務的 Python；如果系統出現區域網路存取詢問，允許啟動程式所用的終端機／Python。程式不會自動修改權限或防火牆。
- Windows 防火牆如果詢問，允許 Python 在「私人網路」存取。
- 手機無法連線時，先在手機瀏覽器輸入完整分享網址。檢查 TCP 8765 是否允許、VPN 是否攔截區網，以及路由器是否啟用「AP／用戶端隔離」。訪客 Wi-Fi 經常不能互相連線。
- 不需要開啟路由器的連接埠轉送。主機的 IP 變更後請重新啟動程式。
- 無法自動偵測 IP 時，可以手動指定。例如在 Mac 的專案資料夾執行：

```bash
bash start.command --ip 192.168.1.20
```

- 若 8765 已被占用，可改用 `bash start.command --port 8766`；Windows 可用 `.venv\Scripts\python.exe app.py --port 8766`。

## 下載空間

管理頁上方提供「下載空間」QR Code、複製網址、開啟頁面與儲存 QR Code。掃描即可進入 `http://主機的區網IP:8765/downloads`，查看目前所有有效的分享並個別下載，包括上傳檔案、直接分享的單檔與資料夾 ZIP。

下載清單每 15 秒自動更新，也可按「重新整理」。新增的分享會出現在相同網址；到期、停止分享、原始檔案變更或遺失的項目會移除。沒有檔案時會顯示空白提示。切換管理頁的區網 IP 後，下載空間與各檔案的網址及 QR Code 都會更新。

相同區網內能連上這個網址的人，可以查看並下載所有分享中的檔案，也可直接點「上傳」選擇檔案。區網頁面不能停止分享或操作主機路徑。各檔案原有的獨立下載連結與 QR Code 繼續可用；單檔下載頁與分享已結束的頁面都提供「查看所有檔案」連結，方便前往下載空間。

## 區網上傳

手機或其他電腦可在下載空間直接點「上傳」，選擇檔案後立即依序上傳，同頁顯示進度並可取消。每個檔案完整接收後，才會加入下方下載清單，並立即更新畫面；其他裝置可重新整理查看，或等待每 15 秒的自動更新。不需要額外的上傳頁，舊的 `/uploads` 網址會轉到 `/downloads`。

- **永久保存、當次分享**：上傳檔案預設保存在 `app.py` 旁的 `uploads/<隨機代碼>/<檔名>`，同名檔案不會覆蓋。為相容 Windows／Mac／Linux，不適用於檔名的字元會替換，過長檔名會縮短；當次下載仍使用原始檔名。停止分享、到期或正常關閉程式，都不會刪除這些已完成的檔案。
- **重啟不自動分享**：分享狀態只在記憶體中，程式重啟後清單為空、舊連結失效。再次分享請在主機管理頁貼上已保存檔案的完整路徑，直接讀取同一份檔案，不再複製。管理頁及啟動終端機會顯示保存資料夾；要刪除保存檔案請在主機上操作。
- **與管理頁選檔分開**：下載空間的「上傳」會永久保存；原有 localhost 管理頁的選檔／拖入仍使用系統暫存副本，停止分享或正常關閉時會清除；貼上單檔路徑仍直接讀取原檔。
- **大檔串流**：每次最多讀取 1 MiB 並寫入硬碟，不限制為 32 位元檔案大小；開始前檢查檔案大小加上 64 MiB 的可用空間。完成時只在同一資料夾重新命名，不額外複製整份檔案。儲存磁碟及檔案系統須有足夠容量並支援檔案大小（例如 FAT32 無法存放 10 GB 單檔）。
- **中斷處理**：取消或連線中斷會清除未完成檔案，不加入分享；已完成的檔案保留。目前不支援上傳續傳，大檔傳輸時請保持手機與頁面喚醒。強制終止或斷電可能留下 `.upload-part`，確認程式已停止後可自行清除；這些檔案不會自動分享。

可用 `--upload-dir` 指定固定保存資料夾，例如 `python app.py --upload-dir "D:\LAN Uploads"` 或 `python3 app.py --upload-dir /Users/alex/LAN-Uploads`。`uploads/` 已排除於 Git，Mac 可攜 ZIP 也不會包含上傳內容。下載空間使用獨立的當次上傳權杖與來源檢查，不會公開管理權杖；能存取此服務的區網裝置皆可上傳。

## 檔案與有效時間

- 管理功能只接受分享主機的 localhost 請求，並驗證每次啟動產生的管理權杖；區網接收者可使用下載空間查看所有有效分享，也可直接使用各檔案的獨立下載連結。
- 管理頁瀏覽器選檔會串流複製到主機的系統暫存區；下載空間的上傳則永久保存到上傳資料夾。貼上單檔路徑直接提供原始檔案。下載以串流傳送，支援 HTTP Range 續傳，無須將整個大檔案載入記憶體。
- 分享狀態保存在這次執行的記憶體。正常停止程式會清除暫存副本與 ZIP；重新啟動後舊連結失效。強制終止或斷電可能留下系統暫存資料夾 `lan-file-share-*`，可在確認程式已停止後清除。
- 可選 1 小時、24 小時或直到程式關閉。到期或原始檔案變更時，在接下來的管理或下載請求中失效。已開始的下載可能繼續完成；停止分享無法收回對方已下載的副本。
- 下載連結含隨機權杖，持有連結的人可下載該檔案。服務使用 HTTP，適合可信任的私人區網。

## 手動啟動與測試

Mac：

```bash
python3 -m venv .venv-mac
.venv-mac/bin/python -m pip install -r requirements.txt
.venv-mac/bin/python app.py
.venv-mac/bin/python -m unittest -v
```

Windows：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
.venv\Scripts\python.exe -m unittest -v
```

不自動開啟瀏覽器：在啟動參數加上 `--no-browser`。

產生不含虛擬環境的 Mac 可攜 ZIP：`python package_mac.py`。ZIP 保留 `start.command` 的 Unix 執行權限。

此版本在 Windows 與 Ubuntu WSL 上執行 HTTP 整合測試，Linux 與 macOS 網卡偵測包含模擬系統輸出測試；尚未在 VMware 或 Mac 實機驗證。使用 Python 標準庫提供服務；QR Code 使用 [python-qrcode](https://pypi.org/project/qrcode/)。
