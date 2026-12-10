# build_zip.py — сборка релизного zip прямо в папке проекта.
# Запуск: py -3 build_zip.py [suffix] | py -3 build_zip.py --release
# Результат:
#   dev:     Target/script.elementum.torrentapi-<version>-<suffix>.zip (rN)
#   release: Target/script.elementum.torrentapi-<version>.zip (без суффикса)
# (первая запись — папка аддона, требование Kodi AddonInstaller.cpp).
# Версия читается из addon.xml (не хардкод).
#
# Для dev-сборок суффикс обязателен в имени: Kodi кэширует архивы по URL zip, и
# кэш не инвалидируется mtime. Без суффикса второй билд с тем же именем — это
# «старый» архив для Kodi. Если суффикс не передан, берется следующий rN по
# уже собранным архивам в Target/ (r1, r2, ...).
# --release даёт продакшен-имя без суффикса и не увеличивает счётчик rN.
import json
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
ADDON_ID = "script.elementum.torrentapi"

# сколько архивов держать в Target/ — это артефакт сборки, не хранилище
KEEP_ARCHIVES = 10

# счётчик суффикса живёт отдельно от Target/: prune и ручная очистка Target/
# не должны возвращать номер, который Kodi уже видел под этим URL
COUNTER_FILE = ".build_number"


def next_suffix():
    """Next rN. Explicit arg wins; otherwise the counter, then Target/ as a fallback."""
    used = [0]
    if os.path.isfile(COUNTER_FILE):
        try:
            with open(COUNTER_FILE, encoding="utf-8") as counter:
                used.append(int(counter.read().strip()))
        except ValueError:
            pass

    target = os.path.join(ROOT, "Target")
    if os.path.isdir(target):
        pattern = re.compile(rf"{re.escape(ADDON_ID)}-[0-9.]+-r(\d+)\.zip")
        for fn in os.listdir(target):
            match = pattern.match(fn)
            if match:
                used.append(int(match.group(1)))

    number = max(used) + 1
    try:
        with open(COUNTER_FILE, "w", encoding="utf-8") as counter:
            counter.write(f"{number}\n")
    except OSError:
        pass
    return f"r{number}"


def prune_target(keep=KEEP_ARCHIVES):
    target = os.path.join(ROOT, "Target")
    if not os.path.isdir(target):
        return
    # Only dev rN archives are pruned; production <id>-<version>.zip stays.
    dev_archive = re.compile(rf"^{re.escape(ADDON_ID)}-[0-9.]+-r\d+\.zip$")
    archives = [os.path.join(target, fn) for fn in os.listdir(target)
                if dev_archive.match(fn)]
    archives.sort(key=os.path.getmtime, reverse=True)
    for path in archives[keep:]:
        try:
            os.remove(path)
        except OSError:
            pass


with open(os.path.join(ROOT, "addon.xml"), encoding="utf-8") as stream:
    match = re.search(r'<addon\b[^>]*\bversion="([^"]+)"', stream.read())
    if not match:
        raise SystemExit("build_zip: no version attribute in addon.xml")
    VERSION = match.group(1)

args = sys.argv[1:]
if "--release" in args:
    suffix = ""
else:
    suffix = args[0] if args else next_suffix()
name = f"{ADDON_ID}-{VERSION}-{suffix}.zip" if suffix else f"{ADDON_ID}-{VERSION}.zip"
OUT = os.path.join(ROOT, "Target", name)

with open(os.path.join(ROOT, "build_exclusions.json"), encoding="utf-8") as stream:
    _EXCLUSIONS = json.load(stream)
EXCLUDE_DIRS = frozenset(_EXCLUSIONS["dirs"])
EXCLUDE_FILES = frozenset(_EXCLUSIONS["files"])

if not os.path.isdir(os.path.join(ROOT, "Target")):
    os.mkdir(os.path.join(ROOT, "Target"))

def entry_info(path, arcname):
    """ZipInfo with the metadata the Windows builder writes.

    A Linux builder stamps entries as Unix (create_system=3, 0644); the
    archive has to look the same whichever machine built it.
    """
    info = zipfile.ZipInfo.from_file(path, arcname)
    info.create_system = 0
    info.external_attr = 0x81B60000
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    # папка аддона первой записью — требование Kodi (AddonInstaller.cpp)
    folder = zipfile.ZipInfo(ADDON_ID + "/")
    folder.create_system = 0
    zf.writestr(folder, b"")
    for dirpath, dirnames, filenames in os.walk(ROOT):
        # dirnames сортируются тоже: os.walk зависит от ФС, архив должен быть
        # детерминированным
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
        for fn in sorted(filenames):
            if fn in EXCLUDE_FILES:
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, ROOT).replace("\\", "/")
            with open(full, "rb") as stream:
                data = stream.read()
            zf.writestr(entry_info(full, ADDON_ID + "/" + rel), data,
                        compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

print(f"OK: {OUT} ({os.path.getsize(OUT)} bytes)")
prune_target()
print(f"OK: Target keeps the last {KEEP_ARCHIVES} archives")
