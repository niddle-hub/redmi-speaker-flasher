"""Win32 error codes we meet in practice, with short explanations for logs."""

ERR_TEXT = {
    0: "OK",
    1: "INVALID_FUNCTION",
    2: "FILE_NOT_FOUND",
    5: "ACCESS_DENIED",
    6: "INVALID_HANDLE",
    22: "BAD_COMMAND",
    31: "GEN_FAILURE (STALL / transaction error)",
    87: "INVALID_PARAMETER",
    1167: "DEVICE_NOT_CONNECTED",
    1168: "NOT_FOUND",
    995: "OPERATION_ABORTED",
    121: "SEM_TIMEOUT",
}

# Errors that mean the device is really gone (not a transient timeout).
GONE_ERRORS = (1167, 6, 2, 22, 1168)


def errtext(e):
    return f"{e} {ERR_TEXT.get(e, '')}".strip()
