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
    "ui.title": "Redmi PC Speaker - Firmware Utility",
    "ui.header": "Redmi 电脑音箱 (Redmi PC Speaker) - Startup Voice Firmware Utility",
    "ui.status_label": "Speaker:",
    "ui.status_checking": "Searching for the speaker...",
    "ui.status_app": "Audio mode (2717:5086) - ready for flashing",
    "ui.status_boot_hid": "Bootloader mode (0000:2244), driver HidUsb - ready for flashing, no additional driver required",
    "ui.status_boot_winusb": "Bootloader mode (0000:2244), driver WinUSB - ready for flashing",
    "ui.status_boot_other": "Bootloader mode (0000:2244), driver {driver} - remove this driver in Device Manager, then reconnect the speaker",
    "ui.status_absent": "Not found - connect the speaker with a USB data cable",
    "ui.fw_label": "Firmware:",
    "ui.fw_noremind": "Without startup voice (official firmware)",
    "ui.fw_remind": "With startup voice (factory firmware)",
    "ui.fw_file": "Select firmware file...",
    "ui.browse": "Browse...",
    "ui.flash": "FLASH",
    "ui.rename": "Rename in Windows...",
    "ui.open_logs": "Open logs folder",
    "ui.logs_hint": "Detailed log of all USB packets: {path}",
    "ui.eta": "{percent:.0f}%  {text}  -  approximately {eta} remaining",
    "ui.eta_unknown": "{percent:.0f}%  {text}",
    "ui.remaining": "{seconds}",
    "ui.time_min": "{m} min {s} s",
    "ui.time_sec": "{s} s",
    "ui.show_log": "Show detailed log",
    "ui.hide_log": "Hide detailed log",
    "ui.downloading": "Downloading the official firmware...",
    "ui.preparing": "Preparing...",
    "ui.choose_file": "Select a firmware file (.mvax) first.",
    "ui.dont_unplug": "Do not disconnect the speaker until flashing is complete.",
    "ui.confirm_title": "Confirm Flashing",
    "ui.confirm_app": (
        "The speaker is currently in audio mode. Flashing will restart it into the bootloader and interrupt audio playback for approximately 2 minutes.\n\n"
        "Write {name} to the speaker?"
    ),
    "ui.confirm_boot": "Write {name} to the speaker?\n\nDo not disconnect the speaker until flashing is complete.",
    "ui.success_title": "Flashing Complete",
    "ui.success_text": "The firmware has been written. The speaker has started in audio mode.",
    "ui.replug_title": "Reconnect the USB Cable",
    "ui.replug_text": "The firmware has been written, but the speaker did not restart automatically.\nDisconnect and reconnect the USB cable.",
    "ui.error_title": "Flashing Failed",
    "ui.rename_title": "Rename in Windows",
    "ui.rename_prompt": "New name for the speaker in Windows (applied after reconnection):",
    "ui.rename_done_title": "Renamed",
    "ui.rename_done_text": "Windows will display the new name after the speaker reconnects (disconnect and reconnect the USB cable).",
    "ui.rename_fail_title": "Rename Failed",
    "ui.rename_boot_note": "Renaming is available in audio mode only (the speaker must be connected as 2717:5086).",
    "ui.busy": "Flashing is in progress. Please wait.",
    "ui.lang": "Language",
    "ui.file_title": "Select a .mvax firmware file",
    "ui.hint.2": "Connect the speaker with a USB data cable (charge-only cables are not supported) and try again.",
    "ui.hint.3": "Remove the third-party driver for 0000:2244 in Device Manager (Uninstall device and remove driver), then reconnect the speaker.",
    "ui.hint.4": "The firmware file is damaged or is not an .mvax file. Select another file.",
    "ui.hint.5": "The speaker disconnected from the USB bus. This is safe: reconnect it and start flashing again.",
    "ui.hint.6": "Disconnect and reconnect the USB cable, then start flashing again (or check the speaker status).",
    "ui.hint.1": "See the detailed log below.",
    "ui.error_line": "ERROR: {message}",
    "ui.stopped": "Stopped.",
}

