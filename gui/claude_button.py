"""Botón «Claude» de la barra de herramientas: conecta o desconecta la aplicación del asistente Claude.

Encendido por defecto. Encendido, el servidor MCP de RebarFlow (``RebarFlow-MCP.exe``) atiende a Claude Desktop y
el botón se asegura de que esté registrado en su configuración; apagado, el servidor rechaza toda petición al
instante. Mientras está encendido, la ventana abre los proyectos que Claude le pide abrir y recarga los proyectos
abiertos cuando Claude los modifica (si no tienen cambios sin guardar en la app).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMessageBox, QToolButton

from core.serialization import load_project
from mcp_server import connection

POLL_MS = 1500
_ON_STYLE = ("QToolButton { background: #1f8f4e; color: white; font-weight: bold; border-radius: 12px;"
             " padding: 4px 14px; } QToolButton:hover { background: #23a35a; }")
_OFF_STYLE = ("QToolButton { background: #8a8f98; color: white; font-weight: bold; border-radius: 12px;"
              " padding: 4px 14px; } QToolButton:hover { background: #9aa0a8; }")


def _mtime(path: Path | None) -> float | None:
    try:
        return path.stat().st_mtime if path is not None else None
    except OSError:
        return None


class ClaudeButton(QToolButton):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self._seen: dict[int, float | None] = {}
        self.setObjectName("claudeButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setChecked(connection.is_enabled())
        self.toggled.connect(self._on_toggled)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.poll)
        self._timer.start(POLL_MS)
        self._apply(self.isChecked(), announce=False)

    def sizeHint(self):  # noqa: N802 - el mismo ancho encendido o apagado, sin cortar el texto más largo
        hint = super().sizeHint()
        bold = self.font()
        bold.setBold(True)
        from PySide6.QtGui import QFontMetrics

        width = max(QFontMetrics(bold).horizontalAdvance(t) for t in ("●  Claude conectado", "○  Claude desconectado"))
        hint.setWidth(max(hint.width(), width + 40))
        return hint

    def minimumSizeHint(self):  # noqa: N802
        return self.sizeHint()

    # ---------------------------------------------------------------- interruptor
    def _on_toggled(self, on: bool) -> None:
        connection.set_enabled(on)
        self._apply(on, announce=True)

    def _apply(self, on: bool, announce: bool) -> None:
        self.setText("●  Claude conectado" if on else "○  Claude desconectado")
        self.setStyleSheet(_ON_STYLE if on else _OFF_STYLE)
        self.setToolTip("Claude puede crear y editar planillas en RebarFlow. Toque para desconectar." if on else
                        "Claude no tiene acceso a RebarFlow. Toque para conectar.")
        if not on:
            if announce:
                self.window.statusBar().showMessage("Claude desconectado: ya no puede usar RebarFlow.", 6000)
            return
        try:
            first_time = not connection.is_registered()
            config = connection.register_in_claude_desktop()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window, "Claude", f"No se pudo registrar RebarFlow en Claude Desktop:\n{exc}")
            return
        if announce or first_time:
            message = "Claude conectado: puede crear y editar planillas."
            if first_time:
                message += " Reinicie Claude Desktop para que cargue RebarFlow."
            self.window.statusBar().showMessage(message, 10000)
            if first_time and announce:
                QMessageBox.information(self.window, "Claude conectado",
                                        f"RebarFlow se agregó a Claude Desktop ({config}).\n\n"
                                        "Cierre Claude Desktop por completo y vuelva a abrirlo una vez; después "
                                        "este botón conecta y desconecta al instante.")

    # ---------------------------------------------------------------- sincronización con lo que hace Claude
    def remember(self, session) -> None:
        self._seen[id(session)] = _mtime(session.path)

    def poll(self) -> None:
        if not self.isChecked():
            return
        for path in connection.take_open_requests():
            if path.is_file():
                self.window.open_path(path)
        for session in list(self.window.sessions):
            key, now = id(session), _mtime(session.path)
            if key not in self._seen:
                self._seen[key] = now
            elif now != self._seen[key]:
                self._seen[key] = now
                if not session.modified and now is not None:
                    self._reload(session)

    def _reload(self, session) -> None:
        try:
            project = load_project(session.path)
        except (OSError, ValueError, KeyError):
            return  # archivo a medio escribir: se intenta en la próxima revisión
        old = session.element
        session.project = project
        session.element = next((e for e in project.elements
                                if old is not None and (e.name, e.level) == (old.name, old.level)), None)
        if session is self.window.session:
            self.window._element = None
            self.window.refresh(select=session.element)
            self.window.statusBar().showMessage(f"Proyecto actualizado por Claude: {session.path.name}", 6000)
        else:
            self.window._update_chrome()
