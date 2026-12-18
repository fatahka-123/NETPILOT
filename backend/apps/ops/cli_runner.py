"""Run a list of command lines on a network device's command line (OLTs) over Telnet or SSH and return what it printed.

The same file is shipped with the site agent (edge-agent/clirun.py): keep the two identical. No third-party
packages are needed for Telnet; SSH uses `paramiko` when it is installed.

It answers the questions OLTs ask on their own:
  * Huawei's  "{ <cr>|desc<K>|... }:"         → Enter
  * "(y/n)[n]:", "[y/n]", "Are you sure"    → y
  * "[yes/no]"                              → yes
  * "--- More ---" / "--More--"             → space (next page)
"""
import re
import socket
import time

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
PROMPT = re.compile(r"[\w\-./():@\[\] ]*[>#\]]\s*$")
LOGIN = re.compile(r"(user ?name|login)\s*:\s*$", re.I)
PASSWORD = re.compile(r"password\s*:\s*$", re.I)
MORE = re.compile(r"(-{2,}\s*more\b|press any key)", re.I)  # Huawei "---- More ( Press 'Q' to break ) ----", ZTE "--More--"
ASK_CR = re.compile(r"\}\s*:\s*$")
ASK_YN = re.compile(r"(\(y/n\)(\[\w\])?\s*:?\s*$|\[y/n\]\s*:?\s*$|are you sure.*$)", re.I)
ASK_YES = re.compile(r"\[yes/no\]\s*:?\s*$", re.I)
FAILED = re.compile(r"(^|\n)\s*(%\s*(error|invalid|unknown|incomplete|ambiguous)|failure\b|error:|invalid input|unknown command|"
                    r"parameter error|command not found)", re.I)


class CliError(Exception):
    pass


class _Telnet:
    def __init__(self, host, port, timeout):
        self.s = socket.create_connection((host, int(port)), timeout=timeout)
        self.s.settimeout(0.3)

    def send(self, text):
        self.s.sendall(text.encode("utf-8", "replace"))

    def recv(self):
        try:
            data = self.s.recv(65535)
        except socket.timeout:
            return ""
        if not data:
            raise CliError("The device closed the connection")
        out, i = bytearray(), 0
        while i < len(data):
            b = data[i]
            if b == IAC and i + 1 < len(data):
                cmd = data[i + 1]
                if cmd in (DO, DONT, WILL, WONT) and i + 2 < len(data):
                    opt = data[i + 2]
                    # Refuse every option except "suppress go-ahead"/"echo" which devices expect us to accept.
                    if cmd == DO:
                        self.s.sendall(bytes([IAC, WONT, opt]))
                    elif cmd == WILL:
                        self.s.sendall(bytes([IAC, DO if opt in (1, 3) else DONT, opt]))
                    i += 3
                    continue
                if cmd == SB:
                    j = data.find(bytes([IAC, SE]), i)
                    i = len(data) if j < 0 else j + 2
                    continue
                i += 2
                continue
            out.append(b)
            i += 1
        return out.decode("utf-8", "replace")

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class _Ssh:
    def __init__(self, host, port, timeout, username, password):
        try:
            import paramiko
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise CliError("SSH needs the 'paramiko' package on this machine — use Telnet or install it") from exc
        self.c = paramiko.SSHClient()
        self.c.set_missing_host_key_policy(paramiko.AutoAddPolicy())  # OLTs on the LAN use self-made keys
        self.c.connect(host, port=int(port), username=username, password=password, timeout=timeout,
                       look_for_keys=False, allow_agent=False)
        self.ch = self.c.invoke_shell(width=200, height=1000)
        self.ch.settimeout(0.3)

    def send(self, text):
        self.ch.send(text)

    def recv(self):
        try:
            data = self.ch.recv(65535)
        except Exception:  # noqa: BLE001 — paramiko raises socket.timeout
            return ""
        return data.decode("utf-8", "replace")

    def close(self):
        try:
            self.c.close()
        except Exception:  # noqa: BLE001
            pass


def _clean(text):
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)  # terminal colours / cursor moves
    return text.replace("\r", "")


def _wait(conn, timeout, enable_password="", answer=True):
    """Read until the device shows a prompt again, answering its questions on the way (each question once)."""
    buf, end, answered = "", time.time() + timeout, -1
    while time.time() < end:
        chunk = conn.recv()
        if not chunk:
            continue
        buf += chunk
        clean = _clean(buf).rstrip()
        if len(clean) == answered:
            continue  # only blank lines since the last answer: don't answer the same question twice
        last = clean.rsplit("\n", 1)[-1]
        reply = None
        if MORE.search(last):
            reply = " "
        elif answer and ASK_CR.search(last):
            reply = "\r\n"
        elif answer and ASK_YES.search(last):
            reply = "yes\r\n"
        elif answer and ASK_YN.search(last):
            reply = "y\r\n"
        elif PASSWORD.search(last) and enable_password:
            reply, enable_password = enable_password + "\r\n", ""
        elif PROMPT.search(last) and not LOGIN.search(last) and not PASSWORD.search(last):
            return _clean(buf)
        if reply is not None:
            conn.send(reply)
            answered = len(clean)
    return _clean(buf)


def run(host, port, protocol, username, password, lines, enable_password="", timeout=20):
    """Sign in and run ``lines`` one by one. Returns (ok, transcript). ok is False if the device reported an error."""
    if not lines:
        raise CliError("No command lines to run")
    if protocol == "ssh":
        conn = _Ssh(host, port, timeout, username, password)
        out = _wait(conn, timeout)
    else:
        try:
            conn = _Telnet(host, port, timeout)
        except OSError as exc:
            raise CliError(f"Can't reach {host}:{port} ({exc})") from exc
        out, end = "", time.time() + timeout
        sent_user = sent_pass = False
        while time.time() < end:
            out += conn.recv()
            last = _clean(out).rstrip("\n").rsplit("\n", 1)[-1]
            if LOGIN.search(last) and not sent_user:
                conn.send(username + "\r\n")
                sent_user = True
            elif PASSWORD.search(last) and not sent_pass:
                conn.send(password + "\r\n")
                sent_pass = True
            elif sent_pass and PROMPT.search(last) and not PASSWORD.search(last):
                break
            elif sent_pass and re.search(r"(fail|incorrect|denied|invalid)", last, re.I):
                conn.close()
                raise CliError("The OLT refused the user name or password")
        else:
            conn.close()
            raise CliError("No sign-in prompt from the OLT — check the address, port and that Telnet is on")
        out = _clean(out)
    transcript = [out[-400:]]
    ok = True
    try:
        for line in lines:
            conn.send(line + "\r\n")
            got = _wait(conn, timeout, enable_password=enable_password if line.strip() == "enable" else "")
            transcript.append(got)
            if FAILED.search(got):
                ok = False
                break
    finally:
        conn.close()
    return ok, "".join(transcript)[-20000:]
