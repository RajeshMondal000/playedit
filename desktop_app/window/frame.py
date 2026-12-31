"""Frameless window: moving, resizing and layout changes."""
from __future__ import annotations


from PySide6.QtCore import QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QMenu
from PySide6.QtCore import QRectF, QTimer
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtCore import QEvent, Qt

from desktop_app.widgets.window_frame import toggle_maximized


class FrameMixin:
    """Part of MainWindow."""

    # ----- frameless window: moving and resizing -----
    def _edges(self, pos) -> Qt.Edge:
        edges = Qt.Edge(0)
        if self.isMaximized() or self.isFullScreen():
            return edges
        for hit, edge in ((pos.x() < 6, Qt.Edge.LeftEdge), (pos.x() >= self.width() - 6, Qt.Edge.RightEdge),
                          (pos.y() < 4, Qt.Edge.TopEdge), (pos.y() >= self.height() - 6, Qt.Edge.BottomEdge)):
            if hit:
                edges |= edge
        return edges

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.HoverMove:
            e = self._edges(event.position().toPoint())
            horizontal = bool(e & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
            vertical = bool(e & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
            if horizontal and vertical:
                falling = bool(e & Qt.Edge.LeftEdge) == bool(e & Qt.Edge.TopEdge)
                self.setCursor(Qt.CursorShape.SizeFDiagCursor if falling else Qt.CursorShape.SizeBDiagCursor)
            elif horizontal or vertical:
                self.setCursor(Qt.CursorShape.SizeHorCursor if horizontal else Qt.CursorShape.SizeVerCursor)
            else:
                self.unsetCursor()
        return super().event(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self._edges(pos)
            if edges:
                self.windowHandle().startSystemResize(edges)
                return
            if pos.y() < 46 and not self.isFullScreen():  # top strip of Home and the editor
                self.windowHandle().startSystemMove()
                return
        super().mousePressEvent(event)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        page = getattr(self, "editor_page", None)
        if page and watched in (page.surface, page.overlay) and event.type() in (
                QEvent.Type.Resize, QEvent.Type.Move):
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(watched.rect()), 14, 14)
            watched.setMask(QRegion(shape.toFillPolygon().toPolygon()))
            self._align_timer.start(0)
        # Menus open on hover straight away, without a first click.
        if watched is getattr(self, "bar", None) and event.type() == QEvent.Type.MouseMove \
                and self.isActiveWindow():
            action = watched.actionAt(event.position().toPoint())
            if action and action.menu() and action.isEnabled() and not action.menu().isVisible():
                watched.setActiveAction(action)
                self._watch_menus()
        kinds = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)
        if (watched in (getattr(self, "bar", None), getattr(self, "top", None)) and watched and event.type() in kinds
                and event.button() == Qt.MouseButton.LeftButton
                and (watched is self.top or watched.actionAt(event.position().toPoint()) is None)):
            if event.type() == QEvent.Type.MouseButtonDblClick:
                toggle_maximized(self)
            else:
                self.windowHandle().startSystemMove()
            return True
        return super().eventFilter(watched, event)

    # Hover-opened menus close again once the pointer has left them.
    _menu_timer = None
    _menu_misses = 0

    def _watch_menus(self) -> None:
        if self._menu_timer is None:
            self._menu_timer = QTimer(self)
            self._menu_timer.timeout.connect(self._close_abandoned_menus)
        self._menu_misses = 0
        self._menu_timer.start(120)

    def _close_abandoned_menus(self) -> None:
        menus = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()]
        if not menus:
            self._menu_timer.stop()
            return
        pos = QCursor.pos()
        inside = (any(m.frameGeometry().adjusted(-8, -8, 8, 8).contains(pos) for m in menus)
                  or self.bar.actionAt(self.bar.mapFromGlobal(pos)) is not None)
        self._menu_misses = 0 if inside else self._menu_misses + 1
        if self._menu_misses >= 3:  # about a third of a second, so a slip is forgiven
            for menu in reversed(menus):
                menu.close()
            self.bar.setActiveAction(None)
            self._menu_timer.stop()

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange:
            edge = 0 if self.isMaximized() or self.isFullScreen() or self.property("mini") else 4
            self.setContentsMargins(edge, edge, edge, edge)  # room to grab for resizing
        super().changeEvent(event)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._follow_mini()

    def _follow_mini(self) -> None:
        """Move the floating controls with the mini player at once, not on their timers."""
        if not self.property("mini"):
            return
        page = self.player_page
        page.stage.fitter.fit()
        page.overlay.sync()
        if self._grips is not None:
            self._grips.place()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.property("mini"):  # once the layout has caught up
            QTimer.singleShot(0, self._follow_mini)
        self._align_header()
