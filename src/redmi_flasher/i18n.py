"""Tiny two-language message catalogue (ru / en). No gettext, no external files.

Usage::

    from .i18n import t, set_lang, detect_lang
    set_lang("ru")
    print(t("err.device_not_found"))
    print(t("log.block_progress", part="Code", k=1, n=222))
"""

import locale
import os
import sys

_LANG = "en"

EN = {
    # ---- errors -------------------------------------------------------------------------
    "err.other": "Unexpected error: {detail}",
    "err.device_not_found": (
        "Redmi PC Speaker not found. Plug it in with a USB cable (charge-only cables do not work) "
        "and run `redmi-flasher detect` again."
    ),
    "err.bootloader_driver": (
        "The speaker's bootloader (USB 0000:2244) is bound to driver '{driver}', which this tool cannot use. "
        "Open Device Manager, right-click the device (it has a yellow mark or sits under 'Universal Serial Bus devices'), "
        "choose 'Uninstall device' and tick 'Attempt to remove the driver', then replug the speaker. "
        "Windows will then install the standard HID driver automatically."
    ),
    "err.firmware": "Firmware error: {detail}",
    "err.fw_not_mvax": "this is not an .mvax firmware file (bad magic)",
    "err.fw_crc": "file CRC mismatch: file says {file_crc:#06x}, calculated {calc_crc:#06x}",
    "err.fw_no_code": "the file has no Code section (id 2)",
    "err.fw_no_flashboot": "the Code section has no FlashBoot (this file cannot be flashed with this tool)",
    "err.fw_no_app": "the Code section has no application code after FlashBoot",
    "err.fw_sha": "SHA-256 mismatch for {name}: expected {expected}, got {actual}",
    "err.fw_zip_sha": "the official archive has an unexpected SHA-256: expected {expected}, got {actual}",
    "err.fw_missing_in_zip": "no .mvax matching {kind} was found in the official archive",
    "err.fw_download": "could not download the official archive: {detail}",
    "err.fw_read": "cannot read {path}: {detail}",
    "err.device_lost": (
        "The speaker disappeared from USB during flashing ({detail}). Nothing is broken - it stays in the bootloader, "
        "just run the flash again."
    ),
    "err.not_started": (
        "Firmware is written and confirmed, but the speaker did not come back in audio mode within {seconds} s. "
        "Unplug and plug the USB cable again, then run `redmi-flasher detect`."
    ),
    "err.plan_no_response": "the bootloader did not answer the plan packet (cxxx). It may have rebooted into audio mode - run the flash again.",
    "err.bootloader_gone": "the speaker's bootloader (USB 0000:2244) is not present",
    "err.flashboot": (
        "The bootloader asked to rewrite FlashBoot. This tool never touches FlashBoot, so it stopped before erasing anything."
    ),
    "err.bad_blocks": "{part}: {count} blocks in a row were not confirmed by the bootloader - stopping.",
    "err.unconfirmed": "{part}: {count} blocks were not confirmed by the bootloader.",
    "err.send_failed": "could not send {what} after {attempts} attempts",
    "err.stopped": "Stopped by the user.",
    "err.jump_timeout": "the speaker did not enter bootloader mode (USB 0000:2244) within {seconds:.1f} s.",
    "err.jump_rejected": "the speaker did not acknowledge the bootloader command (feature response {response}).",
    "err.jump_open": "cannot open the speaker's vendor HID interface (MI_04): {detail}",
    "err.no_bootloader_for_diag": (
        "The speaker is in normal (audio) mode. Diagnostics of the bootloader only works while it is in bootloader mode; "
        "run `redmi-flasher diag --jump` to restart it into the bootloader first (this interrupts audio playback)."
    ),
    "err.rename_no_target": "no Windows audio endpoint with '{keyword}' in its name was found.",
    "err.rename_access": "Windows denied access to the audio endpoint registry key ({key}).",
    "err.rename_name": "The new name must not be empty and must be at most 63 characters long.",
    "err.platform": "This tool works on Windows only.",
    "err.transport": "cannot open the bootloader transport ({detail}).",
    "err.interrupted": "Interrupted.",

    # ---- summary of the firmware file ---------------------------------------------------
    "fw.summary_file": "File: {name}  ({size} bytes), CRC16 {crc:#06x} - OK",
    "fw.summary_sections": "Sections: {sections}",
    "fw.summary_flashboot": "FlashBoot: {length:#x} bytes (never rewritten), application code starts at {app_off:#x}",
    "fw.summary_code": "Code to write: {length:#x} bytes = {blocks} blocks of 4 KiB, encrypted: {enc}",
    "fw.summary_const": "Const to write: {length:#x} bytes = {blocks} blocks, address {addr:#x}",
    "fw.yes": "yes",
    "fw.no": "no",
    "fw.kind.noremind": "without startup voice (official, no-remind)",
    "fw.kind.remind": "with startup voice (official, remind)",
    "fw.kind.file": "custom file",
    "fw.source.official": "official Xiaomi archive",
    "fw.source.file": "local file",

    # ---- informative log ----------------------------------------------------------------
    "log.run_header": "redmi-flasher {version} | command: {command}",
    "log.state_app": "Speaker is in audio mode (USB 2717:5086): {instance}",
    "log.state_boot": "Speaker is in bootloader mode (USB 0000:2244), driver: {driver}, transport: {transport}",
    "log.state_absent": "Speaker is not connected (neither 2717:5086 nor 0000:2244 found)",
    "log.jump_send": "Sending the bootloader command (HID feature report 00 AA 00 ...) to MI_04...",
    "log.jump_ack": "Bootloader command acknowledged (response {response}); waiting for USB 0000:2244...",
    "log.jump_ok": "Speaker entered bootloader mode in {seconds:.2f} s.",
    "log.jump_skip": "Speaker is already in bootloader mode.",
    "log.jump_idle_hint": (
        "Note: the bootloader returns to audio mode on its own if it receives no commands; flashing starts immediately."
    ),
    "log.transport_open": "Opened bootloader: {instance} (driver {driver}, transport {transport}).",
    "log.plan_sent": "Sending the flash plan (cxxx)...",
    "log.plan_answer": "  answer: {head} -> the bootloader asks to write: {need}",
    "log.plan_nothing": "nothing",
    "log.plan_bad_magic": "  note: the answer does not start with cxxx",
    "log.part_start": "Part {part}: {length:#x} bytes, {blocks} blocks. Erase command...",
    "log.erase_wait": "  {why}: waiting {ms} ms, the USB bus stays silent",
    "log.progress": "  {part}: {k}/{n} blocks, {elapsed:.1f} s, unconfirmed: {bad}",
    "log.block_unconfirmed": "  block {block}: the bootloader did NOT confirm the write (answer {answer})",
    "log.part_done": "Part {part} is written and confirmed by the bootloader.",
    "log.pause_code": "Pause after Code, as in the vendor tool: waiting {ms} ms, the USB bus stays silent",
    "log.reopen": "Reopening the bootloader ({why})...",
    "log.reopen_failed": "  open: {detail}",
    "log.final_sent": "Sending completion (upinfo/ok)...",
    "log.final_gone": "  the speaker rebooted right after completion - this is normal",
    "log.checking": "checking the speaker",
    "log.diag_int_before": "Interrupt IN before the command: ok={ok} err={err} {n} bytes",
    "log.diag_set": "SET_REPORT cxxx: ok={ok} err={err} n={n} {ms:.1f} ms",
    "log.diag_int_after": "Interrupt IN after cxxx: ok={ok} err={err} {n} bytes [{head}]",
    "log.diag_get": "GET_REPORT (timeout {timeout} ms): ok={ok} err={err} n={n} {ms:.1f} ms, data={got} [{head}]",
    "log.diag_yes": "yes",
    "log.diag_no": "no",
    "log.diag_retry": "  resending cxxx",
    "log.diag_done": "Diagnostics finished (nothing was written to flash): transport {transport}, read channel {channel}, plan answer [{head}], bootloader asks to write: {need}",
    "log.wait_boot": "Waiting for the speaker to start in audio mode (USB 2717:5086), up to {seconds} s...",
    "log.ready": "DONE: the speaker started in audio mode ({instance}).",
    "log.bootloader_stays": "The speaker is still in bootloader mode: the firmware is written, but it did not start. See the log.",
    "log.not_appeared": "The speaker did not appear within {seconds} s. Replug its USB cable.",
    "log.retry_send": "  resend {what}: attempt {attempt} failed ({err}, {ms:.0f} ms)",
    "log.retry_read": "  {what}: no answer within {timeout} ms, reading again",
    "log.fw_source": "Firmware: {kind} ({source}) -> {path}, sha256 {sha}",
    "log.fw_downloading": "Downloading the official Xiaomi archive ({size:.1f} MB)...",
    "log.fw_download_progress": "  downloaded {done:.1f} / {total:.1f} MB",
    "log.fw_zip_ok": "Official archive SHA-256 verified: {sha}",
    "log.fw_zip_changed": (
        "Warning: the official archive SHA-256 changed ({actual}, expected {expected}); "
        "looking for the firmware by its own SHA-256..."
    ),
    "log.fw_extracted": "Extracted from the archive: {entry} -> sha256 {sha}",
    "log.fw_cache_hit": "Using cached firmware: {path}",
    "log.fw_file": "Using local firmware file: {path}",
    "log.rename_found": "Found Windows audio endpoint: {side} {guid} = '{name}'",
    "log.rename_done": "Renamed {side} {guid}: '{old}' -> '{new}'",
    "log.rename_replug": "The new name is applied after the speaker reconnects (unplug/plug the USB cable).",
    "log.rename_dry": "Dry run: would rename {side} {guid}: '{old}' -> '{new}'",
    "log.rename_note": (
        "Flashing does not change the device name reported by the firmware ('Redmi 电脑音箱' stays in the USB descriptor). "
        "This only changes how Windows displays the device."
    ),
    "log.done": "All done in {seconds:.1f} s.",

    # ---- GUI ----------------------------------------------------------------------------
    "ui.title": "Redmi PC Speaker - firmware flasher",
    "ui.header": "Redmi 电脑音箱 (Redmi PC Speaker) - startup voice flasher",
    "ui.status_label": "Speaker:",
    "ui.status_checking": "looking for the speaker...",
    "ui.status_app": "in audio mode (2717:5086) - ready to flash",
    "ui.status_boot_hid": "in bootloader mode (0000:2244), driver HidUsb - ready to flash, no driver needed",
    "ui.status_boot_winusb": "in bootloader mode (0000:2244), driver WinUSB - ready to flash",
    "ui.status_boot_other": "in bootloader mode (0000:2244), driver {driver} - remove this driver in Device Manager, then replug",
    "ui.status_absent": "not found - connect the speaker with a USB cable",
    "ui.fw_label": "Firmware:",
    "ui.fw_noremind": "Without startup voice (official)",
    "ui.fw_remind": "With startup voice (factory)",
    "ui.fw_file": "Custom file...",
    "ui.browse": "Browse...",
    "ui.flash": "FLASH",
    "ui.rename": "Rename in Windows...",
    "ui.open_logs": "Open logs folder",
    "ui.logs_hint": "Detailed log of every USB packet: {path}",
    "ui.eta": "{percent:.0f}%  {text}  -  about {eta} left",
    "ui.eta_unknown": "{percent:.0f}%  {text}",
    "ui.remaining": "{seconds}",
    "ui.time_min": "{m} min {s} s",
    "ui.time_sec": "{s} s",
    "ui.show_log": "Show detailed log",
    "ui.hide_log": "Hide detailed log",
    "ui.downloading": "Downloading the official firmware...",
    "ui.preparing": "Preparing...",
    "ui.choose_file": "Choose a firmware file first (.mvax).",
    "ui.dont_unplug": "Do not unplug the speaker until flashing finishes!",
    "ui.confirm_title": "Flashing",
    "ui.confirm_app": (
        "The speaker is playing audio right now. Flashing will reboot it into the bootloader and audio will stop for about 2 minutes.\n\n"
        "Flash {name} now?"
    ),
    "ui.confirm_boot": "Write {name} to the speaker?\n\nDo not unplug it until flashing finishes.",
    "ui.success_title": "Done",
    "ui.success_text": "Firmware is written. The speaker started in audio mode.",
    "ui.replug_title": "Replug the USB cable",
    "ui.replug_text": "The firmware is written, but the speaker did not restart by itself.\nUnplug and plug the USB cable again.",
    "ui.error_title": "Flashing failed",
    "ui.rename_title": "Rename in Windows",
    "ui.rename_prompt": "New name for the speaker in Windows (applied after replug):",
    "ui.rename_done_title": "Renamed",
    "ui.rename_done_text": "Windows will show the new name after the speaker reconnects (unplug/plug the USB cable).",
    "ui.rename_fail_title": "Rename failed",
    "ui.rename_boot_note": "Rename works in audio mode only (the speaker must be connected as 2717:5086).",
    "ui.busy": "Flashing is in progress, please wait.",
    "ui.lang": "Language",
    "ui.file_title": "Choose an .mvax firmware file",
    "ui.hint.2": "Connect the speaker with a USB cable (not a charge-only one) and try again.",
    "ui.hint.3": "Remove the third-party driver for 0000:2244 in Device Manager (Uninstall device + remove driver), then replug.",
    "ui.hint.4": "The firmware file is damaged or not an .mvax file. Pick another file.",
    "ui.hint.5": "The speaker dropped off the USB bus. It is safe: reconnect it and press FLASH again.",
    "ui.hint.6": "Unplug and plug the USB cable, then press FLASH again (or check the speaker state).",
    "ui.hint.1": "See the detailed log below.",
    "ui.error_line": "ERROR: {message}",
    "ui.stopped": "Stopped.",
}