RU = {
    "err.other": "Непредвиденная ошибка: {detail}",
    "err.device_not_found": (
        "Колонка Redmi не найдена. Подключите её USB-кабелем для передачи данных (кабель «только для зарядки» не подходит) "
        "и повторите команду `redmi-flasher detect`."
    ),
    "err.bootloader_driver": (
        "Загрузчик колонки (USB 0000:2244) привязан к драйверу «{driver}», который эта программа не поддерживает. "
        "Откройте Диспетчер устройств, нажмите правой кнопкой мыши на устройстве (оно отмечено жёлтым значком или находится в разделе "
        "«Устройства USB»), выберите «Удалить устройство» и установите флажок «Удалить программу драйвера», затем переподключите колонку. "
        "Windows автоматически установит стандартный драйвер HID."
    ),
    "err.firmware": "Ошибка файла прошивки: {detail}",
    "err.fw_not_mvax": "файл не является прошивкой .mvax (неверная сигнатура)",
    "err.fw_crc": "контрольная сумма CRC файла не совпадает: в файле {file_crc:#06x}, расчётная {calc_crc:#06x}",
    "err.fw_no_code": "в файле отсутствует раздел Code (id 2)",
    "err.fw_no_flashboot": "в разделе Code отсутствует FlashBoot — данный файл не может быть прошит этой программой",
    "err.fw_no_app": "в разделе Code отсутствует прикладной код после FlashBoot",
    "err.fw_sha": "Несовпадение SHA-256 для {name}: ожидалось {expected}, получено {actual}",
    "err.fw_zip_sha": "Неожиданное значение SHA-256 официального архива: ожидалось {expected}, получено {actual}",
    "err.fw_missing_in_zip": "в официальном архиве не найден файл .mvax для {kind}",
    "err.fw_download": "не удалось загрузить официальный архив: {detail}",
    "err.fw_read": "не удалось прочитать файл {path}: {detail}",
    "err.device_lost": (
        "Колонка отключилась от USB во время прошивки ({detail}). Устройство не повреждено — оно остаётся в режиме загрузчика. "
        "Повторите прошивку."
    ),
    "err.not_started": (
        "Прошивка записана и подтверждена, однако колонка не перешла в рабочий режим за {seconds} с. "
        "Отключите и снова подключите USB-кабель, затем выполните `redmi-flasher detect`."
    ),
    "err.plan_no_response": "загрузчик не ответил на пакет плана прошивки (cxxx). Возможно, он уже перезагрузился в рабочий режим — повторите прошивку.",
    "err.bootloader_gone": "загрузчик колонки (USB 0000:2244) не обнаружен",
    "err.flashboot": (
        "Загрузчик запросил перезапись FlashBoot. Эта программа не изменяет область FlashBoot, поэтому работа была остановлена до стирания данных."
    ),
    "err.bad_blocks": "{part}: получено {count} блоков подряд без подтверждения — операция остановлена.",
    "err.unconfirmed": "{part}: {count} блоков не подтверждены загрузчиком.",
    "err.send_failed": "не удалось отправить {what} после {attempts} попыток",
    "err.stopped": "Операция остановлена пользователем.",
    "err.jump_timeout": "колонка не перешла в режим загрузчика (USB 0000:2244) за {seconds:.1f} с.",
    "err.jump_rejected": "колонка не подтвердила команду перехода в режим загрузчика (ответ {response}).",
    "err.jump_open": "не удалось открыть vendor HID-интерфейс колонки (MI_04): {detail}",
    "err.no_bootloader_for_diag": (
        "Колонка находится в рабочем (звуковом) режиме. Диагностика загрузчика доступна только в режиме загрузчика; "
        "выполните `redmi-flasher diag --jump`, чтобы перевести колонку в режим загрузчика (воспроизведение звука при этом прервётся)."
    ),
    "err.rename_no_target": "в Windows не найдена аудио-точка, имя которой содержит «{keyword}».",
    "err.rename_access": "Windows отказала в доступе к разделу реестра аудио-точки ({key}).",
    "err.rename_name": "Имя не должно быть пустым и должно быть не длиннее 63 символов.",
    "err.platform": "Эта программа работает только в Windows.",
    "err.transport": "не удалось открыть транспорт загрузчика ({detail}).",
    "err.interrupted": "Выполнение прервано.",

    "fw.summary_file": "Файл: {name}  ({size} байт), CRC16 {crc:#06x} — OK",
    "fw.summary_sections": "Разделы: {sections}",
    "fw.summary_flashboot": "FlashBoot: {length:#x} байт (не перезаписывается), прикладной код начинается с {app_off:#x}",
    "fw.summary_code": "Code к записи: {length:#x} байт = {blocks} блоков по 4 КиБ, шифрование: {enc}",
    "fw.summary_const": "Const к записи: {length:#x} байт = {blocks} блоков, адрес {addr:#x}",
    "fw.yes": "да",
    "fw.no": "нет",
    "fw.kind.noremind": "без голосового приветствия (официальная прошивка, no-remind)",
    "fw.kind.remind": "с голосовым приветствием (заводская прошивка, remind)",
    "fw.kind.file": "пользовательский файл",
    "fw.source.official": "официальный архив Xiaomi",
    "fw.source.file": "локальный файл",

    "log.run_header": "redmi-flasher {version} | команда: {command}",
    "log.state_app": "Колонка в рабочем режиме (USB 2717:5086): {instance}",
    "log.state_boot": "Колонка в режиме загрузчика (USB 0000:2244), драйвер: {driver}, транспорт: {transport}",
    "log.state_absent": "Колонка не подключена (устройства 2717:5086 и 0000:2244 не обнаружены)",
    "log.jump_send": "Отправка команды перехода в режим загрузчика (HID feature 00 AA 00 ...) в MI_04…",
    "log.jump_ack": "Команда принята (ответ {response}); ожидание USB 0000:2244…",
    "log.jump_ok": "Колонка перешла в режим загрузчика за {seconds:.2f} с.",
    "log.jump_skip": "Колонка уже находится в режиме загрузчика.",
    "log.jump_idle_hint": (
        "Примечание: при отсутствии команд загрузчик автоматически возвращается в рабочий режим, поэтому прошивка начинается сразу."
    ),
    "log.transport_open": "Загрузчик открыт: {instance} (драйвер {driver}, транспорт {transport}).",
    "log.plan_sent": "Отправка плана прошивки (cxxx)…",
    "log.plan_answer": "  ответ: {head} → загрузчик запрашивает запись: {need}",
    "log.plan_nothing": "ничего",
    "log.plan_bad_magic": "  примечание: ответ не начинается с cxxx",
    "log.part_start": "Раздел {part}: {length:#x} байт, {blocks} блоков. Команда стирания…",
    "log.erase_wait": "  {why}: ожидание {ms} мс, шина USB остаётся неактивной",
    "log.progress": "  {part}: {k}/{n} блоков, {elapsed:.1f} с, без подтверждения: {bad}",
    "log.block_unconfirmed": "  блок {block}: загрузчик НЕ подтвердил запись (ответ {answer})",
    "log.part_done": "Раздел {part} записан и подтверждён загрузчиком.",
    "log.pause_code": "Пауза после Code, как в заводской утилите: ожидание {ms} мс, шина USB остаётся неактивной",
    "log.reopen": "Повторное открытие загрузчика ({why})…",
    "log.reopen_failed": "  ошибка открытия: {detail}",
    "log.final_sent": "Отправка команды завершения (upinfo/ok)…",
    "log.final_gone": "  колонка перезагрузилась сразу после завершения — это штатное поведение",
    "log.checking": "проверка запуска колонки",
    "log.diag_int_before": "Interrupt IN до команды: ok={ok} err={err} {n} байт",
    "log.diag_set": "SET_REPORT cxxx: ok={ok} err={err} n={n} {ms:.1f} мс",
    "log.diag_int_after": "Interrupt IN после cxxx: ok={ok} err={err} {n} байт [{head}]",
    "log.diag_get": "GET_REPORT (таймаут {timeout} мс): ok={ok} err={err} n={n} {ms:.1f} мс, данные={got} [{head}]",
    "log.diag_yes": "да",
    "log.diag_no": "нет",
    "log.diag_retry": "  повторная отправка SET_REPORT cxxx",
    "log.diag_done": "Диагностика завершена (во флеш ничего не записывалось): транспорт {transport}, канал чтения {channel}, ответ на план [{head}], загрузчик запрашивает запись: {need}",
    "log.wait_boot": "Ожидание запуска колонки в рабочем режиме (USB 2717:5086), до {seconds} с…",
    "log.ready": "ГОТОВО: колонка запустилась в рабочем режиме ({instance}).",
    "log.bootloader_stays": "Колонка осталась в режиме загрузчика: прошивка записана, но устройство не запустилось. Подробности — в журнале.",
    "log.not_appeared": "Колонка не обнаружилась в течение {seconds} с. Переподключите USB-кабель.",
    "log.retry_send": "  повторная отправка {what}: попытка {attempt} не выполнена ({err}, {ms:.0f} мс)",
    "log.retry_read": "  {what}: ответ не получен за {timeout} мс, повторное чтение",
    "log.fw_source": "Прошивка: {kind} ({source}) → {path}, sha256 {sha}",
    "log.fw_downloading": "Загрузка официального архива Xiaomi ({size:.1f} МБ)…",
    "log.fw_download_progress": "  загружено {done:.1f} / {total:.1f} МБ",
    "log.fw_zip_ok": "SHA-256 официального архива подтверждён: {sha}",
    "log.fw_zip_changed": (
        "Внимание: SHA-256 официального архива изменился ({actual}, ожидался {expected}); "
        "выполняется поиск прошивки по её собственному SHA-256…"
    ),
    "log.fw_extracted": "Извлечено из архива: {entry} → sha256 {sha}",
    "log.fw_cache_hit": "Используется кэшированная прошивка: {path}",
    "log.fw_file": "Используется локальный файл прошивки: {path}",
    "log.rename_found": "Найдена аудио-точка Windows: {side} {guid} = «{name}»",
    "log.rename_done": "Переименовано {side} {guid}: «{old}» → «{new}»",
    "log.rename_replug": "Новое имя будет применено после повторного подключения колонки (отключите и снова подключите USB-кабель).",
    "log.rename_dry": "Пробный запуск: {side} {guid} будет переименовано: «{old}» → «{new}»",
    "log.rename_note": (
        "Прошивка не изменяет название устройства, заданное в прошивке («Redmi 电脑音箱» остаётся в USB-дескрипторе). "
        "Изменяется только отображаемое имя в Windows."
    ),
    "log.done": "Выполнено за {seconds:.1f} с.",

    "ui.title": "Redmi PC Speaker — утилита прошивки",
    "ui.header": "Redmi 电脑音箱 (Redmi PC Speaker) — утилита смены голосового приветствия",
    "ui.status_label": "Колонка:",
    "ui.status_checking": "Поиск колонки…",
    "ui.status_app": "Колонка в рабочем режиме (2717:5086) — готова к прошивке",
    "ui.status_boot_hid": "Колонка в режиме загрузчика (0000:2244), драйвер HidUsb — готова к прошивке, установка драйвера не требуется",
    "ui.status_boot_winusb": "Колонка в режиме загрузчика (0000:2244), драйвер WinUSB — готова к прошивке",
    "ui.status_boot_other": "Колонка в режиме загрузчика (0000:2244), драйвер {driver} — удалите этот драйвер в Диспетчере устройств и переподключите колонку",
    "ui.status_absent": "Колонка не найдена — подключите её с помощью USB-кабеля для передачи данных",
    "ui.fw_label": "Прошивка:",
    "ui.fw_noremind": "Без голосового приветствия (официальная прошивка)",
    "ui.fw_remind": "С голосовым приветствием (заводская прошивка)",
    "ui.fw_file": "Выбрать файл прошивки…",
    "ui.browse": "Выбрать…",
    "ui.flash": "ПРОШИТЬ",
    "ui.rename": "Переименовать в Windows…",
    "ui.open_logs": "Открыть папку журналов",
    "ui.logs_hint": "Подробный журнал USB-обмена: {path}",
    "ui.eta": "{percent:.0f}%  {text}  —  осталось примерно {eta}",
    "ui.eta_unknown": "{percent:.0f}%  {text}",
    "ui.remaining": "{seconds}",
    "ui.time_min": "{m} мин {s} с",
    "ui.time_sec": "{s} с",
    "ui.show_log": "Показать подробный журнал",
    "ui.hide_log": "Скрыть подробный журнал",
    "ui.downloading": "Загрузка официальной прошивки…",
    "ui.preparing": "Подготовка…",
    "ui.choose_file": "Сначала выберите файл прошивки (.mvax).",
    "ui.dont_unplug": "Не отключайте колонку до завершения прошивки.",
    "ui.confirm_title": "Подтверждение прошивки",
    "ui.confirm_app": (
        "Колонка находится в рабочем режиме (воспроизведение звука). При прошивке устройство перезагрузится в режим загрузчика, "
        "воспроизведение звука прервётся примерно на 2 минуты.\n\n"
        "Записать прошивку «{name}» в устройство?"
    ),
    "ui.confirm_boot": "Записать прошивку «{name}» в устройство?\n\nНе отключайте колонку до завершения прошивки.",
    "ui.success_title": "Прошивка завершена",
    "ui.success_text": "Прошивка успешно записана. Колонка запустилась в рабочем режиме.",
    "ui.replug_title": "Переподключите USB-кабель",
    "ui.replug_text": "Прошивка записана, однако колонка не перезапустилась автоматически.\nОтключите и снова подключите USB-кабель.",
    "ui.error_title": "Ошибка прошивки",
    "ui.rename_title": "Переименование в Windows",
    "ui.rename_prompt": "Новое имя колонки в Windows (будет применено после повторного подключения):",
    "ui.rename_done_title": "Переименование выполнено",
    "ui.rename_done_text": "Новое имя отобразится в Windows после повторного подключения колонки (отключите и снова подключите USB-кабель).",
    "ui.rename_fail_title": "Ошибка переименования",
    "ui.rename_boot_note": "Переименование доступно только в рабочем режиме (колонка должна быть подключена как 2717:5086).",
    "ui.busy": "Прошивка выполняется. Пожалуйста, ожидайте завершения.",
    "ui.lang": "Язык интерфейса",
    "ui.file_title": "Выберите файл прошивки .mvax",
    "ui.hint.2": "Подключите колонку с помощью USB-кабеля для передачи данных (кабель «только для зарядки» не подходит) и повторите попытку.",
    "ui.hint.3": "Удалите сторонний драйвер устройства 0000:2244 в Диспетчере устройств (команды «Удалить устройство» и «Удалить драйвер»), затем переподключите колонку.",
    "ui.hint.4": "Файл прошивки повреждён или не является файлом .mvax. Выберите другой файл.",
    "ui.hint.5": "Колонка отключилась от шины USB. Это не приведёт к поломке: переподключите её и повторите прошивку.",
    "ui.hint.6": "Отключите и снова подключите USB-кабель, затем повторите прошивку (либо проверьте состояние колонки).",
    "ui.hint.1": "Подробности приведены в журнале ниже.",
    "ui.error_line": "ОШИБКА: {message}",
    "ui.stopped": "Выполнение остановлено.",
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
