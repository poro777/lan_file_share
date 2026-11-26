"""Bundle portable source with executable Unix metadata, excluding local state."""
from pathlib import Path
import zipfile


def package():
    root = Path(__file__).resolve().parent
    destination = root.parent / "lan_file_share_mac.zip"
    files = [root / name for name in ("app.py", "requirements.txt", "start.command", "start.bat", "README.md", "test_app.py", "test_text.py", "package_mac.py", ".gitignore")]
    files.extend(sorted((root / "static").glob("*")))
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for source in files:
            info = zipfile.ZipInfo.from_file(source, "lan_file_share/" + source.relative_to(root).as_posix())
            info.create_system = 3
            mode = 0o100755 if source.name == "start.command" else 0o100644
            info.external_attr = mode << 16
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return destination


if __name__ == "__main__":
    print(package())