RU = {
    "err.other": "Непредвиденная ошибка: {detail}",
    "err.device_not_found": (
        "Колонка Redmi не найдена. Подключите её USB-кабелем (кабель «только зарядка» не подойдёт) "
        "и снова запустите `redmi-flasher detect`."
    ),
    "err.bootloader_driver": (
        "Загрузчик колонки (USB 0000:2244) привязан к драйверу «{driver}», с которым эта программа не умеет работать. "
        "Откройте Диспетчер устройств, щёлкните по устройству правой кнопкой (оно с жёлтым значком или в разделе "
        "«Устройства USB»), выберите «Удалить устройство» и отметьте «Удалить программу драйвера», затем переподключите колонку. "
        "Windows сама поставит стандартный драйвер HID."
    ),
    "err.firmware": "Ошибка файла прошивки: {detail}",
    "err.fw_not_mvax": "это не файл .mvax (неверная сигнатура)",
    "err.fw_crc": "CRC файла не сходится: в файле {file_crc:#06x}, посчитано {calc_crc:#06x}",
    "err.fw_no_code": "в файле нет раздела Code (id 2)",
    "err.fw_no_flashboot": "в разделе Code нет FlashBoot — такой файл этим инструментом не шьётся",
    "err.fw_no_app": "в разделе Code после FlashBoot нет прикладного кода",
    "err.fw_sha": "SHA-256 не совпадает для {name}: ожидалось {expected}, получено {actual}",
    "err.fw_zip_sha": "SHA-256 официального архива неожиданный: ожидалось {expected}, получено {actual}",
    "err.fw_missing_in_zip": "в официальном архиве не найден .mvax для {kind}",
    "err.fw_download": "не удалось скачать официальный архив: {detail}",
    "err.fw_read": "не удалось прочитать {path}: {detail}",
    "err.device_lost": (
        "Колонка пропала с USB во время прошивки ({detail}). Ничего не сломано — она остаётся в загрузчике, "
        "просто запустите прошивку ещё раз."
    ),
    "err.not_started": (
        "Прошивка записана и подтверждена, но колонка не вернулась в рабочий режим за {seconds} с. "
        "Переподключите USB-кабель и запустите `redmi-flasher detect`."
    ),
    "err.plan_no_response": "загрузчик не ответил на план прошивки (cxxx). Возможно, он уже перезагрузился в рабочий режим — запустите прошивку ещё раз.",
    "err.bootloader_gone": "загрузчик колонки (USB 0000:2244) не найден",
    "err.flashboot": (
        "Загрузчик просит перезаписать FlashBoot. Эта программа никогда не трогает FlashBoot, поэтому остановилась, ничего не стирая."
    ),
    "err.bad_blocks": "{part}: {count} блока подряд без подтверждения — останавливаюсь.",
    "err.unconfirmed": "{part}: {count} блоков без подтверждения.",
    "err.send_failed": "не удалось отправить {what} за {attempts} попыток",
    "err.stopped": "Остановлено пользователем.",
    "err.jump_timeout": "колонка не перешла в режим загрузчика (USB 0000:2244) за {seconds:.1f} с.",
    "err.jump_rejected": "колонка не подтвердила команду перехода в загрузчик (ответ {response}).",
    "err.jump_open": "не удалось открыть vendor HID-интерфейс колонки (MI_04): {detail}",
    "err.no_bootloader_for_diag": (
        "Колонка в рабочем (звуковом) режиме. Диагностика загрузчика возможна только в режиме загрузчика; "
        "запустите `redmi-flasher diag --jump`, чтобы сначала перевести её в загрузчик (звук при этом прервётся)."
    ),
    "err.rename_no_target": "в Windows не найдена аудио-точка, в имени которой есть «{keyword}».",
    "err.rename_access": "Windows не дал доступ к разделу реестра аудио-точки ({key}).",
    "err.rename_name": "Имя не должно быть пустым и должно быть не длиннее 63 символов.",
    "err.platform": "Эта программа работает только в Windows.",
    "err.transport": "не удалось открыть транспорт загрузчика ({detail}).",
    "err.interrupted": "Прервано.",

    "fw.summary_file": "Файл: {name}  ({size} байт), CRC16 {crc:#06x} — OK",
    "fw.summary_sections": "Разделы: {sections}",
    "fw.summary_flashboot": "FlashBoot: {length:#x} байт (не перезаписывается), прикладной код с {app_off:#x}",
    "fw.summary_code": "Code к записи: {length:#x} байт = {blocks} блоков по 4 КиБ, шифрование: {enc}",
    "fw.summary_const": "Const к записи: {length:#x} байт = {blocks} блоков, адрес {addr:#x}",
    "fw.yes": "да",
    "fw.no": "нет",
    "fw.kind.noremind": "без голосового приветствия (официальная, no-remind)",
    "fw.kind.remind": "с голосовым приветствием (заводская, remind)",
    "fw.kind.file": "свой файл",
    "fw.source.official": "официальный архив Xiaomi",
    "fw.source.file": "локальный файл",

    "log.run_header": "redmi-flasher {version} | команда: {command}",
    "log.state_app": "Колонка в рабочем режиме (USB 2717:5086): {instance}",
    "log.state_boot": "Колонка в режиме загрузчика (USB 0000:2244), драйвер: {driver}, транспорт: {transport}",
    "log.state_absent": "Колонка не подключена (не найдено ни 2717:5086, ни 0000:2244)",
    "log.jump_send": "Отправляю команду перехода в загрузчик (HID feature 00 AA 00 ...) в MI_04…",
    "log.jump_ack": "Команда принята (ответ {response}); жду USB 0000:2244…",
    "log.jump_ok": "Колонка перешла в режим загрузчика за {seconds:.2f} с.",
    "log.jump_skip": "Колонка уже в режиме загрузчика.",
    "log.jump_idle_hint": (
        "Примечание: без команд загрузчик сам возвращается в рабочий режим, поэтому прошивка начинается сразу."
    ),
    "log.transport_open": "Открыт загрузчик: {instance} (драйвер {driver}, транспорт {transport}).",
    "log.plan_sent": "Отправляю план прошивки (cxxx)…",
    "log.plan_answer": "  ответ: {head} → загрузчик просит записать: {need}",
    "log.plan_nothing": "ничего",
    "log.plan_bad_magic": "  внимание: ответ начинается не с cxxx",
    "log.part_start": "Раздел {part}: {length:#x} байт, {blocks} блоков. Команда стирания…",
    "log.erase_wait": "  {why}: жду {ms} мс, шина молчит",
    "log.progress": "  {part}: {k}/{n} блоков, {elapsed:.1f} с, ошибок подтверждения: {bad}",
    "log.block_unconfirmed": "  блок {block}: загрузчик НЕ подтвердил запись (ответ {answer})",
    "log.part_done": "Раздел {part} записан и подтверждён загрузчиком.",
    "log.pause_code": "Пауза после Code, как у заводской утилиты: жду {ms} мс, шина молчит",
    "log.reopen": "Переоткрываю загрузчик ({why})…",
    "log.reopen_failed": "  open: {detail}",
    "log.final_sent": "Отправляю завершение (upinfo/ok)…",
    "log.final_gone": "  колонка ушла в перезагрузку сразу после завершения — это нормально",
    "log.checking": "проверяю запуск колонки",
    "log.diag_int_before": "Interrupt IN до команды: ok={ok} err={err} {n} байт",
    "log.diag_set": "SET_REPORT cxxx: ok={ok} err={err} n={n} {ms:.1f} мс",
    "log.diag_int_after": "Interrupt IN после cxxx: ok={ok} err={err} {n} байт [{head}]",
    "log.diag_get": "GET_REPORT (таймаут {timeout} мс): ok={ok} err={err} n={n} {ms:.1f} мс, данные={got} [{head}]",
    "log.diag_yes": "да",
    "log.diag_no": "нет",
    "log.diag_retry": "  повторяю SET_REPORT cxxx",
    "log.diag_done": "Диагностика завершена (во флеш ничего не писалось): транспорт {transport}, канал чтения {channel}, ответ на план [{head}], загрузчик просит записать: {need}",
    "log.wait_boot": "Жду, пока колонка загрузится в рабочем режиме (USB 2717:5086), до {seconds} с…",
    "log.ready": "ГОТОВО: колонка запустилась в рабочем режиме ({instance}).",
    "log.bootloader_stays": "Колонка осталась в загрузчике. Прошивка записана, но не стартовала — смотрите лог.",
    "log.not_appeared": "Колонка не появилась за {seconds} с. Переподключите её по USB.",
    "log.retry_send": "  повтор отправки {what}: попытка {attempt} не прошла ({err}, {ms:.0f} мс)",
    "log.retry_read": "  {what}: ответ не пришёл за {timeout} мс, читаю ещё раз",
    "log.fw_source": "Прошивка: {kind} ({source}) → {path}, sha256 {sha}",
    "log.fw_downloading": "Скачиваю официальный архив Xiaomi ({size:.1f} МБ)…",
    "log.fw_download_progress": "  скачано {done:.1f} / {total:.1f} МБ",
    "log.fw_zip_ok": "SHA-256 официального архива подтверждён: {sha}",
    "log.fw_zip_changed": (
        "Внимание: SHA-256 официального архива изменился ({actual}, ожидался {expected}); "
        "ищу прошивку по её собственному SHA-256…"
    ),
    "log.fw_extracted": "Извлечено из архива: {entry} → sha256 {sha}",
    "log.fw_cache_hit": "Беру прошивку из кэша: {path}",
    "log.fw_file": "Использую локальный файл прошивки: {path}",
    "log.rename_found": "Найдена аудио-точка Windows: {side} {guid} = «{name}»",
    "log.rename_done": "Переименовано {side} {guid}: «{old}» → «{new}»",
    "log.rename_replug": "Новое имя применится после переподключения колонки (выдерните и вставьте USB-кабель).",
    "log.rename_dry": "Пробный запуск: переименовал бы {side} {guid}: «{old}» → «{new}»",
    "log.rename_note": (
        "Прошивка не меняет название устройства в прошивке («Redmi 电脑音箱» остаётся в USB-дескрипторе). "
        "Здесь меняется только отображаемое имя в Windows."
    ),
    "log.done": "Готово за {seconds:.1f} с.",

    "ui.title": "Redmi PC Speaker — прошивальщик",
    "ui.header": "Redmi 电脑音箱 (Redmi PC Speaker) — смена голосового приветствия",
    "ui.status_label": "Колонка:",
    "ui.status_checking": "ищу колонку…",
    "ui.status_app": "в рабочем режиме (2717:5086) — можно шить",
    "ui.status_boot_hid": "в режиме загрузчика (0000:2244), драйвер HidUsb — можно шить, драйвер не нужен",
    "ui.status_boot_winusb": "в режиме загрузчика (0000:2244), драйвер WinUSB — можно шить",
    "ui.status_boot_other": "в режиме загрузчика (0000:2244), драйвер {driver} — удалите его в Диспетчере устройств и переподключите колонку",
    "ui.status_absent": "не найдена — подключите колонку USB-кабелем",
    "ui.fw_label": "Прошивка:",
    "ui.fw_noremind": "Без голосового приветствия (официальная)",
    "ui.fw_remind": "С приветствием (заводская)",
    "ui.fw_file": "Свой файл…",
    "ui.browse": "Выбрать…",
    "ui.flash": "ПРОШИТЬ",
    "ui.rename": "Переименовать в Windows…",
    "ui.open_logs": "Открыть папку логов",
    "ui.logs_hint": "Подробный журнал каждого USB-пакета: {path}",
    "ui.eta": "{percent:.0f}%  {text}  —  осталось ~{eta}",
    "ui.eta_unknown": "{percent:.0f}%  {text}",
    "ui.remaining": "{seconds}",
    "ui.time_min": "{m} мин {s} с",
    "ui.time_sec": "{s} с",
    "ui.show_log": "Показать подробный журнал",
    "ui.hide_log": "Скрыть подробный журнал",
    "ui.downloading": "Скачиваю официальную прошивку…",
    "ui.preparing": "Подготовка…",
    "ui.choose_file": "Сначала выберите файл прошивки (.mvax).",
    "ui.dont_unplug": "Не отключайте колонку до конца прошивки!",
    "ui.confirm_title": "Прошивка",
    "ui.confirm_app": (
        "Колонка сейчас работает (играет звук). Прошивка перезагрузит её в загрузчик, звук пропадёт примерно на 2 минуты.\n\n"
        "Прошить «{name}»?"
    ),
    "ui.confirm_boot": "Записать «{name}» в колонку?\n\nНе отключайте колонку до конца.",
    "ui.success_title": "Готово",
    "ui.success_text": "Прошивка записана. Колонка запустилась в рабочем режиме.",
    "ui.replug_title": "Переподключите USB-кабель",
    "ui.replug_text": "Прошивка записана, но колонка не перезапустилась сама.\nВыдерните и вставьте USB-кабель ещё раз.",
    "ui.error_title": "Прошивка не удалась",
    "ui.rename_title": "Переименовать в Windows",
    "ui.rename_prompt": "Новое имя колонки в Windows (применится после переподключения):",
    "ui.rename_done_title": "Переименовано",
    "ui.rename_done_text": "Windows покажет новое имя после переподключения колонки (выдерните и вставьте USB-кабель).",
    "ui.rename_fail_title": "Не удалось переименовать",
    "ui.rename_boot_note": "Переименование работает только в рабочем режиме (колонка должна быть видна как 2717:5086).",
    "ui.busy": "Идёт прошивка, подождите.",
    "ui.lang": "Язык",
    "ui.file_title": "Выберите файл прошивки .mvax",
    "ui.hint.2": "Подключите колонку USB-кабелем (не «только зарядка») и попробуйте снова.",
    "ui.hint.3": "Удалите сторонний драйвер для 0000:2244 в Диспетчере устройств (Удалить устройство + удалить драйвер) и переподключите колонку.",
    "ui.hint.4": "Файл прошивки повреждён или это не .mvax. Выберите другой файл.",
    "ui.hint.5": "Колонка пропала с шины USB. Это безопасно: переподключите её и нажмите «Прошить» ещё раз.",
    "ui.hint.6": "Выдерните и вставьте USB-кабель, затем нажмите «Прошить» ещё раз (или проверьте состояние колонки).",
    "ui.hint.1": "Подробности — в журнале ниже.",
    "ui.error_line": "ОШИБКА: {message}",
    "ui.stopped": "Остановлено.",
}

_CATALOG = {"en": EN, "ru": RU}
LANGUAGES = tuple(_CATALOG)


def detect_lang():
    """Russian UI on Russian Windows, English everywhere else."""
    env = os.environ.get("REDMI_FLASHER_LANG", "").strip().lower()
    if env in _CATALOG:
        return env
    try:
        import ctypes
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        if lang_id == 0x19:
            return "ru"
        return "en"
    except Exception:
        pass
    try:
        loc = (locale.getlocale()[0] or "") + (os.environ.get("LANG", ""))
        return "ru" if loc.lower().startswith("ru") else "en"
    except Exception:
        return "en"


def set_lang(lang):
    global _LANG
    if lang:
        lang = lang.lower()[:2]
        if lang in _CATALOG:
            _LANG = lang
    return _LANG


def get_lang():
    return _LANG


def t(message_key, **kw):
    """Translate message_key, formatting {placeholders}. (The parameter is not called ``key`` because some
    messages have a placeholder named ``{key}``.)"""
    table = _CATALOG.get(_LANG, EN)
    s = table.get(message_key)
    if s is None:
        s = EN.get(message_key, message_key)
    if kw:
        try:
            return s.format(**kw)
        except (KeyError, IndexError, ValueError):
            return s
    return s
