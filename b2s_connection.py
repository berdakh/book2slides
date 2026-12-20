"""Read-only, asynchronous checks for cloud API keys."""
import json
import os
import sys

from PySide6.QtCore import QTimer,QUrl,QProcess,QProcessEnvironment
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest
from PySide6.QtWidgets import QDialog,QLineEdit,QPushButton,QVBoxLayout,QHBoxLayout,QLabel
from PySide6.QtCore import Qt

import b2s_claude as claude
from b2s_plan import HOST as OPENAI_HOST

OPENAI = "OPENAI_API_KEY"
PROVIDERS = {claude.KEY:("Claude",claude.HOST),OPENAI:("OpenAI",OPENAI_HOST)}


SECRET_TOOL = "/usr/bin/secret-tool"


def keyring(parent,provider,action,callback,value=""):
    """Keep credentials out of arguments, project files, logs and command output."""
    name=PROVIDERS[provider][0]
    args=[action]
    if action=="store":
        args.append("--label=Book2Slides "+name)
    args.extend(["application","book2slides","provider",provider])
    proc=QProcess(parent)
    env=QProcessEnvironment.systemEnvironment()
    for key in PROVIDERS:
        env.remove(key)
    proc.setProcessEnvironment(env)
    timer=QTimer(proc)
    timer.setSingleShot(True)
    timer.timeout.connect(proc.kill)
    done=False

    def finish(code,status):
        nonlocal done
        if done:
            return
        done=True
        timer.stop()
        output=bytes(proc.readAllStandardOutput()).decode("utf8","replace").strip()
        error=bytes(proc.readAllStandardError())
        ok=status==QProcess.NormalExit and code==0
        if action=="lookup":
            # secret-tool exits 1 without diagnostics for a missing item.
            if status==QProcess.NormalExit and not error and not output and (
                    code==0 or (sys.platform != "win32" and code==1)):
                ok=True
            elif key_error(provider,output):
                ok=False
        proc.deleteLater()
        callback(ok,output if ok and action=="lookup" else "")

    proc.finished.connect(finish)
    proc.errorOccurred.connect(lambda error: finish(-1,QProcess.CrashExit) if error==QProcess.FailedToStart else None)
    if sys.platform == "win32":
        proc.start(sys.executable, ["-I", "-m", "b2s_windows_credentials", action, provider])
    else:
        proc.start(SECRET_TOOL,args)
    if action=="store":
        proc.write(value.encode("ascii"))
    proc.closeWriteChannel()
    timer.start(30000)


def key_error(provider,key):
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        return "Enter a single API key without spaces."
    if (provider==OPENAI and key.startswith("sk-ant-")) or (
            provider==claude.KEY and key.startswith("sk-") and not key.startswith("sk-ant-")):
        return "This looks like a key for a different provider. Check the selected API."
    return ""


def model_request(provider,key):
    error = key_error(provider,key)
    if error:
        raise ValueError(error)
    host = PROVIDERS[provider][1]
    request = QNetworkRequest(QUrl("https://"+host+"/v1/models"))
    request.setAttribute(QNetworkRequest.RedirectPolicyAttribute,QNetworkRequest.ManualRedirectPolicy)
    if provider==claude.KEY:
        request.setRawHeader(b"x-api-key",key.encode())
        request.setRawHeader(b"anthropic-version",claude.VERSION.encode())
    else:
        request.setRawHeader(b"Authorization",b"Bearer "+key.encode())
    return request


def report(status,raw):
    if status!=200:
        messages = {401:"Key rejected. Check the key and try again.",
                    403:"Model listing is restricted. Check the key’s permissions.",
                    429:"Rate limit or quota reached. Try again later.",
                    0:"Could not connect. Check your network and TLS settings."}
        return False,messages.get(status,"Connection test failed. Try again later.")+(
            f" (HTTP {status})" if status else "")
    try:
        data = json.loads(raw)["data"]
        if isinstance(data,list) and all(isinstance(item,dict) and isinstance(item.get("id"),str) for item in data):
            if not data:
                return False,"Key accepted, but no accessible models were listed."
            return True,"Connected. The key can list models."
    except (ValueError,KeyError,TypeError,RecursionError):
        pass
    return False,"Unexpected response. Could not verify model access."


