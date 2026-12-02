# LAN DROP

English | [繁體中文](README.zh-TW.md)

Share files and text between your computer and any phone or PC on the same Wi-Fi. Scan a QR code and go. There's no app to install, no cloud, and no account.

- **Files:** drag in a file, or paste a file or folder path (large files are shared directly, without copying). Each file gets its own QR code.
- **Uploads:** phones and other PCs can upload files back to the host.
- **Text:** a shared conversation for links, snippets and notes, with one-click copy.
- **Languages:** Traditional Chinese or English, picked from the browser's language.

## Quick start

Requires **Python 3.10+**. The first run creates a virtual environment and installs one dependency (`qrcode`), so it needs internet once.

```bash
git clone https://github.com/poro777/lan_file_share.git
cd lan_file_share
```

| OS | Run |
| --- | --- |
| Windows | Double-click `start.bat` |
| macOS | Double-click `start.command` (or `bash start.command`) |
| Linux | `bash start.sh` |

The host page opens at <http://127.0.0.1:8765>. Scan the big QR code with your phone, or open the address shown under it on another computer. Both devices must be on the same network.

Keep the window open while sharing; press `Ctrl+C` to stop.

## Options

```bash
python app.py --port 8766          # use another port
python app.py --ip 192.168.1.20    # set the LAN IP shown in QR codes
python app.py --upload-dir ~/Inbox  # where uploads from other devices are saved
python app.py --no-browser         # don't open the browser automatically
```

The start scripts pass these options through, e.g. `bash start.sh --port 8766`.

## Troubleshooting

- **Phone can't connect:** allow Python through the firewall on private networks, and check that both devices are on the same Wi-Fi (guest networks often block this).
- **Wrong or no IP:** pick the right one in the host page, or start with `--ip`.

## More

The full guide covers paths, uploads, expiry, security notes and VMware setup. It's in Chinese: [docs/guide.zh-TW.md](docs/guide.zh-TW.md).

Run the tests with `python -m unittest`.

The app uses HTTP and is meant for trusted private networks.
