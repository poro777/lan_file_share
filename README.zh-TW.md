# LAN DROP 區網快傳

[English](README.md) | 繁體中文

在同一個 Wi-Fi 裡，讓電腦和手機或其他電腦互傳檔案與文字。掃一下 QR Code 就能用：不用裝 App、不經過雲端、不需要帳號。

- **傳檔案**：拖曳檔案，或貼上檔案／資料夾路徑（大檔案直接分享原檔，不另外複製）。每個檔案都有自己的 QR Code。
- **上傳**：手機和其他電腦也能把檔案傳回主機。
- **傳文字**：所有裝置共用一段對話，適合傳網址、程式碼或筆記，每則都能一鍵複製。
- **語言**：依瀏覽器語言自動顯示繁體中文或英文。

## 快速開始

需要 **Python 3.10 以上**。第一次執行會建立虛擬環境並安裝一個套件（`qrcode`），所以首次需要網路。

```bash
git clone https://github.com/poro777/lan_file_share.git
cd lan_file_share
```

| 系統 | 啟動方式 |
| --- | --- |
| Windows | 雙擊 `start.bat` |
| macOS | 雙擊 `start.command`（或執行 `bash start.command`） |
| Linux | `bash start.sh` |

主機頁會開在 <http://127.0.0.1:8765>。用手機掃描頁面上的大 QR Code，或在其他電腦開啟 QR Code 下方的網址。兩台裝置需連上同一個網路。

分享期間請保持程式視窗開啟；按 `Ctrl+C` 停止。

## 啟動參數

```bash
python app.py --port 8766            # 改用其他連接埠
python app.py --ip 192.168.1.20      # 指定 QR Code 使用的區網 IP
python app.py --upload-dir ~/Inbox   # 其他裝置上傳的檔案存放位置
python app.py --no-browser           # 不自動開啟瀏覽器
```

啟動檔也能帶參數，例如 `bash start.sh --port 8766`。

## 常見問題

- **手機連不上**：讓 Python 通過防火牆（私人網路），並確認兩台裝置在同一個 Wi-Fi；訪客網路通常會阻擋裝置互連。
- **IP 不對或找不到 IP**：在主機頁切換區網 IP，或用 `--ip` 指定。

## 更多說明

路徑分享、上傳保存、有效時間、安全性與 VMware 設定等細節，請見[完整說明](docs/guide.zh-TW.md)。

執行測試：`python -m unittest`。

本程式使用 HTTP，適合在可信任的私人網路中使用。