class ConnectionDialog(QDialog):
    def __init__(self,parent,provider,current,saved=False,unavailable=False):
        super().__init__(parent)
        self.provider,self.current = provider,current
        self.saved=saved
        self.saving=False
        self.network = QNetworkAccessManager(self)
        self.pending = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.timeout)
        self.finished.connect(self.stop)
        name,host = PROVIDERS[provider]
        self.setWindowTitle(name+" API")
        self.setMinimumWidth(540)
        form = QVBoxLayout(self)
        form.setContentsMargins(22,20,22,20)
        form.setSpacing(14)
        def line(text,style="muted"):
            label = QLabel(text)
            label.setTextFormat(Qt.PlainText)
            label.setObjectName(style)
            label.setWordWrap(True)
            form.addWidget(label)
            return label
        line(name+" API","heading")
        line(("A key is saved in your desktop keyring." if saved else
              "A temporary key is available." if current else "Enter your API key.")+
             (" Leave the field blank to test the active key." if current else ""))
        line("Save key remembers it across restarts and updates. Use for session leaves any saved key unchanged.")
        if unavailable:
            line("Could not read the desktop keyring. Unlock it and restart, or use a temporary key.")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Replace active key" if current else name+" API key")
        form.addWidget(self.key)
        line("Test connection requests the model list from "+host+". Estimated generation cost $0.00. No textbook text is sent. Billing and generation permissions are not checked.")
        self.test = QPushButton("Test connection")
        self.test.setObjectName("dark")
        self.test.clicked.connect(self.start)
        form.addWidget(self.test)
        self.status = line("")
        self.status.setMinimumHeight(36)
        actions = QHBoxLayout()
        form.addLayout(actions)
        self.clear = QPushButton("Clear key")
        self.clear.clicked.connect(self.forget)
        actions.addWidget(self.clear)
        actions.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.use = QPushButton("Use for session")

        self.use.clicked.connect(self.accept)
        actions.addWidget(self.use)
        self.save=QPushButton("Save key")
        self.save.setObjectName("main")
        self.save.clicked.connect(lambda:self.persist("store"))
        actions.addWidget(self.save)
        self.cancel=cancel
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.key.textChanged.connect(self.changed)
        self.changed()

    def forget(self):
        if self.saved:
            self.persist("clear")
        else:
            self.done(2)

    def persist(self,action):
        value=self.key.text().strip() or self.current
        if self.saving or self.pending or (action=="store" and key_error(self.provider,value)):
            return
        self.saving=True
        self.controls()
        self.status.setStyleSheet("")
        self.status.setText("Waiting for the desktop keyring…")
        def complete(ok,_):
            self.saving=False
            if ok:
                self.done(3 if action=="store" else 2)
            else:
                self.status.setText("Keyring change could not be confirmed. Unlock the login keyring or install libsecret-tools and try again. You can also use a session key.")
                self.controls()
        keyring(self,self.provider,action,complete,value)

    def reject(self):
        if not self.saving:
            super().reject()

    def changed(self):
        self.status.clear()
        self.status.setStyleSheet("")
        value = self.key.text().strip()
        if value and key_error(self.provider,value):
            self.status.setText(key_error(self.provider,value))
        self.controls()

    def controls(self):
        idle = self.pending is None and not self.saving
        self.cancel.setEnabled(not self.saving)
        value = self.key.text().strip()
        self.key.setEnabled(idle)
        self.test.setEnabled(idle and not key_error(self.provider,value or self.current))
        self.use.setEnabled(idle and not key_error(self.provider,value))
        self.save.setEnabled(idle and not key_error(self.provider,value or self.current))
        self.clear.setEnabled(idle and bool(self.current or self.saved))

    def start(self):
        if self.pending is not None:
            return
        request = model_request(self.provider,self.key.text().strip() or self.current)
        self.status.setStyleSheet("")
        self.status.setText("Checking model access…")
        reply = self.pending = self.network.get(request)
        self.controls()
        reply.finished.connect(lambda:self.complete(reply))
        self.timer.start(15000)

    def complete(self,reply):
        if self.pending is not reply:
            return
        self.timer.stop()
        self.pending = None
        status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) or 0
        ok,message = report(status,bytes(reply.read(2_000_000)) if status==200 else b"")
        reply.deleteLater()
        self.status.setStyleSheet("color:#00776a" if ok else "color:#a43626")
        self.status.setText(message)
        self.controls()

    def stop(self):
        self.timer.stop()
        if self.pending is not None:
            reply,self.pending = self.pending,None
            reply.abort()
            reply.deleteLater()

    def timeout(self):
        self.stop()
        self.status.setText("Connection timed out after 15 seconds. Try again.")
        self.controls()


class DesktopCredentials:
    """Shared credential lifecycle for both desktop entry points."""

    def init_credentials(self):
        self.keys = {provider: os.environ.get(provider, "").strip() for provider in PROVIDERS}
        self.saved_keys = set()
        self.key_errors = set()
        self.loading_keys = set()

    def credentials_changed(self):
        pass

    def restore_keys(self):
        def loaded(provider,ok,value):
            self.loading_keys.discard(provider)
            if not ok:
                self.key_errors.add(provider)
            elif value:
                self.keys[provider]=value
                self.saved_keys.add(provider)
                self.credentials_changed()
        for provider in PROVIDERS:
            self.loading_keys.add(provider)
            keyring(self,provider,"lookup",lambda ok,value,p=provider:loaded(p,ok,value))

    def ensure_key(self,provider):
        if provider in self.loading_keys:
            self.status.setText("Waiting for your login keyring. Try again after it unlocks.")
            return False
        if not self.keys[provider]:
            self.configure_api(provider)
        return bool(self.keys[provider])

    def configure_api(self,provider):
        if provider in self.loading_keys:
            self.status.setText("Waiting for your login keyring. Try again after it unlocks.")
            return
        dialog = ConnectionDialog(self,provider,self.keys[provider],provider in self.saved_keys,
                                  provider in self.key_errors)
        result = dialog.exec()
        if result:
            name = PROVIDERS[provider][0]
            if result==2:
                self.saved_keys.discard(provider)
                self.keys[provider]=""
                message=" key cleared." if provider not in self.key_errors else " session cleared. Keyring unavailable."
            else:
                self.keys[provider]=dialog.key.text().strip() or dialog.current
                message=" key set for this session."
                if result==3:
                    self.saved_keys.add(provider)
                    self.key_errors.discard(provider)
                    message=" key saved in your desktop keyring."
            self.status.setText(name+message)
            self.credentials_changed()
        dialog.current = ""
        dialog.key.clear()
        dialog.deleteLater()
